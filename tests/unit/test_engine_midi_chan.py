"""The "Engine channel" controller of jalv synths (symbol engine_midi_chan): the chain's MIDI channel is translated
in the chain's zmop to the chosen channel, the engine's own CCs go to it too (midi_chan_engine). "Chain" (0) keeps
the chain's channel, a chain on ALL channels is never translated; the dsp56300 plugins default to channel 1."""

import sys
import types

import pytest

import zynautoconnect
from zyngine.zynthian_chain import zynthian_chain
from zyngine.zynthian_processor import zynthian_processor, ENGINE_MIDI_CHAN_SYMBOL

ALL = 0xffff


def jalv():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_jalv"]


@pytest.fixture(autouse=True)
def no_autoconnect(monkeypatch):
    monkeypatch.setattr(zynautoconnect, "add_sidechain_ports", lambda *a, **k: None)
    monkeypatch.setattr(zynautoconnect, "remove_sidechain_ports", lambda *a, **k: None)


def make_engine(plugin_name="Test Synth", ctrl_screens=None, eng_type="MIDI Synth"):
    """A jalv engine as zynthian_engine_jalv.__init__ leaves it (MIDI Controllers setup), no jalv process"""
    j = jalv()
    engine = j.zynthian_engine_jalv.__new__(j.zynthian_engine_jalv)
    engine.processors = []
    engine.plugin_name = engine.name = plugin_name
    engine.jackname = engine.nickname = "jalv-test"
    engine.type = eng_type
    engine.lv2_zctrl_dict = {}
    engine.lv2_monitors_dict = {}
    engine.dyn_range_ctrls = {}
    # no MIDI bindings: the chain manager's default binding is a no-op here
    engine.state_manager = types.SimpleNamespace(chain_manager=types.SimpleNamespace(
        add_default_midi_binding=lambda zctrl, processor: None, clear_midi_binding=lambda processor, symbol: None))
    engine.proc = types.SimpleNamespace(stdin=types.SimpleNamespace(writelines=lambda lines: None))
    if ctrl_screens is None:
        ctrl_screens = j.zynthian_engine_jalv.plugin_ctrl_info['ctrl_screens']['_default_synth']
    engine._ctrls = [[name] + j.zynthian_engine_jalv.plugin_ctrl_info['ctrls'][name] for name in ctrl_screens]
    engine._ctrl_screens = [['MIDI Controllers', list(ctrl_screens)]] if ctrl_screens else []
    if eng_type == "MIDI Synth":
        engine.add_engine_midi_chan_ctrl()
    return engine


def make_chain(midi_chan=7, zmop_index=3):
    chain = zynthian_chain(1, midi_chan)
    chain.set_zmop_index(zmop_index)
    return chain


def add_synth(chain, engine):
    processor = zynthian_processor("JV/Test", {"TYPE": engine.type, "NAME": engine.plugin_name, "TITLE": "", "CAT": ""})
    processor.set_engine(engine)   # (no chain yet: as the chain manager does it, engine started after insert)
    chain.insert_processor(processor)
    return processor


def engine_chan_zctrl(processor):
    return processor.controllers_dict[ENGINE_MIDI_CHAN_SYMBOL]


def last_chan_call(zyncore):
    """The zmop's channel map as the router would have it after the logged calls (per zmop: chain chan, chan map)"""
    zmops = {}
    for name, args in zyncore.log:
        if name == "zmop_reset_midi_chans":
            zmops[args[0]] = (None, {})
        elif name == "zmop_set_midi_chan":
            iz, chan = args
            cur = zmops.get(iz, (None, {}))
            if cur[0] != chan:            # zyncoder skips an unchanged channel
                zmops[iz] = (chan, {chan: chan})
        elif name == "zmop_set_midi_chan_trans":
            iz, chan, trans = args
            zmops[iz] = (chan, {chan: trans})
        elif name == "zmop_set_midi_chan_all":
            zmops[args[0]] = ("ALL", {c: c for c in range(16)})
    return zmops


# --- The controller and its page ------------------------------------------------------------------------------

def test_the_default_synth_page_gets_the_controller(zyncore):
    engine = make_engine()
    assert engine._ctrl_screens == [['MIDI Controllers', ['modulation wheel', ENGINE_MIDI_CHAN_SYMBOL]]]
    chain = make_chain()
    proc = add_synth(chain, engine)
    zctrl = engine_chan_zctrl(proc)
    assert zctrl.name == "Engine channel"
    assert zctrl.labels[0] == "Chain" and zctrl.labels[1:] == [str(i) for i in range(1, 17)]
    assert (zctrl.value_min, zctrl.value_max, zctrl.value) == (0, 16, 0)
    assert zctrl.get_value2label() == "Chain"
    assert proc.ctrl_screens_dict['MIDI Controllers'][-1] is zctrl


def test_plugins_without_midi_controllers_get_a_page_with_it(zyncore):
    engine = make_engine("Dexed", ctrl_screens=[])
    assert engine._ctrl_screens == [['MIDI Controllers', [ENGINE_MIDI_CHAN_SYMBOL]]]


def test_a_full_page_gets_a_second_one(zyncore):
    engine = make_engine("VirtualJV", ctrl_screens=['modulation wheel', 'expression', 'reverb', 'chorus'])
    assert engine._ctrl_screens[-1] == ['MIDI Controllers 2', [ENGINE_MIDI_CHAN_SYMBOL]]


def test_shared_ctrlinfo_lists_are_not_changed(zyncore):
    j = jalv()
    ctrls = [['Cutoff', 74, 0]]
    screens = [['Filter', ['Cutoff']]]
    engine = j.zynthian_engine_jalv.__new__(j.zynthian_engine_jalv)
    engine.plugin_name = "Osirus"
    engine._ctrls, engine._ctrl_screens = ctrls, screens
    engine.add_engine_midi_chan_ctrl()
    assert ctrls == [['Cutoff', 74, 0]] and screens == [['Filter', ['Cutoff']]]
    assert engine._ctrl_screens[-1] == ['MIDI Controllers', [ENGINE_MIDI_CHAN_SYMBOL]]


def test_not_modulatable(zyncore):
    engine = make_engine()
    proc = add_synth(make_chain(), engine)
    assert not engine.zctrl_supports_modulation(engine_chan_zctrl(proc))
    assert engine.zctrl_supports_modulation(proc.controllers_dict['modulation wheel'])


# --- Translation ----------------------------------------------------------------------------------------------

def test_chain_value_keeps_the_chain_channel(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    assert last_chan_call(zyncore)[3] == (7, {7: 7})
    assert zyncore.call_count("zmop_set_midi_chan_trans") == 0
    assert proc.midi_chan_engine == 7


def test_set_and_reset_translation(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)                # channel 3
    assert last_chan_call(zyncore)[3] == (7, {7: 2})
    assert proc.midi_chan_engine == 2
    engine_chan_zctrl(proc).set_value(0)                # Chain
    assert last_chan_call(zyncore)[3] == (7, {7: 7})
    assert proc.midi_chan_engine == 7


def test_nothing_is_sent_to_jalv(zyncore):
    chain = make_chain()
    engine = make_engine()
    sent = []
    engine.proc_cmd = sent.append
    proc = add_synth(chain, engine)
    engine_chan_zctrl(proc).set_value(5)
    assert sent == []


def test_reapplied_on_chain_channel_change(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    chain.set_midi_chan(9)
    assert last_chan_call(zyncore)[3] == (9, {9: 2})
    assert proc.midi_chan_engine == 2


def test_reapplied_on_zmop_reassignment(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    chain.set_zmop_index(5)
    zmops = last_chan_call(zyncore)
    assert zmops[3] == (None, {})                       # the old zmop is reset (free_zmop)
    assert zmops[5] == (7, {7: 2})


def test_free_zmop_forgets_the_translation(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    chain.free_zmop()
    assert chain._zmop_chan_trans is False
    assert last_chan_call(zyncore)[3] == (None, {})


def test_zmop_flags_are_left_alone(zyncore):
    """Only the channel map changes: note range, transpose, tuning, CC route stay"""
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    zyncore.reset_fake()
    engine_chan_zctrl(proc).set_value(3)
    engine_chan_zctrl(proc).set_value(0)
    # (and the routes' channel modes of a chain taking MPE, zynthian_chain.apply_mpe_routes: none here)
    assert zyncore.names_called() <= {"zmop_set_midi_chan", "zmop_set_midi_chan_trans", "zmop_reset_midi_chans",
                                      "zmop_set_route_chans_all", "zmip_get_ctrl_index"}


def test_removing_the_synth_removes_the_translation(zyncore, monkeypatch):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    monkeypatch.setattr(chain, "rebuild_graph", lambda: None)
    chain.remove_processor(proc)
    assert last_chan_call(zyncore)[3] == (7, {7: 7})


def test_all_channel_chains_are_not_translated(zyncore):
    chain = make_chain(midi_chan=ALL, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    assert zyncore.call_count("zmop_set_midi_chan_trans") == 0
    assert last_chan_call(zyncore)[3][0] == "ALL"
    assert proc.midi_chan_engine == ALL


def test_back_from_all_to_one_channel_translates_again(zyncore):
    chain = make_chain(midi_chan=ALL, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    chain.set_midi_chan(7)
    assert last_chan_call(zyncore)[3] == (7, {7: 2})


def test_mpe_init_is_unchanged(zyncore):
    """init_MPE sends its RPNs straight to the zmop on channel 1, as before, with or without translation (an MPE
    synth on its own channel: its lower zone of 15 members, docs/modulation.md "MPE devices")"""
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    proc.eng_code = "JV/Surge XT"
    engine_chan_zctrl(proc).set_value(3)
    zyncore.reset_fake()
    chain.init_MPE()
    assert zyncore.calls_to("zmop_send_ccontrol_change") == [(3, 0, 0x65, 0), (3, 0, 0x64, 6), (3, 0, 6, 15)]


# --- dsp56300 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["Osirus", "OsTIrus", "Vavra", "Xenia", "JE8086", "NodalRed2x"])
def test_dsp56300_plugins_default_to_channel_1(zyncore, name):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine(name, ctrl_screens=[]))
    zctrl = engine_chan_zctrl(proc)
    assert zctrl.value == zctrl.value_default == 1
    assert zctrl.get_value2label() == "1"
    assert last_chan_call(zyncore)[3] == (7, {7: 0})
    assert proc.midi_chan_engine == 0


def test_dsp56300_can_follow_the_chain(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine("Osirus", ctrl_screens=[]))
    engine_chan_zctrl(proc).set_value(0)
    assert last_chan_call(zyncore)[3] == (7, {7: 7})
    assert proc.midi_chan_engine == 7


# --- The engine's CCs -----------------------------------------------------------------------------------------

def test_ccs_go_to_the_engine_channel(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    zyncore.reset_fake()
    proc.controllers_dict['modulation wheel'].set_value(100)
    assert zyncore.calls_to("zmop_send_ccontrol_change") == [(3, 2, 1, 100)]


def test_ccs_go_to_the_chain_channel_by_default(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    zyncore.reset_fake()
    proc.controllers_dict['modulation wheel'].set_value(100)
    assert zyncore.calls_to("zmop_send_ccontrol_change") == [(3, 7, 1, 100)]


# --- Snapshots ----------------------------------------------------------------------------------------------------

def test_snapshot_round_trip(zyncore):
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine())
    engine_chan_zctrl(proc).set_value(3)
    state = proc.get_state()
    assert state["controllers"][ENGINE_MIDI_CHAN_SYMBOL]["value"] == 3

    # A new chain / processor, as a snapshot load creates them, then the processor state
    zyncore.reset_fake()
    chain2 = make_chain(midi_chan=7, zmop_index=4)
    proc2 = add_synth(chain2, make_engine())
    assert last_chan_call(zyncore)[4] == (7, {7: 7})
    proc2.set_state({"controllers": state["controllers"]})
    assert engine_chan_zctrl(proc2).value == 3
    assert last_chan_call(zyncore)[4] == (7, {7: 2})
    assert proc2.midi_chan_engine == 2


def test_old_dsp56300_snapshots_keep_channel_1(zyncore):
    """A snapshot from before the controller has no value for it: the default (1) stays"""
    chain = make_chain(midi_chan=7, zmop_index=3)
    proc = add_synth(chain, make_engine("Osirus", ctrl_screens=[]))
    proc.set_state({"controllers": {}})
    assert last_chan_call(zyncore)[3] == (7, {7: 0})


# --- Other engines --------------------------------------------------------------------------------------------

def test_engines_without_the_controller(zyncore):
    """A chain whose synth has no Engine channel controller (fluidsynth, ...) keeps the chain's channel"""
    chain = make_chain(midi_chan=7, zmop_index=3)
    assert chain.get_engine_midi_chan() is None
    chain.set_midi_chan(8)
    assert last_chan_call(zyncore)[3] == (8, {8: 8})
    assert zyncore.call_count("zmop_reset_midi_chans") == 0 or last_chan_call(zyncore)[3][0] == 8


def test_audio_effects_get_no_controller(zyncore):
    engine = make_engine(eng_type="Audio Effect", ctrl_screens=[])
    assert all(c[0] != ENGINE_MIDI_CHAN_SYMBOL for c in engine._ctrls)


# --- The MIDI Controllers pages go after the plugin's own ----------------------------------------------------

def lv2_zctrls(groups):
    """{symbol: zctrl} as generate_ctrl_screens reads them: groups [(group name, n controllers)]"""
    out = {}
    for g, n in groups:
        for i in range(n):
            out[f"{g}_{i}"] = types.SimpleNamespace(group_symbol=g, group_name=g, display_priority=0,
                                                    not_on_gui=False)
    return out


def test_the_midi_controllers_page_comes_last(zyncore):
    engine = make_engine()
    engine.ignore_not_on_gui = False
    engine.generate_ctrl_screens(lv2_zctrls([("Osc", 8), ("Filter", 4)]))
    assert engine._ctrl_screens[0][0] == 'MIDI Controllers'    # (as __init__ had it before the move)
    engine.midi_ctrl_screens_last()
    assert [s[0] for s in engine._ctrl_screens] == ['Osc 1', 'Osc 2', 'Filter', 'MIDI Controllers']
    # with paging 8, the windows pair the plugin's own pages
    from zyngine import zynthian_ctrl_paging as paging
    assert paging.aligned_windows(len(engine._ctrl_screens), 8) == [[0, 1], [2, 3]]


def test_several_midi_pages_keep_their_order(zyncore):
    engine = make_engine("VirtualJV", ctrl_screens=['modulation wheel', 'expression', 'reverb', 'chorus'])
    engine.ignore_not_on_gui = False
    engine.generate_ctrl_screens(lv2_zctrls([("Params", 3)]))
    engine.midi_ctrl_screens_last()
    assert [s[0] for s in engine._ctrl_screens] == ['Params', 'MIDI Controllers', 'MIDI Controllers 2']


def test_ctrlinfo_pages_stay_first_and_the_midi_page_last(zyncore):
    j = jalv()
    engine = j.zynthian_engine_jalv.__new__(j.zynthian_engine_jalv)
    engine.plugin_name = "Osirus"
    engine.ignore_not_on_gui = False
    engine._ctrls, engine._ctrl_screens = [['Cutoff', 74, 0]], [['Filter', ['Cutoff']]]
    engine.add_engine_midi_chan_ctrl()
    engine.generate_ctrl_screens(lv2_zctrls([("Out", 2)]))
    engine.midi_ctrl_screens_last()
    assert [s[0] for s in engine._ctrl_screens] == ['Filter', 'Out', 'MIDI Controllers']


def test_without_midi_pages_nothing_moves(zyncore):
    j = jalv()
    engine = j.zynthian_engine_jalv.__new__(j.zynthian_engine_jalv)
    engine._ctrl_screens = [['A', ['a']], ['B', ['b']]]
    engine.midi_ctrl_screens_last()
    assert engine._ctrl_screens == [['A', ['a']], ['B', ['b']]]
