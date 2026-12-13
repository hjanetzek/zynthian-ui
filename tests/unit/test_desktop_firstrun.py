"""desktop/zynthian_firstrun.sh (zynthian --setup-dirs) and setup_desktop.sh dirs in a throw-away
HOME: the user's directories on a first run, nothing the user changed overwritten on a later one,
callers at the same time (launcher, webconf, a kiosk's first-run service) waiting for each other."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit,
              pytest.mark.skipif(not shutil.which("bash") or not shutil.which("flock"), reason="needs bash, flock")]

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


def test_first_run_makes_the_directories(home):
    h, env, _ = home
    proc = run([str(DESKTOP / "zynthian_firstrun.sh")], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_set_up(h)


def test_launcher_setup_dirs_option(home):
    h, env, _ = home
    proc = run([str(DESKTOP / "zynthian_desktop.sh"), "--setup-dirs"], dict(env, ZYNTHIAN_LIB_DIR="/nonexistent"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_set_up(h)


def test_concurrent_first_runs(home):
    h, env, _ = home
    procs = [subprocess.Popen(["bash", str(DESKTOP / "zynthian_firstrun.sh")], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(5)]
    outs = [p.communicate(timeout=60)[0] for p in procs]
    assert [p.returncode for p in procs] == [0] * 5, outs
    # Only one of them made the directories, the others found them made
    assert sum("=== Config in" in out for out in outs) == 1, outs
    assert_set_up(h)


def test_waits_for_a_first_run_in_progress(home):
    h, env, _ = home
    cfg = config_of(h)
    cfg.mkdir(parents=True)
    holder = subprocess.Popen(["flock", str(cfg / ".firstrun.lock"), "sleep", "30"])
    try:
        time.sleep(0.3)
        waiter = subprocess.Popen(["bash", str(DESKTOP / "zynthian_firstrun.sh")], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1)
        assert waiter.poll() is None
        assert not (cfg / "zynthian_envars.sh").exists()
    finally:
        holder.kill()
        holder.wait()
    assert waiter.wait(timeout=60) == 0, waiter.stdout.read()
    assert_set_up(h)


def test_later_runs_keep_the_users_files(home):
    h, env, zdir = home
    assert run([str(DESKTOP / "zynthian_firstrun.sh")], env).returncode == 0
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
    # setup_desktop.sh dirs itself (what zynthian_firstrun.sh does only on a first run), and the
    # first run on an existing setup
    for cmd in ([str(DESKTOP / "setup_desktop.sh"), "dirs"], [str(DESKTOP / "zynthian_firstrun.sh")]):
        proc = run(cmd, env)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        for f, text in changed.items():
            assert f.read_text() == text, f
    # The missing factory files are copied
    assert sorted(p.name for p in (cfg / "wiring-profiles").iterdir()) == ["v4_new", "v5", "z2"]


def test_existing_setup_gets_jalv_dir(home):
    h, env, _ = home
    cfg = config_of(h)
    cfg.mkdir(parents=True)
    (cfg / "zynthian_envars.sh").write_text("export MINE=1\n")
    proc = run([str(DESKTOP / "zynthian_firstrun.sh")], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (cfg / "jalv").is_dir()
    # An existing setup isn't set up again
    assert not (cfg / "wiring-profiles").exists()
    assert (cfg / "zynthian_envars.sh").read_text() == "export MINE=1\n"
