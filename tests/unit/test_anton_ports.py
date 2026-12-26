"""The Anton engine's port map (API 10, anton_source_ports; docs/anton-engine.md "Port map"): the map
built from the processor's model, its storage in a snapshot's plugin state, applied after every load
and restore, a refusal kept for the picker, the outputs mapped to destinations connected by
zynautoconnect, and the Outputs picker. The library is tests/unit/test_anton_engine.py's fake."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.unit.test_anton_engine import add_processor, drain_worker, el, lib, preset  # noqa: F401 (fixture)


def calls(lib, name):
    return [c[2] for c in lib["ze"].calls if c[0] == name]


def loaded(lib, tmp_path, name="Acid Machine"):
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, name))
    return engine, processor


# ---------------------------------------------------------------------------
# The map from the model
# ---------------------------------------------------------------------------

def test_no_output_set_is_the_librarys_default():
    assert el().build_port_map({}) is None
    assert el().build_port_map({"nonsense": "chain", "midi1": "elsewhere"}) is None


def test_the_map_from_the_model():
    labels = {"dev:USB:f_midi OUT 1": "USB Gadget", "chain:3": "A very long chain name"}
    ports = el().build_port_map({"midi1": "chain", "usbdev2": "off", "ctrl": "dev:USB:f_midi OUT 1",
                                 "usbhost1": "chain:3"}, merge=True,
                                defaults={"midi2": "chain", "midi1": "port"}, label_of=labels.get)
    out = ports["outputs"]
    assert out["midi1"] == {"label": "Chain", "to": "chain"}
    assert out["usbdev2"] == {"label": "Off", "to": None}
    assert out["ctrl"] == {"label": "USB Gadget", "to": "port"}
    # Labels at most 10 characters
    assert out["usbhost1"] == {"label": "A very lon", "to": "port"}
    # Outputs the model leaves out keep the library's default routes, without a label
    assert out["midi2"] == {"to": "chain"} and out["usbdev1"] == {"to": "port"}
    assert set(out) == set(el().PORT_IDS)
    # The input the chain feeds (autoconnect: Port 1 in)
    assert ports["inputs"] == {"usbdev1": {"label": "Chain In"}}
    assert ports["merge"] is True
    json.dumps(ports)   # JSON for anton_source_ports


def test_a_chain_taking_mpe_gives_the_chain_input_its_zones():
    """A chain with MPE controller input passes its member channels to its MIDI tools: Anton's chain input
    decodes them in the chain's zones ("inputs".ID."mpe", API 24; the chain's "auto" Anton's "learn"), with the
    outputs at the library's default routes when the model sets none"""
    ports = el().build_port_map({}, defaults={"midi1": "chain"}, input_mpe="lower")
    assert ports["inputs"] == {"usbdev1": {"label": "Chain In", "mpe": "lower"}}
    assert ports["outputs"]["midi1"] == {"to": "chain"} and ports["outputs"]["midi2"] == {"to": "port"}
    assert el().MPE_INPUT_ZONES == {"lower": "lower", "upper": "upper", "both": "both", "auto": "learn"}


def test_the_chains_mpe_input_reaches_the_library(lib, tmp_path):
    """The source's chain takes MPE input (lower zone): the port map after the load has the zones; the chain
    stops taking it: the map goes back to the default (no outputs set)"""
    engine, processor = loaded(lib, tmp_path)
    chain = SimpleNamespace(mpe_input_zone="lower", mpe=True)
    chain.takes_mpe_input = lambda: chain.mpe
    processor.chain = chain
    engine.chain_mpe_changed()
    drain_worker()
    assert calls(lib, "source_ports")[-1][1]["inputs"]["usbdev1"]["mpe"] == "lower"
    chain.mpe = False
    engine.chain_mpe_changed()
    drain_worker()
    assert calls(lib, "source_ports")[-1][1] is None, "back to the library's default"


def test_the_chains_mpe_change_asks_for_connections_at_the_next_cycle(lib, tmp_path, monkeypatch):
    """chain_mpe_changed runs inside midi_autoconnect, whose lock isn't reentrant: a fast request
    (update_hw_midi_ports + midi_autoconnect, both taking the lock) would wait forever (a snapshot
    load hung at "restoring 1#Lua Sources state"); it only marks a deferred connect"""
    import zynautoconnect
    engine, processor = loaded(lib, tmp_path)
    requests = []
    monkeypatch.setattr(zynautoconnect, "request_midi_connect", lambda fast=False: requests.append(fast))
    chain = SimpleNamespace(mpe_input_zone="lower")
    chain.takes_mpe_input = lambda: True
    processor.chain = chain
    engine.chain_mpe_changed()
    drain_worker()
    assert calls(lib, "source_ports")[-1][1]["inputs"]["usbdev1"]["mpe"] == "lower"
    assert requests == [False]


def test_merge_matters_only_for_two_interfaces_of_one_port_to_the_chain():
    assert el().port_map_doubles({"midi2": "chain", "usbdev2": "chain", "midi1": "chain"}) == [2]
    assert el().port_map_doubles({"midi1": "chain", "usbdev2": "chain", "ctrl": "chain"}) == []


# ---------------------------------------------------------------------------
# Applied after load and restore
# ---------------------------------------------------------------------------

def test_without_a_model_no_map_is_sent(lib, tmp_path):
    engine, _ = loaded(lib, tmp_path)
    assert calls(lib, "source_ports") == []
    # The default routes, read from anton_stats, for the picker
    assert engine.port_defaults["midi2"] == "chain" and engine.port_defaults["midi1"] == "port"
    assert engine.get_port_state() is None


def test_the_map_is_applied_after_every_load_on_the_worker(lib, tmp_path):
    engine, processor = loaded(lib, tmp_path)
    assert engine.set_port_target("usbdev1", "dev:USB:f_midi OUT 1") == ""
    ze = lib["ze"]
    sent = ze.port_maps[engine.lib_slot]
    assert sent["outputs"]["usbdev1"]["to"] == "port" and sent["outputs"]["midi2"]["to"] == "chain"
    assert all(c[1].startswith("anton worker") for c in ze.calls if c[0] == "source_ports")
    # A load of another preset (the library keeps the map anyway: the engine owns it): the default
    # first (its routes for the outputs the model leaves out), then the map
    ze.calls.clear()
    assert engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    names = [c[0] for c in ze.calls if c[0] in ("source_load", "source_ports", "stats")]
    assert names[:4] == ["source_load", "source_ports", "stats", "source_ports"]
    assert calls(lib, "source_ports")[0][1] is None
    assert ze.port_maps[engine.lib_slot]["outputs"]["usbdev1"]["to"] == "port"
    # Routes in effect for the picker
    assert engine.port_routes["usbdev1"]["to"] == "port"
    assert engine.get_midi_port_routes() == [("anton-01:Port 1 out", "dev", "USB:f_midi OUT 1")]


def test_back_to_the_default(lib, tmp_path):
    engine, _ = loaded(lib, tmp_path)
    engine.set_port_target("midi1", "off")
    assert lib["ze"].port_maps[engine.lib_slot] is not None
    engine.reset_ports()
    assert lib["ze"].port_maps[engine.lib_slot] is None and engine.get_port_state() is None
    assert engine.get_midi_port_routes() == []


def test_a_model_without_a_source_waits_for_the_load(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_port_target("midi1", "chain:2")
    assert calls(lib, "source_ports") == []
    assert engine.get_midi_port_routes() == []
    engine.set_preset(processor, preset(tmp_path, "Acid Machine"))
    assert lib["ze"].port_maps[engine.lib_slot]["outputs"]["midi1"] == {"label": "Chain 2", "to": "port"}
    assert engine.get_midi_port_routes() == [("anton-01:MIDI 1 out", "to-chain", 2)]


def test_enosource_during_a_reload_is_retried_after_the_load(lib, tmp_path):
    engine, processor = loaded(lib, tmp_path)
    ze = lib["ze"]
    real = ze.source_ports
    ze.source_ports = lambda *a, **k: (_ for _ in ()).throw(
        el().anton_runtime.anton.AntonError("anton_source_ports", -5, "no source in that slot"))
    assert engine.set_port_target("midi1", "off") == ""
    assert engine.port_error == "" and engine.port_applied == {}
    ze.source_ports = real
    engine.set_preset(processor, preset(tmp_path, "Acid Machine"))
    assert ze.port_maps[engine.lib_slot]["outputs"]["midi1"]["to"] is None
    assert engine.port_applied == {"midi1": "off"}


# ---------------------------------------------------------------------------
# A refusal
# ---------------------------------------------------------------------------

def test_a_refused_map_keeps_the_old_one_and_its_reason(lib, tmp_path, caplog):
    engine, _ = loaded(lib, tmp_path)
    engine.set_port_target("midi1", "dev:USB:x/Synth")
    # USB DEV 2 to the chain beside the default's MIDI IO 2: the doubling check
    error = engine.set_port_target("usbdev2", "chain")
    assert "without" in error and engine.port_error == error
    assert "the port map is refused" in caplog.text
    assert engine.port_applied == {"midi1": "dev:USB:x/Synth"}
    assert engine.port_outputs["usbdev2"] == "chain"           # the model as wanted, for the picker
    assert lib["ze"].port_maps[engine.lib_slot]["outputs"]["usbdev2"]["to"] == "port"
    assert engine.port_merge_matters()
    # Merge: taken
    assert engine.set_port_merge(True) == ""
    assert lib["ze"].port_maps[engine.lib_slot]["merge"] is True
    assert engine.port_applied["usbdev2"] == "chain"


# ---------------------------------------------------------------------------
# Storage in a snapshot
# ---------------------------------------------------------------------------

def test_the_map_round_trips_in_the_plugin_state(lib, tmp_path):
    engine, processor = loaded(lib, tmp_path)
    engine.set_port_target("ctrl", "dev:USB:f_midi OUT 1")
    engine.set_port_target("midi1", "off")
    state = engine.get_plugin_state(processor)
    assert state["format"] == "electra-state"
    assert state["zynthian_port_map"] == {"outputs": {"ctrl": "dev:USB:f_midi OUT 1", "midi1": "off"},
                                          "merge": False}
    state = json.loads(json.dumps(state))       # as the snapshot file keeps it

    # Another processor restores it: its preset loaded first, the state, then the map
    other = lib["make"]("anton-02")
    proc2 = add_processor(other, 8)
    assert other.set_plugin_state(proc2, state)
    assert other.port_outputs == {"ctrl": "dev:USB:f_midi OUT 1", "midi1": "off"}
    sent = lib["ze"].port_maps[other.lib_slot]
    assert sent["outputs"]["ctrl"]["to"] == "port" and sent["outputs"]["midi1"]["to"] is None
    # The library's state file has no key of zynthian's
    written = json.loads(Path(other.instance_dir, "state.json").read_text())
    assert "zynthian_port_map" not in written
    names = [c[0] for c in lib["ze"].calls if c[0] in ("state_set", "source_ports") and c[2][0] == other.lib_slot]
    assert names.index("state_set") < len(names) - 1 and names[-1] == "source_ports"


def test_a_snapshot_without_a_map_brings_back_the_default(lib, tmp_path):
    engine, processor = loaded(lib, tmp_path)
    state = engine.get_plugin_state(processor)
    assert "zynthian_port_map" not in state
    engine.set_port_target("midi1", "off")
    assert engine.set_plugin_state(processor, state)
    assert engine.port_outputs == {} and lib["ze"].port_maps[engine.lib_slot] is None


# ---------------------------------------------------------------------------
# zynautoconnect: the outputs mapped to destinations
# ---------------------------------------------------------------------------

class FakePort:
    def __init__(self, name, aliases=()):
        self.name = name
        self.aliases = list(aliases)


class FakeJack:
    def __init__(self, ports):
        self.ports = ports

    def get_ports(self, name_pattern="", is_midi=False, is_input=False, is_output=False):
        return [FakePort(p) for p in self.ports if p.startswith(name_pattern) and
                (not is_input or " in" in p or p.endswith(":in"))]


def test_autoconnect_connects_the_mapped_outputs(monkeypatch):
    from zynautoconnect import zynthian_autoconnect as zac
    gadget = FakePort("a2j:f_midi [24] (playback): f_midi", ["USB:f_midi OUT 1", "USB HOST"])
    synth_chain = SimpleNamespace(midi_slots=[], synth_slots=[[SimpleNamespace(
        eng_code="JV/x", get_jackname=lambda engine=False: "jalv-dexed")]])
    engine = SimpleNamespace(get_midi_port_routes=lambda: [
        ("anton-01:CTRL out", "dev", "USB:f_midi OUT 1"),
        ("anton-01:MIDI 1 out", "to-chain", 3),
        ("anton-01:usbhost1", "dev", "USB:gone/Synth"),       # not plugged in: nothing
        ("anton-01:MIDI 2 out", "to-chain", 9)])              # no such chain: nothing
    procs = {1: SimpleNamespace(engine=engine, get_jackname=lambda engine=False: "anton-01"),
             2: SimpleNamespace(engine=SimpleNamespace(), get_jackname=lambda engine=False: "x")}
    monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
        processors=procs, get_chain=lambda cid: {3: synth_chain}.get(cid)))
    monkeypatch.setattr(zac, "devices_out", [None, gadget])
    monkeypatch.setattr(zac, "jclient", FakeJack(["jalv-dexed:in", "jalv-dexed:out"]))
    required = {gadget.name: set(), "jalv-dexed:in": set(), "other:in": set()}
    zac.add_processor_port_routes(required)
    assert required == {gadget.name: {"anton-01:CTRL out"}, "jalv-dexed:in": {"anton-01:MIDI 1 out"},
                        "other:in": set()}


def test_destinations_are_the_midi_output_devices_and_the_other_chains(monkeypatch):
    import zynautoconnect
    monkeypatch.setattr(zynautoconnect, "devices_out", [
        None, FakePort("hw:out", ["MIDI-OUT:1", "DIN Out 1"]),
        FakePort("a2j:f_midi", ["USB:f_midi OUT 1", "USB HOST Gadget"]), FakePort("x", ["only-uid"])], raising=False)
    own = SimpleNamespace(midi_slots=[[1]], synth_slots=[], get_name=lambda: "Master")
    chains = {0: SimpleNamespace(midi_slots=[], synth_slots=[], get_name=lambda: "Main"),
              1: own, 2: SimpleNamespace(midi_slots=[], synth_slots=[[1]], get_name=lambda: "2#Dexed")}
    sm = SimpleNamespace(chain_manager=SimpleNamespace(chains=chains))
    assert el().port_destinations(sm, own) == [
        ("dev:MIDI-OUT:1", "DIN Out 1", "DIN Out 1"), ("dev:USB:f_midi OUT 1", "USB HOST Gadget", "USB HOST G"),
        ("chain:2", "2#Dexed", "Dexed")]


# ---------------------------------------------------------------------------
# The Outputs picker
# ---------------------------------------------------------------------------

def test_the_picker_rows_show_the_presets_devices_targets_and_routes(lib, tmp_path):
    from zyngui.zynthian_anton_ports_data import output_rows, target_options
    engine, _ = loaded(lib, tmp_path)
    engine.preset_devices = [{"port": 2, "name": "MIDI Out"}]
    engine.set_port_target("ctrl", "dev:USB:f_midi OUT 1")
    destinations = [("dev:USB:f_midi OUT 1", "USB Gadget", "USB Gadget")]
    titles = [t for t, _, _ in output_rows(engine, destinations)]
    assert titles[1] == "MIDI IO 2 · MIDI Out → Default (Chain)"
    assert titles[0] == "MIDI IO 1 → Default (own port)"
    assert titles[-1] == "CTRL → USB Gadget"
    opts = target_options(engine, "midi2", destinations + [("chain:2", "Dexed", "Dexed")])
    assert [o[0] for o in opts] == ["Default (Chain)", "Chain", "Off", "Devices", "USB Gadget", "Chains", "Dexed"]
    assert [o[1] for o in opts][3:] == ["", "dev:USB:f_midi OUT 1", "", "chain:2"]


def test_the_preset_devices_come_from_the_preset_file(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    fpath = tmp_path / "Acid Machine.eproj"
    fpath.write_text(json.dumps({"devices": [{"id": 1, "name": "MIDI Out", "port": 2, "channel": 3}]}))
    engine.set_preset(processor, [str(fpath), 0, "Acid Machine", "eproj", fpath.name])
    assert engine.preset_devices == [{"port": 2, "name": "MIDI Out"}]
    assert engine.get_port_outputs()[1]["devices"] == ["MIDI Out"]


qt_screen = pytest.importorskip("zynqt.screens.anton_ports")


def test_the_qt_picker_shows_a_refusal_and_merge_when_it_matters(lib, tmp_path):
    engine, processor = loaded(lib, tmp_path)
    processor.chain = None
    engine.set_port_target("usbdev2", "chain")      # refused beside the default's MIDI IO 2
    entries = []
    screen = SimpleNamespace(processor=processor, state_manager=SimpleNamespace(chain_manager=None), entries=[], _index=0,
                             set_title=lambda t: None, set_entries=lambda e, i=None: entries.extend(e),
                             _engine=lambda: engine, pick=lambda row: None, apply=lambda change: None)
    qt_screen.AntonPorts.fill(screen)
    titles = [e["title"] for e in entries]
    assert titles[0].startswith("⚠ Refused:") and "without" in titles[0]
    assert "USB DEV 2 → Chain" in titles
    assert "☐ Merge" in titles and "Reset to default" in titles


def test_the_qt_processor_options_offer_outputs_for_lua_sources():
    options = pytest.importorskip("zynqt.screens.processor_options")

    def titles(engine):
        entries = []
        proc = SimpleNamespace(eng_code="AT", type="MIDI Tool", name="Anton", chain=None, preset_list=[],
                               engine=engine, get_bank_list=lambda: [], is_bypassed=lambda: False,
                               get_basepath=lambda: "3#Anton")
        options.ProcessorOptions.fill(SimpleNamespace(processor=proc, last_random={}, set_title=lambda t: None,
                                                      set_entries=entries.extend))
        return [e["title"] for e in entries]

    base = dict(name="Anton", get_options=lambda: {"replace": True})
    assert "Outputs" in titles(SimpleNamespace(get_port_outputs=lambda: [], **base))
    assert "Outputs" not in titles(SimpleNamespace(**base))


def test_the_tk_outputs_menus(lib, tmp_path):
    from zyngui.zynthian_gui_processor_options import zynthian_gui_processor_options
    engine, processor = loaded(lib, tmp_path)
    processor.chain = None

    class Option:
        def config(self, title, options, cb, close_on_select=True):
            self.title, self.options, self.cb = title, options() if callable(options) else options, cb

    option = Option()
    shown = []
    screen = zynthian_gui_processor_options.__new__(zynthian_gui_processor_options)
    screen.processor = processor
    screen.zyngui = SimpleNamespace(screens={"option": option}, show_screen=shown.append,
                                    state_manager=SimpleNamespace(chain_manager=None), show_info=lambda t: None)
    screen.anton_outputs()
    assert option.title.endswith("> Outputs") and shown == ["option"]
    label, row = next((k, v[0]) for k, v in option.options.items() if k.startswith("MIDI IO 1"))
    option.cb(label, row)                       # an output: its targets
    assert option.title == "MIDI IO 1 →"
    label, value = next((k, v[0]) for k, v in option.options.items() if k.endswith(" Off"))
    option.cb(label, value)                     # Off: applied, the outputs again
    assert engine.port_outputs == {"midi1": "off"} and option.title.endswith("> Outputs")
    assert "Reset to default" in option.options
