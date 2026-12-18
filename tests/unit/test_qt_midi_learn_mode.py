"""The Qt chain control's MIDI learn mode (ChainControl.toggle_midi_learn): processors without a
chain (tempo, ALSA mixer, audio2midi, audio player) learn global bindings, as the Tk control screen
since upstream 8a24339c (issue 1855: the check is chain_id is None, not the engine code). A chain
mode there would bind nothing (_midi_cc needs the processor's chain).

ChainControl is a stand-in with its real methods bound (as test_qt_zynpot)."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from zyngui.zynthian_midi_learn_data import (MIDI_LEARNING_CHAIN, MIDI_LEARNING_DISABLED,  # noqa: E402
                                             MIDI_LEARNING_GLOBAL)
from zynqt.screens import control as control_mod  # noqa: E402
from tests.unit.test_qt_zynpot import bind  # noqa: E402


class StateManager:
    def __init__(self):
        self.learn_zctrl = None

    def get_midi_learn_zctrl(self):
        return self.learn_zctrl

    def enable_learn_cc(self, zctrl):
        self.learn_zctrl = zctrl

    def disable_learn_cc(self):
        self.learn_zctrl = None

    def set_midi_learn(self, on):
        pass


class ChainManager:
    def __init__(self):
        self.bindings = []
        self.cleared = []

    def clear_zctrl_midi_binding(self, zctrl):
        self.cleared.append(zctrl)

    def add_midi_binding(self, zctrl, cc, chan, zmip, chain_id=None):
        self.bindings.append((zctrl, cc, chain_id))

    def enable_automate_zctrl(self, zctrl):
        pass


def screen(special_processor):
    proc = special_processor or SimpleNamespace(chain_id=1, eng_code="ZY")
    ctrls = [SimpleNamespace(zctrl=SimpleNamespace(processor=proc, symbol=f"c{n}")) for n in range(4)]
    cc = SimpleNamespace(special_processor=special_processor, controllers=ctrls, midi_learning=MIDI_LEARNING_DISABLED,
                         learn_preselect=False, note_learn=0, refresh_bindings=lambda: None,
                         learnChanged=SimpleNamespace(emit=lambda: None),
                         ui=SimpleNamespace(state_manager=StateManager()), chain_manager=ChainManager())
    return bind(cc, control_mod.ChainControl, "toggle_midi_learn", "midi_learn", "enter_midi_learn",
                "exit_midi_learn", "_set_learning", "_is_key_range", "_midi_cc")


@pytest.mark.parametrize("eng_code", ["TP", "MX", "AM", "AP"])
def test_a_processor_without_chain_learns_global(eng_code):
    cc = screen(SimpleNamespace(chain_id=None, eng_code=eng_code))
    cc.toggle_midi_learn()
    assert cc.midi_learning == MIDI_LEARNING_GLOBAL
    cc.toggle_midi_learn()
    assert cc.midi_learning == MIDI_LEARNING_DISABLED
    # Learning one controller: bound globally
    cc.toggle_midi_learn(2)
    assert cc.midi_learning == MIDI_LEARNING_GLOBAL
    cc._midi_cc(0, 0, 21, 64)
    assert cc.chain_manager.bindings == [(cc.controllers[2].zctrl, 21, None)]
    assert cc.midi_learning == MIDI_LEARNING_DISABLED


def test_a_chain_starts_with_chain_learning():
    cc = screen(None)
    cc.toggle_midi_learn()
    assert cc.midi_learning == MIDI_LEARNING_CHAIN
    cc.toggle_midi_learn()
    assert cc.midi_learning == MIDI_LEARNING_GLOBAL
    cc.toggle_midi_learn()
    assert cc.midi_learning == MIDI_LEARNING_DISABLED
    cc.toggle_midi_learn(1)
    cc._midi_cc(0, 0, 22, 64)
    assert cc.chain_manager.bindings == [(cc.controllers[1].zctrl, 22, 1)]


def test_learning_clears_the_old_binding_also_without_processor():
    """A global controller without processor (zynmixer's, ...): its old binding goes before the new
    one is added (upstream bff98251: clear_zctrl_midi_binding, not clear_midi_binding(proc, ...))"""
    cc = screen(SimpleNamespace(chain_id=None, eng_code="MX"))
    zctrl = cc.controllers[1].zctrl
    zctrl.processor = None
    cc.toggle_midi_learn(1)
    cc._midi_cc(0, 0, 22, 64)
    assert cc.chain_manager.cleared == [zctrl]
    assert cc.chain_manager.bindings == [(zctrl, 22, None)]


def test_unlearn_option_without_processor():
    """The control options' Unlearn entry removes the binding of a controller without processor"""
    from zynqt.screens import controller_options as co

    removed = []
    zctrl = SimpleNamespace(name="Level", is_path=False, is_toggle=False, midi_cc_mode=0, range_reversed=False,
                            processor=None)
    menus = []
    cm = SimpleNamespace(get_midi_binding_from_zctrl=lambda z, *a, **kw: [] if a else [(0x16, "global")],
                         unpack_midi_bind_key=lambda key: (22, 0, 0, 0),
                         clear_zctrl_midi_binding=removed.append)
    cc = SimpleNamespace(controllers=[SimpleNamespace(zctrl=zctrl)], chain_manager=cm, special_processor=object(),
                         ui=SimpleNamespace(state_manager=SimpleNamespace(zctrl_x=None, zctrl_y=None),
                                            show_options=lambda title, opts, selected=0, help_fpath=None:
                                            menus.append(opts)),
                         exit_midi_learn=lambda: None, _is_key_range=lambda: False, refresh_bindings=lambda: None,
                         midi_learn=lambda *a: None, midi_unlearn_action=lambda: None,
                         midi_restore_defaults_action=lambda: None)
    co.show_controller_options(cc, 0)
    unlearn = next(action for label, action, *_ in menus[-1] if label == "Unlearn [CH1, CC22]")
    unlearn()
    assert removed == [zctrl]
