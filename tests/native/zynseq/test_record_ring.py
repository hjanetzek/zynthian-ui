"""zynseq and ZynMidiRouter through the router's step ring (zynring.h; docs/architecture.md "The step ring"), the
REAL libzyncore.so and libzynseq.so in one process on the dummy jackd (freewheel), wired as autoconnect does:
zynseq:output => ZynMidiRouter:step_in only, no step_out => zynseq edge (zynseq has no MIDI input port).

- Playback: a pattern's note reaches the chain zmop (ch0_out) at the frame zynseq sends it (0 frames, same cycle).
- Recording: note-ons/offs into dev0_in at known frames land in the pattern at the sequence position of their frame
  (±1 tick), also across the loop point; a note recorded into the step the playhead is in doesn't play again in
  that pass (quantised forward to the next step either), it plays from the next pass on.
- Step entry and song select from the ring; a ring of another version is refused.

Timing: 120 BPM, 48 kHz, 4 steps per beat, PPQN 1920: a tick is 12.5 frames, a step 480 ticks = 6000 frames, the
default pattern (4 beats, 16 steps) 96000 frames."""

import ctypes
import json

import pytest

from tests.jacktest import Recorder
from tests.native.stepring import ZYNRING_MAGIC, ZynRing, step_ring_address
from tests.native.zynseq.conftest import (CLIENT, MODE_END_END, MODE_START_IMMEDIATE, REPEAT_ENDLESS, STARTING,
                                          STOPPED)

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
PATTERN = 1101
CHAN = 2
TICK = 12.5
STEP_TICKS = 480
STEP = 6000
LOOP = 16 * STEP
REF = 40            # the reference note at step 0: its frame is the pattern's start
TOL = 1.0 + 1.0 / TICK   # ±1 tick: the position is floored to its tick, the reference note's frame to its frame


def declare(seq):
    c = ctypes
    for name, res, args in (("setRecordRing", c.c_int, [c.c_void_p]),
                            ("getRecordRingInfo", c.c_int, [c.POINTER(c.c_uint32), c.POINTER(c.c_uint32)]),
                            ("enableMidiRecord", None, [c.c_bool]),
                            ("setQuantizeNotes", None, [c.c_uint8]),
                            ("getPatternPlayhead", c.c_uint32, []),
                            ("setScene", c.c_bool, [c.c_uint8]),
                            ("getScene", c.c_uint8, []),
                            ("setInputRest", None, [c.c_uint8])):
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args


def ring_info(seq):
    read, stale = ctypes.c_uint32(), ctypes.c_uint32()
    attached = seq.getRecordRingInfo(ctypes.byref(read), ctypes.byref(stale))
    return attached, read.value, stale.value


@pytest.fixture
def rr(router, seq, jack_server):
    """The router (chain 0 on MIDI channel CHAN, the active chain) and zynseq reading its step ring"""
    lib = router.lib
    declare(seq)
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, CHAN)
    lib.set_active_chain(0)
    rec = Recorder(jack_server, "zyntest_ring_seq_rec", midi_ports=("seq",))
    rec.activate()
    rec.client.connect(f"{CLIENT}:output", rec.midi_ports["seq"])
    rec.client.connect(f"{CLIENT}:output", "ZynMidiRouter:step_in")
    try:
        assert seq.setRecordRing(step_ring_address(lib)) == 0
        router.runner.run(1024)
        assert ring_info(seq)[0] == 1
        seq.selectPattern(PATTERN)
        seq.clearNotes()
        assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
        seq.setChannel(*SEQ0, 0, CHAN)
        seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
        yield lib, seq, rec
    finally:
        seq.enableMidiRecord(False)
        seq.setPlayState(*SEQ0, STOPPED)
        seq.setRecordRing(None)
        router.runner.run(1024)
        assert ring_info(seq)[0] == 0
        rec.close()


def note_ons(events, note=None, chan=CHAN):
    return [f for f, d in events if d[0] == 0x90 | chan and d[2] > 0 and (note is None or d[1] == note)]


def recorded(seq, note):
    """The pattern's notes of this pitch: [(start in ticks, duration in steps, velocity)]"""
    evs = json.loads(seq.getPatternState(PATTERN))["events"]
    return [(e[0] * STEP_TICKS + e[1] * STEP_TICKS, e[2], e[6]) for e in evs if e[3] == 0x90 and e[4] == note]


def start_with_reference(router, seq, rec, repeat=REPEAT_ENDLESS):
    """Play the pattern (a reference note at step 0) with recording on: the frame of its first pass's start"""
    assert seq.addNote(0, REF, 100, 1.0, 0.0)
    seq.setSequenceRepeat(*SEQ0, repeat)
    seq.enableMidiRecord(True)
    rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(8 * 1024)
    refs = note_ons(rec.midi["seq"], REF)
    assert refs, rec.midi["seq"]
    return refs[0]


def test_sequenced_notes_reach_the_chain_in_the_same_cycle(rr, router):
    """0 frames between zynseq:output and the chain's zmop (was a period on PipeWire, B4 summary.txt)"""
    lib, seq, rec = rr
    for step, offset in ((0, 0.0), (1, 0.0), (3, 0.3), (9, 0.77)):
        assert seq.addNote(step, 60 + step, 100, 0.5, offset)
    seq.setSequenceRepeat(*SEQ0, 1)
    rec.clear()
    router.rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(LOOP + 8 * 1024)
    sent = note_ons(rec.midi["seq"])
    chain = note_ons(router.rec.midi["ch0"])
    assert len(sent) == 4 and chain == sent


def test_recorded_notes_land_at_their_frames_position(rr, router):
    lib, seq, rec = rr
    f0 = start_with_reference(router, seq, rec)
    lap = f0 + LOOP * (1 + (router.runner.frame_time + 4096 - f0) // LOOP)    # a pass's start still ahead
    # (note, frame of its note-on after the pass's start, of its note-off)
    notes = [(70, 2 * STEP + 1234, 2 * STEP + 1234 + 9000),          # step 2 + a fraction
             (71, 8 * STEP - 7, 8 * STEP - 7 + 9000),                 # just before a step
             (72, 5 * STEP + 3, 5 * STEP + 3 + 4000),                 # shorter than a step: 1 step
             (73, LOOP - 100, LOOP - 100 + 9000)]                     # across the loop point
    events = []
    for n, on, off in notes:
        events += [(lap + on, bytes([0x90 | CHAN, n, 90])), (lap + off, bytes([0x80 | CHAN, n, 0]))]
    router.src.schedule(sorted(events))
    router.runner.run_until(lap + LOOP + 2 * STEP)
    assert router.src.late == 0
    for n, on, off in notes:
        got = recorded(seq, n)
        assert len(got) == 1, (n, got)
        start, duration, velocity = got[0]
        assert abs(start - on / TICK) <= TOL, (n, start, on / TICK)
        want = max(1.0, (off - on) / STEP)
        assert abs(duration - want) <= 2.0 / STEP_TICKS, (n, duration, want)
        assert velocity == 90
    assert ring_info(seq)[2] == 0   # nothing stale


def test_a_note_recorded_into_the_playheads_step_waits_for_the_next_pass(rr, router):
    """Live input reaches the chain directly; a note recorded into the step the playhead is in must not play there
    again (with quantisation rounding it forward to the next step: right after the live note). A second track at
    a finer step makes zynseq fetch the first track's events within its steps; the recorded note is inserted after
    the step's own note, where the track's next event index points"""
    lib, seq, rec = rr
    seq.setQuantizeNotes(1)
    fine = PATTERN + 1
    seq.selectPattern(fine)
    seq.clearNotes()
    seq.setStepsPerBeat(24)
    track = seq.addTrackToSequence(*SEQ0, 0)
    assert seq.addPattern(*SEQ0, track, 0, fine, True)
    seq.setChannel(*SEQ0, track, CHAN + 1)
    seq.selectPattern(PATTERN)
    assert seq.addNote(5, 50, 100, 0.5, 0.0)     # the step has a note already: recording inserts after it
    f0 = start_with_reference(router, seq, rec)
    lap = f0 + LOOP * (1 + (router.runner.frame_time + 4096 - f0) // LOOP)
    on, off = lap + 5 * STEP + 3600, lap + 5 * STEP + 4200               # step 5, offset 0.6 .. 0.7
    router.src.schedule([(on, bytes([0x90 | CHAN, 74, 90])), (off, bytes([0x80 | CHAN, 74, 0]))])
    rec.clear()
    router.rec.clear()
    router.runner.run_until(lap + LOOP + 5 * STEP)
    assert recorded(seq, 74) and abs(recorded(seq, 74)[0][0] - (5 * STEP + 3600) / TICK) <= TOL
    assert note_ons(router.rec.midi["ch0"], 74) == [on]                 # the live note only
    assert note_ons(rec.midi["seq"], 74) == []
    router.runner.run_until(lap + 2 * LOOP)
    played = note_ons(rec.midi["seq"], 74)
    assert len(played) == 1 and abs(played[0] - (lap + LOOP + 6 * STEP)) <= 1     # quantised to step 6
    assert note_ons(router.rec.midi["ch0"], 74) == [on] + played


def test_step_entry_from_the_ring(rr, router):
    """Stopped, recording on: a note-on enters a note at the playhead's step and advances it"""
    lib, seq, rec = rr
    seq.enableMidiRecord(True)
    router.runner.run(1024)
    step = seq.getPatternPlayhead()
    router.src.schedule([(router.runner.frame_time + 2048, bytes([0x90 | CHAN, 66, 77])),
                         (router.runner.frame_time + 2148, bytes([0x80 | CHAN, 66, 0]))])
    router.runner.run(8 * 1024)
    assert recorded(seq, 66) == [(step * STEP_TICKS, 1.0, 77)]
    assert seq.getPatternPlayhead() == (step + 1) % 16


def test_recording_into_a_loop_region(rr, router):
    """The pattern's loop region (steps 4..12): the sequence plays it from its start, a note lands at its
    pattern step (the region's start + the position), a note held across the region's end wraps by the region's
    length; the notes outside the region are kept"""
    lib, seq, rec = rr
    seq.setPatternLoop(PATTERN, 4, 12)
    region = 8 * STEP
    assert seq.addNote(4, REF, 100, 1.0, 0.0)            # the reference note at the region's start
    assert seq.addNote(0, 41, 100, 1.0, 0.0)             # outside the region: never plays, kept
    seq.setSequenceRepeat(*SEQ0, REPEAT_ENDLESS)
    seq.enableMidiRecord(True)
    rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(8 * 1024)
    refs = note_ons(rec.midi["seq"], REF)
    assert refs, rec.midi["seq"]
    f0 = refs[0]
    lap = f0 + region * (1 + (router.runner.frame_time + 4096 - f0) // region)
    notes = [(70, 2 * STEP + 1234, 2 * STEP + 1234 + 9000),     # step 4 + 2 + a fraction
             (73, region - 100, region - 100 + 9000)]            # across the region's end
    events = []
    for n, on, off in notes:
        events += [(lap + on, bytes([0x90 | CHAN, n, 90])), (lap + off, bytes([0x80 | CHAN, n, 0]))]
    router.src.schedule(sorted(events))
    router.runner.run_until(lap + region + 2 * STEP)
    for n, on, off in notes:
        got = recorded(seq, n)
        assert len(got) == 1, (n, got)
        start, duration, _ = got[0]
        assert abs(start - (4 * STEP_TICKS + on / TICK)) <= TOL, (n, start)
        assert abs(duration - (off - on) / STEP) <= 2.0 / STEP_TICKS, (n, duration)
    assert recorded(seq, 41) == [(0, 1.0, 100)]
    assert note_ons(rec.midi["seq"], 41) == []


def test_step_entry_in_a_loop_region(rr, router):
    """Stopped, recording on: the playhead is at the region's start, step entry advances within the region and
    wraps to its start"""
    lib, seq, rec = rr
    seq.setPatternLoop(PATTERN, 4, 6)
    seq.enableMidiRecord(True)
    router.runner.run(1024)
    assert seq.getPatternPlayhead() == 4
    for note in (66, 67):
        t = router.runner.frame_time
        router.src.schedule([(t + 2048, bytes([0x90 | CHAN, note, 77])), (t + 2148, bytes([0x80 | CHAN, note, 0]))])
        router.runner.run(8 * 1024)
    assert recorded(seq, 66) == [(4 * STEP_TICKS, 1.0, 77)] and recorded(seq, 67) == [(5 * STEP_TICKS, 1.0, 77)]
    assert seq.getPatternPlayhead() == 4                 # wrapped to the region's start


def test_song_select_from_the_ring(rr, router):
    lib, seq, rec = rr
    lib.zmip_set_flag_system(0, 1)
    seq.setScene(1)             # (there is a scene 1)
    seq.setScene(0)
    router.src.schedule([(router.runner.frame_time + 2048, bytes([0xF3, 1]))])
    router.runner.run(8 * 1024)
    assert seq.getScene() == 1
    seq.setScene(0)


def test_nothing_recorded_without_the_ring(rr, router):
    lib, seq, rec = rr
    seq.setRecordRing(None)
    router.runner.run(1024)
    assert ring_info(seq)[0] == 0
    seq.enableMidiRecord(True)
    router.src.schedule([(router.runner.frame_time + 2048, bytes([0x90 | CHAN, 67, 77]))])
    router.runner.run(8 * 1024)
    assert recorded(seq, 67) == []
    assert seq.setRecordRing(step_ring_address(lib)) == 0


def test_a_ring_of_another_version_is_refused(rr, router):
    lib, seq, rec = rr
    bad = (ctypes.c_uint8 * (128 + 32 * 4))()
    h = ZynRing.from_buffer(bad)
    h.magic, h.version, h.record_size, h.capacity = ZYNRING_MAGIC, 3, 32, 4
    assert seq.setRecordRing(ctypes.addressof(bad)) == -1
    h.version, h.record_size = 1, 16    # v1 (16-byte records): no v1 reader is kept
    assert seq.setRecordRing(ctypes.addressof(bad)) == -1
    h.version, h.record_size = 2, 16
    assert seq.setRecordRing(ctypes.addressof(bad)) == -1
    h.record_size, h.capacity = 32, 3
    assert seq.setRecordRing(ctypes.addressof(bad)) == -1
    assert ring_info(seq)[0] == 1    # still the router's
