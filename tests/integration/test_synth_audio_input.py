"""A synth with audio inputs on the real state manager (docs/architecture.md "Synths with audio
inputs"): the chain's audio input reaches the synth, none by default; the chain manager's graph
and the side chains show an "Audio Input" node for such chains once an input is set (many synths
have audio inputs nobody uses: synthv1, Surge XT, JUCE default buses), never for other synths; the inputs round-trip through snapshots and ZS3s, older snapshots
load unchanged; the chain options (Tk, Qt) offer "Audio input (...)..." for such chains only;
the Qt chain manager draws the node's line into the synth."""

import json
from types import SimpleNamespace

import pytest

from zyngine.zynthian_engine import zynthian_engine

pytestmark = pytest.mark.integration


class FakeSynth(zynthian_engine):
    """A synth without a process; has_audio_inputs as its plugin says"""

    audio_inputs = True

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.name = "Fake Modal"
        self.nickname = "XS"
        self.jackname = "FakeModal-01"

    def has_audio_inputs(self):
        return self.audio_inputs

    def get_controllers_dict(self, processor):
        return processor.controllers_dict

    def send_controller_value(self, zctrl):
        pass

    def get_bank_list(self, processor=None):
        return [("", None, "", None)]

    def get_preset_list(self, bank, processor=None):
        return [("", None, "", None)]

    def set_preset(self, processor, preset, preload=False):
        return True


class PlainSynth(FakeSynth):
    audio_inputs = False

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.name = "Fake Plain"
        self.jackname = "FakePlain-01"


def info(name, engine):
    return {"NAME": name, "TITLE": name, "TYPE": "MIDI Synth", "CAT": "Synth", "ENABLED": True,
            "ENGINE": engine, "URL": "", "UI": "", "DESCR": "", "INDEX": 0, "QUALITY": 0, "COMPLEX": 0,
            "EDIT": 0}


@pytest.fixture
def cm(state_manager, fake_autoconnect, monkeypatch):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    cm.get_engine_info()
    monkeypatch.setitem(cm.engine_info, "XS", info("Fake Modal", FakeSynth))
    monkeypatch.setitem(cm.engine_info, "XP", info("Fake Plain", PlainSynth))
    fake_autoconnect.acquire_lock.return_value = True        # (the chains build their routes)
    fake_autoconnect.get_audio_capture_ports.return_value = [
        SimpleNamespace(name=f"system:capture_{i}", aliases=[]) for i in range(1, 5)]
    return cm


def synth_chain(cm, eng_code="XS", chain_id=1):
    """A synth chain as the UI makes it (ADD -> Synth: no audio thru), with its mixer strip"""
    assert cm.add_chain(chain_id, midi_chan=chain_id - 1, audio_thru=False) == chain_id
    synth = cm.add_processor(chain_id, eng_code)
    assert synth is not None and synth.type == "MIDI Synth"
    cm.add_processor(chain_id, "MI")
    chain = cm.get_chain(chain_id)
    assert chain.zynmixer_proc is not None
    return chain, synth


def test_default_no_input_then_the_picked_one(cm):
    chain, synth = synth_chain(cm)
    assert chain.synth_takes_audio()
    assert chain.audio_in == []
    assert chain.audio_routes[synth.get_jackname()] == []
    chain.toggle_audio_in(1)
    chain.toggle_audio_in(2)
    assert chain.audio_routes[synth.get_jackname()] == ["^system:capture_1$|^system:capture_2$"]
    chain.toggle_audio_in(2)
    assert chain.audio_routes[synth.get_jackname()] == ["^system:capture_1$"]


def test_other_synths_unchanged(cm):
    chain, synth = synth_chain(cm, "XP")
    chain.toggle_audio_in(1)
    assert not chain.synth_takes_audio()
    assert synth.get_jackname() not in chain.audio_routes


def graph_column(cm, chain_id):
    from zyngui.zynthian_chain_graph import build_chain_graph
    nodes, _ = build_chain_graph(cm)
    return next(col for col in nodes if col[0][0]["chain_id"] == chain_id)


def node_rows(cm, chain_id):
    return [[n["proc"] if isinstance(n["proc"], str) else n["proc"].type for n in row]
            for row in graph_column(cm, chain_id)]


def test_graph_node_beside_the_midi_input_once_set(cm):
    chain, synth = synth_chain(cm)
    assert not [r for r in node_rows(cm, chain.chain_id) if "audio_in" in r]     # no input: no node
    chain.toggle_audio_in(1)
    col = graph_column(cm, chain.chain_id)
    rows = [[n["proc"] if isinstance(n["proc"], str) else n["proc"].type for n in row] for row in col]
    assert rows[1] == ["midi_input", "audio_in"]
    assert rows[2] == ["MIDI Synth"]
    assert ["audio_in"] not in rows                     # not after the synth, as audio thru chains
    node = col[1][1]
    assert node["title"] == "Audio Input" and node["is_src"] and not node["is_dst"]


def test_graph_node_beside_the_last_midi_tool(cm, monkeypatch):
    chain, synth = synth_chain(cm)
    chain.toggle_audio_in(1)
    tool = SimpleNamespace(type="MIDI Tool", get_name=lambda: "Arp", is_bypassed=lambda: False)
    monkeypatch.setattr(chain, "midi_slots", [[tool]])
    rows = [[n["proc"] if isinstance(n["proc"], str) else n["proc"].type for n in row]
            for row in graph_column(cm, chain.chain_id)]
    assert rows[1:4] == [["midi_input"], ["MIDI Tool", "audio_in"], ["MIDI Synth"]]


def test_no_graph_node_for_other_synths(cm):
    chain, synth = synth_chain(cm, "XP")
    chain.toggle_audio_in(1)
    col = graph_column(cm, chain.chain_id)
    assert not [n for row in col for n in row if n["proc"] == "audio_in"]


def test_snapshot_and_zs3_round_trip(state_manager, cm, tmp_path):
    sm = state_manager
    chain, synth = synth_chain(cm)
    chain.toggle_audio_in(3)
    sm.save_zs3("zs3-1", "Mono")
    chain.toggle_audio_in(3)
    chain.toggle_audio_in(1)
    chain.toggle_audio_in(2)
    path = tmp_path / "synth-audio-in.zss"
    assert sm.save_snapshot(str(path))
    data = json.loads(path.read_text())
    assert data["zs3"]["zs3-0"]["chains"]["1"]["audio_in"] == [1, 2]
    # ZS3 recall
    assert sm.load_zs3("zs3-1")
    assert cm.get_chain(1).audio_in == [3]
    # snapshot
    assert sm.load_snapshot(str(path)) is not None
    chain = cm.get_chain(1)
    assert chain.audio_in == [1, 2] and chain.synth_takes_audio()
    synth = chain.synth_slots[0][0]
    assert chain.audio_routes[synth.get_jackname()] == ["^system:capture_1$|^system:capture_2$"]


def test_an_older_snapshot_loads_without_input(state_manager, cm, tmp_path):
    sm = state_manager
    synth_chain(cm)
    path = tmp_path / "old.zss"
    assert sm.save_snapshot(str(path))
    data = json.loads(path.read_text())
    del data["zs3"]["zs3-0"]["chains"]["1"]["audio_in"]        # (a synth chain saved before)
    path.write_text(json.dumps(data))
    assert sm.load_snapshot(str(path)) is not None
    chain = cm.get_chain(1)
    assert chain.audio_in == [] and chain.audio_routes[chain.synth_slots[0][0].get_jackname()] == []


def test_side_chain_node_just_before_the_synth(cm):
    """The Qt chain control's side chain (as Tk's zynthian_side_chain)"""
    pytest.importorskip("PySide6.QtCore")
    from zynqt.screens.control import ChainControl
    chain, synth = synth_chain(cm)
    cc = SimpleNamespace(special_processor=None, chain_manager=cm)
    assert "audio_in" not in [n["proc"] for n in ChainControl._chain_nodes(cc)]   # no input: no node
    assert ChainControl.hasAudioIn.fget(cc)
    chain.toggle_audio_in(1)
    nodes = ChainControl._chain_nodes(cc)
    procs = [n["proc"] if isinstance(n["proc"], str) else n["proc"].type for n in nodes]
    i = procs.index("audio_in")
    assert procs[i + 1] == "MIDI Synth" and procs.count("audio_in") == 1
    assert ChainControl.hasAudioIn.fget(cc)
    plain, _ = synth_chain(cm, "XP", chain_id=2)
    plain.toggle_audio_in(1)
    nodes = ChainControl._chain_nodes(cc)
    assert "audio_in" not in [n["proc"] for n in nodes] and not ChainControl.hasAudioIn.fget(cc)


def chain_options_entries(cm, ui):
    from zynqt.screens.chain_options import ChainOptions
    entries = []
    screen = SimpleNamespace(chain_manager=cm, set_title=lambda t: None, set_entries=entries.extend, ui=ui)
    ChainOptions.fill(screen)
    return {e["title"]: e for e in entries if e.get("title")}


def test_qt_chain_options_audio_input(cm):
    pytest.importorskip("PySide6.QtCore")
    shown = []
    ui = SimpleNamespace(show_screen=shown.append)
    chain, synth = synth_chain(cm)
    titles = chain_options_entries(cm, ui)
    assert "Audio input (none)..." in titles
    titles["Audio input (none)..."]["action"](None)
    assert shown == ["audio_in"]
    chain.toggle_audio_in(1)
    chain.toggle_audio_in(2)
    assert "Audio input (1+2)..." in chain_options_entries(cm, ui)
    synth_chain(cm, "XP", chain_id=2)
    assert not [t for t in chain_options_entries(cm, ui) if t.startswith("Audio input")]


def test_qt_audio_in_screen_toggles_the_synth_chains_inputs(cm):
    pytest.importorskip("PySide6.QtCore")
    from zynqt.screens.routing import AudioIn
    chain, synth = synth_chain(cm)
    entries = []
    screen = SimpleNamespace(target=None, chain_manager=cm, set_title=lambda t: None,
                             set_entries=lambda e, *a: (entries.clear(), entries.extend(e)),
                             capture_ports=[SimpleNamespace(name=f"system:capture_{i}", aliases=[])
                                            for i in range(1, 3)])
    screen._chain = lambda: AudioIn._chain(screen)
    screen.fill = lambda: AudioIn.fill(screen)
    AudioIn.fill(screen)
    assert [e["title"] for e in entries] == ["☐ Input 1", "☐ Input 2"]
    screen.entries = entries
    AudioIn.select_action(screen, 0, "S")
    assert chain.audio_in == [1] and chain.audio_routes[synth.get_jackname()] == ["^system:capture_1$"]


def test_tk_chain_options_audio_input(cm):
    from zyngui.zynthian_gui_chain_options import zynthian_gui_chain_options
    chain, synth = synth_chain(cm)
    screen = zynthian_gui_chain_options.__new__(zynthian_gui_chain_options)
    screen.chain = chain
    screen.list_data = []
    screen.zyngui = SimpleNamespace(chain_manager=cm)
    import zyngui.zynthian_gui_selector_info as base
    orig = base.zynthian_gui_selector_info.fill_list
    try:
        base.zynthian_gui_selector_info.fill_list = lambda self: None
        zynthian_gui_chain_options.fill_list(screen)
    finally:
        base.zynthian_gui_selector_info.fill_list = orig
    rows = [r for r in screen.list_data if r[2].startswith("Audio input")]
    assert [r[2] for r in rows] == ["Audio input (none)..."]
    shown = []
    audio_in = SimpleNamespace(set_chain=lambda c: shown.append(c))
    screen.zyngui = SimpleNamespace(screens={"audio_in": audio_in}, show_screen=shown.append)
    rows[0][0]()
    assert shown == [chain, "audio_in"]


def test_qt_chain_manager_draws_the_line_into_the_synth(cm):
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import QObject, Signal
    from zynqt.screens.chain_manager import ChainManager

    class Bridge(QObject):
        chainsChanged = Signal()
        snapshotLoaded = Signal()
        activeChainChanged = Signal()

    chain, synth = synth_chain(cm)
    chain.toggle_audio_in(1)
    synth_chain(cm, "XP", chain_id=2)
    screen = ChainManager(SimpleNamespace(chain_manager=cm, bridge=Bridge(), current_processor=None))
    screen.build()
    cols = {c["chainId"]: c for c in screen.graph}
    row = cols[1]["rows"][1]
    assert [n["title"] for n in row] == ["MIDI Input", "Audio Input"]
    assert [n["mergeDown"] for n in row] == [False, True] and row[1]["kind"] == "audio"
    assert cols[1]["rows"][2][0]["isDst"]               # the synth: the line from above
    assert not any(n["mergeDown"] for r in cols[2]["rows"] for n in r)



# --- the label -----------------------------------------------------------------------------------

@pytest.mark.parametrize("audio_in, label", [([], "none"), ([1, 2], "1+2"), ([3], "3"), ([1, 2, 4], "1+2, 4")])
def test_inputs_label(audio_in, label):
    from zyngui.zynthian_audio_out_data import audio_inputs_label
    assert audio_inputs_label(SimpleNamespace(audio_in=audio_in)) == label
