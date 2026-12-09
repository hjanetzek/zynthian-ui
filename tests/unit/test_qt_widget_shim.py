"""zynqt/widget_shim.py: which hook module it loads from ZYNTHIAN_QT_WIDGET_SHIM's directory:
uniwidgets.hook first, zynwidgets.hook (the library's old name) as a fallback, the older
zynthian_widgets_qt.qt.hook last; none without the setting or without a hook there."""

import sys

import pytest

from zynqt import widget_shim

PACKAGES = ("uniwidgets", "zynwidgets", "zynthian_widgets_qt")


@pytest.fixture
def shim(monkeypatch):
    """widget_shim with a fresh state; the fake packages and sys.path entries are undone after"""
    def forget():
        for m in list(sys.modules):
            if m.split(".")[0] in PACKAGES:
                del sys.modules[m]
    forget()
    monkeypatch.setattr(widget_shim, "_hook", None)
    monkeypatch.setattr(widget_shim, "_tried", False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield widget_shim
    forget()


def make_hook(root, package):
    d = root / package
    d.mkdir(parents=True)
    (d / "__init__.py").write_text("")
    (d / "hook.py").write_text(f"API_VERSION = 1\nNAME = {package!r}\n")


def test_uniwidgets_first(shim, tmp_path, monkeypatch):
    make_hook(tmp_path, "uniwidgets")
    make_hook(tmp_path, "zynwidgets")
    monkeypatch.setenv(shim.ENV, str(tmp_path))
    h = shim.hook()
    assert h is not None and h.NAME == "uniwidgets"
    assert shim.hook() is h


def test_zynwidgets_fallback(shim, tmp_path, monkeypatch):
    """An install from before the rename (only the zynwidgets package)"""
    make_hook(tmp_path, "zynwidgets")
    monkeypatch.setenv(shim.ENV, str(tmp_path))
    h = shim.hook()
    assert h is not None and h.NAME == "zynwidgets"


def test_no_hook_there(shim, tmp_path, monkeypatch):
    monkeypatch.setenv(shim.ENV, str(tmp_path))
    assert shim.hook() is None


def test_unset(shim, monkeypatch):
    monkeypatch.delenv(shim.ENV, raising=False)
    assert shim.hook() is None
