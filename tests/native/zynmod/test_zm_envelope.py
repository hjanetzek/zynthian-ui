"""zynmod's ZM Envelope (docs/zynmod.md "The ZM Envelope"), offline (no JACK): the C maths against
the Python reference (zyngine/zynmod_modulators.py EnvModel) frame by frame, exactly equal: the
stage shape, all modes (AHDSR, AD one-shot, AR), curves, retrigger modes (from current, reset,
legato), velocity and key tracking, zero times, a cascade onto its times; mono through the mono
allocator (the chain's notes: the attack starts at the note's frame), per voice in an MPE expander
(each voice its own envelope, steals restart it, a released voice rendered until its envelope is
idle: the tail follows the envelope)."""

import random

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_mpe import N, chord_events, compare_voices, expander, python_voices
from tests.native.zynmod.test_mpe import run as run_x
from tests.native.zynmod.test_zm import RATE, out, python_values, run
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

# (controller symbol, model attribute)
PARAMS = ("mode", "attack", "hold", "decay", "sustain", "release", "attack_curve", "decay_curve",
          "release_curve", "vel_amount", "key_track", "key_center", "retrigger")
SHORT = dict(attack=0.004, hold=0.001, decay=0.006, sustain=0.6, release=0.008, attack_curve=0.0,
             decay_curve=0.5, release_curve=0.5, vel_amount=0.5, key_track=0.0, key_center=60)


def env_pair(r, polarity=1, **params):
    """A C Envelope and its Python model with the same parameters (the model's attributes are the
    engine's conversions of the controllers)"""
    z = r.add_zm("Envelope")
    assert z >= 0
    model = zm.EnvModel()
    p = dict(SHORT)
    p.update(params)
    for sym, v in p.items():
        r.set_zm_param(z, sym, v)
        setattr(model, sym, v)
    r.set_zm_param(z, "polarity", polarity)
    model.bipolar = polarity == 0
    return z, model


def note_stream(rng, frames, n=120, notes=range(36, 96), legato=True):
    """Random notes, legato overlaps, all notes off: {frame: [bytes]}"""
    events = {}
    held = set()
    for f in sorted(rng.sample(range(1, frames), n)):
        x = rng.random()
        if x < 0.45 or not held:
            if not legato and held:
                for k in sorted(held):
                    events.setdefault(f, []).append(bytes([0x80, k, 0]))
                held.clear()
            k = rng.choice(list(notes))
            held.add(k)
            data = bytes([0x90, k, rng.randint(1, 127)])
        elif x < 0.93:
            k = rng.choice(sorted(held))
            held.discard(k)
            data = bytes([rng.choice([0x80, 0x90]), k, 0])
        else:
            data = bytes([0xB0, 123, 0])
            held.clear()
        events.setdefault(f, []).append(data)
    return events


def py_env_values(model, frames, events, f0=0):
    """The model's values at the renderer's frames f0.. (its clock goes on between runs on one
    renderer): notes as the ZM engine passes them"""
    vals = []
    for f in range(frames):
        t = (f0 + f) / RATE
        for data in events.get(f, ()):
            status, d1, d2 = data[0], data[1], data[2] if len(data) > 2 else 0
            if status >> 4 == 0x9 and d2 > 0:
                model.note_on(d1, d2, t)
            elif status >> 4 in (0x8, 0x9):
                model.note_off(d1, t, rvel=d2 if status >> 4 == 0x8 else 64)
            elif status >> 4 == 0xB and d1 in (120, 123):
                model.all_off(t)
        vals.append(model.value("out", t, 0))
    return vals


def mono_parity(r, model, z, events, cycles=40, n=256):
    """Run the C envelope (MIDI from a renderer input) and compare it with Python's frame by frame"""
    f0 = getattr(r, "_env_frames", 0)
    m = r.add_midi_in()
    r.set_zm_midi(z, m)
    s = r.add_zm_source(z)
    r.commit()
    vals = run(r, [s], cycles, n, {f: [(m, d) for d in evs] for f, evs in events.items()})[s]
    r._env_frames = f0 + cycles * n
    py = py_env_values(model, cycles * n, events, f0) if f0 else python_values(model, "out", cycles * n, events)
    assert vals == py
    return vals


# ---------------------------------------------------------------------------
# The shape, parity
# ---------------------------------------------------------------------------

def test_stage_shape_equal(zmlib):
    for c in (-1.0, -0.73, -0.5, -0.01, 0.0, 0.01, 0.25, 0.5, 1.0):
        ys = []
        for k in range(1001):
            x = k / 1000.0
            y = zmlib.zynmod_env_shape(x, c)
            assert y == zm.env_shape(x, c), (c, x)
            ys.append(y)
        assert ys[0] == pytest.approx(0.0, abs=1e-15) and ys[-1] == pytest.approx(1.0, abs=1e-15)
        assert all(b >= a for a, b in zip(ys, ys[1:]))         # monotonic
        if c > 0:
            assert ys[100] > 0.1                                # fast start
        elif c < 0:
            assert ys[100] < 0.1                                # slow start


@pytest.mark.parametrize("mode", range(len(zm.ENV_MODES)))
@pytest.mark.parametrize("retrigger", range(len(zm.ENV_RETRIGGERS)))
def test_mono_parity_modes_and_retriggers(offline, mode, retrigger):
    r = offline
    rng = random.Random(mode * 7 + retrigger)
    z, model = env_pair(r, mode=mode, retrigger=retrigger, attack_curve=0.7, decay_curve=-0.4,
                        release_curve=0.3, key_track=0.5, key_center=55)
    vals = mono_parity(r, model, z, note_stream(rng, 40 * 256))
    assert max(vals) > 0.5 and min(vals) == 0.0


@pytest.mark.parametrize("curves", [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0), (-1.0, -1.0, -1.0), (0.2, -0.9, 0.6)])
def test_mono_parity_curves_bipolar_velocity(offline, curves):
    r = offline
    rng = random.Random(int(sum(curves) * 100))
    z, model = env_pair(r, polarity=0, attack_curve=curves[0], decay_curve=curves[1], release_curve=curves[2],
                        vel_amount=1.0, key_track=-0.7)
    vals = mono_parity(r, model, z, note_stream(rng, 40 * 256))
    assert min(vals) == -1.0


def test_mono_parity_zero_times(offline):
    rng = random.Random(4)
    z, model = env_pair(offline, attack=0.0, hold=0.0, decay=0.0, release=0.0, sustain=0.3)
    mono_parity(offline, model, z, note_stream(rng, 20 * 256))


def test_mono_parity_long_times(offline):
    z, model = env_pair(offline, attack=1.5, hold=0.0, decay=12.0, release=30.0)
    mono_parity(offline, model, z, {100: [b"\x90\x40\x7f"], 5000: [b"\x80\x40\x00"]}, 20, 512)


def test_parameter_changes_and_a_cascade_on_the_attack(offline):
    """Parameters set between cycles and the attack time modulated by an LFO per sample (the
    dynamic path) equal Python's model fed the same values"""
    r = offline
    z, model = env_pair(r, attack=0.05, decay=0.05, release=0.05)
    lz = r.add_zm("LFO")
    r.set_zm_param(lz, "rate", 7.0)
    r.set_zm_param(lz, "polarity", 1)
    lfo = zm.LFOModel()
    lfo.clock.rate, lfo.bipolar = 7.0, False
    ls = r.add_zm_source(lz)
    tmap = linear_map(0.0, 0.2)
    t = r.add_zm_target(z, "attack", tmap, 0.05)
    b = r.add_binding(ls, t, 0.5)
    assert min(t, b) >= 0
    m = r.add_midi_in()
    r.set_zm_midi(z, m)
    s = r.add_zm_source(z)
    r.commit()
    events = {f: [b"\x90\x3c\x64"] for f in (10, 3000, 7000, 9100)}
    events.update({f: [b"\x80\x3c\x00"] for f in (2500, 6000, 9000)})
    vals = run(r, [s, ls], 24, 512, {f: [(m, d) for d in evs] for f, evs in events.items()})
    rng = zynmod.make_range(0.0, 1.0)
    attacks = [zynmod.evaluate(r.lib, tmap, 0.05, [(v, rng, 0.5, "linear", "modulate", 0.0, 1.0)]) for v in vals[ls]]
    params = {f: (lambda mm, a=a: setattr(mm, "attack", max(0.0, a))) for f, a in enumerate(attacks)}
    assert vals[ls] == python_values(lfo, "out", 24 * 512)
    assert vals[s] == python_values(model, "out", 24 * 512, events, params=params)


# ---------------------------------------------------------------------------
# Behaviour (mono)
# ---------------------------------------------------------------------------

def single(r, events, cycles=8, n=512, **params):
    z, model = env_pair(r, **params)
    vals = mono_parity(r, model, z, events, cycles, n)
    return np.array(vals)


def test_the_attack_starts_at_the_notes_frame_into_a_cv_target(offline):
    """Reset retrigger: 0 up to the note's frame, the attack's first value (0) at it, rising after;
    through a CV target the same frames, in any chunk of the cycle"""
    r = offline
    m = r.add_midi_in()
    z, _ = env_pair(r, retrigger=zm.ENV_RESET, attack=0.01)
    r.set_zm_midi(z, m)
    s = r.add_zm_source(z)
    t = r.add_cv_target(linear_map(0.0, 10.0), 0.0)
    r.add_binding(s, t, 1.0)
    r.commit()
    for on in (5, 257, 0, 700, 1023):
        r.offline_midi(m, on, b"\x90\x3c\x7f")
        r.offline_process(1024)
        y = out(r, t, 1024)
        assert np.all(y[:on] == 0.0) and y[on] == 0.0, on
        if on < 1023:
            assert y[on + 1] > 0.0 and np.all(np.diff(y[on:on + 400]) > 0), on     # the attack: 480 frames
        r.offline_midi(m, 0, b"\xb0\x7b\x00")
        r.offline_process(4096)          # the release (8 ms) ends


def test_zero_attack_is_the_peak_at_the_notes_frame(offline):
    y = single(offline, {300: [b"\x90\x3c\x7f"]}, attack=0.0, hold=0.0, vel_amount=0.0)
    assert np.all(y[:300] == 0.0) and y[300] == 1.0


def test_velocity_scales_the_peak_and_sustain(offline):
    # vel 64 with amount 0.5: peak 1 - 0.5 + 0.5 * 64/127; AR holds it, AHDSR sustains 0.6 of it
    peak = 1.0 - 0.5 + 0.5 * 64 / 127.0
    y = single(offline, {10: [b"\x90\x3c\x40"]}, mode=zm.ENV_AR)
    assert y[-1] == peak and y.max() == peak
    y = single(offline, {10: [b"\x90\x3c\x40"]})
    assert y[-1] == pytest.approx(0.6 * peak, abs=1e-15)


def test_key_tracking_halves_the_times_an_octave_up(offline):
    a = 0.01 * RATE                     # 480 frames at C4
    y60 = single(offline, {0: [b"\x90\x3c\x7f"]}, key_track=1.0, attack=0.01, hold=0.0)
    y72 = single(offline, {0: [b"\x90\x48\x7f"]}, key_track=1.0, attack=0.01, hold=0.0)
    assert int(np.argmax(y60)) == pytest.approx(a, abs=1) and int(np.argmax(y72)) == pytest.approx(a / 2, abs=1)


def test_retrigger_from_current_has_no_jump_reset_starts_at_zero_legato_goes_on(offline):
    ev = {10: [b"\x90\x3c\x7f"], 1000: [b"\x90\x40\x7f"]}      # the second note legato (the first held)
    y = single(offline, ev, attack=0.05, retrigger=zm.ENV_FROM_CURRENT)
    assert abs(y[1000] - y[999]) < 1e-3 and y[1000] > 0.3
    y = single(offline, ev, attack=0.05, retrigger=zm.ENV_RESET)
    assert y[1000] == 0.0 and y[999] > 0.3
    yl = single(offline, ev, attack=0.05, retrigger=zm.ENV_LEGATO)
    y1 = single(offline, {10: [b"\x90\x3c\x7f"]}, attack=0.05, retrigger=zm.ENV_LEGATO)
    assert np.allclose(yl, y1, rtol=0, atol=1e-9)      # a legato note doesn't restart it (other frame times)
    # legato mode after a release: the next note starts from the current level
    ev = {10: [b"\x90\x3c\x7f"], 2000: [b"\x80\x3c\x00"], 2100: [b"\x90\x40\x7f"]}
    y = single(offline, ev, attack=0.05, release=0.1, retrigger=zm.ENV_LEGATO)
    assert y[2100] == y[2099] or abs(y[2100] - y[2099]) < 1e-3
    assert y[2400] > y[2099]


def test_release_in_fixed_time_from_the_current_level(offline):
    """A note released during the attack and one released at sustain both reach 0 after the release
    time"""
    rel = 0.01 * RATE
    for off in (50, 2000):
        y = single(offline, {10: [b"\x90\x3c\x7f"]} | {off: [b"\x80\x3c\x00"]}, attack=0.004, release=0.01)
        end = off + rel
        assert y[int(end) - 2] > 0.0 and np.all(y[int(end) + 1:] == 0.0), off


def test_ad_one_shot_ignores_the_note_off(offline):
    y = single(offline, {10: [b"\x90\x3c\x7f"], 30: [b"\x80\x3c\x00"]}, mode=zm.ENV_AD)
    peak_at = 10 + int(0.004 * RATE)
    assert y[peak_at] == pytest.approx(1.0 - 0.5 + 0.5, abs=1e-12)
    end = 10 + (0.004 + 0.001 + 0.006) * RATE
    assert y[int(end) - 2] > 0.0 and np.all(y[int(end) + 1:] == 0.0)


# ---------------------------------------------------------------------------
# Per voice (an MPE expander's)
# ---------------------------------------------------------------------------

def env_voices(r, x, **params):
    z, _ = env_pair(r, **params)
    r.set_zm_expander(z, x)
    s = r.add_zm_source(z)
    assert r.offline_capture_voices(s) == 0
    return z, s


def make_env(**params):
    def make(alloc):
        m = zm.EnvModel(alloc)
        p = dict(SHORT)
        p.update(params)
        for k, v in p.items():
            setattr(m, k, v)
        return m
    return make


@pytest.mark.parametrize("retrigger", range(len(zm.ENV_RETRIGGERS)))
@pytest.mark.parametrize("legato", [False, True])
def test_per_voice_parity(offline, retrigger, legato):
    r = offline
    x = expander(r, voices=4, legato=1 if legato else 0, release_ms=0)
    params = dict(retrigger=retrigger, attack=0.003, decay=0.004, release=0.006, attack_curve=-0.5, key_track=0.3)
    z, s = env_voices(r, x, **params)
    r.commit()
    rng = random.Random(retrigger * 2 + legato)
    cycles = 24
    events = chord_events(rng, cycles * N, chans=(0, 1))
    _, vals = run_x(r, x, cycles, events=events, sources=[s])
    # (a voice whose envelope still releases isn't free: python_voices ends it as the expander does)
    py = python_voices(make_env(**params), 4, cycles * N, events, legato=legato,
                       busy=lambda m, v, t: m.busy(t, v))
    assert compare_voices(vals[s], py["out"]) > cycles * N


def test_each_voice_its_own_envelope_and_a_steal_restarts_it(offline):
    r = offline
    x = expander(r, voices=2, release_ms=0)
    z, s = env_voices(r, x, attack=0.002, release=0.05, vel_amount=0.0)
    r.commit()
    a = int(0.002 * RATE)
    events = {10: [b"\x90\x3c\x7f"], 500: [b"\x90\x40\x7f"], 1000: [b"\x90\x43\x7f"]}   # the third steals voice 0
    _, vals = run_x(r, x, 4, events=events, sources=[s], voices=2)
    v0, v1 = np.array(vals[s][0]), np.array(vals[s][1])
    assert v0[10 + a] == pytest.approx(1.0) and not v1[499] > 0.0 and v1[500 + a] == pytest.approx(1.0)
    # the steal: at 1000 the old note's release and the new attack from its level (from current)
    assert v0[999] == pytest.approx(0.6) and v0[1000] == pytest.approx(0.6) and v0[1000 + a] == pytest.approx(1.0)
    assert v0[1000 + a // 2] == pytest.approx(0.8, abs=0.01)


def test_a_released_voice_is_rendered_until_its_envelope_is_idle(offline):
    """tail 10 ms, release 200 ms: the voice's MPE pressure (bound to its envelope) is updated for the
    whole release and ends at 0, then no more traffic; with a release shorter than the tail the tail
    holds as before"""
    r = offline
    x = expander(r, voices=2, step=64, release_ms=10)
    z, s = env_voices(r, x, attack=0.001, decay=0.001, sustain=1.0, release=0.2, release_curve=0.0,
                      vel_amount=0.0)
    t = r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear_map(0.0, 1.0), 0.0)
    r.add_binding(s, t, 1.0, mode="set")
    r.commit()
    out_ev, vals = run_x(r, x, 40, events={10: [b"\x90\x3c\x64"], 2000: [b"\x80\x3c\x00"]}, sources=[s], voices=2)
    press = [(f, d[1]) for f, d in out_ev if d[0] == 0xD1]
    rel_end = 2000 + int(0.2 * RATE)
    assert max(f for f, _ in press) >= rel_end - 64 and max(f for f, _ in press) < rel_end + 3 * N
    assert press[-1][1] == 0
    assert any(f > 2000 + 480 + 64 for f, _ in press)       # past the 10 ms tail
    v0 = np.nan_to_num(np.array(vals[s][0]))
    assert np.all(v0[rel_end + 2 * N:] == 0.0)


def test_a_release_shorter_than_the_tail_ends_its_changes(offline):
    r = offline
    x = expander(r, voices=2, step=64, release_ms=100)
    z, s = env_voices(r, x, attack=0.001, sustain=1.0, release=0.005, vel_amount=0.0)
    t = r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear_map(0.0, 1.0), 0.0)
    r.add_binding(s, t, 1.0, mode="set")
    r.commit()
    out_ev, _ = run_x(r, x, 30, events={10: [b"\x90\x3c\x64"], 2000: [b"\x80\x3c\x00"]}, sources=[s], voices=2)
    press = [(f, d[1]) for f, d in out_ev if d[0] == 0xD1]
    # the release is over after 5 ms: the value 0 is sent then, and nothing changes in the rest of the tail
    assert press[-1][1] == 0 and press[-1][0] < 2000 + int(0.005 * RATE) + 64
