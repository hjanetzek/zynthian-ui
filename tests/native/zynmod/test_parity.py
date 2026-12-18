"""zynmod's maths against Python's (docs/zynmod.md "The maths"): for random targets (linear, log,
integer, toggle, enum with ticks, reversed ticks; ranges with negative minimums), random bindings
(depths, curves, "set" and "modulate", limits) and random source values (bipolar and unipolar ranges,
values beyond them), the value the renderer computes equals the one zynthian computes: the
ModulationManager's tick and zynthian_controller.get_send_value() (get_modulated_value, value2pos,
pos2value), with the sources normalised by PortSource.normalise(). Exactly, not approximately: both
compute in double precision with the same operations (libm's log10/pow/sqrt)."""

import random

import pytest

from tests.unit.test_modulation import FakeEngine, World, mod
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

CONTROLLERS = [
    {"value_min": 0.0, "value_max": 1.0, "is_integer": False},
    {"value_min": -1.0, "value_max": 1.0, "is_integer": False},
    {"value_min": -5.0, "value_max": 10.0, "is_integer": False},
    {"value_min": 20.0, "value_max": 20000.0, "is_integer": False},
    {"value_min": 20.0, "value_max": 20000.0, "is_integer": False, "is_logarithmic": True},
    {"value_min": 0.001, "value_max": 1.0, "is_integer": False, "is_logarithmic": True},
    {"value_min": 0, "value_max": 127},
    {"value_min": -12, "value_max": 12},
    {"labels": ["off", "on"]},
    {"labels": ["a", "b", "c", "d", "e"]},
    {"labels": ["hi", "mid", "lo"], "ticks": [100, 50, 0]},
]
SOURCE_RANGES = [None, (-1.0, 1.0), (0.0, 1.0), (0.0, 10.0), (-5.0, 5.0), (-0.5, 2.0)]


def python_value(options, base, bindings):
    """zynthian's value for the target: bindings [(norm, bipolar, depth, curve, mode, lo, hi)]; also
    the controller (for its map) and its base after set_value"""
    world = World()
    engine = FakeEngine()
    proc = world.add(1, engine, ctl=dict(options))
    z = proc.controllers_dict["ctl"]
    z.set_value(base, False)
    base_value = z.value
    m = mod().ModulationManager(world)
    m._start = lambda: None
    for i, (norm, bipolar, depth, curve, mode, lo, hi) in enumerate(bindings):
        s = mod().ModulationSource(f"s{i}", bipolar=bipolar)
        s.push(norm)
        m.register_source(s)
        assert m.add_binding(s.id, z, depth=depth, mode=mode, curve=curve, lo=lo, hi=hi) is not None
    m.tick(1000.0)
    return z, base_value, z.get_send_value(), m.bindings


def random_case(rng):
    options = rng.choice(CONTROLLERS)
    n = rng.choice((1, 1, 2, 3))
    bindings = []
    for _ in range(n):
        srange = rng.choice(SOURCE_RANGES)
        vmin, vmax = srange or (-1.0, 1.0)
        span = vmax - vmin
        raw = rng.choice((vmin, vmax, (vmin + vmax) / 2, rng.uniform(vmin - 0.2 * span, vmax + 0.2 * span),
                          rng.uniform(vmin, vmax), rng.uniform(vmin, vmax)))
        depth = rng.choice((1.0, -1.0, 0.0, 0.5, rng.uniform(-1, 1), rng.uniform(-1, 1)))
        curve = rng.choice(("linear", "exp", "log"))
        mode = "set" if rng.random() < 0.2 else "modulate"
        if rng.random() < 0.7:
            lo, hi = 0.0, 1.0
        else:
            lo, hi = sorted((rng.random(), rng.random()))
        bindings.append((srange, raw, depth, curve, mode, lo, hi))
    return options, bindings


def check(lib, options, base, bindings):
    norms = []
    for srange, raw, *_ in bindings:
        ps = mod().PortSource("proc:9:x", "cv", 9, "x", srange)
        norms.append((ps.normalise(raw), ps.bipolar))
    z, base_value, expected, made = python_value(
        options, base, [(n, bp, d, c, mo, lo, hi) for (n, bp), (_, _, d, c, mo, lo, hi) in zip(norms, bindings)])
    # the bindings as the manager made them (depth and limits clamped)
    cases = []
    for (srange, raw, *_), b in zip(bindings, made):
        vmin, vmax = srange or (None, None)
        cases.append((raw, zynmod.make_range(vmin, vmax), b.depth, b.curve, b.mode, b.lo, b.hi))
    got = zynmod.evaluate(lib, zynmod.map_of(z), base_value, cases)
    assert got == float(expected), (options, base_value, bindings, got, expected)


def test_no_range_is_the_base(zmlib):
    """A controller without a range (Python refuses bindings to it): the base, whatever the bindings"""
    zmap = zynmod.Map()
    zmap.vmin = zmap.vmax = zmap.vmid = 3.0
    zmap.kind = zynmod.MAP_FIXED
    rng = zynmod.make_range()
    assert zynmod.evaluate(zmlib, zmap, 3.0, [(0.5, rng, 1.0, "linear", "modulate", 0.0, 1.0)]) == 3.0


def test_normalisation(zmlib):
    rng = random.Random(1)
    for _ in range(2000):
        srange = rng.choice(SOURCE_RANGES)
        vmin, vmax = srange or (-1.0, 1.0)
        raw = rng.uniform(vmin - 1, vmax + 1)
        ps = mod().PortSource("proc:9:x", "cv", 9, "x", srange)
        r = zynmod.make_range(*(srange or (None, None)))
        assert zmlib.zynmod_normalise(r, raw) == ps.normalise(raw)


def test_value_mappings(zmlib):
    """value2pos / pos2value of every controller kind"""
    rng = random.Random(2)
    for options in CONTROLLERS:
        z = python_value(options, 0, [])[0]
        zmap = zynmod.map_of(z)
        if zmap.kind == zynmod.MAP_FIXED:
            continue
        for _ in range(300):
            pos = rng.choice((0.0, 1.0, 0.5, rng.random()))
            assert zmlib.zynmod_pos2value(zmap, pos) == float(z.pos2value(pos)), (options, pos)
            value = rng.uniform(z.value_min - 1, z.value_max + 1)
            assert zmlib.zynmod_value2pos(zmap, value) == z.value2pos(value), (options, value)


@pytest.mark.parametrize("seed", range(8))
def test_random_bindings(zmlib, seed):
    rng = random.Random(seed)
    for _ in range(500):
        options, bindings = random_case(rng)
        z = python_value(options, 0, [])[0]
        if z.ticks:
            base = rng.choice(z.ticks)
        else:
            base = rng.uniform(z.value_min, z.value_max) if z.value_range else z.value_min
        check(zmlib, options, base, bindings)


@pytest.mark.parametrize("curve", ["linear", "exp", "log"])
@pytest.mark.parametrize("srange", [(-1.0, 1.0), (0.0, 1.0)])
def test_sweep_of_a_source(zmlib, curve, srange):
    """A source swept over its range, all depths in steps, on a linear and a log target"""
    for options in (CONTROLLERS[2], CONTROLLERS[4], CONTROLLERS[6]):
        for depth in [i / 8 for i in range(-8, 9)]:
            for k in range(41):
                raw = srange[0] + (srange[1] - srange[0]) * k / 40
                check(zmlib, options, options.get("value_min", 0) + 1, [(srange, raw, depth, curve, "modulate", 0.0, 1.0)])
