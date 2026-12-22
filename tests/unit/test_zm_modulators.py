"""The ZM modulators (docs/modulation.md "ZM modulators"): their maths (zynmod_modulators: shapes,
the hash, tempo sync, uni/bipolar, retrigger, the S&H's seed and smoothing), the voice allocator
(mono last-note, legato), the per-voice state, and the engine (zynthian_engine_zynmod_modulators):
controllers into the model, the sources it registers (ids, polarity), MIDI CC and notes fed
through the modulation manager's MIDI path, a modulated controller, the strip's amount and hold
on its sources."""

import math
import types

import pytest

from zyngine import zynmod_modulators as zm
from tests.unit.test_modulation import FakeEngine, World, mod


# ---------------------------------------------------------------------------
# The hash: splitmix64, as zynmod's C will compute it
# ---------------------------------------------------------------------------

def test_splitmix64_is_the_reference_one():
    # the first outputs of splitmix64 from the states 0 and 1 (any C implementation gives these)
    assert zm.splitmix64(0) == 0xE220A8397B1DCDAF
    assert zm.splitmix64(1) == 0x910A2DEC89025CC1


def test_hash_unit_is_pinned_and_uniform():
    # pinned values: zynmod's native random (M2b) must reproduce them (a parity test there)
    assert [zm.hash_unit(12345, n) for n in (0, 1, 2)] == pytest.approx(
        [0.01582909387275222, 0.8449567606211867, 0.5437559215525177], abs=1e-15)
    values = [zm.hash_unit(7, n) for n in range(4000)]
    assert all(0.0 <= v < 1.0 for v in values)
    assert abs(sum(values) / len(values) - 0.5) < 0.02
    assert zm.hash_unit(7, 5) == zm.hash_unit(7, 5) and zm.hash_unit(7, 5) != zm.hash_unit(8, 5)


def test_voice_seeds():
    assert zm.voice_seed(12345, 0) == 12345
    assert zm.voice_seed(12345, 1) != 12345 and zm.voice_seed(12345, 1) == zm.voice_seed(12345, 1)


# ---------------------------------------------------------------------------
# LFO
# ---------------------------------------------------------------------------

def lfo(shape="sine", rate=1.0, phase=0.0, t0=0.0, tempo=None):
    m = zm.LFOModel(tempo=tempo)
    m.shape = shape
    m.clock.rate = rate
    m.phase = phase
    m.voices[0].reset(t0, 0.0, m.clock.cycles_per_second())
    return m


@pytest.mark.parametrize("shape,points", [
    ("sine", [(0.0, 0.0), (0.25, 1.0), (0.5, 0.0), (0.75, -1.0)]),
    ("triangle", [(0.0, -1.0), (0.25, 0.0), (0.5, 1.0), (0.75, 0.0)]),
    ("saw", [(0.0, 1.0), (0.25, 0.5), (0.5, 0.0), (0.75, -0.5)]),
    ("ramp", [(0.0, -1.0), (0.25, -0.5), (0.5, 0.0), (0.75, 0.5)]),
    ("square", [(0.1, 1.0), (0.49, 1.0), (0.5, -1.0), (0.9, -1.0)]),
])
def test_lfo_shapes(shape, points):
    m = lfo(shape, t0=10.0)
    for t, v in points:
        assert m.value("out", 10.0 + t) == pytest.approx(v, abs=1e-9)
        assert m.value("out", 12.0 + t) == pytest.approx(v, abs=1e-9)    # periodic


def test_lfo_phase_and_rate():
    m = lfo("ramp", rate=2.0, phase=0.5)
    assert m.value("out", 0.0) == pytest.approx(0.0)
    assert m.value("out", 0.125) == pytest.approx(0.5)


def test_lfo_unipolar():
    m = lfo("sine")
    m.bipolar = False
    assert not m.is_bipolar()
    assert [m.value("out", t) for t in (0.0, 0.25, 0.75)] == pytest.approx([0.5, 1.0, 0.0])


def test_lfo_random_shape_one_value_per_cycle_from_the_seed():
    m = lfo("random", t0=100.0)
    m.seed = 99
    v0, v1 = m.value("out", 100.2), m.value("out", 101.2)
    assert m.value("out", 100.9) == v0 and m.value("out", 101.0) == v1 and v0 != v1
    assert v0 == pytest.approx(zm.hash_unit(99, 0) * 2 - 1)
    # read ahead, then now: the same value for a cycle
    assert m.value("out", 101.5) == v1


def test_a_new_rate_continues_from_the_position():
    m = lfo("ramp", rate=1.0)
    assert m.value("out", 0.25) == pytest.approx(-0.5)      # at 0.25 cycles
    m.clock.rate = 2.0
    assert m.value("out", 0.25) == pytest.approx(-0.5)      # re-anchored there: no jump
    assert m.value("out", 0.375) == pytest.approx(0.0)      # then twice as fast


# ---------------------------------------------------------------------------
# Tempo sync
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("division,bpb,cps", [
    ("1/4", 4, 2.0), ("1/8", 4, 4.0), ("1/16", 4, 8.0), ("1/2", 4, 1.0), ("1 bar", 4, 0.5),
    ("1 bar", 3, 2.0 / 3.0), ("2 bars", 4, 0.25), ("1/4.", 4, 2.0 / 1.5), ("1/8T", 4, 6.0), ("1/4T", 4, 3.0),
])
def test_synced_rates_at_120_bpm(division, bpb, cps):
    clock = zm.Clock(zm.Tempo(120.0, bpb))
    clock.sync = True
    clock.division = zm.DIVISION_LABELS.index(division)
    assert clock.cycles_per_second() == pytest.approx(cps)


def test_synced_lfo_follows_a_tempo_change_without_a_jump():
    tempo = zm.Tempo(120.0)
    m = lfo("ramp", tempo=tempo)
    m.clock.sync = True
    m.clock.division = zm.DIVISION_LABELS.index("1 bar")     # 2 s at 120 bpm
    m.voices[0].reset(0.0, 0.0, m.clock.cycles_per_second())
    assert m.value("out", 1.0) == pytest.approx(0.0)        # half a bar
    tempo._bpm = 60.0
    assert m.value("out", 1.0) == pytest.approx(0.0)
    assert m.value("out", 2.0) == pytest.approx(0.5)        # a quarter bar more in 1 s at 60 bpm
    # free again: the rate in Hz
    m.clock.sync = False
    m.clock.rate = 1.0
    assert m.value("out", 2.0) == pytest.approx(0.5) and m.value("out", 2.125) == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# Retrigger, the voice allocator
# ---------------------------------------------------------------------------

def test_retrigger_restarts_a_starting_voice_not_a_legato_note():
    m = lfo("ramp", phase=0.25)
    assert not m.notes_wanted
    m.retrigger = True
    assert m.notes_wanted
    m.note_on(60, 100, 10.3)
    assert m.value("out", 10.3) == pytest.approx(-0.5)      # restarted at its phase
    m.note_on(62, 100, 10.6)                                # legato: goes on
    assert m.value("out", 10.6) == pytest.approx(0.1)
    m.note_off(62, 10.7)
    m.note_off(60, 10.8)
    m.note_on(64, 90, 11.0)                                 # a new gate: restarts
    assert m.value("out", 11.0) == pytest.approx(-0.5)
    m.retrigger = False
    m.note_off(64, 11.1)
    m.note_on(65, 90, 11.2)
    assert m.value("out", 11.2) == pytest.approx(-0.1)      # no restart


def test_mono_allocator_last_note_priority_and_legato():
    a = zm.MonoAllocator()
    assert a.voice_count == 1 and a.priority == "last"
    assert a.note_on(60, 100) == [zm.VoiceEvent("on", 0, 60, 100, False)]
    assert a.note_on(64, 80) == [zm.VoiceEvent("on", 0, 64, 80, True)]
    assert a.voice_of(64) == 0 and a.voice_of(60) is None
    assert a.note_off(60) == []                     # not sounding: nothing changes
    assert a.note_on(67, 70) == [zm.VoiceEvent("on", 0, 67, 70, True)]
    assert a.note_off(67) == [zm.VoiceEvent("on", 0, 64, 80, True)]     # back to the newest held
    assert a.note_off(64) == [zm.VoiceEvent("off", 0)]
    assert a.note_off(64) == []
    a.note_on(60, 1)
    a.note_on(60, 2)                                # the same note again: once in the stack
    assert [h[:2] for h in a.held] == [(60, 2)]
    assert a.all_off() == [zm.VoiceEvent("off", 0)] and a.all_off() == []


def test_models_keep_state_per_voice():
    """Parameters shared, state per voice: an allocator with two voices drives two positions"""
    class Two(zm.MonoAllocator):
        voice_count = 2

        def note_on(self, note, velocity):
            return [zm.VoiceEvent("on", note % 2, note, velocity, False)]

    m = zm.LFOModel(allocator=Two())
    m.shape, m.retrigger = "ramp", True
    m.voices[0].reset(0.0, 0.0, 1.0)
    m.voices[1].reset(0.0, 0.0, 1.0)
    m.note_on(61, 100, 0.5)                         # voice 1 restarts, voice 0 goes on
    assert m.value("out", 0.5, 0) == pytest.approx(0.0) and m.value("out", 0.5, 1) == pytest.approx(-1.0)
    n = zm.NoteModel(allocator=Two())
    n.note_on(60, 100, 0.0)
    n.note_on(61, 50, 0.0)
    assert n.value("pitch", 0, 0) == pytest.approx(60 / 127) and n.value("pitch", 0, 1) == pytest.approx(61 / 127)
    assert zm.voice_seed(5, 1) != zm.voice_seed(5, 0)       # a random LFO's voices: own sequences


# ---------------------------------------------------------------------------
# Random / S&H
# ---------------------------------------------------------------------------

def rnd(seed=1, rate=1.0, smoothing=0.0, t0=0.0):
    m = zm.RandomModel()
    m.seed, m.smoothing = seed, smoothing
    m.clock.rate = rate
    m.voices[0].reset(t0, 0.0, rate)
    return m


def test_random_seed_recalls_the_same_sequence():
    a, b, c = rnd(42), rnd(42, t0=5.0), rnd(43)
    seq_a = [a.value("out", n + 0.5) for n in range(8)]
    assert seq_a == [b.value("out", 5.0 + n + 0.5) for n in range(8)]     # whenever it starts
    assert seq_a != [c.value("out", n + 0.5) for n in range(8)]
    assert len(set(seq_a)) == 8 and all(-1.0 <= v <= 1.0 for v in seq_a)
    assert seq_a[0] == pytest.approx(zm.hash_unit(42, 0) * 2 - 1)
    # steps: constant within a cycle
    assert a.value("out", 3.01) == a.value("out", 3.99) == seq_a[3]


def test_random_smoothing_glides_from_the_last_value():
    m = rnd(42, smoothing=0.5)
    v0, v1 = m.raw(0), m.raw(1)
    assert m.value("out", 1.0) == pytest.approx(v0)                 # the start of the glide
    assert m.value("out", 1.25) == pytest.approx((v0 + v1) / 2)     # half way (smoothstep's middle)
    assert m.value("out", 1.5) == pytest.approx(v1) and m.value("out", 1.9) == pytest.approx(v1)


def test_random_unipolar_and_retrigger_takes_the_next_value():
    m = rnd(42, rate=0.5)
    m.bipolar = False
    assert 0.0 <= m.value("out", 0.5) <= 1.0
    assert m.value("out", 0.5) == pytest.approx((m.raw(0) + 1) / 2)
    m.retrigger = True
    m.note_on(60, 100, 1.0)                     # within cycle 0: the next value at once
    assert m.value("out", 1.0) == pytest.approx((m.raw(1) + 1) / 2)
    assert m.value("out", 2.9) == pytest.approx((m.raw(1) + 1) / 2)     # then on at its rate
    assert m.value("out", 3.1) == pytest.approx((m.raw(2) + 1) / 2)


# ---------------------------------------------------------------------------
# MIDI CC, MIDI note
# ---------------------------------------------------------------------------

def test_cc_model_matches_channel_and_device_lazily():
    m = zm.CCModel()
    m.cc, m.chan = 74, 2
    asked = []

    def uid():
        asked.append(1)
        return "dev-a"
    assert m.value("out", 0) is None and not m.is_bipolar()
    assert m.matches(2, 74, uid) and not asked          # any device: not asked
    assert not m.matches(3, 74, uid) and not m.matches(2, 75, uid)
    m.device = "dev-b"
    assert not m.matches(2, 74, uid) and asked
    m.device = "dev-a"
    assert m.matches(2, 74, uid)
    m.control(127)
    assert m.value("out", 0) == 1.0


def test_cc_model_smoothing_glides_exponentially_closed_form():
    m = zm.CCModel()
    m.smooth = 0.1
    m.control(127, 1.0)                     # the first CC: its value at once (nothing to glide from)
    assert m.value("out", 1.0) == 1.0 and m.value("out", 5.0) == 1.0
    m.control(0, 2.0)
    assert m.value("out", 2.0) == 1.0
    assert m.value("out", 2.1) == pytest.approx(math.exp(-1.0))       # one time constant: 63 % there
    assert m.value("out", 2.5) == pytest.approx(math.exp(-5.0))
    # a new CC mid-glide starts from the current value (no jump)
    mid = m.value("out", 2.05)
    m.control(127, 2.05)
    assert m.value("out", 2.05) == mid
    assert m.value("out", 2.15) == pytest.approx(1.0 + (mid - 1.0) * math.exp(-1.0))
    # off: the CC's value at once; without a time (the old callers): no glide either
    m.smooth = 0.0
    assert m.value("out", 2.06) == 1.0
    m.smooth = 0.1
    m.control(64)
    assert m.value("out", 9.0) == 64 / 127
    assert zm.smooth_value(0.5, 0.0, 0.0, 0.0, 0.0) == 0.5


def test_cc_model_chain_input_matches_any_device():
    m = zm.CCModel()
    m.cc, m.device = 74, zm.CC_DEVICE_CHAIN

    def uid():
        raise AssertionError("the chain input asks no device")
    assert m.matches(0, 74, uid) and m.matches(5, 74, uid) and not m.matches(0, 75, uid)


def test_note_model_outputs():
    n = zm.NoteModel()
    assert [n.value(o, 0) for o in zm.NOTE_OUTPUTS] == [0.0, None, None, 0.0, None, None, None, None,
                                                       0.0, 64 / 127, 0.0]
    n.note_on(60, 127, 0)
    n.pressure(64, 0)
    assert [n.value(o, 0) for o in zm.NOTE_OUTPUTS[:4]] == [1.0, 1.0, pytest.approx(60 / 127), pytest.approx(64 / 127)]
    n.note_on(48, 32, 0)                    # legato: gate open, pressure kept
    assert n.value("gate", 0) == 1.0 and n.value("aftertouch", 0) == pytest.approx(64 / 127)
    n.pressure(100, 0, note=60)             # poly pressure of a note not sounding: nothing
    assert n.value("aftertouch", 0) == pytest.approx(64 / 127)
    n.pressure(100, 0, note=48)
    assert n.value("aftertouch", 0) == pytest.approx(100 / 127)
    n.all_off(0)
    assert n.value("gate", 0) == 0.0 and n.value("pitch", 0) == pytest.approx(48 / 127)   # holds
    n.note_on(50, 10, 0)                    # a new gate: pressure starts at 0
    assert n.value("aftertouch", 0) == 0.0
    n.pitch_low, n.pitch_high = 48, 72
    assert n.value("pitch", 0) == pytest.approx(2 / 24)
    assert n.pitch_value(30) == 0.0 and n.pitch_value(90) == 1.0


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

class LibSeq:
    def __init__(self, bpm=120.0, factor=1.0):
        self.bpm = bpm
        self.factor = factor

    def getTempo(self):
        return self.bpm

    def getTempoFactor(self):
        return self.factor


@pytest.fixture
def world():
    w = World()
    w.zynseq = types.SimpleNamespace(libseq=LibSeq(), bpb=4)
    return w


@pytest.fixture
def manager(world):
    m = mod().ModulationManager(world)
    m._start = lambda: None   # tick by hand
    world.modulation = m
    return m


def zm_proc(world, kind="LFO", proc_id=50, chain=None):
    """A ZM processor (the real zynthian_processor and engine), as add_processor makes it"""
    from zyngine.zynthian_processor import zynthian_processor
    from zyngine.zynthian_engine_zynmod_modulators import zynthian_engine_zynmod_modulators
    from zyngine.zynthian_lv2 import zm_engine_entries
    engines = world.__dict__.setdefault("zm_engines", {})
    key = kind
    if key not in engines:
        engines[key] = zynthian_engine_zynmod_modulators(world, kind)
    info = zm_engine_entries()[f"ZM/{kind}"]
    proc = zynthian_processor(f"ZM/{kind}", info, proc_id)
    proc.chain = chain
    proc.chain_id = getattr(chain, "chain_id", None)
    proc.set_engine(engines[key])
    world.chain_manager.processors[proc_id] = proc
    return proc


def mod_chain(midi_chan=None, amount=1.0, hold=False):
    mm = types.SimpleNamespace(id=99, strip_amount=amount, strip_hold=hold)
    return types.SimpleNamespace(chain_id=7, midi_chan=midi_chan, modulation_proc=mm, is_modulation=lambda: True)


def test_engine_registers_its_outputs_as_sources(world, manager):
    lfo_p = zm_proc(world, "LFO", 50)
    note_p = zm_proc(world, "Note", 51)
    lfo2 = zm_proc(world, "LFO", 52)
    assert [s.id for s in lfo_p.zm_sources] == ["zm:50:out"]
    assert [s.id for s in note_p.zm_sources] == [f"zm:51:{o}" for o in zm.NOTE_OUTPUTS]
    assert zm.NOTE_OUTPUTS[:4] == ("gate", "velocity", "pitch", "aftertouch")
    assert manager.get_source("zm:50:out").owner is lfo_p and manager.get_source("zm:50:out").kind == "zm_lfo"
    assert manager.get_source("zm:50:out").computed and not manager.get_source("zm:51:gate").computed
    assert (lfo_p.name, lfo2.name, note_p.name) == ("LFO 1", "LFO 2", "MIDI Note 1")
    assert manager.get_source("zm:51:pitch").name == "MIDI Note 1: pitch"
    assert lfo_p.type == "Modulator" and lfo_p.engine.provides_modulation_sources
    assert list(lfo_p.get_ctrl_screens()) == ["LFO", "LFO options"]
    # removed: its sources and bindings go, its number is free again
    world.add(1, FakeEngine(), cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    manager.add_binding("zm:50:out", (1, "cutoff"))
    lfo_p.engine.remove_processor(lfo_p)
    assert manager.get_source("zm:50:out") is None and manager.get_bindings() == []
    assert zm_proc(world, "LFO", 53).name == "LFO 1"


def test_controllers_set_the_model(world, manager):
    p = zm_proc(world, "LFO")
    m, c = p.zm_model, p.controllers_dict
    assert (m.shape, m.clock.rate, m.clock.sync, m.bipolar, m.phase, m.retrigger) == ("sine", 1.0, False, True, 0.0, False)
    c["shape"].set_value("square")
    c["rate"].set_value(4.0)
    c["phase"].set_value(90)
    c["polarity"].set_value("unipolar")
    c["retrigger"].set_value(1)
    c["sync"].set_value(1)
    c["division"].set_value("1/8")
    assert (m.shape, m.clock.rate, m.phase, m.bipolar, m.retrigger) == ("square", 4.0, 0.25, False, True)
    assert m.clock.sync and m.clock.cycles_per_second() == pytest.approx(4.0)     # 1/8 at 120 bpm
    assert not manager.get_source(p.zm_sources[0].id).bipolar
    world.zynseq.libseq.factor = 0.5                   # the tempo factor counts
    assert m.clock.cycles_per_second() == pytest.approx(2.0)
    r = zm_proc(world, "Random", 60)
    assert 0 <= r.controllers_dict["seed"].value <= zm.SEED_MAX and r.zm_model.seed == r.controllers_dict["seed"].value
    r.controllers_dict["smoothing"].set_value(0.3)
    assert r.zm_model.smoothing == pytest.approx(0.3)
    cc = zm_proc(world, "CC", 61)
    cc.controllers_dict["cc"].set_value(74)
    cc.controllers_dict["channel"].set_value("3")
    assert (cc.zm_model.cc, cc.zm_model.chan, cc.zm_model.device) == (74, 2, None)
    n = zm_proc(world, "Note", 62)
    n.controllers_dict["pitch_low"].set_value(36)
    assert n.zm_model.pitch_low == 36


def test_cc_device_is_engine_state(world, manager):
    p = zm_proc(world, "CC")
    assert p.engine.get_processor_state(p) == {"device": None}
    p.engine.set_processor_state(p, {"device": "ALSA:/dev/x/in"})
    assert p.zm_model.device == "ALSA:/dev/x/in" and p.engine.get_processor_state(p) == {"device": "ALSA:/dev/x/in"}
    z = p.controllers_dict["device"]
    assert z.labels[-1] == "in (away)" and z.value == len(z.labels) - 1 and z.not_automatic
    assert not z.is_trigger and z.get_state().get("value") is None    # not stored as a value
    z.set_value(0)                              # "any"
    assert p.zm_model.device is None
    assert not z.supports_modulation()


def test_cc_device_list_names_internal_inputs_and_offers_the_chain(world, manager, monkeypatch):
    import zynautoconnect
    from zyngine.zynthian_engine_zynmod_modulators import zynthian_engine_zynmod_modulators as zm_engine
    ports = [types.SimpleNamespace(name="a2j:X", aliases=["ALSA:/dev/x/in", "Keystation"]),
             types.SimpleNamespace(name="a2j:Y", aliases=["ALSA:/dev/y/in"]),
             types.SimpleNamespace(name="zynseq:output", aliases=["zynseq:output", "Step Sequencer"]),
             types.SimpleNamespace(name="zynsmf:midi_out", aliases=["zynsmf:midi_out"]),
             None]
    names = {"ALSA:/dev/y/in": "My pads"}
    monkeypatch.setattr(zynautoconnect, "devices_in", ports, raising=False)
    monkeypatch.setattr(zynautoconnect, "get_midi_in_uid",
                        lambda i: ports[i].aliases[0] if ports[i] is not None else None, raising=False)
    monkeypatch.setattr(zynautoconnect, "get_port_friendly_name", lambda uid: names.get(uid), raising=False)
    p = zm_proc(world, "CC")
    z = p.controllers_dict["device"]
    # any, the chain, then the inputs: the user's name, the port's friendly alias, the internal ones by
    # what they are (not "zynseq:output")
    assert z.labels == ["any", "chain", "Keystation", "My pads", "Step sequencer", "SMF player"]
    assert p.zm_device_choices[:2] == [None, zm.CC_DEVICE_CHAIN]
    assert p.zm_device_choices[4] == "zynseq:output"
    z.set_value(1)
    assert p.zm_device == p.zm_model.device == zm.CC_DEVICE_CHAIN
    assert p.engine.get_processor_state(p) == {"device": zm.CC_DEVICE_CHAIN}
    # restored: the chain input again, never "(away)"
    q = zm_proc(world, "CC", 51)
    q.engine.set_processor_state(q, {"device": zm.CC_DEVICE_CHAIN})
    assert q.controllers_dict["device"].value == 1 and q.zm_model.device == zm.CC_DEVICE_CHAIN
    assert not any("away" in label for label in q.controllers_dict["device"].labels)
    assert zm_engine.device_name("zynsmf:midi_out") == "SMF player"


def test_cc_smoothing_controller_reaches_the_model(world, manager):
    p = zm_proc(world, "CC")
    z = p.controllers_dict["smooth_time"]
    assert z.value == 0.0 and p.zm_model.smooth == 0.0 and z.labels[0] == "0"
    z.set_value(0.05)
    assert p.zm_model.smooth == pytest.approx(0.05)
    assert "smooth_time" in [s for page in p.engine._ctrl_screens for s in page[1]]


def test_cc_chain_input_hears_its_chains_channel_only(world, manager):
    chain = mod_chain(midi_chan=None)
    cc = zm_proc(world, "CC", 70, chain)
    cc.controllers_dict["cc"].set_value(20)
    cc.engine.set_device(cc, zm.CC_DEVICE_CHAIN)
    src = manager.get_source("zm:70:out")
    manager.midi_event(25, 0xB, 0, 20, 127)                # the chain has no MIDI channel: nothing
    assert src.get_value(0) is None
    chain.midi_chan = 2
    manager.midi_event(25, 0xB, 0, 20, 127)                # another channel
    assert src.get_value(0) is None
    manager.midi_event(25, 0xB, 2, 20, 64)                 # its channel, any input (zynseq's here)
    assert src.get_value(0) == 64 / 127
    chain.midi_chan = 0xffff
    manager.midi_event(3, 0xB, 9, 20, 127)
    assert src.get_value(0) == 1.0


def test_a_modulated_controller_reaches_the_model(world, manager):
    """An LFO's rate modulated by another source: the model gets the effective value"""
    p = zm_proc(world, "LFO")
    src = mod().ModulationSource("ext")
    src.push(1.0)
    manager.register_source(src)
    assert manager.add_binding("ext", p.controllers_dict["rate"], depth=0.5) is not None
    manager.tick()
    rate = p.controllers_dict["rate"]
    assert rate.value == 1.0 and p.zm_model.clock.rate > 1.0
    assert p.zm_model.clock.rate == pytest.approx(rate.get_send_value())
    assert manager.add_binding("ext", p.controllers_dict["shape"]) is not None      # a list steps


def test_midi_cc_and_notes_through_the_managers_midi_path(world, manager):
    chain = mod_chain(midi_chan=None)
    cc = zm_proc(world, "CC", 70, chain)
    note = zm_proc(world, "Note", 71, chain)
    cc.controllers_dict["cc"].set_value(20)
    manager.midi_event(0, 0xB, 5, 20, 127)
    assert manager.get_source("zm:70:out").get_value(0) == 1.0
    manager.midi_event(0, 0x9, 0, 60, 100)                 # the chain has no MIDI channel
    assert manager.get_source("zm:71:gate").get_value(0) == 0.0
    chain.midi_chan = 0
    manager.midi_event(0, 0x9, 1, 60, 100)                 # not its channel
    assert manager.get_source("zm:71:gate").get_value(0) == 0.0
    manager.midi_event(0, 0x9, 0, 60, 100)
    manager.midi_event(0, 0xA, 0, 60, 50)
    assert manager.get_source("zm:71:gate").get_value(0) == 1.0
    assert manager.get_source("zm:71:aftertouch").get_value(0) == pytest.approx(50 / 127)
    manager.midi_event(0, 0xB, 0, 123, 0)                  # all notes off
    assert manager.get_source("zm:71:gate").get_value(0) == 0.0
    chain.midi_chan = 0xffff                                # all channels
    manager.midi_event(0, 0x9, 9, 61, 1)
    assert manager.get_source("zm:71:pitch").get_value(0) == pytest.approx(61 / 127)


def test_lfo_retrigger_through_the_midi_path(world, manager):
    chain = mod_chain(midi_chan=0)
    p = zm_proc(world, "LFO", 72, chain)
    p.controllers_dict["shape"].set_value("ramp")
    p.controllers_dict["retrigger"].set_value(1)
    src = manager.get_source("zm:72:out")
    import time
    manager.midi_event(0, 0x9, 0, 60, 100)
    now = time.monotonic()
    assert src.get_value(now) == pytest.approx(-1.0, abs=0.05)     # restarted


def test_amount_and_hold_apply_to_zm_sources(world, manager):
    e = FakeEngine()
    target = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    chain = mod_chain(amount=0.5)
    p = zm_proc(world, "LFO", 80, chain)
    p.controllers_dict["shape"].set_value("square")
    src = manager.get_source("zm:80:out")
    assert manager.source_strip(src) is chain.modulation_proc
    manager.add_binding("zm:80:out", (1, "cutoff"), depth=0.4)
    manager.tick(0.1)       # (its cycle starts at the first read: the square's +1)
    z = target.controllers_dict["cutoff"]
    assert z.mod_offset == pytest.approx(0.4 * 0.5 * 1.0)     # depth x amount x the square's +1
    assert manager.chain_activity(types.SimpleNamespace(get_processors=lambda: [p],
                                                        modulation_proc=chain.modulation_proc)) == pytest.approx(0.5)
    chain.modulation_proc.strip_hold = True
    manager.tick(0.2)
    assert z.mod_offset is None and e.sent[-1] == ("cutoff", 0.5)    # held: back at the base


def test_python_zm_sources_cant_drive_cv_inputs(world, manager):
    p = zm_proc(world, "LFO", 81)
    cv = types.SimpleNamespace(is_cv_target=True, processor=types.SimpleNamespace(id=1), symbol="cv:freq")
    assert manager.binding_refusal(manager.get_source("zm:81:out"), cv)


def test_engine_refuses_unknown_kinds(world):
    from zyngine.zynthian_engine_zynmod_modulators import zynthian_engine_zynmod_modulators
    with pytest.raises(ValueError):
        zynthian_engine_zynmod_modulators(world, "Wobble")
    assert math.isclose(zm.RATE_MIN, 0.01)


# ---------------------------------------------------------------------------
# Envelope (AHDSR)
# ---------------------------------------------------------------------------

def env(**params):
    m = zm.EnvModel()
    defaults = dict(attack=1.0, hold=0.5, decay=1.0, sustain=0.5, release=2.0, attack_curve=0.0, decay_curve=0.0,
                    release_curve=0.0, vel_amount=0.0)
    defaults.update(params)
    for k, v in defaults.items():
        setattr(m, k, v)
    return m


def test_env_shape_curves():
    assert zm.env_shape(0.25, 0.0) == 0.25
    for c in (0.3, 1.0, -0.3, -1.0):
        assert zm.env_shape(0.0, c) == pytest.approx(0.0, abs=1e-15)
        assert zm.env_shape(1.0, c) == pytest.approx(1.0, abs=1e-15)
    assert zm.env_shape(0.2, 1.0) > 0.6 and zm.env_shape(0.2, -1.0) < 0.01     # fast / slow start


def test_env_ahdsr_stages_closed_form():
    m = env()
    assert m.notes_wanted and not m.is_bipolar() and m.value("out", 5.0) == 0.0     # before any note
    m.note_on(60, 127, 10.0)
    assert [m.value("out", 10.0 + t) for t in (0.0, 0.5, 1.0, 1.25, 1.5, 2.0, 2.5, 9.0)] == pytest.approx(
        [0.0, 0.5, 1.0, 1.0, 1.0, 0.75, 0.5, 0.5])
    m.note_off(60, 20.0)                                    # release: 2 s from the current level
    assert [m.value("out", 20.0 + t) for t in (0.0, 1.0, 2.0, 3.0)] == pytest.approx([0.5, 0.25, 0.0, 0.0])
    assert m.busy(21.9) and not m.busy(22.0)
    # values for any time, read in any order (the tick reads ahead)
    assert m.value("out", 21.0) == pytest.approx(0.25) and m.value("out", 20.5) == pytest.approx(0.375)


def test_env_release_during_the_attack_is_fixed_time_from_the_level():
    m = env()
    m.note_on(60, 127, 0.0)
    m.note_off(60, 0.4)
    assert m.value("out", 0.4) == pytest.approx(0.4) and m.value("out", 1.4) == pytest.approx(0.2)
    assert m.value("out", 2.4) == 0.0


def test_env_modes_ad_and_ar():
    ad = env(mode=zm.ENV_AD, sustain=0.9)
    ad.note_on(60, 127, 0.0)
    ad.note_off(60, 0.1)                                    # ignored: one-shot
    assert [ad.value("out", t) for t in (0.5, 1.2, 2.0, 2.5, 5.0)] == pytest.approx([0.5, 1.0, 0.5, 0.0, 0.0])
    assert ad.busy(2.4) and not ad.busy(2.5)
    ar = env(mode=zm.ENV_AR)
    ar.note_on(60, 127, 0.0)
    assert ar.value("out", 4.0) == 1.0
    ar.note_off(60, 5.0)
    assert ar.value("out", 6.0) == pytest.approx(0.5)


def test_env_velocity_key_tracking_and_polarity():
    m = env(vel_amount=0.5, key_track=1.0, key_center=60)
    m.note_on(72, 64, 0.0)                                  # an octave up: times halved
    peak = 1.0 - 0.5 + 0.5 * 64 / 127
    assert m.value("out", 0.5) == pytest.approx(peak) and m.value("out", 0.25) == pytest.approx(peak / 2)
    m.bipolar = True
    assert m.is_bipolar() and m.value("out", 0.0) == pytest.approx(-1.0)


def test_env_retrigger_modes():
    for mode, expect in ((zm.ENV_FROM_CURRENT, 0.5), (zm.ENV_RESET, 0.0)):
        m = env(retrigger=mode)
        m.note_on(60, 127, 0.0)
        m.note_on(64, 127, 0.5)                             # a legato note (60 held): restarts
        assert m.value("out", 0.5) == pytest.approx(expect)
        assert m.value("out", 1.5) == pytest.approx(1.0)    # the attack keeps its time
    m = env(retrigger=zm.ENV_LEGATO)
    m.note_on(60, 127, 0.0)
    m.note_on(64, 127, 0.5)                                 # no restart while the gate is open
    assert m.value("out", 1.0) == pytest.approx(1.0)
    m.note_off(64, 3.0)                                     # returns to 60 (legato): still no restart
    assert m.value("out", 3.0) == pytest.approx(0.5)
    m.note_off(60, 4.0)
    m.note_on(62, 127, 5.0)                                 # the gate closed: starts from the current level
    assert m.value("out", 5.0) == pytest.approx(0.25) and m.value("out", 6.0) == pytest.approx(1.0)


def test_env_per_voice_with_the_poly_allocator():
    m = zm.EnvModel(zm.PolyAllocator(2))
    for k, v in dict(attack=1.0, hold=0.0, decay=0.0, sustain=1.0, release=1.0, release_curve=0.0,
                     vel_amount=0.0).items():
        setattr(m, k, v)
    m.note_on(60, 100, 0.0)
    m.note_on(62, 100, 0.5)
    assert m.value("out", 1.0, 0) == pytest.approx(1.0) and m.value("out", 1.0, 1) == pytest.approx(0.5)
    m.note_off(60, 2.0)
    assert m.value("out", 2.5, 0) == pytest.approx(0.5) and m.value("out", 2.5, 1) == 1.0


def test_envelope_engine_controllers_and_widget(world, manager):
    from zyngui import zynthian_widget_data as wd
    p = zm_proc(world, "Envelope", 90)
    m, c = p.zm_model, p.controllers_dict
    assert p.name == "Envelope 1" and [s.id for s in p.zm_sources] == ["zm:90:out"]
    src = manager.get_source("zm:90:out")
    assert src.kind == "zm_envelope" and not src.bipolar and src.computed
    assert list(p.get_ctrl_screens()) == ["Envelope", "Envelope shape", "Envelope options", "Key tracking"]
    assert (m.mode, m.attack, m.decay, m.sustain, m.release, m.retrigger, m.vel_amount, m.bipolar) == \
        (zm.ENV_AHDSR, 0.01, 0.3, 0.7, 0.5, zm.ENV_FROM_CURRENT, 0.5, False)
    c["attack"].set_value("250 ms")
    c["release"].set_value(4.0)
    c["mode"].set_value("AD one-shot")
    c["retrigger"].set_value("legato")
    c["decay_curve"].set_value(-0.5)
    c["key_center"].set_value(48)
    c["polarity"].set_value("bipolar")
    assert (m.attack, m.release, m.mode, m.retrigger, m.decay_curve, m.key_center) == \
        (0.25, 4.0, zm.ENV_AD, zm.ENV_LEGATO, -0.5, 48)
    assert src.bipolar
    # the time controllers step through the list: ms near 0, seconds at the top
    assert c["attack"].labels[:3] == ["0", "1 ms", "2 ms"] and c["attack"].labels[-1] == "30 s"
    # the page's envelope widget draws its five controllers
    page = [c[s] for s in ("attack", "decay", "sustain", "release")]
    assert wd.screen_type(page) == ("envelope", None)
    group = p.get_group_zctrls(page[0].group_symbol)
    assert [z.envelope for z in wd.envelope_zctrls(group)[0]] == ["attack", "hold", "decay", "sustain", "release"]


def test_envelope_notes_through_the_managers_midi_path(world, manager):
    chain = mod_chain(midi_chan=0)
    p = zm_proc(world, "Envelope", 91, chain)
    p.controllers_dict["attack"].set_value(0.0)
    p.controllers_dict["hold"].set_value(10.0)
    p.controllers_dict["vel_amount"].set_value(0.0)
    import time
    src = manager.get_source("zm:91:out")
    assert src.get_value(time.monotonic()) == 0.0
    manager.midi_event(0, 0x9, 0, 60, 100)
    assert src.get_value(time.monotonic()) == 1.0


def test_a_time_lists_bar_is_its_position(world, manager):
    """Chain control's bar of a list with uneven values (the Envelope's times) is the list position"""
    pytest.importorskip("PySide6.QtCore")
    from zynqt.screens.control import ControllerProxy
    p = zm_proc(world, "Envelope", 92)
    z = p.controllers_dict["decay"]
    z.set_value(0.3)
    cell = ControllerProxy(0, None)
    cell.set_zctrl(z)
    assert cell.valueText == "300 ms"
    assert cell.fraction == pytest.approx(zm.ENV_TIMES.index(0.3) / (len(zm.ENV_TIMES) - 1))
