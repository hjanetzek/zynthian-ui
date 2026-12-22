"""The recording offset per MIDI input device (docs/architecture.md "Recording offset"): hand-set ms per device uid
(clamped 0..500, kept while a device is away, saved in the MIDI capture state), converted to frames at the sample
rate; the auto part, a period per loop through zynthian, found in the JACK graph (find_record_loops) on every
autoconnect pass and on connection or buffer size changes; both given to zynseq (set_record_offset) only when
changed; the Tk and Qt options."""

from types import SimpleNamespace

import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from zyngine.zynthian_state_manager import zynthian_state_manager as StateManager
from zyngui.zynthian_midi_config_data import parse_record_offset, record_offset_measure_text
from tests.unit.test_mpe_keygrid_device import graph, zmip_of  # noqa: F401 (fixture)
from tests.unit.test_mpe_device_option import LINN, LINN_UID, capture_state

ROUTER_OUTS = [f"ZynMidiRouter:ch{i}_out" for i in range(2)] + ["ZynMidiRouter:dev0_out", "ZynMidiRouter:step_out"]


@pytest.fixture
def offsets(graph, monkeypatch):
    """The graph fixture with a zynseq that records what it is given"""
    applied = []
    graph.sm.zynseq = SimpleNamespace(set_record_offset=lambda zmip, frames: applied.append((zmip, frames)))
    for name, value in (("record_offset_uids", {}), ("record_offset_loops", {}), ("record_offset_applied", {}),
                        ("record_offset_period", 256), ("record_offset_rate", 48000),
                        ("record_offset_check", False)):
        monkeypatch.setattr(zac, name, value)
    graph.jack.blocksize = 256
    graph.jack.samplerate = 48000
    graph.applied = applied
    return graph


def edges_of(*pairs):
    edges = {}
    for src, dst in pairs:
        edges.setdefault(src, []).append(dst)
    return edges


# ---------------------------------------------------------------------------
# The loop detection (a pure function of the graph)
# ---------------------------------------------------------------------------

DEV = {0: "ZynMidiRouter:dev0_in", 1: "ZynMidiRouter:dev1_in", 2: "ZynMidiRouter:dev2_in"}


def test_a_processor_fed_by_the_router_feeding_a_device_input_is_a_loop():
    edges = edges_of(("ZynMidiRouter:ch0_out", "zynmod:mpe_in_1"), ("zynmod:mpe_out_1", "ZynMidiRouter:dev1_in"),
                     ("a2j:Keyboard [20] (capture): MIDI 1", "ZynMidiRouter:dev0_in"))
    assert zac.find_record_loops(edges, DEV) == {1: 1}


def test_a_chain_of_processors_is_one_loop():
    edges = edges_of(("ZynMidiRouter:ch0_out", "jalv-arp:in"), ("jalv-arp:out", "jalv-chord:in"),
                     ("jalv-chord:out", "ZynMidiRouter:dev2_in"))
    assert zac.find_record_loops(edges, DEV) == {2: 1}


def test_a_client_not_fed_by_the_router_is_no_loop():
    """The keygrid (no input), a ctrldev driver's MIDI processor between a device and its input, zynseq"""
    edges = edges_of(("ease-mpe:mpe_out", "ZynMidiRouter:dev0_in"),
                     ("a2j:Launchpad (capture)", "midiproc_lp:in_1"), ("midiproc_lp:out_1", "ZynMidiRouter:dev1_in"),
                     ("zynseq:output", "ZynMidiRouter:step_in"), ("ZynMidiRouter:ch0_out", "synth:midi_in"))
    assert zac.find_record_loops(edges, DEV) == {}


def test_hardware_and_bridges_end_a_path():
    """Out to a hardware port or a MIDI network bridge and back is the device's latency (hand-set), not a loop
    through zynthian: those input ports are terminal"""
    edges = edges_of(("ZynMidiRouter:dev0_out", "QmidiNet:in"), ("QmidiNet:out", "ZynMidiRouter:dev0_in"),
                     ("ZynMidiRouter:dev1_out", "system:midi_playback_1"),
                     ("system:midi_capture_1", "ZynMidiRouter:dev1_in"))
    assert zac.find_record_loops(edges, DEV, {"QmidiNet:in", "system:midi_playback_1"}) == {}
    # without the terminal ports the bridge and the hardware client would close cycles
    assert zac.find_record_loops(edges, DEV) == {0: 1, 1: 1}


# ---------------------------------------------------------------------------
# The setting and its frames
# ---------------------------------------------------------------------------

def test_the_hand_set_offset_is_kept_per_uid_clamped_and_converted(offsets):
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    assert zac.set_record_offset_ms(zmip, 12.5)
    assert zac.record_offset_uids == {LINN_UID: 12.5}
    assert zac.record_offset_frames(zmip) == 600
    assert (zmip, 600) in offsets.applied
    zac.set_record_offset_ms(zmip, 900)
    assert zac.get_record_offset_ms(zmip) == 500 and zac.record_offset_frames(zmip) == 24000
    zac.set_record_offset_ms(zmip, -3)
    assert zac.get_record_offset_ms(zmip) == 0 and zac.record_offset_uids == {}
    assert offsets.applied[-1] == (zmip, 0)
    assert not zac.set_record_offset_ms(3, 5)       # no device there


def test_only_changes_reach_zynseq(offsets):
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    zac.set_record_offset_ms(zmip, 10)
    n = len(offsets.applied)
    zac.apply_record_offsets()
    offsets.run()
    assert len(offsets.applied) == n
    zac.apply_record_offsets(force=True)
    assert len(offsets.applied) == n + zac.max_num_devs


def test_a_device_away_keeps_its_offset_its_slot_gets_none(offsets):
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    zac.set_record_offset_ms(zmip, 20)
    offsets.jack.remove(LINN)
    offsets.run()
    assert zac.record_offset_uids == {LINN_UID: 20}
    assert offsets.applied[-1] == (zmip, 0)
    offsets.jack.add(LINN)
    offsets.run()
    assert offsets.applied[-1] == (zmip_of(LINN), 960)


# ---------------------------------------------------------------------------
# The auto part on the graph's changes
# ---------------------------------------------------------------------------

def loop_graph(offsets, zmip):
    """A processor fed by the router feeding the device's input (as a manual connection)"""
    connections = {"ZynMidiRouter:ch0_out": ["mpe-x:in"], "mpe-x:out": [f"ZynMidiRouter:dev{zmip}_in"]}
    for name in ("ZynMidiRouter:ch0_out", "mpe-x:out"):
        offsets.jack.add(name)

    def get_all_connections(port):
        name = getattr(port, "name", port)
        return [SimpleNamespace(name=n) for n in connections.get(name, [])]
    offsets.jack.get_all_connections = get_all_connections
    return connections


def test_a_loop_gets_a_period_added_to_the_hand_set_offset(offsets):
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    zac.set_record_offset_ms(zmip, 5)
    loop_graph(offsets, zmip)
    offsets.run()
    assert zac.record_offset_loops == {zmip: 1}
    assert zac.get_record_offset_auto(zmip) == (1, 256)
    assert zac.record_offset_frames(zmip) == 240 + 256
    assert offsets.applied[-1] == (zmip, 496)
    assert zac.record_offset_label(zmip) == "5 ms (auto: +1 period)"


def test_a_buffer_size_change_or_a_connection_requests_a_check(offsets, monkeypatch):
    woken = []
    monkeypatch.setattr(zac.wake_event, "set", lambda: woken.append(1))
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    connections = loop_graph(offsets, zmip)
    zac.cb_jack_port_connect(None, None, True)
    assert zac.record_offset_check and woken
    zac.update_record_offset_loops()      # (the thread's run)
    assert not zac.record_offset_check
    assert offsets.applied[-1] == (zmip, 256)
    offsets.jack.blocksize = 1024
    zac.cb_jack_blocksize(1024)
    assert zac.record_offset_check
    zac.update_record_offset_loops()
    assert zac.get_record_offset_auto(zmip) == (1, 1024) and offsets.applied[-1] == (zmip, 1024)
    # the loop undone: no auto part
    connections.pop("mpe-x:out")
    zac.update_record_offset_loops()
    assert zac.record_offset_loops == {} and offsets.applied[-1] == (zmip, 0)
    assert zac.record_offset_label(zmip) == "0 ms"


# ---------------------------------------------------------------------------
# The MIDI capture state (snapshot, ZS3)
# ---------------------------------------------------------------------------

def test_the_offset_round_trips_through_the_capture_state(offsets, monkeypatch):
    monkeypatch.setattr(zac, "request_midi_connect", lambda fast=False: None)
    monkeypatch.setattr(zynautoconnect, "get_midi_in_devid_by_uid", zac.get_midi_in_devid_by_uid)
    offsets.jack.add(LINN)
    offsets.jack.add("QmidiNet:out")
    offsets.run()
    zac.set_record_offset_ms(zmip_of(LINN), 7.5)
    state = capture_state(offsets)
    assert state[LINN_UID]["record_offset_ms"] == 7.5 and state["NET:qmidi_out"]["record_offset_ms"] == 0
    StateManager.set_midi_capture_state(offsets.sm, None, False)       # a reset
    assert zac.record_offset_uids == {} and offsets.applied[-1][1] == 0
    StateManager.set_midi_capture_state(offsets.sm, state, False)
    assert zac.get_record_offset_ms(zmip_of(LINN)) == 7.5
    assert (zmip_of(LINN), 360) in offsets.applied


def test_a_state_for_a_device_that_is_away_applies_when_it_comes(offsets):
    StateManager.set_midi_capture_state(offsets.sm, {LINN_UID: {"zmip_input_mode": True, "routed_chains": [],
                                                                "record_offset_ms": 30}}, False)
    assert zac.record_offset_uids == {LINN_UID: 30}
    offsets.jack.add(LINN)
    offsets.run()
    assert offsets.applied[-1] == (zmip_of(LINN), 1440)


# ---------------------------------------------------------------------------
# The options (Tk and Qt) and their helpers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, ms", [("12", 12.0), ("12.5", 12.5), ("7 ms", 7.0), ("3,5", 3.5), ("x", None)])
def test_typed_offsets(text, ms):
    assert parse_record_offset(text) == ms


def test_the_measure_result_text():
    assert "loopback" in record_offset_measure_text(None)
    assert record_offset_measure_text(4.2) == "Round trip 4.2 ms: recording offset set."


def test_measuring_without_an_output_does_nothing(offsets):
    offsets.jack.add(LINN)
    offsets.run()
    assert zac.get_record_offset_measure_ports(zmip_of(LINN)) is None
    assert zac.measure_record_offset(zmip_of(LINN)) is None


def test_a_measured_round_trip_becomes_the_offset(offsets, monkeypatch):
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    monkeypatch.setattr(zac, "get_record_offset_measure_ports", lambda z: ("dev:out", "dev:in"))
    from zynautoconnect import zynthian_midi_latency
    monkeypatch.setattr(zynthian_midi_latency, "measure_round_trip", lambda out, inp: 480)
    assert zac.measure_record_offset(zmip) == 10.0
    assert zac.get_record_offset_ms(zmip) == 10


def test_the_tk_options_offer_the_offset(offsets, monkeypatch):
    from zyngui import zynthian_gui_midi_config as tk
    monkeypatch.setattr(tk, "device_drivers", lambda sm, idev: [])
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    zac.set_record_offset_ms(zmip, 4)
    numpad = []
    gui = SimpleNamespace(midi_input=True, list_data=[(LINN, zmip, LINN)], index=0,
                          zyngui=SimpleNamespace(state_manager=None, show_numpad=lambda cb, text, n: numpad.append(
                              (cb, text))),
                          show_options=lambda: None, update_list=lambda: None)
    gui.set_record_offset = lambda idev, text: tk.zynthian_gui_midi_config.set_record_offset(gui, idev, text)
    title, opts = tk.zynthian_gui_midi_config.get_options(gui, zmip)
    assert opts["Recording offset: 4 ms"][0] == "RECORD_OFFSET"
    assert "Measure recording offset" not in opts       # (no output device)
    tk.zynthian_gui_midi_config.menu_cb(gui, "Recording offset: 4 ms", "RECORD_OFFSET", "S")
    cb, text = numpad[-1]
    assert text == "4"
    cb("15")
    assert zac.get_record_offset_ms(zmip) == 15
    cb("abc")                                            # not a number: unchanged
    assert zac.get_record_offset_ms(zmip) == 15
    # a loop: shown with its auto part
    loop_graph(offsets, zmip)
    offsets.run()
    title, opts = tk.zynthian_gui_midi_config.get_options(gui, zmip)
    assert "Recording offset: 15 ms (auto: +1 period)" in opts


def test_the_qt_options_offer_the_offset(offsets, monkeypatch):
    pytest.importorskip("PySide6")
    routing = pytest.importorskip("zynqt.screens.routing")
    monkeypatch.setattr(routing, "device_drivers", lambda sm, idev: [])
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    shown, edits = [], []
    ui = SimpleNamespace(show_options=lambda title, opts: shown.append(opts),
                         edit_value=lambda *a: edits.append(a), show_info=lambda *a: None,
                         state_manager=SimpleNamespace(ctrldev_manager=SimpleNamespace()))
    routing.show_device_options(ui, True, zmip, lambda: None)
    opts = {o[0]: o for o in shown[-1]}
    assert "Recording offset: 0 ms" in opts and "Measure recording offset" not in opts
    opts["Recording offset: 0 ms"][1]()
    title, value, vmin, vmax, action = edits[-1]
    assert (value, vmin, vmax) == (0, 0, 500)
    action(25)
    assert zac.get_record_offset_ms(zmip) == 25
    # a device with an output: the measure action, run in the background
    for mod in (zac, zynautoconnect):      # (routing.py calls the package's names)
        monkeypatch.setattr(mod, "get_record_offset_measure_ports", lambda z: ("dev:out", "dev:in"))
        monkeypatch.setattr(mod, "measure_record_offset", lambda z: 3.5)
    infos = []
    ui.show_info = lambda text, ms=0: infos.append(text)
    ui.run_background = lambda task, done: done(task())
    routing.show_device_options(ui, True, zmip, lambda: None)
    opts = {o[0]: o for o in shown[-1]}
    opts["Measure recording offset"][1]()
    assert infos[-1] == "Round trip 3.5 ms: recording offset set."


# ---------------------------------------------------------------------------
# zynsmf (MIDI file recording): the same offsets, its input from the router's output rings
# ---------------------------------------------------------------------------

def test_zynsmf_gets_the_same_offsets_as_zynseq(offsets, monkeypatch):
    smf = []
    monkeypatch.setattr(zac.zynsmf, "set_record_offset", lambda zmip, frames: smf.append((zmip, frames)))
    offsets.jack.add(LINN)
    offsets.run()
    zmip = zmip_of(LINN)
    zac.set_record_offset_ms(zmip, 12.5)
    assert (zmip, 600) in smf and smf == offsets.applied
    zac.apply_record_offsets(force=True)
    assert smf == offsets.applied


def test_no_offsets_for_zynsmf_before_zynseq(offsets, monkeypatch):
    """What was applied is kept once for both recorders: without zynseq neither gets anything"""
    smf = []
    monkeypatch.setattr(zac.zynsmf, "set_record_offset", lambda zmip, frames: smf.append((zmip, frames)))
    offsets.sm.zynseq = None
    zac.apply_record_offsets(force=True)
    assert smf == [] and zac.record_offset_applied == {}


def test_the_chains_outputs_dont_feed_zynsmf_through_jack(offsets):
    """zynsmf records from the output rings: no ch*_out -> zynsmf:midi_in edge (no router <-> zynsmf loop)"""
    for name in ROUTER_OUTS:
        offsets.jack.add(name)
    offsets.run()
    assert not [c for c in offsets.jack.connections if str(getattr(c[1], "name", c[1])).startswith("zynsmf:")]


def test_the_state_manager_hands_zynsmf_the_chains_output_rings(monkeypatch):
    """attach_zynsmf_record_rings: zyncore's ring of each chain zmop ch0..ch15 (not mod_out) to zynsmf's slot of
    the same index"""
    import zyngine.zynthian_state_manager as smod
    given = {}
    monkeypatch.setattr(smod, "lib_zyncore", SimpleNamespace(zmop_get_out_ring=lambda izmop: 0x1000 + izmop))
    monkeypatch.setattr(smod, "libsmf", SimpleNamespace(
        setRecordRing=lambda slot, ring: given.__setitem__(slot, ring) or 0))
    assert StateManager.attach_zynsmf_record_rings(SimpleNamespace()) is True
    assert given == {i: 0x1000 + i for i in range(16)}
    # a ring zynsmf refuses, or none
    monkeypatch.setattr(smod, "libsmf", SimpleNamespace(setRecordRing=lambda slot, ring: -1))
    assert StateManager.attach_zynsmf_record_rings(SimpleNamespace()) is False
    monkeypatch.setattr(smod, "lib_zyncore", SimpleNamespace(zmop_get_out_ring=lambda izmop: None))
    monkeypatch.setattr(smod, "libsmf", SimpleNamespace(setRecordRing=lambda slot, ring: 0))
    assert StateManager.attach_zynsmf_record_rings(SimpleNamespace()) is False
