"""The Qt "Restore default" MIDI-binding options (upstream b6f32d3b, zynthian_gui_control /
_chain_options / _processor_options): predefined bindings are chain-bound on all channels;
"Restore default [CCn]" per controller (one with an engine default: midi_cc, midi_autolearn, a
processor), "Restore all default bindings" for the processor (confirmed) in the control options,
"Restore MIDI-learn Defaults" in the processor options and "Restore MIDI Learn Defaults" in the
chain options, all calling chain_manager.restore_default_midi_binding()."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from zyngui.zynthian_midi_learn_data import CONTROL_OPTION_INFO  # noqa: E402
from zynqt.screens import controller_options as co  # noqa: E402
from zynqt.screens.chain_options import ChainOptions  # noqa: E402
from zynqt.screens.control import ChainControl  # noqa: E402
from zynqt.screens.processor_options import ProcessorOptions  # noqa: E402


class ChainManager:
    def __init__(self):
        self.restored = []

    def get_midi_binding_from_zctrl(self, zctrl, *args, filter_automate=True):
        return []

    def restore_default_midi_binding(self, obj=None):
        self.restored.append(obj)


class UI:
    def __init__(self):
        self.menus = []
        self.confirms = []
        self.state_manager = SimpleNamespace(zctrl_x=None, zctrl_y=None)

    def show_options(self, title, options, selected=0, help_fpath=None):
        self.menus.append(options)

    def confirm(self, text, action):
        self.confirms.append((text, action))


def zctrl(**kw):
    z = dict(name="Cutoff", is_path=False, is_toggle=False, midi_cc_mode=0, range_reversed=False,
             processor=SimpleNamespace(), midi_cc_momentary_switch=0, midi_cc_debounce=0, midi_cc=74,
             midi_autolearn=True)
    z.update(kw)
    return SimpleNamespace(**z)


def control_options(z):
    refreshed = []
    restore_all = []
    cc = SimpleNamespace(controllers=[SimpleNamespace(zctrl=z)], ui=UI(), chain_manager=ChainManager(),
                         special_processor=object(), exit_midi_learn=lambda: None, _is_key_range=lambda: False,
                         midi_learn=lambda *a: None, midi_unlearn_action=lambda: None,
                         refresh_bindings=lambda: refreshed.append(1),
                         midi_restore_defaults_action=lambda: restore_all.append(1))
    co.show_controller_options(cc, 0)
    opts = {label: (action, info, icon) for label, action, info, icon in cc.ui.menus[-1] if action}
    return cc, opts, refreshed, restore_all


def test_control_options_restore_default_of_the_controller():
    z = zctrl()
    cc, opts, refreshed, _ = control_options(z)
    action, info, icon = opts["Restore default [CC74]"]
    assert (info, icon) == tuple(CONTROL_OPTION_INFO["restore_default"])
    action()
    assert cc.chain_manager.restored == [z] and refreshed


@pytest.mark.parametrize("kw", [dict(midi_cc=None), dict(midi_autolearn=False), dict(processor=None)])
def test_no_restore_default_without_an_engine_default(kw):
    _, opts, _, _ = control_options(zctrl(**kw))
    assert not any(label.startswith("Restore default [") for label in opts)
    assert "Restore all default bindings" in opts


def test_control_options_restore_all_defaults():
    _, opts, _, restore_all = control_options(zctrl())
    labels = list(opts)
    assert labels.index("Unlearn all controls") + 1 == labels.index("Restore all default bindings")
    action, info, icon = opts["Restore all default bindings"]
    assert (info, icon) == tuple(CONTROL_OPTION_INFO["restore_all_defaults"])
    action()
    assert restore_all == [1]


def test_restore_all_defaults_action_confirms_then_restores_the_processor():
    proc = SimpleNamespace(get_name=lambda: "Helm")
    refreshed = []
    screen = SimpleNamespace(ui=UI(), chain_manager=ChainManager(), refresh_bindings=lambda: refreshed.append(1))
    screen.ui.current_processor = proc
    ChainControl.midi_restore_defaults_action(screen)
    (text, action), = screen.ui.confirms
    assert "restore default MIDI-learn for ALL controls in Helm" in text
    assert screen.chain_manager.restored == []
    action()
    assert screen.chain_manager.restored == [proc] and refreshed


def test_processor_options_restore_defaults():
    proc = SimpleNamespace(eng_code="SF", type="MIDI Synth", name="Piano", chain=None, preset_list=[],
                           engine=SimpleNamespace(name="Piano", get_options=lambda: {"replace": True}),
                           get_bank_list=lambda: [], is_bypassed=lambda: False, get_basepath=lambda: "1#Piano")
    entries = []
    screen = SimpleNamespace(processor=proc, last_random={}, set_title=lambda t: None, set_entries=entries.extend,
                             ui=UI(), chain_manager=ChainManager())
    ProcessorOptions.fill(screen)
    titles = [e["title"] for e in entries]
    assert titles.index("Clean MIDI-learn") + 1 == titles.index("Restore MIDI-learn Defaults")
    ProcessorOptions.midi_restore(screen)
    (text, action), = screen.ui.confirms
    assert "restore MIDI-learn to defaults for ALL controls in Piano" in text
    action()
    assert screen.chain_manager.restored == [proc]


def test_chain_options_restore_defaults():
    chain = SimpleNamespace(chain_id=2, get_name=lambda: "Synth", get_processor_count=lambda t=None: 1,
                            is_midi=lambda: True, is_audio=lambda: True, is_modulation=lambda: False,
                            synth_takes_audio=lambda: False,
                            zctrl_pages=SimpleNamespace(pages=[]))
    cm = ChainManager()
    cm.get_active_chain = lambda: chain
    entries = []
    screen = SimpleNamespace(chain_manager=cm, set_title=lambda t: None, set_entries=entries.extend, ui=UI())
    ChainOptions.fill(screen)
    titles = [e["title"] for e in entries]
    assert titles.index("Clean MIDI Learn") + 1 == titles.index("Restore MIDI Learn Defaults")
    ChainOptions.restore_midi_learn(screen)
    (text, action), = screen.ui.confirms
    assert "chain: Synth" in text
    action()
    assert cm.restored == [2]


def test_chain_options_no_restore_without_processors():
    chain = SimpleNamespace(chain_id=2, get_name=lambda: "Synth", get_processor_count=lambda t=None: 0,
                            is_midi=lambda: False, is_audio=lambda: False, is_modulation=lambda: False,
                            synth_takes_audio=lambda: False,
                            zctrl_pages=SimpleNamespace(pages=[]))
    cm = ChainManager()
    cm.get_active_chain = lambda: chain
    entries = []
    ChainOptions.fill(SimpleNamespace(chain_manager=cm, set_title=lambda t: None, set_entries=entries.extend, ui=UI()))
    assert "Restore MIDI Learn Defaults" not in [e.get("title") for e in entries]
