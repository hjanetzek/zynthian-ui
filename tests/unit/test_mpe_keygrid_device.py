"""The ease-mpe keygrid as a MIDI input device (docs/modulation.md "Screens that send MPE"): its
library's JACK client ("ease-mpe", further instances "ease-mpe<suffix>") has the MIDI output
"mpe_out"; autoconnect makes it the internal device "MPE keygrid" in MULTI mode (the MPE member
channels reach the chains unchanged), keeps its zmip and settings when the client goes and comes
back, and leaves no device entry behind."""

import re
from types import SimpleNamespace

import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from zyngine.zynthian_state_manager import zynthian_state_manager as StateManager


# ---------------------------------------------------------------------------
# Recognition and naming
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("ease-mpe:mpe_out", True),
    ("ease-mpe-2:mpe_out", True),
    ("ease-mpe-01:mpe_out", True),
    ("ease-mpe:midi_out", False),
    ("ease-mpe:mpe_out_2", False),
    ("my-ease-mpe:mpe_out", False),
    ("ease:mpe_out", False),
    ("mpe_out", False),
    (None, False),
])
def test_keygrid_ports_are_recognised_by_client_prefix_and_port(name, expected):
    assert zac.is_mpe_keygrid_port_name(name) is expected


@pytest.mark.parametrize("name, expected", [
    ("ease-mpe:mpe_out", "MPE keygrid"),
    ("ease-mpe-2:mpe_out", "MPE keygrid 2"),
    ("ease-mpe-01:mpe_out", "MPE keygrid 01"),
    ("ease-mpe_left:mpe_out", "MPE keygrid left"),
])
def test_keygrid_device_names(name, expected):
    assert zac.mpe_keygrid_name(name) == expected


class FakePort:
    """A JACK port: aliases as zynautoconnect sets them, identity as equality (a re-created
    client's port is a new port)"""

    def __init__(self, name, is_output=True):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.aliases = []
        self.is_output = is_output
        self.is_input = not is_output

    def set_alias(self, alias):
        self.aliases.append(alias)

    def unset_alias(self, alias):
        self.aliases.remove(alias)


def test_uid_is_the_port_name_and_the_name_the_device_name():
    assert zac.build_midi_port_name(FakePort("ease-mpe:mpe_out")) == ("ease-mpe:mpe_out", "MPE keygrid")
    assert zac.build_midi_port_name(FakePort("ease-mpe-2:mpe_out")) == ("ease-mpe-2:mpe_out", "MPE keygrid 2")


# ---------------------------------------------------------------------------
# A JACK graph and the autoconnect pass
# ---------------------------------------------------------------------------

NUM_DEVS = 4


class FakeJack:
    def __init__(self):
        self.ports = [FakePort(f"ZynMidiRouter:dev{i}_in", False) for i in range(NUM_DEVS)]
        self.ports += [FakePort(n, False) for n in ("ZynMidiRouter:step_in", "ZynMidiRouter:seq_in",
                                                    "ZynMidiRouter:ctrl_in",
                                                    "zynsmf:midi_in", "zynseq:clock_in")]
        self.connections = set()

    def add(self, name):
        port = FakePort(name)
        self.ports.append(port)
        return port

    def remove(self, name):
        self.ports = [p for p in self.ports if p.name != name]

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False, is_output=False,
                  is_physical=False, **kwargs):
        if is_physical:
            return []
        return [p for p in self.ports if (not name_pattern or re.search(name_pattern, p.name))
                and (not is_input or p.is_input) and (not is_output or p.is_output)]

    def get_all_connections(self, dst):
        return []

    def get_port_by_name(self, name):
        raise Exception("no port")

    def connect(self, src, dst):
        self.connections.add((src, dst))

    def disconnect(self, src, dst):
        self.connections.discard((src, dst))


class Permissive(SimpleNamespace):
    """A manager answering any other method with a no-op"""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: None


@pytest.fixture
def graph(zyncore, monkeypatch):
    jack = FakeJack()
    # the router's zmip flags and routes as lib_zyncore keeps them
    flags = {}
    routes = {}
    zyncore.set_return("zmip_set_flag_active_chain", lambda zmip, v: flags.__setitem__((zmip, "acti"), int(bool(v))))
    zyncore.set_return("zmip_get_flag_active_chain", lambda zmip: flags.get((zmip, "acti"), 1))
    zyncore.set_return("zmip_set_flag_sysex", lambda zmip, v: flags.__setitem__((zmip, "sysex"), int(bool(v))))
    zyncore.set_return("zmip_get_flag_sysex", lambda zmip: flags.get((zmip, "sysex"), 0))
    zyncore.set_return("zmop_set_route_from", lambda zmop, zmip, v: routes.__setitem__((zmop, zmip), int(bool(v))))
    zyncore.set_return("zmop_get_route_from", lambda zmop, zmip: routes.get((zmop, zmip), 1))

    ctrldev = Permissive(drivers={}, get_hid_claimed_midi_dev_ids=lambda: set())
    sm = Permissive(ctrldev_manager=ctrldev, zs3={"zs3-0": {"midi_capture": {}}}, last_zs3_id="zs3-0",
                    mpe_keygrid_states={}, audio2midi_routes={},
                    get_zmop_step_index=lambda: 17, get_zmip_ui_index=lambda: 28,
                    get_zmip_step_index=lambda: 25, get_zmip_seq_index=lambda: 24, get_zmip_int_index=lambda: 26)
    # the real keygrid lifecycle methods
    sm.forget_mpe_keygrid_port = lambda zmip, uid: StateManager.forget_mpe_keygrid_port(sm, zmip, uid)
    sm.restore_mpe_keygrid_port = lambda zmip, uid, restored=False: StateManager.restore_mpe_keygrid_port(
        sm, zmip, uid, restored)
    sm._mpe_keygrid_state = StateManager._mpe_keygrid_state
    sm.set_midi_capture_state = lambda state: StateManager.set_midi_capture_state(sm, state, False)
    cm = Permissive(chains={}, processors={})

    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "midi_usb_by_port", False, raising=False)
    monkeypatch.setattr(zac, "jclient", jack)
    monkeypatch.setattr(zac, "state_manager", sm)
    monkeypatch.setattr(zac, "chain_manager", cm)
    monkeypatch.setattr(zac, "lib_zyncore", zyncore)
    monkeypatch.setattr(zac, "max_num_devs", NUM_DEVS)
    monkeypatch.setattr(zac, "max_num_chains", 2)
    devices_in = [None] * 64
    monkeypatch.setattr(zac, "devices_in", devices_in)
    monkeypatch.setattr(zynautoconnect, "devices_in", devices_in)   # (the package's copy, the state manager's)
    monkeypatch.setattr(zac, "devices_in_mode", [None] * 64)
    monkeypatch.setattr(zac, "devices_out", [None] * NUM_DEVS)
    monkeypatch.setattr(zac, "devices_out_name", [None] * NUM_DEVS)
    monkeypatch.setattr(zac, "devices_in_uid", {})
    monkeypatch.setattr(zac, "last_zmip_by_uid", {})
    monkeypatch.setattr(zac, "hw_midi_src_ports", [])
    monkeypatch.setattr(zac, "hw_midi_dst_ports", [])
    monkeypatch.setattr(zac, "zyn_routed_midi", {})
    monkeypatch.setattr(zac, "midi_port_names", {})
    monkeypatch.setattr(zac, "ext_clock_device_name", None)
    monkeypatch.setattr(zac, "ext_clock_zmip", -1)
    monkeypatch.setattr(zac, "ctrl_fb_procs", [])
    monkeypatch.setattr(zac, "midi_clock_output_ports", [])
    monkeypatch.setattr(zac, "zynseq_input_exclude_ports", [])
    monkeypatch.setattr(zac, "mpe_device_uids", {})
    zyncore.set_return("zmip_set_mpe_zones", lambda zmip, lo, up: flags.__setitem__((zmip, "mpe"), (lo, up)) or 1)

    def run():
        zac._update_hw_midi_ports(False)
        zac._midi_autoconnect()

    return SimpleNamespace(jack=jack, sm=sm, flags=flags, routes=routes, run=run)


def zmip_of(name):
    for i, port in enumerate(zac.devices_in):
        if port is not None and getattr(port, "name", None) == name:
            return i
    return None


def test_the_keygrid_becomes_an_input_device_in_multi_mode(graph):
    graph.flags[(0, "acti")] = 1    # (the slot's previous device was in active chain mode)
    graph.routes[(1, 0)] = 0
    port = graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    zmip = zmip_of("ease-mpe:mpe_out")
    assert zmip == 0
    assert port.aliases == ["ease-mpe:mpe_out", "MPE keygrid"]
    assert ("ease-mpe:mpe_out", "ZynMidiRouter:dev0_in") in graph.jack.connections
    assert graph.flags[(0, "acti")] == 0 and zac.devices_in_mode[0] == 0
    assert graph.flags[(0, "sysex")] == 0
    assert all(graph.routes[(zmop, 0)] == 1 for zmop in range(16))
    assert zac.is_mpe_keygrid_zmip(0)


def test_only_mpe_out_of_ease_mpe_clients(graph):
    graph.jack.add("ease-mpe:other_out")
    graph.jack.add("other:mpe_out")
    graph.run()
    assert [p for p in zac.devices_in[:NUM_DEVS] if p is not None] == []


def test_re_created_client_gets_the_same_zmip_and_its_settings(graph):
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    assert zmip_of("ease-mpe:mpe_out") == 0
    # the user enables SysEx and unroutes chain 3
    graph.flags[(0, "sysex")] = 1
    graph.routes[(3, 0)] = 0

    # the screen closes: the device goes, its zmip gets the defaults for other devices
    graph.jack.remove("ease-mpe:mpe_out")
    graph.run()
    assert zmip_of("ease-mpe:mpe_out") is None
    assert zac.devices_in[:NUM_DEVS] == [None] * NUM_DEVS
    assert graph.sm.mpe_keygrid_states["ease-mpe:mpe_out"]["zmip_sysex"] is True
    assert graph.routes[(3, 0)] == 1 and graph.flags[(0, "acti")] == 1 and graph.flags[(0, "sysex")] == 0

    # another device comes meanwhile: it doesn't take the keygrid's slot
    graph.jack.add("QmidiNet:out")
    graph.run()
    assert zmip_of("QmidiNet:out") == 1

    # the screen opens again: a new client, the same zmip and settings
    port = graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    assert zmip_of("ease-mpe:mpe_out") == 0
    assert port.aliases == ["ease-mpe:mpe_out", "MPE keygrid"]
    assert graph.flags[(0, "acti")] == 0 and graph.flags[(0, "sysex")] == 1     # an MPE device: MULTI
    assert graph.routes[(3, 0)] == 0 and graph.routes[(2, 0)] == 1
    assert ("ease-mpe:mpe_out", "ZynMidiRouter:dev0_in") in graph.jack.connections
    assert graph.sm.mpe_keygrid_states == {}


def test_a_second_instance(graph):
    graph.jack.add("ease-mpe:mpe_out")
    graph.jack.add("ease-mpe-2:mpe_out")
    graph.run()
    assert zmip_of("ease-mpe:mpe_out") == 0 and zmip_of("ease-mpe-2:mpe_out") == 1
    assert zac.devices_in[1].aliases == ["ease-mpe-2:mpe_out", "MPE keygrid 2"]
    assert graph.flags[(1, "acti")] == 0
    graph.jack.remove("ease-mpe-2:mpe_out")
    graph.run()
    assert zmip_of("ease-mpe-2:mpe_out") is None and zmip_of("ease-mpe:mpe_out") == 0


def test_a_zs3_state_wins_over_the_default(graph):
    graph.sm.zs3["zs3-0"]["midi_capture"]["ease-mpe:mpe_out"] = {
        "zmip_input_mode": True, "zmip_sysex": False, "routed_chains": [0, 1]}
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    # still an MPE device (the state has no "mpe_device": the default): MULTI whatever the input mode says
    assert graph.flags[(0, "acti")] == 0 and graph.flags[(0, "mpe")] == (15, 0)
    assert graph.routes[(0, 0)] == 1 and graph.routes[(2, 0)] == 0


def test_a_zs3_state_can_unmark_the_keygrid(graph):
    graph.sm.zs3["zs3-0"]["midi_capture"]["ease-mpe:mpe_out"] = {
        "zmip_input_mode": True, "zmip_sysex": False, "routed_chains": [0, 1], "mpe_device": False}
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    assert not zac.is_mpe_input_zmip(0)
    assert graph.flags[(0, "acti")] == 1 and graph.flags[(0, "mpe")] == (0, 0)


# ---------------------------------------------------------------------------
# The state manager's side
# ---------------------------------------------------------------------------

def test_reset_makes_keygrids_multi_and_others_active_chain(graph):
    graph.jack.add("ease-mpe:mpe_out")
    graph.jack.add("QmidiNet:out")
    graph.run()
    graph.flags[(0, "acti")] = 1
    zac.reset_midi_in_dev_all()
    assert graph.flags[(zmip_of("ease-mpe:mpe_out"), "acti")] == 0
    assert graph.flags[(zmip_of("QmidiNet:out"), "acti")] == 1


def test_a_state_loaded_while_the_keygrid_is_away_is_kept_for_it(graph):
    StateManager.set_midi_capture_state(graph.sm, {"ease-mpe-2:mpe_out": {
        "zmip_input_mode": False, "zmip_sysex": True, "routed_chains": [4]}}, False)
    assert graph.sm.mpe_keygrid_states["ease-mpe-2:mpe_out"] == {
        "zmip_input_mode": False, "zmip_sysex": True, "routed_chains": [4]}
    graph.jack.add("ease-mpe-2:mpe_out")
    graph.run()
    zmip = zmip_of("ease-mpe-2:mpe_out")
    assert graph.flags[(zmip, "sysex")] == 1
    assert [z for z in range(16) if graph.routes[(z, zmip)]] == [4]


def test_snapshot_state_keeps_absent_keygrids(graph):
    graph.sm.mpe_keygrid_states["ease-mpe:mpe_out"] = {
        "zmip_input_mode": False, "zmip_sysex": False, "routed_chains": [0]}
    graph.sm.chain_manager = Permissive(midi_cc_binding={})
    graph.sm.ctrldev_manager.get_state_drivers = lambda: {}
    graph.sm.ctrldev_manager.hid_drivers = []
    graph.sm.audio2midi_in = [[], []]
    state = StateManager.get_midi_capture_state(graph.sm)
    assert state["ease-mpe:mpe_out"] == {"zmip_input_mode": False, "zmip_sysex": False,
                                         "routed_chains": [0], "midi_learn": {}, "mpe_device": True,
                                         "mpe_zone": "lower", "repeat_key": "chain", "record_offset_ms": 0}


def test_the_keygrid_is_an_mpe_device_for_zynseqs_step_ring(graph, zyncore):
    """The step ring's records say an event comes from an MPE device (zmip_set_mpe_zones: the lower
    zone's 15 member channels); zynseq records through the ring, so autoconnect makes no
    step_out => zynseq edge (zynseq:output => step_in only)"""
    graph.jack.add("ease-mpe:mpe_out")
    graph.jack.add("ZynMidiRouter:step_out")
    graph.jack.add("zynseq:output")
    graph.run()
    zmip = zmip_of("ease-mpe:mpe_out")
    assert (zmip, 15, 0) in zyncore.calls_to("zmip_set_mpe_zones")
    assert ("zynseq:output", "ZynMidiRouter:step_in") in graph.jack.connections
    assert not [c for c in graph.jack.connections if c[0] == "ZynMidiRouter:step_out"]


# ---------------------------------------------------------------------------
# A norns' record output: an internal device for zynseq only (never routed to chains)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("matron-midi-0:record out", "norns 0 record"),
    ("matron-midi-12:record out", "norns 12 record"),
])
def test_norns_record_ports(name, expected):
    assert zac.is_norns_record_port_name(name) and zac.norns_record_name(name) == expected
    assert not zac.is_norns_record_port_name("matron-midi-0:virtual out")


def test_a_norns_record_output_feeds_zynseq_only(graph):
    port = graph.jack.add("matron-midi-1:record out")
    graph.run()
    zmip = zmip_of("matron-midi-1:record out")
    assert zmip is not None and port.aliases == ["matron-midi-1:record out", "norns 1 record"]
    assert all(graph.routes[(zmop, zmip)] == 0 for zmop in range(16))    # (no chain)
    assert graph.flags[(zmip, "acti")] == 0                               # (MULTI: its channels as played)
    graph.jack.remove("matron-midi-1:record out")
    graph.run()
    assert all(graph.routes[(zmop, zmip)] == 1 for zmop in range(16))    # (the slot's defaults again)


def test_an_engines_port_route(graph):
    graph.jack.add("dbm_jam:host_out")
    graph.jack.ports.append(FakePort("matron-midi-0:grid in", False))
    eng = SimpleNamespace(get_midi_port_routes=lambda: [(r"^dbm_[^:]+:host_out$", "port", "matron-midi-0:grid in")])
    zac.chain_manager.processors = {1: SimpleNamespace(engine=eng, get_jackname=lambda *a: "matron-midi-0:virtual")}
    graph.run()
    assert ("dbm_jam:host_out", "matron-midi-0:grid in") in graph.jack.connections
