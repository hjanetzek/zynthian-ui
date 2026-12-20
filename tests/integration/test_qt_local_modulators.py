"""The Qt UI's parts of local modulators (docs/modulation.md "Local modulators") on the real state
manager: an instrument chain's chain options "Add modulator", ChainEdit adding an LV2 modulator
into it as a local modulator, the processor options' "Move to modulation chain..." / "Move to
chain..." and "Remove", the chain manager screen's column."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")

from tests.integration.test_qt_modulation_chains import plugins, UI, Bridge  # noqa: E402,F401 (fixture)
from tests.integration.test_modulation_chains import cm  # noqa: E402,F401 (fixture)

pytestmark = pytest.mark.integration


def synth_chain(cm):
    cm.add_chain(1, midi_chan=0, audio_thru=True)
    cm.add_processor(1, "MI")
    return cm.get_chain(1)


def test_chain_options_of_an_instrument_chain_add_a_modulator(plugins):
    from zynqt.screens.chain_options import ChainOptions
    cm = plugins
    chain = synth_chain(cm)
    cm.set_active_chain_by_id(1)
    entries = []
    ui = UI()
    screen = SimpleNamespace(chain_manager=cm, set_title=lambda t: None, set_entries=entries.extend, ui=ui,
                             add_processor=lambda t: ChainOptions.add_processor(screen, t))
    ChainOptions.fill(screen)
    titles = {e["title"]: e for e in entries}
    assert "Add modulator" in titles and "amount 1, never held" in titles["Add modulator"]["info"]
    titles["Add modulator"]["action"](None)
    assert ui.modified == [{"chain_id": chain.chain_id, "type": "Modulator", "midi_thru": False,
                            "audio_thru": False, "slot": None}]
    # Main: none
    cm.set_active_chain_by_id(0)
    entries.clear()
    ChainOptions.fill(screen)
    assert "Add modulator" not in [e["title"] for e in entries]


def test_chain_edit_adds_an_lv2_modulator_as_a_local_modulator(state_manager, plugins):
    from zynqt.chain_edit import ChainEdit
    cm = plugins
    chain = synth_chain(cm)
    edit = ChainEdit(state_manager)
    edit.start({"chain_id": 1, "type": "Modulator", "midi_thru": False, "audio_thru": False, "slot": None,
                "engine": "JV/AMS LFO"})
    step, (chain_id, proc) = edit.next_step()
    assert step == "done" and chain_id == 1
    assert proc.type == "Modulator" and chain.get_local_modulators() == [proc] and not chain.synth_slots
    # replaced: stays a local modulator
    edit.start({"chain_id": 1, "type": "Modulator", "processor": proc, "engine": "JV/AMS LFO"})
    step, (chain_id, new) = edit.next_step()
    assert step == "done" and new is not proc and chain.get_local_modulators() == [new]


def options_of(cm, proc):
    from zynqt.screens.processor_options import ProcessorOptions
    entries, shown, infos, controls = [], [], [], []
    ui = SimpleNamespace(show_options=lambda title, opts, sel=0: shown.append((title, opts)),
                         show_info=lambda text, ms=2500: infos.append(text),
                         purge_history=lambda name: None,
                         chain_control=lambda cid=None, p=None, **kw: controls.append((cid, p)))
    screen = SimpleNamespace(chain_manager=cm, processor=proc, ui=ui, set_title=lambda t: None,
                             set_entries=entries.extend, last_random={})
    screen.move_modulator = lambda: ProcessorOptions.move_modulator(screen)
    screen._move_modulator = lambda p, c: ProcessorOptions._move_modulator(screen, p, c)
    ProcessorOptions.fill(screen)
    return SimpleNamespace(entries={e["title"]: e for e in entries if e.get("title")}, shown=shown, infos=infos,
                           controls=controls)


def test_processor_options_move_a_modulator_both_ways(plugins):
    cm = plugins
    chain = synth_chain(cm)
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    o = options_of(cm, lfo)
    assert "Move to modulation chain..." in o.entries and "Remove" in o.entries
    assert "Move to chain..." not in o.entries
    o.entries["Move to modulation chain..."]["action"](None)
    title, opts = o.shown[-1]
    assert title == f"Move {lfo.get_name()} to" and [x[0] for x in opts] == ["New modulation chain..."]
    opts[0][1]()
    mods = lfo.chain
    assert mods.is_modulation() and o.controls == [(mods.chain_id, lfo)]
    # back from the modulation chain: the instrument chains
    o = options_of(cm, lfo)
    assert "Move to chain..." in o.entries and "Move to modulation chain..." not in o.entries
    o.entries["Move to chain..."]["action"](None)
    title, opts = o.shown[-1]
    assert [x[0] for x in opts] == [chain.get_title()]
    opts[0][1]()
    assert lfo.chain is chain and o.controls == [(1, lfo)]
    # the strip: no move, no remove
    o = options_of(cm, mods.modulation_proc)
    assert not {"Move to chain...", "Move to modulation chain...", "Remove"} & set(o.entries)


def test_chain_manager_screen_column(plugins):
    from zynqt.screens.chain_manager import ChainManager
    cm = plugins
    synth_chain(cm)
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    screen = ChainManager(SimpleNamespace(chain_manager=cm, bridge=Bridge(), current_processor=None))
    screen.build()
    col = {c["chainId"]: c for c in screen.graph}[1]
    assert not col["modulation"]
    rows = [(r[0]["title"], r[0]["kind"], r[0]["isDst"]) for r in col["rows"]]
    assert rows[-2][0] == "Audio Output" and rows[-1] == (lfo.get_name(), "modulation", False)
