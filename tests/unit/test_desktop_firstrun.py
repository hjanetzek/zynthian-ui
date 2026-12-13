"""desktop/setup_desktop.sh dirs in a throw-away HOME: the user's directories on a first run,
nothing the user changed overwritten on a later one."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit,
              pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")]

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"


@pytest.fixture
def home(tmp_path):
    """HOME with nothing of zynthian; ZYNTHIAN_DIR with minimal zynthian-sys and zynthian-data"""
    zdir = tmp_path / "share"
    sys_config = zdir / "zynthian-sys" / "config"
    (sys_config / "wiring-profiles").mkdir(parents=True)
    for name in ("v5", "z2"):
        (sys_config / "wiring-profiles" / name).write_text(f'ZYNTHIAN_WIRING_LAYOUT="{name}"\n')
    (sys_config / "sidechain.json").write_text("{}\n")
    (sys_config / "config_backup_items.txt").write_text("config\n")
    (sys_config / "data_backup_items.txt").write_text("data\n")
    (sys_config / "default_midi_profile.sh").write_text("export ZYNTHIAN_MIDI_X=1\n")
    snapshots = zdir / "zynthian-data" / "snapshots"
    (snapshots / "sub").mkdir(parents=True)
    (snapshots / "001-Factory.zss").write_text("factory\n")
    (snapshots / "sub" / "002.zss").write_text("factory 2\n")
    h = tmp_path / "home"
    h.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ZYNTHIAN_", "XDG_", "LV2_"))}
    env.update(HOME=str(h), ZYNTHIAN_DIR=str(zdir))
    env.pop("ZYNTHIAN_UI_DIR", None)
    return h, env, zdir


def run(cmd, env, **kw):
    return subprocess.run(["bash", *cmd], env=env, capture_output=True, text=True, timeout=60, **kw)


def config_of(h):
    return h / ".config" / "zynthian"


def data_of(h):
    return h / ".local" / "share" / "zynthian"


def assert_set_up(h):
    cfg, data = config_of(h), data_of(h)
    assert (cfg / "zynthian_envars.sh").read_text() == (DESKTOP / "zynthian_envars_desktop.sh").read_text()
    assert sorted(p.name for p in (cfg / "wiring-profiles").iterdir()) == ["v5", "z2"]
    for f in ("sidechain.json", "config_backup_items.txt", "data_backup_items.txt", "midi-profiles/default.sh"):
        assert (cfg / f).is_file(), f
    for d in ("jalv", "ctrldev", "touchscreen"):
        assert (cfg / d).is_dir(), d
    assert (data / "my-data" / "snapshots" / "000-Factory" / "sub" / "002.zss").is_file()
    assert (data / "plugins" / "lv2-widgets").is_dir()


def test_later_runs_keep_the_users_files(home):
    h, env, zdir = home
    assert run([str(DESKTOP / "setup_desktop.sh"), "dirs"], env).returncode == 0
    assert_set_up(h)
    cfg, data = config_of(h), data_of(h)
    changed = {cfg / "wiring-profiles" / "v5": "mine\n", cfg / "sidechain.json": '{"mine": 1}\n',
               cfg / "zynthian_envars.sh": "export MINE=1\n", cfg / "midi-profiles" / "default.sh": "mine\n",
               cfg / "config_backup_items.txt": "mine\n",
               data / "my-data" / "snapshots" / "000-Factory" / "001-Factory.zss": "mine\n"}
    for f, text in changed.items():
        f.write_text(text)
    (cfg / "wiring-profiles" / "z2").unlink()
    # Factory files touched after the copy (a package update)
    for f in (zdir / "zynthian-sys" / "config" / "wiring-profiles" / "v5", zdir / "zynthian-data" / "snapshots" / "001-Factory.zss"):
        os.utime(f, (time.time() + 100, time.time() + 100))
    (zdir / "zynthian-sys" / "config" / "wiring-profiles" / "v4_new").write_text("new\n")
    proc = run([str(DESKTOP / "setup_desktop.sh"), "dirs"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for f, text in changed.items():
        assert f.read_text() == text, f
    # The missing factory files are copied
    assert sorted(p.name for p in (cfg / "wiring-profiles").iterdir()) == ["v4_new", "v5", "z2"]
