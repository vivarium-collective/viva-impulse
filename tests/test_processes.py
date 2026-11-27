"""Unit tests for the viva-impulse processes: the integrator and each event type."""
import math

from process_bigraph import Composite, allocate_core, gather_emitter_results
from process_bigraph.emitter import RAMEmitter

from viva_impulse.core import build_core
from viva_impulse.processes import (
    ExplicitODEProcess, GuardedEvent, ScheduledEvent, ThresholdSwitch, PeriodicEvent,
)


def _core():
    core = build_core(allocate_core())
    core.register_link("ram-emitter", RAMEmitter)
    return core


def _run(doc, t):
    sim = Composite({"state": doc}, core=_core())
    sim.run(t)
    return gather_emitter_results(sim)[("emitter",)]


def _emitter(emit):
    return {"_type": "step", "address": "local:ram-emitter",
            "config": {"emit": {**emit, "global_time": "float"}},
            "inputs": {**{k: [k] for k in emit}, "global_time": ["global_time"]}}


# ------------------------------------------------------------------ integrator (units)

def test_explicit_ode_exponential_decay():
    """dy/dt = -k y integrates to y0 e^{-k t} — RK4 should match to high accuracy."""
    proc = ExplicitODEProcess(config={"rhs": {"y": "-k*y"}, "params": {"k": 0.5},
                                      "method": "rk4", "substeps": 20}, core=allocate_core())
    # one 1.0-interval update returns the delta; y goes 10 -> 10 e^{-0.5}
    delta = proc.update({"y": 10.0}, interval=1.0)["y"]
    assert abs((10.0 + delta) - 10.0 * math.exp(-0.5)) < 1e-6


def test_explicit_ode_is_a_delta():
    proc = ExplicitODEProcess(config={"rhs": {"y": "1.0"}}, core=allocate_core())
    assert abs(proc.update({"y": 3.0}, interval=2.0)["y"] - 2.0) < 1e-9  # dy=1 over dt=2 -> +2


# ------------------------------------------------------------------ GuardedEvent (bounce)

def test_guarded_event_bounces():
    doc = {
        "ball": {"_type": "process", "address": "local:ExplicitODEProcess",
                 "config": {"rhs": {"x": "v", "v": "-g"}, "params": {"g": 9.8},
                            "method": "rk4", "substeps": 5}, "interval": 0.005,
                 "inputs": {"x": ["x"], "v": ["v"]}, "outputs": {"x": ["x"], "v": ["v"]}},
        "bounce": {"_type": "step", "address": "local:GuardedEvent",
                   "config": {"guard": "x <= 0 and v < 0",
                              "actions": {"v": "-e*v", "x": "0"}, "params": {"e": 0.8}},
                   "inputs": {"global_time": ["global_time"], "x": ["x"], "v": ["v"]},
                   "outputs": {"x": ["x"], "v": ["v"]}},
        "x": 5.0, "v": 0.0, "emitter": _emitter({"x": "float", "v": "float"}),
    }
    rows = [r for r in _run(doc, 3.0) if "x" in r]
    xs = [r["x"] for r in rows]
    vs = [(r["global_time"], r["v"]) for r in rows]
    assert min(xs) > -1e-6                       # floor respected
    bounces = sum(1 for i in range(1, len(vs)) if vs[i - 1][1] < 0 < vs[i][1])
    assert bounces >= 2                          # multiple bounces in 3 s
    # first post-bounce apex ~ (e^2) * drop = 0.64 * 5 = 3.2 m. The initial fall from
    # 5 m finishes at the first bounce (~t=1.01 s), so measure the apex of the arc
    # AFTER the first bounce and before the second (~t=2.6 s).
    apex = max(x for (t, _), x in zip(vs, xs) if 1.1 < t < 2.6)
    assert abs(apex - 3.2) < 0.2


# ------------------------------------------------------------------ ScheduledEvent

def test_scheduled_event_fires_once_at_time():
    doc = {
        "clock": {"_type": "process", "address": "local:ExplicitODEProcess",
                  "config": {"rhs": {"y": "0.0"}}, "interval": 1.0,
                  "inputs": {"y": ["y"]}, "outputs": {"y": ["y"]}},
        "seed": {"_type": "step", "address": "local:ScheduledEvent",
                 "config": {"time": 5.0, "actions": {"y": "100.0"}},
                 "inputs": {"global_time": ["global_time"], "y": ["y"]},
                 "outputs": {"y": ["y"]}},
        "y": 0.0, "emitter": _emitter({"y": "float"}),
    }
    rows = [r for r in _run(doc, 10.0) if "y" in r]
    before = [r["y"] for r in rows if r["global_time"] < 5.0]
    after = [r["y"] for r in rows if r["global_time"] >= 5.0]
    assert max(before) < 1e-9 and min(after) > 99.0      # jumps to 100 at t=5, stays


# ------------------------------------------------------------------ ThresholdSwitch

def test_threshold_switch_hysteresis():
    """Heater holds a temperature inside the hysteresis band."""
    doc = {
        "room": {"_type": "process", "address": "local:ExplicitODEProcess",
                 "config": {"rhs": {"T": "-0.6*(T-5.0) + heat*12.0"}, "method": "rk4",
                            "substeps": 4}, "interval": 0.05,
                 "inputs": {"T": ["T"], "heat": ["heat"]}, "outputs": {"T": ["T"]}},
        "ctl": {"_type": "step", "address": "local:ThresholdSwitch",
                "config": {"watch": "T", "upper": 21.5, "lower": 20.5,
                           "up_actions": {"heat": "0"}, "down_actions": {"heat": "1"}},
                "inputs": {"global_time": ["global_time"], "T": ["T"], "heat": ["heat"]},
                "outputs": {"heat": ["heat"]}},
        "T": 5.0, "heat": 1.0, "emitter": _emitter({"T": "float", "heat": "float"}),
    }
    rows = [r for r in _run(doc, 40.0) if "T" in r]
    settled = [r["T"] for r in rows if r["global_time"] > 20.0]
    assert settled and all(19.5 < T < 22.5 for T in settled)   # held near the band


# ------------------------------------------------------------------ PeriodicEvent

def test_periodic_event_fires_each_period():
    doc = {
        "pop": {"_type": "process", "address": "local:ExplicitODEProcess",
                "config": {"rhs": {"N": "0.8*N*(1-N/100.0)"}, "method": "rk4", "substeps": 4},
                "interval": 0.02, "inputs": {"N": ["N"]}, "outputs": {"N": ["N"]}},
        "harvest": {"_type": "step", "address": "local:PeriodicEvent",
                    "config": {"period": 2.0, "phase": 2.0, "actions": {"N": "N*(1-0.3)"}},
                    "inputs": {"global_time": ["global_time"], "N": ["N"]},
                    "outputs": {"N": ["N"]}},
        "N": 5.0, "emitter": _emitter({"N": "float"}),
    }
    rows = [r for r in _run(doc, 10.0) if "N" in r]
    ns = [(r["global_time"], r["N"]) for r in rows]
    # count downward jumps (harvests): N drops when the event fires
    drops = sum(1 for i in range(1, len(ns)) if ns[i][1] < ns[i - 1][1] - 0.5)
    assert drops >= 3        # ~harvests at t=2,4,6,8
