"""The MIDI note's new outputs (key tracking, release velocity, note age, per-note random) and the
ZM Slew (docs/modulation.md "ZM modulators"): the Python models (the fallback, the parity
reference), the engine (controllers, sources, names, the Python MIDI path with release velocities),
the manager (the Slew rendered without MIDI; per voice only when its input is a per-voice source;
cascades into its input), replacing a modulator keeps the new outputs' bindings, Add Modulator's
categories."""

import math
import time

import pytest

from zyngine import zynmod_modulators as zm
from tests.unit.test_modulation import mod
from tests.unit.test_modulation_renderer_ring import ctl
from tests.unit.test_modulation_renderer_zm import world, graph, manager  # noqa: F401 (fixtures)
from tests.unit.test_mpe_expander import MPERenderer, chains, setup_poly  # noqa: F401 (fixtures)
from tests.unit.test_zm_modulators import mod_chain, zm_proc


# ---------------------------------------------------------------------------
# The models
# ---------------------------------------------------------------------------

def test_note_key_tracking_release_velocity_age_random():
    m = zm.NoteModel()
    m.key_center, m.key_span, m.age_time, m.seed = 60, 12.0, 2.0, 11
    assert all(m.value(o, 0.0) is None for o in ("velocity", "pitch", "keytrack", "release_vel", "age", "random"))
    m.note_on(66, 100, 1.0)
    assert m.value("keytrack", 1.0) == 0.5 and m.is_bipolar("keytrack")
    assert m.value("age", 1.0) == 0.0 and m.value("age", 2.0) == 0.5 and m.value("age", 9.0) == 1.0
    r1 = m.value("random", 1.0)
    assert r1 == zm.hash_unit(zm.voice_seed(11, 0), 1) and 0.0 <= r1 < 1.0 and not m.is_bipolar("random")
    m.note_off(66, 3.0, rvel=30)
    assert m.value("release_vel", 3.0) == 30 / 127 and m.value("keytrack", 3.0) == 0.5     # held
    m.note_on(90, 100, 4.0)
    assert m.value("keytrack", 4.0) == 1.0                    # clamped
    assert m.value("release_vel", 4.0) == 30 / 127            # held until the next release
    assert m.value("random", 4.0) != r1 and m.value("age", 4.0) == 0.0
    m.note_on(30, 100, 4.5)                                    # legato: a new note all the same
    assert m.value("keytrack", 4.5) == -1.0 and m.value("age", 4.5) == 0.0
    m.bipolar = True
    assert m.value("random", 4.5) == zm.hash_unit(zm.voice_seed(11, 0), 3) * 2.0 - 1.0
    m.age_time = 0.0
    assert m.value("age", 4.5) == 1.0
    m.note_off(30, 5.0)                                        # (a return to 90: no release)
    m.note_off(90, 5.1)
    assert m.value("release_vel", 5.1) == zm.RELEASE_VEL / 127
    with pytest.raises(ValueError):
        m.value("nope", 0.0)


def test_poly_release_velocity_and_per_voice_random():
    m = zm.NoteModel(zm.PolyAllocator(3))
    m.seed = 5
    m.note_on(60, 100, 0.0)
    m.note_on(64, 100, 0.0)
    m.note_off(64, 1.0, rvel=12)
    assert m.value("release_vel", 1.0, 1) == 12 / 127 and m.value("release_vel", 1.0, 0) is None
    assert m.value("random", 1.0, 0) != m.value("random", 1.0, 1)
    m.sustain(True, 1.5)
    m.note_off(60, 2.0, rvel=99)                               # keyup: the key's release velocity
    assert m.value("release_vel", 2.0, 0) == 99 / 127 and m.value("gate", 2.0, 0) == 1.0


@pytest.mark.parametrize("mode", [zm.SLEW_LINEAR, zm.SLEW_EXP])
def test_slew_rise_fall_and_continuity(mode):
    s = zm.SlewModel()
    s.mode, s.rise, s.fall = mode, 1.0, 0.5
    s.set_input(0.0, 0.0)
    assert s.value("out", 5.0) == 0.0                          # the first input at once
    s.set_input(1.0, 10.0)
    if mode == zm.SLEW_LINEAR:
        assert s.value("out", 10.5) == 0.5 and s.value("out", 11.5) == 1.0
    else:
        assert s.value("out", 11.0) == pytest.approx(1 - math.exp(-1))
    mid = s.value("out", 10.25)
    s.set_input(-1.0, 10.25)                                   # falls from where it was
    assert s.value("out", 10.25) == pytest.approx(mid, abs=1e-15)
    if mode == zm.SLEW_LINEAR:
        assert s.value("out", 10.5) == pytest.approx(mid - 0.5)
    s.bipolar = False
    assert s.value("out", 30.0) == 0.0                         # unipolar: clamped
    s.set_input(5.0, 31.0)                                     # the input is clamped to -1..1
    assert s.value("out", 100.0) == 1.0
    s.fall = 0.0
    s.set_input(0.9, 102.0)
    assert s.value("out", 102.0) == 0.9                        # fall 0: at once


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

def test_note_engine_outputs_names_and_controllers(world, manager):
    p = zm_proc(world, "Note", 60)
    assert [s.id for s in p.zm_sources] == [f"zm:60:{o}" for o in zm.NOTE_OUTPUTS]
    names = {s.output: s.name for s in p.zm_sources}
    assert names["keytrack"] == "MIDI Note 1: key tracking" and names["release_vel"] == "MIDI Note 1: release velocity"
    assert names["age"] == "MIDI Note 1: note age" and names["random"] == "MIDI Note 1: note random"
    assert names["gate"] == "MIDI Note 1: gate"
    c, m = p.controllers_dict, p.zm_model
    assert 0 <= c["seed"].value <= zm.SEED_MAX and m.seed == c["seed"].value      # a new seed
    assert not m.bipolar and c["polarity"].value == 1                           # random: unipolar
    c["key_center"].set_value(48)
    c["key_span"].set_value(24)
    c["age_time"].set_value(0.5)
    c["polarity"].set_value("bipolar")
    assert (m.key_center, m.key_span, m.age_time, m.bipolar) == (48, 24.0, 0.5, True)
    assert manager.get_source("zm:60:random").bipolar and manager.get_source("zm:60:keytrack").bipolar
    assert not manager.get_source("zm:60:age").bipolar
    pages = dict((t, syms) for t, syms in p.engine._ctrl_screens)
    assert pages["MIDI Note"] == ["pitch_low", "pitch_high", "key_center", "key_span"]
    assert pages["Note age & random"] == ["age_time", "polarity", "seed"]


def test_release_velocity_through_the_managers_midi_path(world, manager):
    chain = mod_chain(midi_chan=0)
    p = zm_proc(world, "Note", 61, chain)
    src = manager.get_source("zm:61:release_vel")
    manager.midi_event(0, 0x9, 0, 60, 100)
    assert src.get_value(0) is None
    manager.midi_event(0, 0x8, 0, 60, 25)
    assert src.get_value(0) == 25 / 127
    manager.midi_event(0, 0x9, 0, 61, 100)
    manager.midi_event(0, 0x9, 0, 61, 0)                       # a note on with velocity 0: 64
    assert src.get_value(0) == 64 / 127


def test_slew_engine_controllers_and_fallback(world, manager):
    p = zm_proc(world, "Slew", 62)
    assert p.name == "Slew 1" and [s.id for s in p.zm_sources] == ["zm:62:out"]
    c, m = p.controllers_dict, p.zm_model
    assert (c["rise"].value, c["fall"].value, m.mode, m.bipolar) == (0.1, 0.1, zm.SLEW_EXP, True)
    assert dict(p.engine._ctrl_screens)["Slew"] == ["input", "rise", "fall", "slew_mode"]
    src = manager.get_source("zm:62:out")
    assert src.computed and src.bipolar
    c["slew_mode"].set_value("linear")
    c["rise"].set_value(1.0)
    c["input"].set_value(0.0)
    c["input"].set_value(1.0)
    now = time.monotonic()
    v = src.get_value(now + 0.5)
    assert 0.3 < v < 0.7                                       # linear, a change of 1 in 1 s
    c["polarity"].set_value("unipolar")
    assert not src.bipolar
    assert zm_proc(world, "Slew", 63).name == "Slew 2"


def test_a_python_source_drives_the_slew_through_the_tick(world, manager):
    p = zm_proc(world, "Slew", 64)
    p.controllers_dict["rise"].set_value(0.0)
    ext = mod().ModulationSource("ext")
    ext.push(1.0)
    manager.register_source(ext)
    assert manager.add_binding("ext", p.controllers_dict["input"], depth=0.5) is not None
    manager.tick()
    assert p.zm_model.input == pytest.approx(1.0)
    assert manager.get_source("zm:64:out").get_value(time.monotonic()) == pytest.approx(1.0)


def test_add_modulator_offers_the_slew_under_utility():
    from zyngine.zynthian_lv2 import zm_engine_entries
    entries = zm_engine_entries()
    assert entries["ZM/Slew"]["CAT"] == "Utility" and entries["ZM/Slew"]["TYPE"] == "Modulator"


# ---------------------------------------------------------------------------
# The manager with the renderer
# ---------------------------------------------------------------------------

@pytest.fixture
def renderer(manager):
    r = MPERenderer()
    manager.set_renderer(r)
    return r


def test_slew_is_rendered_without_midi_and_its_input_is_a_cascade(world, manager, renderer):
    lfo = zm_proc(world, "LFO", 50)
    slew = zm_proc(world, "Slew", 51, mod_chain(midi_chan=0))
    entry = manager._r_zm[slew.id]
    assert renderer.zms[entry[0]]["kind"] == "Slew" and manager.zm_midi_spec(slew) is None
    params = renderer.zms[entry[0]]["params"]
    assert params["rise"] == 0.1 and params["slew_mode"] == 1 and params["input"] == 0.0
    b = manager.add_binding("zm:50:out", slew.controllers_dict["input"], depth=0.5)
    assert b is not None and manager.binding_path(b)[:2] == (mod().PATH_PARAM, mod().LATENCY_EXACT)
    tslot = manager._r_ptargets[(slew.id, "input")][0]
    assert renderer.targets[tslot]["param"] == "input"
    # a circle (the Slew back onto the LFO's rate) is refused
    assert manager.add_binding("zm:51:out", lfo.controllers_dict["rate"]) is None


def test_a_slew_runs_per_voice_only_with_a_per_voice_input(world, manager, renderer, chains):
    inst, mc = chains
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    slew = zm_proc(world, "Slew", 55, inst)
    manager.poly_changed()
    zslot = manager._r_zm[slew.id][0]
    assert renderer.zm_exp.get(zslot, -1) == -1                # no input yet: mono
    assert not manager.is_poly_source(manager.get_source("zm:55:out"))
    b = manager.add_binding("zm:53:out", slew.controllers_dict["input"], depth=0.5)    # the CC: mono
    assert b is not None and renderer.zm_exp.get(zslot, -1) == -1
    manager.add_binding("zm:52:keytrack", slew.controllers_dict["input"], depth=0.5)   # per voice
    assert renderer.zm_exp.get(zslot) == 0
    assert manager.is_poly_source(manager.get_source("zm:55:out"))
    # its output onto the synth's MPE pitch: per voice
    pitch = manager.mpe_target(2, "pitch")
    bp = manager.add_binding("zm:55:out", pitch, depth=0.1)
    assert manager.binding_path(bp)[:2] == (mod().PATH_MPE, mod().LATENCY_EXACT)
    # the per-voice input gone: mono again
    manager.remove_binding(next(x for x in manager.bindings if x.source_id == "zm:52:keytrack"))
    assert renderer.zm_exp.get(zslot, -1) == -1


def test_replacing_a_note_keeps_its_new_outputs_bindings(world, manager):
    from zyngui import zynthian_modulator_replace as rep
    old = zm_proc(world, "Note", 70)
    new = zm_proc(world, "Note", 71)
    target = ctl(world, 2, "cutoff")
    manager.add_binding("zm:70:keytrack", target, depth=0.3)
    manager.add_binding("zm:70:release_vel", ctl(world, 2, "res"), depth=0.2)
    mapping = rep.match_outputs(rep._outputs(manager, old), rep._outputs(manager, new))
    assert mapping["zm:70:keytrack"] == "zm:71:keytrack" and mapping["zm:70:release_vel"] == "zm:71:release_vel"
    assert mapping["zm:70:age"] == "zm:71:age" and mapping["zm:70:random"] == "zm:71:random"
    # an LFO onto a Slew: the main output to the main output
    lfo, slew = zm_proc(world, "LFO", 72), zm_proc(world, "Slew", 73)
    assert rep.match_outputs(rep._outputs(manager, lfo), rep._outputs(manager, slew)) == {"zm:72:out": "zm:73:out"}
