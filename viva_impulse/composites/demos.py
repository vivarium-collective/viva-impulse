"""Self-contained hybrid-system demos — the built-in ODE core + one event type each.

These show viva-impulse running on its own (no external engine): a continuous
:class:`~viva_impulse.processes.ExplicitODEProcess` coupled to a discrete event via the
engine's scheduler. Each generator is a reusable module parameterized by its knobs.
"""
from __future__ import annotations

from process_bigraph.composite_generator import composite_generator

from viva_impulse.core import build_core


def _emitter(emit: dict) -> dict:
    return {
        "_type": "step",
        "address": "local:RAMEmitter",
        "config": {"emit": {**emit, "global_time": "float"}},
        "inputs": {**{k: [k] for k in emit}, "global_time": ["global_time"]},
    }


@composite_generator(
    name="bouncing_ball",
    description="Canonical hybrid system: a free-fall ODE core plus a GuardedEvent floor "
                "bounce (velocity reversal scaled by restitution). Shows an event impulse "
                "jumping the continuous state at a state-triggered condition.",
    parameters={
        "height": {"type": "float", "default": 5.0, "description": "Initial drop height (m)"},
        "restitution": {"type": "float", "default": 0.8,
                        "description": "Coefficient of restitution (0..1)"},
        "gravity": {"type": "float", "default": 9.8, "description": "Gravitational accel (m/s^2)"},
        "interval": {"type": "float", "default": 0.005, "description": "Seconds per update"},
    },
    core_extensions=[build_core],
    default_n_steps=600,
)
def bouncing_ball(core=None, *, height: float = 5.0, restitution: float = 0.8,
                  gravity: float = 9.8, interval: float = 0.005) -> dict:
    return {
        "ball": {
            "_type": "process", "address": "local:ExplicitODEProcess",
            "config": {"rhs": {"x": "v", "v": "-g"}, "params": {"g": gravity},
                       "method": "rk4", "substeps": 5},
            "interval": interval,
            "inputs": {"x": ["x"], "v": ["v"]}, "outputs": {"x": ["x"], "v": ["v"]},
        },
        "bounce": {
            "_type": "step", "address": "local:GuardedEvent",
            "config": {"guard": "x <= 0 and v < 0",
                       "actions": {"v": "-restitution * v", "x": "0"},
                       "params": {"restitution": restitution}},
            "inputs": {"global_time": ["global_time"], "x": ["x"], "v": ["v"]},
            "outputs": {"x": ["x"], "v": ["v"]},
        },
        "x": float(height), "v": 0.0,
        "emitter": _emitter({"x": "float", "v": "float"}),
    }


@composite_generator(
    name="thermostat",
    description="Newtonian cooling ODE plus a ThresholdSwitch thermostat: a hysteresis band "
                "toggles the heater on below (target-band) and off above (target+band). Shows "
                "a two-threshold hysteresis mode-switch driving a continuous process.",
    parameters={
        "target": {"type": "float", "default": 21.0, "description": "Target temperature (C)"},
        "band": {"type": "float", "default": 0.5, "description": "Hysteresis half-band (C)"},
        "ambient": {"type": "float", "default": 5.0, "description": "Outside temperature (C)"},
        "interval": {"type": "float", "default": 0.05, "description": "Seconds per update"},
    },
    core_extensions=[build_core],
    default_n_steps=800,
)
def thermostat(core=None, *, target: float = 21.0, band: float = 0.5,
               ambient: float = 5.0, interval: float = 0.05) -> dict:
    return {
        "room": {
            "_type": "process", "address": "local:ExplicitODEProcess",
            # dT/dt = -k*(T - ambient) + heat*power   (heat is the on/off mode store)
            "config": {"rhs": {"T": "-k*(T - ambient) + heat*power"},
                       "params": {"k": 0.6, "ambient": ambient, "power": 12.0},
                       "method": "rk4", "substeps": 4},
            "interval": interval,
            "inputs": {"T": ["T"], "heat": ["heat"]}, "outputs": {"T": ["T"]},
        },
        "controller": {
            "_type": "step", "address": "local:ThresholdSwitch",
            "config": {"watch": "T", "upper": target + band, "lower": target - band,
                       "up_actions": {"heat": "0"}, "down_actions": {"heat": "1"},
                       "start_mode": 0},
            "inputs": {"global_time": ["global_time"], "T": ["T"], "heat": ["heat"]},
            "outputs": {"heat": ["heat"]},
        },
        "T": float(ambient), "heat": 1.0,
        "emitter": _emitter({"T": "float", "heat": "float"}),
    }


@composite_generator(
    name="harvested_logistic",
    description="Logistic-growth ODE plus a PeriodicEvent harvest: every period a fixed "
                "fraction of the population is removed. Shows a recurring (clock-driven) "
                "impulse — sawtooth dynamics on a continuous growth core.",
    parameters={
        "rate": {"type": "float", "default": 0.8, "description": "Intrinsic growth rate r"},
        "capacity": {"type": "float", "default": 100.0, "description": "Carrying capacity K"},
        "harvest_fraction": {"type": "float", "default": 0.3,
                             "description": "Fraction removed each harvest (0..1)"},
        "period": {"type": "float", "default": 2.0, "description": "Harvest period"},
        "interval": {"type": "float", "default": 0.02, "description": "Seconds per update"},
    },
    core_extensions=[build_core],
    default_n_steps=1000,
)
def harvested_logistic(core=None, *, rate: float = 0.8, capacity: float = 100.0,
                       harvest_fraction: float = 0.3, period: float = 2.0,
                       interval: float = 0.02) -> dict:
    return {
        "pop": {
            "_type": "process", "address": "local:ExplicitODEProcess",
            "config": {"rhs": {"N": "r * N * (1 - N / K)"},
                       "params": {"r": rate, "K": capacity}, "method": "rk4", "substeps": 4},
            "interval": interval,
            "inputs": {"N": ["N"]}, "outputs": {"N": ["N"]},
        },
        "harvest": {
            "_type": "step", "address": "local:PeriodicEvent",
            "config": {"period": period, "phase": period,
                       "actions": {"N": "N * (1 - f)"}, "params": {"f": harvest_fraction}},
            "inputs": {"global_time": ["global_time"], "N": ["N"]},
            "outputs": {"N": ["N"]},
        },
        "N": 5.0,
        "emitter": _emitter({"N": "float"}),
    }
