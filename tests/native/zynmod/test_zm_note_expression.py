"""The MIDI note's incoming expression outputs (docs/zynmod.md "MIDI note: the incoming expression"):
bend, timbre (CC74) and pressure, offline against the Python model (zyngine/zynmod_modulators.py
NoteModel, ExpanderInput) frame by frame: mono through the chain's MIDI (channel-wide), per voice
through the MPE expander with a plain input (each voice its channel's) and an MPE input (each voice its
member channel's, the master's added, an RPN 0 changing a member's bend range); the reductions for mono
targets (pressure max, timbre mean at rest without notes)."""

import random

import numpy as np
import pytest

from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_mpe import N, compare_voices, expander, python_voices, run as xrun
from tests.native.zynmod.test_zm import python_values, run
from zyngine import zynmod_modulators as zm

pytestmark = [pytest.mark.native]

EXPR = ("bend", "timbre", "pressure")


def bend(chan, value):
    return bytes([0xE0 | chan, value & 0x7F, value >> 7])


def expression_stream(rng, frames, chans, n=300, master=None):
    """Notes on chans with their bend, CC74, channel pressure (and now and then a reset of all
    controllers); master: an MPE master channel's expression too"""
    ev = {}
    held = {c: set() for c in chans}
    for f in sorted(rng.sample(range(1, frames), n)):
        c = rng.choice(chans)
        x = rng.random()
        if x < 0.25 or not held[c]:
            note = rng.randint(30, 90)
            held[c].add(note)
            data = bytes([0x90 | c, note, rng.randint(1, 127)])
        elif x < 0.45:
            note = rng.choice(sorted(held[c]))
            held[c].discard(note)
            data = bytes([0x80 | c, note, rng.randint(0, 127)])
        elif x < 0.6:
            data = bend(c, rng.randint(0, 16383))
        elif x < 0.72:
            data = bytes([0xB0 | c, 74, rng.randint(0, 127)])
        elif x < 0.84:
            data = bytes([0xD0 | c, rng.randint(0, 127)])
        elif x < 0.86:
            data = bytes([0xB0 | c, 121, 0])
        elif master is not None and x < 0.95:
            data = rng.choice([bend(master, rng.randint(0, 16383)), bytes([0xD0 | master, rng.randint(0, 127)]),
                               bytes([0xB0 | master, 74, rng.randint(0, 127)])])
        else:
            data = bytes([0xA0 | c, rng.randint(30, 90), rng.randint(0, 127)])
        ev.setdefault(f, []).append(data)
    return ev


def test_mono_expression_parity(offline):
    """Channel-wide: the chain's bend (+-1: its range), CC74 and channel pressure, reset by CC 121; poly
    pressure is aftertouch's only"""
    r = offline
    m = r.add_midi_in()
    z = r.add_zm("Note")
    r.set_zm_midi(z, m)
    outs = {o: r.add_zm_source(z, o) for o in zm.NOTE_OUTPUTS}
    r.commit()
    events = expression_stream(random.Random(3), 40 * 256, (0,))
    vals = run(r, list(outs.values()), 40, 256, {f: [(m, d) for d in evs] for f, evs in events.items()})
    for o, s in outs.items():
        py = python_values(zm.NoteModel(), o, 40 * 256, events)
        assert all((v == 0.0) if p is None else (v == p) for v, p in zip(vals[s], py)), o
    # (rest before the first event, then moving)
    assert vals[outs["timbre"]][0] == 64 / 127 and len(set(vals[outs["bend"]])) > 10
    assert min(vals[outs["bend"]]) < -0.5 and max(vals[outs["bend"]]) > 0.5


def per_voice(r, voices, **params):
    x = expander(r, voices=voices, **params)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    srcs = {o: r.add_zm_source(z, o) for o in zm.NOTE_OUTPUTS}
    for s in srcs.values():
        assert r.offline_capture_voices(s) == 0
    r.commit()
    return x, srcs


def compare_all(vals, srcs, py, voices):
    for o, s in srcs.items():
        cv = [list(vv) for vv in vals[s]]
        for v in range(voices):
            for f in range(len(cv[v])):
                if py[o][v][f] is None:
                    cv[v][f] = float("nan")
        assert compare_voices(cv, py[o]) > 0, o


def test_per_voice_plain_input_parity(offline):
    """A plain input on three channels: each voice its notes' channel's bend (range 2), CC74, pressure"""
    r = offline
    x, srcs = per_voice(r, 4)
    cycles = 24
    events = expression_stream(random.Random(5), cycles * N, (0, 1, 2))
    _, vals = xrun(r, x, cycles, events=events, sources=list(srcs.values()))
    py = python_voices(lambda a: zm.NoteModel(a), 4, cycles * N, events)
    compare_all(vals, srcs, py, 4)
    # the voices differ (their channels)
    seqs = {tuple(round(v, 6) for v in vv if v == v)[:400] for vv in vals[srcs["bend"]]}
    assert len(seqs) > 1


def test_per_voice_mpe_input_parity(offline):
    """MPE input (lower zone, set): members 1..5 (range 48; set to 24 by an RPN 0 on member 3: every member's, MPE
    1.0 §2.4), the master's bend (range 2), pressure and CC74 added to every voice"""
    r = offline
    x, srcs = per_voice(r, 4, input="mpe")
    cycles = 24
    rng = random.Random(8)
    events = expression_stream(rng, cycles * N, (1, 2, 3, 4, 5), master=0)
    events.setdefault(0, []).extend([b"\xb3\x65\x00", b"\xb3\x64\x00", b"\xb3\x06\x18", b"\xb3\x26\x00"])
    _, vals = xrun(r, x, cycles, events=events, sources=list(srcs.values()))
    assert r.expander_info(x)["input_mpe"] == 1
    py = python_voices(lambda a: zm.NoteModel(a), 4, cycles * N, events, mpe=True)
    compare_all(vals, srcs, py, 4)


def test_member_and_master_add(offline):
    """A member's bend +12 of 48 semitones and the master's +1 of 2: (12 + 1) / 48; pressure member 0.5
    + master 0.25; timbre member 100 + master's deviation (80 - 64)"""
    r = offline
    x, srcs = per_voice(r, 2, input="mpe")
    events = {10: [bend(1, 8192 + 2048), b"\xd1\x40", b"\xb1\x4a\x64", b"\x91\x3c\x64"],
              20: [bend(0, 8192 + 4096), b"\xd0\x20", b"\xb0\x4a\x50"]}
    _, vals = xrun(r, x, 1, events=events, sources=list(srcs.values()), voices=2)
    v = vals[srcs["bend"]][0][30]
    assert v == pytest.approx((2048 / 8192 * 48 + 4096 / 8192 * 2) / 48)
    assert vals[srcs["pressure"]][0][30] == pytest.approx(64 / 127 + 32 / 127)
    assert vals[srcs["timbre"]][0][30] == pytest.approx(100 / 127 + (80 - 64) / 127)
    assert vals[srcs["bend"]][0][15] == pytest.approx(2048 / 8192)


def test_reductions_of_the_expression(offline):
    """pressure max and timbre mean over the open gates; no gate open: pressure 0, timbre at rest"""
    r = offline
    x = expander(r, voices=3)
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    pr = r.add_zm_source(z, "pressure")
    tb = r.add_zm_source(z, "timbre")
    tp, tt = (r.add_cv_target(linear_map(0.0, 1.0), 0.0) for _ in range(2))
    bp = r.add_binding(pr, tp, 1.0, mode="set")
    bt = r.add_binding(tb, tt, 1.0, mode="set")
    assert r.set_binding_reduce(bp, "max") == 0 and r.set_binding_reduce(bt, "mean") == 0
    r.commit()
    events = {10: [b"\x90\x3c\x7f", b"\xd0\x20", b"\xb0\x4a\x20"], 20: [b"\x91\x3e\x40", b"\xd1\x60", b"\xb1\x4a\x60"],
              300: [b"\x80\x3c\x00", b"\x81\x3e\x00"]}
    xrun(r, x, 1, events=events)
    buf = lambda t: np.ctypeslib.as_array(r.lib.zynmod_offline_target_buffer(t), shape=(N,)).copy()
    yp, yt = buf(tp), buf(tt)
    assert yp[5] == 0.0 and yt[5] == pytest.approx(64 / 127)
    assert yp[40] == pytest.approx(0x60 / 127) and yt[40] == pytest.approx((0x20 + 0x60) / 2 / 127)
    assert yp[310] == 0.0 and yt[310] == pytest.approx(64 / 127)
