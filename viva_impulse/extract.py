"""Extract an SBML model's discrete events into viva-impulse event specs.

Most SBML models encode their discrete behaviour as ``<event>`` elements — a boolean
trigger plus a list of assignments — which an ODE engine runs inside its root-finder.
viva-impulse makes those events first-class composition constructs; this module does the
translation mechanically, because the two have the same shape (trigger + assignments):

    from viva_impulse.extract import extract_events
    result = extract_events("model.xml")          # or an SBML string
    result.lifted        # [EventSpec(...)] — events translated to viva-impulse Steps
    result.kept          # events the extractor recommends keeping in the engine
    result.eventfree_sbml  # the model with the lifted events removed

Classification (per event trigger):

- ``time >= T``                     -> ``ScheduledEvent`` (one-shot timed intervention)
- ``x > hi`` paired with ``x < lo`` -> one ``ThresholdSwitch`` (hysteresis; the two
  SBML events merge)
- any other boolean                 -> ``GuardedEvent`` (fire on the guard's rising edge)

Each event's assignments become the viva-impulse ``actions`` (``{var: expression}``);
the SBML ``time`` symbol is rewritten to the engine clock ``global_time``, and SBML
``piecewise`` is supported directly by the expression evaluator.

**The lift-vs-keep judgment stays yours.** By default the extractor lifts every event
except those it flags ``recommend_keep`` — a trigger comparing two dynamic variables, or
an event with many assignments (a per-step *measurement* event), is tightly coupled to
the continuous core and should stay in the engine (reduce it there instead). Pass an
explicit ``lift=[...]`` of SBML event ids to override.

Requires ``python-libsbml`` (``pip install "viva-impulse[sbml]"``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_RELOPS = (">=", "<=", ">", "<")
_NUMERIC = re.compile(r"^[0-9.eE+\-]+$")


def _libsbml():
    try:
        import libsbml
    except ImportError as exc:  # pragma: no cover
        raise ImportError(
            "viva_impulse.extract needs python-libsbml — pip install 'viva-impulse[sbml]'"
        ) from exc
    return libsbml


def _translate(expr: str | None) -> str | None:
    """Rewrite an SBML infix expression for the viva-impulse evaluator: the SBML time
    symbol becomes the engine clock ``global_time``. (``piecewise`` is supported as-is.)"""
    if expr is None:
        return None
    return re.sub(r"\btime\b", "global_time", expr)


def _split_relational(expr: str):
    """``'PT > pUpper'`` -> ``('PT', '>', 'pUpper')``; ``None`` if not a top-level relation."""
    for op in _RELOPS:
        i = expr.find(op)
        if i >= 0:
            return expr[:i].strip(), op, expr[i + len(op):].strip()
    return None


@dataclass
class EventSpec:
    """A viva-impulse event translated from one (or a merged pair of) SBML event(s)."""
    name: str
    kind: str                       # ScheduledEvent | ThresholdSwitch | GuardedEvent
    config: dict
    sbml_ids: list[str]
    recommend_keep: bool = False
    note: str = ""

    def node(self, wiring: dict | None = None) -> dict:
        """A process-bigraph document node (``local:<kind>``) for this event. ``wiring``
        supplies the per-port store paths (``inputs``/``outputs``); without it, ports map
        to same-named top-level stores."""
        action_vars = list(self.config.get("actions", {})
                            or {**self.config.get("up_actions", {}),
                                **self.config.get("down_actions", {})})
        node = {"_type": "step", "address": f"local:{self.kind}", "config": self.config}
        if wiring:
            node.update(wiring)
        else:
            node["inputs"] = {"global_time": ["global_time"],
                              **{v: [v] for v in action_vars}}
            node["outputs"] = {v: [v] for v in action_vars}
        return node


@dataclass
class ExtractionResult:
    lifted: list[EventSpec]
    kept: list[EventSpec]
    eventfree_sbml: str
    model_values: dict = field(default_factory=dict)   # referenced parameter initial values


def _resolve(expr: str, params: dict) -> Any:
    """Resolve a numeric-typed config (a literal or a single parameter id) to a float;
    otherwise return the (stripped) expression string unchanged."""
    s = expr.strip()
    if _NUMERIC.match(s):
        return float(s)
    if s in params:
        return float(params[s])
    return s


def _read(model: str):
    libsbml = _libsbml()
    if "<sbml" in model:
        doc = libsbml.readSBMLFromString(model)
    else:
        doc = libsbml.readSBMLFromFile(model)
    if doc.getModel() is None:
        raise ValueError("could not parse SBML (no model element)")
    return libsbml, doc


def _event_rows(libsbml, m):
    rows = []
    for i in range(m.getNumEvents()):
        e = m.getEvent(i)
        trig = e.getTrigger()
        trig_infix = libsbml.formulaToL3String(trig.getMath()) if trig and trig.getMath() else ""
        assigns = {}
        for j in range(e.getNumEventAssignments()):
            ea = e.getEventAssignment(j)
            assigns[ea.getVariable()] = libsbml.formulaToL3String(ea.getMath())
        rows.append({"id": e.getId() or f"event{i}", "trigger": trig_infix, "assign": assigns})
    return rows


def _classify(rows, params) -> list[EventSpec]:
    specs: list[EventSpec] = []
    rels = {r["id"]: _split_relational(r["trigger"]) for r in rows}
    used: set[str] = set()
    for r in rows:
        eid = r["id"]
        if eid in used:
            continue
        rel = rels[eid]
        actions = {k: _translate(v) for k, v in r["assign"].items()}

        # timed one-shot: time >= T  (or >)
        if rel and rel[0] in ("time", "t") and rel[1] in (">=", ">"):
            specs.append(EventSpec(eid, "ScheduledEvent",
                                   {"time": _resolve(rel[2], params), "actions": actions},
                                   [eid]))
            used.add(eid)
            continue

        # hysteresis pair: x > hi  +  x < lo  on the same watched variable
        if rel and rel[1] == ">":
            x, hi = rel[0], rel[2]
            partner = next((r2 for r2 in rows if r2["id"] not in used and r2["id"] != eid
                            and rels[r2["id"]] and rels[r2["id"]][1] == "<"
                            and rels[r2["id"]][0] == x), None)
            if partner:
                specs.append(EventSpec(
                    f"{eid}+{partner['id']}", "ThresholdSwitch",
                    {"watch": x, "upper": _resolve(hi, params),
                     "lower": _resolve(rels[partner["id"]][2], params),
                     "up_actions": actions,
                     "down_actions": {k: _translate(v) for k, v in partner["assign"].items()}},
                    [eid, partner["id"]]))
                used.add(eid)
                used.add(partner["id"])
                continue

        # fallback: a general guarded event; flag fast/coupled ones for keeping
        notes = []
        if rel and not _NUMERIC.match(rel[2]) and rel[2] not in params:
            notes.append("trigger compares two dynamic variables (fast/coupled)")
        if len(r["assign"]) >= 5:
            notes.append(f"{len(r['assign'])} assignments (measurement-style event)")
        keep = bool(notes)
        specs.append(EventSpec(eid, "GuardedEvent",
                               {"guard": _translate(r["trigger"]), "actions": actions},
                               [eid], recommend_keep=keep,
                               note="; ".join(notes) + (" -> recommend KEEP in engine" if keep else "")))
    return specs


def extract_events(model: str, *, lift: list[str] | None = None) -> ExtractionResult:
    """Extract an SBML model's events into viva-impulse specs + an event-free SBML.

    ``model`` is an SBML file path or an SBML string. ``lift`` is an explicit list of
    SBML event ids to lift; by default every event is lifted except those the classifier
    flags ``recommend_keep``. Returns an :class:`ExtractionResult`.
    """
    libsbml, doc = _read(model)
    m = doc.getModel()
    params = {m.getParameter(i).getId(): m.getParameter(i).getValue()
              for i in range(m.getNumParameters())}
    rows = _event_rows(libsbml, m)
    specs = _classify(rows, params)

    if lift is None:
        lifted = [s for s in specs if not s.recommend_keep]
    else:
        want = set(lift)
        lifted = [s for s in specs if want & set(s.sbml_ids)]
    lift_ids = {i for s in lifted for i in s.sbml_ids}
    kept = [s for s in specs if not (set(s.sbml_ids) & lift_ids)]

    # event-free SBML: remove the lifted events (by index, stable)
    i = 0
    while i < m.getNumEvents():
        if m.getEvent(i).getId() in lift_ids:
            ev = m.removeEvent(i)       # detaches and returns it; do not advance i
            del ev
        else:
            i += 1

    referenced: dict = {}
    for spec in lifted:
        for name in _referenced_params(spec, params):
            referenced[name] = params[name]

    return ExtractionResult(lifted=lifted, kept=kept,
                            eventfree_sbml=libsbml.writeSBMLToString(doc),
                            model_values=referenced)


def _config_text(config: dict) -> str:
    parts: list[str] = []
    for value in config.values():
        if isinstance(value, dict):
            parts.extend(str(v) for v in value.values())
        else:
            parts.append(str(value))
    return " ".join(parts)


def _referenced_params(spec: EventSpec, params: dict) -> list[str]:
    text = _config_text(spec.config)
    return [p for p in params if re.search(rf"\b{re.escape(p)}\b", text)]
