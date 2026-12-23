"""Note ids phase 3, the Python side (zynthian-stuff research/2026-12-22-note-ids-design.md "Phase 3"):

- chain-to-chain MIDI through the router (Q8, docs/architecture.md "Chain-to-chain MIDI"): the return stages of the
  chains fed by chains (one above their sources'), the chain return routes, a staged chain's input port, the sources'
  outputs to the stages' inputs, the fallback past the zmop; the state keeps the router port;
- ZM Arp's rings (its input from its chain's zmop, its output to the chain return);
- the MPE zone per device (lower / upper / both / auto) and the per-device "Repeated key" override;
- the chain's per-note options "Notes from MIDI tools" (follow) and the MPE input zone, saved and given to the
  expander; which tools make the notes (ZM Arp or LV2)."""

from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac


class Chain(SimpleNamespace):
    def __init__(self, cid, zmop=None, midi_out=(), midi_slots=()):
        super().__init__(chain_id=cid, zmop_index=zmop, midi_out=list(midi_out), midi_slots=[list(s) for s in midi_slots],
                         midi_in=[f"ZynMidiRouter:ch{zmop}_out"] if zmop is not None else [], rebuilt=0)

    def _rebuild_midi_routes(self):
        self.rebuilt += 1


class Proc(SimpleNamespace):
    pass


@pytest.fixture
def stage_env(zyncore, monkeypatch):
    stages = {}
    zyncore.set_return("zmop_get_return_stage", lambda iz: stages.get(iz, 0))
    zyncore.set_return("zmop_set_return_stage", lambda iz, st: stages.__setitem__(iz, st) or 1)
    zyncore.set_return("zmip_get_chain_index", lambda iz: 29 + iz)
    zyncore.set_return("zmip_set_chain_ring", lambda iz, ring: 0)
    zyncore.set_return("zmop_get_out_ring", lambda iz: 0x7F000000 + iz)
    monkeypatch.setattr(zac, "lib_zyncore", zyncore)
    monkeypatch.setattr(zac, "_chain_return_routes", {})
    monkeypatch.setattr(zac, "_tool_rings", {})
    monkeypatch.setattr(zac, "_tool_rings_seen", {})
    monkeypatch.setattr(zac, "chain_return_stage", {})
    monkeypatch.setattr(zac, "direct_chain_inputs", set())

    def run(chains):
        cm = SimpleNamespace(chains={c.chain_id: c for c in chains}, processors={})
        monkeypatch.setattr(zac, "chain_manager", cm)
        zac.update_chain_returns()
        return stages
    return run


def routes_set(zyncore):
    return {(a, b): v for a, b, v in zyncore.calls_to("zmop_set_route_from")}


def test_a_chain_fed_by_a_chain_gets_a_stage_and_the_chain_return_route(stage_env, zyncore):
    arp, inst = Chain(1, zmop=0, midi_out=[2]), Chain(2, zmop=1)
    stages = stage_env([arp, inst])
    assert stages == {1: 1} and zac.chain_return_stage == {1: 0, 2: 1}
    assert routes_set(zyncore) == {(1, 29 + 0): 1}, "the destination zmop routed from the source's chain return"
    assert inst.midi_in == ["ZynMidiReturn1:ch1_out"] and inst.rebuilt == 1, "its input: its stage's port"
    assert arp.midi_in == ["ZynMidiRouter:ch0_out"]
    assert zac.chain_return_port(inst, arp) == "ZynMidiReturn1:ch0_in"
    assert zac.chain_return_port(arp, inst) is None
    assert not zac.direct_chain_inputs


def test_a_chain_of_chains_gets_one_stage_more_and_the_route_goes_when_the_link_does(stage_env, zyncore):
    a, b, c = Chain(1, zmop=0, midi_out=[2]), Chain(2, zmop=1, midi_out=[3]), Chain(3, zmop=2)
    stages = stage_env([a, b, c])
    assert stages == {1: 1, 2: 2} and c.midi_in == ["ZynMidiReturn2:ch2_out"]
    zyncore.log.clear()
    b.midi_out = []
    stage_env([a, b, c])
    assert stages[2] == 0 and c.midi_in == ["ZynMidiRouter:ch2_out"]
    assert routes_set(zyncore) == {(2, 29 + 1): 0}, "the old route removed"


def test_a_source_without_a_zmop_is_connected_past_the_zmop(stage_env):
    audio, inst = Chain(1, zmop=None, midi_out=[2]), Chain(2, zmop=1)
    stages = stage_env([audio, inst])
    assert stages.get(1, 0) == 0 and 2 in zac.direct_chain_inputs


def test_too_deep_falls_back_past_the_zmop(stage_env):
    chains = [Chain(i + 1, zmop=i, midi_out=[i + 2]) for i in range(5)] + [Chain(6, zmop=5)]
    stage_env(chains)
    assert zac.chain_return_stage[5] == 4 and zac.chain_return_stage[6] == 0
    assert 6 in zac.direct_chain_inputs


def test_zm_arp_rings(stage_env):
    """A ZM Arp as a chain's first MIDI tool reads the chain's zmop ring; as its last its ring goes to the router's
    chain return (zmip_set_chain_ring)"""
    rings = {}
    arp = Proc(id=7, eng_code="ZA", engine=SimpleNamespace(set_input_ring=lambda r: rings.__setitem__("in", r),
                                                           output_ring=lambda: 0xA000))
    src = Chain(1, zmop=3, midi_out=[2], midi_slots=[[arp]])
    stage_env([src, Chain(2, zmop=4)])
    assert rings["in"] == 0x7F000003
    assert zac.chain_tool_ring(src) == 0xA000
    assert (3, 0xA000) in zac.lib_zyncore.calls_to("zmip_set_chain_ring")
    lv2 = Proc(id=8, eng_code="JV/x", engine=None)
    assert zac.chain_tool_ring(Chain(3, zmop=5, midi_slots=[[arp], [lv2]])) is None, "not the last tool"


def test_the_state_keeps_the_router_port():
    from zyngine.zynthian_state_manager import RETURN_CHAIN_OUT_RE, zynthian_state_manager as SM
    assert RETURN_CHAIN_OUT_RE.sub(r"ZynMidiRouter:ch\1_out", "ZynMidiReturn2:ch5_out") == "ZynMidiRouter:ch5_out"
    chain = SimpleNamespace(chain_id=1, zmop_index=5)
    assert SM.fix_chain_router_midi_in(chain, ["ZynMidiReturn1:ch5_out"]) == ["ZynMidiRouter:ch5_out"]


# The MPE zone per device, the repeated key per device --------------------------------------------------------------

@pytest.fixture
def device(zyncore, monkeypatch):
    monkeypatch.setattr(zac, "lib_zyncore", zyncore)
    monkeypatch.setattr(zac, "devices_in", [SimpleNamespace(aliases=["Keys", "Keys"])])
    monkeypatch.setattr(zac, "mpe_device_uids", {"Keys": True})
    monkeypatch.setattr(zac, "mpe_zone_uids", {})
    monkeypatch.setattr(zac, "repeat_key_uids", {})
    monkeypatch.setattr(zac, "_repeat_key_applied", {})
    monkeypatch.setattr(zac, "max_num_devs", 1)
    monkeypatch.setattr(zac, "request_midi_connect", lambda *a, **k: None)
    monkeypatch.setattr(zac, "update_midi_in_dev_mode", lambda *a: None)
    return zyncore


@pytest.mark.parametrize("zone, zones, auto", [("lower", (15, 0), 0), ("upper", (0, 15), 0), ("both", (7, 7), 0),
                                               ("auto", (15, 0), 1)])
def test_a_devices_zone_layout(device, zone, zones, auto):
    assert zac.set_mpe_device_zone(0, zone)
    assert device.calls_to("zmip_set_mpe_zones")[-1] == (0,) + zones
    assert device.calls_to("zmip_set_mpe_auto")[-1] == (0, auto)
    assert zac.get_mpe_device_zone(0) == zone
    assert ("Keys" in zac.mpe_zone_uids) == (zone != "lower"), "the default isn't stored"


def test_a_device_off_has_no_zone(device):
    zac.mpe_device_uids["Keys"] = False
    zac.set_mpe_zone_uid("Keys", "upper")
    zac.apply_mpe_device(0)
    assert device.calls_to("zmip_set_mpe_zones")[-1] == (0, 0, 0)


def test_the_repeated_key_override_goes_to_the_renderer(device, monkeypatch):
    got = {}
    renderer = SimpleNamespace(set_source_repeat=lambda zmip, mode: got.__setitem__(zmip, mode))
    monkeypatch.setattr(zac, "state_manager", SimpleNamespace(modulation=SimpleNamespace(renderer=renderer)))
    assert zac.set_repeat_key(0, "retrigger")
    assert got == {0: "retrigger"} and zac.get_repeat_key_uid("Keys") == "retrigger"
    got.clear()
    zac.apply_repeat_keys()
    assert got == {}, "changes only"
    zac.set_repeat_key(0, "chain")
    assert got == {0: "chain"} and "Keys" not in zac.repeat_key_uids


# The chain's per-note options ---------------------------------------------------------------------------------------

def test_follow_and_the_mpe_zone_round_trip_in_the_per_note_state():
    from zyngine.zynthian_chain import zynthian_chain
    chain = zynthian_chain.__new__(zynthian_chain)
    chain.per_note = True
    chain.per_note_voices = 4
    chain.per_note_legato = chain.per_note_retrigger = False
    chain.per_note_follow_tool_notes = True
    chain.mpe_input = True
    chain.mpe_input_zone = "upper"
    chain.per_note_bend_range = chain.PER_NOTE_BEND_RANGE
    chain.per_note_master_bend_range = chain.PER_NOTE_MASTER_BEND_RANGE
    chain.per_note_release = chain.PER_NOTE_RELEASE
    state = chain.get_per_note_state()
    assert state["tool_notes"] == "follow" and state["mpe_zone"] == "upper"
    other = zynthian_chain.__new__(zynthian_chain)
    other.mpe_input = True
    other.zmop_index = None
    other.set_per_note_state(state)
    assert other.per_note_follow_tool_notes and other.mpe_input_zone == "upper"
    other.set_per_note_state({"voices": 4})
    assert not other.per_note_follow_tool_notes and other.mpe_input_zone == "lower"


def test_which_tools_make_the_notes():
    from zyngine.zynthian_modulation import ModulationManager
    arp = Proc(eng_code="ZA")
    lv2 = Proc(eng_code="JV/arp")
    inst = Chain(2, zmop=1)
    src = Chain(1, zmop=0, midi_out=[2], midi_slots=[[arp]])
    mod = ModulationManager.__new__(ModulationManager)
    chains = {1: src, 2: inst}
    mod._chains = lambda: chains
    assert ModulationManager.tool_notes_source(mod, inst) == "zm_arp"
    src.midi_slots = [[arp], [lv2]]
    assert ModulationManager.tool_notes_source(mod, inst) == "lv2"
    src.midi_slots = []
    assert ModulationManager.tool_notes_source(mod, inst) is None


def test_the_mpe_input_zone_is_the_expanders_input_mode():
    from zyngine.zynthian_modulation import MPE_INPUT_MODES
    from zynlibs.zynmod import zynmod
    assert {z: zynmod.EXP_INPUT[m] for z, m in MPE_INPUT_MODES.items()} == {"lower": 2, "upper": 3, "both": 4,
                                                                            "auto": 0}


def test_the_zm_arp_engine_entry():
    from zyngine.zynthian_engine_zm_arp import arp_engine_entry, RATE_STEPS, RATE_LABELS
    e = arp_engine_entry()
    assert e["TYPE"] == "MIDI Tool" and e["BUILTIN"] and len(RATE_STEPS) == len(RATE_LABELS)
