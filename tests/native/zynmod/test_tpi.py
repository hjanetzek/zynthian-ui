"""zynmod's ring targets (docs/zynmod.md "Phase 2"), offline (no JACK): the renderer writes jalv's
automation ring (tpi.h, the renderer's ring TPI_SLOT_RENDERER) in a memfd area made here, and a fake
reader plays jalv's part (attached: n_targets; a cycle: reader_alive + 1, the records read).

- per cycle a SET of the value at the first frame and a RAMP to the value at the last one,
  frame-stamped (TPI_FRAMES), due in the same cycle with the order edge and one period later
  without; nothing while the value holds (after the settling time);
- discrete targets: SETs at the frames the value changes; log targets: TPI_LOG ramps;
- the values are the C maths (zynmod_eval) at those frames: the parity of phase 1 holds;
- the ring is claimed by the renderer only (one writer per ring), and a second claim fails;
- a reader that isn't attached or stops counting isn't written to; it gets everything again;
- a full ring: the records lost are counted and everything is sent again;
- a removed target: a SET of its base and a RELEASE; zynmod_end: the same, ASAP."""

import mmap
import os
import struct

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

TPI_MAGIC, TPI_VERSION, TPI_WRITERS = 0x31495054, 1, 4
SET, RAMP, RELEASE = 1, 2, 3
ASAP, FRAMES, LOG = 1, 2, 4
HEADER, RING, RECORD = 64, 64, 32
RENDERER = 1
FULL = float(1 << 24)
RATE = 48000
SETTLE = RATE * zynmod.TPI_SETTLE_MS // 1000


class FakeJalv:
    """An automation area (tpi.h v1 in a memfd) and its reader"""

    def __init__(self, capacity=1024, n_targets=4):
        self.capacity = capacity
        self.size = HEADER + RING * TPI_WRITERS + TPI_WRITERS * capacity * RECORD
        self.fd = os.memfd_create("zynmod-test-tpi", 0)
        os.ftruncate(self.fd, self.size)
        self.mem = mmap.mmap(self.fd, self.size)
        struct.pack_into("<5I", self.mem, 0, TPI_MAGIC, TPI_VERSION, HEADER + RING * TPI_WRITERS, RECORD, self.size)
        for i in range(TPI_WRITERS):
            struct.pack_into("<II", self.mem, HEADER + RING * i + 24, capacity,
                             HEADER + RING * TPI_WRITERS + i * capacity * RECORD)
        self.records = []
        if n_targets:
            self.attach(n_targets)

    def attach(self, n_targets):
        struct.pack_into("<I", self.mem, 20, n_targets)

    def ring(self, field, slot=RENDERER):
        names = ("claimed", "write_idx", "read_idx", "dropped", "late", "applied")
        return struct.unpack_from("<I", self.mem, HEADER + RING * slot + 4 * names.index(field))[0]

    def cycle(self, read=True, frame=None, nframes=None):
        """One reader cycle: its counter, and the renderer ring's records (appended to self.records).
        With frame and nframes only those due before the cycle's end, as jalv reads them (a ring is
        read in order: the first one due later stops it)"""
        alive = struct.unpack_from("<I", self.mem, 24)[0]
        struct.pack_into("<I", self.mem, 24, (alive + 1) & 0xFFFFFFFF)
        if not read:
            return []
        base = HEADER + RING * RENDERER
        w, r = struct.unpack_from("<II", self.mem, base + 4)
        roff = struct.unpack_from("<I", self.mem, base + 28)[0]
        out = []
        while r != w:
            t_us, t_frames, kind, flags, target, value, dur_us, tag = struct.unpack_from(
                "<QIHHIfII", self.mem, roff + (r & (self.capacity - 1)) * RECORD)
            if frame is not None and not flags & ASAP:
                due = (t_frames - frame + (1 << 31)) % (1 << 32) - (1 << 31)
                if due >= nframes:
                    break
            out.append({"t": t_frames, "kind": kind, "flags": flags, "target": target, "value": value,
                        "dur_us": dur_us})
            r = (r + 1) & 0xFFFFFFFF
        struct.pack_into("<I", self.mem, base + 8, r)
        self.records.extend(out)
        return out

    def close(self):
        self.mem.close()
        os.close(self.fd)


@pytest.fixture
def jalv():
    j = FakeJalv()
    yield j
    j.close()


def fill(r, slot, values):
    buf = r.lib.zynmod_offline_source_buffer(slot)
    np.ctypeslib.as_array(buf, shape=(len(values),))[:] = np.asarray(values, dtype=np.float32)


def identity(r, jalv, edge=1, control=0, flags=0):
    """source 0..2^24 => ring target 0..2^24 (depth 1, linear, base 0): the value is the source's"""
    area = r.open_area(jalv.fd)
    assert area >= 0
    r.set_area_order(area, edge)
    s = r.add_cv_source(zynmod.make_range(0.0, FULL))
    t = r.add_tpi_target(area, control, linear_map(0.0, FULL), 0.0, flags)
    b = r.add_binding(s, t, 1.0)
    assert min(s, t, b) >= 0
    r.commit()
    return area, s, t, b


def run(r, jalv, s, frames, n, read=True):
    """One cycle of n frames from frames (the source's samples), then the reader's"""
    fill(r, s, frames)
    assert r.offline_process(n) == 0
    return jalv.cycle(read)


def test_records_per_cycle_with_and_without_the_order_edge(offline, jalv):
    r = offline
    area, s, t, b = identity(r, jalv, edge=1, control=2)
    f0 = 0
    for n in (256, 128):
        x = np.arange(f0, f0 + n, dtype=np.float32) + 1000
        recs = run(r, jalv, s, x, n)
        # the order edge: due in this cycle (stamped f0); a SET at the first frame, a RAMP to the last
        assert [(e["kind"], e["t"]) for e in recs] == [(SET, f0), (RAMP, f0)]
        assert all(e["flags"] & FRAMES and e["target"] == 2 for e in recs)
        assert recs[0]["value"] == x[0] and recs[1]["value"] == x[-1]
        assert recs[1]["dur_us"] == int((n - 1) * 1e6 / RATE + 0.5)
        f0 += n
    # without the edge: one period ahead, the rest the same
    r.set_area_order(area, 0)
    x = np.arange(f0, f0 + 256, dtype=np.float32) + 1000
    recs = run(r, jalv, s, x, 256)
    assert [(e["kind"], e["t"]) for e in recs] == [(SET, f0 + 256), (RAMP, f0 + 256)]
    info = r.area_info(area)
    assert info["edge"] == 0 and info["delay"] == 256 and info["active"]
    assert info["records"] == 6 and info["lost"] == 0 and info["n_targets"] == 4
    r.set_area_order(area, 1)
    assert r.area_info(area)["edge"] == 1


def test_values_are_the_maths(offline, jalv):
    """exp curve, limits, a log mapping: the records carry zynmod_eval's values at the first and
    last frame, as float"""
    r = offline
    area = r.open_area(jalv.fd)
    r.set_area_order(area, 1)
    rng = zynmod.make_range(-1.0, 1.0)
    s = r.add_cv_source(rng)
    zmap = zynmod.Map()
    zmap.vmin, zmap.vmax, zmap.vmid, zmap.kind = 20.0, 20000.0, 10010.0, zynmod.MAP_LOG
    t = r.add_tpi_target(area, 1, zmap, 1000.0, zynmod.TPI_LOG)
    r.add_binding(s, t, 0.4, "exp", "modulate", 0.1, 0.9)
    r.commit()
    for k in range(20):
        x = np.sin(np.arange(k * 64, k * 64 + 64) / 40.0).astype(np.float32)
        recs = run(r, jalv, s, x, 64)
        expect = [zynmod.evaluate(r.lib, zmap, 1000.0, [(float(v), rng, 0.4, "exp", "modulate", 0.1, 0.9)])
                  for v in (x[0], x[-1])]
        assert recs[0]["kind"] == SET and recs[0]["value"] == np.float32(expect[0])
        if np.float32(expect[1]) != np.float32(expect[0]):
            assert recs[1]["kind"] == RAMP and recs[1]["value"] == np.float32(expect[1])
            assert recs[1]["flags"] == FRAMES | LOG


def test_a_holding_value_writes_nothing_after_settling(offline, jalv):
    r = offline
    area, s, t, b = identity(r, jalv)
    x = np.full(256, 5.0, dtype=np.float32)
    counts = [len(run(r, jalv, s, x, 256)) for _ in range(20)]
    # SETs every cycle during the settling time (hand-over from another writer), then nothing
    settle_cycles = -(-SETTLE // 256)
    assert counts[:settle_cycles] == [1] * settle_cycles
    assert counts[settle_cycles + 1:] == [0] * (20 - settle_cycles - 1)
    # a change: a SET (and a RAMP if it moves within the cycle)
    recs = run(r, jalv, s, np.full(256, 6.0, dtype=np.float32), 256)
    assert [(e["kind"], e["value"]) for e in recs] == [(SET, 6.0)]


def test_discrete_targets_get_sets_at_the_frames_of_change(offline, jalv):
    r = offline
    area = r.open_area(jalv.fd)
    r.set_area_order(area, 1)
    s = r.add_cv_source(zynmod.make_range(-1.0, 1.0))
    zmap = zynmod.Map()
    zmap.vmin, zmap.vmax, zmap.vmid, zmap.kind = 0.0, 1.0, 0.5, zynmod.MAP_TOGGLE
    t = r.add_tpi_target(area, 3, zmap, 0.0, zynmod.TPI_DISCRETE)
    r.add_binding(s, t, 1.0)
    r.commit()
    x = np.full(256, -1.0, dtype=np.float32)
    x[100:180] = 1.0
    recs = run(r, jalv, s, x, 256)
    # settling: a SET at the first frame, then the changes at their frames
    assert [(e["kind"], e["t"], e["value"]) for e in recs] == [(SET, 0, 0.0), (SET, 100, 1.0), (SET, 180, 0.0)]
    # more changes than ZYNMOD_TPI_MAX_STEPS in a cycle: the first ones, the last at its frame
    x = np.full(256, -1.0, dtype=np.float32)
    x[1::2] = 1.0
    recs = run(r, jalv, s, x, 256)
    steps = [e for e in recs if e["t"] > 256]
    assert len(steps) == 8 and steps[-1]["t"] == 256 + 255 and steps[-1]["value"] == 1.0
    assert all(e["kind"] == SET for e in recs)


def test_mixed_with_cv_targets_and_areas_in_one_table(offline, jalv):
    r = offline
    other = FakeJalv()
    try:
        a1, s, t1, b1 = identity(r, jalv)
        a2 = r.open_area(other.fd)
        r.set_area_order(a2, 0)
        t2 = r.add_tpi_target(a2, 0, linear_map(0.0, FULL), 0.0, 0)
        tc = r.add_cv_target(linear_map(0.0, FULL), 0.0)
        r.add_binding(s, t2, 1.0)
        r.add_binding(s, tc, 1.0)
        r.commit()
        assert tc < zynmod.MAX_CV_OUT <= min(t1, t2)
        assert r.target_port(t1) is None and r.target_port(tc).endswith(f"cv_out_{tc}")
        x = np.arange(500, 756, dtype=np.float32)
        recs = run(r, jalv, s, x, 256)
        recs2 = other.cycle()
        assert [e["t"] for e in recs] == [0, 0] and [e["t"] for e in recs2] == [256, 256]
        cv = np.ctypeslib.as_array(r.lib.zynmod_offline_target_buffer(tc), shape=(256,))
        assert np.array_equal(cv, x)
        assert r.stats()["n_areas"] == 2
    finally:
        other.close()


def test_one_writer_per_ring(offline, jalv):
    r = offline
    area = r.open_area(jalv.fd)
    assert area >= 0 and jalv.ring("claimed") == os.getpid()
    # the same ring again (a second writer in this process): refused
    assert r.open_area(jalv.fd) == -5
    # someone else's: refused too
    other = FakeJalv()
    try:
        struct.pack_into("<I", other.mem, HEADER + RING * RENDERER, 12345)
        assert other.ring("claimed") == 12345
        assert r.open_area(other.fd) == -5
    finally:
        other.close()
    # closed and collected: the ring is free again
    r.close_area(area)
    r.commit()
    r.offline_process(64)
    r.gc()
    assert jalv.ring("claimed") == 0
    assert r.area_info(area) is None


def test_no_reader_or_a_stalled_one_is_not_written(offline):
    r = offline
    jalv = FakeJalv(n_targets=0)
    try:
        area, s, t, b = identity(r, jalv)
        x = np.arange(0, 256, dtype=np.float32)
        # not attached: nothing
        assert run(r, jalv, s, x, 256) == []
        assert r.area_info(area)["stalled"] == 1
        jalv.attach(4)
        recs = run(r, jalv, s, x + 1, 256)
        assert [e["kind"] for e in recs] == [SET, RAMP]
        # the reader stops counting: written until ZYNMOD_TPI_STALL_MS, then not
        stall = RATE * zynmod.TPI_STALL_MS // 1000
        n_written = 0
        for k in range(2 * stall // 256):
            fill(r, s, x + 2 + k)
            r.offline_process(256)
        info = r.area_info(area)
        assert info["stalled"] == 1 and info["stalls"] == 1
        n_written = info["written"]
        fill(r, s, x + 1000)
        r.offline_process(256)
        assert r.area_info(area)["written"] == n_written
        # it counts again: everything again (a SET even without a change)
        jalv.cycle()
        jalv.records.clear()
        recs = run(r, jalv, s, x + 1000, 256)
        assert recs and recs[0]["kind"] == SET and recs[0]["value"] == 1000.0
        assert r.area_info(area)["stalled"] == 0
    finally:
        jalv.close()


def test_a_full_ring_is_counted_and_everything_resent(offline):
    r = offline
    jalv = FakeJalv(capacity=4)
    try:
        area, s, t, b = identity(r, jalv)
        t2 = r.add_tpi_target(area, 1, linear_map(0.0, FULL), 0.0, 0)
        r.add_binding(s, t2, 1.0)
        r.commit()
        x = np.arange(0, 256, dtype=np.float32)
        # the reader counts but doesn't read: 4 records fit, the rest are lost
        run(r, jalv, s, x, 256, read=False)
        fill(r, s, x)
        r.offline_process(256)
        jalv.cycle(read=False)
        info = r.area_info(area)
        assert info["written"] == 4 and info["lost"] == 4 and info["dropped"] == 4
        # read again: the next cycle sends everything (unchanged values too)
        jalv.cycle()
        jalv.records.clear()
        recs = run(r, jalv, s, x, 256)
        assert {e["target"] for e in recs} == {0, 1}
    finally:
        jalv.close()


def test_a_removed_target_gets_its_base_and_a_release(offline, jalv):
    r = offline
    area, s, t, b = identity(r, jalv, edge=0, control=1)
    r.set_base(t, 77.0)
    x = np.arange(0, 256, dtype=np.float32) + 500
    run(r, jalv, s, x, 256)
    r.remove_target(t)
    r.commit()
    recs = run(r, jalv, s, x, 256)
    # at the swap (stamped as its records: one period ahead without the edge)
    assert [(e["kind"], e["value"], e["t"], e["target"]) for e in recs] == [(SET, 77.0, 512, 1), (RELEASE, 0.0, 512, 1)]
    assert run(r, jalv, s, x, 256) == []


def test_end_releases_the_targets_asap(zmlib):
    r = zynmod.Renderer(zmlib)
    assert r.start_offline(RATE, 4096)
    jalv = FakeJalv()
    try:
        area, s, t, b = identity(r, jalv, control=3)
        r.set_base(t, 12.5)
        run(r, jalv, s, np.arange(256, dtype=np.float32), 256)
        r.stop()
        recs = jalv.cycle()
        assert [(e["kind"], e["value"], e["flags"]) for e in recs] == [(SET, 12.5, ASAP), (RELEASE, 0.0, ASAP)]
        assert jalv.ring("claimed") == 0     # unclaimed: a new renderer can take it
    finally:
        r.stop()
        jalv.close()


def test_set_mode_releases_the_base_it_made(offline, jalv):
    """a "set" binding: the value is the base; a release restores the base it set last"""
    r = offline
    area = r.open_area(jalv.fd)
    r.set_area_order(area, 1)
    s = r.add_cv_source(zynmod.make_range(0.0, 1.0))
    t = r.add_tpi_target(area, 0, linear_map(0.0, 10.0), 2.0, 0)
    r.add_binding(s, t, 1.0, "linear", "set", 0.0, 1.0)
    r.commit()
    recs = run(r, jalv, s, np.full(64, 0.25, dtype=np.float32), 64)
    assert recs[0]["value"] == 2.5
    r.remove_target(t)
    r.commit()
    recs = run(r, jalv, s, np.full(64, 0.25, dtype=np.float32), 64)
    assert [(e["kind"], e["value"]) for e in recs] == [(SET, 2.5), (RELEASE, 0.0)]


def test_bad_areas_are_refused(offline):
    r = offline
    fd = os.memfd_create("not-tpi", 0)
    try:
        os.ftruncate(fd, 4096)
        assert r.open_area(fd) == -4
        assert r.open_area(-1) == -2
        assert r.add_tpi_target(5, 0, linear_map(0.0, 1.0), 0.0, 0) < 0   # no such area
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# TPI_MOD (N3): a CLAP parameter marked modulatable gets offsets around its own value
# ---------------------------------------------------------------------------

MOD = 4


def test_a_modulation_target_writes_offsets_around_the_base(offline, jalv):
    """ZYNMOD_TPI_MOD (clapjack: PARAM_MOD for a parameter marked "modulatable"): per cycle a MOD of the offset at
    the first frame and a MOD ramped to the last one (as SET and RAMP), the value minus the base (the parameter's own
    value, which stays); a new base: the offsets follow it; removed: a RELEASE only (the offset back to 0, no SET)"""
    r = offline
    area, s, t, b = identity(r, jalv, edge=1, control=3, flags=zynmod.TPI_MOD)
    r.set_base(t, 100.0)
    x = np.arange(0, 256, dtype=np.float32) + 1000
    recs = run(r, jalv, s, x, 256)
    # (the value: base + the source through depth 1, clamped to the range; the offset: that minus the base)
    assert [e["kind"] for e in recs] == [MOD, MOD]
    assert recs[0]["value"] == np.float32(x[0] + 100.0 - 100.0) and recs[0]["dur_us"] == 0
    assert recs[1]["value"] == np.float32(x[-1]) and recs[1]["dur_us"] == int(255 * 1e6 / RATE + 0.5)
    assert all(e["target"] == 3 and e["flags"] == FRAMES for e in recs)
    # no SET, RAMP or LOG ever
    for k in range(1, 4):
        x = np.arange(k * 256, k * 256 + 256, dtype=np.float32) + 1000
        recs = run(r, jalv, s, x, 256)
        assert recs and all(e["kind"] == MOD for e in recs)
    r.remove_target(t)
    r.commit()
    recs = run(r, jalv, s, x, 256)
    assert [(e["kind"], e["target"]) for e in recs] == [(RELEASE, 3)]


def test_a_modulation_target_of_a_discrete_parameter(offline, jalv):
    """A stepped modulatable parameter: MODs (no ramp) at the frames its offset changes"""
    r = offline
    area, s, t, b = identity(r, jalv, edge=1, control=0, flags=zynmod.TPI_MOD | zynmod.TPI_DISCRETE)
    r.set_base(t, 10.0)
    x = np.full(256, 5.0, dtype=np.float32)
    x[100:] = 7.0
    recs = run(r, jalv, s, x, 256)
    assert [(e["kind"], e["t"], e["value"], e["dur_us"]) for e in recs] == [(MOD, 0, 5.0, 0), (MOD, 100, 7.0, 0)]


def test_lv2_and_plain_clap_targets_keep_values(offline, jalv):
    """Without the flag (an LV2 control, a CLAP parameter not marked modulatable): SET and RAMP values as before"""
    r = offline
    area, s, t, b = identity(r, jalv, edge=1, control=1)
    r.set_base(t, 100.0)
    x = np.arange(0, 256, dtype=np.float32) + 1000
    recs = run(r, jalv, s, x, 256)
    assert [e["kind"] for e in recs] == [SET, RAMP] and recs[0]["value"] == np.float32(x[0] + 100.0)


class _Z:
    """A controller as tpi_flags_of reads it"""

    def __init__(self, clap_param=None, **kw):
        self.is_toggle = self.is_integer = self.is_logarithmic = False
        self.ticks = self.labels = None
        self.value_min = 0.0
        if clap_param is not None:
            self.clap_param = clap_param
        self.__dict__.update(kw)


def test_the_flag_comes_from_the_parameters_modulatable_mark():
    """TPI_MOD only for a CLAP parameter clapjack marks "modulatable" (its #PAR> / --describe line): not for one
    without the mark, an LV2 controller (no clap_param), and with the other flags as they were"""
    assert zynmod.tpi_flags_of(_Z({"modulatable": True})) == zynmod.TPI_MOD
    assert zynmod.tpi_flags_of(_Z({"modulatable": True}, is_integer=True)) == zynmod.TPI_MOD | zynmod.TPI_DISCRETE
    assert zynmod.tpi_flags_of(_Z({"modulatable": False})) == 0
    assert zynmod.tpi_flags_of(_Z({})) == 0
    assert zynmod.tpi_flags_of(_Z()) == 0
    assert zynmod.tpi_flags_of(_Z(is_logarithmic=True, value_min=20.0)) == zynmod.TPI_LOG
