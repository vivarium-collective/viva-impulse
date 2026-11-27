# viva-impulse

A **vivarium-native hybrid simulator**: continuous dynamics coupled to **discrete events
as first-class [process-bigraph](https://github.com/vivarium-collective/process-bigraph)
constructs**.

Most ODE/SBML tools bury discrete events inside the integrator's root-finder — opaque to
the composition engine, and expensive when they fire often. viva-impulse flips that: an
event is a process-bigraph **`Step`** that watches state (or the clock) and applies an
**impulse** — a jump in the continuous state — which the engine's own scheduler
coordinates with the continuous core. Events become **explicit, composable, and
swappable**: you can change an intervention, add a controller, or retime a dose without
touching the model.

```
model = continuous core  +  { events }
        └ ExplicitODEProcess (built-in, non-stiff)      ┐ coordinated by
          or a stiff engine (roadrunner / viva_tellurium) ┘ Composite.run
        └ GuardedEvent · ScheduledEvent · ThresholdSwitch · PeriodicEvent
```

## Install

```bash
pip install viva-impulse          # once released
# or, from a checkout:
pip install -e .
```

Requires `process-bigraph` and `bigraph-schema` (installed automatically).

## Quick start — a bouncing ball

The canonical hybrid system: free-fall ODE + a floor bounce (a velocity reversal that
*jumps* the state when the ball hits the ground).

```python
from process_bigraph import Composite, gather_emitter_results
from viva_impulse import build_core
from viva_impulse.composites import bouncing_ball

sim = Composite({"state": bouncing_ball(height=5.0, restitution=0.8)}, core=build_core())
sim.run(3.0)
rows = gather_emitter_results(sim)[("emitter",)]
# the ball bounces: v reverses at x=0, each apex scaled by restitution^2
```

## The pieces

| Process | Role |
|---|---|
| **`ExplicitODEProcess`** | Built-in RK4/Euler integrator — the continuous core for non-stiff demos. Model = `{state_var: dy/dt expression}`. For **stiff** models, compose the events with a stiff engine instead (roadrunner / `viva_tellurium`); the event layer is engine-agnostic. |
| **`GuardedEvent`** | Fire `actions` on each `false → true` edge of a boolean `guard` (e.g. `"x <= 0 and v < 0"`). The general state-conditioned event. |
| **`ScheduledEvent`** | One-shot: apply `actions` the first time `global_time >= time`. The timed intervention. |
| **`ThresholdSwitch`** | Hysteresis mode toggle — rise past `upper`, fall below `lower` — driving `up_actions`/`down_actions`. |
| **`PeriodicEvent`** | Recurring: apply `actions` every `period` (clocks, dosing). |

An **action** is `{state_var: expression}`; on firing the event emits `new − current` as a
delta, so the jump composes additively on the shared float store. Events **auto-wire their
input ports** by scanning the identifiers in their guard/action expressions.

## Demos (composite generators, shown in the dashboard Composites tab)

- **`bouncing_ball`** — free-fall + `GuardedEvent` bounce.
- **`thermostat`** — Newtonian cooling + `ThresholdSwitch` hysteresis heater.
- **`harvested_logistic`** — logistic growth + `PeriodicEvent` harvest (sawtooth).

## Why

The design rule: **lift an event to the composition layer when its timescale separates
from the continuous core** — interventions, slow mode-switches, control, cross-model
coupling. Keep a fast, tightly-coupled event (e.g. a per-beat cardiac event) inside the
stiff engine, or reduce it there. viva-impulse is the home for the first kind: the
discrete layer, made explicit and reusable.

## License

Apache-2.0.
