"""viva-impulse — a vivarium-native hybrid (continuous + discrete-event) simulator.

Discrete events as first-class process-bigraph constructs: an event is a ``Step`` that
watches state (or the clock) and applies an **impulse** — a jump in the continuous state
— coordinated with the continuous core by the engine's own scheduler. Compose the event
Steps with the built-in :class:`ExplicitODEProcess` for self-contained non-stiff demos,
or with a stiff engine (roadrunner / ``viva_tellurium``) for stiff models.

    from viva_impulse import build_core
    from viva_impulse.composites import bouncing_ball   # fires generator registration

Processes: :class:`ExplicitODEProcess` (continuous core) · :class:`GuardedEvent` ·
:class:`ScheduledEvent` · :class:`ThresholdSwitch` · :class:`PeriodicEvent`.
"""
from __future__ import annotations

from .core import build_core
from .processes import (
    ExplicitODEProcess,
    GuardedEvent,
    PeriodicEvent,
    ScheduledEvent,
    ThresholdSwitch,
)
from . import composites  # noqa: F401 — fire @composite_generator registration on import

__all__ = [
    "build_core",
    "ExplicitODEProcess",
    "GuardedEvent",
    "ScheduledEvent",
    "ThresholdSwitch",
    "PeriodicEvent",
    "composites",
]
