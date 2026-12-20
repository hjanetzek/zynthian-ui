"""zynmod's MIDI note outputs (key tracking, release velocity, note age, per-note random) and the
ZM Slew (docs/zynmod.md "Note outputs and Slew"), offline: frame by frame equal to the Python models
(zyngine/zynmod_modulators.py NoteModel, SlewModel), mono and per voice in an MPE expander; the
release velocity through the allocators (note offs, the sustain pedal, steals); the Slew's input as a
cascade (any source bound to it), per voice when its input is a per-voice source."""

import math
import random

import pytest

from tests.native.zynmod.test_mpe import N, chord_events, compare_voices, expander, python_voices, run as xrun
from tests.native.zynmod.test_zm import RATE, python_values, run
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]


def in_map():
    m = zynmod.Map()
    m.vmin, m.vmax, m.vmid, m.kind = -1.0, 1.0, 0.0, zynmod.MAP_LINEAR
    return m


def slew_input(v, depth):
    """The Slew's input (-1..1, base 0) from a source value v through a "modulate" binding of depth:
    render_chunk's maths for a linear -1..1 target (base position 0.5)"""
    pos = 0.5 + depth * v
    pos = 0.0 if pos < 0.0 else (1.0 if pos > 1.0 else pos)
    y = -1.0 + pos * 2.0
    return -1.0 if y < -1.0 else (1.0 if y > 1.0 else y)


def note_stream(rng, frames, n=300, chans=(0,)):
    """Random notes with release velocities (note offs and note ons with velocity 0)"""
    events, held = {}, set()
    for f in sorted(rng.sample(range(1, frames), n)):
        x = rng.random()
        if x < 0.45 or not held:
            note = rng.randint(20, 110)
            held.add(note)
            data = bytes([0x90 | rng.choice(chans), note, rng.randint(1, 127)])
        elif x < 0.9:
            note = rng.choice(sorted(held))
            held.discard(note)
            data = bytes([0x80, note, rng.randint(0, 127)]) if rng.random() < 0.7 else bytes([0x90, note, 0])
        else:
            data = bytes([0xB0, 123, 0])
            held.clear()
        events.setdefault(f, []).append(data)
    return events


# ---------------------------------------------------------------------------
# MIDI note outputs, mono
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("seed,polarity", [(0, 1), (4242, 0)])
def test_note_outputs_parity_mono(offline, seed, polarity):
    """Key tracking (centre, span), release velocity, note age (a time, changed mid-run), per-note
    random (seed, polarity) through the mono allocator, frame by frame equal to Python's"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("Note")
    params = {"key_center": 48, "key_span": 24.0, "age_time": 0.05, "seed": seed, "polarity": polarity}
    for sym, v in params.items():
        r.set_zm_param(z, sym, v)
    r.set_zm_midi(z, m)
    outs = ("keytrack", "release_vel", "age", "random", "gate")
    srcs = {o: r.add_zm_source(z, o) for o in outs}
    r.commit()
    rng = random.Random(seed + polarity)
    cycles = 40
    events = note_stream(rng, cycles * 256)
    vals = {s: [] for s in srcs.values()}
    for c in range(cycles):
        if c == 20:
            r.set_zm_param(z, "age_time", 0.5)
        f0 = c * 256
        for f, evs in events.items():
            if f0 <= f < f0 + 256:
                for d in evs:
                    r.offline_midi(m, f - f0, d)
        r.offline_process(256)
        for s in srcs.values():
            vals[s] += r.offline_values(s, 256)
    for o, s in srcs.items():
        model = zm.NoteModel()
        model.key_center, model.key_span, model.age_time = 48, 24.0, 0.05
        model.seed, model.bipolar = seed, polarity == 0
        py = python_values(model, o, cycles * 256, events,
                           params={20 * 256: lambda mm: setattr(mm, "age_time", 0.5)})
        assert all((v == 0.0) if p is None else (v == p) for v, p in zip(vals[s], py)), o
        assert any(p is not None for p in py), o
    kt = vals[srcs["keytrack"]]
    assert min(kt) == -1.0 and max(kt) == 1.0                       # clamped (span 24 around C3)
    rnd = [v for v in vals[srcs["random"]] if v]
    assert len(set(rnd)) > 50 and (min(rnd) < 0) == (polarity == 0)


def test_release_velocity_and_age_at_their_frames(offline):
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("Note")
    r.set_zm_param(z, "age_time", 0.01)        # 480 frames
    r.set_zm_midi(z, m)
    rv, age, rnd = (r.add_zm_source(z, o) for o in ("release_vel", "age", "random"))
    r.commit()
    events = {100: [b"\x90\x3c\x64"], 700: [b"\x80\x3c\x21"], 900: [b"\x90\x3e\x64"], 950: [b"\x90\x3e\x00"]}
    vals = run(r, [rv, age, rnd], 4, 512, {f: [(m, d) for d in evs] for f, evs in events.items()})
    assert vals[rv][699] == 0.0 and vals[rv][700] == 0x21 / 127      # none before the first release
    assert vals[rv][949] == 0x21 / 127 and vals[rv][950] == 64 / 127  # a note on with velocity 0: 64
    assert vals[age][100] == 0.0 and vals[age][340] == pytest.approx(0.5) and vals[age][580] == 1.0
    assert vals[age][900] == 0.0                                        # a new note: from 0
    assert vals[rnd][899] != vals[rnd][900] and vals[rnd][99] == 0.0


# ---------------------------------------------------------------------------
# Release velocity through the allocators
# ---------------------------------------------------------------------------

def test_poly_release_velocity_with_the_pedal_and_steals(zmlib):
    evs = zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, 2, 0, [
        (0x90, 60, 100), (0x80, 60, 33),                     # off: 33
        (0xB0, 64, 127), (0x90, 62, 100), (0x80, 62, 44),    # keyup: 44; the pedal lifted: off with 44
        (0xB0, 64, 0),
        (0x90, 64, 100), (0x90, 65, 100), (0x90, 67, 100),   # a steal: off with 64
        (0x90, 65, 0), (0xB0, 123, 0)])                      # a note on 0: 64; all notes off: 64
    got = [(zynmod.VEV_KINDS[e["kind"]], e["note"], e["rvel"], e["steal"]) for e in evs
           if e["kind"] in (2, 3)]
    assert got == [("off", 60, 33, 0), ("keyup", 62, 44, 0), ("off", 62, 44, 0), ("off", 64, 64, 1),
                   ("off", 65, 64, 0), ("off", 67, 64, 0)]


def test_expander_sends_the_release_velocity_and_the_voice_outputs_it(offline):
    r = offline
    x = expander(r, voices=2)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    s = r.add_zm_source(z, "release_vel")
    r.offline_capture_voices(s)
    r.commit()
    events = {10: [b"\x90\x3c\x64", b"\x90\x40\x64"], 300: [b"\x80\x40\x15"], 400: [b"\x80\x3c\x77"]}
    out, vals = xrun(r, x, 2, events=events, sources=[s], voices=2)
    assert (300, b"\x82\x40\x15") in out and (400, b"\x81\x3c\x77") in out
    assert vals[s][1][300] == 0x15 / 127 and vals[s][0][400] == 0x77 / 127
    assert vals[s][1][299] == 0.0                                      # none before


def test_per_voice_note_outputs_with_params_parity(offline):
    r = offline
    x = expander(r, voices=4)
    z = r.add_zm("Note")
    for sym, v in (("key_center", 66), ("key_span", 12.0), ("age_time", 0.02), ("seed", 99), ("polarity", 0)):
        r.set_zm_param(z, sym, v)
    r.set_zm_expander(z, x)
    outs = ("keytrack", "release_vel", "age", "random")
    srcs = {o: r.add_zm_source(z, o) for o in outs}
    for s in srcs.values():
        assert r.offline_capture_voices(s) == 0
    r.commit()
    rng = random.Random(21)
    cycles = 16
    events = chord_events(rng, cycles * N, chans=(0, 1))
    _, vals = xrun(r, x, cycles, events=events, sources=list(srcs.values()))

    def make(alloc):
        m = zm.NoteModel(alloc)
        m.key_center, m.key_span, m.age_time, m.seed, m.bipolar = 66, 12.0, 0.02, 99, True
        return m
    py = python_voices(make, 4, cycles * N, events)
    for o, s in srcs.items():
        cv = [list(vv) for vv in vals[s]]
        for v in range(4):
            for f in range(len(cv[v])):
                if py[o][v][f] is None:
                    cv[v][f] = float("nan")
        assert compare_voices(cv, py[o]) > cycles * N // 2, o
    # each voice its own random sequence
    seqs = [tuple(sorted({round(a, 12) for a in vv if a == a and a != 0.0})) for vv in vals[srcs["random"]]]
    assert len(set(seqs)) == 4


# ---------------------------------------------------------------------------
# Slew
# ---------------------------------------------------------------------------

def slew_pair(r, rise=0.01, fall=0.002, mode=1, polarity=0):
    z = r.add_zm("Slew")
    for sym, v in (("rise", rise), ("fall", fall), ("slew_mode", mode), ("polarity", polarity)):
        r.set_zm_param(z, sym, v)
    model = zm.SlewModel()
    model.rise, model.fall, model.mode, model.bipolar = rise, fall, mode, polarity == 0
    return z, model


@pytest.mark.parametrize("mode", [0, 1])
@pytest.mark.parametrize("polarity", [0, 1])
def test_slew_parity_with_input_steps(offline, mode, polarity):
    """The input set per cycle (its parameter): linear and exponential, rise and fall, unipolar clamp,
    times changed mid-glide"""
    r = offline
    z, model = slew_pair(r, mode=mode, polarity=polarity)
    s = r.add_zm_source(z)
    r.commit()
    rng = random.Random(mode * 2 + polarity)
    vals, inputs, params = [], {}, {}
    for c in range(40):
        x = rng.choice([-1.0, -0.4, 0.0, 0.3, 1.0, rng.uniform(-1, 1)])
        r.set_zm_param(z, "input", x)
        inputs[c * 256] = x
        if c == 25:
            r.set_zm_param(z, "rise", 0.0)
            params[c * 256] = lambda m: setattr(m, "rise", 0.0)
        r.offline_process(256)
        vals += r.offline_values(s, 256)
    py = []
    for f in range(40 * 256):
        t = f / RATE
        if f in params:
            params[f](model)
        if f in inputs:
            model.set_input(inputs[f], t)
        py.append(model.value("out", t))
    assert vals == py
    assert len(set(vals)) > 500                        # it glides
    if polarity:
        assert min(vals) >= 0.0


def test_slew_of_a_random_as_a_cascade(offline):
    """A ZM Random bound to the Slew's input (the renderer's cascade): the Slew in the same frame,
    equal to Python's model fed the binding's value per frame; the steps become glides"""
    r = offline
    rz = r.add_zm("Random")
    for sym, v in (("rate", 20.0), ("seed", 7)):
        r.set_zm_param(rz, sym, v)
    rs = r.add_zm_source(rz)
    z, model = slew_pair(r, rise=0.005, fall=0.02, mode=0)
    s = r.add_zm_source(z)
    t = r.add_zm_target(z, "input", in_map(), 0.0)
    r.add_binding(rs, t, 0.5)
    r.commit()
    vals = run(r, [rs, s], 30, 512)
    py = []
    for f, v in enumerate(vals[rs]):
        tt = f / RATE
        model.set_input(slew_input(v, 0.5), tt)
        py.append(model.value("out", tt))
    assert vals[s] == py
    steps = sum(1 for a, b in zip(vals[rs], vals[rs][1:]) if a != b)
    jumps = sum(1 for a, b in zip(vals[s], vals[s][1:]) if abs(a - b) > 0.01)
    assert steps > 5 and jumps == 0


def test_slew_smooths_a_cc_frame_exactly_from_its_frame(offline):
    """A MIDI CC (7-bit steps) through the Slew: the glide starts at the CC's frame"""
    r = offline
    m = r.add_midi_in()
    cz = r.add_zm("CC")
    r.set_zm_param(cz, "cc", 74)
    r.set_zm_midi(cz, m)
    cs = r.add_zm_source(cz)
    z, _ = slew_pair(r, rise=0.01, fall=0.01, mode=1)
    s = r.add_zm_source(z)
    r.add_binding(cs, r.add_zm_target(z, "input", in_map(), 0.0), 0.5)
    r.commit()
    events = {100: [b"\xb0\x4a\x00"], 1000: [b"\xb0\x4a\x7f"]}
    vals = run(r, [s], 4, 512, {f: [(m, d) for d in evs] for f, evs in events.items()})[s]
    assert vals[999] == 0.0 and vals[1000] == 0.0 and vals[1001] > 0.0
    assert vals[1000 + 480] == pytest.approx(1 - math.exp(-1), rel=1e-9)


def test_per_voice_slew_of_key_tracking_parity(offline):
    """A Slew following the expander with its input from the note's key tracking (a poly source):
    each voice glides to its own note, equal to Python's model per voice"""
    r = offline
    x = expander(r, voices=4)
    nz = r.add_zm("Note")
    r.set_zm_param(nz, "key_span", 12.0)
    r.set_zm_expander(nz, x)
    kt = r.add_zm_source(nz, "keytrack")
    z, _ = slew_pair(r, rise=0.003, fall=0.006, mode=1)
    r.set_zm_expander(z, x)
    s = r.add_zm_source(z)
    r.add_binding(kt, r.add_zm_target(z, "input", in_map(), 0.0), 0.5)
    for src in (kt, s):
        assert r.offline_capture_voices(src) == 0
    r.commit()
    rng = random.Random(5)
    cycles = 16
    events = chord_events(rng, cycles * N)
    _, vals = xrun(r, x, cycles, events=events, sources=[kt, s])
    n_cmp = 0
    for v in range(4):
        model = zm.SlewModel()
        model.rise, model.fall, model.mode = 0.003, 0.006, 1
        for f, (k, y) in enumerate(zip(vals[kt][v], vals[s][v])):
            if y != y:
                assert k != k
                continue
            t = f / RATE
            model.set_input(slew_input(k, 0.5), t)
            assert y == model.value("out", t), (v, f)
            n_cmp += 1
    assert n_cmp > cycles * N
    # the voices differ (their own notes)
    finals = {round(vv[-1], 9) for vv in vals[s] if vv[-1] == vv[-1]}
    assert len(finals) > 1
