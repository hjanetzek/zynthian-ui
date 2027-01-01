"""A pattern's loop region (setPatternLoop / setPatternLoopOn, docs/qt-pattern-loop.md) on the REAL libzynseq.so, on
a dummy jackd in freewheel: the pattern plays only its region (non-destructive: the notes outside are kept), its
block and the sequence are as long as the region, notes are cut at the region's end (no stuck notes across the
wrap), a locate lands in the region; the region is saved in the pattern's state; loop off plays the whole pattern.

Timing at 120 BPM, 4 steps per beat: 1 beat = 24000 frames @48 kHz, 1 step = 6000 frames."""

import json

import pytest

from tests.native.zynseq.conftest import MODE_END_IMMEDIATE, MODE_START_IMMEDIATE, REPEAT_ENDLESS, STARTING, STOPPED
from tests.native.zynseq.test_sequence import BEAT, PPQN, SEQ0, Rig

pytestmark = [pytest.mark.native, pytest.mark.jack]

PATTERN = 1200


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def pad(seq, rig):
    """Sequence 0/0/0 (a launcher pad: endless) with ONE pattern of 16 beats: a note on each beat, C4 + beat, on
    channel 3"""
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    seq.setStepsPerBeat(4)
    seq.setBeatsInPattern(PATTERN, 16)
    for beat in range(16):
        seq.addNote(beat * 4, 60 + beat, 100, 1.0, 0.0)
    seq.clearSequence(*SEQ0)
    assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
    seq.setChannel(*SEQ0, 0, 3)
    seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_IMMEDIATE)
    seq.setSequenceRepeat(*SEQ0, REPEAT_ENDLESS)
    rig.run(0.3)
    rig.rec.clear()
    yield seq
    seq.setPlayState(*SEQ0, STOPPED)
    rig.run(0.2)


def ons(rig, chan=3):
    return [(f, d[1]) for f, d in rig.rec.midi["out"] if d[0] == 0x90 | chan and d[2] > 0]


def play(seq, rig, seconds):
    seq.setPlayState(*SEQ0, STARTING)
    rig.run(seconds)
    seq.setPlayState(*SEQ0, STOPPED)
    rig.run(0.2)


def loop_of(seq, pattern=PATTERN):
    return seq.getPatternLoopStart(pattern), seq.getPatternLoopEnd(pattern), seq.getPatternLoopOn(pattern)


def test_the_default_is_the_whole_pattern_and_on(pad):
    assert loop_of(pad) == (0, 64, True)
    assert "loop" not in json.loads(pad.getPatternState(PATTERN))
    assert pad.getSequenceLength(*SEQ0) == 16 * PPQN


def test_the_pattern_plays_its_region_again_and_again(pad, rig):
    pad.setPatternLoop(PATTERN, 8, 24)                    # beats 2 .. 6
    assert loop_of(pad) == (8, 24, True)
    assert pad.getSequenceLength(*SEQ0) == 4 * PPQN       # the pad is as long as the region
    play(pad, rig, 4.3)                                   # 8 beats and a bit
    got = ons(rig)
    assert [n for _, n in got][:9] == [62, 63, 64, 65, 62, 63, 64, 65, 62]
    assert all(b[0] - a[0] == BEAT for a, b in zip(got[:9], got[1:9]))
    # non-destructive: the notes outside the region are still there
    assert len([e for e in json.loads(pad.getPatternState(PATTERN))["events"] if e[3] == 0x90]) == 16


def test_notes_are_cut_at_the_regions_end_no_stuck_notes(pad, rig):
    """A note running past the region's end ends there (a tick before the region starts again): every note-on has
    its note-off, before the region's start plays again"""
    pad.selectPattern(PATTERN)
    pad.addNote(20, 90, 100, 12.0, 0.0)                   # beat 5, 3 beats long: past the end (beat 6)
    pad.setPatternLoop(PATTERN, 8, 24)
    play(pad, rig, 4.3)
    events = [(f, d) for f, d in rig.rec.midi["out"] if d[0] & 0x0F == 3]
    long_on = [f for f, d in events if d[0] == 0x93 and d[1] == 90 and d[2]]
    long_off = [f for f, d in events if (d[0] == 0x83 or (d[0] == 0x93 and d[2] == 0)) and d[1] == 90]
    assert len(long_on) >= 2 and len(long_off) == len(long_on)
    restart = [f for f, n in ons(rig) if n == 62]
    assert long_off[0] < restart[1] and restart[1] - long_off[0] < 50     # cut at the end, not 2 beats later
    for note in {d[1] for _, d in events if d[0] == 0x93 and d[2]}:
        n_on = len([1 for _, d in events if d[0] == 0x93 and d[1] == note and d[2]])
        n_off = len([1 for _, d in events if d[1] == note and (d[0] == 0x83 or (d[0] == 0x93 and d[2] == 0))])
        assert n_on == n_off, note


def test_loop_off_plays_the_whole_pattern_and_keeps_the_region(pad, rig):
    pad.setPatternLoop(PATTERN, 8, 24)
    pad.setPatternLoopOn(PATTERN, False)
    assert loop_of(pad) == (8, 24, False)
    assert pad.getSequenceLength(*SEQ0) == 16 * PPQN
    play(pad, rig, 1.2)
    assert [n for _, n in ons(rig)][:3] == [60, 61, 62]
    pad.setPatternLoopOn(PATTERN, True)
    assert pad.getSequenceLength(*SEQ0) == 4 * PPQN


def test_a_locate_lands_in_the_region(pad, rig):
    pad.setPatternLoop(PATTERN, 8, 24)
    pad.setSequencePlayPosition(*SEQ0, PPQN)              # a beat into the block: the region's second beat
    play(pad, rig, 1.2)
    assert [n for _, n in ons(rig)][:3] == [63, 64, 65]


def test_the_region_is_clamped_follows_the_length_and_the_steps_per_beat(pad):
    pad.setPatternLoop(PATTERN, 8, 200)
    assert loop_of(pad)[:2] == (8, 64)                    # into the pattern (its end: follows it)
    pad.setPatternLoop(PATTERN, 8, 4)
    assert loop_of(pad)[:2] == (0, 64)                    # end before start: none
    pad.setPatternLoop(PATTERN, 8, 24)
    pad.selectPattern(PATTERN)
    pad.setStepsPerBeat(8)
    assert loop_of(pad)[:2] == (16, 48)                   # the same beats
    pad.setStepsPerBeat(4)
    pad.setBeatsInPattern(PATTERN, 5)                     # 20 steps: the region's end is cut there
    assert loop_of(pad)[:2] == (8, 20)
    pad.setBeatsInPattern(PATTERN, 8)
    assert loop_of(pad)[:2] == (8, 32)                    # ... and follows the end from then on
    pad.setBeatsInPattern(PATTERN, 2)                     # the region's start is out: none
    assert loop_of(pad)[:2] == (0, 8)


def test_the_region_is_saved_in_the_state(pad, rig):
    pad.setPatternLoop(PATTERN, 8, 24)
    pad.setPatternLoopOn(PATTERN, False)
    assert json.loads(pad.getPatternState(PATTERN))["loop"] == {"start": 8, "end": 24, "on": False}
    state = pad.getState()
    pad.reset()
    assert loop_of(pad) == (0, 16, True)                  # (the default pattern of 4 beats)
    assert pad.setState(state)
    assert loop_of(pad) == (8, 24, False)
    pad.setPatternLoopOn(PATTERN, True)
    rig.run(0.2)
    rig.rec.clear()
    play(pad, rig, 1.2)
    assert [n for _, n in ons(rig)][:2] == [62, 63]
    # setPattern() (a pattern's JSON) without "loop": none, on
    pad.setPattern(PATTERN, json.dumps({"beats": 16, "steps": 64, "events": []}).encode())
    assert loop_of(pad) == (0, 64, True)


def test_a_sequence_block_is_as_long_as_the_region(pad, rig):
    """Two blocks of the pattern on a track (at 0 and 16 beats): each plays the region once, the second one
    starts at its place (the gap is silent); the sequence ends after the last block's region"""
    assert pad.addPattern(*SEQ0, 0, 16 * PPQN, PATTERN, True)
    pad.setPatternLoop(PATTERN, 8, 24)
    pad.setSequenceRepeat(*SEQ0, 1)
    assert pad.getSequenceLength(*SEQ0) == 20 * PPQN
    play(pad, rig, 10.5)
    got = ons(rig)
    assert [n for _, n in got] == [62, 63, 64, 65] * 2
    assert got[4][0] - got[0][0] == 16 * BEAT


# --- a region changed while the pattern plays: the play position is kept in pattern time ---------------------

def beats_of(rig, start_frame):
    """The notes played from start_frame on, as beats of the pattern (note 60 + beat)"""
    return [n - 60 for f, n in ons(rig) if f >= start_frame]


def play_region_then(pad, rig, change, before=1.3, after=4.2):
    """Play bar 3 (beats 8..11) as the loop region, change the region `before` seconds in (beat 8 + 2.6),
    play `after` seconds more: the beats played after the change"""
    pad.setPatternLoop(PATTERN, 32, 48)
    pad.setPlayState(*SEQ0, STARTING)
    rig.run(before)
    t = rig.runner.frame_time
    change()
    rig.run(after)
    pad.setPlayState(*SEQ0, STOPPED)
    rig.run(0.2)
    return beats_of(rig, t)


# The global position G: where the unlooped pattern is, in sync with the transport (the sequence's elapsed clocks
# since its start, modulo the pattern's 16 beats). Bar 3 (beats 8..11) loops from the start; the change comes
# 2.6 beats in: G = beat 2.6

def test_growing_the_region_goes_to_the_global_position(pad, rig):
    """Bar 3 looping, grown to the whole pattern: it plays from where the unlooped pattern is (beat 2.6: 3, 4,
    5 ...), not on into bar 4, not from the pattern's start"""
    got = play_region_then(pad, rig, lambda: pad.setPatternLoop(PATTERN, 0, 0))
    assert got[:5] == [3, 4, 5, 6, 7]


def test_loop_off_goes_to_the_global_position(pad, rig):
    got = play_region_then(pad, rig, lambda: pad.setPatternLoopOn(PATTERN, False))
    assert got[:5] == [3, 4, 5, 6, 7]


def test_a_region_over_the_global_position_plays_from_it(pad, rig):
    """Moved to beats 0..3: G (2.6) is inside, so 3, then the region again"""
    got = play_region_then(pad, rig, lambda: pad.setPatternLoop(PATTERN, 0, 16))
    assert got[:5] == [3, 0, 1, 2, 3]


@pytest.mark.parametrize("start, end, expect", [(40, 56, [13, 10, 11, 12, 13]),   # moved: beats 10..13
                                                (32, 40, [9, 8, 9, 8]),           # shrunk: beats 8, 9
                                                (48, 64, [15, 12, 13, 14])])      # bar 4
def test_a_region_away_from_the_global_position_loops_phase_aligned(pad, rig, start, end, expect):
    """G outside the new region: the region loops with its start on multiples of its length from the start
    (2.6 beats in: 2.6 into a 4-beat region, 0.6 into a 2-beat one), at once"""
    t = []

    def change():
        t.append(rig.runner.frame_time)
        pad.setPatternLoop(PATTERN, start, end)
    got = play_region_then(pad, rig, change)
    assert got[:len(expect)] == expect
    first = next(f for f, n in ons(rig) if f >= t[0])
    assert first - t[0] < 24000                            # within the beat it is in


@pytest.mark.parametrize("start, end, expect", [(32, 48, [11, 8, 9, 10]),   # bar 3: G (2.6) outside, aligned
                                                (0, 16, [3, 0, 1, 2])])     # bar 1: G inside
def test_loop_on_while_playing(pad, rig, start, end, expect):
    pad.setPatternLoop(PATTERN, start, end)
    pad.setPatternLoopOn(PATTERN, False)
    pad.setPlayState(*SEQ0, STARTING)
    rig.run(1.3)                                          # beat 2.6
    t = rig.runner.frame_time
    pad.setPatternLoopOn(PATTERN, True)
    rig.run(2.2)
    pad.setPlayState(*SEQ0, STOPPED)
    rig.run(0.2)
    assert beats_of(rig, t)[:len(expect)] == expect


def test_the_elapsed_clocks_run_on_across_the_region_and_a_locate_starts_them_again(pad, rig):
    pad.setPatternLoop(PATTERN, 32, 40)                   # 2 beats
    pad.setPlayState(*SEQ0, STARTING)
    rig.run(2.5)                                          # 5 beats
    elapsed = pad.getSequenceElapsed(*SEQ0)
    assert abs(elapsed - 5 * PPQN) < PPQN // 4 and pad.getSequencePlayPosition(*SEQ0) < 2 * PPQN
    pad.setSequencePlayPosition(*SEQ0, PPQN)
    rig.run(0.05)
    assert pad.getSequenceElapsed(*SEQ0) < PPQN + PPQN // 2
