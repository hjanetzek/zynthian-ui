"""zynthian_power_control.power_method(): ZYNTHIAN_POWER_METHOD overrides the guess"""

import pytest

from zyngui import zynthian_power_control as pc


@pytest.fixture
def systemd(monkeypatch):
    def set_(present):
        monkeypatch.setattr(pc.os.path, "isdir", lambda p: present if p == "/run/systemd/system" else False)
        monkeypatch.setattr(pc.shutil, "which", lambda c: "/usr/bin/systemctl" if present else None)
    return set_


def test_desktop_without_override(monkeypatch, systemd):
    systemd(True)
    monkeypatch.delenv("ZYNTHIAN_POWER_METHOD", raising=False)
    monkeypatch.setattr(pc.zynconf, "desktop_mode", True, raising=False)
    assert pc.power_method() == "desktop"


@pytest.mark.parametrize("value", ["logind", "LOGIND", " logind "])
def test_override_logind_on_a_desktop_build(monkeypatch, systemd, value):
    systemd(True)
    monkeypatch.setenv("ZYNTHIAN_POWER_METHOD", value)
    monkeypatch.setattr(pc.zynconf, "desktop_mode", True, raising=False)
    assert pc.power_method() == "logind"


def test_override_logind_needs_systemd(monkeypatch, systemd):
    systemd(False)
    monkeypatch.setenv("ZYNTHIAN_POWER_METHOD", "logind")
    monkeypatch.setattr(pc.zynconf, "desktop_mode", True, raising=False)
    assert pc.power_method() == "desktop"


def test_override_exit_code_and_unknown(monkeypatch, systemd):
    systemd(True)
    monkeypatch.setattr(pc.zynconf, "desktop_mode", True, raising=False)
    monkeypatch.setenv("ZYNTHIAN_POWER_METHOD", "exit_code")
    assert pc.power_method() == "exit_code"
    monkeypatch.setenv("ZYNTHIAN_POWER_METHOD", "bogus")
    assert pc.power_method() == "desktop"     # ignored: the guess
