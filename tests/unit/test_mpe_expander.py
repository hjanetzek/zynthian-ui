"""The MPE expander in the modulation manager (docs/zynmod.md "MPE expander"): the engines' MPE flag
and init_MPE; a poly modulation chain attached to an instrument chain configured into the renderer
(an expander with its voices, the chain's LFO/Random/Note modulators following it, MIDI CC and LV2
modulators mono, the routes through it, the chain's zmop on all channels) and taken out again; the
synth's per-voice targets (offered with the expander only, renderer sources only, path renderer-mpe);
reductions for mono targets; the loop check; the state round trip; the strip's voice mode; the
fallback without expander support; autoconnect's routes.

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


class InstrumentChain:
    """An instrument chain stand-in: its synth (the ring world's processor 2), the MPE flag"""

    def __init__(self, proc, chain_id=1, mpe=True):
        self.chain_id = chain_id
        self.synth_slots = [[proc]]
        self.mpe = mpe
        self.mpe_expander = None
        self.modulation_proc = None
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

    def set_mpe_expander(self, mcid):
        self.mpe_expander = mcid
        self.expander_calls.append(mcid)


def poly_chain(chain_id=7, target=1, voices=4, poly=True, legato=False, hold=False):
    mm = types.SimpleNamespace(id=99, strip_amount=1.0, strip_hold=hold, strip_poly=poly, poly_chain_id=target,
                               strip_voices=voices, strip_legato=legato)
    return types.SimpleNamespace(chain_id=chain_id, midi_chan=None, zmop_index=None, midi_in=[],
                                 modulation_proc=mm, is_modulation=lambda: True, synth_slots=[])


@pytest.fixture
def renderer(manager):
    r = MPERenderer()
    manager.set_renderer(r)
    return r


@pytest.fixture
def chains(world):
    synth = world.chain_manager.processors[2]
    synth.get_jackname = lambda *a: "SYN-01"
    inst = InstrumentChain(synth)
    pc = poly_chain()
    world.chain_manager.chains = {1: inst, 7: pc}
    world.chain_manager.get_chain = lambda cid: world.chain_manager.chains.get(cid)
    return inst, pc


def setup_poly(world, manager, chains):
    inst, pc = chains
    lfo = zm_proc(world, "LFO", 50, pc)
    rnd = zm_proc(world, "Random", 51, pc)
    note = zm_proc(world, "Note", 52, pc)
    cc = zm_proc(world, "CC", 53, pc)
    manager.poly_changed()
    return lfo, rnd, note, cc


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


def test_init_mpe_uses_the_flag_and_leaves_the_zone_to_an_expander(zyncore):
    from zyngine.zynthian_chain import zynthian_chain
    from zyngine.zynthian_processor import zynthian_processor
    chain = zynthian_chain(1, 0xffff)
    chain.set_zmop_index(3)
    proc = zynthian_processor("JV/Thing", {"TYPE": "MIDI Synth", "NAME": "Thing", "TITLE": "", "CAT": "",
                                           "URL": "https://github.com/hjanetzek/amyx/dsp/modal_res_synth"})
    chain.synth_slots = [[proc]]
    zyncore.log.clear()
    chain.init_MPE()
    mcm = [args for name, args in zyncore.log if name == "zmop_send_ccontrol_change"]
    assert mcm == [(3, 0, 0x65, 0), (3, 0, 0x64, 6), (3, 0, 6, 15)]
    # an engine without the flag: nothing
    proc.eng_info["URL"] = "urn:other"
    zyncore.log.clear()
    chain.init_MPE()
    assert not [1 for name, _ in zyncore.log if name == "zmop_send_ccontrol_change"]
    # an expander: the zmop passes all channels, init_MPE leaves the zone to it; back: the chain's channel
    proc.eng_info["URL"] = "https://github.com/hjanetzek/amyx/dsp/modal_res_synth"
    chain.midi_chan = 4
    zyncore.log.clear()
    chain.set_mpe_expander(7)
    assert ("zmop_set_midi_chan_all", (3,)) in zyncore.log
    zyncore.log.clear()
    chain.init_MPE()
    assert not [1 for name, _ in zyncore.log if name == "zmop_send_ccontrol_change"]
    chain.set_mpe_expander(None)
    names = [name for name, _ in zyncore.log]
    assert "zmop_reset_midi_chans" in names and ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    assert [args for name, args in zyncore.log if name == "zmop_send_ccontrol_change"][-1] == (3, 0, 6, 0)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_a_poly_chain_is_an_expander_in_its_chains_midi_path(world, manager, renderer, chains):
    inst, pc = chains
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    assert list(renderer.expanders) == [0]
    assert renderer.expanders[0]["params"] == {"voices": 4, "legato": 0}
    # LFO, Random and Note follow its voices, the MIDI CC stays mono
    zslot = {p.id: manager._r_zm[p.id][0] for p in (lfo, rnd, note, cc)}
    assert {renderer.zm_exp.get(zslot[p.id]) for p in (lfo, rnd, note)} == {0}
    assert renderer.zm_exp.get(zslot[cc.id], -1) == -1
    assert manager.is_poly_source(manager.get_source("zm:50:out")) and not manager.is_poly_source(
        manager.get_source("zm:53:out"))
    # the routes autoconnect makes, the chain's flag
    assert manager.get_renderer_expander_routes() == ((1, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),)
    assert inst.mpe_expander == 7 and manager.expander_of(1) == 7
    # the voice count: the renderer's at once
    pc.modulation_proc.strip_voices = 2
    manager.poly_changed()
    assert renderer.expanders[0]["params"]["voices"] == 2
    # mono again: the expander goes, the modulators are mono, the chain's own routes
    pc.modulation_proc.strip_poly = False
    manager.poly_changed()
    assert not renderer.expanders and inst.mpe_expander is None
    assert manager.get_renderer_expander_routes() == ()
    assert {renderer.zm_exp[zslot[p.id]] for p in (lfo, rnd, note)} == {-1}
    assert not manager.is_poly_source(manager.get_source("zm:50:out"))


def test_no_expander_for_a_chain_without_mpe_or_a_second_poly_chain(world, manager, renderer, chains):
    inst, pc = chains
    inst.mpe = False
    setup_poly(world, manager, chains)
    assert not renderer.expanders
    inst.mpe = True
    second = poly_chain(chain_id=8)
    world.chain_manager.chains[8] = second
    manager.poly_changed()
    # one expander per instrument chain: the first modulation chain's
    assert list(manager._r_exp) == [7]
    assert [cid for cid, _ in manager.mpe_chains()] == [1]


def test_per_voice_targets_with_the_expander_only(world, manager, renderer, chains):
    inst, pc = chains
    synth = inst.synth_slots[0][0]
    assert manager.mpe_targets_of(synth) == []
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    targets = manager.mpe_targets_of(synth)
    assert [z.symbol for z in targets] == ["mpe:pitch", "mpe:pressure", "mpe:timbre"]
    assert [z.name for z in targets] == ["MPE pitch", "MPE pressure", "MPE timbre (CC74)"]
    pitch = targets[0]
    assert (pitch.value_min, pitch.value_max, pitch.value) == (-12.0, 12.0, 0.0)
    assert targets[2].value == pytest.approx(64 / 127)
    # a poly LFO => MPE pitch: the renderer's per-voice target and binding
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
    # the expander goes: the binding stays, dormant with its reason
    pc.modulation_proc.strip_poly = False
    manager.poly_changed()
    path = manager.binding_path(b)
    assert path[0] == mod().PATH_MPE and path[1] == "" and "no MPE expander" in path[2]
    assert not [t for t in renderer.targets.values() if "exp" in t]


def test_per_voice_targets_take_the_renderers_sources_only(world, manager, renderer, chains):
    from tests.unit.zm_helpers import lfo_source
    inst, pc = chains
    setup_poly(world, manager, chains)
    pitch = manager.mpe_target(2, "pitch")
    src = lfo_source(manager, "py")     # a Python source
    assert manager.add_binding(src.id, pitch) is None
    assert "renderer's sources" in manager.last_refusal


def test_mono_targets_read_a_poly_source_through_a_reduction(world, manager, renderer, chains):
    setup_poly(world, manager, chains)
    b = manager.add_binding("zm:52:velocity", ctl(world, 2, "cutoff"), depth=0.5)
    slot = manager._r_bindings[("zm:52:velocity", 2, "cutoff")][0]
    assert slot not in renderer.reduce                  # "last": the default
    manager.set_binding_reduce(b, "max")
    slot = manager._r_bindings[("zm:52:velocity", 2, "cutoff")][0]
    assert renderer.reduce[slot] == "max"
    assert b.get_state()["reduce"] == "max"
    assert mod().ModulationBinding.from_state(b.get_state()).reduce == "max"
    manager.set_binding_reduce(b, "bogus")
    assert b.reduce == "last" and "reduce" not in b.get_state()


def test_state_round_trip(world, manager, renderer, chains):
    setup_poly(world, manager, chains)
    pitch = manager.mpe_target(2, "pitch")
    manager.add_binding("zm:50:out", pitch, depth=0.2)
    pitch.set_value(-2.0)
    b = manager.add_binding("zm:52:gate", ctl(world, 2, "res"), depth=0.25)
    manager.set_binding_reduce(b, "sum")
    state = manager.get_state()
    assert state["mpe_bases"] == {"2:pitch": -2.0}
    assert {"source": "zm:50:out", "target": [2, "mpe:pitch"], "depth": 0.2} in state["bindings"]
    assert any(s.get("reduce") == "sum" for s in state["bindings"])
    manager.reset()
    assert not manager.bindings
    manager.set_state(state)
    assert manager.mpe_target(2, "pitch").value == -2.0
    assert {(x.symbol, x.reduce) for x in manager.bindings} == {("mpe:pitch", "last"), ("res", "sum")}
    remapped = mod().ModulationManager.remap_state(state, {2: 12, 50: 60, 52: 62})
    assert remapped["mpe_bases"] == {"12:pitch": -2.0}
    assert {"source": "zm:60:out", "target": [12, "mpe:pitch"], "depth": 0.2} in remapped["bindings"]


def test_a_synth_feeding_the_renderers_sources_is_refused(world, manager, renderer, chains, graph):
    graph.update({"SYN-01": {"ZynMidiRouter"}})       # (a synth sending controller feedback to the router)
    setup_poly(world, manager, chains)
    assert not renderer.expanders
    assert "feedback loop" in manager.poly_refusal(7)
    graph.clear()
    manager.poly_changed()
    assert renderer.expanders and manager.poly_refusal(7) == ""


def test_the_graph_model_shows_mpe_targets(world, manager, renderer, chains):
    from zyngui import zynthian_mod_graph as mg
    setup_poly(world, manager, chains)
    manager.add_binding("zm:50:out", manager.mpe_target(2, "pitch"), depth=0.1)
    world.chain_manager.chains = dict(world.chain_manager.chains)
    g = mg.build_mod_graph(manager, world.chain_manager)
    e = g.edges_of_target((2, "mpe:pitch"))[0]
    assert (e.path, e.latency, e.state) == ("renderer-mpe", "exact", "active")
    assert g.target((2, "mpe:pitch")).name == "MPE pitch"


def test_pickers_offer_mpe_targets(world, manager, renderer, chains):
    from zyngui import zynthian_modulation_ui as mui
    inst, pc = chains
    setup_poly(world, manager, chains)
    synth = inst.synth_slots[0][0]
    choices = {p.id: [z.symbol for z in zs] for p, zs in mui.target_choices([synth], manager,
                                                                             manager.get_source("zm:50:out"))}
    assert {"mpe:pitch", "mpe:pressure", "mpe:timbre"} <= set(choices[2])


# ---------------------------------------------------------------------------
# Fallback, the strip, autoconnect
# ---------------------------------------------------------------------------

def test_without_expander_support_poly_isnt_offered(world, manager, chains):
    r = ZMRenderer()            # (a library without expanders)
    manager.set_renderer(r)
    setup_poly(world, manager, chains)
    assert not manager.poly_supported() and manager.poly_configs() == {}
    assert manager._r_exp == {} and manager.get_renderer_expander_routes() == ()
    # no renderer at all
    manager.stop_renderer()
    assert not manager.poly_supported()


def test_the_strip_offers_the_voice_mode_with_expander_support(world, manager, renderer, chains):
    from zyngine.zynthian_engine_modulation_strip import zynthian_engine_modulation_strip
    from zyngine.zynthian_processor import zynthian_processor
    eng = zynthian_engine_modulation_strip(world)
    proc = zynthian_processor("MM", {"TYPE": "Modulator", "NAME": "Modulation Strip", "TITLE": "", "CAT": ""}, 99)
    proc.chain_id = 7
    proc.set_engine(eng)
    assert list(proc.get_ctrl_screens()) == ["Modulation strip", "Voices"]
    ctrls = proc.controllers_dict
    assert ctrls["poly_chain"].labels == ["none", "Modal"] and ctrls["poly_chain"].not_automatic
    calls = []
    manager.poly_changed = lambda strip=None: calls.append(strip)
    ctrls["poly_chain"].set_value(1, True)
    ctrls["voice_mode"].set_value(1, True)
    ctrls["voices"].set_value(6, True)
    assert proc.poly_chain_id == 1 and proc.strip_poly and proc.strip_voices == 6 and calls
    # the attached chain is the processor's own state (the list's index isn't stored)
    assert eng.get_processor_state(proc) == {"poly_chain": 1}
    eng.set_processor_state(proc, {"poly_chain": 5})
    assert proc.poly_chain_id == 5 and ctrls["poly_chain"].labels[-1] == "Chain 5 (no MPE)"
    # without expander support: no voices page
    manager.stop_renderer()
    proc.refresh_controllers()
    assert list(proc.get_ctrl_screens()) == ["Modulation strip"]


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


def test_an_envelope_in_a_poly_chain_runs_per_voice(world, manager, renderer, chains):
    inst, pc = chains
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    env = zm_proc(world, "Envelope", 54, pc)
    manager.poly_changed()
    assert renderer.zm_exp.get(manager._r_zm[env.id][0]) == 0
    assert manager.is_poly_source(manager.get_source("zm:54:out"))
