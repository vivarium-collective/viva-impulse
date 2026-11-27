"""Core registration for viva-impulse.

``build_core()`` registers viva-impulse's processes on a process-bigraph core. A plain
``pip install -e .`` makes them auto-discoverable, but the dashboard / runners call this
explicitly so the processes are present regardless of how the editable install was made
(see docs/conventions/discovery.md and the viva-fenics precedent).
"""
from __future__ import annotations

from process_bigraph import allocate_core

from .processes import (
    ExplicitODEProcess,
    GuardedEvent,
    PeriodicEvent,
    ScheduledEvent,
    ThresholdSwitch,
)

_PROCESSES = (
    ExplicitODEProcess,
    GuardedEvent,
    ScheduledEvent,
    ThresholdSwitch,
    PeriodicEvent,
)


def build_core(core=None):
    if core is None:
        core = allocate_core()
    for cls in _PROCESSES:
        core.register_link(cls.__name__, cls)
    return core
