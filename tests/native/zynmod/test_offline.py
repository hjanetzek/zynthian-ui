"""zynmod without JACK (offline mode: the test fills the sources' buffers and runs cycles): the
per-sample processing equals the maths at every sample, the table swap happens at a cycle's start,
the fast paths for base and depth, slots and their reuse, the monitor table, a concurrent writer."""

import ctypes
import random
import threading

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]


def fill(r, slot, values):
    buf = r.lib.zynmod_offline_source_buffer(slot)
    arr = np.ctypeslib.as_array(buf, shape=(len(values),))
    arr[:] = np.asarray(values, dtype=np.float32)


def out(r, slot, n):
    buf = r.lib.zynmod_offline_target_buffer(slot)
    return np.ctypeslib.as_array(buf, shape=(n,)).copy()


def test_per_sample_equals_the_maths(offline):
    r = offline
    rng = zynmod.make_range(-1.0, 1.0)
    urng = zynmod.make_range(0.0, 10.0)
    s0 = r.add_cv_source(rng)
    s1 = r.add_cv_source(urng)
    zmap = linear_map(-5.0, 5.0)
    t = r.add_cv_target(zmap, 1.0)
    b0 = r.add_binding(s0, t, 0.3, "exp", "modulate", 0.1, 0.95, rank=0)
    b1 = r.add_binding(s1, t, -0.6, "log", "modulate", 0.0, 1.0, rank=1)
    assert min(s0, s1, t, b0, b1) >= 0
    assert r.commit() == 1          # pending: no cycle ran yet
    n = 1000                        # more than a chunk (256)
    x0 = np.sin(np.arange(n) / 50.0).astype(np.float32)
    x1 = np.linspace(-1, 11, n).astype(np.float32)
    fill(r, s0, x0)
    fill(r, s1, x1)
    assert r.offline_process(n) == 0
    y = out(r, t, n)
    for i in range(n):
        expected = zynmod.evaluate(r.lib, zmap, 1.0, [(float(x0[i]), rng, 0.3, "exp", "modulate", 0.1, 0.95),
                                                      (float(x1[i]), urng, -0.6, "log", "modulate", 0.0, 1.0)])
        assert y[i] == np.float32(expected), i


def test_identity_is_bit_exact(offline):
    """depth 1, linear, base at the bottom, equal ranges: the output is the input"""
    r = offline
    full = float(1 << 24)
    s = r.add_cv_source(zynmod.make_range(0.0, full))
    t = r.add_cv_target(linear_map(0.0, full), 0.0)
    r.add_binding(s, t, 1.0)
    r.commit()
    x = np.arange(100000, 104096, dtype=np.float32)
    fill(r, s, x)
    r.offline_process(4096)
    assert np.array_equal(out(r, t, 4096), x)


def test_swap_at_the_next_cycle_and_fast_paths(offline):
    r = offline
    s = r.add_cv_source(zynmod.make_range(-1.0, 1.0))
    t = r.add_cv_target(linear_map(0.0, 1.0), 0.5)
    r.commit()
    fill(r, s, [1.0] * 64)
    r.offline_process(64)
    assert np.all(out(r, t, 64) == np.float32(0.5))     # a target without bindings: its base
    b = r.add_binding(s, t, 0.25)
    r.offline_process(64)
    assert np.all(out(r, t, 64) == np.float32(0.5))     # not committed: the old table
    r.commit()
    r.offline_process(64)
    assert np.all(out(r, t, 64) == np.float32(0.75))
    r.set_depth(b, -0.5)
    r.offline_process(64)
    assert np.all(out(r, t, 64) == np.float32(0.0))
    r.set_base(t, 0.8)
    r.offline_process(64)
    assert np.all(out(r, t, 64) == np.float32(0.30000001192092896))
    assert r.get_base(t) == 0.8 and r.get_depth(b) == -0.5
    st = r.stats()
    assert st["swaps"] == 2 and st["cycles"] == 5 and st["n_bindings"] == 1 and st["acked_gen"] == st["gen"]


def test_set_mode_and_the_monitor(offline):
    r = offline
    r.set_monitor_interval(64)
    s = r.add_cv_source(zynmod.make_range(0.0, 1.0))
    t = r.add_cv_target(linear_map(-1.0, 1.0), 0.0)
    r.add_binding(s, t, 1.0, "linear", "set", 0.25, 0.75)
    r.commit()
    fill(r, s, [0.0] * 32 + [1.0] * 32 + [0.5] * 64)
    r.offline_process(128)
    y = out(r, t, 128)
    assert y[0] == np.float32(-0.5) and y[40] == np.float32(0.5) and y[127] == np.float32(0.0)
    mon = r.monitor_sources()[s]
    assert mon.active and mon.value == 0.5 and (mon.vmin, mon.vmax) == (0.0, 1.0)
    mt = r.monitor_targets()[t]
    assert mt.active and mt.value == 0.0 and mt.base == 0.0 and mt.pos == 0.5
    # min/max start again after a read with reset
    fill(r, s, [0.25] * 128)
    r.offline_process(128)
    assert (r.monitor_sources()[s].vmin, r.monitor_sources()[s].vmax) == (0.25, 0.5)
    r.offline_process(128)
    assert (r.monitor_sources()[s].vmin, r.monitor_sources()[s].vmax) == (0.25, 0.25)


def test_slots_are_freed_after_the_callback_left_them(offline):
    r = offline
    slots = [r.add_cv_source(zynmod.make_range()) for _ in range(zynmod.MAX_CV_IN)]
    assert slots == list(range(zynmod.MAX_CV_IN))
    assert r.add_cv_source(zynmod.make_range()) < 0      # full
    r.commit()
    r.offline_process(16)
    r.remove_source(3)
    assert r.source_port(3) is None
    r.commit()
    assert r.add_cv_source(zynmod.make_range()) < 0      # a zombie until a cycle ran the new table
    r.offline_process(16)
    assert r.add_cv_source(zynmod.make_range()) == 3
    st = r.stats()
    assert st["n_sources"] == zynmod.MAX_CV_IN


def test_removing_a_source_removes_its_bindings(offline):
    r = offline
    s = r.add_cv_source(zynmod.make_range())
    t = r.add_cv_target(linear_map(0, 1), 0.0)
    r.add_binding(s, t, 0.5)
    r.commit()
    r.offline_process(16)
    r.remove_source(s)
    r.commit()
    r.offline_process(16)
    assert r.stats()["n_bindings"] == 0
    assert r.monitor_targets()[t].active


def test_invalid_arguments(offline):
    r = offline
    assert r.add_cv_source(zynmod.make_range(1.0, 1.0)) == 0      # make_range: an empty range is -1..1
    bad = zynmod.Range(1.0, 1.0, 0, 0)
    assert r.add_cv_source(bad) < 0
    assert r.add_binding(0, 7, 0.5) < 0          # no such target
    t = r.add_cv_target(linear_map(0, 1), 0.0)
    assert r.lib.zynmod_binding(0, t, 0.5, 9, 0, 0.0, 1.0, 0) < 0     # curve
    assert r.lib.zynmod_binding(0, t, 0.5, 0, 0, 0.8, 0.2, 0) < 0     # lo > hi
    assert r.remove_binding(200) < 0 and r.remove_target(31) < 0
    assert r.lib.zynmod_offline_process(100000) < 0


def test_concurrent_configuration(offline):
    """A writer thread reconfigures (slots, commits, base, depth, monitor reads) while cycles run
    (ctypes releases the GIL: both run in C at once). The outputs stay finite, every commit is taken,
    nothing crashes. (The same under ThreadSanitizer: test_stress.py.)"""
    r = offline
    stop = threading.Event()
    errors = []

    def writer():
        rnd = random.Random(5)
        srcs, tgts, binds = [], [], []
        try:
            while not stop.is_set():
                op = rnd.random()
                if op < 0.15 and len(srcs) < 30:
                    s = r.add_cv_source(zynmod.make_range(-1, 1))
                    if s >= 0:
                        srcs.append(s)
                elif op < 0.3 and len(tgts) < 30:
                    t = r.add_cv_target(linear_map(-1, 1), 0.0)
                    if t >= 0:
                        tgts.append(t)
                elif op < 0.5 and srcs and tgts:
                    b = r.add_binding(rnd.choice(srcs), rnd.choice(tgts), rnd.uniform(-1, 1),
                                      rnd.choice(list(zynmod.CURVES)), rnd.choice(list(zynmod.MODES)))
                    if b >= 0:
                        binds.append(b)
                elif op < 0.6 and srcs:
                    s = srcs.pop(rnd.randrange(len(srcs)))
                    r.remove_source(s)
                elif op < 0.7 and tgts:
                    r.remove_target(tgts.pop(rnd.randrange(len(tgts))))
                elif op < 0.8:
                    r.commit()
                elif op < 0.9 and binds:
                    r.set_depth(rnd.choice(binds), rnd.uniform(-1, 1))
                    if tgts:
                        r.set_base(rnd.choice(tgts), rnd.uniform(-1, 1))
                else:
                    r.monitor_sources()
                    r.monitor_targets()
        except Exception as e:      # pragma: no cover
            errors.append(e)

    th = threading.Thread(target=writer)
    th.start()
    try:
        for _ in range(3000):
            assert r.offline_process(256) == 0
    finally:
        stop.set()
        th.join()
    assert not errors
    r.commit()
    r.offline_process(256)
    st = r.stats()
    assert st["acked_gen"] == st["gen"] and st["swaps"] > 10
    for slot in r.monitor_targets():
        y = np.ctypeslib.as_array(r.lib.zynmod_offline_target_buffer(slot), shape=(256,))
        assert np.all(np.isfinite(y))


def test_end_and_restart(zmlib):
    r = zynmod.Renderer(zmlib)
    assert r.start_offline()
    assert not r.start_offline()        # one at a time
    r.add_cv_source(zynmod.make_range())
    r.stop()
    assert not r.running()
    assert r.start_offline()
    assert r.add_cv_source(zynmod.make_range()) == 0
    r.stop()
    assert ctypes.c_int(zmlib.zynmod_commit(0)).value < 0     # not running
