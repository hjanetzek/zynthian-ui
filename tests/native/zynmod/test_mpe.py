"""zynmod's MPE expander (docs/zynmod.md "MPE expander"), offline (no JACK): the poly allocator
against the Python reference (zyngine/zynmod_modulators.py PolyAllocator) event by event, its
channels, stealing order, legato, sustain and all notes off; the per-voice ZM modulators against the
Python models with N voices frame by frame (LFO with retrigger and phase, Random with per-voice
seeds, MIDI note per voice); the MPE output: the MCM, each voice's notes and expression on its member
channel at the right frames (expression before the note on, updates at the step frames when the
value changed), incoming MPE combined with the modulation, the reductions for mono targets, the
notes ended when the expander goes."""

import random

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

RATE = 48000
N = 512


def py_events(evs, rvel=False, ids=False):
    return [(e.kind, e.voice, e.note, e.velocity, bool(e.legato), e.chan, bool(e.steal))
            + ((e.rvel if e.kind in ("off", "keyup") else None,) if rvel else ()) + ((e.id,) if ids else ())
            for e in evs]


def c_events(evs, rvel=False, ids=False):
    """(the release velocity only with rvel, and only for "off" and "keyup"; the note id with ids)"""
    out = []
    for e in evs:
        kind = zynmod.VEV_KINDS[e["kind"]]
        out.append((kind, e["voice"], e["note"], e["velocity"], bool(e["legato"]), e["chan"], bool(e["steal"]))
                   + ((e["rvel"] if kind in ("off", "keyup") else None,) if rvel else ()) + ((e["id"],) if ids else ()))
    return out


def random_stream(rng, n, chans=(0,), sustain=True, notes=range(48, 72)):
    """Random note on/off (keys held at most once), sustain pedal and all notes off"""
    held = set()
    out = []
    for _ in range(n):
        r = rng.random()
        if r < 0.45 or not held:
            c, k = rng.choice(chans), rng.choice(list(notes))
            out.append((0x90 | c, k, rng.randint(1, 127)))
            held.add((c, k))
        elif r < 0.85:
            c, k = rng.choice(sorted(held))
            held.discard((c, k))
            if rng.random() < 0.5:
                out.append((0x80 | c, k, rng.randint(0, 127)))
            else:
                out.append((0x90 | c, k, 0))
        elif r < 0.95 and sustain:
            out.append((0xB0, 64, rng.choice((0, 127))))
        elif r < 0.97:
            out.append((0xB0, 123, 0))
            held.clear()
        else:
            # a key again while held: a voice of its own (FIFO), or its voice restarts (retrigger)
            c, k = rng.choice(sorted(held))
            out.append((0x90 | c, k, rng.randint(1, 127)))
    return out


def python_alloc(alloc, stream, ids=None):
    out = []
    for i, (st, d1, d2) in enumerate(stream):
        kind, c = st & 0xF0, st & 0x0F
        id = ids[i] if ids else 0
        if kind == 0x90 and d2 > 0:
            out += alloc.note_on(d1, d2, c, id=id)
        elif kind in (0x80, 0x90):
            out += alloc.note_off(d1, c, d2 if kind == 0x80 else zm.RELEASE_VEL, id=id)
        elif kind == 0xB0 and d1 == 64:
            out += alloc.sustain(d2 >= 64)
        elif kind == 0xB0 and d1 in (120, 123):
            out += alloc.all_off()
    return out


# ---------------------------------------------------------------------------
# The allocators: C against Python
# ---------------------------------------------------------------------------

def stream_ids(rng, stream, share=0.5):
    """Note ids for a stream: a share of the notes with one (origin 1, as zynseq's), their note offs with the
    oldest of their key's (some lost: 0, or a wrong one), the rest 0 (stand-ins)"""
    ids, held, n = [], {}, 0
    for st, d1, d2 in stream:
        kind, c = st & 0xF0, st & 0x0F
        if kind == 0x90 and d2 > 0:
            n += 1
            id = (1 << 28) | n if rng.random() < share else 0
            held.setdefault((c, d1), []).append(id)
            ids.append(id)
        elif kind in (0x80, 0x90):
            q = held.get((c, d1)) or [0]
            id = q.pop(0) if held.get((c, d1)) else 0
            r = rng.random()
            ids.append(0 if r < 0.1 else ((1 << 28) | 999999 if r < 0.15 else id))
        else:
            ids.append(0)
    return ids


@pytest.mark.parametrize("voices", [1, 2, 4, 7, 15])
@pytest.mark.parametrize("legato", [False, True])
@pytest.mark.parametrize("retrigger", [False, True])
def test_poly_allocator_parity(zmlib, voices, legato, retrigger):
    rng = random.Random(voices * 4 + legato * 2 + retrigger)
    opts = (zynmod.ALLOC_LEGATO if legato else 0) | (zynmod.ALLOC_RETRIGGER if retrigger else 0)
    for run in range(20):
        stream = random_stream(rng, 300, chans=(0, 1, 2) if run % 2 else (0,))
        ids = stream_ids(rng, stream) if run % 4 >= 2 else None
        c = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, voices, opts, stream, max_out=4096, ids=ids),
                     rvel=True, ids=True)
        p = py_events(python_alloc(zm.PolyAllocator(voices, legato, retrigger), stream, ids), rvel=True, ids=True)
        assert c == p, (voices, legato, retrigger, run)


@pytest.mark.parametrize("retrigger", [True, False])
def test_mono_allocator_parity(zmlib, retrigger):
    rng = random.Random(7 + retrigger)
    for run in range(20):
        stream = [e for e in random_stream(rng, 300, sustain=False)]
        ids = stream_ids(rng, stream) if run % 2 else None
        opts = zynmod.ALLOC_RETRIGGER if retrigger else 0
        c = [(k, v, n if k == "on" else None, vel if k == "on" else None, lg, rv, id)
             for (k, v, n, vel, lg, _, _, rv, id) in c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_MONO, 1, opts, stream,
                                                                               ids=ids), rvel=True, ids=True)]
        p = [(e.kind, e.voice, e.note, e.velocity, bool(e.legato), e.rvel if e.kind == "off" else None, e.id)
             for e in python_alloc(zm.MonoAllocator(retrigger), stream, ids)]
        assert c == p, run


def ons(evs):
    return [(e[1], e[2]) for e in evs if e[0] == "on"]


def test_poly_channels_and_stealing_order(zmlib):
    """Free voices first (never used, then released longest ago), else the oldest note is stolen"""
    def run(stream, voices=4, legato=False):
        return c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, voices, zynmod.ALLOC_LEGATO if legato else 0,
                                         stream))
    s = [(0x90, n, 100) for n in (60, 62, 64, 65)]
    assert ons(run(s)) == [(0, 60), (1, 62), (2, 64), (3, 65)]
    # released 62, then 60: the next note takes 62's voice (released first), the one after 60's
    s2 = s + [(0x80, 62, 0), (0x80, 60, 0), (0x90, 67, 100), (0x90, 69, 100)]
    assert ons(run(s2))[4:] == [(1, 67), (0, 69)]
    # all held: the oldest note (64 on voice 2, then 65 on 3) is stolen, off before on
    s3 = s2 + [(0x90, 71, 100), (0x90, 72, 100)]
    evs = run(s3)[-4:]
    assert evs == [("off", 2, 64, 100, False, 0, True), ("on", 2, 71, 100, False, 0, True),
                   ("off", 3, 65, 100, False, 0, True), ("on", 3, 72, 100, False, 0, True)]
    # the same key on another channel is another note
    assert ons(run([(0x90, 60, 100), (0x91, 60, 100)])) == [(0, 60), (1, 60)]
    # the same key again: a voice of its own (FIFO, the default); retrigger: its voice restarts
    assert run([(0x90, 60, 100), (0x90, 60, 90)])[1:] == [("on", 1, 60, 90, False, 0, False)]
    rt = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 4, zynmod.ALLOC_RETRIGGER,
                                   [(0x90, 60, 100), (0x90, 60, 90)]))
    assert rt[1:] == [("off", 0, 60, 100, False, 0, False), ("on", 0, 60, 90, False, 0, False)]


def test_poly_ids_and_stand_ins(zmlib):
    """Voices by id: a note-off ends the voice of its id; one without (or with an unknown id) the key's oldest
    note; notes without ids get stand-ins (origin 3, counting from 1)"""
    Z = 1 << 28
    s = [(0x90, 60, 100), (0x90, 60, 90), (0x90, 60, 80), (0x80, 60, 0), (0x80, 60, 0), (0x80, 60, 0)]
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 4, 0, s, ids=[Z | 1, Z | 2, 0, Z | 2, 0, Z | 77]),
                   ids=True)
    S = zynmod.ID_STANDIN
    assert evs == [("on", 0, 60, 100, False, 0, False, Z | 1), ("on", 1, 60, 90, False, 0, False, Z | 2),
                   ("on", 2, 60, 80, False, 0, False, S | 1),
                   ("off", 1, 60, 90, False, 0, False, Z | 2),      # its id
                   ("off", 0, 60, 100, False, 0, False, Z | 1),     # none: the oldest
                   ("off", 2, 60, 80, False, 0, False, S | 1)]      # unknown: the oldest left
    # a second note-off of an id whose voice is released: the key's oldest note (a note-off is never dropped)
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 4, 0, [(0x90, 60, 100), (0x90, 60, 90), (0x80, 60, 0),
                                                                     (0x80, 60, 0)], ids=[Z | 1, Z | 2, Z | 1, Z | 1]),
                   ids=True)
    assert [e[0] for e in evs] == ["on", "on", "off", "off"] and evs[3][7] == Z | 2


def test_poly_legato_steal_and_return(zmlib):
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 2, zynmod.ALLOC_LEGATO,
                                    [(0x90, 60, 100), (0x90, 62, 100), (0x90, 64, 90), (0x80, 64, 0)]))
    # 64 steals 60's voice legato; releasing 64 returns the voice to 60 (still held), legato
    assert evs[2:] == [("off", 0, 60, 100, False, 0, True), ("on", 0, 64, 90, True, 0, True),
                       ("off", 0, 64, 90, False, 0, False), ("on", 0, 60, 100, True, 0, False)]
    # without legato: no return, 60's later note off is ignored
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 2, 0,
                                    [(0x90, 60, 100), (0x90, 62, 100), (0x90, 64, 90), (0x80, 64, 0),
                                     (0x80, 60, 0)]))
    assert evs[2:] == [("off", 0, 60, 100, False, 0, True), ("on", 0, 64, 90, False, 0, True),
                       ("off", 0, 64, 90, False, 0, False)]


def test_poly_sustain_and_all_notes_off(zmlib):
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 2, 0,
                                    [(0xB0, 64, 127), (0x90, 60, 100), (0x80, 60, 0), (0x90, 62, 100),
                                     (0x90, 64, 100), (0xB0, 64, 0)]))
    # the sustained voice stays busy: 62 takes voice 1, 64 steals the oldest (60, sustained)
    assert evs == [("on", 0, 60, 100, False, 0, False), ("keyup", 0, 60, 100, False, 0, False),
                   ("on", 1, 62, 100, False, 0, False), ("off", 0, 60, 100, False, 0, True),
                   ("on", 0, 64, 100, False, 0, True)]
    evs = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 4, 0,
                                    [(0x90, 60, 100), (0x91, 62, 100), (0xB0, 64, 127), (0x80, 60, 0),
                                     (0xB0, 123, 0), (0xB0, 64, 0)]))
    assert evs[3:] == [("off", 0, 60, 100, False, 0, False), ("off", 1, 62, 100, False, 1, False)]


# ---------------------------------------------------------------------------
# The expander offline
# ---------------------------------------------------------------------------

def expander(r, voices=4, **params):
    x = r.add_expander()
    assert x >= 0
    r.set_expander_param(x, "voices", voices)
    for k, v in params.items():
        r.set_expander_param(x, k, v)
    return x


def run(r, x, cycles, n=N, events=None, sources=(), voices=4):
    """cycles of n frames: events {absolute frame: [bytes]} into the expander's input; returns the
    output [(absolute frame, bytes)] and the captured sources' values per voice {slot: [[values]]}"""
    out = []
    vals = {s: [[] for _ in range(voices)] for s in sources}
    for c in range(cycles):
        f0 = c * n
        for f, evs in sorted((events or {}).items()):
            if f0 <= f < f0 + n:
                for data in evs:
                    assert r.offline_expander_midi(x, f - f0, bytes(data)) == 0
        assert r.offline_process(n) == 0
        out += [(f0 + f, d) for f, d in r.offline_expander_output(x)]
        for s in sources:
            for v in range(voices):
                vals[s][v] += r.offline_voice_values(s, v, n)
    return out, vals


def test_mcm_notes_on_member_channels_and_release_velocity(offline):
    r = offline
    x = expander(r, voices=3)
    r.commit()
    events = {10: [b"\x90\x3c\x64"], 11: [b"\x91\x40\x50"], 600: [b"\x80\x3c\x21"], 700: [b"\xc0\x05"],
              701: [b"\xb0\x01\x30"], 702: [b"\xe0\x00\x50"]}
    out, _ = run(r, x, 3, events=events)
    # the MCM first: RPN 6 = 3 members on channel 1, then the null RPN
    assert [d for _, d in out[:5]] == [b"\xb0\x65\x00", b"\xb0\x64\x06", b"\xb0\x06\x03", b"\xb0\x65\x7f",
                                       b"\xb0\x64\x7f"]
    notes = [(f, d) for f, d in out if d[0] & 0xE0 == 0x80]
    assert notes == [(10, b"\x91\x3c\x64"), (11, b"\x92\x40\x50"), (600, b"\x81\x3c\x21")]
    # the voice's expression comes before its note at the same frame (centre bend, no pressure, CC74 64)
    at10 = [d for f, d in out if f == 10]
    assert at10 == [b"\xe1\x00\x40", b"\xd1\x00\x00", b"\xb1\x4a\x40", b"\x91\x3c\x64"]
    # other channel messages go to the master channel; a plain input's bend goes to its voices
    assert (700, b"\xc0\x05\x00") in out and (701, b"\xb0\x01\x30") in out
    # a plain input's bend on channel 1: kept for channel 1's next notes; no voice plays one now (60
    # was released at 600), so nothing is sent
    assert [(f, d) for f, d in out if f == 702] == []
    info = r.expander_info(x)
    assert info["voices"] == 3 and info["notes_in"] == 2 and info["mcm_sent"] == 1 and info["dropped"] == 0


def bend_semis(d, bend_range=48.0):
    return ((d[1] | (d[2] << 7)) - 8192) / 8192.0 * bend_range


def test_plain_input_bend_follows_its_notes_voices(offline):
    """A plain keyboard on channel 1: its pitch wheel (range 2) bends every voice of its notes on its
    member channel (not the synth's master channel)"""
    r = offline
    x = expander(r, voices=4)
    r.commit()
    events = {5: [b"\x90\x3c\x64", b"\x90\x40\x64"], 300: [b"\xe0\x7f\x7f"]}
    out, _ = run(r, x, 2, events=events)
    bends = {d[0] & 0x0F: bend_semis(d) for f, d in out if f == 300 and d[0] & 0xF0 == 0xE0}
    assert set(bends) == {1, 2}
    for v in bends.values():
        assert v == pytest.approx(2.0 * 8191 / 8192, abs=48 / 8192)


def test_a_members_rpn0_sets_its_zones_member_range(offline):
    """MPE input (lower zone): an RPN 0 of 24 semitones on member channel 3 sets every member channel's input range
    (MPE 1.0 §2.4, zynmpe's mpe_zones_cc), so member 2's bend +2048 of 8192 is 6 semitones (not 12 of 48): the
    synth's member channel bends 6 of its 48"""
    r = offline
    x = expander(r, voices=2, input="mpe")
    r.commit()
    events = {5: [b"\xb2\x65\x00", b"\xb2\x64\x00", b"\xb2\x06\x18", b"\xb2\x26\x00"],
              10: [b"\x91\x3c\x64"], 300: [b"\xe1\x00\x50"]}
    out, _ = run(r, x, 2, events=events)
    bends = [bend_semis(d) for f, d in out if f >= 300 and d[0] == 0xE1]
    assert bends and bends[-1] == pytest.approx(6.0, abs=48 / 8192)


def lfo_setup(r, x, rate=3.0, retrigger=1, phase=0, shape=0, polarity=0):
    z = r.add_zm("LFO")
    for sym, v in (("rate", rate), ("retrigger", retrigger), ("phase", phase), ("shape", shape),
                   ("polarity", polarity)):
        r.set_zm_param(z, sym, v)
    r.set_zm_expander(z, x)
    s = r.add_zm_source(z)
    assert r.offline_capture_voices(s) == 0
    return z, s


def python_voices(make_model, voices, frames, events, mpe=False, legato=False, busy=None, release=0):
    """A Python model with N voices fed the expander's voice events (ExpanderInput) at their frames:
    per voice its values at frames 0..frames-1 for each output. The releasing voices end at a cycle's start (N frames)
    as the expander's (release_ms): release frames after their note off and when busy(model, voice, t) (its envelopes
    at the last cycle's last frame t, None: idle) is False"""
    inp = zm.ExpanderInput(voices, legato, mpe)
    model = make_model(zm.PolyAllocator(voices))
    vals = {o: [[None] * frames for _ in range(voices)] for o in model.outputs}
    released = {}
    for f in range(frames):
        t = f / RATE
        a = inp.allocator
        if f % N == 0:
            for v in range(voices):
                if a.voice_state(v) == zm.VS_RELEASED and f - released.get(v, 0) >= release and \
                        not (f and busy and busy(model, v, (f - 1) / RATE)):
                    a.end(v)
        for data in events.get(f, ()):
            for ev in inp.event(bytes(data)):
                model.voice_event(ev, t)
                if ev.kind == "off":
                    released[ev.voice] = f
        for o in model.outputs:
            for v in range(voices):
                vals[o][v][f] = model.value(o, t, v)
    return vals


def compare_voices(c_vals, py_vals, tol=0.0):
    """Frames where C rendered the voice (not NaN) equal Python's"""
    n_cmp = 0
    for v, (cv, pv) in enumerate(zip(c_vals, py_vals)):
        for f, (a, b) in enumerate(zip(cv, pv)):
            if a != a:
                continue
            assert b is not None, (v, f)
            if tol:
                assert a == pytest.approx(b, abs=tol), (v, f)
            else:
                assert a == b, (v, f, a, b)
            n_cmp += 1
    return n_cmp


def chord_events(rng, frames, chans=(0,), pressure=False):
    ev = {}
    stream = random_stream(rng, 40, chans=chans)
    for i, data in enumerate(stream):
        ev.setdefault(rng.randrange(frames), []).append(bytes(data))
    if pressure:
        for _ in range(20):
            c = rng.choice(chans)
            ev.setdefault(rng.randrange(frames), []).append(bytes([0xD0 | c, rng.randint(0, 127)]))
    return ev


@pytest.mark.parametrize("shape", range(len(zm.SHAPES)))
def test_per_voice_lfo_parity(offline, shape):
    r = offline
    x = expander(r, voices=4)
    rate, phase = [0.37, 2.0, 7.3, 13.0, 1.0, 5.5][shape], 45 * shape
    z, s = lfo_setup(r, x, rate=rate, phase=phase, shape=shape, polarity=shape % 2)
    r.set_zm_param(z, "seed", 1234 + shape)
    r.commit()
    rng = random.Random(shape)
    cycles = 24
    events = chord_events(rng, cycles * N)
    _, vals = run(r, x, cycles, events=events, sources=[s])

    def make(alloc):
        m = zm.LFOModel(alloc)
        m.shape, m.clock.rate, m.phase = zm.SHAPES[shape], rate, phase / 360.0
        m.bipolar, m.retrigger, m.seed = shape % 2 == 0, True, 1234 + shape
        return m
    py = python_voices(make, 4, cycles * N, events)
    assert compare_voices(vals[s], py["out"]) > cycles * N


def test_per_voice_random_has_its_own_seed_and_parity(offline):
    r = offline
    x = expander(r, voices=3)
    z = r.add_zm("Random")
    for sym, v in (("rate", 9.0), ("retrigger", 1), ("seed", 777), ("smoothing", 0.3)):
        r.set_zm_param(z, sym, v)
    r.set_zm_expander(z, x)
    s = r.add_zm_source(z)
    r.offline_capture_voices(s)
    r.commit()
    rng = random.Random(3)
    cycles = 20
    events = chord_events(rng, cycles * N)
    _, vals = run(r, x, cycles, events=events, sources=[s], voices=3)

    def make(alloc):
        m = zm.RandomModel(alloc)
        m.clock.rate, m.retrigger, m.seed, m.smoothing = 9.0, True, 777, 0.3
        return m
    py = python_voices(make, 3, cycles * N, events)
    assert compare_voices(vals[s], py["out"]) > cycles * N
    # the voices' sequences differ (their own seeds)
    seqs = [tuple(round(v, 9) for v in vv if v == v)[:200] for vv in vals[s]]
    assert len(set(seqs)) == 3


def test_per_voice_note_outputs_parity_with_pressure(offline):
    r = offline
    x = expander(r, voices=4)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    srcs = {o: r.add_zm_source(z, o) for o in zm.NOTE_OUTPUTS}
    for s in srcs.values():
        assert r.offline_capture_voices(s) == 0
    r.commit()
    rng = random.Random(11)
    cycles = 16
    events = chord_events(rng, cycles * N, chans=(0, 1, 2), pressure=True)
    _, vals = run(r, x, cycles, events=events, sources=list(srcs.values()))
    py = python_voices(lambda a: zm.NoteModel(a), 4, cycles * N, events)
    for o, s in srcs.items():
        cv = [[a for a in vv] for vv in vals[s]]
        if o not in ("gate", "aftertouch"):
            # (C: 0.0 before the voice's first note or release, where Python has None: no value)
            for v in range(4):
                for f in range(len(cv[v])):
                    if py[o][v][f] is None:
                        cv[v][f] = float("nan")
        assert compare_voices(cv, py[o]) > 0, o


def test_mpe_pitch_target_per_voice_at_the_step_frames(offline):
    """An LFO per voice (retriggered at its note) => "MPE pitch" (-12..12 semitones, depth 0.1): each
    voice's bend on its channel equals the voice's LFO value through the binding's maths, at every
    step frame where it changed; at a note on before the note"""
    r = offline
    x = expander(r, voices=4, step=32)
    z, s = lfo_setup(r, x, rate=5.0)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    assert t >= 0
    b = r.add_binding(s, t, 0.1)
    r.commit()
    events = {100: [b"\x90\x3c\x64"], 1000: [b"\x90\x40\x64"], 1500: [b"\x90\x43\x64"]}
    out, vals = run(r, x, 8, events=events, sources=[s])
    bends = [(f, d) for f, d in out if d[0] & 0xF0 == 0xE0]
    assert bends, out[:10]
    for f, d in bends:
        v = (d[0] & 0x0F) - 1
        lfo = vals[s][v][f]
        semis = -12.0 + min(1.0, max(0.0, 0.5 + 0.1 * lfo)) * 24.0
        q = max(0, min(16383, int(np.rint(8192 + semis / 48.0 * 8192))))
        assert (d[1] | (d[2] << 7)) == q, (f, v)
        assert f in (100, 1000, 1500) or f % 32 == 0, f
    # each voice moves on its own (different phases: retriggered at different frames)
    per_voice = {}
    for f, d in bends:
        per_voice.setdefault(d[0] & 0x0F, []).append((f, d[1] | (d[2] << 7)))
    assert set(per_voice) == {1, 2, 3}
    at = {ch: dict(seq) for ch, seq in per_voice.items()}
    common = sorted(set(at[1]) & set(at[2]) & set(at[3]))
    assert any(len({at[1][f], at[2][f], at[3][f]}) == 3 for f in common)
    # at a note on: the bend before the note, at the same frame
    at1000 = [d for f, d in out if f == 1000]
    assert at1000.index(next(d for d in at1000 if d[0] == 0xE2)) < at1000.index(b"\x92\x40\x64")


MCM3 = [b"\xb0\x65\x00", b"\xb0\x64\x06", b"\xb0\x06\x03", b"\xb0\x65\x7f", b"\xb0\x64\x7f"]


def rpn0(ch, semis, cents=0):
    st = 0xB0 | ch
    return [bytes([st, 101, 0]), bytes([st, 100, 0]), bytes([st, 6, semis]), bytes([st, 38, cents]),
            bytes([st, 101, 127]), bytes([st, 100, 127])]


def test_device_setup_mcm_then_bend_sensitivity_once(offline):
    """An external MPE device (a MIDI-out chain, send_bend on): the MCM, then RPN 0 on the master
    channel (its range) and on each member channel (the members' range), then nothing more of it
    until something changes"""
    r = offline
    x = expander(r, voices=3, send_bend=1, bend_range=24, master_bend_range=2.5)
    r.commit()
    out, _ = run(r, x, 3)
    want = MCM3 + rpn0(0, 2, 50) + rpn0(1, 24) + rpn0(2, 24) + rpn0(3, 24)
    assert [d for _, d in out] == want
    assert all(f == 0 for f, _ in out)
    assert r.expander_info(x)["mcm_sent"] == 1
    # a member range change: the whole setup again (the MCM resets the device's ranges)
    r.set_expander_param(x, "bend_range", 12)
    out, _ = run(r, x, 2)
    assert [d for _, d in out] == MCM3 + rpn0(0, 2, 50) + rpn0(1, 12) + rpn0(2, 12) + rpn0(3, 12)
    assert r.expander_info(x)["mcm_sent"] == 2
    # a master range change too
    r.set_expander_param(x, "master_bend_range", 7)
    out, _ = run(r, x, 1)
    assert [d for _, d in out][5:11] == rpn0(0, 7)
    # an explicit request (a reconnect, a snapshot load)
    r.expander_send_mcm(x)
    out, _ = run(r, x, 1)
    assert len(out) == 5 + 4 * 6 and r.expander_info(x)["mcm_sent"] == 4


def test_internal_synth_gets_the_mcm_only(offline):
    """send_bend off (an internal synth, the default): the MCM alone; a range change sends nothing"""
    r = offline
    x = expander(r, voices=3, bend_range=24)
    r.commit()
    out, _ = run(r, x, 2)
    assert [d for _, d in out] == MCM3
    r.set_expander_param(x, "bend_range", 12)
    out, _ = run(r, x, 1)
    assert out == []


@pytest.mark.parametrize("bend_range", [2.0, 12.0, 48.0, 96.0])
def test_pitch_target_follows_the_bend_range(offline, bend_range):
    """The member channels' bend codes the target's semitones by the expander's bend range: a constant
    pitch base of +1.5 semitones is 8192 + 1.5 / range x 8192 (clamped at the range's ends)"""
    r = offline
    x = expander(r, voices=2, send_bend=1, bend_range=bend_range)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 1.5)
    assert t >= 0
    r.commit()
    out, _ = run(r, x, 2, events={100: [b"\x90\x3c\x64"]})
    bend = next(d for f, d in out if f == 100 and d[0] == 0xE1)
    q = max(0, min(16383, int(np.rint(8192 + 1.5 / bend_range * 8192))))
    assert (bend[1] | (bend[2] << 7)) == q
    assert bend_semis(bend, bend_range) == pytest.approx(min(1.5, bend_range), abs=bend_range / 8192)


def test_incoming_mpe_is_combined_with_the_modulation(offline):
    """An MPE input (lower zone, its MCM read in auto mode): a member channel's bend (range 48) + the
    modulation's offset; its pressure and CC74's deviation from rest added to the targets'; the
    master channel's bend to the synth's master channel"""
    r = offline
    x = expander(r, voices=4, step=64)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    gate = r.add_zm_source(z, "gate")
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    tp = r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear_map(0.0, 1.0), 0.0)
    r.add_binding(gate, t, 0.25)      # +6 semitones while the gate is open
    r.add_binding(gate, tp, 0.2)      # +0.2 pressure
    r.commit()
    mcm = [b"\xb0\x65\x00", b"\xb0\x64\x06", b"\xb0\x06\x0f"]
    # member channel 3 (index 2): bend +1 semitone (of 48) before its note, pressure 64, CC74 100
    events = {0: mcm, 50: [b"\xe2" + bytes([(8192 + 171) & 0x7F, (8192 + 171) >> 7]), b"\xd2\x40", b"\xb2\x4a\x64",
                           b"\x92\x3c\x64"],
              400: [b"\xe0\x00\x50"]}
    out, _ = run(r, x, 2, events=events)
    assert r.expander_info(x)["input_mpe"] == 1
    at50 = [d for f, d in out if f == 50]
    bend = next(d for d in at50 if d[0] == 0xE1)
    assert bend_semis(bend) == pytest.approx(6.0 + 171 / 8192 * 48, abs=48 / 8192)
    press = next(d for d in at50 if d[0] == 0xD1)
    assert press[1] == round((64 / 127 + 0.2) * 127)
    cc74 = next(d for d in at50 if d[0] == 0xB1)
    assert cc74[1:] == b"\x4a\x64"
    # the MCM of the input isn't passed on (the expander's own configures the synth)
    assert sum(1 for _, d in out if d[:2] == b"\xb0\x06") == 1
    # the master channel's bend: to the synth's master channel
    assert (400, b"\xe0\x00\x50") in out


def test_reductions_for_mono_targets(offline):
    """A poly source to mono CV targets: last (the newest voice), max, sum and mean over the open gates"""
    r = offline
    x = expander(r, voices=3)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    vel = r.add_zm_source(z, "velocity")
    r.offline_capture_voices(vel)
    gate = r.add_zm_source(z, "gate")
    r.offline_capture_voices(gate)
    tl, tm, ts, ta = (r.add_cv_target(linear_map(0.0, 4.0), 0.0) for _ in range(4))
    bl = r.add_binding(vel, tl, 1.0, mode="set")
    bm = r.add_binding(vel, tm, 1.0, mode="set")
    bs = r.add_binding(gate, ts, 0.25)
    ba = r.add_binding(vel, ta, 1.0, mode="set")
    assert r.set_binding_reduce(bm, "max") == 0 and r.set_binding_reduce(bs, "sum") == 0
    assert r.set_binding_reduce(ba, "mean") == 0
    assert r.set_binding_reduce(ba, 4) == -1
    r.commit()
    events = {10: [b"\x90\x3c\x7f"], 20: [b"\x90\x3e\x40"], 30: [b"\x90\x40\x20"], 300: [b"\x80\x3c\x00"]}
    assert r.offline_expander_midi(x, 0, b"\xfe") == 0
    out, vals = run(r, x, 1, events=events, sources=[vel, gate], voices=3)
    buf = lambda t: np.ctypeslib.as_array(r.lib.zynmod_offline_target_buffer(t), shape=(N,)).copy()
    yl, ym, ys, ya = buf(tl), buf(tm), buf(ts), buf(ta)
    # last: the newest voice's velocity (set mode: lo + v x 4)
    assert yl[25] == pytest.approx(4 * 64 / 127, abs=1e-6) and yl[40] == pytest.approx(4 * 32 / 127, abs=1e-6)
    # max over open gates: 127 until 60's off at 300, then 64
    assert ym[40] == pytest.approx(4.0, abs=1e-6) and ym[310] == pytest.approx(4 * 64 / 127, abs=1e-6)
    # sum of the gates x 0.25 of the range: 3 voices => 0.75 x 4 = 3, after one off 2
    assert ys[40] == pytest.approx(3.0, abs=1e-6) and ys[310] == pytest.approx(2.0, abs=1e-6)
    # mean of the open gates' velocities: (127 + 64 + 32) / 3, after 60's off (64 + 32) / 2; one voice: its own
    assert ya[40] == pytest.approx(4 * (127 + 64 + 32) / 3 / 127, abs=1e-6)
    assert ya[310] == pytest.approx(4 * (64 + 32) / 2 / 127, abs=1e-6)
    assert ya[15] == pytest.approx(4.0, abs=1e-6)
    # a system message passes unchanged
    assert (0, b"\xfe\x00\x00") in out


def test_expression_tail_and_no_traffic_when_idle(offline):
    r = offline
    x = expander(r, voices=2, step=64, release_ms=10)
    z, s = lfo_setup(r, x, rate=20.0)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    r.add_binding(s, t, 0.2)
    r.commit()
    out, _ = run(r, x, 6, events={10: [b"\x90\x3c\x64"], 600: [b"\x80\x3c\x00"]})
    bends = [f for f, d in out if d[0] == 0xE1]
    # updates while held and for 10 ms (480 frames) after the release, none later
    assert max(bends) < 600 + 480 + 64 and max(bends) >= 600 + 480 - 64
    assert any(600 < f for f in bends)


def test_voice_count_change_ends_notes_and_sends_the_mcm(offline):
    r = offline
    x = expander(r, voices=4)
    r.commit()
    out, _ = run(r, x, 1, events={5: [b"\x90\x3c\x64"]})
    r.set_expander_param(x, "voices", 2)
    out, _ = run(r, x, 1)
    assert out[0] == (0, b"\x81\x3c\x40")
    assert b"\xb0\x06\x02" in [d for _, d in out]


def test_removing_the_expander_ends_its_notes(offline):
    r = offline
    x = expander(r, voices=4)
    r.commit()
    run(r, x, 1, events={5: [b"\x90\x3c\x64"], 6: [b"\x90\x3e\x64"]})
    r.remove_expander(x)
    r.commit()
    assert r.offline_process(N) == 0
    out = r.offline_expander_output(x)
    assert (0, b"\x81\x3c\x40") in out and (0, b"\x82\x3e\x40") in out
    assert (0, b"\xe1\x00\x40") in out


def test_mono_targets_unchanged_without_expanders(offline):
    """A mono modulation chain renders as before (no expander: the mono allocator, voice 0)"""
    r = offline
    z = r.add_zm("LFO")
    r.set_zm_param(z, "rate", 2.0)
    s = r.add_zm_source(z)
    r.commit()
    assert r.offline_process(N) == 0
    m = zm.LFOModel()
    m.clock.rate = 2.0
    assert r.offline_values(s, N) == [m.value("out", f / RATE, 0) for f in range(N)]


# ---------------------------------------------------------------------------
# The output's order (docs/zynmod.md "Frames and order"): several notes in one period, fewer voices
# ---------------------------------------------------------------------------

def is_expr(d, ch):
    return d[0] in (0xE0 | ch, 0xD0 | ch) or (d[0] == 0xB0 | ch and d[1] == 74)


def replay(out, members, tail=True):
    """Replays the expander's output into a synth with unlimited voices that tracks the notes per
    member channel: a note off only for a sounding note, no note on over a sounding note, at a frame
    with a note on on a channel its expression right before the last one (its three dimensions, after
    the channel's other events at that frame), without a tail no expression on a channel with no
    note (but its note on's, and while the pedal holds released keys' voices). Returns the notes
    still sounding {channel: set}"""
    sounding = {ch: set() for ch in range(1, 16)}
    on_at = {(f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[2] > 0}
    frames = {}
    for i, (f, d) in enumerate(out):
        frames.setdefault(f, []).append(i)
    for f, idx in frames.items():
        for ch in range(1, members + 1):
            evs = [(i, out[i][1]) for i in idx if out[i][1][0] & 0x0F == ch]
            ons = [k for k, (_, d) in enumerate(evs) if d[0] == 0x90 | ch and d[2] > 0]
            exprs = [k for k, (_, d) in enumerate(evs) if is_expr(d, ch)]
            if ons:
                last = ons[-1]
                # the expression of the note on: the three events right before it, none elsewhere
                assert exprs == [last - 3, last - 2, last - 1], (f, ch, [d.hex() for _, d in evs])
    pedal = False
    for f, d in out:
        st, ch = d[0] & 0xF0, d[0] & 0x0F
        if d[0] == 0xB0 and d[1] == 64:
            pedal = d[2] >= 64
        if ch == 0 or ch > members:
            assert not (st in (0x80, 0x90) or is_expr(d, ch)), (f, d.hex())
            continue
        if st == 0x90 and d[2] > 0:
            assert d[1] not in sounding[ch], ("note on over a sounding note", f, d.hex())
            sounding[ch].add(d[1])
        elif st in (0x80, 0x90):
            assert d[1] in sounding[ch], ("note off before its note on", f, d.hex())
            sounding[ch].discard(d[1])
        elif is_expr(d, ch) and not tail and not pedal and (f, ch) not in on_at:
            assert sounding[ch], ("expression without a note", f, d.hex())
    return {ch: s for ch, s in sounding.items() if s}


def order_rig(r, voices, legato=0, release_ms=0):
    x = expander(r, voices=voices, legato=legato, step=64, release_ms=release_ms)
    z, s = lfo_setup(r, x, rate=7.0)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    r.add_binding(s, t, 0.3)
    r.commit()
    return x


ON = lambda c, k, v=100: bytes((0x90 | c, k, v))     # noqa: E731
OFF = lambda c, k, v=0: bytes((0x80 | c, k, v))      # noqa: E731
END = {1500: [b"\xb0\x40\x00", b"\xb0\x7b\x00"]}

ORDER_CASES = {
    # the report: 1 voice, 60 then 64 at one frame (on two input channels and on one)
    "1v-same-frame-2ch": (1, 0, {10: [ON(1, 60), ON(2, 64)], 600: [OFF(1, 60), OFF(2, 64)]}),
    "1v-same-frame": (1, 0, {10: [ON(0, 60), ON(0, 64)], 600: [OFF(0, 60), OFF(0, 64)]}),
    "1v-frame-0": (1, 0, {0: [ON(0, 60), ON(0, 64), ON(0, 67)]}),
    "1v-two-frames": (1, 0, {10: [ON(0, 60)], 20: [ON(0, 64)], 30: [OFF(0, 60)], 600: [OFF(0, 64)]}),
    "2v-same-frame": (2, 0, {10: [ON(0, 60), ON(0, 62), ON(0, 64)], 600: [OFF(0, 60), OFF(0, 62), OFF(0, 64)]}),
    "2v-frames": (2, 0, {10: [ON(0, 60), ON(0, 62)], 30: [ON(0, 64), ON(0, 65)], 31: [ON(0, 67)],
                         700: [OFF(0, 64), OFF(0, 65), OFF(0, 67)]}),
    "1v-on-off-same-key": (1, 0, {10: [ON(0, 60), OFF(0, 60)], 20: [ON(0, 62)], 21: [OFF(0, 62)]}),
    "2v-on-off-on": (2, 0, {10: [ON(0, 60), OFF(0, 60), ON(0, 60)], 11: [ON(0, 62), ON(0, 64), OFF(0, 62)],
                            600: [OFF(0, 60), OFF(0, 64)]}),
    "1v-legato-same-frame": (1, 1, {10: [ON(0, 60), ON(0, 64), OFF(0, 64)], 600: [OFF(0, 60)]}),
    "1v-legato-return": (1, 1, {10: [ON(0, 60), ON(0, 64)], 300: [OFF(0, 64)], 600: [OFF(0, 60)]}),
    "2v-legato": (2, 1, {10: [ON(0, 60), ON(0, 62), ON(0, 64), OFF(0, 62), ON(0, 65), OFF(0, 64)],
                         600: [OFF(0, 60), OFF(0, 65)]}),
    "1v-all-notes-off": (1, 0, {10: [ON(0, 60), b"\xb0\x7b\x00", ON(0, 64)], 600: [OFF(0, 64)]}),
    "1v-sustain": (1, 0, {10: [b"\xb0\x40\x7f", ON(0, 60), OFF(0, 60), ON(0, 64), b"\xb0\x40\x00"],
                          600: [OFF(0, 64)]}),
}


@pytest.mark.parametrize("release_ms", [0, 10])
@pytest.mark.parametrize("case", sorted(ORDER_CASES))
def test_output_order_with_steals_in_one_period(offline, case, release_ms):
    """Notes in one period with fewer voices than notes: every member channel's stream is causal (a
    note's on before its off), the expression of a note on right before it (after the stolen note's
    off), no note left hanging in a synth with more voices than the expander"""
    voices, legato, events = ORDER_CASES[case]
    r = offline
    x = order_rig(r, voices, legato, release_ms)
    out, _ = run(r, x, 4, events={**events, **END})
    # the MCM first, before any expression or note at frame 0
    assert [d for _, d in out[:5]] == [b"\xb0\x65\x00", b"\xb0\x64\x06", bytes((0xB0, 6, voices)),
                                       b"\xb0\x65\x7f", b"\xb0\x64\x7f"]
    assert replay(out, voices, tail=release_ms > 0) == {}
    assert r.expander_info(x)["dropped"] == 0


def test_output_order_the_report(offline):
    """docs: 1 voice, 60 on member 1 and 64 on member 2 at one frame (results 2026-12-20 mpe-input
    entry 4): 60's on, its off, 64's expression, 64's on"""
    r = offline
    x = expander(r, voices=1, input=2)
    r.commit()
    out, _ = run(r, x, 1, events={10: [b"\x91\x3c\x64", b"\x92\x40\x5a"]})
    at10 = [d for f, d in out if f == 10]
    assert at10 == [b"\x91\x3c\x64", b"\x81\x3c\x40", b"\xe1\x00\x40", b"\xd1\x00\x00", b"\xb1\x4a\x40",
                    b"\x91\x40\x5a"]


@pytest.mark.parametrize("voices", [1, 2, 3])
@pytest.mark.parametrize("legato", [0, 1])
@pytest.mark.parametrize("release_ms", [0, 10])
def test_output_order_random_streams(offline, voices, legato, release_ms):
    """Random notes, sustain and all notes off, clustered on few frames of each period (several
    events per frame): causal per channel, nothing hanging at the end"""
    rng = random.Random(1000 * voices + 10 * legato + release_ms)
    stream = random_stream(rng, 240, chans=(0, 1, 2))
    events = {}
    for i, ev in enumerate(stream):
        cycle = i // 24
        f = cycle * N + rng.choice((0, 3, 3, 100, 100, 101, N - 1))
        events.setdefault(f, []).append(bytes(ev))
    r = offline
    x = order_rig(r, voices, legato, release_ms)
    out, _ = run(r, x, 14, events={**events, 13 * N: [b"\xb0\x40\x00", b"\xb0\x7b\x00"]})
    assert replay(out, voices, tail=release_ms > 0) == {}
    assert r.expander_info(x)["dropped"] == 0


def test_voice_count_change_mid_note_order(offline):
    """A voice count change while notes sound: their note offs, then the MCM, then the new notes'
    expression and notes on the new zone's channels; no expression on a channel the zone lost"""
    r = offline
    x = order_rig(r, 3, release_ms=10)
    out1, _ = run(r, x, 1, events={5: [ON(0, 60), ON(0, 62), ON(0, 64)]})
    r.set_expander_param(x, "voices", 1)
    out2, _ = run(r, x, 3, events={0: [ON(0, 67)], 10: [ON(0, 69)], 600: [OFF(0, 69)]})
    d2 = [d for _, d in out2]
    mcm = d2.index(b"\xb0\x06\x01")
    assert sorted(d2[:3]) == [b"\x81\x3c\x40", b"\x82\x3e\x40", b"\x83\x40\x40"]
    assert d2[3:mcm + 3] == [b"\xb0\x65\x00", b"\xb0\x64\x06", b"\xb0\x06\x01", b"\xb0\x65\x7f", b"\xb0\x64\x7f"]
    assert not any(d[0] & 0x0F > 1 for d in d2[mcm + 3:] if d[0] & 0xF0 != 0xB0 or d[1] == 74)
    assert replay(out1 + [(f + N, d) for f, d in out2], 3, tail=True) == {}
