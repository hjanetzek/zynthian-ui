"""zynseq note stutter on the REAL libzynseq.so, recorded on the ``output`` JACK port (dummy jackd, freewheel).

A note with stutter speed S retriggers every clocks_per_step / S sequencer clocks until its note-off: the stutters
alternate note-off and note-on, then the note-off ends the note. A speed ramp adds the steps since the note-on
(up) or the steps left (down) to S (at most 32), so a long note at many steps per beat (24: 80 clocks per step)
reaches speeds above the clocks per step: those retrigger every clock (Track::getEvent()).
"""

import ctypes

import pytest

from tests.native.zynseq.conftest import MODE_END_END, MODE_START_IMMEDIATE, STARTING
from tests.native.zynseq.test_sequence import Rig

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
PATTERN = 1000
CHAN = 3
PPQN = 1920
RAMP_NONE, RAMP_UP, RAMP_DOWN = 0, 1, 2


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def song(seq, rig):
    seq.setNoteStutter.argtypes = [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8]
    seq.setNoteStutter.restype = None
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, CHAN)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    seq.setSequenceRepeat(*SEQ0, 1)
    rig.run(0.3)
    rig.rec.clear()
    return seq


def expected_notes(clocks_per_step, speed, duration, ramp):
    """(note-ons, note-offs) of a stuttered note at step 0, as Track::getEvent() schedules them"""
    end = duration * clocks_per_step - 1             # the note-off one clock before the next step
    time, ons, offs, count = 0, 1, 0, 0
    while True:
        elapsed = time // clocks_per_step
        s = speed + {RAMP_NONE: 0, RAMP_UP: elapsed, RAMP_DOWN: duration - elapsed}[ramp]
        time += 1 if s > clocks_per_step else clocks_per_step // s
        if time >= end:
            return ons, offs + 1
        if count % 2:
            ons += 1
        else:
            offs += 1
        count += 1


@pytest.mark.parametrize("steps_per_beat, speed, duration, ramp", [
    (4, 8, 1, RAMP_NONE),
    (24, 32, 1, RAMP_NONE),
    (4, 32, 8, RAMP_DOWN),
    (24, 32, 64, RAMP_DOWN),    # 96 .. 33 retriggers per step: every clock for the first 16 steps
    (24, 32, 90, RAMP_UP),      # 32 .. 121: every clock from step 48 on
])
def test_stutter_repeats(song, rig, steps_per_beat, speed, duration, ramp):
    """A stuttered note plays the expected retriggers, also faster than one per clock (speed > clocks per step)"""
    song.setStepsPerBeat(steps_per_beat)
    assert song.getStepsPerBeat() == steps_per_beat
    assert song.addNote(0, 60, 100, float(duration), 0.0)
    song.setNoteStutter(0, 60, speed, 0, ramp)
    song.setPlayState(*SEQ0, STARTING)
    rig.run(2.5)
    ev = rig.events()
    on = [f for f, d in ev if d[0] == 0x90 | CHAN and d[1] == 60]
    off = [f for f, d in ev if d[0] == 0x80 | CHAN and d[1] == 60]
    assert (len(on), len(off)) == expected_notes(PPQN // steps_per_beat, speed, duration, ramp)
    note_frames = duration * 48000 * 0.5 / steps_per_beat       # 120 BPM
    assert max(off) - on[0] == pytest.approx(note_frames, abs=20)   # all within the note
