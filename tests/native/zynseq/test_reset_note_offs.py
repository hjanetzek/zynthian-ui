"""zynseq: the notes still sounding on zynseq:output get their note-offs when the sequencer is stopped, reset or a
state is loaded (a snapshot load: stop(), reset(), setState()). stop() cleared the schedule with their note-offs,
reset() and setState() delete the sequences that play them: whatever zynseq:output feeds kept them on.

stop(), reset() and setState() queue a note-off for each sounding note (under lockSeq, in the schedule) that the
process callback sends at the next period, also into the seq ring with the note's id (our fork: note ids; the
ring's checks are left out with a libzynseq without it). Notes that already ended get none, and the old state's
notes still in the schedule don't play after it.

The REAL libzynseq.so on the dummy jackd (freewheel), recorded on zynseq:output and read from the seq ring. The
release runs in freewheel mode too (release()): reset() and setState() hold lockSeq for milliseconds (a period or
more on a slow runner), and in real time the cycle that waits for it is late: its output, the note-offs, could be
lost with the xrun (zynseq keeps a late cycle's events for the next period, but the test doesn't rely on timing).
Timing: 30 BPM (the notes sounding for long, as freewheel runs cycles between the calls), 4 steps per beat: a step
is 24000 frames; the period is 256 frames."""

import ctypes

import pytest

from tests.native.zynseq.conftest import MODE_END_END, MODE_START_IMMEDIATE, STARTING
from tests.native.zynseq.test_sequence import Rig

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
PATTERN = 1500
CHAN = 3
TEMPO = 30.0
STEP = 24000
LONG, SHORT = 60, 64          # LONG still sounds at the reset, SHORT ended before it
PERIODS = 3                   # the note-offs come within this many periods (the next one, a late one: the one after)


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def ring(seq, rig):
    """A reader on zynseq's seq ring (the router's place), drained between runs (no watchdog); None: no seq ring"""
    if not hasattr(seq, "getSeqRing"):
        yield None
        return
    from tests.native.stepring import RingReader
    seq.getSeqRing.restype, seq.getSeqRing.argtypes = ctypes.c_void_p, []
    reader = RingReader(seq.getSeqRing())
    reader.attach()
    rig.runner.run(1024)
    stall = reader.hdr.stall_cycles
    reader.hdr.stall_cycles = 0
    try:
        yield reader
    finally:
        reader.detach()
        reader.hdr.stall_cycles = stall


@pytest.fixture
def playing(seq, rig, ring):
    """LONG (8 steps) and SHORT (1 step) at step 0 on CHAN, played into step 3: LONG sounds, SHORT ended.
    Returns the state from before the play (nothing playing) and LONG's note id (from the seq ring, if any)"""
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    assert seq.addNote(0, LONG, 100, 8.0, 0.0)
    assert seq.addNote(0, SHORT, 100, 1.0, 0.0)
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, CHAN)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    seq.setSequenceRepeat(*SEQ0, 1)
    seq.setTempo(TEMPO)
    state = seq.getState()
    rig.run(0.2)
    rig.rec.clear()
    ring_notes(ring)
    seq.setPlayState(*SEQ0, STARTING)
    rig.runner.run(3 * STEP)
    sent = notes(rig.rec.midi["out"])
    assert [(on, key) for _, on, key in sent] == [(True, LONG), (True, SHORT), (False, SHORT)], sent
    long_id = None
    if ring:
        ons = [r.id for r in ring_notes(ring) if r.on and r.key == LONG]
        assert len(ons) == 1 and ons[0]
        long_id = ons[0]
    rig.rec.clear()
    return state, long_id


def notes(events, chan=CHAN):
    """[(frame, on, key)] of chan's note events"""
    return [(f, d[0] & 0xF0 == 0x90 and d[2] > 0, d[1]) for f, d in events
            if d[0] & 0x0F == chan and d[0] & 0xF0 in (0x80, 0x90)]


class RingNote:
    def __init__(self, rec):
        self.frame, self.id, self.key = rec.frame, rec.id, rec.data[1]
        self.on = rec.data[0] & 0xF0 == 0x90 and rec.data[2] > 0


def ring_notes(ring, chan=CHAN):
    """The seq ring's note records since the last call ([] without a ring)"""
    if ring is None:
        return []
    return [RingNote(r) for r in ring.drain_records()
            if r.data[0] & 0x0F == chan and r.data[0] & 0xF0 in (0x80, 0x90)]


def release(seq, rig, op, state=None):
    """op's calls in freewheel mode, then PERIODS periods: (the frame time before the calls, after them)"""
    with rig.runner.freewheeling():
        start = rig.runner.frame_time
        if op == "stop":
            seq.stop()
        elif op == "reset":
            seq.reset()
        elif op == "setState":
            assert seq.setState(state)
        elif op == "stop+reset":
            seq.stop()
            seq.reset()
        else:                                # a snapshot load: clean_sequences() and set_state()
            seq.stop()
            seq.reset()
            assert seq.setState(state)
        end = rig.runner.frame_time
        rig.runner.run(PERIODS * 256)
    return start, end


@pytest.mark.parametrize("op", ["stop", "reset", "setState", "snapshot load"])
def test_sounding_notes_get_their_note_offs(seq, rig, ring, playing, op):
    state, long_id = playing
    start, end = release(seq, rig, op, state)
    sent = notes(rig.rec.midi["out"])
    assert [(on, key) for _, on, key in sent] == [(False, LONG)], "one note-off, for the sounding note only"
    assert start <= sent[0][0] <= end + (PERIODS + 1) * 256
    if ring:
        recs = ring_notes(ring)
        assert [(r.on, r.key, r.id) for r in recs] == [(False, LONG, long_id)], "the seq ring: with the note's id"
        assert recs[0].frame == sent[0][0]
    # Nothing later: the old state's note-off isn't sent too, and nothing plays (the state loaded isn't playing)
    rig.rec.clear()
    rig.runner.run(10 * STEP)
    assert notes(rig.rec.midi["out"]) == []
    assert ring_notes(ring) == []


def test_nothing_sounding_no_note_offs(seq, rig, ring, playing):
    state, _ = playing
    rig.runner.run(6 * STEP)                    # LONG ended too (8 steps)
    assert [(on, key) for _, on, key in notes(rig.rec.midi["out"])] == [(False, LONG)]
    rig.rec.clear()
    ring_notes(ring)
    release(seq, rig, "snapshot load", state)
    rig.runner.run(10 * 256)
    assert notes(rig.rec.midi["out"]) == []
    assert ring_notes(ring) == []


def test_a_stuttered_note_gets_one_note_off_with_its_last_retriggers_id(seq, rig, ring):
    """A stutter re-triggers the note (with a new id each time): the release ends the sounding retrigger"""
    seq.setNoteStutter.argtypes = [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]
    seq.setNoteStutter.restype = None
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    assert seq.addNote(0, LONG, 100, 8.0, 0.0)
    seq.setNoteStutter(0, LONG, 2, 0, 0)          # a retrigger every half step
    seq.setTempo(TEMPO)
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, CHAN)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    seq.setSequenceRepeat(*SEQ0, 1)
    rig.run(0.2)
    rig.rec.clear()
    ring_notes(ring)
    seq.setPlayState(*SEQ0, STARTING)
    rig.runner.run(3 * STEP + STEP // 4)          # a quarter step into a retrigger
    sent = notes(rig.rec.midi["out"])
    assert sent and sent[-1][1] and len([n for n in sent if n[1]]) > 1, "it re-triggered and sounds"
    recs = ring_notes(ring)
    rig.rec.clear()
    release(seq, rig, "stop+reset")
    assert [(on, key) for _, on, key in notes(rig.rec.midi["out"])] == [(False, LONG)]
    if ring:
        assert recs[-1].on
        assert [(r.on, r.id) for r in ring_notes(ring)] == [(False, recs[-1].id)]
    rig.rec.clear()
    rig.runner.run(10 * STEP)
    assert notes(rig.rec.midi["out"]) == []


def test_overlapping_notes_of_a_key_each_get_a_note_off_with_its_id(seq, rig, ring):
    """Two notes of one key sounding at once (as scenario 070's C4s): two note-offs (with the notes' ids)"""
    if not hasattr(seq, "addNoteKeep"):
        pytest.skip("no addNoteKeep(): a pattern can't hold two notes of a key that overlap")
    seq.addNoteKeep.restype = ctypes.c_bool
    seq.addNoteKeep.argtypes = [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_float, ctypes.c_float]
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    assert seq.addNote(0, LONG, 100, 8.0, 0.0)
    assert seq.addNoteKeep(1, LONG, 90, 8.0, 0.0)
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, CHAN)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    seq.setSequenceRepeat(*SEQ0, 1)
    seq.setTempo(TEMPO)
    state = seq.getState()
    rig.run(0.2)
    rig.rec.clear()
    ring_notes(ring)
    seq.setPlayState(*SEQ0, STARTING)
    rig.runner.run(3 * STEP)
    assert [(on, key) for _, on, key in notes(rig.rec.midi["out"])] == [(True, LONG), (True, LONG)]
    ons = [r.id for r in ring_notes(ring) if r.on]
    assert not ring or len(ons) == 2 and len(set(ons)) == 2
    rig.rec.clear()
    release(seq, rig, "snapshot load", state)
    assert [(on, key) for _, on, key in notes(rig.rec.midi["out"])] == [(False, LONG), (False, LONG)]
    assert sorted(r.id for r in ring_notes(ring) if not r.on) == sorted(ons), "each note-off with a note's id"
    rig.rec.clear()
    rig.runner.run(10 * STEP)
    assert notes(rig.rec.midi["out"]) == []
