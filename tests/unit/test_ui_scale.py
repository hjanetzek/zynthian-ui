"""Screen scaling, the UI-independent part (zyngui/zynthian_ui_scale.py; docs/qt-theming.md
"Screen scaling"):

- the arithmetic: settings read as percentages ("auto" / "" the screen's own, factors, "%"),
  clamped; the steps the keys go through; what is saved; the text shown;
- Admin > Screen Scaling saves ZYNTHIAN_UI_SCREEN_SCALE in zynthian_envars.sh (the default as an
  empty value), read back at the next start.
"""

import subprocess

import pytest

from zyngui import zynthian_ui_scale as us

pytestmark = pytest.mark.unit


# The arithmetic

@pytest.mark.parametrize("value, percent", [
    (None, 100), ("", 100), ("auto", 100), (" Auto ", 100), ("junk", 100), ("0", 100), ("-2", 100),
    ("125", 125), ("125%", 125), (" 80 % ", 80), ("1.25", 125), ("1.5", 150), ("2", 200),
    ("0.5", 50), ("1000", 200), ("20", 50), ("0.1", 50), (133, 133),
])
def test_parse(value, percent):
    assert us.parse(value) == percent


def test_configured_reads_the_environment():
    assert us.configured({us.VAR: "150"}) == 150
    assert us.configured({}) == 100


@pytest.mark.parametrize("percent, up, down", [
    (100, 110, 90), (50, 67, 50), (200, 200, 175), (133, 150, 125),
    (120, 125, 110),        # between steps: the next one in that direction
    (300, 200, 200), (10, 50, 50),
])
def test_steps(percent, up, down):
    assert us.step(percent, 1) == up
    assert us.step(percent, -1) == down


def test_every_step_is_reached_from_the_default_and_back():
    seen, p = [100], 100
    while us.step(p, 1) != p:
        p = us.step(p, 1)
        seen.append(p)
    while us.step(p, -1) != p:
        p = us.step(p, -1)
        seen.append(p)
    assert set(seen) == set(us.STEPS)


def test_setting_value_and_texts():
    assert us.setting_value(100) == ""
    assert us.setting_value(125) == "125"
    assert us.setting_value(500) == "200"
    assert us.factor(150) == 1.5
    assert us.label(75) == "75%"
    assert us.effective_text(125, 1.0) == "125%"
    assert us.effective_text(125, 1.5) == "125% × screen 1.5 = 1.88"


# Persistence (Admin > Screen Scaling)

@pytest.fixture
def envars(tmp_path, monkeypatch):
    from zynconf import zynthian_config
    path = tmp_path / "zynthian_envars.sh"
    path.write_text('#!/bin/bash\nexport ZYNTHIAN_UI_COLOR_BG="#000000"\n')
    monkeypatch.setattr(zynthian_config, "config_dir", str(tmp_path))
    monkeypatch.setattr(zynthian_config, "config_fpath", str(path))
    monkeypatch.setenv(us.VAR, "")     # save_config sets it: restored afterwards
    return path


def test_admin_saves_the_setting(envars):
    admin_settings = pytest.importorskip("zyngui.zynthian_admin_settings")
    assert admin_settings.set_screen_scale(133) == 133
    assert 'export ZYNTHIAN_UI_SCREEN_SCALE="133"' in envars.read_text().splitlines()
    assert us.configured() == 133               # the environment of this process too
    assert admin_settings.set_screen_scale(100) == 100
    assert 'export ZYNTHIAN_UI_SCREEN_SCALE=""' in envars.read_text().splitlines()
    assert us.configured() == 100
    # and what the launcher's shell gives the next start
    out = subprocess.run(["bash", "-c", f'source "{envars}"; echo "[${us.VAR}]"'], capture_output=True, text=True)
    assert out.stdout.strip() == "[]"
