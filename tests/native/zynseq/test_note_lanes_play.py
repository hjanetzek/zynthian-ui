"""zynseq note lanes played as polyphonic key pressure (clip lanes B3) on the REAL libzynseq.so, recorded on the
``output`` JACK port (dummy jackd, freewheel).

Lane 1 of a note's curve set goes out as poly pressure (0xA0 | channel, the note's key) from its note-on up to
its note-off, one value per sequencer tick (1920 per beat) while the 7-bit value changes, as CC interpolation;
the pattern's "polyPressure" option switches it off.

Timing at 120 BPM and 4 steps per beat: 1 step = 6000 frames = 480 ticks (12.5 frames per tick).
"""

import ctypes
import json

import pytest

from tests.native.zynseq.conftest import MODE_END_END, MODE_START_IMMEDIATE, STARTING
from tests.native.zynseq.test_sequence import Rig

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
STEP = 6000
TICK = STEP / 480
PATTERN = 1000
CHAN = 3


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def song(seq, rig):
    seq.addNoteLanesJson.argtypes = [ctypes.c_char_p]
    seq.addNoteLanesJson.restype = ctypes.c_int64
    seq.setNoteLanesId.argtypes = [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint32]
    seq.setNoteLanesId.restype = ctypes.c_bool
    seq.setPatternLanesJson.argtypes = [ctypes.c_uint32, ctypes.c_char_p]
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, CHAN)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
    seq.setSequenceRepeat(*SEQ0, 1)
    rig.run(0.3)
    rig.rec.clear()
    return seq


def note_with_lane(lib, step, note, dur, points):
    lib.addNote(step, note, 100, dur, 0.0)
    id = lib.addNoteLanesJson(json.dumps({"lanes": [{"points": points}]}).encode())
    assert id > 0
    assert lib.setNoteLanesId(step, note, id)


def play(lib, rig):
    lib.setPlayState(*SEQ0, STARTING)
    rig.run(2.5)
    return rig.events()


def test_lane_1_ramp_goes_out_as_poly_pressure_per_tick(song, rig):
    note_with_lane(song, 0, 60, 2.0, [[0.0, 0, 1, 0], [2.0, 65535, 1, 0]])
    ev = play(song, rig)
    on = [f for f, d in ev if d == bytes([0x90 | CHAN, 60, 100])]
    off = [f for f, d in ev if d[0] == 0x80 | CHAN and d[1] == 60]
    at = [(f, d[2]) for f, d in ev if d[0] == 0xA0 | CHAN]
    assert len(on) == 1 and len(off) == 1
    assert all(d[1] == 60 for f, d in ev if d[0] == 0xA0 | CHAN)          # the note's key
    values = [v for _, v in at]
    assert values == sorted(set(values))                                    # only on change, rising
    assert values[0] == 0 and values[-1] >= 126
    assert len(values) >= 120
    assert at[0][0] == on[0]                                                # the first with the note-on
    assert all(on[0] <= f < off[0] for f, _ in at)                         # while the note sounds
    for f, v in at[1:]:                     # on the ramp: the tick where the rounded value reaches v
        assert f - on[0] == pytest.approx((v - 0.5) / 127 * 2 * STEP, abs=TICK * 1.5)
    assert off[0] - on[0] == pytest.approx(2 * STEP, abs=40)               # note-off unchanged


def test_step_shape_sends_one_value_per_breakpoint(song, rig):
    note_with_lane(song, 0, 62, 4.0, [[0.0, 32768, 0, 0], [1.0, 65535, 0, 0], [3.0, 0, 0, 0]])
    ev = play(song, rig)
    on = next(f for f, d in ev if d[0] == 0x90 | CHAN)
    at = [(f - on, d[2]) for f, d in ev if d[0] == 0xA0 | CHAN]
    assert [v for _, v in at] == [64, 127, 0]
    assert [f for f, _ in at] == [0, pytest.approx(STEP, abs=TICK), pytest.approx(3 * STEP, abs=TICK)]


def test_each_note_its_own_curve(song, rig):
    note_with_lane(song, 0, 60, 2.0, [[0.0, 65535, 0, 0]])
    note_with_lane(song, 0, 64, 2.0, [[0.0, 0, 0, 0], [1.0, 32768, 0, 0]])
    ev = play(song, rig)
    at = {}
    for f, d in ev:
        if d[0] == 0xA0 | CHAN:
            at.setdefault(d[1], []).append(d[2])
    assert at == {60: [127], 64: [0, 64]}


def test_poly_pressure_option_off_sends_none(song, rig):
    note_with_lane(song, 0, 60, 2.0, [[0.0, 0, 1, 0], [2.0, 65535, 1, 0]])
    assert song.setPatternLanesJson(PATTERN, json.dumps({"polyPressure": False}).encode())
    ev = play(song, rig)
    assert not [d for _, d in ev if d[0] & 0xF0 == 0xA0]
    assert [d[0] & 0xF0 for _, d in ev] == [0x90, 0x80]


def test_notes_without_lanes_play_as_before(song, rig):
    song.addNote(0, 60, 100, 1.0, 0.0)
    ev = play(song, rig)
    assert [d for _, d in ev] == [bytes([0x90 | CHAN, 60, 100]), bytes([0x80 | CHAN, 60, 0])]
