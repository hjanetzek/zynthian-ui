"""zynseq: a block pasted between patterns with other steps per beat (copyPatternBuffer / pastePatternBuffer) on
the REAL libzynseq.so. The paste buffer keeps the steps per beat of the pattern it was copied from; the pasted
notes keep their time and length in beats (Pattern::pastePattern)."""

import ctypes

import pytest

pytestmark = [pytest.mark.native, pytest.mark.jack]

PATTERN = 999


@pytest.fixture
def pat(seq):
    """Library in default state with an empty pattern 999 selected."""
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    return seq


@pytest.mark.parametrize("spb_from, spb_to, notes, pasted", [
    # (step, note, duration, offset) copied at spb_from -> where they land at spb_to
    (4, 8, [(1, 60, 1.0, 0.0), (3, 62, 2.0, 0.0), (2, 64, 1.0, 0.5)],
           [(2, 60, 2.0, 0.0), (6, 62, 4.0, 0.0), (5, 64, 2.0, 0.0)]),
    (8, 4, [(2, 60, 2.0, 0.0), (6, 62, 4.0, 0.0), (3, 64, 1.0, 0.0), (5, 65, 1.0, 0.5)],
           [(1, 60, 1.0, 0.0), (3, 62, 2.0, 0.0), (1, 64, 0.5, 0.5), (2, 65, 0.5, 0.75)]),
])
def test_paste_between_steps_per_beat_keeps_the_musical_time(pat, spb_from, spb_to, notes, pasted):
    """A block copied from a pattern at one steps per beat and pasted into one at another lands at the same time
    in beats, as long in beats (copyPatternBuffer / pastePatternBuffer)"""
    pat.copyPatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint8,
                                      ctypes.c_uint8, ctypes.c_bool]
    pat.copyPatternBuffer.restype = ctypes.c_uint32
    pat.pastePatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_float, ctypes.c_int8,
                                       ctypes.c_bool]
    pat.pastePatternBuffer.restype = None
    pat.setStepsPerBeat(spb_from)
    for step, note, dur, offset in notes:
        assert pat.addNote(step, note, 100, dur, offset)
    assert pat.copyPatternBuffer(PATTERN, 0, pat.getSteps() - 1, 0, 127, False) == len(notes)
    dst = PATTERN + 1
    pat.selectPattern(dst)
    pat.clearNotes()
    pat.setStepsPerBeat(spb_to)
    pat.pastePatternBuffer(dst, 0, 0.0, 0, True)
    for step, note, dur, offset in pasted:
        assert pat.getNoteVelocity(step, note) == 100, (step, note)
        assert pat.getNoteStart(step, note) == step
        assert pat.getNoteDuration(step, note) == pytest.approx(dur)
        assert pat.getNoteOffset(step, note) == pytest.approx(offset)
    pat.setStepsPerBeat(4)
    pat.selectPattern(PATTERN)


def test_paste_between_steps_per_beat_moves_by_the_target_steps(pat):
    """The paste's step offset counts in the target's steps"""
    pat.copyPatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint8,
                                      ctypes.c_uint8, ctypes.c_bool]
    pat.copyPatternBuffer.restype = ctypes.c_uint32
    pat.pastePatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_float, ctypes.c_int8,
                                       ctypes.c_bool]
    pat.pastePatternBuffer.restype = None
    assert pat.addNote(1, 60, 100, 1.0, 0.0)                 # 4 steps per beat
    assert pat.copyPatternBuffer(PATTERN, 0, pat.getSteps() - 1, 0, 127, False) == 1
    dst = PATTERN + 1
    pat.selectPattern(dst)
    pat.clearNotes()
    pat.setStepsPerBeat(8)
    pat.pastePatternBuffer(dst, 3, 0.0, 2, True)
    assert pat.getNoteStart(5, 62) == 5                       # step 1 -> 2 at 8 per beat, + 3
    assert pat.getNoteDuration(5, 62) == pytest.approx(2.0)
    pat.setStepsPerBeat(4)
    pat.selectPattern(PATTERN)
