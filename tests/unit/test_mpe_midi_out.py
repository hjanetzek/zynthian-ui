"""Per-note modulation on a MIDI-out chain (docs/zynmod.md "External MPE devices"): the MPE expander
between the chain and its MIDI output devices, the device's per-voice targets (an MPEDevice pseudo
processor), the bend ranges sent to the device, autoconnect, the state"""

import types

import pytest

from tests.unit.test_modulation import mod
from tests.unit.test_mpe_expander import MPERenderer, mod_chain
from tests.unit.test_modulation_renderer_zm import world, graph, manager  # noqa: F401 (fixtures)
from tests.unit.test_zm_modulators import zm_proc


class MidiOutChain:
    """A MIDI-out chain stand-in: no synth, no mixer strip, its MIDI to a device"""

    def __init__(self, chain_id=3):
        self.chain_id = chain_id
        self.synth_slots = []
        self.midi_slots = []
        self.midi_in = [f"ZynMidiRouter:ch{chain_id}_out"]
        self.midi_out = ["USB-MPE"]
        self.mpe_expander = None
        self.modulation_proc = None
        self.per_note = False
        self.per_note_voices = None
        self.per_note_legato = False
        self.per_note_retrigger = False
        self.per_note_bend_range = 48
        self.per_note_master_bend_range = 2
        self.mpe_input = False

    def is_synth(self):
        return False

    def is_mpe(self):
        return False

    def is_midi_out(self):
        return True

    def get_title(self):
        return "MPE out"

    def get_name(self):
        return "MPE out"

    def get_per_note_voices(self):
        return self.per_note_voices or 15

    def set_mpe_expander(self, slot):
        self.mpe_expander = slot


@pytest.fixture
def renderer(manager):
    r = MPERenderer()
    manager.set_renderer(r)
    return r


@pytest.fixture
def out_chain(world):
    chain = MidiOutChain()
    world.chain_manager.chains = {3: chain, 7: mod_chain()}
    world.chain_manager.get_chain = lambda cid: world.chain_manager.chains.get(cid)
    return chain


def per_note_on(world, manager, chain, **settings):
    env = zm_proc(world, "Envelope", 60, chain)
    lanes = zm_proc(world, "Lanes", 61, chain)
    chain.per_note = True
    for k, v in settings.items():
        setattr(chain, k, v)
    manager.poly_changed()
    return env, lanes


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------

def midi_out_chain():
    from zyngine.zynthian_chain import zynthian_chain
    chain = zynthian_chain(2, 5)
    chain.set_zmop_index(4)
    chain.midi_out = ["USB-MPE"]
    return chain


def test_a_midi_out_chain_takes_per_note_with_device_defaults(zyncore):
    chain = midi_out_chain()
    assert chain.is_midi_out() and chain.takes_per_note()
    assert chain.get_per_note_voices() == 15
    assert (chain.per_note_bend_range, chain.per_note_master_bend_range) == (48, 2)
    # the bend ranges are stored when not MPE's defaults
    chain.set_per_note_state({"voices": None})
    assert chain.get_state()["per_note"] == {"voices": None}
    chain.set_per_note_state({"voices": 8, "bend_range": 24, "master_bend_range": 12})
    assert chain.get_state()["per_note"] == {"voices": 8, "bend_range": 24, "master_bend_range": 12}
    chain.set_per_note_state({"voices": 8, "bend_range": "x", "master_bend_range": 500})
    assert (chain.per_note_bend_range, chain.per_note_master_bend_range) == (48, 96)
    # not an MPE input chain without the expander (the device isn't known to take MPE), on all channels too
    chain.midi_chan = 0xFFFF
    chain.set_per_note_state(None)
    assert not chain.takes_mpe_input()
    # a mixer strip or a synth: not a MIDI-out chain
    chain.synth_slots = [[types.SimpleNamespace(eng_code="JV/x", eng_info={})]]
    assert not chain.is_midi_out()


def test_the_chain_manager_sets_the_bend_ranges(zyncore):
    from zyngine.zynthian_chain_manager import zynthian_chain_manager as CM
    chain = midi_out_chain()
    calls = []
    cm = types.SimpleNamespace(chains={2: chain}, _UNSET=CM._UNSET, _per_note_changed=lambda c: calls.append(c))
    assert CM.set_chain_per_note(cm, 2, on=True, bend_range=24)
    assert chain.per_note and chain.per_note_bend_range == 24 and chain.per_note_master_bend_range == 2
    assert CM.set_chain_per_note(cm, 2, master_bend_range=7)
    assert (chain.per_note_bend_range, chain.per_note_master_bend_range) == (24, 7)
    # off: the ranges stay for the next time
    assert CM.set_chain_per_note(cm, 2, on=False)
    assert not chain.per_note and (chain.per_note_bend_range, chain.per_note_master_bend_range) == (24, 7)
    assert CM.set_chain_per_note(cm, 2, on=True)
    assert chain.get_per_note_state() == {"voices": None, "bend_range": 24, "master_bend_range": 7}


# ---------------------------------------------------------------------------
# The expander and the device's targets
# ---------------------------------------------------------------------------

def test_the_expander_plays_the_device_and_tells_it_the_ranges(world, manager, renderer, out_chain):
    started = []
    manager._start = lambda: started.append(True)
    env, lanes = per_note_on(world, manager, out_chain, per_note_bend_range=24)
    assert list(renderer.expanders) == [0]
    assert renderer.expanders[0]["params"] == {"voices": 15, "legato": 0, "input": "plain", "bend_range": 24.0,
                                               "master_bend_range": 2.0, "send_bend": 1, "repeat": 0, "tool_notes": 0,
                                               "release_ms": 500.0, "note_ends": 0, "choke": 0}
    assert out_chain.mpe_expander == 0
    # the tick runs (its renderer polls run the gc: a device replugged gets the setup), with no binding too
    assert not manager.bindings and started
    # the chain's Envelope and Lanes run per voice
    assert renderer.zm_exp[manager._r_zm[60][0]] == 0 and renderer.zm_exp[manager._r_zm[61][0]] == 0
    assert manager.get_renderer_expander_routes() == ((3, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),)
    # a range change: the expander's parameter (the renderer sends the setup again)
    out_chain.per_note_master_bend_range = 12
    manager.poly_changed()
    assert renderer.expanders[0]["params"]["master_bend_range"] == 12.0
    # off: the expander goes
    out_chain.per_note = False
    manager.poly_changed()
    assert renderer.expanders == {} and out_chain.mpe_expander is None


def test_the_devices_per_voice_targets(world, manager, renderer, out_chain):
    env, lanes = per_note_on(world, manager, out_chain)
    dev = manager.per_note_processor(out_chain)
    assert dev is not None and dev.id == mod().mpe_device_id(3) == -1003 and dev.chain is out_chain
    assert manager._processor(-1003) is dev and manager.per_note_processor(out_chain) is dev
    targets = manager.mpe_targets_of(dev)
    assert [z.symbol for z in targets] == ["mpe:pitch", "mpe:pressure", "mpe:timbre"]
    # Envelope => pressure, lane 1 => timbre: per voice on the device's expander
    b1 = manager.add_binding("zm:60:out", targets[1], depth=1.0)
    b2 = manager.add_binding("zm:61:lane1", targets[2], depth=0.5)
    assert b1 is not None and b2 is not None
    t1 = manager._r_mtargets[(-1003, "mpe:pressure")][0]
    t2 = manager._r_mtargets[(-1003, "mpe:timbre")][0]
    assert (renderer.targets[t1]["exp"], renderer.targets[t1]["dim"]) == (0, 1)
    assert (renderer.targets[t2]["dim"], renderer.targets[t2]["cc"]) == (2, 74)
    assert manager.binding_path(b1) == (mod().PATH_MPE, mod().LATENCY_EXACT, "")
    assert {b.proc_id for b in manager.get_bindings(chain_id=3)} == {-1003}
    # the chain removed: the device's targets and bindings go
    manager.remove_mpe_device(3)
    assert not [b for b in manager.bindings if b.proc_id == -1003]
    assert not [k for k in manager.mpe_targets if k[0] == -1003]


def test_no_device_for_other_chains(world, manager, renderer, out_chain):
    assert manager.mpe_device(None) is None
    assert manager.mpe_device(mod_chain()) is None
    assert manager._processor(-3) is None    # (the global processors' ids aren't devices)
    assert mod().mpe_device_chain_id(-3) is None and mod().mpe_device_chain_id(-1007) == 7


def test_the_devices_bindings_round_trip(world, manager, renderer, out_chain):
    per_note_on(world, manager, out_chain)
    pressure = manager.mpe_target(-1003, "pressure")
    manager.add_binding("zm:60:out", pressure, depth=0.8)
    pressure.set_value(0.1)
    state = manager.get_state()
    assert {"source": "zm:60:out", "target": [-1003, "mpe:pressure"], "depth": 0.8} in state["bindings"]
    assert state["mpe_bases"] == {"-1003:pressure": 0.1}
    manager.reset()
    manager.set_state(state)
    assert [(b.proc_id, b.symbol) for b in manager.bindings] == [(-1003, "mpe:pressure")]
    assert manager.mpe_target(-1003, "pressure").value == pytest.approx(0.1)
    assert (-1003, "mpe:pressure") in manager._r_mtargets
    # an imported chain: its device by the chain's new id (the state manager adds it to the map)
    remapped = mod().ModulationManager.remap_state(state, {"60": 70, str(mod().mpe_device_id(3)): mod().mpe_device_id(5)})
    assert {"source": "zm:70:out", "target": [-1005, "mpe:pressure"], "depth": 0.8} in remapped["bindings"]
    assert remapped["mpe_bases"] == {"-1005:pressure": 0.1}


def test_a_device_chain_without_expander_support(world, manager, out_chain):
    out_chain.per_note = True
    manager.poly_changed()
    assert manager.poly_configs() == {}
    assert manager.poly_refusal(3) == "needs the modulation renderer (zynmod)"


# ---------------------------------------------------------------------------
# Autoconnect
# ---------------------------------------------------------------------------

class Jack:
    """Ports: the device's input "usb:mpe_in" (alias "USB-MPE"), the router's chain and device outputs"""

    outputs = {"ZynMidiRouter:ch3_out", "ZynMidiRouter:dev0_out", "jalv-arp:out", "zynmod:mpe_out_0"}

    def get_ports(self, name="", is_midi=False, is_output=False, is_input=False):
        import re
        if is_input:
            return [types.SimpleNamespace(name="usb:mpe_in")] if re.search(name, "usb:mpe_in") else []
        return [types.SimpleNamespace(name=p) for p in sorted(self.outputs) if re.search(name, p)]

    def get_port_by_name(self, name):
        if name == "USB-MPE":
            return types.SimpleNamespace(name="usb:mpe_in", is_midi=True, is_input=True)
        raise Exception("no port")


def autoconnect(monkeypatch, chain, routes):
    from zynautoconnect import zynthian_autoconnect as zac
    monkeypatch.setattr(zac, "jclient", Jack(), raising=False)
    monkeypatch.setattr(zac, "chain_manager", types.SimpleNamespace(
        get_chain=lambda cid: chain if cid == 3 else None,
        get_chain_midi_routing=lambda cid: chain.midi_routes if cid == 3 else {}), raising=False)
    monkeypatch.setattr(zac, "state_manager", types.SimpleNamespace(
        modulation=types.SimpleNamespace(get_renderer_expander_routes=lambda: routes)), raising=False)
    return zac


@pytest.mark.parametrize("tools", [False, True])
def test_autoconnect_routes_the_device_through_the_expander(monkeypatch, tools):
    chain = MidiOutChain()
    chain.midi_out = ["USB-MPE", 5]
    src = "jalv-arp:out" if tools else "ZynMidiRouter:ch3_out"
    chain.get_midi_out_devices = lambda: ["USB-MPE"]
    chain.midi_routes = {"USB-MPE": [src], 5: [src]}
    zac = autoconnect(monkeypatch, chain, ((3, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),))
    required = {"usb:mpe_in": {src, "ZynMidiRouter:dev0_out"}, "zynmod:mpe_in_0": set(), "synth:in": {src}}
    zac.add_renderer_expander_routes(required)
    # the device: the expander instead of the chain's MIDI (the router's device output stays); another
    # chain the chain feeds keeps the plain MIDI
    assert required == {"usb:mpe_in": {"zynmod:mpe_out_0", "ZynMidiRouter:dev0_out"},
                        "zynmod:mpe_in_0": {src}, "synth:in": {src}}


def test_autoconnect_without_the_expander_or_the_device(monkeypatch):
    chain = MidiOutChain()
    chain.get_midi_out_devices = lambda: ["USB-MPE"]
    chain.midi_routes = {"USB-MPE": ["ZynMidiRouter:ch3_out"]}
    zac = autoconnect(monkeypatch, chain, ())
    required = {"usb:mpe_in": {"ZynMidiRouter:ch3_out"}, "zynmod:mpe_in_0": set()}
    zac.add_renderer_expander_routes(required)
    assert required == {"usb:mpe_in": {"ZynMidiRouter:ch3_out"}, "zynmod:mpe_in_0": set()}
    # the device absent (unplugged): nothing routed, no error
    chain.get_midi_out_devices = lambda: ["GONE"]
    chain.midi_routes = {"GONE": ["ZynMidiRouter:ch3_out"]}
    zac = autoconnect(monkeypatch, chain, ((3, "zynmod:mpe_in_0", "zynmod:mpe_out_0"),))
    required = {"usb:mpe_in": set(), "zynmod:mpe_in_0": set()}
    zac.add_renderer_expander_routes(required)
    assert required == {"usb:mpe_in": set(), "zynmod:mpe_in_0": set()}


# ---------------------------------------------------------------------------
# The Qt chain options
# ---------------------------------------------------------------------------

def test_the_per_note_page_of_a_midi_out_chain(world, manager, renderer, out_chain):
    pytest.importorskip("PySide6")      # the Qt screen (CI's default job has no PySide6)
    from zynqt.screens.chain_options import ChainOptions, PER_NOTE_DEVICE_INFO
    per_note_on(world, manager, out_chain)
    out_chain.takes_per_note = lambda: True
    shown, calls = [], []
    screen = ChainOptions.__new__(ChainOptions)
    screen.ui = types.SimpleNamespace(show_options=lambda t, o, s=0: shown.append((t, o)), chain_control=lambda *a: None)
    screen.state_manager = world
    world.chain_manager.set_chain_per_note = lambda cid, **k: calls.append((cid, k))
    world.chain_manager.add_zm_modulator = lambda *a, **k: None
    type(screen).chain_manager = property(lambda self: world.chain_manager)
    screen.show_per_note(out_chain)
    title, opts = shown[-1]
    labels = [o[0] for o in opts]
    assert labels[0] == "☒ Per-note modulation" and opts[0][2] == PER_NOTE_DEVICE_INFO
    assert "☒ All 15" in labels and "☐ 15 voices" not in labels
    assert "☒ Members: 48 semitones" in labels and "☒ Master: 2 semitones" in labels
    i = labels.index("Per-voice targets")
    assert labels[i + 1:i + 4] == ["MPE pitch", "MPE pressure", "MPE timbre (CC74)"]
    # a bend range picked: the chain manager's setting
    opts[labels.index("☐ Members: 24 semitones")][1]()
    opts[labels.index("☐ Master: 12 semitones")][1]()
    assert calls == [(3, {"bend_range": 24}), (3, {"master_bend_range": 12})]


def test_the_per_note_page_offers_follow_and_the_mpe_zones(world, manager, renderer, out_chain):
    """Note ids phase 3: "Notes from MIDI tools: rest values / follow the original note's lanes" (unavailable with an
    LV2 MIDI tool on the way, with why) and MPE controller input's zones"""
    pytest.importorskip("PySide6")
    from zynqt.screens.chain_options import ChainOptions, TOOL_NOTES_LV2_INFO
    per_note_on(world, manager, out_chain)
    out_chain.takes_per_note = lambda: True
    shown, calls = [], []
    screen = ChainOptions.__new__(ChainOptions)
    screen.ui = types.SimpleNamespace(show_options=lambda t, o, s=0: shown.append((t, o)), chain_control=lambda *a: None)
    screen.state_manager = world
    world.chain_manager.set_chain_per_note = lambda cid, **k: calls.append((cid, k))
    world.chain_manager.add_zm_modulator = lambda *a, **k: None
    type(screen).chain_manager = property(lambda self: world.chain_manager)
    screen.show_per_note(out_chain)
    labels = [o[0] for o in shown[-1][1]]
    i = labels.index("Notes from MIDI tools")
    assert labels[i + 1:i + 3] == ["☒ Rest values", "☐ Follow the original note's lanes"]
    shown[-1][1][i + 2][1]()
    assert calls[-1] == (3, {"follow_tool_notes": True})
    manager.tool_notes_source = lambda chain: "lv2"
    screen.show_per_note(out_chain)
    opts = shown[-1][1]
    entry = next(o for o in opts if o[0].startswith("☐ Follow") and "LV2" in o[0])
    assert entry[2] == TOOL_NOTES_LV2_INFO, "unavailable, with why"
    n = len(calls)
    screen.ui.show_info = lambda text: calls.append(("info", text))
    entry[1]()
    assert calls[n:] == [("info", TOOL_NOTES_LV2_INFO)], "a tap tells why, changes nothing"
    out_chain.mpe_input = True
    out_chain.mpe_input_zone = "upper"
    screen.show_per_note(out_chain)
    labels = [o[0] for o in shown[-1][1]]
    assert "  ☒ Upper zone" in labels and "  ☐ Lower zone" in labels and "  ☐ Auto" in labels
    shown[-1][1][labels.index("  ☐ Both zones")][1]()
    assert calls[-1] == (3, {"mpe_zone": "both"})


def test_saving_keeps_the_devices_bindings():
    """purge_zs3 (a snapshot save) keeps a binding whose target is a MIDI-out chain's MPE device while
    its chain is there, and drops it with the chain"""
    from zyngine.zynthian_state_manager import zynthian_state_manager as SM
    sm = types.SimpleNamespace(chain_manager=types.SimpleNamespace(processors={1: object()}, chains={3: object()},
                                                                   active_chain=types.SimpleNamespace(chain_id=3)))
    sm._target_owner_exists = types.MethodType(SM._target_owner_exists, sm)
    sm.zs3 = {"zs3-0": {"active_chain": 3, "modulation": {"bindings": [
        {"source": "zm:1:out", "target": [-1003, "mpe:pressure"]},
        {"source": "zm:1:out", "target": [-1004, "mpe:pressure"]},
        {"source": "zm:1:out", "target": [1, "x"]}, {"source": "zm:1:out", "target": [2, "x"]}]}}}
    SM.purge_zs3(sm)
    assert [b["target"][0] for b in sm.zs3["zs3-0"]["modulation"]["bindings"]] == [-1003, 1]


def test_the_per_note_page_offers_the_release_time_or_the_synths_note_ends(world, manager, renderer, out_chain):
    """docs/zynmod.md "Note ends": the release time for a synth without note ends (an external device here); a synth
    engine reporting them (a CLAP plugin's NOTE_END) shows that instead; the voices now (sounding, releasing, free)"""
    pytest.importorskip("PySide6")
    from zynqt.screens.chain_options import ChainOptions, NOTE_ENDS_INFO, RELEASE_INFO
    per_note_on(world, manager, out_chain)
    out_chain.takes_per_note = lambda: True
    shown, calls = [], []
    screen = ChainOptions.__new__(ChainOptions)
    screen.ui = types.SimpleNamespace(show_options=lambda t, o, s=0: shown.append((t, o)), chain_control=lambda *a: None)
    screen.state_manager = world
    world.chain_manager.set_chain_per_note = lambda cid, **k: calls.append((cid, k))
    world.chain_manager.add_zm_modulator = lambda *a, **k: None
    type(screen).chain_manager = property(lambda self: world.chain_manager)
    manager.expander_info = lambda cid: {"voice_state": [1, 3, 3, 4, 0]}
    screen.show_per_note(out_chain)
    opts = shown[-1][1]
    labels = [o[0] for o in opts]
    assert "Now: 1 sounding, 2 releasing, 2 free" in labels
    i = labels.index("Release time")
    assert labels[i + 1:i + 7] == ["☐ 100 ms", "☐ 250 ms", "☒ 500 ms", "☐ 1 s", "☐ 2 s", "☐ 4 s"]
    assert opts[i + 3][2] == RELEASE_INFO
    opts[i + 5][1]()
    assert calls[-1] == (3, {"release": 2.0})
    out_chain.synth_slots = [[types.SimpleNamespace(engine=types.SimpleNamespace(reports_note_ends=True))]]
    try:
        screen.show_per_note(out_chain)
    finally:
        out_chain.synth_slots = []
    labels = [o[0] for o in shown[-1][1]]
    assert "Release time" not in labels
    i = labels.index("Voice ends")
    assert labels[i + 1] == "The synth's note ends (CLAP)" and shown[-1][1][i + 1][2] == NOTE_ENDS_INFO
