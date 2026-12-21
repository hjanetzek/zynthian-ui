"""zynmod's ZM modulators (docs/zynmod.md "M2b"), offline (no JACK): the C maths against the Python
reference (zyngine/zynmod_modulators.py) frame by frame, exactly equal where both count the same
time (free LFO shapes, rates, phases, polarity, retrigger; Random seeds and smoothing; MIDI CC;
MIDI note through the mono allocator), within rounding where the renderer takes its position from
the transport (synced divisions); MIDI at its frame (a gate's edge at the note's frame through a CV
target); the transport (two synced LFOs in phase, aligned to the bar at a start, a tempo change
without a jump, free running while stopped); cascades (an LFO's rate modulated by another one in
the same frame, in dependency order) and a circle left out."""

import math
import random

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

RATE = 48000


def out(r, slot, n):
    buf = r.lib.zynmod_offline_target_buffer(slot)
    return np.ctypeslib.as_array(buf, shape=(n,)).copy()


def run(r, sources, cycles, n=512, events=None):
    """Run cycles of n frames; the sources' values per frame ({slot: [values]}); events: {frame:
    [(midi slot, bytes)]} at absolute frames"""
    vals = {s: [] for s in sources}
    for c in range(cycles):
        f0 = c * n
        for f, evs in sorted((events or {}).items()):
            if f0 <= f < f0 + n:
                for mslot, data in evs:
                    assert r.offline_midi(mslot, f - f0, bytes(data)) == 0
        assert r.offline_process(n) == 0
        for s in sources:
            vals[s] += r.offline_values(s, n)
    return vals


# ---------------------------------------------------------------------------
# The hash, shapes, divisions
# ---------------------------------------------------------------------------

def test_splitmix64_and_the_hash_are_pinned_and_equal(zmlib):
    assert zmlib.zynmod_splitmix64(0) == 0xE220A8397B1DCDAF == zm.splitmix64(0)
    rng = random.Random(5)
    for _ in range(2000):
        x = rng.getrandbits(64)
        assert zmlib.zynmod_splitmix64(x) == zm.splitmix64(x)
        seed, n = rng.getrandbits(32), rng.randint(-10 ** 12, 10 ** 12)
        assert zmlib.zynmod_hash_unit(seed, n) == zm.hash_unit(seed, n)
        v = rng.randint(0, 15)
        assert zmlib.zynmod_voice_seed(seed, v) == zm.voice_seed(seed, v)


def test_shapes_equal(zmlib):
    for i, shape in enumerate(zm.SHAPES[:-1]):
        for k in range(1000):
            x = k / 1000.0
            assert zmlib.zynmod_shape(i, x) == zm.shape_value(shape, x), (shape, x)


# ---------------------------------------------------------------------------
# Parity: frame by frame against the Python models
# ---------------------------------------------------------------------------

def python_values(model, output, frames, events=None, params=None):
    """The Python model's values at frames 0..frames-1 (t = frame / RATE): events {frame: [bytes]}
    applied before the value at their frame (notes, pressure, CCs as the ZM engine passes them);
    params {frame: fn(model)} applied before"""
    vals = []
    for f in range(frames):
        t = f / RATE
        if params and f in params:
            params[f](model)
        for data in (events or {}).get(f, ()):
            status, d1, d2 = data[0], data[1], data[2] if len(data) > 2 else 0
            ev, chan = status >> 4, status & 0xF
            if isinstance(model, zm.CCModel):
                if ev == 0xB and model.matches(chan, d1):
                    model.control(d2, t)
                continue
            if not model.notes_wanted:
                continue
            if ev == 0x9 and d2 > 0:
                model.note_on(d1, d2, t)
            elif ev in (0x8, 0x9):
                model.note_off(d1, t, rvel=d2 if ev == 0x8 else 64)
            elif ev == 0xD:
                model.pressure(d1, t)
            elif ev == 0xA:
                model.pressure(d2, t, note=d1)
            elif ev == 0xE:
                model.bend(d1 | (d2 << 7), t)
            elif ev == 0xB and d1 in (120, 123):
                model.all_off(t)
            elif ev == 0xB and d1 == 74:
                model.timbre(d2, t)
            elif ev == 0xB and d1 == 121:
                model.reset_controllers(t)
        vals.append(model.value(output, t, 0))
    return vals


def lfo_pair(r, shape=0, rate=1.0, phase=0, polarity=0, retrigger=0):
    z = r.add_zm("LFO")
    for sym, v in (("shape", shape), ("rate", rate), ("phase", phase), ("polarity", polarity),
                   ("retrigger", retrigger)):
        r.set_zm_param(z, sym, v)
    model = zm.LFOModel()
    model.shape = zm.SHAPES[shape]
    model.clock.rate = max(zm.RATE_MIN, rate)
    model.phase = (phase % 360) / 360.0
    model.bipolar = polarity == 0
    model.retrigger = bool(retrigger)
    return z, model


@pytest.mark.parametrize("shape", range(len(zm.SHAPES)))
def test_lfo_parity_free(offline, shape):
    r = offline
    rng = random.Random(shape)
    pairs = []
    for k in range(3):
        rate = rng.choice([0.01, 0.37, 1.0, 7.3, 19.9])
        z, model = lfo_pair(r, shape, rate, rng.randint(0, 359), k % 2)
        pairs.append((r.add_zm_source(z), model))
    r.commit()
    n = 512
    vals = run(r, [s for s, _ in pairs], 40, n)
    for s, model in pairs:
        assert vals[s] == python_values(model, "out", 40 * n), (shape, s)


def test_lfo_rate_change_reanchors_without_a_jump(offline):
    """A new rate at a frame: the position goes on from there (VoicePosition), equal to Python"""
    r = offline
    z, model = lfo_pair(r, 0, 2.0)
    s = r.add_zm_source(z)
    r.commit()
    vals = []
    for c, rate in enumerate([2.0, 2.0, 5.5, 5.5, 0.3, 0.3]):
        r.set_zm_param(z, "rate", rate)
        r.offline_process(1000)
        vals += r.offline_values(s, 1000)
    params = {c * 1000: (lambda m, rate=rate: setattr(m.clock, "rate", rate))
              for c, rate in enumerate([2.0, 2.0, 5.5, 5.5, 0.3, 0.3])}
    assert vals == python_values(model, "out", 6000, params=params)
    assert max(abs(a - b) for a, b in zip(vals, vals[1:])) < 2 * math.pi * 5.5 / RATE * 1.01


def test_lfo_retrigger_at_the_notes_frame(offline):
    r = offline
    z, model = lfo_pair(r, 3, 0.7, 90, 0, retrigger=1)   # ramp: the restart is visible
    s = r.add_zm_source(z)
    m = r.add_midi_in()
    r.set_zm_midi(z, m)
    r.commit()
    events = {1000: [b"\x90\x40\x64"], 1300: [b"\x90\x43\x64"],     # legato: no restart
              2000: [b"\x80\x43\x00", b"\x80\x40\x00"], 2777: [b"\x90\x30\x10"], 5001: [b"\xb0\x7b\x00"],
              5002: [b"\x90\x31\x10"]}
    vals = run(r, [s], 12, 512, {f: [(m, d) for d in evs] for f, evs in events.items()})[s]
    assert vals == python_values(model, "out", 12 * 512, events)
    # the cycle starts again at the note's frame: the ramp at its phase (90 degrees: -0.5)
    assert vals[1000] == -0.5 and vals[2777] == -0.5 and vals[999] != -0.5


def test_random_parity_seeds_smoothing_retrigger(offline):
    r = offline
    pairs = []
    m = r.add_midi_in()
    for seed, rate, smooth, polarity, retrig in ((0, 13.0, 0.0, 0, 0), (1234, 3.3, 0.3, 1, 0),
                                                 (65535, 0.5, 1.0, 0, 1), (42, 40.0, 0.75, 0, 1)):
        z = r.add_zm("Random")
        for sym, v in (("seed", seed), ("rate", rate), ("smoothing", smooth), ("polarity", polarity),
                       ("retrigger", retrig)):
            r.set_zm_param(z, sym, v)
        r.set_zm_midi(z, m)
        model = zm.RandomModel()
        model.seed, model.clock.rate, model.smoothing = seed, rate, smooth
        model.bipolar, model.retrigger = polarity == 0, bool(retrig)
        pairs.append((r.add_zm_source(z), model))
    r.commit()
    events = {700: [b"\x90\x40\x64"], 3100: [b"\x80\x40\x00"], 3101: [b"\x90\x41\x64"]}
    vals = run(r, [s for s, _ in pairs], 30, 256, {f: [(m, d) for d in evs] for f, evs in events.items()})
    for s, model in pairs:
        assert vals[s] == python_values(model, "out", 30 * 256, events), s


def test_cc_parity(offline):
    r = offline
    m = r.add_midi_in()
    pairs = []
    for cc, chan in ((74, 0), (1, 3)):          # channel: 0 any, 3 = MIDI channel 3 (index 2)
        z = r.add_zm("CC")
        r.set_zm_param(z, "cc", cc)
        r.set_zm_param(z, "channel", chan)
        r.set_zm_midi(z, m)
        model = zm.CCModel()
        model.cc, model.chan = cc, None if chan == 0 else chan - 1
        pairs.append((r.add_zm_source(z), model))
    r.commit()
    events = {10: [b"\xb0\x4a\x40"], 600: [b"\xb5\x4a\x7f", b"\xb2\x01\x10"], 601: [b"\xb3\x01\x20"],
              900: [b"\xb2\x01\x7f"], 2000: [b"\xb1\x4a\x00"]}
    vals = run(r, [s for s, _ in pairs], 8, 512, {f: [(m, d) for d in evs] for f, evs in events.items()})
    for s, model in pairs:
        py = python_values(model, "out", 8 * 512, events)
        # before its first CC Python has no value (None); the renderer outputs 0 (and its bindings skip it)
        assert all((v == 0.0) if p is None else (v == p) for v, p in zip(vals[s], py)), s
        assert py[-1] is not None


@pytest.mark.parametrize("smooth", [0.0, 0.001, 0.02, 0.5])
def test_cc_smoothing_parity(offline, smooth):
    """The CC's smoothing (a one-pole lag from the last CC's time, closed form) frame by frame equal to
    Python's, also with the time constant changed mid-glide"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("CC")
    r.set_zm_param(z, "cc", 74)
    r.set_zm_param(z, "smooth_time", smooth)
    r.set_zm_midi(z, m)
    s = r.add_zm_source(z)
    r.commit()
    model = zm.CCModel()
    model.cc, model.smooth = 74, smooth
    rng = random.Random(int(smooth * 1000))
    events = {}
    for f in sorted(rng.sample(range(50, 20 * 512), 60)):
        events.setdefault(f, []).append(bytes([0xB0, 74, rng.randint(0, 127)]))
    vals = []
    for c in range(20):
        if c == 10:
            r.set_zm_param(z, "smooth_time", smooth * 3)
        f0 = c * 512
        for f, evs in events.items():
            if f0 <= f < f0 + 512:
                for d in evs:
                    r.offline_midi(m, f - f0, d)
        r.offline_process(512)
        vals += r.offline_values(s, 512)
    py = python_values(model, "out", 20 * 512, events,
                       params={10 * 512: lambda mm: setattr(mm, "smooth", smooth * 3)})
    assert all((v == 0.0) if p is None else (v == p) for v, p in zip(vals, py))
    first = min(events)
    assert vals[first] == py[first] is not None
    if smooth:
        # it glides: values between the CC steps
        assert len(set(vals[first:])) > 200
    else:
        assert len(set(vals[first:])) <= 61


def test_note_parity_through_the_mono_allocator(offline):
    """Random note streams (legato, returns to held notes, pressure, poly pressure, all notes off):
    gate, velocity, pitch (a range), aftertouch frame by frame"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("Note")
    r.set_zm_param(z, "pitch_low", 36)
    r.set_zm_param(z, "pitch_high", 84)
    r.set_zm_midi(z, m)
    outs = {o: r.add_zm_source(z, o) for o in zm.NOTE_OUTPUTS}
    r.commit()
    rng = random.Random(9)
    events = {}
    held = set()
    for f in sorted(rng.sample(range(1, 40 * 256), 400)):
        x = rng.random()
        if x < 0.4 or not held:
            note = rng.randint(20, 100)
            held.add(note)
            data = bytes([0x90, note, rng.randint(1, 127)])
        elif x < 0.75:
            note = rng.choice(sorted(held))
            held.discard(note)
            data = bytes([rng.choice([0x80, 0x90]), note, 0])
        elif x < 0.85:
            data = bytes([0xD0, rng.randint(0, 127)])
        elif x < 0.95:
            data = bytes([0xA0, rng.choice(sorted(held)), rng.randint(0, 127)])
        else:
            data = bytes([0xB0, rng.choice([120, 123]), 0])
            held.clear()
        events.setdefault(f, []).append(data)
    vals = run(r, list(outs.values()), 40, 256, {f: [(m, d) for d in evs] for f, evs in events.items()})
    for o, s in outs.items():
        model = zm.NoteModel()
        model.pitch_low, model.pitch_high = 36, 84
        py = python_values(model, o, 40 * 256, events)
        # (velocity and pitch have no value before the first note: None in Python, 0 here)
        assert all((v == 0.0) if p is None else (v == p) for v, p in zip(vals[s], py)), o
    assert 0.0 in vals[outs["gate"]] and 1.0 in vals[outs["gate"]]


# ---------------------------------------------------------------------------
# Sync: the transport
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("division", range(len(zm.DIVISIONS)))
def test_synced_lfo_follows_the_tempo_like_python(offline, division):
    """Transport without BBT (stopped, no master): synced LFOs run at zynseq's tempo from the
    renderer's position (Python's anchored position: equal within rounding)"""
    r = offline
    r.set_tempo(97.0, 1.25, 3)
    z, model = lfo_pair(r, 0, 1.0)
    r.set_zm_param(z, "sync", 1)
    r.set_zm_param(z, "division", division)
    model.clock.sync, model.clock.division = True, division
    model.clock.tempo = zm.Tempo(97.0 * 1.25, 3)
    s = r.add_zm_source(z)
    r.commit()
    vals = run(r, [s], 30, 512)[s]
    py = python_values(model, "out", 30 * 512)
    assert max(abs(a - b) for a, b in zip(vals, py)) < 1e-9


def transport_cycles(r, sources, cycles, n, bpm, start_tick=0.0, bpb=4, tpb=1920, state=1, bpm_at=None):
    """Run cycles with a rolling transport advancing as zynseq does (the BBT at each cycle's start;
    bpm_at: {cycle: new bpm}: as zynseq, its ticks run at the new tempo from the cycle before its BBT
    shows it)"""
    vals = {s: [] for s in sources}
    ticks = start_tick
    for c in range(cycles):
        if bpm_at and c in bpm_at:
            bpm = bpm_at[c]
        beats = ticks / tpb
        bar, beat_in = int(beats // bpb), beats - (beats // bpb) * bpb
        r.offline_transport(state, bar + 1, int(beat_in) + 1, (beat_in - int(beat_in)) * tpb, bpm, bpb, tpb)
        r.offline_process(n)
        for s in sources:
            vals[s] += r.offline_values(s, n)
        if state == 1:
            tick_bpm = bpm_at.get(c + 1, bpm) if bpm_at else bpm
            ticks += n * tick_bpm / 60.0 / RATE * tpb
    return vals


def test_two_synced_lfos_are_in_phase_and_aligned_to_the_transport(offline):
    r = offline
    r.set_tempo(120.0)
    z1, _ = lfo_pair(r, 3, 1.0)                 # ramp at 1/4: its value is the position within the beat
    r.set_zm_param(z1, "sync", 1)
    s1 = r.add_zm_source(z1)
    r.commit()
    # the first free runs before the second exists, stopped
    transport_cycles(r, [s1], 7, 256, 120.0, state=0)
    z2, _ = lfo_pair(r, 3, 1.0)
    r.set_zm_param(z2, "sync", 1)
    s2 = r.add_zm_source(z2)
    r.commit()
    # the transport starts at bar 1: both relocated to beat 0, in phase from the same frame on
    vals = transport_cycles(r, [s1, s2], 40, 256, 120.0, start_tick=0.0)
    assert vals[s1] == vals[s2]
    assert vals[s1][0] == -1.0                  # beat 0 at the start
    beats = np.arange(40 * 256) * 120.0 / 60.0 / RATE
    expected = 2.0 * (beats % 1.0) - 1.0
    assert np.max(np.abs(np.array(vals[s1]) - expected)) < 1e-6
    tp = r.transport()
    assert tp["rolling"] == 1 and tp["bbt"] == 1 and tp["relocations"] >= 1


def test_tempo_change_without_a_jump_and_stop_free_runs(offline):
    r = offline
    z, _ = lfo_pair(r, 0, 1.0)
    r.set_zm_param(z, "sync", 1)
    r.set_zm_param(z, "division", 13)           # 1/16: fast enough to see a jump
    s = r.add_zm_source(z)
    r.commit()
    vals = transport_cycles(r, [s], 110, 256, 120.0, bpm_at={20: 150.0, 40: 90.0})[s]
    step = 2 * math.pi * (150.0 / 60.0 / 0.25) / RATE   # the largest change per frame of the sine at 150 bpm
    assert max(abs(a - b) for a, b in zip(vals, vals[1:])) < step * 1.05
    # the lag behind the transport after a change (zynseq's ticks change tempo a cycle before its BBT
    # shows it) is absorbed by the rate within about 0.1 s: aligned again (0.37 s after the last change)
    assert abs(r.transport()["last_error"]) < 3e-4
    reloc = r.transport()["relocations"]
    # stopped: it runs on from its position at the last tempo (Python's, set_tempo), no jump
    r.set_tempo(90.0)
    before = vals[-1]
    more = transport_cycles(r, [s], 10, 256, 90.0, state=0)[s]
    assert abs(more[0] - before) < step and r.transport()["rolling"] == 0
    assert r.transport()["relocations"] == reloc


def test_a_reposition_while_rolling_is_no_restart(offline):
    """zynseq repositions the transport at each tempo change: one cycle in JackTransportStarting
    (state 2) with the position it passed, then rolling again. The synced LFO runs on through it (no
    relocation, no jump); a real start (stopped => rolling) relocates"""
    r = offline
    z, _ = lfo_pair(r, 3, 1.0)
    r.set_zm_param(z, "sync", 1)
    s = r.add_zm_source(z)
    r.commit()
    n, tpb = 256, 1920
    vals, ticks, bpm = [], 0.0, 120.0
    for c in range(40):
        state = 2 if c == 20 else 1
        if c == 20:
            bpm = 150.0
            reported = ticks - 0.6 * n * 120.0 / 60.0 / RATE * tpb      # stale: part of a cycle behind
        else:
            reported = ticks
        beats = reported / tpb
        r.offline_transport(state, int(beats // 4) + 1, int(beats % 4) + 1, (beats % 1.0) * tpb, bpm, 4, tpb)
        r.offline_process(n)
        vals += r.offline_values(s, n)
        ticks += n * bpm / 60.0 / RATE * tpb
    steps = np.diff(vals)
    steps = steps[steps > -1.0]                 # (the ramp's wraps at the beats)
    assert np.max(steps) < 2 * 150.0 / 60.0 / RATE * 1.01
    assert r.transport()["relocations"] == 1    # the start only


# ---------------------------------------------------------------------------
# MIDI at its frame, through a CV target
# ---------------------------------------------------------------------------

def test_the_gate_edge_is_at_the_notes_frame(offline):
    """MIDI note gate => a CV target (an envelope's gate input): 0 before the note's frame, 1 from it,
    0 from the note off's frame, in any chunk of the cycle"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("Note")
    r.set_zm_midi(z, m)
    gate = r.add_zm_source(z, "gate")
    t = r.add_cv_target(linear_map(0.0, 10.0), 0.0)
    r.add_binding(gate, t, 1.0)
    r.commit()
    for on, off in ((5, 300), (257, 511), (0, 1), (300, 900)):
        r.offline_midi(m, on, b"\x90\x3c\x64")
        if off < 1024:
            r.offline_midi(m, off, b"\x80\x3c\x00")
        r.offline_process(1024)
        y = out(r, t, 1024)
        assert np.all(y[:on] == 0.0) and np.all(y[on:off] == 10.0) and np.all(y[off:] == 0.0), (on, off)


def test_set_binding_waits_for_the_first_cc(offline):
    """A MIDI CC "set" binding leaves the target at its base until the first CC (the tick skips a
    source without a value), then follows it from the CC's frame"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("CC")
    r.set_zm_param(z, "cc", 74)
    r.set_zm_midi(z, m)
    s = r.add_zm_source(z)
    t = r.add_cv_target(linear_map(0.0, 1.0), 0.3)
    r.add_binding(s, t, 1.0, mode="set")
    r.commit()
    r.offline_process(512)
    assert np.all(out(r, t, 512) == np.float32(0.3))
    r.offline_midi(m, 100, b"\xb0\x4a\x7f")
    r.offline_process(512)
    y = out(r, t, 512)
    assert np.all(y[:100] == np.float32(0.3)) and np.all(y[100:] == np.float32(1.0))


# ---------------------------------------------------------------------------
# Cascades
# ---------------------------------------------------------------------------

def rate_map():
    m = zynmod.Map()
    m.vmin, m.vmax, m.vmid, m.kind = zm.RATE_MIN, zm.RATE_MAX, (zm.RATE_MIN + zm.RATE_MAX) / 2, zynmod.MAP_LOG
    return m


def test_cascade_in_dependency_order_same_frame(offline):
    """LFO A (made first) has its rate modulated by LFO B (made later): the renderer runs B first and
    A's rate at each frame is the binding's value of B's output at that frame (Python's model fed
    with that rate per frame gives the same values)"""
    r = offline
    r.set_monitor_interval(1)
    za, model_a = lfo_pair(r, 0, 2.0)
    zb, model_b = lfo_pair(r, 1, 0.8, polarity=1)     # unipolar: its normalisation is the identity
    sa, sb = r.add_zm_source(za), r.add_zm_source(zb)
    rmap = rate_map()
    t = r.add_zm_target(za, "rate", rmap, 2.0)
    b = r.add_binding(sb, t, 0.4, "linear", "modulate")
    assert min(t, b) >= 0
    r.commit()
    vals = run(r, [sa, sb], 24, 512)
    rng = zynmod.make_range(0.0, 1.0)
    rates = [zynmod.evaluate(r.lib, rmap, 2.0, [(v, rng, 0.4, "linear", "modulate", 0.0, 1.0)]) for v in vals[sb]]
    params = {f: (lambda m, rate=rate: setattr(m.clock, "rate", max(zm.RATE_MIN, rate))) for f, rate in enumerate(rates)}
    assert vals[sb] == python_values(model_b, "out", 24 * 512)
    assert vals[sa] == python_values(model_a, "out", 24 * 512, params=params)
    # the monitor has the parameter target's effective value
    mon = r.monitor_targets()
    assert mon[t].active and abs(mon[t].value - rates[-1]) < 1e-12


def test_a_circle_is_left_out(offline):
    """A circle between modulators (refused by the manager) doesn't break the renderer: the
    modulators run in slot order and the binding against that order is left out"""
    r = offline
    r.set_monitor_interval(1)
    za, _ = lfo_pair(r, 0, 2.0)
    zb, _ = lfo_pair(r, 0, 3.0)
    sa, sb = r.add_zm_source(za), r.add_zm_source(zb)
    ta = r.add_zm_target(za, "rate", rate_map(), 2.0)
    tb = r.add_zm_target(zb, "rate", rate_map(), 3.0)
    r.add_binding(sb, ta, 0.5)
    r.add_binding(sa, tb, 0.5)
    self_t = r.add_zm_target(za, "phase", linear_map(0, 359, True), 0)
    r.add_binding(sa, self_t, 0.5)          # onto itself: left out
    r.commit()
    run(r, [sa, sb], 4, 512)
    mon = r.monitor_targets()
    assert mon[ta].value == 2.0 and mon[self_t].value == 0      # unmodulated: their bases
    assert mon[tb].value != 3.0                                  # B reads A (A runs first)


def test_zm_sources_in_the_monitor_and_removal(offline):
    r = offline
    z, _ = lfo_pair(r, 0, 5.0)
    s = r.add_zm_source(z)
    r.commit()
    for _ in range(4):
        r.offline_process(4096)         # 0.34 s: more than a cycle
    mon = r.monitor_sources(reset=True)
    assert mon[s].active and -1.0 <= mon[s].vmin < 0 < mon[s].vmax <= 1.0
    assert r.source_port(s) is None
    assert r.remove_zm(z) == 0
    assert r.commit() == 1
    r.offline_process(64)
    r.gc()
    assert s not in r.monitor_sources()
    assert r.add_zm_source(z, "out") < 0                      # the modulator is gone
