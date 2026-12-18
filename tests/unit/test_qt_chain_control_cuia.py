"""CHAIN_CONTROL with a chain (upstream d62a6805 / 8ea44a65): "CHAIN_CONTROL <chain>" (the
chain's position in the mixer, 1-based; 0 the main chain) makes that chain the active one and
shows its controls, from every screen: the mixer's own handler in Tk ignored the parameter. The
Qt UI's screens (mixer, launcher, the DAW layout's panes, ...) leave CHAIN_CONTROL with a chain to
ZynUI.cuia_chain_control; a screen handler of its own must pass it on (return False)."""

import importlib
import inspect
import pkgutil
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

ZynUI = ui_mod.ZynUI


class ChainManager:
    def __init__(self):
        self.active_chain = SimpleNamespace(chain_id=1)
        self.chain_ids = [1, 2, 5]

    def get_chain_id_by_index(self, i):
        return self.chain_ids[i]


def cuia_ui(screen, screen_obj=None):
    shown = []
    ui = SimpleNamespace(current_screen=screen, chain_manager=ChainManager(), _overlay_shown=lambda: False,
                         _screen_obj=lambda name=None: screen_obj,
                         chain_control=lambda chain_id=None, processor=None: shown.append(chain_id),
                         show_info=lambda *a: None)
    ui._chain_id_param = lambda params: ZynUI._chain_id_param(ui, params)
    ui.cuia_chain_control = lambda params=None: ZynUI.cuia_chain_control(ui, params)
    ui.cuia_screen_control = ui.cuia_chain_control
    return ui, shown


@pytest.mark.parametrize("screen", ["mixer", "launcher", "arranger", "chain_control", "pattern_editor", "zs3"])
@pytest.mark.parametrize("params,chain_id", [(["3"], 5), ([2], 2), (["0"], 0), (None, None), ([], None)])
def test_chain_control_selects_the_given_chain_from_every_screen(screen, params, chain_id):
    ui, shown = cuia_ui(screen, SimpleNamespace())
    ZynUI._run_cuia(ui, "CHAIN_CONTROL", params)
    assert shown == [chain_id]      # None: chain_control shows the active chain


def screen_classes():
    import zynqt.models
    import zynqt.screens
    for pkg in (zynqt.screens, zynqt.models):
        for info in pkgutil.iter_modules(pkg.__path__):
            try:
                mod = importlib.import_module(f"{pkg.__name__}.{info.name}")
            except Exception:
                continue
            for _, cls in inspect.getmembers(mod, inspect.isclass):
                if cls.__module__ == mod.__name__:
                    yield cls


def test_screen_handlers_pass_chain_control_with_a_chain_on():
    classes = list(screen_classes())
    assert any(cls.__name__ == "ChainControl" for cls in classes)
    for cls in classes:
        for name in ("cuia_chain_control", "cuia_screen_control"):
            handler = cls.__dict__.get(name)
            if handler is None:
                continue
            screen = cls.__new__(cls)
            assert not handler(screen, ["2"]), f"{cls.__name__}.{name} takes CHAIN_CONTROL with a chain"
