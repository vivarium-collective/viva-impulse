"""Composite-generator tests: registration + a short run of each demo."""
from process_bigraph import Composite, allocate_core, gather_emitter_results
from process_bigraph.emitter import RAMEmitter

from viva_impulse.core import build_core
import viva_impulse.composites  # noqa: F401 — fire generator registration
from viva_impulse.composites import bouncing_ball, thermostat, harvested_logistic


def _run(doc, t):
    core = build_core(allocate_core())
    core.register_link("ram-emitter", RAMEmitter)
    # the generators wire local:RAMEmitter (PascalCase alias) — already registered by pbg
    sim = Composite({"state": doc}, core=core)
    sim.run(t)
    return gather_emitter_results(sim)[("emitter",)]


def test_generators_are_registered():
    from process_bigraph.composite_generator import _REGISTRY
    ids = list(_REGISTRY)
    for name in ("bouncing_ball", "thermostat", "harvested_logistic"):
        assert any(eid.endswith(f".{name}") for eid in ids), f"{name} missing; have {ids[:5]}"


def test_bouncing_ball_runs_and_bounces():
    rows = [r for r in _run(bouncing_ball(height=5.0, restitution=0.8), 3.0) if "x" in r]
    assert min(r["x"] for r in rows) > -1e-6
    vs = [r["v"] for r in rows]
    assert sum(1 for i in range(1, len(vs)) if vs[i - 1] < 0 < vs[i]) >= 2


def test_thermostat_holds_setpoint():
    rows = [r for r in _run(thermostat(target=21.0, band=0.5), 40.0) if "T" in r]
    settled = [r["T"] for r in rows if r["global_time"] > 20.0]
    assert settled and all(19.0 < T < 23.0 for T in settled)


def test_harvested_logistic_sawtooths():
    rows = [r for r in _run(harvested_logistic(period=2.0, harvest_fraction=0.3), 10.0)
            if "N" in r]
    ns = [r["N"] for r in rows]
    assert sum(1 for i in range(1, len(ns)) if ns[i] < ns[i - 1] - 0.5) >= 3
    assert max(ns) < 100.0 * 1.05   # stays bounded by capacity
