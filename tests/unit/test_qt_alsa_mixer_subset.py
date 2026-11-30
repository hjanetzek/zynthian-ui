"""The Qt audio levels view (alsa_mixer) with a subset of the controls (a soundcard input's, from
the audio input list) starts on its first page, as zynthian_gui.show_screen since upstream
54c1acd3 (#1831); without a subset it keeps the page it was on."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")


class Mixer:
    def __init__(self):
        self.current_screen_index = 3
        self.params = "unset"

    def refresh_controllers(self, params):
        self.params = params


def stand_in(mixer):
    noop = lambda *a, **kw: None  # noqa: E731
    ui = SimpleNamespace(helpClose=noop, current_screen="alsa_mixer", endMoveChain=noop, endMoveProcessor=noop,
                         qml_screen_objects={}, list_screens={}, show_info=noop, setup_zynpots=noop,
                         notify_screen=noop, currentScreenChanged=SimpleNamespace(emit=noop),
                         state_manager=SimpleNamespace(alsa_mixer_processor=mixer, tempo_processor=None,
                                                       audio_player=None),
                         chain_control_screen=SimpleNamespace(special_processor=None), current_processor=None)
    return ui


def test_a_subset_starts_on_the_first_page():
    mixer = Mixer()
    ui = stand_in(mixer)
    ui_mod.ZynUI._set_current_screen(ui, "alsa_mixer", ["capture_left", "adc_left"])
    assert mixer.params == ["capture_left", "adc_left"]
    assert mixer.current_screen_index == 0
    assert ui.chain_control_screen.special_processor is mixer and ui.current_processor is mixer


def test_all_controls_keep_the_page():
    mixer = Mixer()
    ui_mod.ZynUI._set_current_screen(stand_in(mixer), "alsa_mixer", None)
    assert mixer.params is None
    assert mixer.current_screen_index == 3
