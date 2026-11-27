"""SBML-event extraction: translate an SBML model's events into viva-impulse specs."""
import pytest

libsbml = pytest.importorskip("libsbml")

from viva_impulse.extract import extract_events


def _model_with_events():
    """A small SBML L3V2 model: a timed event, a hysteresis pair, and a multi-assignment
    'measurement' event — one of each class the extractor recognises."""
    doc = libsbml.SBMLDocument(3, 2)
    m = doc.createModel()
    m.setId("test")
    for pid, val in [("x", 0.0), ("hi", 10.0), ("lo", 1.0), ("y", 0.0), ("mode", 0.0),
                     ("a", 0.0), ("b", 0.0), ("c", 0.0), ("d", 0.0), ("e", 0.0)]:
        p = m.createParameter(); p.setId(pid); p.setValue(val); p.setConstant(False)

    def add_event(eid, trigger, assigns):
        e = m.createEvent(); e.setId(eid)
        tr = e.createTrigger(); tr.setInitialValue(False); tr.setPersistent(True)
        tr.setMath(libsbml.parseL3Formula(trigger))
        for var, expr in assigns.items():
            ea = e.createEventAssignment(); ea.setVariable(var)
            ea.setMath(libsbml.parseL3Formula(expr))

    add_event("E_timed", "time >= 5", {"y": "10"})
    add_event("E_on", "x > hi", {"mode": "1"})
    add_event("E_off", "x < lo", {"mode": "0"})
    add_event("E_measure", "x > 3", {"a": "1", "b": "2", "c": "3", "d": "4", "e": "5"})
    return libsbml.writeSBMLToString(doc)


def test_extracts_the_three_event_classes():
    res = extract_events(_model_with_events())
    by_kind = {s.kind: s for s in res.lifted}

    # timed one-shot
    assert "ScheduledEvent" in by_kind
    sched = by_kind["ScheduledEvent"]
    assert sched.config["time"] == 5.0
    assert sched.config["actions"] == {"y": "10"}

    # hysteresis pair merged into one switch
    assert "ThresholdSwitch" in by_kind
    sw = by_kind["ThresholdSwitch"]
    assert sw.config["watch"] == "x"
    assert sw.config["upper"] == 10.0 and sw.config["lower"] == 1.0
    assert sw.config["up_actions"] == {"mode": "1"}
    assert sw.config["down_actions"] == {"mode": "0"}
    assert set(sw.sbml_ids) == {"E_on", "E_off"}


def test_measurement_event_is_recommended_kept():
    res = extract_events(_model_with_events())
    kept_ids = {i for s in res.kept for i in s.sbml_ids}
    assert "E_measure" in kept_ids               # 5 assignments -> recommend keep
    assert all("E_measure" not in s.sbml_ids for s in res.lifted)


def test_eventfree_sbml_drops_only_lifted_events():
    res = extract_events(_model_with_events())
    m2 = libsbml.readSBMLFromString(res.eventfree_sbml).getModel()
    remaining = {m2.getEvent(i).getId() for i in range(m2.getNumEvents())}
    assert remaining == {"E_measure"}            # the kept one stays; lifted removed


def test_explicit_lift_overrides_the_default():
    # lift only the timed event; keep the rest (including the hysteresis pair)
    res = extract_events(_model_with_events(), lift=["E_timed"])
    assert [s.kind for s in res.lifted] == ["ScheduledEvent"]
    kept_ids = {i for s in res.kept for i in s.sbml_ids}
    assert {"E_on", "E_off", "E_measure"} <= kept_ids
    m2 = libsbml.readSBMLFromString(res.eventfree_sbml).getModel()
    assert m2.getNumEvents() == 3                 # only E_timed removed


def test_time_symbol_rewritten_to_global_time():
    res = extract_events(_model_with_events())
    # a guard referencing time would be rewritten; here check the translator directly
    from viva_impulse.extract import _translate
    assert _translate("time >= infectionStart") == "global_time >= infectionStart"
    assert _translate("x + time * 2") == "x + global_time * 2"
