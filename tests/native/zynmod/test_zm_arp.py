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
