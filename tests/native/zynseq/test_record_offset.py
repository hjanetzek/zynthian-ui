"""The recording offset per input (docs/architecture.md "Recording offset"): zynseq places an input's recorded
events at their frame less its offset (setRecordOffset, frames), the REAL libzyncore.so and libzynseq.so on the
dummy jackd (freewheel) through the router's step ring, as test_record_ring.

- a hand-set offset moves notes (and their CCs) earlier by it, also more than a period (500 ms); the duration
  stays; another input's notes don't move;
- lane curves move with their notes (the same curve from the note's start);
- across the loop point, on a later pass, an early note wraps to the pattern's end; on the first pass (and a
  one-shot pattern) it is clamped to the recording's start;
- step entry (stopped) has no timing: no offset.

Timing as test_record_ring: 120 BPM, 48 kHz, a tick 12.5 frames, a step 6000 frames, the pattern 96000."""

import ctypes

import pytest

from tests.jacktest import MidiSource
from tests.native.zynseq.conftest import REPEAT_ENDLESS
from tests.native.zynseq.test_lane_record import (curve_at, drain, lr, mpe_reset, mpe_setup,  # noqa: F401 (lr)
                                                  next_lap, note_set, run_until)
from tests.native.zynseq.test_record_ring import (CHAN, LOOP, PATTERN, SEQ0, STEP, STEP_TICKS, TICK, TOL,  # noqa: F401
                                                  note_ons, recorded, rr, start_with_reference)
from zynlibs.zynseq import notelanes

pytestmark = [pytest.mark.native, pytest.mark.jack]


def declare_offset(seq):
    seq.setRecordOffset.restype, seq.setRecordOffset.argtypes = None, [ctypes.c_uint8, ctypes.c_uint32]
    seq.getRecordOffset.restype, seq.getRecordOffset.argtypes = ctypes.c_uint32, [ctypes.c_uint8]
    seq.resetRecordOffsets.restype, seq.resetRecordOffsets.argtypes = None, []


@pytest.fixture
def ro(rr):
    lib, seq, rec = rr
    declare_offset(seq)
    seq.resetRecordOffsets()
    try:
        yield lib, seq, rec
    finally:
        seq.resetRecordOffsets()


def play_notes(router, lap, notes, src=None):
    """(note, on, off) frames after lap's start into dev0_in (or src)"""
    events = []
    for n, on, off in notes:
        events += [(lap + on, bytes([0x90 | CHAN, n, 90])), (lap + off, bytes([0x80 | CHAN, n, 0]))]
    (src or router.src).schedule(sorted(events))


def test_the_setter_clamps_and_reads_back(ro):
    lib, seq, rec = ro
    seq.setRecordOffset(3, 1234)
    assert seq.getRecordOffset(3) == 1234
    seq.setRecordOffset(3, 10 ** 7)
    assert seq.getRecordOffset(3) == 192000          # RECORD_OFFSET_MAX_FRAMES
    seq.resetRecordOffsets()
    assert seq.getRecordOffset(3) == 0


@pytest.mark.parametrize("offset", [3000, 24000])    # within a step; 500 ms (> a period, 94 periods of 256)
def test_a_hand_set_offset_moves_the_notes_earlier(ro, router, offset):
    lib, seq, rec = ro
    seq.setRecordOffset(0, offset)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    notes = [(70, 4 * STEP + 1234, 4 * STEP + 1234 + 9000),
             (71, 9 * STEP - 7, 9 * STEP - 7 + 13000)]
    play_notes(router, lap, notes)
    router.runner.run_until(lap + LOOP + 2 * STEP)
    for n, on, off in notes:
        got = recorded(seq, n)
        assert len(got) == 1, (n, got)
        start, duration, velocity = got[0]
        assert abs(start - (on - offset) / TICK) <= TOL, (n, start, (on - offset) / TICK)
        assert abs(duration - (off - on) / STEP) <= 2.0 / STEP_TICKS, (n, duration)


def test_only_the_inputs_own_offset_applies(ro, router):
    """dev0 has an offset, dev1 none: dev1's note stays at its frame"""
    lib, seq, rec = ro
    seq.setRecordOffset(0, 6000)
    src2 = MidiSource(router.server, "zyntest_offset_src2")
    src2.activate()
    src2.client.connect(src2.port, "ZynMidiRouter:dev1_in")
    try:
        f0 = start_with_reference(router, seq, rec)
        lap = next_lap(router, f0)
        play_notes(router, lap, [(72, 6 * STEP, 8 * STEP)])
        play_notes(router, lap, [(73, 6 * STEP, 8 * STEP)], src2)
        router.runner.run_until(lap + LOOP + 2 * STEP)
    finally:
        src2.close()
    assert abs(recorded(seq, 72)[0][0] - 5 * STEP_TICKS) <= TOL
    assert abs(recorded(seq, 73)[0][0] - 6 * STEP_TICKS) <= TOL


@pytest.mark.parametrize("offset, at", [(3000, 1000), (24000, 12000)])
def test_a_later_pass_wraps_an_early_note_to_the_patterns_end(ro, router, offset, at):
    """A note shortly after a later pass's start, played earlier by more than that: the previous pass's end"""
    lib, seq, rec = ro
    seq.setRecordOffset(0, offset)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    assert lap > f0     # (not the first pass)
    play_notes(router, lap, [(74, at, at + 2 * STEP)])
    router.runner.run_until(lap + 4 * STEP)
    got = recorded(seq, 74)
    assert len(got) == 1, got
    assert abs(got[0][0] - (LOOP + at - offset) / TICK) <= TOL, got


@pytest.mark.parametrize("repeat", [REPEAT_ENDLESS, 1])     # looping, one-shot
def test_the_first_pass_clamps_an_early_note_to_the_recordings_start(ro, router, repeat):
    """Recording armed, then play: a note 12000 frames after the start, 24000 late (500 ms) on its input, would
    be before the start: clamped to it (step 0), not wrapped to the pattern's end"""
    lib, seq, rec = ro
    seq.setRecordOffset(0, 24000)
    f0 = start_with_reference(router, seq, rec, repeat)
    assert router.runner.frame_time < f0 + 12000
    play_notes(router, f0, [(75, 12000, 12000 + 3 * STEP)])
    router.runner.run_until(f0 + 6 * STEP)
    got = recorded(seq, 75)
    assert len(got) == 1, got
    start, duration, _ = got[0]
    assert start <= TOL, got            # 0, not LOOP - 12000
    # its end isn't clamped (6000 frames after the start): the note is shorter by the clamp
    assert abs(duration - (12000 + 3 * STEP - 24000) / STEP) <= 2.0 / STEP_TICKS, got


def test_step_entry_has_no_offset(ro, router):
    """Stopped, recording on: the note enters at the playhead's step whatever the offset"""
    lib, seq, rec = ro
    seq.setRecordOffset(0, 24000)
    seq.enableMidiRecord(True)
    router.runner.run(1024)
    step = seq.getPatternPlayhead()
    router.src.schedule([(router.runner.frame_time + 2048, bytes([0x90 | CHAN, 66, 77])),
                         (router.runner.frame_time + 2148, bytes([0x80 | CHAN, 66, 0]))])
    router.runner.run(8 * 1024)
    assert recorded(seq, 66) == [(step * STEP_TICKS, 1.0, 77)]


def mpe_note(on, note, chan=1):
    """An MPE note at frame on on a member channel, a pitch bend ramp from its start (a quarter up)"""
    ev = mpe_reset(on - 3000) + [(on - 20, bytes([0xE0 | chan, 0, 64])), (on, bytes([0x90 | chan, note, 90])),
                                 (on + 4 * STEP, bytes([0x80 | chan, note, 0]))]
    for i in range(41):
        up = 8192 + 4096 * i // 40
        ev.append((on + 100 + i * 300, bytes([0xE0 | chan, up & 0x7F, up >> 7])))
    return sorted(ev)


def test_lane_curves_move_with_their_notes(lr, router):
    """The same MPE note with a bend ramp on two MPE devices at the same frame, the second one's input 6000 frames
    late (offset 6000): recorded a step earlier, its pitch curve the same from the note's start as the first's"""
    lib, seq, rec, recorder = lr
    declare_offset(seq)
    mpe_setup(lib, router, (0, 1))
    src2 = MidiSource(router.server, "zyntest_offset_mpe2")
    src2.activate()
    src2.client.connect(src2.port, "ZynMidiRouter:dev1_in")
    try:
        seq.setRecordOffset(1, STEP)
        f0 = start_with_reference(router, seq, rec)
        lap = next_lap(router, f0)
        on = lap + 4 * STEP + 200
        router.src.schedule(mpe_note(on, 60))
        src2.schedule(mpe_note(on, 64))
        run_until(router, seq, recorder, lap + LOOP)
        seq.enableMidiRecord(False)
        run_until(router, seq, recorder, router.runner.frame_time + 2048)
        recorder.end_pass()
    finally:
        src2.close()
        seq.resetRecordOffsets()
    assert abs(recorded(seq, 60)[0][0] - (4 * STEP + 200) / TICK) <= TOL, recorded(seq, 60)
    assert abs(recorded(seq, 64)[0][0] - (3 * STEP + 200) / TICK) <= TOL, recorded(seq, 64)
    assert abs(recorded(seq, 60)[0][1] - recorded(seq, 64)[0][1]) <= 1.0 / STEP_TICKS
    defs = notelanes.get_defs(seq, PATTERN)
    lane = [i for i, d in enumerate(defs["lanes"]) if d["name"] == "Pitch"][0]
    ref, moved = note_set(seq, 4, 60), note_set(seq, 3, 64)
    assert ref and moved
    want = [curve_at(ref, lane, s / 8) for s in range(1, 32)]
    have = [curve_at(moved, lane, s / 8) for s in range(1, 32)]
    assert abs(want[-1] - 0.75) < 2e-3
    assert max(abs(a - b) for a, b in zip(have, want)) <= 2e-3, (have, want)
