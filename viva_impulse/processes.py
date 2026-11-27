"""viva-impulse processes: a vivarium-native hybrid (continuous + discrete-event) simulator.

Most SBML/ODE tools bury discrete events inside the integrator's root-finder, opaque
to the composition engine. viva-impulse makes the events **first-class process-bigraph
constructs** instead: each event is a ``Step`` that watches state (or the clock) and,
when its trigger fires, applies an **impulse** — a jump in the continuous state — which
the engine's scheduler coordinates with the continuous core. That is the whole idea:
use the bigraph engine's own event-driven machinery for the discrete layer, so events
are explicit, composable, and swappable.

Two ingredients:

* **The continuous core** — :class:`ExplicitODEProcess`, a small explicit (RK4/Euler)
  integrator for non-stiff systems, so viva-impulse runs self-contained demos on its own.
  For stiff models, compose these event Steps with a stiff engine (roadrunner /
  ``viva_tellurium``) instead — the event layer is engine-agnostic.
* **The events** — :class:`GuardedEvent` (fire on a guard ``false -> true`` edge),
  :class:`ScheduledEvent` (one-shot at a time), :class:`ThresholdSwitch` (hysteresis
  mode toggle), :class:`PeriodicEvent` (recurring). All share one action mechanism:
  an action is ``{state_var: expression}``; on firing the event emits ``new - current``
  as a delta, so the jump composes additively on the shared float store.

Expressions are evaluated over the current state plus the event's ``params`` with a
math-only namespace (no builtins). An event auto-wires its input ports by scanning the
identifiers in its guard/action expressions — you never list ports by hand.
"""
from __future__ import annotations

import keyword
import math
import re
from typing import Any, Callable

from process_bigraph import Process, Step

def _piecewise(*args: Any) -> float:
    """SBML-style piecewise: ``piecewise(v1, c1, v2, c2, ..., default)``.

    Returns the first value ``vi`` whose condition ``ci`` is true; a trailing lone
    argument is the default (returned when no condition holds). Lets event/action
    expressions extracted from SBML (which use ``piecewise``) evaluate unchanged.
    """
    i = 0
    while i + 1 < len(args):
        if args[i + 1]:
            return args[i]
        i += 2
    return args[i] if i < len(args) else 0.0


# Math-only evaluation namespace (no builtins reachable from expressions).
_MATH: dict[str, Any] = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
_MATH.update({"abs": abs, "min": min, "max": max, "pow": pow, "True": True, "False": False,
              "piecewise": _piecewise})

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_RESERVED = set(_MATH) | set(keyword.kwlist) | {"and", "or", "not", "in", "is"}


def _evaluate(expr: Any, state: dict, params: dict) -> float:
    """Evaluate an action/guard expression to a float. ``expr`` may be a Python
    callable ``(state, params) -> value`` or a string expression over state+params."""
    if callable(expr):
        return float(expr(state, params))
    namespace = {**_MATH, **params, **{k: float(v) for k, v in state.items()}}
    return float(eval(expr, {"__builtins__": {}}, namespace))  # noqa: S307 — math-only ns


def _identifiers(*exprs: Any, params: dict | None = None) -> list[str]:
    """State variables referenced by the given string expressions (identifiers that
    are not math names, keywords, or params). Callables are skipped — a callable event
    must declare its reads via ``reads`` in config."""
    params = params or {}
    found: set[str] = set()
    for expr in exprs:
        if isinstance(expr, str):
            found.update(t for t in _IDENT.findall(expr)
                         if t not in _RESERVED and t not in params)
    return sorted(found)


# --------------------------------------------------------------------------- continuous

class ExplicitODEProcess(Process):
    """Small explicit (RK4 or forward-Euler) integrator for a non-stiff ODE system.

    The built-in continuous core for self-contained viva-impulse demos. The model is
    declared as ``rhs = {state_var: dy/dt expression}`` over the state plus ``params``.
    Each ``update(interval)`` integrates the system over the interval (with
    ``substeps`` internal steps) and returns per-variable **deltas**, so the result
    composes additively with any event impulse on the same store.

    For stiff models (e.g. the biogears sepsis core) do NOT use this — compose the
    viva-impulse event Steps with a stiff engine (roadrunner / viva_tellurium). This
    integrator is explicit and will be unstable on stiff dynamics.
    """

    config_schema = {
        "rhs": "map[string,string]",
        "params": {"_type": "map[string,float]", "_default": {}},
        "method": {"_type": "string", "_default": "rk4"},   # "rk4" | "euler"
        "substeps": {"_type": "integer", "_default": 10},
    }

    def describe(self):
        return {
            "summary": "Explicit RK4/Euler integrator for a non-stiff ODE system declared "
                       "as {state_var: dy/dt expression}.",
            "description": (
                "viva-impulse's built-in continuous core. Integrates the declared ODEs "
                "over each interval and emits per-variable deltas that compose additively "
                "with discrete-event impulses on the same stores. Explicit method — for "
                "stiff systems compose the event Steps with a stiff engine instead."),
            "ports": {v: f"state variable {v} (bare float; model-defined units), additive delta"
                      for v in self.config.get("rhs", {})},
        }

    def _state_vars(self) -> list[str]:
        return list(self.config["rhs"])

    def _input_vars(self) -> list[str]:
        """External (non-integrated) variables the rhs reads — e.g. a control signal a
        sibling event/process writes. Identifiers in the rhs expressions that are not
        integrated states and not params. Held constant over the interval."""
        states = set(self._state_vars())
        refs = _identifiers(*self.config["rhs"].values(), params=self.config.get("params", {}))
        extra = self.config.get("reads", []) or []
        return sorted((set(refs) | set(extra)) - states)

    def inputs(self):
        return {v: "float" for v in self._state_vars() + self._input_vars()}

    def outputs(self):
        return {v: "float" for v in self._state_vars()}

    def _deriv(self, y: dict, ext: dict) -> dict:
        params = self.config.get("params", {})
        env = {**ext, **y}
        return {v: _evaluate(expr, env, params) for v, expr in self.config["rhs"].items()}

    def update(self, state, interval):
        y = {v: float(state[v]) for v in self._state_vars()}
        ext = {v: float(state[v]) for v in self._input_vars() if v in state}
        n = max(1, int(self.config["substeps"]))
        h = interval / n
        euler = self.config["method"] == "euler"
        for _ in range(n):
            if euler:
                k = self._deriv(y, ext)
                y = {v: y[v] + h * k[v] for v in y}
            else:
                k1 = self._deriv(y, ext)
                k2 = self._deriv({v: y[v] + 0.5 * h * k1[v] for v in y}, ext)
                k3 = self._deriv({v: y[v] + 0.5 * h * k2[v] for v in y}, ext)
                k4 = self._deriv({v: y[v] + h * k3[v] for v in y}, ext)
                y = {v: y[v] + (h / 6.0) * (k1[v] + 2 * k2[v] + 2 * k3[v] + k4[v]) for v in y}
        return {v: y[v] - float(state[v]) for v in self._state_vars()}


# --------------------------------------------------------------------------- events

class _ImpulseStep(Step):
    """Base for discrete events. Subclasses decide WHEN to fire; this class decides
    WHAT firing does: evaluate each action expression to its new value and emit
    ``new - current`` as a delta, so the jump lands correctly on an additive store."""

    def _actions(self) -> dict:
        return self.config.get("actions", {})

    def _action_vars(self) -> list[str]:
        return list(self._actions())

    def _read_vars(self) -> list[str]:
        """Extra state vars the event reads (guard/threshold) beyond its action targets."""
        return []

    def _all_read_vars(self) -> list[str]:
        declared = set(self.config.get("reads", [])) if self.config.get("reads") else set()
        auto = set(_identifiers(*self._actions().values(),
                                params=self.config.get("params", {})))
        return sorted(set(self._action_vars()) | set(self._read_vars()) | declared | auto)

    def inputs(self):
        return {"global_time": "float", **{v: "float" for v in self._all_read_vars()}}

    def outputs(self):
        return {v: "float" for v in self._action_vars()}

    def _fire(self, state, actions: dict | None = None) -> dict:
        actions = self._actions() if actions is None else actions
        params = self.config.get("params", {})
        return {var: _evaluate(expr, state, params) - float(state[var])
                for var, expr in actions.items()}


class GuardedEvent(_ImpulseStep):
    """Fire ``actions`` on each ``false -> true`` edge of a boolean ``guard`` expression.

    The general state-conditioned event. A bouncing ball is ``guard="x <= 0 and v < 0"``,
    ``actions={"v": "-restitution * v", "x": "0"}``. Set ``repeat=false`` for a one-shot.
    """

    config_schema = {
        "guard": "string",
        "actions": "map[string,string]",
        "params": {"_type": "map[string,float]", "_default": {}},
        "reads": {"_type": "list[string]", "_default": []},
        "repeat": {"_type": "boolean", "_default": True},
    }

    def _read_vars(self):
        return _identifiers(self.config["guard"], params=self.config.get("params", {}))

    def update(self, state):
        armed = getattr(self, "_armed", True)   # armed = ready to fire on next rising edge
        fired_once = getattr(self, "_fired_once", False)
        params = self.config.get("params", {})
        guard_true = bool(_evaluate(self.config["guard"], state, params))
        out: dict = {}
        if guard_true and armed and not (fired_once and not self.config["repeat"]):
            out = self._fire(state)
            self._fired_once = True
            self._armed = False          # disarm until guard goes false again (edge, not level)
        elif not guard_true:
            self._armed = True
        return out


class ScheduledEvent(_ImpulseStep):
    """One-shot: apply ``actions`` the first time ``global_time >= time``.

    The timed-intervention event — e.g. biogears ``E_infect`` (seed the infection at
    ``infectionStart``): ``time=infection_start``, ``actions={"PT": "seed", "TLR": "1"}``.
    """

    config_schema = {
        "time": {"_type": "float", "_default": 0.0},
        "actions": "map[string,string]",
        "params": {"_type": "map[string,float]", "_default": {}},
    }

    def update(self, state):
        if getattr(self, "_fired", False):
            return {}
        if float(state["global_time"]) >= float(self.config["time"]):
            self._fired = True
            return self._fire(state)
        return {}


class ThresholdSwitch(_ImpulseStep):
    """Hysteresis mode toggle on a watched variable.

    Rises to mode 1 (applies ``up_actions``) when ``watch > upper``; falls to mode 0
    (applies ``down_actions``) when ``watch < lower``. The two-threshold band gives
    hysteresis — e.g. biogears ``E_tlrOn``/``E_tlrOff``: ``watch="PT"``,
    ``upper=pUpper``, ``lower=pLower``, ``up_actions={"TLR": "1"}``, ``down_actions={"TLR": "0"}``.
    """

    config_schema = {
        "watch": "string",
        "upper": {"_type": "float", "_default": 1.0},
        "lower": {"_type": "float", "_default": 0.0},
        "up_actions": {"_type": "map[string,string]", "_default": {}},
        "down_actions": {"_type": "map[string,string]", "_default": {}},
        "params": {"_type": "map[string,float]", "_default": {}},
        "start_mode": {"_type": "integer", "_default": 0},
    }

    def _actions(self):
        # union, so _action_vars()/outputs() cover both directions
        return {**self.config.get("up_actions", {}), **self.config.get("down_actions", {})}

    def _read_vars(self):
        return [self.config["watch"]]

    def update(self, state):
        mode = getattr(self, "_mode", int(self.config["start_mode"]))
        x = float(state[self.config["watch"]])
        if mode == 0 and x > float(self.config["upper"]):
            self._mode = 1
            return self._fire(state, self.config.get("up_actions", {}))
        if mode == 1 and x < float(self.config["lower"]):
            self._mode = 0
            return self._fire(state, self.config.get("down_actions", {}))
        self._mode = mode
        return {}


class PeriodicEvent(_ImpulseStep):
    """Recurring: apply ``actions`` every ``period``, starting at ``phase``.

    The clock/dosing event — e.g. a fixed-interval drug bolus or a sampling tick.
    """

    config_schema = {
        "period": {"_type": "float", "_default": 1.0},
        "phase": {"_type": "float", "_default": 0.0},
        "actions": "map[string,string]",
        "params": {"_type": "map[string,float]", "_default": {}},
    }

    def update(self, state):
        t = float(state["global_time"])
        nxt = getattr(self, "_next", float(self.config["phase"]))
        if t >= nxt:
            out = self._fire(state)
            period = float(self.config["period"])
            while nxt <= t:
                nxt += max(period, 1e-12)
            self._next = nxt
            return out
        self._next = nxt
        return {}
