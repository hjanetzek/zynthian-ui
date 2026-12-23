"""Note ids end to end (zynthian-stuff research/2026-12-22-note-ids-design.md, step f): two notes of the SAME pitch
starting at the SAME frame, each with its own clip-lane curve and its own length, through the REAL libzynseq.so,
libzyncore.so and libzynmod.so on the dummy jackd (freewheel):

    pattern (one track, channel CHAN) -> zynseq:output -> ZynMidiRouter:step_in -> the chain's zmop (ch0_out)
      -> zynmod:mpe_in (the chain's per-note modulation: an MPE expander, 4 voices; a Clip lanes modulator following
         it, lane 2 -> the per-voice MPE CC1) -> zynmod:mpe_out -> a recorder standing in for the synth

The id path (g2..g5): zynseq's seq ring -> the router (zmip_set_step_ring: ZMIP_STEP with zynseq's ids) -> the chain
zmop's output ring -> the expander's ring input (zynmod_expander_set_ring); the JACK edges above order the clients.

Expected: two voices on two member channels, each voice's CC1 following its own note's curve, each released at its own
note-off on its own member channel. A variant with the chain transposed an octave up (the same, keys +12).

Both pass since g5: the transposed notes keep their ids through the router (the record carries the id next to the
transposed key), each note-off ends its own voice.

Timing at 120 BPM and 4 steps per beat: 1 step = 6000 frames."""

import ctypes
import json

import pytest

from tests.jacktest import Recorder
from tests.native.support import lib_path, missing_lib_reason
from tests.native.zynseq.conftest import CLIENT, MODE_END_END, MODE_START_IMMEDIATE, STARTING, STOPPED

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
STEP = 6000
PATTERN = 1301
CHAN = 2
KEY = 60
V = 65535
LEVEL_A, LEVEL_B = 10000, 60000         # step curves: lane 2 holds there (CC1 19 and 116)
DUR_A, DUR_B = 4.0, 2.0                 # B ends first


@pytest.fixture
def e2e(router, seq, jack_server):
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    from zynlibs.zynmod import zynmod
    for name, res, args in (("addNoteLanesJson", ctypes.c_int64, [ctypes.c_char_p]),
                            ("setNoteLanesId", ctypes.c_bool, [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint32]),
                            ("getLaneRing", ctypes.c_void_p, [])):
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args
    lib = router.lib
    lib.zmop_set_transpose_octave.argtypes = [ctypes.c_int, ctypes.c_int8]
    lib.zmip_set_step_ring.argtypes = [ctypes.c_void_p]
    seq.getSeqRing.restype = ctypes.c_void_p
    from tests.native.stepring import out_ring_address
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, CHAN)
    lib.set_active_chain(0)
    zlib = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zlib)
    assert r.start("zyntest_ids_mod")
    rec = Recorder(jack_server, "zyntest_ids_rec", midi_ports=("seq", "mpe"))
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
        assert lib.zmip_set_step_ring(seq.getSeqRing()) == 0
        assert r.set_expander_ring(x, out_ring_address(lib, 0), zynmod.RING_INPUT) == 0
        pin, pout = r.expander_ports(x)
        rec.client.connect(f"{CLIENT}:output", "ZynMidiRouter:step_in")
        rec.client.connect(f"{CLIENT}:output", rec.midi_ports["seq"])
        rec.client.connect("ZynMidiRouter:ch0_out", pin)
        rec.client.connect(pout, rec.midi_ports["mpe"])
        seq.selectPattern(PATTERN)
        seq.clearNotes()
        assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
        seq.setChannel(*SEQ0, 0, CHAN)
        seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
        seq.setSequenceRepeat(*SEQ0, 1)
        router.runner.run(8192)
        router.e2e_expander = (r, x, pin)
        yield seq, lib, router, rec
    finally:
        seq.setPlayState(*SEQ0, STOPPED)
        lib.zmop_set_transpose_octave(0, 0)
        r.set_lane_ring(None)
        r.set_expander_ring(x, None)
        lib.zmip_set_step_ring(None)
        rec.close()
        r.stop()


def two_notes_on_one_step(seq):
    """Two C4s at step 0 with their own curves and lengths. The editors can't enter them (they wait for the step
    editor revamp): the pattern's JSON can (setPattern), as a saved snapshot does (addNoteKeep too)"""
    ids = []
    for level in (LEVEL_A, LEVEL_B):
        i = seq.addNoteLanesJson(json.dumps({"lanes": [{"points": []}, {"points": [[0.0, level, 0, 0]]}]}).encode())
        assert i > 0
        ids.append(i)
    # the second note one step later first (allowed today), then moved onto step 0 in the JSON
    assert seq.addNote(0, KEY, 100, DUR_A, 0.0) and seq.setNoteLanesId(0, KEY, ids[0])
    assert seq.addNote(1, KEY, 100, DUR_B, 0.0) and seq.setNoteLanesId(1, KEY, ids[1])
    state = json.loads(seq.getPatternState(PATTERN))
    evs = [e for e in state["events"] if e[3] == 0x90 and e[4] == KEY]
    assert [(e[0], e[2]) for e in evs] == [(0, DUR_A), (1, DUR_B)]
    evs[1][0] = 0
    seq.setPattern(PATTERN, json.dumps(state).encode())
    seq.selectPattern(PATTERN)
    return json.loads(seq.getPatternState(PATTERN))


def check(seq, router, rec, key):
    state = two_notes_on_one_step(seq)
    kept = [(e[0], e[2]) for e in state["events"] if e[3] == 0x90 and e[4] == KEY]
    assert sorted(kept) == [(0, DUR_B), (0, DUR_A)], f"the pattern keeps one note of the two: {kept}"
    rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(8 * STEP)
    sent = [(f, d) for f, d in rec.midi["seq"] if d[1] == KEY and d[0] & 0x0F == CHAN]
    s_on = [f for f, d in sent if d[0] & 0xF0 == 0x90 and d[2]]
    s_off = [f for f, d in sent if d[0] & 0xF0 == 0x80 or (d[0] & 0xF0 == 0x90 and not d[2])]
    assert len(s_on) == 2 and s_on[0] == s_on[1], f"zynseq sends two note-ons at one frame: {s_on}"
    assert len(s_off) == 2 and s_off[0] < s_off[1], s_off
    out = rec.midi["mpe"]
    ons = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[2] and d[0] & 0x0F]
    offs = [(f, d[0] & 0x0F, d[1]) for f, d in out if d[0] & 0xF0 == 0x80 and d[0] & 0x0F]
    assert [f for f, _ in ons] == s_on, f"two voices: {ons}"
    assert all(d[1] == key for f, d in out if d[0] & 0xF0 in (0x80, 0x90) and d[0] & 0x0F), "the chain's key"
    ch_a, ch_b = ons[0][1], ons[1][1]
    assert ch_a != ch_b, f"two member channels: {ons}"
    # B (the shorter) ends first, on its own channel; A at its own note-off
    assert offs == [(s_off[0], ch_b, key), (s_off[1], ch_a, key)], (offs, s_off, ch_a, ch_b)
    for ch, (f_on, f_off), level in ((ch_a, (s_on[0], s_off[1]), LEVEL_A), (ch_b, (s_on[1], s_off[0]), LEVEL_B)):
        ccs = [d[2] for f, d in out if d[0] == 0xB0 | ch and d[1] == 1 and f_on <= f < f_off]
        assert ccs and all(abs(v - level / V * 127.0) <= 1.0 for v in ccs), (ch, level, ccs)


def test_same_pitch_same_frame_two_voices(e2e):
    """The pattern keeps both notes, zynseq gives each an id, the ids travel with the events (seq ring, router,
    output ring), the expander keys its voices by them and finds each note's curves by its id"""
    seq, lib, router, rec = e2e
    check(seq, router, rec, KEY)


def test_same_pitch_same_frame_two_voices_transposed(e2e):
    """The chain transposed an octave up: the same, keys +12 (the ids don't depend on the key)"""
    seq, lib, router, rec = e2e
    assert lib.zmop_set_transpose_octave(0, 1) == 1
    check(seq, router, rec, KEY + 12)


def test_another_source_into_the_expanders_port_plays_with_stand_ins(e2e, jack_server):
    """Ring-input mode (nothing between the zmop and the expander) with another source feeding the expander's port, as
    a chain source processor (Anton) or a manual connection: its notes play (stand-ins), the zmop's own events in the
    port are the ring's and aren't played twice, zynseq's notes keep their ids and curves (the phase 2 gap: the port
    was read for SysEx only)"""
    from tests.jacktest import MidiSource
    seq, lib, router, rec = e2e
    r, x, pin = router.e2e_expander
    other = MidiSource(jack_server, "zyntest_other_source")
    other.activate()
    try:
        other.client.connect(other.port, pin)
        before = r.expander_info(x)
        check(seq, router, rec, KEY)
        rec.clear()
        start = router.runner.frame_time + STEP
        other.schedule([(start, bytes([0x90 | CHAN, 64, 90])), (start + STEP, bytes([0x80 | CHAN, 64, 0]))])
        router.runner.run(4 * STEP)
        assert other.late == 0
        out = rec.midi["mpe"]
        e4 = [(f, d) for f, d in out if d[0] & 0xF0 in (0x80, 0x90) and d[0] & 0x0F and d[1] == 64]
        assert [d[0] & 0xF0 for _, d in e4] == [0x90, 0x80], f"the other source's note plays and ends: {e4}"
        after = r.expander_info(x)
        assert after["standins"] - before["standins"] == 1, "its note: a stand-in; zynseq's keep their ids"
        assert after["port_extra"] - before["port_extra"] == 2
        assert after["ring_mode"] == zynmod_ring_input()
    finally:
        other.close()


def zynmod_ring_input():
    from zynlibs.zynmod import zynmod
    return zynmod.RING_INPUT
