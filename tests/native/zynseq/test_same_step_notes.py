"""zynseq: two notes of one pitch starting on one step (note ids design, zynthian-stuff
research/2026-12-22-note-ids-design.md step e), data only, on the REAL libzynseq.so: addNoteKeep keeps a note of the
same pitch on the step (only an identical one goes), addNote still replaces it (the editors change a note's length that
way); the pattern's JSON, copy (copyPattern, the paste buffer), paste and undo keep both; both play. And zynseq's note
ids: every note-on gets one (origin 1), unique, its note-off carries it, per track.

Timing at 120 BPM and 4 steps per beat: 1 step = 6000 frames."""

import ctypes
import json

import pytest

from tests.native.zynseq.conftest import MODE_END_END, MODE_START_IMMEDIATE, STARTING, STOPPED
from tests.native.zynseq.test_sequence import Rig

pytestmark = [pytest.mark.native, pytest.mark.jack]

PATTERN = 1401
SEQ0 = (0, 0, 0)
STEP = 6000
CHAN = 4


@pytest.fixture
def pat(seq):
    seq.addNoteKeep.argtypes = [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_float, ctypes.c_float]
    seq.addNoteKeep.restype = ctypes.c_bool
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    return seq


def notes(seq, pattern=PATTERN):
    """[(step, note, duration, offset, velocity)] sorted"""
    evs = json.loads(seq.getPatternState(pattern))["events"]
    return sorted((e[0], e[4], e[2], e[1], e[6]) for e in evs if e[3] == 0x90)


def test_add_note_keep_and_replace(pat):
    assert pat.addNote(2, 60, 100, 4.0, 0.0)
    assert pat.addNoteKeep(2, 60, 90, 1.0, 0.0)
    assert notes(pat) == [(2, 60, 1.0, 0.0, 90), (2, 60, 4.0, 0.0, 100)]
    # an identical one (offset and duration) replaces
    assert pat.addNoteKeep(2, 60, 70, 1.0, 0.0)
    assert notes(pat) == [(2, 60, 1.0, 0.0, 70), (2, 60, 4.0, 0.0, 100)]
    # another offset is another note
    assert pat.addNoteKeep(2, 60, 50, 1.0, 0.5)
    assert len(notes(pat)) == 3
    # addNote replaces the step's notes of the pitch (the editors' change of a note's duration)
    assert pat.addNote(2, 60, 100, 2.0, 0.0)
    assert notes(pat) == [(2, 60, 2.0, 0.0, 100)]


def test_json_copy_paste_and_undo_keep_both(pat):
    pat.copyPatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint8,
                                      ctypes.c_uint8, ctypes.c_bool]
    pat.copyPatternBuffer.restype = ctypes.c_uint32
    pat.pastePatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_float, ctypes.c_int8, ctypes.c_bool]
    pat.savePatternSnapshot()
    assert pat.addNote(0, 60, 100, 4.0, 0.0) and pat.addNoteKeep(0, 60, 80, 2.0, 0.0)
    pat.savePatternSnapshot()
    both = [(0, 60, 2.0, 0.0, 80), (0, 60, 4.0, 0.0, 100)]
    # the JSON (as a snapshot keeps it) back
    state = pat.getPatternState(PATTERN)
    pat.clearNotes()
    pat.setPattern(PATTERN, state)
    assert notes(pat) == both
    # copy the pattern
    pat.copyPattern(PATTERN, PATTERN + 1)
    assert notes(pat, PATTERN + 1) == both
    # the paste buffer, pasted 4 steps later over a note of the pitch that was there (it goes)
    assert pat.addNote(4, 60, 30, 1.0, 0.0)
    assert pat.copyPatternBuffer(PATTERN, 0, 0, 0, 127, False) == 2
    pat.pastePatternBuffer(PATTERN, 4, 0.0, 0, True)
    assert notes(pat) == both + [(4, 60, 2.0, 0.0, 80), (4, 60, 4.0, 0.0, 100)]
    # undo and redo
    pat.savePatternSnapshot()
    assert pat.undoPattern()
    assert notes(pat) == both
    assert pat.redoPattern()
    assert len(notes(pat)) == 4


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


def test_both_play(pat, rig):
    assert pat.addNote(0, 60, 100, 4.0, 0.0) and pat.addNoteKeep(0, 60, 80, 2.0, 0.0)
    assert pat.addPattern(*SEQ0, 0, 0, PATTERN, True)
    pat.setChannel(*SEQ0, 0, CHAN)
    pat.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    pat.setSequenceRepeat(*SEQ0, 1)
    rig.rec.clear()
    pat.setPlayState(*SEQ0, STARTING)
    rig.run(2.0)
    pat.setPlayState(*SEQ0, STOPPED)
    out = [(f, d) for f, d in rig.rec.midi["out"] if d[0] & 0x0F == CHAN and d[1] == 60]
    ons = [(f, d[2]) for f, d in out if d[0] & 0xF0 == 0x90 and d[2]]
    offs = [f for f, d in out if d[0] & 0xF0 == 0x80 or (d[0] & 0xF0 == 0x90 and not d[2])]
    assert len(ons) == 2 and ons[0][0] == ons[1][0] and sorted(v for _, v in ons) == [80, 100]
    assert len(offs) == 2 and offs[1] - offs[0] == pytest.approx(2 * STEP, abs=20)


def test_note_ids_origin_1_per_note_and_track(pat, rig):
    """With a lanes reader attached the ring shows zynseq's ids: origin 1, one per note-on, unique, each note-off
    with its note-on's; two tracks interleaving their notes keep theirs"""
    from zynlibs.zynmod import zynmod
    pat.getLaneRing.restype, pat.getLaneRing.argtypes = ctypes.c_void_p, []
    ring = zynmod.LaneRing.from_address(pat.getLaneRing())
    for step in range(0, 16, 2):
        assert pat.addNote(step, 60, 100, 3.0, 0.0)      # overlapping C4s
    pat.selectPattern(PATTERN + 2)
    pat.clearNotes()
    for step in range(1, 16, 2):
        assert pat.addNote(step, 62, 100, 1.0, 0.0)
    assert pat.addPattern(*SEQ0, 0, 0, PATTERN, True)
    track = pat.addTrackToSequence(*SEQ0, 0)
    assert pat.addPattern(*SEQ0, track, 0, PATTERN + 2, True)
    pat.setChannel(*SEQ0, 0, CHAN)
    pat.setChannel(*SEQ0, track, CHAN + 1)
    pat.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    pat.setSequenceRepeat(*SEQ0, 1)
    stall = ring.hdr.stall_cycles
    ring.hdr.stall_cycles = 0          # (this reader reads at the end only: zynseq's watchdog would evict it)
    c = ring.claim()
    assert c is not None
    try:
        pat.setPlayState(*SEQ0, STARTING)
        rig.run(2.5)
        pat.setPlayState(*SEQ0, STOPPED)
        recs = ring.records(c)
    finally:
        ring.unclaim(c)
        ring.hdr.stall_cycles = stall
    ons = [(r.id, r.channel, r.note) for r in recs if r.kind == zynmod.LANES_NOTE_ON]
    offs = [(r.id, r.channel, r.note) for r in recs if r.kind == zynmod.LANES_NOTE_OFF]
    assert len(ons) == 16 and len(offs) == 16
    assert all(id >> 28 == 1 and id & 0x0FFFFFFF for id, _, _ in ons)
    assert len({id for id, _, _ in ons}) == 16
    assert sorted(offs) == sorted(ons)
