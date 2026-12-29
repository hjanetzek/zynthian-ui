"""The Qt UI's recovery offer (ZynUI.offer_recovery): a YES/NO confirm with the autosave's time;
YES loads it in the background and shows the mixer, NO keeps it. The exit: the autosave stops
before the last state is saved; the session ends cleanly only when that save worked."""

from types import SimpleNamespace
from unittest import mock

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

ZynUI = ui_mod.ZynUI
FPATH = "/snapshots/recovery-autosave.zss"


def _ui():
    autosave = mock.Mock()
    autosave.recovery_text.return_value = "Recover unsaved session (autosave from 12:34)?"
    autosave.recover.return_value = {"chains": {}}
    ui = SimpleNamespace(state_manager=SimpleNamespace(autosave=autosave), confirms=[], screens=[],
                         infos=[])
    ui.confirm = lambda text, yes, no=None: ui.confirms.append((text, yes, no))
    ui.run_background = lambda task, done=None: done(task())
    ui.show_screen_reset = ui.screens.append
    ui.show_info = ui.infos.append
    return ui, autosave


def test_offer_asks_and_yes_loads():
    ui, autosave = _ui()
    ZynUI.offer_recovery(ui, FPATH)
    (text, yes, no), = ui.confirms
    assert text == "Recover unsaved session (autosave from 12:34)?"
    autosave.recover.assert_not_called()          # offered, not loaded unasked
    yes()
    autosave.recover.assert_called_once_with(FPATH)
    assert ui.screens == ["mixer"] and ui.infos == []


def test_yes_failing_says_so():
    ui, autosave = _ui()
    autosave.recover.return_value = None
    ZynUI.offer_recovery(ui, FPATH)
    ui.confirms[0][1]()
    assert ui.infos == ["Failed to load the autosave"]


def test_no_keeps_it():
    ui, autosave = _ui()
    ZynUI.offer_recovery(ui, FPATH)
    ui.confirms[0][2]()
    autosave.recover.assert_not_called()
    autosave.decline.assert_called_once_with(FPATH)


@pytest.mark.parametrize("saved, ends", [(True, True), (False, False)])
def test_shutdown_ends_the_session_only_after_the_last_state_saved(saved, ends):
    calls = []
    autosave = mock.Mock()
    autosave.stop.side_effect = lambda: calls.append("stop")
    autosave.end_session.side_effect = lambda: calls.append("end")
    sm = mock.Mock(autosave=autosave)
    ui = mock.Mock(_shut_down=False, state_manager=sm, exit_code=101, _osc_server=None,
                   _cuia_thread=None)
    with mock.patch.object(ui_mod.zynthian_admin_settings, "last_state_action",
                           side_effect=lambda *a: calls.append("save") or saved), \
            mock.patch.object(ui_mod, "zynsigman"):
        ZynUI.shutdown(ui, save_state=True)
    assert calls == (["stop", "save", "end"] if ends else ["stop", "save"])


def test_shutdown_after_a_failure_keeps_the_session_unclean():
    autosave = mock.Mock()
    ui = mock.Mock(_shut_down=False, state_manager=mock.Mock(autosave=autosave), _osc_server=None,
                   _cuia_thread=None)
    with mock.patch.object(ui_mod, "zynsigman"):
        ZynUI.shutdown(ui, save_state=False)
    autosave.stop.assert_called_once()
    autosave.end_session.assert_not_called()
