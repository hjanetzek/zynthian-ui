"""zynmod on the session's dummy jackd: its ports (CV metadata, registered and removed with the
slots; the order output), the graph order (a CV source => zynmod => a recorder: the renderer's output
at a frame is the source's value at that same frame, 0 frames of latency, bit exact for an identity
binding), depth and curve applied per sample, ring targets (a reader client with an order port: the
records due in its own cycle with the order edge, one period later without), ZM modulators (M2b: a
MIDI note's gate through a CV output at the note's frame, in the same cycle), the MPE expander (a
chord's notes on member channels at their frames and each voice's expression before its note, in
the same cycle), the RT safety of the callback (no allocation, LD_PRELOAD counter)."""

import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import jack
import numpy as np
import pytest

from tests.jacktest import FreewheelRunner, MidiSource, Recorder, TestClient
from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_tpi import SET, FakeJalv
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native, pytest.mark.jack]

HERE = Path(__file__).resolve().parent
UI = HERE.parents[2]
FULL = float(1 << 24)


class FrameSource(TestClient):
    """A CV output whose value at each frame is the frame time mod 2^24 (exact in float32)"""

    def __init__(self, server, name="zyntest_cv_src"):
        super().__init__(server, name)
        self.port = self.client.outports.register("cv")

    def process(self, frame, nframes):
        buf = np.frombuffer(self.port.get_buffer(), dtype=np.float32)
        buf[:] = (np.arange(frame, frame + nframes, dtype=np.int64) % (1 << 24)).astype(np.float32)


class CvRecorder(TestClient):
    """Records its inputs per cycle while recording"""

    def __init__(self, server, names, name="zyntest_cv_rec"):
        super().__init__(server, name)
        self.ports = {n: self.client.inports.register(n) for n in names}
        self.lock = threading.Lock()
        self.cycles = []
        self.recording = False

    def process(self, frame, nframes):
        if not self.recording:
            return
        with self.lock:
            self.cycles.append((frame, {n: np.frombuffer(p.get_buffer(), dtype=np.float32).copy()
                                        for n, p in self.ports.items()}))

    def take(self):
        with self.lock:
            cycles, self.cycles = self.cycles, []
        return cycles


@pytest.fixture
def rig(zmlib, jack_server):
    r = zynmod.Renderer(zmlib)
    assert r.start("zynmod_test")
    src = FrameSource(jack_server)
    rec = CvRecorder(jack_server, ("direct", "mod"))
    runner = FreewheelRunner(jack_server, "zyntest_zynmod_runner")
    for c in (src, rec, runner):
        c.activate()
    yield r, src, rec, runner
    for c in (runner, rec, src):
        c.close()
    r.stop()


def connect_identity(r, src, rec, depth=1.0, curve="linear"):
    s = r.add_cv_source(zynmod.make_range(0.0, FULL))
    t = r.add_cv_target(linear_map(0.0, FULL), 0.0)
    b = r.add_binding(s, t, depth, curve)
    assert min(s, t, b) >= 0
    assert r.commit(500) == 0
    src.client.connect(src.port, r.source_port(s))
    rec.client.connect(r.target_port(t), rec.ports["mod"])
    rec.client.connect(src.port, rec.ports["direct"])
    return s, t, b


def record(rec, runner, frames):
    rec.take()
    rec.recording = True
    runner.run(frames)
    rec.recording = False
    return rec.take()


def test_ports_carry_cv_metadata_and_go_with_their_slots(rig):
    r, src, rec, runner = rig
    s = r.add_cv_source(zynmod.make_range())
    t = r.add_cv_target(linear_map(-1, 1), 0.0)
    names = {p.name for p in src.client.get_ports("zynmod_test:")}
    assert names == {"zynmod_test:cv_in_0", "zynmod_test:cv_out_0", "zynmod_test:order_out"}
    assert r.source_port(s) == "zynmod_test:cv_in_0"
    port = src.client.get_port_by_name(r.target_port(t))
    assert port.is_audio and port.is_output
    assert jack.get_property(port.uuid, "http://jackaudio.org/metadata/signal-type")[0] == b"CV"
    # the order output (for jalvs' order ports): no CV, "order"
    order = src.client.get_port_by_name(r.order_port())
    assert order.is_audio and order.is_output
    assert jack.get_property(order.uuid, "http://jackaudio.org/metadata/signal-type")[0] == b"order"
    r.remove_source(s)
    r.remove_target(t)
    assert r.commit(500) == 0
    r.gc()
    assert [p.name for p in src.client.get_ports("zynmod_test:")] == ["zynmod_test:order_out"]


def test_latency_is_zero_frames_and_identity_bit_exact(rig, jack_server):
    r, src, rec, runner = rig
    connect_identity(r, src, rec)
    runner.run(jack_server.period * 4)      # connections settled
    cycles = record(rec, runner, jack_server.period * 200)
    assert len(cycles) >= 200
    for frame, bufs in cycles:
        expected = (np.arange(frame, frame + len(bufs["direct"])) % (1 << 24)).astype(np.float32)
        assert np.array_equal(bufs["direct"], expected)
        # the renderer's output in the same cycle is the source's: no period of delay
        assert np.array_equal(bufs["mod"], bufs["direct"]), frame
    st = r.stats()
    assert st["cycles"] >= 200 and st["cb_ns_max"] > 0


def test_depth_and_curve_per_sample(rig, jack_server):
    r, src, rec, runner = rig
    s, t, b = connect_identity(r, src, rec, depth=0.5, curve="exp")
    runner.run(jack_server.period * 4)
    rng = zynmod.make_range(0.0, FULL)
    zmap = linear_map(0.0, FULL)
    for frame, bufs in record(rec, runner, jack_server.period * 20)[:5]:
        for i in range(0, len(bufs["direct"]), 17):
            x = float(bufs["direct"][i])
            expected = zynmod.evaluate(r.lib, zmap, 0.0, [(x, rng, 0.5, "exp", "modulate", 0.0, 1.0)])
            assert bufs["mod"][i] == np.float32(expected)
    # the depth's fast path: from the next cycle on
    r.set_depth(b, 0.0)
    runner.run(jack_server.period * 2)
    for frame, bufs in record(rec, runner, jack_server.period * 4):
        assert np.all(bufs["mod"] == 0)


class RingReader(TestClient):
    """jalv's part for a ring target: an order port "automation_in" (no data), and in each cycle the
    renderer ring's records due in it, as jalv reads them (reader_alive counted): per cycle (frame,
    records read)"""

    def __init__(self, server, jalv, name="zyntest_ring_reader"):
        super().__init__(server, name)
        self.jalv = jalv
        self.port = self.client.inports.register("automation_in")
        self.lock = threading.Lock()
        self.cycles = []

    def process(self, frame, nframes):
        recs = self.jalv.cycle(frame=frame, nframes=nframes)
        with self.lock:
            self.cycles.append((frame, nframes, recs))

    def take(self):
        with self.lock:
            cycles, self.cycles = self.cycles, []
        return cycles


def test_ring_records_with_and_without_the_order_edge(rig, jack_server):
    """FrameSource => zynmod (identity) => a ring target read by a client with an order port. Connected
    (zynmod:order_out => its automation_in), the client runs after zynmod: each cycle the SET due at
    its first frame has that frame's value (0 frames late). Not connected, the records are stamped a
    period ahead: the SET due at its first frame has the value of the frame a period before (exactly
    one period, whichever of the two runs first). No record is late."""
    r, src, rec, runner = rig
    jalv = FakeJalv()
    reader = RingReader(jack_server, jalv)
    reader.activate()
    try:
        order_port = f"{reader.client.name}:automation_in"
        area = r.open_area(jalv.fd, order_port)
        s = r.add_cv_source(zynmod.make_range(0.0, FULL))
        t = r.add_tpi_target(area, 1, linear_map(0.0, FULL), 0.0, 0)
        r.add_binding(s, t, 1.0)
        assert r.commit(500) == 0
        src.client.connect(src.port, r.source_port(s))
        r.gc()
        assert r.area_info(area)["edge"] == 0
        for connected in (True, False):
            if connected:
                reader.client.connect(r.order_port(), order_port)
            else:
                reader.client.disconnect(r.order_port(), order_port)
            # JACK applies a (dis)connection asynchronously: the configuration side sees it at a
            # later check (as zynmod's own periodic gc does), so check until it shows or 2 s pass
            want = 1 if connected else 0
            deadline = time.monotonic() + 2.0
            while True:
                r.gc()
                info = r.area_info(area)
                if info["edge"] == want or time.monotonic() > deadline:
                    break
                time.sleep(0.01)
            assert info["edge"] == want
            runner.run(256 * 8)
            reader.take()
            runner.run(256 * 64)
            cycles = reader.take()
            assert len(cycles) >= 60
            ahead = 0 if connected else 256
            for frame, nframes, recs in cycles[1:]:
                sets = [e for e in recs if e["kind"] == SET]
                assert sets, frame
                assert sets[-1]["t"] == frame & 0xFFFFFFFF
                assert sets[-1]["value"] == float((frame - ahead) % (1 << 24))
            assert r.area_info(area)["delay"] == ahead
        assert jalv.ring("late") == 0
    finally:
        reader.close()
        jalv.close()


def test_note_gate_at_the_notes_frame_through_jack(rig, jack_server):
    """A MIDI source => zynmod:midi_in_N => a ZM MIDI note => its gate => zynmod:cv_out_N => a recorder:
    the gate opens at the note on's frame and closes at the note off's, in the same cycle (anywhere
    in the period, also at its first and last frame)"""
    r, src, rec, runner = rig
    midi = MidiSource(jack_server, "zyntest_zm_midi")
    midi.activate()
    try:
        m = r.add_midi_in()
        z = r.add_zm("Note")
        r.set_zm_midi(z, m)
        gate = r.add_zm_source(z, "gate")
        t = r.add_cv_target(linear_map(0.0, 1.0), 0.0)
        r.add_binding(gate, t, 1.0)
        assert min(m, z, gate, t) >= 0 and r.commit(500) == 0
        assert r.midi_in_port(m) == "zynmod_test:midi_in_0"
        midi.client.connect(midi.port, r.midi_in_port(m))
        rec.client.connect(r.target_port(t), rec.ports["mod"])
        cycles = record(rec, runner, jack_server.period * 4)
        f0 = cycles[-1][0] + 8 * jack_server.period
        p = jack_server.period
        notes = [(f0 + 3, f0 + p + 17), (f0 + 3 * p, f0 + 3 * p + p - 1), (f0 + 5 * p - 1, f0 + 7 * p + 100)]
        events = []
        for on, off in notes:
            events += [(on, b"\x90\x3c\x64"), (off, b"\x80\x3c\x00")]
        midi.schedule(events)
        cycles = record(rec, runner, jack_server.period * 20)
        assert midi.late == 0
        frames = np.concatenate([np.arange(f, f + len(b["mod"])) for f, b in cycles])
        y = np.concatenate([b["mod"] for _, b in cycles])
        edges_on = frames[1:][(y[1:] == 1.0) & (y[:-1] == 0.0)]
        edges_off = frames[1:][(y[1:] == 0.0) & (y[:-1] == 1.0)]
        assert list(edges_on) == [on for on, _ in notes]
        assert list(edges_off) == [off for _, off in notes]
    finally:
        midi.close()


def test_mpe_expander_through_jack(rig, jack_server):
    """A MIDI source => zynmod:mpe_in_N => the expander (an LFO per voice => MPE pitch) =>
    zynmod:mpe_out_N => a recorder: the MCM, every note on its member channel at its own frame, its
    voice's bend before it at the same frame, in the same cycle; expression at the step frames"""
    r, src, rec, runner = rig
    midi = MidiSource(jack_server, "zyntest_mpe_midi")
    out = Recorder(jack_server, "zyntest_mpe_rec", midi_ports=("in",))
    midi.activate()
    out.activate()
    try:
        x = r.add_expander()
        r.set_expander_param(x, "voices", 4)
        r.set_expander_param(x, "step", 64)
        z = r.add_zm("LFO")
        r.set_zm_param(z, "rate", 6.0)
        r.set_zm_param(z, "retrigger", 1)
        r.set_zm_expander(z, x)
        s = r.add_zm_source(z)
        t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
        r.add_binding(s, t, 0.1)
        assert min(x, z, s, t) >= 0 and r.commit(500) == 0
        pin, pout = r.expander_ports(x)
        assert (pin, pout) == ("zynmod_test:mpe_in_0", "zynmod_test:mpe_out_0")
        midi.client.connect(midi.port, pin)
        out.client.connect(pout, out.midi_ports["in"])
        record(rec, runner, jack_server.period * 4)
        p = jack_server.period
        cycles = record(rec, runner, p * 2)
        f0 = cycles[-1][0] + 8 * p
        notes = [(f0 + 3, 60), (f0 + 3, 64), (f0 + p - 1, 67), (f0 + 2 * p + 17, 71)]
        midi.schedule([(f, bytes([0x90, n, 100])) for f, n in notes])
        record(rec, runner, p * 16)
        assert midi.late == 0
        got = out.midi["in"]
        ons = [(f, d) for f, d in got if d[0] & 0xF0 == 0x90]
        assert ons == [(f, bytes([0x91 + i, n, 100])) for i, (f, n) in enumerate(notes)]
        for i, (f, n) in enumerate(notes):
            at = [d for g, d in got if g == f]
            bend = at.index(next(d for d in at if d[0] == 0xE1 + i))
            assert bend < at.index(bytes([0x91 + i, n, 100]))
        # the bends between notes: at the step frames (JACK frame time multiples of 64)
        bends = [f for f, d in got if d[0] & 0xF0 == 0xE0 and f not in [g for g, _ in notes]]
        assert bends and all(f % 64 == 0 for f in bends)
        info = r.expander_info(x)
        assert info["dropped"] == 0 and info["notes_in"] == 4
    finally:
        out.close()
        midi.close()


def setup_events(got, ch_count):
    """The device setup in a recording: [start index of each MCM + RPN 0 block] (5 + 6 x channels events)"""
    data = [d for _, d in got]
    mcm = [b"\xb0\x65\x00", b"\xb0\x64\x06"]
    return [i for i in range(len(data) - 1) if data[i:i + 2] == mcm and len(data) >= i + 5 + 6 * ch_count]


def gc_until_setup(r, rec, runner, dev, n_before, timeout=1.0):
    """The device's events from index n_before on, once they hold a setup (or after timeout s), then 8 periods more:
    a gc per period, as the product's tick (10 ms) runs it while there are expanders. A connection is seen at a
    gc after JACK's connect notification reached zynmod (its notification thread: asynchronous), so there is no
    fixed number of periods to wait for"""
    p = runner.server.period
    deadline = time.monotonic() + timeout
    while not setup_events(list(dev.midi["in"])[n_before:], 4) and time.monotonic() < deadline:
        r.gc()
        record(rec, runner, p)
    for _ in range(8):      # (a second setup would come in these)
        r.gc()
        record(rec, runner, p)
    return list(dev.midi["in"])[n_before:]


def test_mpe_expander_to_a_device_port(rig, jack_server):
    """An external MPE device (a MIDI-out chain): a JACK client's MIDI input stands in for it. The setup
    (MCM, then RPN 0 on the master and each member channel) once when it gets connected and again after a
    reconnect; the notes on their member channels at their own frames (0 frames late); the pitch coded with
    the device's bend range"""
    r, src, rec, runner = rig
    midi = MidiSource(jack_server, "zyntest_dev_midi")
    dev = Recorder(jack_server, "zyntest_mpe_device", midi_ports=("in",))
    midi.activate()
    dev.activate()
    try:
        x = r.add_expander()
        for k, v in (("voices", 3), ("step", 64), ("send_bend", 1), ("bend_range", 24), ("master_bend_range", 2)):
            r.set_expander_param(x, k, v)
        t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 3.0)
        assert min(x, t) >= 0 and r.commit(500) == 0
        pin, pout = r.expander_ports(x)
        midi.client.connect(midi.port, pin)
        record(rec, runner, jack_server.period * 4)
        # (the expander's first setup went out at its first cycle, before the device was there: the
        # connection asks for it again)
        dev.client.connect(pout, dev.midi_ports["in"])
        p = jack_server.period
        got = gc_until_setup(r, rec, runner, dev, 0)
        blocks = setup_events(got, 4)
        assert len(blocks) == 1, got[:12]
        i = blocks[0]
        data = [d for _, d in got]
        assert data[i:i + 5] == [b"\xb0\x65\x00", b"\xb0\x64\x06", b"\xb0\x06\x03", b"\xb0\x65\x7f",
                                 b"\xb0\x64\x7f"]
        rpn = data[i + 5:i + 5 + 24]
        assert [d for d in rpn if d[1] == 6] == [b"\xb0\x06\x02", b"\xb1\x06\x18", b"\xb2\x06\x18",
                                                  b"\xb3\x06\x18"]
        assert len({f for f, _ in got[i:i + 29]}) == 1      # one frame: the cycle's first
        # notes: at their frames on member channels, the pitch over 24 semitones
        cycles = record(rec, runner, p)
        f0 = cycles[-1][0] + 8 * p
        notes = [(f0 + 5, 60), (f0 + p - 1, 64), (f0 + 2 * p + 33, 67)]
        midi.schedule([(f, bytes([0x90, n, 90])) for f, n in notes])
        record(rec, runner, p * 14)
        assert midi.late == 0
        ons = [(f, d) for f, d in dev.midi["in"] if d[0] & 0xF0 == 0x90]
        assert ons == [(f, bytes([0x91 + k, n, 90])) for k, (f, n) in enumerate(notes)]
        bend = next(d for f, d in dev.midi["in"] if f == notes[0][0] and d[0] == 0xE1)
        assert (bend[1] | (bend[2] << 7)) == 8192 + 1024    # +3 semitones of 24
        # unplugged and plugged in again: the setup again, once
        n_before = len(dev.midi["in"])
        dev.client.disconnect(pout, dev.midi_ports["in"])
        r.gc()
        record(rec, runner, p * 2)
        dev.client.connect(pout, dev.midi_ports["in"])
        again = gc_until_setup(r, rec, runner, dev, n_before)
        assert len(setup_events(again, 4)) == 1, again[:12]
        info = r.expander_info(x)
        assert info["dropped"] == 0 and info["connected"] == 1 and info["mcm_sent"] >= 2
    finally:
        dev.close()
        midi.close()


def test_mpe_expander_device_reconnected_between_two_checks(rig, jack_server):
    """A device port disconnected and connected again with no gc in between (a quick replug, a patchbay
    reconnect, or the disconnect's notification arriving after the gc): its connections look as before, the
    connect notification tells. The setup again, once; a second device gets it too, a disconnect alone doesn't"""
    r, src, rec, runner = rig
    dev = Recorder(jack_server, "zyntest_mpe_device", midi_ports=("in",))
    dev2 = Recorder(jack_server, "zyntest_mpe_device2", midi_ports=("in",))
    dev.activate()
    dev2.activate()
    try:
        x = r.add_expander()
        for k, v in (("voices", 3), ("send_bend", 1)):
            r.set_expander_param(x, k, v)
        assert x >= 0 and r.commit(500) == 0
        _, pout = r.expander_ports(x)
        dev.client.connect(pout, dev.midi_ports["in"])
        assert len(setup_events(gc_until_setup(r, rec, runner, dev, 0), 4)) == 1
        assert r.expander_info(x)["connected"] == 1
        for round in range(3):
            n_before = len(dev.midi["in"])
            dev.client.disconnect(pout, dev.midi_ports["in"])
            dev.client.connect(pout, dev.midi_ports["in"])
            again = gc_until_setup(r, rec, runner, dev, n_before)
            assert len(setup_events(again, 4)) == 1, (round, again[:12])
        # a second device: the setup (to both); then it goes: nothing
        dev2.client.connect(pout, dev2.midi_ports["in"])
        assert len(setup_events(gc_until_setup(r, rec, runner, dev2, 0), 4)) == 1
        assert r.expander_info(x)["connected"] == 2
        dev2.client.disconnect(pout, dev2.midi_ports["in"])
        assert setup_events(gc_until_setup(r, rec, runner, dev, len(dev.midi["in"]), timeout=0.2), 4) == []
        assert r.expander_info(x)["connected"] == 1
        assert r.expander_info(x)["dropped"] == 0
    finally:
        dev2.close()
        dev.close()


RT_CHILD = r"""
import ctypes, json, os, sys, time
sys.path.insert(0, os.environ["ZYN_UI"])
from zynlibs.zynmod import zynmod
lib = zynmod.bind_lib(ctypes.CDLL(os.environ["ZYN_LIB"]))
shim = ctypes.CDLL(os.environ["RTCHECK"])
for f in ("rtcheck_allocs", "rtcheck_frees", "rtcheck_probes"):
    getattr(shim, f).restype = ctypes.c_ulong
lib.zynmod_set_rt_probe(ctypes.cast(shim.rtcheck_probe, ctypes.c_void_p))
r = zynmod.Renderer(lib)
assert r.start("zynmod_rtcheck")
m = zynmod.Map(); m.vmin, m.vmax, m.vmid, m.kind = -1.0, 1.0, 0.0, zynmod.MAP_LINEAR
lm = zynmod.Map(); lm.vmin, lm.vmax, lm.vmid, lm.kind = 20.0, 20000.0, 10010.0, zynmod.MAP_LOG
# a ring target's area (tpi.h v1, x86: plain stores) and its reader: alive, records consumed
import mmap, struct
size = 64 + 64 * 4 + 4 * 1024 * 32
fd = os.memfd_create("rtcheck-tpi", 0)
os.ftruncate(fd, size)
mem = mmap.mmap(fd, size)
struct.pack_into("<5I", mem, 0, 0x31495054, 1, 64 + 64 * 4, 32, size)
for i in range(4):
    struct.pack_into("<II", mem, 64 + 64 * i + 24, 1024, 64 + 64 * 4 + i * 1024 * 32)
struct.pack_into("<I", mem, 20, 8)
def read_ring():
    alive = struct.unpack_from("<I", mem, 24)[0]
    struct.pack_into("<I", mem, 24, alive + 1)
    w = struct.unpack_from("<I", mem, 64 + 64 + 4)[0]
    struct.pack_into("<I", mem, 64 + 64 + 8, w)
area = r.open_area(fd, None)
assert area >= 0
# a JACK client playing random notes, pressure and bends (its own thread: not the probe's)
import jack, random
src_client = jack.Client("zynmod_rtcheck_notes")
src_out = src_client.midi_outports.register("out")
rng = random.Random(1)
# the clip lanes ring (zynlanes.h): a record per note-on the client sends, as zynseq writes them
lane_ring = zynmod.LaneRing.new()
# a router output ring (zynring_midi records with note ids, as the router writes a chain zmop's): the expander reads it
# as its input or pairs its port's notes with it, the ZM MIDI input reads it
midi_ring = zynmod.MidiRing.new()
held, nid = {}, [0]
LANE = [[0.0, 0, 1, 0], [1.0, 65535, 2, 50], [2.0, 30000, 0, 0], [3.0, 1000, 1, 0]]
@src_client.set_process_callback
def _notes(nframes):
    src_out.clear_buffer()
    f0 = src_client.last_frame_time
    midi_ring.watchdog()
    for f in sorted(rng.randrange(nframes) for k in range(6)):
        st = rng.choice((0x90, 0x80, 0xD0, 0xE0, 0xB0)) | rng.randrange(3)
        d1 = rng.choice((64, 74, 123)) if st & 0xF0 == 0xB0 else rng.randrange(36, 84)
        d2 = rng.randrange(1, 128)
        note_id = 0
        if st & 0xF0 == 0x90:
            nid[0] += 1
            note_id = zynmod.ID_ZYNSEQ << 28 | nid[0]
            held.setdefault((st & 0x0F, d1), []).append(note_id)
        elif st & 0xF0 == 0x80 and held.get((st & 0x0F, d1)):
            note_id = held[(st & 0x0F, d1)].pop(0)
        if st & 0xF0 == 0x90 and lane_ring.hdr.live and rng.random() < 0.9:
            lane_ring.push(f0 + f, st & 0x0F, d1, lanes=[LANE, LANE[:2], [], LANE[1:]], bipolar=2, stretch=4,
                           id=note_id)
        midi_ring.push(f0 + f, bytes([st, d1, d2]), id=note_id)
        src_out.write_midi_event(f, bytes([st, d1, d2]))
src_client.activate()
r.set_area_order(area, 1)
assert r.set_lane_ring(lane_ring) == 0
LANES = {"matched": 0, "misses": 0}
for k in range(4):
    srcs = [r.add_cv_source(zynmod.make_range(-1, 1)) for _ in range(8)]
    tgts = [r.add_cv_target(m if i % 2 else lm, 0.1) for i in range(8)]
    tgts += [r.add_tpi_target(area, i, m if i % 2 else lm, 0.2, i % 3) for i in range(8)]
    binds = [r.add_binding(s, t, 0.3, curve, mode) for s in srcs for t in tgts[:4]
             for curve, mode in [("exp", "modulate")]]
    binds += [r.add_binding(srcs[0], tgts[5], 1.0, "log", "set")]
    binds += [r.add_binding(s, t, 0.5, "linear", "modulate") for s in srcs[:2] for t in tgts[8:]]
    # ZM modulators (M2b): every kind, a MIDI input, their outputs to targets, a cascade
    mi = r.add_midi_in()
    zms = [r.add_zm(kind) for kind in ("LFO", "Random", "CC", "Note", "LFO", "Envelope", "Slew", "Lanes")]
    for z in zms:
        r.set_zm_midi(z, mi)
    r.set_zm_param(zms[0], "sync", 1)
    r.set_zm_param(zms[4], "retrigger", 1)
    zsrc = [r.add_zm_source(z) for z in zms]
    rate = zynmod.Map(); rate.vmin, rate.vmax, rate.vmid, rate.kind = 0.01, 20.0, 10.0, zynmod.MAP_LOG
    ptgt = r.add_zm_target(zms[4], "rate", rate, 1.0)
    binds += [r.add_binding(zsrc[0], ptgt, 0.5)]
    # the Envelope's attack modulated per sample (its dynamic path)
    att = zynmod.Map(); att.vmin, att.vmax, att.vmid, att.kind = 0.0, 0.05, 0.025, zynmod.MAP_LINEAR
    binds += [r.add_binding(zsrc[1], r.add_zm_target(zms[5], "attack", att, 0.01), 0.5)]
    binds += [r.add_binding(zs, tgts[i], 0.2) for i, zs in enumerate(zsrc)]
    # the Note's new outputs; a Slew following an expander with its input per voice (the note's key
    # tracking), a mono one would read the same input
    nsrc = [r.add_zm_source(zms[3], o) for o in ("keytrack", "release_vel", "age", "random")]
    sin = zynmod.Map(); sin.vmin, sin.vmax, sin.vmid, sin.kind = -1.0, 1.0, 0.0, zynmod.MAP_LINEAR
    binds += [r.add_binding(nsrc[0], r.add_zm_target(zms[6], "input", sin, 0.0), 0.5)]
    binds += [r.add_binding(nsrc[i], tgts[8 + i], 0.2) for i in range(4)]
    # an MPE expander: poly modulators, per-voice targets, reductions, notes from a JACK client
    x = r.add_expander()
    r.set_expander_param(x, "voices", 4)
    for z in zms:
        r.set_zm_expander(z, x)
    pt = [r.add_mpe_target(x, d, 74 if d == 2 else 0, m, 0.0) for d in range(3)]
    pt.append(r.add_mpe_target(x, 2, 71, m, 0.0))
    binds += [r.add_binding(zsrc[i % 4], pt[i], 0.3) for i in range(4)]
    binds += [r.add_binding(zsrc[5], pt[1], 0.3)]
    rb = r.add_binding(zsrc[3], tgts[6], 0.3)
    r.set_binding_reduce(rb, "max")
    rb = r.add_binding(zsrc[1], tgts[7], 0.3)
    r.set_binding_reduce(rb, "sum")
    binds += [rb]
    rb = r.add_binding(zsrc[2], tgts[5], 0.2)
    r.set_binding_reduce(rb, "mean")
    binds += [rb]
    r.commit(500)
    # the router ring: the expander's input (k 0, 2), paired (1), not (3); the MIDI input's (k even)
    mode = (zynmod.RING_INPUT, zynmod.RING_PAIR, zynmod.RING_INPUT, zynmod.RING_NONE)[k]
    assert r.set_expander_ring(x, midi_ring if mode else None, mode or zynmod.RING_INPUT) == 0
    assert r.set_midi_in_ring(mi, midi_ring if k % 2 == 0 else None) == 0
    try:
        src_client.connect(src_out, r.expander_ports(x)[0])
    except jack.JackError:
        pass
    for i in range(50):
        r.set_base(tgts[i % 16], i / 50)
        r.set_depth(binds[i % len(binds)], -i / 50)
        r.monitor_sources(); r.monitor_targets(); r.area_info(area)
        r.set_zm_param(zms[i % 5], "rate", 0.5 + i / 10); r.set_tempo(100 + i, 1.0, 4); r.transport()
        r.set_expander_param(x, "voices", 2 + i % 3); r.expander_info(x)
        read_ring()
        time.sleep(0.002)
    for s in srcs:
        r.remove_source(s)
    for t in tgts:
        r.remove_target(t)
    li = r.lanes_info(zms[7])
    LANES["matched"] += li["matched"]
    LANES["misses"] += li["misses"]
    for z in zms:
        r.remove_zm(z)
    r.remove_midi_in(mi)
    EXP_EVENTS = r.expander_info(x)["events_out"] + globals().get("EXP_EVENTS", 0)
    r.remove_expander(x)
    r.commit(500)
time.sleep(0.1)
st = r.stats()
lib.zynmod_set_rt_probe(None)
src_client.deactivate()
print(json.dumps({"allocs": shim.rtcheck_allocs(), "frees": shim.rtcheck_frees(), "probes": shim.rtcheck_probes(),
                  "cycles": st["cycles"], "swaps": st["swaps"], "records": r.area_info(area)["records"],
                  "expander_events": EXP_EVENTS, "lanes_matched": LANES["matched"], "lanes_misses": LANES["misses"],
                  "lane_records": lane_ring.hdr.pushed, "midi_records": midi_ring.hdr.pushed,
                  "midi_claimed": midi_ring.hdr.claimed}))
r.stop()
"""


def test_the_callback_never_allocates(zmlib, jack_server, tmp_path):
    """Allocations on the callback's thread while it runs (the RT probe marks it), counted by an
    LD_PRELOAD shim, in a child process on the session's jackd (real time, not freewheel): table swaps,
    base and depth changes, monitor reads, slots added and removed, ring targets written and released, the
    clip lanes ring read and its records found per voice by note id, a router output ring read by the expander
    (as its input, paired with its port) and a MIDI input"""
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    shim = tmp_path / "librtcheck.so"
    res = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-o", str(shim), str(HERE / "rtcheck.c")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    from tests.native.support import lib_path
    env = jack_server.client_env(LD_PRELOAD=str(shim), RTCHECK=str(shim), ZYN_UI=str(UI),
                                 ZYN_LIB=str(lib_path("zynmod")), PYTHONPATH=os.environ.get("PYTHONPATH", ""))
    res = subprocess.run([sys.executable, "-c", RT_CHILD], capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out["probes"] > 50 and out["swaps"] >= 8, out
    assert out["records"] > 0 and out["expander_events"] > 0, out
    assert out["lane_records"] > 0 and out["lanes_matched"] > 0, out
    assert out["midi_records"] > 0 and out["midi_claimed"] == 0, "every router ring cursor given back"
    assert out["allocs"] == 0 and out["frees"] == 0, out
