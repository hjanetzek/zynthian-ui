"""The Qt UI's parts of modulation chains (docs/modulation.md "Modulation chains") on the real
state manager: ADD -> "Modulation" (the type's status, the Modulator categories in the engine list,
ChainEdit making a new modulation chain with the modulator); the chain options of a modulation
chain ("Add modulator", "MIDI channel" with "none"); the chain manager screen's columns."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import QObject, Signal  # noqa: E402

from tests.integration.test_modulation_chains import FakeModulator  # noqa: E402
from tests.integration.test_modulation_chains import cm  # noqa: E402,F401 (fixture)

pytestmark = pytest.mark.integration


class Modulator(FakeModulator):
    """An LV2 plugin's entry ("JV/...") started as jalv would be: (eng_code, state_manager, False)"""

    def __init__(self, *args):
        super().__init__(args[1] if len(args) > 1 else args[0])


PORTS = dict(audio_in=0, audio_out=0, cv_in=1, cv_out=6, ctl_out=0, midi_in=0)


@pytest.fixture
def plugins(cm, monkeypatch):
    """Two plugins like AMS's LFO (a modulator) and VCO (not one), both enabled"""
    from zyngine import zynthian_lv2
    base = {"TYPE": "Audio Generator", "CAT": "Oscillator", "ENABLED": True, "ENGINE": Modulator, "UI": "",
            "DESCR": "", "INDEX": 0, "QUALITY": 0, "COMPLEX": 0, "EDIT": 0}
    monkeypatch.setitem(cm.engine_info, "JV/AMS LFO", dict(base, NAME="AMS LFO", TITLE="AMS LFO",
                                                           URL="urn:ams:lfo", PORTS=PORTS))
    monkeypatch.setitem(cm.engine_info, "JV/AMS VCO2", dict(base, NAME="AMS VCO2", TITLE="AMS VCO2",
                                                            URL="urn:ams:vco", PORTS=dict(PORTS, audio_out=1)))
    monkeypatch.setattr(zynthian_lv2, "engines", cm.engine_info)
    monkeypatch.setattr(zynthian_lv2, "get_modulator_overrides", lambda: {})
    return cm


class UI:
    def __init__(self):
        self.modified = []
        self.midi_chan_screens = 0

    def modify_chain(self, status):
        self.modified.append(status)

    def set_midi_channel(self):
        self.midi_chan_screens += 1


def add_chain_entries(cm):
    from zynqt.screens.menus import AddChain
    entries = []
    screen = SimpleNamespace(pos=0, chain_manager=cm, ui=UI(), set_title=lambda t: None,
                             set_entries=entries.extend, grid_placeholders=False)
    AddChain.fill(screen)
    return screen, {e["title"]: e for e in entries}


def test_add_modulation_lists_modulators_and_makes_a_modulation_chain(state_manager, plugins):
    cm = plugins
    cm.add_chain(1, midi_chan=0)
    screen, entries = add_chain_entries(cm)
    e = entries["Modulation"]
    assert e["icon"] == "modulation.png"
    e["action"](e)
    [status] = screen.ui.modified
    assert status["type"] == "Modulator" and status["modulation"] and status["midi_chan"] is None
    # the engine list: the modulators by their categories (the VCO isn't one)
    cats = cm.filtered_engines_by_cat("Modulator")
    assert "JV/AMS LFO" in cats["LFO"]
    assert not any("JV/AMS VCO2" in c for c in cats.values())
    # ChainEdit: the engine chosen, no MIDI channel asked: a new modulation chain with it
    from zynqt.chain_edit import ChainEdit
    ce = ChainEdit(state_manager)
    ce.start(status)
    assert ce.next_step() == ("engine", None)
    ce.status["engine"] = "JV/AMS LFO"
    step, (chain_id, proc) = ce.next_step()
    assert step == "done"
    chain = cm.get_chain(chain_id)
    assert chain.is_modulation() and chain.get_modulators() == [proc] and proc.type == "Modulator"
    assert proc.eng_code == "JV/AMS LFO" and chain.zmop_index is None
    assert list(cm.chains).index(chain_id) == list(cm.chains).index(1) + 1     # after the instrument
    assert cm.active_chain is chain


def test_add_modulation_offers_the_zm_modulators(state_manager, plugins):
    """ADD -> Modulation: the ZM modulators in their categories (LFO, Random, MIDI); one chosen
    makes a modulation chain with it, its sources registered; "Add modulator" adds another"""
    cm = plugins
    cm.add_chain(1, midi_chan=0)
    cats = cm.filtered_engines_by_cat("Modulator")
    assert "ZM/LFO" in cats["LFO"] and "ZM/Random" in cats["Random"] and set(cats["MIDI"]) == {"ZM/CC", "ZM/Note"}
    assert "ZM/Envelope" in cats["Envelope"] and "ZM/Slew" in cats["Utility"]
    screen, entries = add_chain_entries(cm)
    e = entries["Modulation"]
    e["action"](e)
    [status] = screen.ui.modified
    from zynqt.chain_edit import ChainEdit
    ce = ChainEdit(state_manager)
    ce.start(status)
    assert ce.next_step() == ("engine", None)
    ce.status["engine"] = "ZM/LFO"
    step, (chain_id, lfo) = ce.next_step()
    assert step == "done" and cm.get_chain(chain_id).get_modulators() == [lfo]
    assert lfo.eng_code == "ZM/LFO" and state_manager.modulation.get_source(f"zm:{lfo.id}:out").owner is lfo
    # chain options: "Add modulator" -> a MIDI note modulator in the same chain
    ce = ChainEdit(state_manager)
    ce.start({"chain_id": chain_id, "type": "Modulator", "midi_thru": False, "audio_thru": False, "slot": None})
    assert ce.next_step() == ("engine", None)
    ce.status["engine"] = "ZM/Note"
    step, (cid, note) = ce.next_step()
    assert step == "done" and cid == chain_id and cm.get_chain(chain_id).get_modulators() == [lfo, note]
    assert len(note.zm_sources) == 11


def test_chain_options_of_a_modulation_chain(plugins):
    from zynqt.screens.chain_options import ChainOptions
    cm = plugins
    chain_id = cm.add_modulation_chain()
    entries = []
    ui = UI()
    screen = SimpleNamespace(chain_manager=cm, set_title=lambda t: None, set_entries=entries.extend, ui=ui,
                             add_processor=lambda t: ChainOptions.add_processor(screen, t))
    ChainOptions.fill(screen)
    titles = {e["title"]: e for e in entries}
    assert "Add modulator" in titles and "MIDI channel (none)" in titles
    assert "Add MIDI-FX processor" not in titles and "Add Audio-FX processor" not in titles
    titles["Add modulator"]["action"](None)
    assert ui.modified == [{"chain_id": chain_id, "type": "Modulator", "midi_thru": False,
                            "audio_thru": False, "slot": None}]
    titles["MIDI channel (none)"]["action"](None)
    assert ui.midi_chan_screens == 1
    cm.set_modulation_midi_chan(chain_id, 9)
    entries.clear()
    ChainOptions.fill(screen)
    assert "MIDI channel (10)" in [e["title"] for e in entries]


def test_midi_channel_screen_offers_none(plugins):
    from zynqt.screens.chain_screens import MidiChannel
    cm = plugins
    chain_id = cm.add_modulation_chain(midi_chan=2)
    cm.set_active_chain_by_id(chain_id)
    entries = []
    backs = []
    screen = SimpleNamespace(chain_manager=cm, mode="SET", set_title=lambda t: None,
                             set_entries=lambda e, i=0: entries.extend(e), ui=SimpleNamespace(back=lambda: backs.append(1)))
    MidiChannel.fill(screen)
    assert entries[0]["data"] == -1 and entries[0]["title"].endswith("NONE (NO MIDI)")
    screen.entries = entries
    MidiChannel.select_action(screen, 0, "S")
    assert cm.get_chain(chain_id).midi_chan is None and cm.get_chain(chain_id).zmop_index is None and backs


class Bridge(QObject):
    chainsChanged = Signal()
    snapshotLoaded = Signal()
    activeChainChanged = Signal()


def test_chain_manager_screen_columns(plugins):
    from zynqt.screens.chain_manager import ChainManager
    cm = plugins
    cm.add_chain(1, midi_chan=0)
    chain_id = cm.add_modulation_chain()
    cm.add_processor(chain_id, "JV/AMS LFO")
    screen = ChainManager(SimpleNamespace(chain_manager=cm, bridge=Bridge(), current_processor=None))
    screen.build()
    cols = {c["chainId"]: c for c in screen.graph}
    col = cols[chain_id]
    assert col["modulation"] and not cols[1]["modulation"]
    assert [r[0]["kind"] for r in col["rows"]] == ["chain", "modulation", "modulation"]
    assert [r[0]["title"] for r in col["rows"]][1:] == ["Fake LFO", "Modulation Strip"]


def test_chain_options_per_note_modulation(plugins):
    """An instrument chain's "Per-note modulation (off)..." while the renderer can run MPE expanders and its
    synth has the MPE flag: on/off, voices (the synth's or a count), legato, MPE controller input; a synth
    without the flag offers setting it; a modulation chain has no voices any more (docs/zynmod.md
    "Per-note modulation")"""
    from zynqt.screens.chain_options import ChainOptions
    from zyngine.zynthian_processor import zynthian_processor
    cm = plugins
    cm.add_chain(1, midi_chan=0)
    chain = cm.get_chain(1)
    synth = zynthian_processor("JV/AMYX Modal Synth", {"TYPE": "MIDI Synth", "NAME": "AMYX Modal Synth", "TITLE": "",
                                                       "CAT": "", "URL": "https://github.com/hjanetzek/amyx/dsp/"
                                                                         "modal_res_synth"})
    chain.synth_slots = [[synth]]
    mpe = {"flag": True}
    modulation = SimpleNamespace(poly_supported=lambda: True, poly_refusal=lambda cid: "",
                                 per_note_status=lambda c: f"{c.get_per_note_voices()} voices" if c.per_note else "")
    proxy = SimpleNamespace(get_active_chain=lambda: chain, engine_takes_mpe=lambda code: mpe["flag"],
                            set_engine_mpe=lambda code, v: mpe.update(flag=v),
                            set_chain_per_note=cm.set_chain_per_note)
    entries, shown = [], []
    ui = UI()
    ui.show_options = lambda title, opts, sel=0: shown.append((title, opts, sel))
    screen = SimpleNamespace(chain_manager=proxy, set_title=lambda t: None, set_entries=entries.extend, ui=ui,
                             state_manager=SimpleNamespace(modulation=modulation), add_processor=lambda t: None)
    screen.show_per_note = lambda c, selected=0: ChainOptions.show_per_note(screen, c, selected)
    ChainOptions.fill(screen)
    titles = {e["title"]: e for e in entries}
    entry = titles["Per-note modulation (off)..."]
    assert "LV2 modulators, Lua Sources and modulation chains stay mono" in entry["info"]
    entry["action"](None)
    title, opts, sel = shown[-1]
    labels = [o[0] for o in opts]
    assert labels[0] == "☐ Per-note modulation" and "☒ The synth's (4)" in labels and "☐ Legato" in labels
    assert "☐ MPE controller input" in labels
    opts[0][1]()
    assert chain.per_note and shown[-1][2] == 0
    act = dict((o[0], o[1]) for o in shown[-1][1])
    act["☐ 6 voices"]()
    act = dict((o[0], o[1]) for o in shown[-1][1])
    assert "☒ 6 voices" in act and chain.get_per_note_voices() == 6
    act["☐ MPE controller input"]()
    assert chain.mpe_input and "☒ MPE controller input" in [o[0] for o in shown[-1][1]]
    entries.clear()
    ChainOptions.fill(screen)
    assert "Per-note modulation (6 voices, MPE input)..." in [e["title"] for e in entries]
    # a synth without the MPE flag: the entry offers setting it
    chain.per_note = False
    mpe["flag"] = False
    synth.eng_info["URL"] = "urn:other"
    entries.clear()
    ChainOptions.fill(screen)
    titles = {e["title"]: e for e in entries}
    titles["Per-note modulation (needs an MPE synth)..."]["action"](None)
    labels = [o[0] for o in shown[-1][1]]
    assert labels == ["Needs an MPE synth", "☐ MPE synth: set the flag"]
    # without expander support: no entry; a modulation chain: no voices
    modulation.poly_supported = lambda: False
    entries.clear()
    ChainOptions.fill(screen)
    assert not [e for e in entries if e["title"].startswith("Per-note")]
    modulation.poly_supported = lambda: True
    mc = cm.get_chain(cm.add_modulation_chain())
    proxy.get_active_chain = lambda: mc
    entries.clear()
    ChainOptions.fill(screen)
    assert not [e for e in entries if e["title"].startswith(("Voices", "Per-note"))]


def test_a_local_midi_cc_takes_its_chains_midi(state_manager, plugins):
    """A local ZM MIDI CC in an instrument chain (the real chain manager and engine): its input list
    offers "chain" after "any"; chosen, the renderer's MIDI spec is the devices routed to the chain on
    its channel (a clip's CCs on the chain drive it); the smoothing controller is on its page"""
    from zyngine import zynmod_modulators as zm
    cm = plugins
    cm.add_chain(1, midi_chan=0)
    proc = cm.add_processor(1, "ZM/CC", as_modulator=True)
    assert proc is not None and proc in cm.get_chain(1).get_modulators()
    dev = proc.controllers_dict["device"]
    assert dev.labels[:2] == ["any", "chain"]
    assert state_manager.modulation.zm_midi_spec(proc) == ("devices", None)
    dev.set_value(1)
    assert proc.zm_device == zm.CC_DEVICE_CHAIN
    chain = cm.get_chain(1)
    assert state_manager.modulation.zm_midi_spec(proc) == ("chain_cc", (1, 0)) and chain.zmop_index is not None
    assert proc.get_state()["engine_state"] == {"device": zm.CC_DEVICE_CHAIN}
    screens = proc.engine._ctrl_screens
    assert screens == [["MIDI CC", ["cc", "channel", "device", "smooth_time"]]]
