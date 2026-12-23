"""ZM Arp, the native arpeggiator (docs/zynmod.md "ZM Arp", zynlibs/zynmod/zynmod_arp.h), on the REAL libzynmod.so:

- the core (zm_arp_process) at a fixed tempo: the note count of a long note and the notes' frames and lengths, the
  modes, the octave range, latch;
- exact parents: each output note's parent is the held note it plays, also with two held notes of one key and with
  notes an octave apart over two octaves;
- "follow the original note's lanes" (expander parameter tool_notes, the Q5 chain option): an expander voice whose
  note has a parent plays the parent's clip lanes from where they are at its start; without the option (and for
  notes without a parent: an LV2 tool's) the rest values."""

import pytest

from tests.native.zynmod.test_mpe import expander
from tests.native.zynmod.test_zm_lanes import lanes_setup, zid, LINEAR, V
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

RATE = 48000
N = 256
BPF = 120.0 / 60.0 / RATE           # 120 BPM: a beat is 24000 frames, a sixteenth 6000
ORIGIN_ZYNMOD = 5


def run(arp, events, cycles):
    """events {abs frame: [(bytes, id)]}, cycles of N frames from beat 0; [(abs frame, bytes, id, parent)]"""
    out = []
    for c in range(cycles):
        f0 = c * N
        ins = [(f - f0, d, i) for f in sorted(events) if f0 <= f < f0 + N for d, i in events[f]]
        for f, d, i, p in arp.process(ins, f0 * BPF, BPF, N):
            out.append((f0 + f, d, i, p))
    return out


def ons(out):
    return [(f, d[1], i, p) for f, d, i, p in out if d[0] & 0xF0 == 0x90 and d[2]]


def offs(out):
    return [(f, d[1], i) for f, d, i, p in out if d[0] & 0xF0 == 0x80 or (d[0] & 0xF0 == 0x90 and not d[2])]


@pytest.fixture
def arp(zmlib):
    return zynmod.ArpCore(zmlib)


A, B, C = 0x20000001, 0x20000002, 0x20000003


def test_a_long_note_gives_one_note_per_step(arp):
    """A note held two beats at 1/16 (120 BPM): the first arp note at once, then one per sixteenth on the grid until
    the key goes up (at the 8th sixteenth: not played) = 8 notes, 6000 frames apart, each half a step long"""
    out = run(arp, {0: [(b"\x90\x3c\x64", A)], 48000: [(b"\x80\x3c\x00", A)]}, 48000 // N + 30)
    on = ons(out)
    assert [f for f, *_ in on] == [6000 * k for k in range(8)]
    assert {k for _, k, _, _ in on} == {60} and {p for *_, p in on} == {A}
    assert all(i >> 28 == ORIGIN_ZYNMOD for _, _, i, _ in on) and len({i for _, _, i, _ in on}) == 8, "a new id each"
    off = offs(out)
    assert [f for f, _, _ in off] == [6000 * k + 3000 for k in range(8)], "gate 0.5: half a step"
    assert [i for _, _, i in off] == [i for _, _, i, _ in on], "each note-off with its note's id"


def test_a_key_down_just_before_a_grid_step_is_that_step(arp):
    """The sequencer's note on the grid, a few frames early (the transport's quantised ticks): one note there, not two"""
    out = run(arp, {6000 - 20: [(b"\x90\x3c\x64", A)], 6000 * 5 - 20: [(b"\x80\x3c\x00", A)]}, 6 * 6000 // N + 2)
    assert [f for f, *_ in ons(out)] == [5980, 12000, 18000, 24000], "4 sixteenths held: 4 notes"


def test_rates_and_gate(arp):
    arp.set(rate=2.0, gate=1.0)          # eighths, full gate
    out = run(arp, {0: [(b"\x90\x3c\x64", A)], 48000: [(b"\x80\x3c\x00", A)]}, 48000 // N + 60)
    assert [f for f, *_ in ons(out)] == [12000 * k for k in range(4)]
    assert [f for f, _, _ in offs(out)][:3] == [12000, 24000, 36000], "a full gate ends at the next step"


@pytest.mark.parametrize("mode, pattern", [("up", [60, 64, 67]), ("down", [67, 64, 60]),
                                           ("updown", [60, 64, 67, 64]), ("played", [64, 60, 67])])
def test_the_modes(arp, mode, pattern):
    """E, C, G held at one frame: the first arp note at once (E alone then), the next ones go on through the pattern
    from its second position"""
    arp.set(mode=mode)
    ev = {0: [(b"\x90\x40\x64", A), (b"\x90\x3c\x64", B), (b"\x90\x43\x64", C)]}
    got = [k for _, k, _, _ in ons(run(arp, ev, 6 * 6000 // N + 2))]
    assert got[0] == 64
    assert got[1:6] == [pattern[i % len(pattern)] for i in range(1, 6)]


def test_the_octave_range_and_exact_parents_an_octave_apart(arp):
    """C3 and C4 held, two octaves, up: C3 C4 C4' C5 - the two C4s are different notes: one made from C3 (its parent
    C3's id), one the held C4 (its id)"""
    arp.set(octaves=2)
    out = run(arp, {0: [(b"\x90\x30\x64", A), (b"\x90\x3c\x64", B)]}, 4 * 6000 // N + 2)
    on = ons(out)[:4]
    assert [(k, p) for _, k, _, p in on] == [(48, A), (60, B), (60, A), (72, B)]


def test_the_same_key_held_twice_is_two_notes_each_its_own_parent(arp):
    out = run(arp, {0: [(b"\x90\x3c\x64", A)], 100: [(b"\x90\x3c\x50", B)],
                    6000 * 4 + 10: [(b"\x80\x3c\x00", A)]}, 8 * 6000 // N + 2)
    on = ons(out)
    assert [p for *_, p in on[:4]] == [A, B, A, B], "both, in the order they came"
    later = [p for f, _, _, p in on if f > 6000 * 4 + 10]
    assert later and set(later) == {B}, "the first note-off ends A (by its id): only B plays on"


def test_latch_keeps_the_notes_and_a_new_chord_replaces_them(arp):
    arp.set(latch=True)
    ev = {0: [(b"\x90\x3c\x64", A)], 1000: [(b"\x80\x3c\x00", A)],
          6000 * 4 + 7: [(b"\x90\x43\x64", B)], 6000 * 4 + 8: [(b"\x80\x43\x00", B)]}
    out = run(arp, ev, 8 * 6000 // N + 2)
    on = ons(out)
    assert [p for f, _, _, p in on if f < 6000 * 4] == [A] * 4, "the released key still plays"
    assert {p for f, _, _, p in on if f > 6000 * 4} == {B}, "a key after all were up: a new set"


def test_a_transport_jump_moves_the_grid(arp):
    """Free running at beat 95 when the key goes down, then the transport starts (beat 0): the steps go on on the new
    grid at once, the sounding note ends a half step after its start (not 95 beats later)"""
    out = []
    beat = 95.0
    for c in range(60):
        ins = [(0, b"\x90\x3c\x64", A)] if c == 0 else []
        if c == 5:
            arp.relocate(0.0, 0.0 - beat)
            beat = 0.0
        for f, d, i, p in arp.process(ins, beat, BPF, N):
            out.append((c * N + f, d))
        beat += N * BPF
    on = [f for f, d in out if d[0] == 0x90]
    off = [f for f, d in out if d[0] == 0x80]
    assert len(on) >= 2 and on[1] < 5 * N + 6000 + N, on
    assert off and off[0] <= 3000 + N, "the first note's end moved with the jump"


# timing at the grid's edges (the scenario flakes of 2026-12-23: 013's ninth note) ---------------------------------

def notes_of(out):
    """[(on frame, off frame or None, key, id)] in the order played; asserts the output's order (frames ascending,
    one note sounding at a time, each note-off of the sounding note's key and id)"""
    notes, sounding, last = [], None, -1
    for f, d, i, p in out:
        assert f >= last, f"frames ascending: {f} after {last}"
        last = f
        if d[0] & 0xF0 == 0x90 and d[2]:
            assert sounding is None, f"a note-on at {f} while {notes[sounding]} sounds"
            notes.append([f, None, d[1], i])
            sounding = len(notes) - 1
        elif d[0] & 0xF0 == 0x80 or d[0] & 0xF0 == 0x90:
            assert sounding is not None, f"a stray note-off at {f}"
            assert (d[1], i) == (notes[sounding][2], notes[sounding][3]), "the note-off of the sounding note"
            notes[sounding][1] = f
            sounding = None
    return [tuple(n) for n in notes]


def run_free(arp, n, key, off, free0, start=None, skew=0, cycles=None):
    """Free running at beat free0 (the transport stopped: rolling 0) with a key down at frame key and up at off;
    the transport starts at the cycle start (start, a cycle index) with beat 0 at frame key + skew (zynseq's first
    note a little before or after its tick), as the arp client does (rolling, a relocation by the jump)"""
    arp.set(rolling=False)
    out, beat = [], free0
    for c in range(cycles or (off + 3 * 6000) // n + 2):
        f0 = c * n
        if c == start:
            t = (f0 - (key + skew)) * BPF
            arp.set(rolling=True)
            arp.relocate(t, t - beat)
            beat = t
        ins = [(f - f0, d, A) for f, d in ((key, b"\x90\x3c\x64"), (off, b"\x80\x3c\x00")) if f0 <= f < f0 + n]
        for f, d, i, p in arp.process(ins, beat, BPF, n):
            out.append((f0 + f, d, i, p))
        beat += n * BPF
    return out


@pytest.mark.parametrize("d, count", [(-1600, 5), (-1499, 4), (-N - 1, 4), (-N, 4), (-20, 4), (-1, 4), (0, 4), (1, 4),
                                      (N, 4), (N + 1, 4), (1500, 4)])
def test_a_key_down_around_a_grid_step(arp, d, count):
    """The transport rolling, a key down d frames from a grid step (6000) and up 4 steps after that step: the key's
    note at once, then the grid's steps; a step less than a quarter step (1500 frames) after the key down is its
    own (one period early, a frame, the same frame, a frame or a period late: 4 notes); earlier: that step too"""
    out = run(arp, {6000 + d: [(b"\x90\x3c\x64", A)], 6000 * 5 - 10: [(b"\x80\x3c\x00", A)]}, 6 * 6000 // N + 4)
    notes = notes_of(out)
    assert [n[0] for n in notes] == [6000 + d] + [6000] * (count - 4) + [12000, 18000, 24000], notes
    assert all(n[1] is not None for n in notes), "every note ends"


@pytest.mark.parametrize("n", [256, 1024])
def test_the_transport_starting_after_the_first_note(zmlib, n):
    """Scenario 013: zynseq starts the transport and sends its first note in the same cycle; the arp client sees the
    note while the transport doesn't roll yet (JACK applies a start at a later cycle: one or more periods), then the
    transport at beat 0 on the note's frame (a few frames off: its ticks). The key held 8 steps: exactly 8 notes,
    each ended, the 2nd..8th on the transport's sixteenths - for keys anywhere in a cycle, free beats of any phase,
    the transport rolling 1..6 periods (up to 6144 frames, more than a step) after the note. Before: a step of the
    free grid between the key and the start was a 9th note (the 2nd, 0.02-0.04 s after the first)"""
    bad = []
    for key in (3 * n, 3 * n + n // 3, 4 * n - 1):
        for free0 in [95.0 + k * 0.0497 for k in range(5)]:
            for delay in range(1, 7):
                for skew in (-20, -1, 0, 1, 20):
                    arp = zynmod.ArpCore(zmlib)
                    out = run_free(arp, n, key, key + skew + 8 * 6000 - 30, free0, key // n + delay, skew)
                    notes = notes_of(out)
                    grid = [key + skew + 6000 * k for k in range(1, 8)]
                    ok = len(notes) == 8 and all(x[1] is not None for x in notes)
                    # (the steps after the start on the transport's grid; one started before it a step after the key)
                    ok = ok and all(abs(x[0] - g) <= skew_tol(skew) for x, g in zip(notes[1:], grid))
                    if not ok:
                        bad.append((key, round(free0, 4), delay, skew, [x[0] - key for x in notes]))
    assert not bad, f"{len(bad)} cases, e.g. {bad[:3]}"


def skew_tol(skew):
    return abs(skew) + 1


def test_stopped_the_steps_follow_the_first_note(arp):
    """The transport stopped (free running at any beat): a step after the key's note, not on the free beat's grid
    (no transport to follow): a key at an odd beat plays its 8 steps evenly"""
    out = run_free(arp, N, 1234, 1234 + 8 * 6000 - 30, 95.3777)
    notes = notes_of(out)
    # (a frame either way: the free beat is summed cycle by cycle, as the client's, its rounding on the frames' ceil)
    assert len(notes) == 8 and all(abs(x[0] - (1234 + 6000 * k)) <= 1 for k, x in enumerate(notes)), notes
    assert all(abs(x[1] - x[0] - 3000) <= 1 for x in notes)


@pytest.mark.parametrize("jump_frames", [-30, -1, 1, 30])
def test_a_reposition_while_rolling_repeats_no_step_and_drops_none(arp, jump_frames):
    """zynseq repositions the transport at a tempo change (JACK: a cycle starting, then rolling, a few frames off):
    the arp client sees a cycle not rolling and a relocation by the difference. Around a step (the cycle before it,
    the step's, the one after): no step twice, none missed"""
    for at in range(-3, 4):
        a = zynmod.ArpCore(arp.lib)
        out, beat = [], 0.0
        rep = (6000 * 4) // N + at          # around the 5th step (frame 24000)
        for c in range(9 * 6000 // N):
            f0 = c * N
            if c == rep:
                a.set(rolling=False)        # starting
            elif c == rep + 1:
                a.set(rolling=True)
                jump = jump_frames * BPF
                a.relocate(beat + jump, jump)
                beat += jump
            ins = [(0, b"\x90\x3c\x64", A)] if c == 0 else []
            ins += [(51000 - f0, b"\x80\x3c\x00", A)] if f0 <= 51000 < f0 + N else []
            for f, d, i, p in a.process(ins, beat, BPF, N):
                out.append((f0 + f, d, i, p))
            beat += N * BPF
        notes = notes_of(out)
        assert len(notes) == 9 and all(x[1] is not None for x in notes), (at, [x[0] for x in notes])
        steps = [x[0] for x in notes]
        assert all(5000 < b - a_ < 7000 for a_, b in zip(steps, steps[1:])), (at, steps)


def test_a_rate_change_while_playing_goes_on_at_the_new_rate(arp):
    """1/16 to 1/8 while a key is held: the next step a step of the new rate later on its grid, not a silence
    (before: the grid step's index kept for the new rate, its beat doubled)"""
    out = []
    for c in range(12 * 6000 // N):
        f0 = c * N
        if f0 <= 3 * 6000 + 100 < f0 + N:
            arp.set(rate=2.0)
        ins = [(0, b"\x90\x3c\x64", A)] if c == 0 else []
        for f, d, i, p in arp.process(ins, f0 * BPF, BPF, N):
            out.append((f0 + f, d, i, p))
    steps = [x[0] for x in notes_of(out)]
    assert steps[:6] == [0, 6000, 12000, 18000, 24000, 36000], steps


@pytest.mark.parametrize("gate", [0.5, 1.0])
def test_fast_retriggers_end_every_note(arp, gate):
    """A key down and up again and again around the grid's steps and the notes' ends (the same frame as a step, as
    the sounding note's end, one frame before or after, a key up and down on one frame): every note-on gets its
    note-off with its id, never two at once, frames ascending"""
    arp.set(gate=gate)
    ev = {}
    t = 100
    for k, gap in enumerate([1, 0, 5999, 1, 2999, 3000, 3001, 6000, 6001, 1, 0, 0, 2, 256, 255, 1499, 1500, 1501]):
        # a key up at t, the next key down gap frames later (0: the same frame, up first)
        ev.setdefault(t, []).append((b"\x90\x3c\x64", 0x20000100 + k))
        up = t + 700 + 37 * k
        ev.setdefault(up, []).append((b"\x80\x3c\x00", 0x20000100 + k))
        t = up + gap
    out = run(arp, ev, (t + 2 * 6000) // N + 2)
    notes = notes_of(out)
    assert notes and all(x[1] is not None for x in notes), notes
    downs = sorted(f for f, es in ev.items() for d, _ in es if d[0] == 0x90)
    assert [x[0] for x in notes if x[0] in downs] == downs, "each key down (after all were up) plays at once"


def test_other_messages_pass(arp):
    out = run(arp, {10: [(b"\xb0\x01\x40", 0), (b"\xe0\x00\x50", 0)]}, 2)
    assert [(f, d) for f, d, _, _ in out] == [(10, b"\xb0\x01\x40"), (10, b"\xe0\x00\x50")]


# "follow the original note's lanes" -------------------------------------------------------------------------------

def follow_rig(offline, follow):
    """An expander with a Lanes modulator; zynseq's note C4 (its id, a rising lane: 0 to full over two steps, 4 steps
    a beat) whose record is in the lanes ring, a beat later two notes a MIDI tool made with that note as parent, and
    one without a parent. Returns the voices' lane 1 at the derived notes' starts"""
    r = offline
    r.set_tempo(120.0)
    ring = zynmod.LaneRing.new()
    assert r.set_lane_ring(ring) == 0
    x = expander(r, voices=4)
    r.set_expander_param(x, "tool_notes", 1 if follow else 0)
    z, _, srcs = lanes_setup(r, x=x)
    assert r.offline_capture_voices(srcs[0]) == 0
    r.commit()
    parent = zid(7)
    starts = {}
    vals = [[] for _ in range(4)]
    # the parent at frame 1000 (its record: zynseq sent it to the arp's chain, the expander never sees it); derived
    # notes at frame 7000 (1/4 beat later: the curve at a quarter of its rise... 1 step of 2: half) and 13000
    for c in range(80):
        f0 = c * N
        if f0 <= 1000 < f0 + N:
            assert ring.push(1000, channel=1, note=48, lanes=[[[0.0, 0, LINEAR, 0], [2.0, V, LINEAR, 0]]],
                             steps_per_beat=4.0, duration=8.0, id=parent)
        for f, key, p in ((7000, 60, parent), (13000, 64, parent), (16000, 67, 0)):
            if f0 <= f < f0 + N:
                assert r.offline_expander_midi(x, f - f0, bytes([0x90, key, 100]), id=0x50000000 | key, parent=p) == 0
                starts[key] = f
        assert r.offline_process(N) == 0
        for v in range(4):
            vals[v] += r.offline_voice_values(srcs[0], v, N)
    info = r.lanes_info(z)
    r.set_lane_ring(None)
    # the voice of each note: the one whose value starts at its frame (the allocator's order: 0, 1, 2)
    at = {key: vals[i][f] for i, (key, f) in enumerate(sorted(starts.items(), key=lambda kv: kv[1]))}
    return at, info


def test_follow_plays_the_parents_lanes_from_where_they_are(offline):
    at, info = follow_rig(offline, True)
    # the parent's rise: 0 at frame 1000, full at 2 steps = 12000 frames later; at 7000: 6000/12000 = 0.5; at 13000: 1
    assert at[60] == pytest.approx(0.5, abs=1e-3)
    assert at[64] == pytest.approx(1.0, abs=1e-3)
    assert at[67] == 0.0, "no parent (an LV2 tool's note): the rest value"
    assert info["followed"] == 2


def test_without_follow_the_tools_notes_play_rest_values(offline):
    at, info = follow_rig(offline, False)
    assert at == {60: 0.0, 64: 0.0, 67: 0.0} and info["followed"] == 0
