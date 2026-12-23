"""zynmod's clip lanes (ZM/Lanes, docs/zynmod.md "Clip lanes"), offline: zynseq's note-on records (the ring of
zynlibs/zynlanes.h, written here as zynseq writes them) found by the note ids the note-ons bring (the router's output
ring's records, here the offline events' ids) and evaluated by the renderer's beats. Frame by frame equal to the
Python model (zyngine/zynmod_modulators.py LanesModel), mono and per voice in an MPE expander, also across a tempo
change; the lookup by id (a transposed chord in any order, a note-on a period after its record, misses, unmatched
note-ons, notes without zynseq's ids, the channel filter) and its counters."""

import math

import pytest

from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_mpe import expander
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

RATE = 48000
N = 512


def zid(n):
    """A note id of zynseq's (origin 1), as its records and the router's ring carry them"""
    return zynmod.ID_ZYNSEQ << 28 | n
LINEAR, STEP, CURVE = zm.LANE_SHAPE_LINEAR, zm.LANE_SHAPE_STEP, zm.LANE_SHAPE_CURVE
V = 65535


def renderer_beats(cycles, n=N, bpm_of=lambda c: 120.0):
    """The renderer's beat at every frame without a transport (zynmod.c transport_cycle, process_table's chunks):
    per cycle beat = beat + n x bpf of the last cycle, bpf = bpm / 60 / rate; a chunk's beat0 = beat + o x bpf, a
    frame's beat0 + i x bpf"""
    out = []
    beat, last = 0.0, None
    for c in range(cycles):
        if last is not None:
            beat = beat + last[0] * last[1]
        bpf = bpm_of(c) * 1.0 / 60.0 / RATE
        for o in range(0, n, 256):
            beat0 = beat + o * bpf
            for i in range(min(256, n - o)):
                out.append(beat0 + i * bpf)
        last = (n, bpf)
    return out


def lanes_setup(r, x=None, midi=True, channel=0):
    z = r.add_zm("Lanes")
    assert z >= 0
    r.set_zm_param(z, "channel", channel)
    m = None
    if x is not None:
        r.set_zm_expander(z, x)
    elif midi:
        m = r.add_midi_in()
        r.set_zm_midi(z, m)
    srcs = [r.add_zm_source(z, o) for o in zm.LANE_OUTPUTS]
    assert all(s >= 0 for s in srcs)
    return z, m, srcs


def run_mono(r, m, srcs, ring, cycles, notes, bpm_of=lambda c: 120.0):
    """notes {abs frame: [(bytes, record kwargs or None)]}: each note-on's record pushed in its cycle (before it
    runs, as zynseq writes it before zynmod reads), the note-on with the record's id (as the router's ring brings
    it); returns the C values per source and the records' dicts by frame and note. (The first cycle takes the
    ring: records from then on, notes from frame N)"""
    assert min(notes) >= N
    vals = {s: [] for s in srcs}
    recs = {}
    for c in range(cycles):
        r.set_tempo(bpm_of(c))
        f0 = c * N
        for f, evs in sorted(notes.items()):
            if f0 <= f < f0 + N:
                for data, rec in evs:
                    nid = 0
                    if rec is not None:
                        assert ring.push(f, **rec)
                        recs[(f, rec["note"])] = ring.rec[(ring.hdr.write - 1) % zynmod.LANES_RING_SIZE].to_dict()
                        nid = recs[(f, rec["note"])]["id"]
                    assert r.offline_midi(m, f - f0, bytes(data), id=nid) == 0
        assert r.offline_process(N) == 0
        for s in srcs:
            vals[s] += r.offline_values(s, N)
    return vals, recs


RISE = [[0.0, 0, LINEAR, 0], [2.0, V, LINEAR, 0]]
BENT = [[0.0, V, CURVE, -60], [1.5, 10000, STEP, 0], [3.0, 40000, CURVE, 90], [4.0, 0, LINEAR, 0]]
STEPS = [[0.0, 20000, STEP, 0], [0.5, 50000, STEP, 0], [1.0, 5000, STEP, 0]]
STRETCHED = [[0.0, 0, LINEAR, 0], [0.5, V, CURVE, 40], [1.0, 30000, LINEAR, 0]]


@pytest.fixture
def ring(offline):
    ring = zynmod.LaneRing.new()
    assert offline.set_lane_ring(ring) == 0
    assert ring.hdr.live == ring.hdr.claimed == 1          # the renderer's cursor (zynring v2)
    yield ring
    offline.set_lane_ring(None)
    assert ring.hdr.live == ring.hdr.claimed == 0


def test_mono_parity_by_beats_across_a_tempo_change(offline, ring):
    """The newest note's curves (step, linear and curve segments, a stretched lane, a bipolar lane, rest values),
    evaluated by the beats: 120 BPM, then 90 from cycle 30: frame by frame equal to LanesModel's"""
    r = offline
    r.set_tempo(120.0)
    z, m, srcs = lanes_setup(r)
    r.commit()
    rec1 = dict(channel=0, note=60, lanes=[RISE, BENT, [], STEPS], steps_per_beat=4.0, duration=3.0,
                bipolar=0b0010, rest=(0, 0, 30000, 0))
    rec2 = dict(channel=0, note=64, lanes=[STRETCHED, [], [], []], steps_per_beat=4.0, duration=2.0,
                stretch=0b0001, rest=(1000, 2000, 3000, 4000))
    rec4 = dict(channel=0, note=62, lanes=[[], RISE, BENT, STEPS], steps_per_beat=2.0, duration=1.0,
                bipolar=0b1100, rest=(65535, 0, 0, 0))
    notes = {600: [(b"\x90\x3c\x64", rec1)], 7000: [(b"\x80\x3c\x00", None)],
             9000: [(b"\x90\x40\x64", rec2)], 16001: [(b"\x90\x43\x64", None)],      # a note without a record
             20000: [(b"\x90\x3e\x64", rec4)], 26000: [(b"\x80\x3e\x00", None)]}
    cycles = 60
    vals, recs = run_mono(r, m, srcs, ring, cycles, notes, bpm_of=lambda c: 120.0 if c < 30 else 90.0)
    beats = renderer_beats(cycles, bpm_of=lambda c: 120.0 if c < 30 else 90.0)
    model = zm.LanesModel()
    starts = {600: recs[(600, 60)], 9000: recs[(9000, 64)], 16001: None, 20000: recs[(20000, 62)]}
    for o, s in zip(zm.LANE_OUTPUTS, srcs):
        model = zm.LanesModel()
        py = []
        for f in range(cycles * N):
            if f in starts:
                model.start(0, starts[f], beats[f])
            py.append(model.value_at(o, beats[f]))
        bad = [(f, a, b) for f, (a, b) in enumerate(zip(vals[s], py)) if a != b]
        assert not bad, (o, bad[:5])
    v1 = vals[srcs[0]]
    assert v1[599] == 0.0 and v1[600] == 0.0 and v1[600 + 6000] == pytest.approx(0.5, abs=1e-9)  # 1 step: half
    assert vals[srcs[1]][600] == 1.0                                       # bipolar lane 2 at its top
    assert vals[srcs[2]][700] == pytest.approx(30000 / 65535)              # lane 3 without a curve: its rest
    assert vals[srcs[0]][16001] == 1000 / 65535                            # no record: the rest values (rec2's)
    info = r.lanes_info(z)
    assert info["matched"] == 3 and info["unmatched"] == 0 and info["misses"] == 0, "the note without a record: no id"
    assert info["bipolar"] == 0b1100 and info["ring"] == 1 and info["ring_pushed"] == 3


def test_tempo_change_keeps_the_curve_musical(offline, ring):
    """A ramp over 4 steps reaches its end after 4 steps of the music, whatever the tempo did meanwhile"""
    r = offline
    r.set_tempo(120.0)
    z, m, srcs = lanes_setup(r)
    r.commit()
    rec = dict(channel=0, note=60, lanes=[[[0.0, 0, LINEAR, 0], [4.0, V, LINEAR, 0]]], steps_per_beat=4.0,
               duration=4.0)
    bpm_of = lambda c: 120.0 if c < 10 else 60.0      # noqa: E731
    vals, _ = run_mono(r, m, srcs, ring, 110, {N: [(b"\x90\x3c\x64", rec)]}, bpm_of=bpm_of)
    beats = renderer_beats(110, bpm_of=bpm_of)
    b0 = beats[N]
    # one beat (4 steps) after the note-on: the frame where the beat passes b0 + 1
    f_end = next(f for f, b in enumerate(beats) if b - b0 >= 1.0)
    assert f_end > 10 * N + (24000 - 9 * N) * 2 - 2                        # slower after cycle 10
    v = vals[srcs[0]]
    assert v[f_end - 1] < 1.0 and v[f_end] == 1.0
    assert v[10 * N] == pytest.approx(beats[10 * N] - b0, abs=1e-12)       # the value is the beat (1 beat = 1.0)


def test_per_voice_each_voice_its_note_frame_exact(offline, ring):
    """A chord in an MPE expander: each voice its own note's curve from its note-on's frame; a transposition
    (the note-ons 2 semitones above the records, in another order) keeps the ids; parity with LanesModel per
    voice"""
    r = offline
    r.set_tempo(120.0)
    x = expander(r, voices=4)
    z, _, srcs = lanes_setup(r, x=x)
    for s in srcs:
        assert r.offline_capture_voices(s) == 0
    r.commit()
    levels = {60: 10000, 64: 30000, 67: 50000}
    chord_frame, cycles = 700, 12
    recs = {}
    vals = {s: [[] for _ in range(4)] for s in srcs}
    for c in range(cycles):
        f0 = c * N
        if f0 <= chord_frame < f0 + N:
            for note, lvl in levels.items():
                assert ring.push(chord_frame, channel=0, note=note,
                                 lanes=[[[0.0, lvl, LINEAR, 0], [1.0, V - lvl, LINEAR, 0]], [[0.0, lvl, STEP, 0]]],
                                 steps_per_beat=4.0, duration=2.0)
                recs[note] = ring.rec[(ring.hdr.write - 1) % zynmod.LANES_RING_SIZE].to_dict()
            for note in (69, 62, 66):            # transposed +2, sent in another order, each with its note's id
                assert r.offline_expander_midi(x, chord_frame - f0, bytes([0x90, note, 100]),
                                               id=recs[note - 2]["id"]) == 0
        assert r.offline_process(N) == 0
        for s in srcs:
            for v in range(4):
                vals[s][v] += r.offline_voice_values(s, v, N)
    beats = renderer_beats(cycles)
    # the voices as the allocator gives them (in the input's order)
    alloc = zm.PolyAllocator(4)
    voice_of = {}
    for note in (69, 62, 66):
        for ev in alloc.note_on(note, 100):
            if ev.kind == "on":
                voice_of[note] = ev.voice
    pair = {62: 60, 66: 64, 69: 67}               # by id
    for o, s in zip(zm.LANE_OUTPUTS[:2], srcs[:2]):
        for note, v in voice_of.items():
            model = zm.LanesModel(zm.PolyAllocator(4))
            model.start(v, recs[pair[note]], beats[chord_frame])
            c_vals = vals[s][v]
            assert c_vals[chord_frame] == levels[pair[note]] / 65535       # frame-exact: the curve's start
            for f in range(chord_frame, cycles * N):
                assert c_vals[f] == model.value_at(o, beats[f], v), (o, note, f)
            assert math.isnan(c_vals[chord_frame - 1]) or c_vals[chord_frame - 1] == 0.0
    info = r.lanes_info(z)
    assert info["matched"] == 3 and info["unmatched"] == 0


def test_lookup_misses_late_unmatched_and_other_channels(offline, ring):
    """Records without their note-on are misses (counted when released, of the modulator's channel only); a
    note-on one period after its record still finds it; a note-on with zynseq's id whose record is gone is
    unmatched, one with another producer's id (live input) neither; the channel parameter takes records of its
    channel only, from any note-on channel"""
    r = offline
    r.set_tempo(120.0)
    z, m, srcs = lanes_setup(r, channel=3)     # the chain's channel 3 (MIDI channel index 2)
    r.commit()

    def cycle(c, pushes=(), notes=()):
        for f, note, chan, nid in pushes:
            assert ring.push(f, channel=chan, note=note, lanes=[[[0.0, note * 100, STEP, 0]]], id=nid)
        for f, data, nid in notes:
            assert r.offline_midi(m, f - c * N, bytes(data), id=nid) == 0
        assert r.offline_process(N) == 0
        return r.offline_values(srcs[0], N)

    cycle(0)                                                       # (takes the ring)
    cycle(1, pushes=[(N + 10, 60, 2, zid(1)), (N + 20, 61, 2, zid(2)), (N + 30, 62, 5, zid(3))])
    cycle(2)
    cycle(3)
    info = r.lanes_info(z)
    assert info["misses"] == 2 and info["matched"] == 0            # (channel 5's isn't ours)
    # a period late: the record in cycle 4, its note-on in cycle 5
    cycle(4, pushes=[(4 * N + 40, 70, 2, zid(4))])
    v = cycle(5, notes=[(5 * N + 40, b"\x90\x46\x64", zid(4))])
    assert v[40] == 7000 / 65535
    info = r.lanes_info(z)
    assert info["matched"] == 1 and info["misses"] == 2
    # a transposed chord (other keys, another channel) with the records' ids; a note a tool made (none); a live note
    # (the router's id); a zynseq note whose record is gone
    v = cycle(6, pushes=[(6 * N + 100, 64, 2, zid(5)), (6 * N + 100, 67, 2, zid(6))],
              notes=[(6 * N + 100, b"\x93\x47\x64", zid(6)), (6 * N + 100, b"\x93\x44\x64", zid(5)),
                     (6 * N + 200, b"\x93\x48\x64", 0), (6 * N + 300, b"\x93\x49\x64", 2 << 28 | 77),
                     (6 * N + 400, b"\x93\x4a\x64", zid(99))])
    info = r.lanes_info(z)
    assert info["matched"] == 3 and info["unmatched"] == 1
    assert v[100] == 6400 / 65535      # mono: the newest note-on at that frame (64's, sent last)
    assert v[200] == 0.0               # no record: the rest
    # a record of another channel than the modulator's: not taken
    cycle(7, pushes=[(7 * N + 50, 65, 6, zid(7))], notes=[(7 * N + 50, b"\x92\x41\x64", zid(7))])
    cycle(8)
    cycle(9)
    info = r.lanes_info(z)
    assert info["matched"] == 3 and info["misses"] == 2


def test_ring_full_and_stale_records(offline):
    """Records written while no renderer reads are stale: a ring attached later starts at its write index; a
    ring full for the renderer's cursor refuses records (zynseq counts them as dropped); a ring of another version
    or record size is refused"""
    r = offline
    ring = zynmod.LaneRing.new()
    for i in range(zynmod.LANES_RING_SIZE + 3):
        assert ring.push(i, channel=0, note=60)          # (no reader: written, nobody waits for them)
    z, m, srcs = lanes_setup(r, channel=1)
    r.commit()
    assert r.set_lane_ring(ring) == 0
    r.offline_process(N)
    c = 0
    assert ring.hdr.read[c] == ring.hdr.write          # stale ones: never seen
    assert r.lanes_info(z)["misses"] == 0
    for i in range(zynmod.LANES_RING_SIZE):
        assert ring.push(i, channel=5, note=60)
    assert not ring.push(999, channel=5, note=60) and ring.hdr.dropped == 1
    r.set_lane_ring(None)
    for field, value in (("version", 1), ("record_size", 2048), ("capacity", 128)):
        bad = zynmod.LaneRing.new()
        setattr(bad.hdr, field, value)
        assert r.set_lane_ring(bad) == -1, field


def test_a_relocation_keeps_the_notes_place_in_its_curve(offline, ring):
    """The transport starting (or a locate) after a note-on moves the renderer's beat clock: the note's curve
    goes on from where it was (no restart, no jump), as LanesModel.relocate"""
    r = offline
    r.set_tempo(120.0)
    z, m, srcs = lanes_setup(r)
    r.commit()
    rec = dict(channel=0, note=60, lanes=[[[0.0, 0, LINEAR, 0], [4.0, V, LINEAR, 0]]], steps_per_beat=4.0,
               duration=4.0)
    vals = []
    for c in range(40):
        if c == 1:
            assert ring.push(N + 5, **rec, id=zid(1))
            assert r.offline_midi(m, 5, b"\x90\x3c\x64", id=zid(1)) == 0
        if c == 6:
            r.offline_transport(1, bar=3, beat=2, tick=0.0, bpm=120.0)     # rolling, far from the free beat
        elif c > 6:
            beats = 1.0 + (c - 6) * N / 24000.0
            r.offline_transport(1, bar=3, beat=2 + int(beats) - 1, tick=(beats % 1.0) * 1920, bpm=120.0)
        assert r.offline_process(N) == 0
        vals += r.offline_values(srcs[0], N)
    assert r.transport()["relocations"] >= 1
    v = vals[N + 5:]
    steps = [i / 6000.0 for i in range(len(v))]
    for i in range(0, len(v), 97):
        assert v[i] == pytest.approx(steps[i] / 4.0, abs=2e-3), i
    assert all(b >= a - 1e-9 for a, b in zip(v, v[1:]))                    # no restart


def overlapping_c4(r, ring, ids=True, repeat=0):
    """Two overlapping C4s of a pattern through an MPE expander with a Lanes modulator: A from frame 700 (lane 1 at
    10000), B from 1300 (lane 1 at 50000); B ends first (2000), A at 2600. With ids: their note-on records (ids
    11, 12) and note-off records (zynseq's, zynlanes.h v2); without: no records at all (live input). Returns the
    expander's output and lane 1's values per voice"""
    r.set_tempo(120.0)
    x = expander(r, voices=4, repeat=repeat)
    z, _, srcs = lanes_setup(r, x=x)
    assert r.offline_capture_voices(srcs[0]) == 0
    r.commit()
    on = {700: (zid(11), 10000), 1300: (zid(12), 50000)}
    off = {2000: zid(12), 2600: zid(11)}
    out, vals = [], [[] for _ in range(4)]
    for c in range(8):
        f0 = c * N
        for f in sorted(set(on) | set(off)):
            if not f0 <= f < f0 + N:
                continue
            if f in on:
                id, lvl = on[f]
                if ids:
                    assert ring.push(f, channel=0, note=60, lanes=[[[0.0, lvl, STEP, 0]]], duration=8.0, id=id)
                assert r.offline_expander_midi(x, f - f0, b"\x90\x3c\x64", id=id if ids else 0) == 0
            else:
                if ids:
                    assert ring.push_off(f, channel=0, note=60, id=off[f])
                assert r.offline_expander_midi(x, f - f0, b"\x80\x3c\x00", id=off[f] if ids else 0) == 0
        assert r.offline_process(N) == 0
        out += [(f0 + f, d) for f, d in r.offline_expander_output(x)]
        for v in range(4):
            vals[v] += r.offline_voice_values(srcs[0], v, N)
    return out, vals, z


def test_overlapping_notes_of_a_key_get_their_own_voices_by_id(offline, ring):
    """Clip lanes note ids: two overlapping C4s play on two voices (member channels), each with its own curve,
    and each note-off releases exactly its own voice (B's first, though A's voice comes first)"""
    out, vals, z = overlapping_c4(offline, ring)
    ons = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[1] == 60]
    offs = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x80 and d[1] == 60]
    assert [f for f, _ in ons] == [700, 1300] and ons[0][1] != ons[1][1]
    ch_a, ch_b = ons[0][1], ons[1][1]
    assert offs == [(2000, ch_b), (2600, ch_a)]
    va, vb = vals[ch_a - 1], vals[ch_b - 1]
    assert all(va[f] == 10000 / 65535 for f in range(700, 2600))
    assert all(vb[f] == 50000 / 65535 for f in range(1300, 2000))
    info = offline.lanes_info(z)
    assert info["matched"] == 2 and info["misses"] == 0 and info["unmatched"] == 0


def test_a_voice_sends_its_curves_first_value_at_its_note_on(offline, ring):
    """Through an MPE CC target: a voice's CC at its note-on frame is its curve's first value, never the voice's
    default or the previous note's value, also for a note-on a period after its record (late) on a voice reused
    from an earlier note (one voice: every note reuses it)"""
    r = offline
    r.set_tempo(120.0)
    x = expander(r, voices=1, step=64)
    z, _, srcs = lanes_setup(r, x=x)
    tgt = r.add_mpe_target(x, zynmod.MPE_CC, 1, linear_map(0.0, 1.0), 0.0)
    assert tgt >= 0 and r.add_binding(srcs[0], tgt, 1.0) >= 0
    r.commit()
    # (record frame, note-on frame, note-off frame, id, level): A on time, B a period late, C on time again
    notes = [(N + 700, N + 700, N + 1000, zid(11), 10000), (2 * N + 300, 3 * N + 300, 3 * N + 400, zid(12), 50000),
             (5 * N + 100, 5 * N + 100, 5 * N + 200, zid(13), 30000)]
    out = []
    for c in range(8):
        f0 = c * N
        for rf, on, offf, id, lvl in notes:
            if f0 <= rf < f0 + N:
                assert ring.push(rf, channel=0, note=60, lanes=[[[0.0, lvl, STEP, 0]]], duration=8.0, id=id)
            if f0 <= on < f0 + N:
                assert r.offline_expander_midi(x, on - f0, b"\x90\x3c\x64", id=id) == 0
            if f0 <= offf < f0 + N:
                assert ring.push_off(offf, channel=0, note=60, id=id)
                assert r.offline_expander_midi(x, offf - f0, b"\x80\x3c\x00", id=id) == 0
        assert r.offline_process(N) == 0
        out += [(f0 + f, d) for f, d in r.offline_expander_output(x)]
    for _, on, offf, id, lvl in notes:
        ch = [d[0] & 0x0F for f, d in out if f == on and d[0] & 0xF0 == 0x90 and d[1] == 60]
        assert len(ch) == 1, (on, out)
        ccs = [(f, d[2]) for f, d in out if d[0] == 0xB0 | ch[0] and d[1] == 1 and on <= f < offf]
        want = round(lvl / 65535 * 127)
        assert ccs and ccs[0][0] == on and all(v == want for _, v in ccs), (id, want, ccs)
    info = r.lanes_info(z)
    assert info["matched"] == 3 and info["unmatched"] == 0 and info["misses"] == 0


def test_without_records_a_key_sounding_again_is_a_new_voice(offline, ring):
    """Live input (no records, no ids): the notes get stand-in ids; the second C4 is a voice of its own (the Q4
    default), and a note-off without an id ends the key's oldest note (A's voice at B's note-off, 2000)"""
    out, _, _ = overlapping_c4(offline, ring, ids=False)
    ons = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[1] == 60]
    offs = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x80 and d[1] == 60]
    assert [f for f, _ in ons] == [700, 1300] and ons[0][1] != ons[1][1]
    assert offs == [(2000, ons[0][1]), (2600, ons[1][1])]


def test_without_records_retrigger_a_key_is_one_note(offline, ring):
    """The Q4 option "retrigger" (expander parameter repeat): the second C4 restarts the first's voice, the first
    note-off ends it"""
    out, _, _ = overlapping_c4(offline, ring, ids=False, repeat=1)
    ons = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[1] == 60]
    offs = [(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x80 and d[1] == 60]
    assert [f for f, _ in ons] == [700, 1300] and ons[0][1] == ons[1][1]
    assert [f for f, _ in offs] == [1300, 2000]



def test_set_mode_leaves_a_note_without_a_curve_at_the_targets_rest(offline, ring):
    """Lane 1 -> the per-voice timbre (CC74, rest 64/127) and pressure (rest 0) in "set" mode: a note with a curve
    (constant full) sets them; a note without one (no record) and a note whose record has no points in the lane
    leave them at their rest values (CC74 64, pressure 0), not at the lane's rest value 0 (scenario 050's finding)"""
    r = offline
    r.set_tempo(120.0)
    x = expander(r, voices=4, step=64)
    z, _, srcs = lanes_setup(r, x=x)
    tt = r.add_mpe_target(x, zynmod.MPE_CC, 74, linear_map(0.0, 1.0), 64 / 127)
    tp = r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear_map(0.0, 1.0), 0.0)
    r.add_binding(srcs[0], tt, 1.0, mode="set")
    r.add_binding(srcs[0], tp, 1.0, mode="set")
    r.commit()
    out = []
    for c in range(8):
        f0 = c * N
        if c == 2:
            assert ring.push(f0 + 10, channel=0, note=60, lanes=[[[0.0, V, STEP, 0]]], duration=8.0, id=zid(1))
            assert ring.push(f0 + 12, channel=0, note=64, lanes=[[], [[0.0, V, STEP, 0]]], duration=8.0, id=zid(2))
            for f, key, nid in ((10, 60, zid(1)), (11, 62, 0), (12, 64, zid(2))):
                assert r.offline_expander_midi(x, f, bytes([0x90, key, 100]), id=nid) == 0
        assert r.offline_process(N) == 0
        out += [(f0 + f, d) for f, d in r.offline_expander_output(x)]
    chan = {d[1]: d[0] & 0x0F for _, d in out if d[0] & 0xF0 == 0x90 and d[2]}
    cc74 = {k: [d[2] for _, d in out if d[0] == 0xB0 | ch and d[1] == 74] for k, ch in chan.items()}
    press = {k: [d[1] for _, d in out if d[0] == 0xD0 | ch] for k, ch in chan.items()}
    assert cc74[60] and cc74[60][-1] == 127 and press[60][-1] == 127, "the curve sets them"
    for k in (62, 64):
        assert all(v == 64 for v in cc74[k]), (k, cc74[k])
        assert all(v == 0 for v in press[k]), (k, press[k])
