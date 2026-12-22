"""The per-device option "MPE device" (docs/modulation.md "MPE devices"): any MIDI input can be marked as an MPE
controller (the ease-mpe keygrids are by default). Marked, the router gets its lower zone (zmip_set_mpe_zones: 15
member channels, master channel 1), it is in MULTI mode, recording and "MPE input here" treat it as MPE. Checked:
switching it (applied at once, the next autoconnect pass requested), the autoconnect pass applying it (a device
coming, one going, a reset), the MIDI capture state round trip (a device that is away included), the Tk and Qt
options; the MPE input button's device choice: one device as before, several listed, each chain its own."""

from types import SimpleNamespace

import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from zyngine.zynthian_state_manager import zynthian_state_manager as StateManager
from tests.unit.test_mpe_keygrid_device import graph, zmip_of  # noqa: F401 (fixture)
from tests.unit.test_mpe_cc74 import KEYBOARD, KEYGRID, Port, chain, router  # noqa: F401 (fixture)
from tests.unit.test_mpe_input_select import FakeUI, manager

LINN = "jackrtpmidid:rtpmidi_out"   # (a network MIDI port: autoconnect takes it as hardware; the "LinnStrument")
LINN_UID = "NET:rtp_out"            # (its uid, build_midi_port_name)


def marked(graph, name):
    zmip = zmip_of(name)
    return zac.is_mpe_input_zmip(zmip), graph.flags.get((zmip, "mpe")), graph.flags.get((zmip, "acti"), 1)


# ---------------------------------------------------------------------------
# The option and autoconnect
# ---------------------------------------------------------------------------

def test_a_device_is_off_by_default_the_keygrid_on(graph):
    graph.jack.add(LINN)
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    assert marked(graph, LINN) == (False, (0, 0), 1)
    assert marked(graph, "ease-mpe:mpe_out") == (True, (15, 0), 0)
    assert zac.get_mpe_input_zmips() == [zmip_of("ease-mpe:mpe_out")]


def test_switching_it_applies_at_once_and_requests_a_pass(graph, monkeypatch):
    requests = []
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: requests.append(fast))
    graph.jack.add(LINN)
    graph.run()
    zmip = zmip_of(LINN)
    assert zac.set_mpe_device(zmip, True)
    assert marked(graph, LINN) == (True, (15, 0), 0) and zac.devices_in_mode[zmip] == 0
    assert zac.mpe_device_uids == {LINN_UID: True} and requests == [False]
    assert zac.get_mpe_input_zmips() == [zmip]
    # the next pass keeps it (the step ring's marks: route_zynseq_record_inputs)
    graph.run()
    assert marked(graph, LINN) == (True, (15, 0), 0)
    assert zac.set_mpe_device(zmip, False)
    assert marked(graph, LINN) == (False, (0, 0), 1) and zac.mpe_device_uids == {}
    # the keygrid switched off: an explicit False, its default back when on again
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    kg = zmip_of("ease-mpe:mpe_out")
    zac.set_mpe_device(kg, False)
    assert zac.mpe_device_uids == {"ease-mpe:mpe_out": False} and marked(graph, "ease-mpe:mpe_out")[:2] == (False, (0, 0))
    zac.set_mpe_device(kg, True)
    assert zac.mpe_device_uids == {}


def test_a_marked_device_coming_back_is_an_mpe_device_again(graph):
    graph.jack.add(LINN)
    graph.run()
    zac.set_mpe_device(zmip_of(LINN), True)
    graph.jack.remove(LINN)
    graph.run()
    # (its slot's MULTI mode isn't the next device's default)
    assert graph.flags[(0, "acti")] == 1 and graph.flags[(0, "mpe")] == (0, 0)
    graph.jack.add(LINN)
    graph.run()
    assert marked(graph, LINN) == (True, (15, 0), 0)


def test_a_reset_gives_every_device_its_default(graph):
    graph.jack.add(LINN)
    graph.jack.add("ease-mpe:mpe_out")
    graph.run()
    zac.set_mpe_device(zmip_of(LINN), True)
    zac.set_mpe_device(zmip_of("ease-mpe:mpe_out"), False)
    StateManager.set_midi_capture_state(graph.sm, None, False)
    assert zac.mpe_device_uids == {}
    assert marked(graph, LINN) == (False, (0, 0), 1)
    assert marked(graph, "ease-mpe:mpe_out") == (True, (15, 0), 0)


def test_the_record_routes_mark_the_zones(graph, zyncore):
    graph.jack.add("QmidiNet:out")
    graph.jack.add(LINN)
    graph.run()
    zac.set_mpe_device(zmip_of(LINN), True)
    zyncore.log.clear()
    zac.route_zynseq_record_inputs()
    zones = {z: (lo, up) for z, lo, up in zyncore.calls_to("zmip_set_mpe_zones")}
    assert zones == {0: (0, 0), 1: (15, 0), 2: (0, 0), 3: (0, 0)}


# ---------------------------------------------------------------------------
# The MIDI capture state (snapshot, ZS3)
# ---------------------------------------------------------------------------

def capture_state(graph):
    graph.sm.chain_manager = SimpleNamespace(midi_cc_binding={})
    graph.sm.ctrldev_manager.get_state_drivers = lambda: {}
    graph.sm.ctrldev_manager.hid_drivers = []
    graph.sm.ctrldev_manager.is_hid_uid = lambda uid: False
    graph.sm.audio2midi_in = [[], []]
    return StateManager.get_midi_capture_state(graph.sm)


def test_the_option_round_trips_through_the_capture_state(graph, monkeypatch):
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: None)
    monkeypatch.setattr(zynautoconnect, "get_midi_in_devid_by_uid", zac.get_midi_in_devid_by_uid)
    graph.jack.add(LINN)
    graph.jack.add("QmidiNet:out")
    graph.run()
    zac.set_mpe_device(zmip_of(LINN), True)
    state = capture_state(graph)
    assert state[LINN_UID]["mpe_device"] is True and state["NET:qmidi_out"]["mpe_device"] is False
    assert state[LINN_UID]["zmip_input_mode"] is False
    # another state (the defaults), then this one again
    StateManager.set_midi_capture_state(graph.sm, None, False)
    assert marked(graph, LINN) == (False, (0, 0), 1)
    StateManager.set_midi_capture_state(graph.sm, state, False)
    assert marked(graph, LINN) == (True, (15, 0), 0)
    # a state without the key: the device's default
    StateManager.set_midi_capture_state(graph.sm, {LINN_UID: {"zmip_input_mode": True, "routed_chains": []}}, False)
    assert marked(graph, LINN) == (False, (0, 0), 1)


def test_a_state_loaded_while_the_device_is_away_applies_when_it_comes(graph):
    StateManager.set_midi_capture_state(graph.sm, {LINN_UID: {"zmip_input_mode": False, "zmip_sysex": False,
                                                              "routed_chains": [1], "mpe_device": True}}, False)
    assert zac.is_mpe_device_uid(LINN_UID)
    graph.jack.add(LINN)
    graph.run()
    assert marked(graph, LINN) == (True, (15, 0), 0)


def test_an_mpe_device_is_multi_whatever_the_state_says(graph):
    graph.jack.add(LINN)
    graph.run()
    StateManager.set_midi_capture_state(graph.sm, {LINN_UID: {"zmip_input_mode": True, "routed_chains": [0],
                                                              "mpe_device": True}}, False)
    assert marked(graph, LINN) == (True, (15, 0), 0)


# ---------------------------------------------------------------------------
# The options (Tk and Qt)
# ---------------------------------------------------------------------------

class QtUI:
    def __init__(self):
        self.options = None
        self.state_manager = SimpleNamespace(ctrldev_manager=None)

    def show_options(self, title, opts):
        self.options = (title, opts)

    def show_info(self, text):
        raise AssertionError(text)


def test_the_qt_option_toggles_it(graph, monkeypatch):
    routing = pytest.importorskip("zynqt.screens.routing")
    monkeypatch.setattr(routing, "device_drivers", lambda sm, idev: [])
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: None)
    graph.jack.add(LINN)
    graph.run()
    zmip = zmip_of(LINN)
    ui = QtUI()

    def options():
        routing.show_device_options(ui, True, zmip, lambda: None)
        return {o[0]: o for o in ui.options[1]}
    opts = options()
    assert "☐ MPE device" in opts and "Input mode (Multitimbral, MPE)" not in opts
    opts["☐ MPE device"][1]()
    assert marked(graph, LINN) == (True, (15, 0), 0)
    opts = options()
    assert "☒ MPE device" in opts
    # the input mode isn't a choice while it is an MPE device
    assert opts["Input mode (Multitimbral, MPE)"][1] is None
    opts["☒ MPE device"][1]()
    assert marked(graph, LINN) == (False, (0, 0), 1)


def test_the_tk_option_toggles_it(graph, monkeypatch):
    from zyngui import zynthian_gui_midi_config as tk
    monkeypatch.setattr(tk, "device_drivers", lambda sm, idev: [])
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: None)
    graph.jack.add(LINN)
    graph.run()
    zmip = zmip_of(LINN)
    gui = SimpleNamespace(midi_input=True, list_data=[(LINN, zmip, LINN)], index=0,
                          zyngui=SimpleNamespace(state_manager=None), show_options=lambda: None,
                          update_list=lambda: None)
    title, opts = tk.zynthian_gui_midi_config.get_options(gui, zmip)
    assert opts["\u2610 MPE device"][0] == "MPE_DEVICE/ON"
    tk.zynthian_gui_midi_config.menu_cb(gui, "\u2610 MPE device", "MPE_DEVICE/ON", "S")
    assert marked(graph, LINN) == (True, (15, 0), 0)
    title, opts = tk.zynthian_gui_midi_config.get_options(gui, zmip)
    assert opts["\u2612 MPE device"][0] == "MPE_DEVICE/OFF"
    assert "Input mode (Multitimbral, MPE)" in opts and "Input mode (Active chain)" not in opts
    tk.zynthian_gui_midi_config.menu_cb(gui, "\u2612 MPE device", "MPE_DEVICE/OFF", "S")
    assert marked(graph, LINN) == (False, (0, 0), 1)


# ---------------------------------------------------------------------------
# Several MPE devices: each chain its own (chain manager, the MPE input button)
# ---------------------------------------------------------------------------

@pytest.fixture
def two(router):
    """The keygrid (zmip 2) and a keyboard (zmip 0) marked "MPE device"; chains a, b, c on all channels"""
    router.devices[KEYBOARD] = Port(LINN_UID, "LinnStrument")
    zac.set_mpe_device_uid(LINN_UID, True)
    a, b, c = chain(1, 0xFFFF), chain(2, 0xFFFF), chain(3, 0xFFFF)
    return router, manager(a, b, c), a, b


def test_the_device_list_and_only_routes(two):
    router, cm, a, b = two
    assert zac.get_mpe_input_zmips() == [KEYBOARD, KEYGRID]
    assert cm.mpe_input_devices(a) == [{"zmip": KEYBOARD, "name": "LinnStrument", "routing": "shared"},
                                       {"zmip": KEYGRID, "name": "MPE keygrid", "routing": "shared"}]
    # the keygrid for a, the LinnStrument for b: at the same time
    assert cm.route_mpe_input(a, "only", KEYGRID)
    assert cm.route_mpe_input(b, "only", [KEYBOARD])
    assert [d["routing"] for d in cm.mpe_input_devices(a)] == ["off", "on"]
    assert [d["routing"] for d in cm.mpe_input_devices(b)] == ["on", "off"]
    assert [z for z in range(16) if router.routes[(z, KEYGRID)]] == [a.zmop_index]
    assert [z for z in range(16) if router.routes[(z, KEYBOARD)]] == [b.zmop_index]
    # the chain's routing over all its devices; per device
    assert cm.mpe_input_routing(a, KEYGRID) == "on" and cm.mpe_input_routing(a, KEYBOARD) == "off"
    # one device back to all chains: the other's choice stays
    cm.route_mpe_input(a, "all", KEYGRID)
    assert [d["routing"] for d in cm.mpe_input_devices(b)] == ["on", "shared"]
    assert [d["routing"] for d in cm.mpe_input_devices(a)] == ["off", "shared"]
    # a device that isn't an MPE device can't be routed so
    assert not cm.route_mpe_input(a, "only", 5)


def test_no_list_without_midi_input(two):
    router, cm, a, b = two
    a.zmop_index = None
    assert cm.mpe_input_devices(a) == []


@pytest.fixture
def qt():
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    from zynqt.mpe_input import MpeInput
    return MpeInput


def test_the_button_lists_several_devices(qt, two):
    router, cm, a, b = two
    ui = FakeUI(cm)
    m = qt(ui)
    m.refresh()
    assert m.shown and m.state == "shared" and m.deviceCount == 2 and m.deviceName == ""
    m.tap()
    title, options = ui.options[-1]
    assert [o[0] for o in options] == ["MPE device for this chain",
                                       "\u25e9 LinnStrument (this chain and others)",
                                       "\u25e9 MPE keygrid (this chain and others)",
                                       "All MPE devices: all chains"]
    ui.choose("\u25e9 MPE keygrid")
    assert [d["routing"] for d in cm.mpe_input_devices(a)] == ["off", "on"]
    assert m.state == "on" and m.deviceName == "MPE keygrid" and ui.infos[-1].startswith("MPE keygrid: ")
    # chain b: the LinnStrument; a keeps the keygrid
    cm.active_chain = b
    m.tap()
    ui.choose("\u25e9 LinnStrument")
    assert [d["routing"] for d in cm.mpe_input_devices(b)] == ["on", "off"]
    assert [d["routing"] for d in cm.mpe_input_devices(a)] == ["off", "on"]
    # the device already here: its menu
    m.tap()
    title, options = ui.options[-1]
    assert options[1][0] == "\u2612 LinnStrument (this chain only)"
    ui.choose("\u2612 LinnStrument")
    title, options = ui.options[-1]
    assert [o[0] for o in options] == ["LinnStrument: this chain only", "Back to all chains", "Off for this chain"]
    ui.choose("Back to all chains")
    assert [d["routing"] for d in cm.mpe_input_devices(b)] == ["shared", "off"]
    assert [d["routing"] for d in cm.mpe_input_devices(a)] == ["shared", "on"]
    # the CUIA's device: straight to it
    m.route_here(b, KEYGRID)
    assert [d["routing"] for d in cm.mpe_input_devices(b)] == ["off", "on"]


def test_one_device_as_before(qt, router):
    a, b = chain(1, 0xFFFF), chain(2, 0xFFFF)
    cm = manager(a, b)
    ui = FakeUI(cm)
    m = qt(ui)
    m.refresh()
    assert m.deviceCount == 1
    m.tap()
    assert cm.mpe_input_routing(a) == "on" and not ui.options and ui.infos[-1].startswith("MPE input:")


def test_the_button_is_hidden_without_an_mpe_device(qt, router):
    zac.set_mpe_device_uid("ease-mpe:mpe_out", False)
    a = chain(1, 0xFFFF)
    ui = FakeUI(manager(a))
    m = qt(ui)
    m.refresh()
    assert not m.shown and m.deviceCount == 0


# ---------------------------------------------------------------------------
# The per-input channel rule: a chain taking MPE keeps its channel, its MPE devices' routes pass all channels
# ---------------------------------------------------------------------------

def chans_all(zyncore, iz):
    """The last route channel mode per zmip a zmop got"""
    modes = {}
    for z, zmip, v in zyncore.calls_to("zmop_set_route_chans_all"):
        if z == iz:
            modes[zmip] = v
    return modes


@pytest.fixture
def ui_zmip(zyncore):
    zyncore.set_return("zmip_get_ctrl_index", lambda: 27)
    return 28


def test_a_per_note_chain_with_mpe_input_keeps_its_channel(router, zyncore, ui_zmip, monkeypatch):
    from tests.unit.test_mpe_expander import amyx_chain
    monkeypatch.setattr(zac, "max_num_devs", 4)
    c, _ = amyx_chain(4)
    c.mpe_expander = object()
    c.mpe_input = True
    zyncore.log.clear()
    c.apply_zmop_midi_chan()
    assert ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    assert ("zmop_set_midi_chan_all", (3,)) not in zyncore.log
    # the keygrid (zmip 2) and the UI input on all channels; the keyboard (zmip 0) on the chain's channel
    assert chans_all(zyncore, 3) == {0: 0, 1: 0, KEYGRID: 1, 3: 0, ui_zmip: 1}
    # MPE controller input off: no such route
    c.mpe_input = False
    zyncore.log.clear()
    c.apply_zmop_midi_chan()
    assert set(chans_all(zyncore, 3).values()) == {0}


def test_an_mpe_synth_on_its_channel_takes_mpe_from_its_devices(router, zyncore, ui_zmip, monkeypatch):
    from tests.unit.test_mpe_expander import amyx_chain
    monkeypatch.setattr(zac, "max_num_devs", 4)
    c, proc = amyx_chain(4)
    assert c.takes_mpe_input()
    zyncore.log.clear()
    c.init_MPE()
    c.apply_zmop_midi_chan()
    mcm = [args for name, args in zyncore.log if name == "zmop_send_ccontrol_change"]
    assert mcm == [(3, 0, 0x65, 0), (3, 0, 0x64, 6), (3, 0, 6, 15)]
    assert ("zmop_set_midi_chan", (3, 4)) in zyncore.log
    assert chans_all(zyncore, 3)[KEYGRID] == 1 and chans_all(zyncore, 3)[KEYBOARD] == 0
    # the keyboard marked "MPE device": its route too, at once
    monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(chains={1: c}))
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: None)
    router.devices[KEYBOARD].aliases = [LINN_UID, "LinnStrument"]
    zac.set_mpe_device(KEYBOARD, True)
    assert chans_all(zyncore, 3)[KEYBOARD] == 1
    # a synth without the MPE flag: a plain chain
    proc.eng_info["URL"] = "urn:other"
    zyncore.log.clear()
    c.apply_zmop_midi_chan()
    assert not c.takes_mpe_input() and set(chans_all(zyncore, 3).values()) == {0}
