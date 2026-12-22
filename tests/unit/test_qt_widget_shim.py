"""zynqt/widget_shim.py: it loads uniwidgets.hook from Python's path (a system install), with
ZYNTHIAN_QT_WIDGET_SHIM's directory first when set; none without the package."""

import sys

import pytest

from zynqt import widget_shim


@pytest.fixture
def shim(monkeypatch):
    """widget_shim with a fresh state; the fake package and sys.path entries are undone after"""
    def forget():
        for m in list(sys.modules):
            if m.split(".")[0] == "uniwidgets":
                del sys.modules[m]
    forget()
    monkeypatch.setattr(widget_shim, "_hook", None)
    monkeypatch.setattr(widget_shim, "_tried", False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delenv(widget_shim.ENV, raising=False)
    yield widget_shim
    forget()


def make_hook(root, name="dev"):
    d = root / "uniwidgets"
    d.mkdir(parents=True)
    (d / "__init__.py").write_text("")
    (d / "hook.py").write_text(f"API_VERSION = 1\nNAME = {name!r}\n")


def not_installed(monkeypatch):
    """uniwidgets isn't importable from sys.path (whatever the test machine has installed)"""
    monkeypatch.setitem(sys.modules, "uniwidgets", None)


def test_from_the_setting(shim, tmp_path, monkeypatch):
    make_hook(tmp_path)
    monkeypatch.setenv(shim.ENV, str(tmp_path))
    h = shim.hook()
    assert h is not None and h.NAME == "dev"
    assert shim.hook() is h


def test_setting_comes_before_a_system_install(shim, tmp_path, monkeypatch):
    make_hook(tmp_path / "system", "system")
    make_hook(tmp_path / "dev", "dev")
    sys.path.append(str(tmp_path / "system"))
    monkeypatch.setenv(shim.ENV, str(tmp_path / "dev"))
    assert shim.hook().NAME == "dev"


@pytest.mark.parametrize("value", [None, "", "  "])
def test_system_install_without_the_setting(shim, tmp_path, monkeypatch, value):
    make_hook(tmp_path, "system")
    # first on the path: the fake stands for the system install, also where uniwidgets is installed
    sys.path.insert(0, str(tmp_path))
    if value is not None:
        monkeypatch.setenv(shim.ENV, value)
    h = shim.hook()
    assert h is not None and h.NAME == "system"


def test_no_hook_there(shim, tmp_path, monkeypatch):
    not_installed(monkeypatch)
    monkeypatch.setenv(shim.ENV, str(tmp_path))
    assert shim.hook() is None


def test_not_installed(shim, monkeypatch):
    not_installed(monkeypatch)
    assert shim.hook() is None
