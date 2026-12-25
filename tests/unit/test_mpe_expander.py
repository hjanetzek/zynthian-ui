"""Per-note modulation (docs/zynmod.md "Per-note modulation"): the engines' MPE flag and init_MPE;
an instrument chain with the option on configured into the renderer (an expander with its voices,
legato and input mode, the chain's local LFO/Random/Note/Envelope following it, MIDI CC and the
modulation chains' modulators mono, the routes through it, the chain's zmop on its own channel or,
with MPE controller input, on all) and taken out again; the chain's settings and state; the synth's
per-voice targets (offered with the expander only, renderer sources only, path renderer-mpe, a mono
source as a global offset); reductions for mono targets (last, max, sum, mean); the loop check (the
synth's CV outputs watched and bound, the driver's ports and the router's routes in the graph); the
state round trip; the strip without a voice mode; the graph model's voices; the fallback without
expander support; autoconnect's routes.

The renderer is a recording stand-in with zynmod.Renderer's interface (the real library: the native
tests, tests/native/zynmod/test_mpe.py)."""

import types

import pytest

from tests.unit.test_modulation import mod
from tests.unit.test_modulation_renderer_ring import ctl
from tests.unit.test_modulation_renderer_zm import ZMRenderer, world, graph, manager  # noqa: F401 (fixtures)
from tests.unit.test_zm_modulators import zm_proc


class MPERenderer(ZMRenderer):
    """ZMRenderer with MPE expanders, per-voice targets and reductions"""

    def __init__(self, name="zynmod"):
        super().__init__(name)
        self.expanders, self.zm_exp, self.reduce = {}, {}, {}

    def add_expander(self):
        slot = self._free(self.expanders, 4)
        self.expanders[slot] = {"params": {}, "mcm": 0}
        return slot

    def remove_expander(self, slot):
        del self.expanders[slot]
        for z, x in list(self.zm_exp.items()):
            if x == slot:
                self.zm_exp[z] = -1
        for t in [t for t, cfg in self.targets.items() if cfg.get("exp") == slot]:
            self.remove_target(t)

    def expander_ports(self, slot):
        return (f"{self.name}:mpe_in_{slot}", f"{self.name}:mpe_out_{slot}")

    def set_expander_param(self, slot, name, value):
        self.expanders[slot]["params"][name] = value

    def expander_info(self, slot):
        return {"slot": slot, "voices": self.expanders[slot]["params"].get("voices")}

    def set_zm_expander(self, zm, expander):
        self.zm_exp[zm] = expander

    def add_mpe_target(self, expander, dim, cc, zmap, base):
        slot = next(i for i in range(32, 128) if i not in self.targets)
        self.targets[slot] = {"map": zmap.key(), "kind": zmap.kind, "base": base, "exp": expander, "dim": dim,
                              "cc": cc}
        return slot

    def set_binding_reduce(self, slot, reduce):
        self.reduce[slot] = reduce

    def add_mpe_param_target(self, expander, param_id, zmap, base):
        slot = next(i for i in range(32, 128) if i not in self.targets)
        self.targets[slot] = {"map": zmap.key(), "kind": zmap.kind, "base": base, "exp": expander,
                              "param_id": param_id}
        return slot


class InstrumentChain:
    """An instrument chain stand-in: its synth (the ring world's processor 2), the MPE flag, the
    per-note settings"""

    def __init__(self, proc, chain_id=1, mpe=True):
        self.chain_id = chain_id
        self.synth_slots = [[proc]]
        self.mpe = mpe
        self.mpe_expander = None
        self.modulation_proc = None
        self.per_note = False
        self.per_note_voices = None
        self.per_note_legato = False
        self.per_note_retrigger = False
        self.mpe_input = False
        self.expander_calls = []
        proc.chain = self
        proc.chain_id = chain_id

    def is_synth(self):
        return True

    def is_mpe(self):
        return self.mpe

    def get_title(self):
        return "Modal"

    def get_name(self):
        return "Modal"

    def get_per_note_voices(self):
        return self.per_note_voices or 4

    def set_mpe_expander(self, slot):
        self.mpe_expander = slot
        self.expander_calls.append(slot)


def mod_chain(chain_id=7):
    """A (mono) modulation chain"""
    mm = types.SimpleNamespace(id=99, strip_amount=1.0, strip_hold=False)
    return types.SimpleNamespace(chain_id=chain_id, midi_chan=None, zmop_index=None, midi_in=[],
                                 modulation_proc=mm, is_modulation=lambda: True, synth_slots=[])


@pytest.fixture
def renderer(manager):
    r = MPERenderer()
    manager.set_renderer(r)
    return r


@pytest.fixture
def chains(world):
    """(the instrument chain, a modulation chain)"""
    synth = world.chain_manager.processors[2]
    synth.get_jackname = lambda *a: "SYN-01"
    inst = InstrumentChain(synth)
    mc = mod_chain()
    world.chain_manager.chains = {1: inst, 7: mc}
    world.chain_manager.get_chain = lambda cid: world.chain_manager.chains.get(cid)
    return inst, mc


def setup_poly(world, manager, chains, voices=None):
    """The instrument chain's local LFO, Random, Note and CC, per-note modulation on"""
    inst, mc = chains
    lfo = zm_proc(world, "LFO", 50, inst)
    rnd = zm_proc(world, "Random", 51, inst)
    note = zm_proc(world, "Note", 52, inst)
    cc = zm_proc(world, "CC", 53, inst)
    inst.per_note = True
    inst.per_note_voices = voices
    manager.poly_changed()
    return lfo, rnd, note, cc


class NoteEndEngine:
    """A synth engine reporting its note ends (as the CLAP engine): the expander it posts to"""

    def __init__(self, ends=False, choke=False):
        self.reports_note_ends = ends
        self.choke = choke
        self.targets = []

    def chokes_voices(self):
        return self.choke

    def set_note_end_target(self, renderer, slot):
        self.targets.append((renderer, slot))


def test_note_ends_release_time_and_choke_reach_the_expander(world, manager, renderer, chains):
    """docs/zynmod.md "Note ends": the chain's release time; a synth engine with note ends is told its expander,
    the expander takes its ends (note_ends) once the plugin sent one, and chokes on steals for a CLAP-only port"""
    inst, mc = chains
    synth = inst.synth_slots[0][0]
    saved = getattr(synth, "engine", None)
    synth.engine = eng = NoteEndEngine()
    try:
        setup_poly(world, manager, chains)
        params = renderer.expanders[0]["params"]
        assert (params["release_ms"], params["note_ends"], params["choke"]) == (500.0, 0, 0)
        assert eng.targets == [(renderer, 0)]
        inst.per_note_release = 2.0
        eng.reports_note_ends, eng.choke = True, True
        manager.poly_changed()
        assert (params["release_ms"], params["note_ends"], params["choke"]) == (2000.0, 1, 1)
        assert eng.targets == [(renderer, 0)], "hooked once"
        inst.per_note = False
        manager.poly_changed()
        assert eng.targets[-1] == (None, -1), "the expander gone: unhooked"
    finally:
        synth.engine = saved


def test_per_note_parameters_of_a_clap_synth_are_per_voice_targets(world, manager, renderer, chains):
    """N3: while the expander plays a CLAP synth through its note ring, a binding from the chain's per-voice modulator
    to a parameter the plugin modulates per note ("per_note") is a per-voice parameter target of the expander (PARAM
    records), not a ring target with a reduction; a mono source to the same parameter stays a ring target; without
    the note ring (or the mark) the per-voice binding is a ring target again"""
    inst, mc = chains
    synth = inst.synth_slots[0][0]
    eng = synth.engine
    wanted = [True]
    eng.reports_note_ends = False
    eng.chokes_voices = lambda: False
    eng.set_note_end_target = lambda r, slot: None
    eng.note_ring_wanted = lambda: wanted[0]
    z = ctl(world, 2, "cutoff")
    z.clap_param = {"id": 1717, "per_note": True, "modulatable": True}
    setup_poly(world, manager, chains)
    b = manager.add_binding("zm:52:velocity", z, depth=0.5)
    key = ("zm:52:velocity", 2, "cutoff")
    tslot = manager._r_bindings[key][1][7]
    assert renderer.targets[tslot]["param_id"] == 1717 and renderer.targets[tslot]["exp"] == 0
    assert renderer.targets[tslot]["base"] == z.value
    assert (2, "cutoff") in manager._r_ntargets and (2, "cutoff") not in manager._r_rtargets
    assert manager.binding_path(b)[:2] == (mod().PATH_MPE, mod().LATENCY_EXACT), "per voice"
    assert manager.renderer_owns(z), "the tick doesn't also send its reduced value (a mono PARAM_MOD of every voice)"
    # a mono source (the chain's MIDI CC modulator) to the same parameter: a ring target, both kept
    manager.add_binding("zm:53:out", z, depth=0.2)
    rslot = manager._r_bindings[("zm:53:out", 2, "cutoff")][1][7]
    assert "area" in renderer.targets[rslot] and (2, "cutoff") in manager._r_rtargets
    assert manager._r_bindings[key][1][7] == tslot, "the per-voice binding kept"
    n_bindings = len(renderer.bindings)
    manager.poly_changed()
    assert len(renderer.bindings) == n_bindings, "nothing doubled by a resync"
    # no note ring: the per-voice binding goes to the ring target (through its reduction)
    wanted[0] = False
    manager.poly_changed()
    assert (2, "cutoff") not in manager._r_ntargets and tslot not in renderer.targets
    assert manager._r_bindings[key][1][7] == rslot
    assert manager.binding_path(b)[0] == mod().PATH_RING
    wanted[0] = True
    z.clap_param = {"id": 1717, "per_note": False}
    manager.poly_changed()
    assert (2, "cutoff") not in manager._r_ntargets
    manager.remove_binding(b)


# ---------------------------------------------------------------------------
# The MPE flag
# ---------------------------------------------------------------------------

def test_the_mpe_flag_defaults_and_overrides():
    from zyngine import zynthian_lv2 as z
    for key in ("JV/Surge XT", "JV/OB-Xf", "JV/TAL U-No-LX-V2", "PT"):
        assert z.is_mpe_engine(key, {})
    amyx = {"URL": "https://github.com/hjanetzek/amyx/dsp/modal_res_synth"}
    assert z.is_mpe_engine("JV/AMYX Modal Synth", amyx)
    assert not z.is_mpe_engine("JV/Dexed", {"URL": "urn:dexed"})
    assert z.is_mpe_engine("JV/Dexed", {"URL": "urn:dexed", "MPE": True})
    assert not z.is_mpe_engine("JV/Surge XT", {"MPE": False})


AMYX = "https://github.com/hjanetzek/amyx/dsp/modal_res_synth"


def amyx_chain(midi_chan=4, polyphony=None):
    from zyngine.zynthian_chain import zynthian_chain
    from zyngine.zynthian_processor import zynthian_processor
    chain = zynthian_chain(1, midi_chan)
    chain.set_zmop_index(3)
    proc = zynthian_processor("JV/Thing", {"TYPE": "MIDI Synth", "NAME": "Thing", "TITLE": "", "CAT": "", "URL": AMYX})
    if polyphony is not None:
        proc.controllers_dict = {"polyphony": types.SimpleNamespace(value=polyphony,
                                                                     get_value2label=lambda: str(polyphony))}
    chain.synth_slots = [[proc]]
    chain.is_synth = lambda: True
    return chain, proc


def test_init_mpe_uses_the_flag_and_leaves_the_zone_to_an_expander(zyncore):
    chain, proc = amyx_chain(0xffff)
    zyncore.log.clear()
    chain.init_MPE()
    mcm = [args for name, args in zyncore.log if name == "zmop_send_ccontrol_change"]
    assert mcm == [(3, 0, 0x65, 0), (3, 0, 0x64, 6), (3, 0, 6, 15)]
    # an engine without the flag: nothing
    proc.eng_info["URL"] = "urn:other"
    zyncore.log.clear()
    chain.init_MPE()
    assert not [1 for name, _ in zyncore.log if name == "zmop_send_ccontrol_change"]
    # an expander: init_MPE leaves the zone to it; the zmop keeps the chain's channel (no MPE input)
    proc.eng_info["URL"] = AMYX
    chain.midi_chan = 4
    zyncore.log.clear()
    chain.set_mpe_expander(0)
    assert ("zmop_set_midi_chan_all", (3,)) not in zyncore.log and ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    zyncore.log.clear()
    chain.init_MPE()
    assert not [1 for name, _ in zyncore.log if name == "zmop_send_ccontrol_change"]
    # MPE controller input: the chain keeps its channel; the UI input's (and the MPE devices') routes pass all
    # channels (the per-input channel rule, docs/modulation.md "MPE devices")
    zyncore.log.clear()
    chain.set_per_note_state({"voices": 4, "mpe_input": True})
    assert ("zmop_set_midi_chan_all", (3,)) not in zyncore.log and ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    assert [a for n, a in zyncore.log if n == "zmop_set_route_chans_all" and a[2]]
    # the expander gone: the synth's own MPE zone on its channel (an MPE synth takes MPE there; the MPE input
    # setting stays)
    zyncore.log.clear()
    chain.set_mpe_expander(None)
    assert ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    assert [args for name, args in zyncore.log if name == "zmop_send_ccontrol_change"][-1] == (3, 0, 6, 15)
    assert chain.mpe_input


def test_the_chains_release_time_in_its_state(zyncore):
    """docs/zynmod.md "Note ends": the release time (0.5 s by default, 0..30 s) in the per-note state when not the
    default; set_chain_per_note sets it"""
    from zyngine.zynthian_chain_manager import zynthian_chain_manager as CM
    chain, proc = amyx_chain()
    chain.set_per_note_state({"voices": 4})
    assert chain.per_note_release == 0.5 and "release" not in chain.get_per_note_state()
    chain.set_per_note_state({"voices": 4, "release": 2.0})
    assert chain.per_note_release == 2.0 and chain.get_per_note_state()["release"] == 2.0
    for bad, want in ((-1, 0.0), (99, 30.0), ("x", 0.5), (None, 0.5), (float("nan"), 0.5)):
        chain.set_per_note_state({"voices": 4, "release": bad})
        assert chain.per_note_release == want, bad
    cm = types.SimpleNamespace(chains={1: chain}, _UNSET=CM._UNSET, _per_note_changed=lambda c: None)
    assert CM.set_chain_per_note(cm, 1, release=0.25) and chain.per_note_release == 0.25
    assert CM.set_chain_per_note(cm, 1, on=False) and chain.per_note_release == 0.25, "kept when off"


def test_the_chains_per_note_settings_and_state(zyncore):
    chain, proc = amyx_chain(polyphony=6)
    assert chain.takes_per_note() and chain.get_per_note_state() is None
    assert "per_note" not in chain.get_state()
    # voices: the synth's polyphony by default, else 4; 1..15
    assert chain.get_per_note_voices() == 6
    proc.controllers_dict = {}
    assert chain.get_per_note_voices() == 4
    chain.set_per_note_state({"voices": 20, "legato": True})
    assert chain.per_note and chain.get_per_note_voices() == 15 and chain.per_note_legato and not chain.mpe_input
    assert chain.get_state()["per_note"] == {"voices": 15, "legato": True}
    chain.set_per_note_state({"voices": None, "mpe_input": True})
    assert chain.get_state()["per_note"] == {"voices": None, "mpe_input": True}
    assert not chain.per_note_retrigger
    # a repeated key (the Q4 chain option): saved only when it retriggers
    chain.set_per_note_state({"voices": 4, "retrigger": True})
    assert chain.per_note_retrigger and chain.get_state()["per_note"] == {"voices": 4, "retrigger": True}
    chain.set_per_note_state(None)
    assert not chain.per_note and "per_note" not in chain.get_state()
    # not offered without the MPE flag
    proc.eng_info["URL"] = "urn:other"
    assert not chain.takes_per_note()


def test_the_chain_manager_sets_per_note_for_mpe_synths_only(zyncore):
    from zyngine.zynthian_chain_manager import zynthian_chain_manager as CM
    chain, proc = amyx_chain()
    calls = []
    cm = types.SimpleNamespace(chains={1: chain}, _UNSET=CM._UNSET, _per_note_changed=lambda c: calls.append(c))
    assert CM.set_chain_per_note(cm, 1, on=True, voices=6)
    assert chain.per_note and chain.per_note_voices == 6 and calls == [chain]
    assert CM.set_chain_per_note(cm, 1, legato=True, mpe_input=True)
    assert chain.per_note and chain.per_note_voices == 6 and chain.per_note_legato and chain.mpe_input
    assert CM.set_chain_per_note(cm, 1, voices=None)
    assert chain.per_note_voices is None and chain.per_note_legato
    assert CM.set_chain_per_note(cm, 1, retrigger=True) and chain.per_note_retrigger
    assert CM.set_chain_per_note(cm, 1, retrigger=False) and not chain.per_note_retrigger
    # off: the settings stay for the next time
    assert CM.set_chain_per_note(cm, 1, on=False)
    assert not chain.per_note and chain.per_note_legato and chain.mpe_input
    # a synth without the MPE flag: not on (off always)
    proc.eng_info["URL"] = "urn:other"
    assert not CM.set_chain_per_note(cm, 1, on=True) and not chain.per_note
    assert CM.set_chain_per_note(cm, 1, on=False)
    assert not CM.set_chain_per_note(cm, 9, on=True)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_per_note_runs_the_chains_local_modulators_per_voice(world, manager, renderer, chains):
    inst, mc = chains
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    assert list(renderer.expanders) == [0]
    assert renderer.expanders[0]["params"] == {"voices": 4, "legato": 0, "input": "plain", "bend_range": 48.0,
                                               "master_bend_range": 2.0, "send_bend": 0, "repeat": 0, "tool_notes": 0,
                                               "release_ms": 500.0, "note_ends": 0, "choke": 0}
    # LFO, Random and Note follow its voices, the MIDI CC stays mono
    zslot = {p.id: manager._r_zm[p.id][0] for p in (lfo, rnd, note, cc)}
    assert {renderer.zm_exp.get(zslot[p.id]) for p in (lfo, rnd, note)} == {0}
    assert renderer.zm_exp.get(zslot[cc.id], -1) == -1
    assert manager.is_poly_source(manager.get_source("zm:50:out")) and not manager.is_poly_source(
        manager.get_source("zm:53:out"))
    assert manager.processor_voices(lfo) == 4 and manager.processor_voices(cc) == 0
    # the routes autoconnect makes, the chain's flag (the expander's slot)
    assert manager.get_renderer_expander_routes() == ((1, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),)
    assert inst.mpe_expander == 0 and manager.expander_of(1) == 1 and manager.expander_of(7) is None
    assert manager.per_note_status(inst) == "4 voices"
    # voices, legato, MPE controller input: the renderer's at once
    inst.per_note_voices, inst.per_note_legato, inst.mpe_input = 2, True, True
    manager.poly_changed()
    assert renderer.expanders[0]["params"] == {"voices": 2, "legato": 1, "input": "mpe", "bend_range": 48.0,
                                                   "master_bend_range": 2.0, "send_bend": 0, "repeat": 0, "tool_notes": 0,
                                                   "release_ms": 500.0, "note_ends": 0, "choke": 0}
    assert manager.processor_voices(lfo) == 2
    # a repeated key (the Q4 chain option): retrigger
    inst.per_note_retrigger = True
    manager.poly_changed()
    assert renderer.expanders[0]["params"]["repeat"] == 1
    inst.per_note_retrigger = False
    manager.poly_changed()
    assert renderer.expanders[0]["params"]["repeat"] == 0
    # off: the expander goes, the modulators are mono, the chain's own routes
    inst.per_note = False
    manager.poly_changed()
    assert not renderer.expanders and inst.mpe_expander is None
    assert manager.get_renderer_expander_routes() == ()
    assert {renderer.zm_exp[zslot[p.id]] for p in (lfo, rnd, note)} == {-1}
    assert not manager.is_poly_source(manager.get_source("zm:50:out"))
    assert manager.per_note_status(inst) == "" and manager.processor_voices(lfo) == 0


def test_modulation_chains_stay_mono(world, manager, renderer, chains):
    inst, mc = chains
    shared = zm_proc(world, "LFO", 60, mc)
    setup_poly(world, manager, chains)
    assert renderer.expanders
    assert renderer.zm_exp.get(manager._r_zm[shared.id][0], -1) == -1
    assert not manager.is_poly_source(manager.get_source("zm:60:out"))


def test_no_expander_for_a_chain_without_mpe(world, manager, renderer, chains):
    inst, mc = chains
    inst.mpe = False
    lfo, *_ = setup_poly(world, manager, chains)
    assert not renderer.expanders
    # the local modulators run mono (the M2b path)
    assert renderer.zm_exp.get(manager._r_zm[lfo.id][0], -1) == -1
    assert manager.poly_refusal(1) == "its synth has no MPE flag"
    assert manager.per_note_status(inst) == "not running: its synth has no MPE flag"


def test_per_voice_targets_with_the_expander_only(world, manager, renderer, chains):
    inst, mc = chains
    synth = inst.synth_slots[0][0]
    assert manager.mpe_targets_of(synth) == []
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    targets = manager.mpe_targets_of(synth)
    assert [z.symbol for z in targets] == ["mpe:pitch", "mpe:pressure", "mpe:timbre"]
    assert [z.name for z in targets] == ["MPE pitch", "MPE pressure", "MPE timbre (CC74)"]
    pitch = targets[0]
    assert (pitch.value_min, pitch.value_max, pitch.value) == (-12.0, 12.0, 0.0)
    assert targets[2].value == pytest.approx(64 / 127)
    # a per-voice LFO => MPE pitch: the renderer's per-voice target and binding
    b = manager.add_binding("zm:50:out", pitch, depth=0.1)
    assert b is not None
    tslot = manager._r_mtargets[(2, "mpe:pitch")][0]
    assert renderer.targets[tslot]["exp"] == 0 and renderer.targets[tslot]["dim"] == 0
    assert manager.binding_path(b) == (mod().PATH_MPE, mod().LATENCY_EXACT, "")
    bslot = manager._r_bindings[("zm:50:out", 2, "mpe:pitch")][0]
    assert renderer.bindings[bslot]["tgt"] == tslot
    # timbre: CC 74
    manager.add_binding("zm:51:out", targets[2], depth=0.3)
    t2 = manager._r_mtargets[(2, "mpe:timbre")][0]
    assert (renderer.targets[t2]["dim"], renderer.targets[t2]["cc"]) == (2, 74)
    # the base: the renderer's (fast path)
    pitch.set_value(1.5)
    assert renderer.targets[tslot]["base"] == 1.5 and manager.mpe_bases[(2, "pitch")] == 1.5
    # the tick never computes them
    manager.tick(1.0)
    assert (2, "mpe:pitch") not in manager.targets
    # per-note modulation off: the binding stays, dormant with its reason
    inst.per_note = False
    manager.poly_changed()
    path = manager.binding_path(b)
    assert path[0] == mod().PATH_MPE and path[1] == "" and "per-note modulation is off" in path[2]
    assert not [t for t in renderer.targets.values() if "exp" in t]


def test_a_modulation_chains_source_drives_per_voice_targets_as_an_offset(world, manager, renderer, chains):
    """A mono source (a shared LFO) on a per-voice target: the same value on every voice (the
    renderer applies sources that aren't the expander's to all voices)"""
    inst, mc = chains
    zm_proc(world, "LFO", 60, mc)
    setup_poly(world, manager, chains)
    pitch = manager.mpe_target(2, "pitch")
    b = manager.add_binding("zm:60:out", pitch, depth=0.05)
    assert b is not None and manager.binding_path(b) == (mod().PATH_MPE, mod().LATENCY_EXACT, "")
    assert ("zm:60:out", 2, "mpe:pitch") in manager._r_bindings
    from zyngui import zynthian_mod_graph as mg
    g = mg.build_mod_graph(manager, world.chain_manager)
    e = g.edges_of_target((2, "mpe:pitch"))[0]
    assert e.source.voices == 0 and mg.voice_badge(e) == ""


def test_per_voice_targets_take_the_renderers_sources_only(world, manager, renderer, chains):
    from tests.unit.zm_helpers import lfo_source
    setup_poly(world, manager, chains)
    pitch = manager.mpe_target(2, "pitch")
    src = lfo_source(manager, "py")     # a Python source
    assert manager.add_binding(src.id, pitch) is None
    assert "renderer's sources" in manager.last_refusal


def test_mono_targets_read_a_per_voice_source_through_a_reduction(world, manager, renderer, chains):
    setup_poly(world, manager, chains)
    b = manager.add_binding("zm:52:velocity", ctl(world, 2, "cutoff"), depth=0.5)
    slot = manager._r_bindings[("zm:52:velocity", 2, "cutoff")][0]
    assert slot not in renderer.reduce                  # "last": the default
    for red in ("max", "sum", "mean"):
        manager.set_binding_reduce(b, red)
        slot = manager._r_bindings[("zm:52:velocity", 2, "cutoff")][0]
        assert renderer.reduce[slot] == red
        assert b.get_state()["reduce"] == red
        assert mod().ModulationBinding.from_state(b.get_state()).reduce == red
    manager.set_binding_reduce(b, "bogus")
    assert b.reduce == "last" and "reduce" not in b.get_state()


def test_state_round_trip(world, manager, renderer, chains):
    setup_poly(world, manager, chains)
    pitch = manager.mpe_target(2, "pitch")
    manager.add_binding("zm:50:out", pitch, depth=0.2)
    pitch.set_value(-2.0)
    b = manager.add_binding("zm:52:gate", ctl(world, 2, "res"), depth=0.25)
    manager.set_binding_reduce(b, "mean")
    state = manager.get_state()
    assert state["mpe_bases"] == {"2:pitch": -2.0}
    assert {"source": "zm:50:out", "target": [2, "mpe:pitch"], "depth": 0.2} in state["bindings"]
    assert any(s.get("reduce") == "mean" for s in state["bindings"])
    manager.reset()
    assert not manager.bindings
    manager.set_state(state)
    assert manager.mpe_target(2, "pitch").value == -2.0
    assert {(x.symbol, x.reduce) for x in manager.bindings} == {("mpe:pitch", "last"), ("res", "mean")}
    remapped = mod().ModulationManager.remap_state(state, {2: 12, 50: 60, 52: 62})
    assert remapped["mpe_bases"] == {"12:pitch": -2.0}
    assert {"source": "zm:60:out", "target": [12, "mpe:pitch"], "depth": 0.2} in remapped["bindings"]


def test_a_synth_feeding_the_renderers_sources_is_refused(world, manager, renderer, chains, graph):
    graph.update({"SYN-01": {"ZynMidiRouter"}})       # (a synth sending controller feedback to the router)
    inst, mc = chains
    setup_poly(world, manager, chains)
    assert not renderer.expanders
    assert "feedback loop" in manager.poly_refusal(1)
    assert manager.per_note_status(inst).startswith("not running: feedback loop")
    graph.clear()
    manager.poly_changed()
    assert renderer.expanders and manager.poly_refusal(1) == ""


def test_the_graph_model_shows_mpe_targets_and_voices(world, manager, renderer, chains):
    from zyngui import zynthian_mod_graph as mg
    setup_poly(world, manager, chains)
    manager.add_binding("zm:50:out", manager.mpe_target(2, "pitch"), depth=0.1)
    b = manager.add_binding("zm:52:velocity", ctl(world, 2, "cutoff"), depth=0.5)
    manager.set_binding_reduce(b, "mean")
    world.chain_manager.chains = dict(world.chain_manager.chains)
    g = mg.build_mod_graph(manager, world.chain_manager)
    e = g.edges_of_target((2, "mpe:pitch"))[0]
    assert (e.path, e.latency, e.state) == ("renderer-mpe", "exact", "active")
    assert g.target((2, "mpe:pitch")).name == "MPE pitch"
    assert e.source.voices == 4 and e.source.label.endswith("\u00d74") and mg.voice_badge(e) == "per voice"
    e2 = g.edges_of_target((2, "cutoff"))[0]
    assert mg.voice_badge(e2) == "mean"


def test_pickers_offer_mpe_targets(world, manager, renderer, chains):
    from zyngui import zynthian_modulation_ui as mui
    inst, mc = chains
    setup_poly(world, manager, chains)
    synth = inst.synth_slots[0][0]
    choices = {p.id: [z.symbol for z in zs] for p, zs in mui.target_choices([synth], manager,
                                                                             manager.get_source("zm:50:out"))}
    assert {"mpe:pitch", "mpe:pressure", "mpe:timbre"} <= set(choices[2])


# ---------------------------------------------------------------------------
# Fallback, the strip, autoconnect
# ---------------------------------------------------------------------------

def test_without_expander_support_per_note_isnt_offered(world, manager, chains):
    r = ZMRenderer()            # (a library without expanders)
    manager.set_renderer(r)
    inst, mc = chains
    setup_poly(world, manager, chains)
    assert not manager.poly_supported() and manager.poly_configs() == {}
    assert manager._r_exp == {} and manager.get_renderer_expander_routes() == ()
    assert manager.poly_refusal(1) == "needs the modulation renderer (zynmod)"
    # no renderer at all
    manager.stop_renderer()
    assert not manager.poly_supported()


def test_the_strip_has_no_voice_mode(world, manager, renderer, chains):
    from zyngine.zynthian_engine_modulation_strip import zynthian_engine_modulation_strip
    from zyngine.zynthian_processor import zynthian_processor
    eng = zynthian_engine_modulation_strip(world)
    proc = zynthian_processor("MM", {"TYPE": "Modulator", "NAME": "Modulation Strip", "TITLE": "", "CAT": ""}, 99)
    proc.chain_id = 7
    proc.set_engine(eng)
    assert list(proc.get_ctrl_screens()) == ["Modulation strip"]
    assert set(proc.controllers_dict) == {"amount", "hold"}
    assert not hasattr(proc, "strip_poly")


def test_autoconnect_routes_the_chain_through_the_expander(monkeypatch):
    from zynautoconnect import zynthian_autoconnect as zac

    class Jack:
        def get_ports(self, name, is_midi=False, is_output=False, is_input=False):
            return [types.SimpleNamespace(name=f"{name}:in")] if name == "jalv-modal" and is_input else []
    synth = types.SimpleNamespace(get_jackname=lambda *a: "jalv-modal")
    chain = types.SimpleNamespace(synth_slots=[[synth]])
    monkeypatch.setattr(zac, "jclient", Jack(), raising=False)
    monkeypatch.setattr(zac, "chain_manager", types.SimpleNamespace(get_chain=lambda cid: chain if cid == 1 else None),
                        raising=False)
    routes = ((1, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),)
    monkeypatch.setattr(zac, "state_manager", types.SimpleNamespace(
        modulation=types.SimpleNamespace(get_renderer_expander_routes=lambda: routes)), raising=False)
    required = {"jalv-modal:in": {"ZynMidiRouter:ch2_out", "jalv-arp:out"}, "zynmod:mpe_in_0": set()}
    zac.add_renderer_expander_routes(required)
    assert required == {"jalv-modal:in": {"zynmod:mpe_out_0"},
                        "zynmod:mpe_in_0": {"ZynMidiRouter:ch2_out", "jalv-arp:out"}}
    # no expander: unchanged
    routes = ()
    required = {"jalv-modal:in": {"ZynMidiRouter:ch2_out"}, "zynmod:mpe_in_0": set()}
    zac.add_renderer_expander_routes(required)
    assert required["jalv-modal:in"] == {"ZynMidiRouter:ch2_out"}


def test_a_local_envelope_runs_per_voice(world, manager, renderer, chains):
    inst, mc = chains
    setup_poly(world, manager, chains)
    env = zm_proc(world, "Envelope", 54, inst)
    manager.poly_changed()
    assert renderer.zm_exp.get(manager._r_zm[env.id][0]) == 0
    assert manager.is_poly_source(manager.get_source("zm:54:out"))


# ---------------------------------------------------------------------------
# The loop check with the synth's CV outputs, the router, the driver
# ---------------------------------------------------------------------------

def synth_cv_outputs(world, manager):
    """The synth (processor 2) with two CV outputs, as AMYX Modal Synth's CV build (cv_out_1/2)"""
    world.chain_manager.processors[2].engine.cv_out = [("cv_out_1", 0.0, 1.0), ("cv_out_2", 0.0, 1.0)]
    manager.refresh_port_sources()
    return [mod().PortSource.make_id(2, p) for p in ("cv_out_1", "cv_out_2")]


def test_watching_leaves_out_the_cv_outputs_of_an_expanders_synth(world, manager, renderer, chains):
    """The watch (the modulation screen, learn) used to give the synth's CV outputs renderer inputs;
    with the expander feeding the synth that is a loop: they stay out, per-note modulation runs"""
    inst, mc = chains
    synth_ids = synth_cv_outputs(world, manager)
    lfo_id = mod().PortSource.make_id(1, "sine")
    manager.watch_sources()
    manager.poly_changed()
    # no expander yet: the synth's CV outputs are watched as any
    assert set(synth_ids) <= set(manager._r_sources) and lfo_id in manager._r_sources
    setup_poly(world, manager, chains)
    assert renderer.expanders and manager.poly_refusal(1) == ""
    assert manager.per_note_status(inst) == "4 voices"
    assert not set(synth_ids) & set(manager._r_sources) and lfo_id in manager._r_sources
    # per-note off: watched again
    inst.per_note = False
    manager.poly_changed()
    assert set(synth_ids) <= set(manager._r_sources)


def test_a_bound_cv_output_of_the_expanders_synth_is_refused(world, manager, renderer, chains):
    """A real binding from the synth's CV output while the expander feeds it: renderer => synth =>
    renderer; the binding is refused with the reason, per-note modulation runs"""
    inst, mc = chains
    synth_ids = synth_cv_outputs(world, manager)
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    rate = lfo.controllers_dict["rate"]
    assert "per-note modulation feeds it" in manager.binding_refusal(manager.get_source(synth_ids[0]), rate)
    # (stored anyway, e.g. from a snapshot: not rendered, the reason kept)
    manager._set_bindings(manager.bindings + (mod().ModulationBinding(synth_ids[0], lfo.id, "rate", 0.3),))
    key = (synth_ids[0], lfo.id, "rate")
    assert renderer.expanders and manager.poly_refusal(1) == ""
    assert "per-note modulation feeds it" in manager._r_loops[key] and key not in manager._r_bindings
    assert synth_ids[0] not in manager._r_sources
    # a CV input of another plugin (FX-01's) from the synth: the same
    fx = world.chain_manager.processors[4]
    fx.engine.cv_in = [("depth", 0.0, 1.0)]
    z = manager.cv_target(4, "depth")
    reason = manager.binding_refusal(manager.get_source(synth_ids[1]), z)
    assert "SYN-01's CV output is bound as a source while per-note modulation feeds it" in reason
    # per-note off: both render
    inst.per_note = False
    manager.poly_changed()
    assert key in manager._r_bindings and manager.binding_refusal(manager.get_source(synth_ids[1]), z) == ""


class JackPort:
    def __init__(self, name, physical=False):
        self.name, self.is_physical = name, physical


class JackClient:
    """get_ports / get_all_connections of a jack.Client over {output port: [input ports]}"""

    def __init__(self, conns, physical=()):
        self.conns = conns
        self.physical = set(physical)
        names = set(conns) | {p for v in conns.values() for p in v}
        self.ports = {n: JackPort(n, n in self.physical) for n in names}
        self.outputs = set(conns)

    def get_ports(self, name_pattern="", is_output=False, **kw):
        return [p for n, p in sorted(self.ports.items())
                if n.startswith(name_pattern) and (not is_output or n in self.outputs)]

    def get_all_connections(self, port):
        return [self.ports[n] for n in self.conns.get(port.name, ())]


# The Duet's graph (2026-12-21, without step_out => zynseq:input: zynseq reads the router's step ring):
# the synth's audio reaches the driver ("system"), whose MIDI capture
# feeds the router; the router's chain outputs feed the synths and zynsmf, zynsmf the router again
DUET = {
    "system:midi_capture_1": ["ZynMidiRouter:dev0_in"],
    "ease-mpe:mpe_out": ["ZynMidiRouter:dev1_in"],
    "ZynMidiRouter:ch0_out": ["zynsmf:midi_in", "SYN-01:midi_in"],
    "ZynMidiRouter:ch1_out": ["zynsmf:midi_in", "Surge_XT-01:in"],
    "ZynMidiRouter:dev1_out": ["ZynMidiRouter:seq_in"],
    "zynseq:output": ["ZynMidiRouter:step_in"],
    "zynsmf:midi_out": ["ZynMidiRouter:seq_in"],
    "audio2midi:midi_out": ["ZynMidiRouter:dev2_in"],
    "SYN-01:out_l": ["zynmixer_chan:input_00a"],
    "SYN-01:cv_out_1": ["zynmod:cv_in_0"],
    "zynmixer_chan:output_00a": ["zynmixer_bus:input_00a"],
    "zynmixer_bus:output_00a": ["system:playback_1"],
}
DUET_PHYSICAL = ("system:midi_capture_1", "system:playback_1")


def all_routed(zmop, zmip):
    return 1


def test_the_graph_ends_at_physical_ports():
    m = mod()
    g = m.jack_client_graph(exclude=("zynmod",), route_from=all_routed, jclient=JackClient(DUET, DUET_PHYSICAL))
    assert "system" not in g.get("zynmixer_bus", set())
    reach = m.ModulationManager._reachable(g, "SYN-01")
    assert reach == {"SYN-01", "zynmixer_chan", "zynmixer_bus"}
    # the router's ports are nodes: an input reaches the outputs routed from it
    assert g["ZynMidiRouter:dev1_in"] >= {"ZynMidiRouter:ch0_out", "ZynMidiRouter:ch1_out"}
    assert g["ZynMidiRouter:ch0_out"] == {"zynsmf", "SYN-01"}
    assert g["ZynMidiRouter:dev1_out"] == {"ZynMidiRouter:seq_in"}
    # without the physical flag the old false path: the synth's audio => system => the router
    g = m.jack_client_graph(exclude=("zynmod",), route_from=all_routed, jclient=JackClient(DUET))
    assert "ZynMidiRouter:ch0_out" in m.ModulationManager._reachable(g, "SYN-01")


def test_router_routes_follow_the_zmops_inputs():
    m = mod()
    assert m.router_zmip_index("dev3_in") == 3 and m.router_zmip_index("seq_in") == 24
    assert m.router_zmip_index("step_in") == 25 and m.router_zmip_index("ctrl_in") == 27
    assert m.router_zmop_index("ch5_out") == 5 and m.router_zmop_index("dev0_out") == 19
    assert m.router_zmop_index("step_out") == 17 and m.router_zmop_index("mystery") is None
    routed = {(0, 1), (1, 1), (0, 24)}
    routes = m.router_routes(["ZynMidiRouter:dev1_in", "ZynMidiRouter:dev2_in", "ZynMidiRouter:x_in"],
                             ["ZynMidiRouter:ch0_out", "ZynMidiRouter:ch1_out", "ZynMidiRouter:y_out"],
                             lambda zmop, zmip: 1 if (zmop, zmip) in routed else 0)
    # (unknown ports: conservatively everything)
    assert routes["ZynMidiRouter:dev1_in"] == {"ZynMidiRouter:ch0_out", "ZynMidiRouter:ch1_out",
                                               "ZynMidiRouter:y_out"}
    assert routes["ZynMidiRouter:dev2_in"] == {"ZynMidiRouter:y_out"}
    assert len(routes["ZynMidiRouter:x_in"]) == 3


def duet_manager(manager, chains, route_from, extra=None):
    conns = dict(DUET)
    conns.update(extra or {})
    jc = JackClient(conns, DUET_PHYSICAL)
    manager.graph_fn = lambda: mod().jack_client_graph(exclude=("zynmod",), route_from=route_from, jclient=jc)
    inst, mc = chains
    inst.midi_in, inst.zmop_index = ["ZynMidiRouter:ch0_out"], 0


def test_no_false_loop_through_the_driver_or_the_router(world, manager, renderer, chains):
    """The Duet's refusal ("SYN-01 feeds ZynMidiRouter"): through the driver's ports (audio out,
    MIDI in) and through router inputs that aren't routed to the chain's zmop"""
    inst, mc = chains
    synth_cv_outputs(world, manager)
    # the synth's audio into audio2midi, whose MIDI the router doesn't route to the synth's chain (zmop 0)
    duet_manager(manager, chains, lambda zmop, zmip: 0 if zmip == 2 else 1,
                 {"SYN-01:out_r": ["audio2midi:input"]})
    manager.watch_sources()
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    assert renderer.expanders and manager.poly_refusal(1) == "", manager.poly_refusal(1)
    # a local MIDI note modulator reads the chain's zmop: still no loop
    assert manager._source_client(note.zm_sources[0]) == "ZynMidiRouter:ch0_out"


def test_a_real_loop_through_the_router_is_refused(world, manager, renderer, chains):
    inst, mc = chains
    # the synth's audio into audio2midi, routed to the synth's chain: a real loop
    duet_manager(manager, chains, all_routed, {"SYN-01:out_r": ["audio2midi:input"]})
    setup_poly(world, manager, chains)
    assert not renderer.expanders
    assert manager.poly_refusal(1).startswith("feedback loop: SYN-01 feeds ZynMidiRouter:ch0_out")
    # the synth's MIDI out (controller feedback) into the router's ctrl_in, routed to the chain
    duet_manager(manager, chains, lambda zmop, zmip: 1 if zmip == 27 else 0,
                 {"SYN-01:midi_out": ["ZynMidiRouter:ctrl_in"]})
    manager.poly_changed()
    assert not renderer.expanders and "feeds ZynMidiRouter:ch0_out" in manager.poly_refusal(1)
    # not routed to the chain: runs
    duet_manager(manager, chains, lambda zmop, zmip: 0 if zmip == 27 else 1,
                 {"SYN-01:midi_out": ["ZynMidiRouter:ctrl_in"]})
    manager.poly_changed()
    assert renderer.expanders and manager.poly_refusal(1) == ""


# ---------------------------------------------------------------------------
# The note ids (the note-ids design g5): the router's output ring of the chain's zmop
# ---------------------------------------------------------------------------

class RingRenderer(MPERenderer):
    """MPERenderer that takes the router's output rings"""

    def __init__(self, name="zynmod"):
        super().__init__(name)
        self.xrings, self.mrings = {}, {}

    def set_expander_ring(self, slot, ring, mode=1):
        if ring is None:
            self.xrings.pop(slot, None)
        else:
            self.xrings[slot] = (ring, mode)
        return 0

    def remove_expander(self, slot):
        super().remove_expander(slot)
        self.xrings.pop(slot, None)       # (zynmod gives the cursor back with the expander)

    def set_midi_in_ring(self, slot, ring):
        if ring is None:
            self.mrings.pop(slot, None)
        else:
            self.mrings[slot] = ring
        return 0


def test_the_expander_reads_its_chains_zmop_ring(world, manager, chains, zyncore):
    """Nothing between the zmop and the expander: the ring is its input (also with another chain's MIDI: through the
    zmop); MIDI tools, or another chain's MIDI past the zmop: paired with the port; per-note off: detached. A ZM modulator taking the chain's notes reads it too"""
    from zynlibs.zynmod import zynmod
    r = RingRenderer()
    manager.set_renderer(r)
    inst, mc = chains
    inst.zmop_index, inst.midi_in, inst.midi_slots, inst.midi_out = 3, ["ZynMidiRouter:ch3_out"], [], []
    zyncore.set_return("zmop_get_out_ring", lambda iz: 0x7F000000 + iz)
    setup_poly(world, manager, chains)
    assert r.xrings == {0: (0x7F000003, zynmod.RING_INPUT)}
    assert set(r.mrings.values()) == {0x7F000003}, "the Note modulator's chain input"
    inst.midi_slots = [["arp"]]
    manager.poly_changed()
    assert r.xrings == {0: (0x7F000003, zynmod.RING_PAIR)}
    inst.midi_slots = []
    from zynautoconnect import zynthian_autoconnect as zac
    mc.midi_out = [1]
    manager.poly_changed()
    assert r.xrings == {0: (0x7F000003, zynmod.RING_INPUT)}, "another chain's MIDI comes through the zmop (Q8)"
    zac.direct_chain_inputs.add(inst.chain_id)
    try:
        manager.poly_changed()
        assert r.xrings == {0: (0x7F000003, zynmod.RING_PAIR)}, "another chain's MIDI past the zmop: paired"
    finally:
        zac.direct_chain_inputs.discard(inst.chain_id)
    mc.midi_out = []
    manager.poly_changed()
    assert r.xrings == {0: (0x7F000003, zynmod.RING_INPUT)}
    inst.per_note = False
    manager.poly_changed()
    assert r.xrings == {} and not r.expanders


# ---------------------------------------------------------------------------
# A failed expander add (CI: "no MPE expander left" after clean_all + a rebuild)
# ---------------------------------------------------------------------------

class FlakyRenderer(MPERenderer):
    """zynmod's add_expander failing for a while: -3, its JACK ports not registered (PipeWire: the previous
    expander's port names are still taken until its client's notification thread has seen them go), or -1, no
    free slot (removed slots are zombies until the callback ran a table without them)"""

    def __init__(self, fails, code=-3):
        super().__init__()
        self.fails, self.code, self.adds = fails, code, 0

    def add_expander(self):
        self.adds += 1
        if self.fails > 0:
            self.fails -= 1
            return self.code
        return super().add_expander()


@pytest.mark.parametrize("code", [-1, -3])
def test_a_failed_expander_add_is_retried(world, manager, chains, code):
    from time import monotonic
    r = FlakyRenderer(fails=2, code=code)
    manager.set_renderer(r)
    inst, mc = chains
    inst.per_note = True
    manager.poly_changed()
    assert not r.expanders and manager.expander_of(1) is None
    assert manager.per_note_status(inst) == "starting"
    # the renderer polls try again (no other change comes: the scenario's build only waits); before the fix,
    # nothing did: no bindings, no expander, the Modulation thread idle
    now = monotonic()
    manager.poll_renderer(now + 1.5, force=True)
    assert r.adds == 2 and not r.expanders
    manager.poll_renderer(now + 3.0, force=True)
    assert r.adds == 3 and list(r.expanders) == [0]
    assert manager.expander_of(1) == 1 and inst.mpe_expander == 0
    assert manager.get_renderer_expander_routes() == ((1, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),)
    assert manager.per_note_status(inst) == "4 voices"
    # (made: nothing to retry; per-note off: no expander, nothing to retry)
    assert not manager._r_x_missing
    inst.per_note = False
    manager.poly_changed()
    assert not r.expanders and not manager._r_x_missing


def test_the_modulation_thread_stays_awake_while_an_expander_is_retried(world, manager, chains):
    from time import monotonic
    r = FlakyRenderer(fails=1)
    manager.set_renderer(r)
    started = []
    manager._start = lambda: started.append(True)
    inst, mc = chains
    inst.per_note = True
    manager.poly_changed()
    # (no bindings, no expander yet: without the retry the thread would idle)
    assert started and manager._renderer_wants_work() and not manager.bindings
    # soon, not only every RESYNC_TIME
    manager.poll_renderer(monotonic() + mod().EXPANDER_RETRY_TIME + 0.05, force=True)
    assert list(r.expanders) == [0]
