"""The clip lanes bridge (zynlibs/zynlanes.h, docs/zynmod.md "Clip lanes") on the REAL libzynseq.so and libzynmod.so
on the dummy jackd (freewheel): zynseq plays a pattern whose notes carry curve sets; its JACK callback writes a
record per note-on into its ring; zynmod (an MPE expander with a ZM/Lanes modulator following it, lane 2 bound to
the per-voice MPE CC1) reads zynseq's output from zynseq's seq ring (the events with their note ids: the expander's
ring input, zynseq:output => zynmod:mpe_in_0 orders the two) and finds each note-on's record by its id, and sends
each voice's CC1 on its member channel. Checked: every note matched (no miss, none unmatched), each voice its own
note's curve by the transport's beats, the first value at the note-on's frame.

Timing at 120 BPM and 4 steps per beat: 1 step = 6000 frames."""

import ctypes
import json

import pytest

from tests.jacktest import Recorder
from tests.native.support import lib_path, missing_lib_reason
from tests.native.zynseq.conftest import CLIENT, MODE_END_END, MODE_START_IMMEDIATE, STARTING
from tests.native.zynseq.test_sequence import Rig
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
STEP = 6000
PATTERN = 1001
CHAN = 2
V = 65535


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def bridge(seq, rig, jack_server):
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    lib = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    for name, res, args in (("addNoteLanesJson", ctypes.c_int64, [ctypes.c_char_p]),
                            ("setNoteLanesId", ctypes.c_bool, [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint32]),
                            ("setPatternLanesJson", ctypes.c_bool, [ctypes.c_uint32, ctypes.c_char_p]),
                            ("getLaneRing", ctypes.c_void_p, []), ("getLaneStaged", ctypes.c_uint32, []),
                            ("getSeqRing", ctypes.c_void_p, [])):
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args
    r = zynmod.Renderer(lib)
    assert r.start("zyntest_lanes_mod")
    rec = Recorder(jack_server, "zyntest_lanes_rec", midi_ports=("seq", "mpe"))
    rec.activate()
    try:
        x = r.add_expander()
        r.set_expander_param(x, "voices", 4)
        r.set_expander_param(x, "step", 64)
        z = r.add_zm("Lanes")
        r.set_zm_param(z, "channel", CHAN + 1)
        r.set_zm_expander(z, x)
        src = r.add_zm_source(z, "lane2")
        m = zynmod.Map()
        m.vmin, m.vmax, m.vmid, m.kind = 0.0, 1.0, 0.5, zynmod.MAP_LINEAR
        tgt = r.add_mpe_target(x, zynmod.MPE_CC, 1, m, 0.0)
        assert min(x, z, src, tgt) >= 0 and r.add_binding(src, tgt, 1.0) >= 0
        assert r.commit(500) == 0
        assert r.set_lane_ring(seq.getLaneRing()) == 0
        assert r.set_expander_ring(x, seq.getSeqRing(), zynmod.RING_INPUT) == 0
        pin, pout = r.expander_ports(x)
        rec.client.connect(f"{CLIENT}:output", pin)
        rec.client.connect(f"{CLIENT}:output", rec.midi_ports["seq"])
        rec.client.connect(pout, rec.midi_ports["mpe"])
        seq.selectPattern(PATTERN)
        seq.clearNotes()
        assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
        seq.setChannel(*SEQ0, 0, CHAN)
        seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
        seq.setSequenceRepeat(*SEQ0, 1)
        rig.run(0.3)
        rec.clear()
        yield seq, r, z, rec
    finally:
        r.set_lane_ring(None)
        r.set_expander_ring(x, None)
        rec.close()
        r.stop()


def note(lib, step, n, dur, lane2):
    assert lib.addNote(step, n, 100, dur, 0.0)
    if lane2 is not None:
        id = lib.addNoteLanesJson(json.dumps({"lanes": [{"points": []}, {"points": lane2}]}).encode())
        assert id > 0 and lib.setNoteLanesId(step, n, id)


CURVES = {60: [[0.0, 10000, 1, 0], [2.0, 60000, 1, 0]],         # a chord: three rising lines
          64: [[0.0, 30000, 1, 0], [2.0, 50000, 1, 0]],
          67: [[0.0, 50000, 1, 0], [1.0, 20000, 0, 0], [2.0, 65535, 0, 0]],
          72: [[0.0, 65535, 2, -80], [3.0, 0, 1, 0]]}           # a curve segment


def test_each_voice_gets_its_notes_curve_through_jack(bridge, rig):
    seq, r, z, rec = bridge
    for n in (60, 64, 67):
        note(seq, 0, n, 3.0, CURVES[n])
    note(seq, 4, 72, 3.0, CURVES[72])
    note(seq, 8, 62, 1.0, None)                                 # no curves: its record has none (rest)
    seq.setPlayState(*SEQ0, STARTING)
    rig.run(2.0)
    info = r.lanes_info(z)
    assert info["matched"] == 5, info
    assert info["misses"] == 0 and info["unmatched"] == 0, info
    assert info["ring_dropped"] == 0 and seq.getLaneStaged() == 0
    sent = [(f, d) for f, d in rec.midi["seq"] if d[0] == 0x90 | CHAN]
    assert len(sent) == 5
    out = rec.midi["mpe"]
    # the expander's note-ons: each note on its member channel at zynseq's frame (same cycle)
    ons = {d[1]: (f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[0] & 0x0F}
    assert {n: f for n, (f, _) in ons.items()} == {d[1]: f for f, d in sent}
    for n, curve in CURVES.items():
        f_on, ch = ons[n]
        f_off = next(f for f, d in out if d[0] == 0x80 | ch and d[1] == n)
        ccs = [(f, d[2]) for f, d in out if d[0] == 0xB0 | ch and d[1] == 1 and f_on <= f < f_off]
        assert ccs[0][0] == f_on, n                              # its first value at the note-on's frame
        lane = [list(p) for p in curve]
        for f, v in ccs:
            steps = (f - f_on) / STEP
            want = zm.lane_value([[float(p[0]), p[1], p[2], p[3]] for p in lane], steps, 3.0, 0, 0.0)
            assert abs(v - want * 127.0) <= 1.0, (n, f - f_on, v, want * 127)
        assert len(ccs) > 20, n
    # the note without curves: lane 2's rest (0)
    f_on, ch = ons[62]
    assert next(d[2] for f, d in out if f == f_on and d[0] == 0xB0 | ch and d[1] == 1) == 0


def test_overlapping_notes_of_a_key_each_its_voice_and_note_off(bridge, rig):
    """Two overlapping C4s (step 0 for 4 steps, step 1 for 2 steps: the second ends first) with different curves:
    the pattern keeps both; zynseq's note ids (note-on and note-off records) give each its own voice in the
    expander, with its own curve, and each note-off ends exactly its own voice"""
    seq, r, z, rec = bridge
    a = [[0.0, 10000, 0, 0]]          # a step curve: lane 2 holds at 10000 (CC1 = 19)
    b = [[0.0, 60000, 0, 0]]          # (CC1 = 116)
    note(seq, 0, 60, 4.0, a)
    note(seq, 1, 60, 2.0, b)
    evs = [e for e in json.loads(seq.getPatternState(PATTERN))["events"] if e[3] == 0x90 and e[4] == 60]
    assert [(e[0], e[2]) for e in evs] == [(0, 4.0), (1, 2.0)]
    seq.setPlayState(*SEQ0, STARTING)
    rig.run(2.0)
    info = r.lanes_info(z)
    assert info["matched"] == 2 and info["misses"] == 0 and info["unmatched"] == 0, info
    sent = [(f, d) for f, d in rec.midi["seq"] if d[1] == 60 and d[0] & 0x0F == CHAN]
    s_on = [f for f, d in sent if d[0] & 0xF0 == 0x90 and d[2]]
    s_off = [f for f, d in sent if d[0] & 0xF0 == 0x80 or (d[0] & 0xF0 == 0x90 and not d[2])]
    assert len(s_on) == 2 and len(s_off) == 2 and s_off[0] < s_off[1]       # B's note-off first
    out = rec.midi["mpe"]
    ons = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[1] == 60 and d[0] & 0x0F]
    offs = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x80 and d[1] == 60]
    assert [f for f, _ in ons] == s_on and ons[0][1] != ons[1][1]
    ch_a, ch_b = ons[0][1], ons[1][1]
    assert offs == [(s_off[0], ch_b), (s_off[1], ch_a)]
    for ch, (f_on, f_off), level in ((ch_a, (s_on[0], s_off[1]), 10000), (ch_b, (s_on[1], s_off[0]), 60000)):
        ccs = [d[2] for f, d in out if d[0] == 0xB0 | ch and d[1] == 1 and f_on <= f < f_off]
        assert ccs and all(abs(v - level / V * 127.0) <= 1.0 for v in ccs), (ch, ccs)
