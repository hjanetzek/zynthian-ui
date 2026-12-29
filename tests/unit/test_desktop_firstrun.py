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


# --- A kit's hardware settings (zynthian_firstrun.sh --kit, zynthian_kit_envars.sh) ---

# Like zynthian-sys' config/zynthian_envars_<KIT>.sh: hardware, ZynthianOS' paths and preferences
KIT_FILE = """\
#!/bin/bash
export ZYNTHIAN_KIT_VERSION="V5"
export ZYNTHIAN_OVERCLOCKING="Maximum"
export SOUNDCARD_NAME="V5 ADAC"
export SOUNDCARD_CONFIG="dtoverlay=hifiberry-dacplusadcpro\\nforce_eeprom_read=0"
export SOUNDCARD_MIXER="Digital_0,Digital_1,Headphone"
export JACKD_OPTIONS="-P 70 -s -S -d alsa -d hw:sndrpihifiberry -r 48000 -p 256 -n 2 -X raw"
export DISPLAY_NAME="MIPI DSI 800x480 (inverted)"
export DISPLAY_WIDTH="800"
export DISPLAY_HEIGHT="480"
export DISPLAY_ROTATION="Inverted"
export FRAMEBUFFER=""
export ZYNTHIAN_WIRING_LAYOUT="V5"
export ZYNTHIAN_WIRING_MCP23017_I2C_ADDRESS="0x20"
export ZYNTHIAN_WIRING_ZYNAPTIK_CONFIG=""
export ZYNTHIAN_UI_COLOR_BG="#000000"
export ZYNTHIAN_UI_FONT_SIZE="16"
export ZYNTHIAN_UI_TOUCH_NAVIGATION=""
export ZYNTHIAN_SCRIPT_MIDI_PROFILE="/zynthian/config/midi-profiles/default.sh"
export ZYNTHIAN_WIRING_LAYOUT_CUSTOM_PROFILE="/zynthian/config/wiring-profiles/v5"
export ZYNTHIAN_DIR="/zynthian"
export ZYNTHIAN_CONFIG_DIR="$ZYNTHIAN_DIR/config"
export ZYNTHIAN_UI_DIR="$ZYNTHIAN_DIR/zynthian-ui"
export ZYNTHIAN_EX_DATA_DIR="/media/root"
export LV2_PATH="/usr/lib/lv2:/zynthian/zynthian-plugins/lv2"
"""

# The user's envars: the desktop's hardware lines (some the kit hasn't), the user's own settings
USER_ENVARS = """\
#!/bin/bash
# mine
export ZYNTHIAN_KIT_VERSION="Desktop"
export SOUNDCARD_NAME="Desktop"
export JACKD_OPTIONS=""
export DISPLAY_WIDTH="1024"
export DISPLAY_HEIGHT="600"
export DISPLAY_KERNEL_OPTIONS=""
export ZYNTHIAN_WIRING_LAYOUT="DUMMIES"
export ZYNTHIAN_WIRING_ENCODER_A=""
export ZYNTHIAN_WIRING_LAYOUT_CUSTOM_PROFILE="mine"
export ZYNTHIAN_UI_GRAPHIC_LAYOUT="Z2"
export ZYNTHIAN_UI_COLOR_BG="#123456"
export ZYNTHIAN_SCRIPT_MIDI_PROFILE="$ZYNTHIAN_CONFIG_DIR/midi-profiles/default.sh"
export ZYNTHIAN_WIRING_LAYOUT="DUMMIES"
export MINE=1
"""


def envars_dict(text):
    """export KEY=VALUE lines -> {KEY: [VALUE, ...]} (every line of a key, in order)"""
    d = {}
    for line in text.splitlines():
        if line.startswith("export ") and "=" in line:
            k, v = line[len("export "):].split("=", 1)
            d.setdefault(k, []).append(v)
    return d


@pytest.fixture
def kit_home(home):
    h, env, zdir = home
    (zdir / "zynthian-sys" / "config" / "zynthian_envars_V5.sh").write_text(KIT_FILE)
    (zdir / "zynthian-sys" / "config" / "zynthian_envars_Z2.sh").write_text('export ZYNTHIAN_KIT_VERSION="Z2"\n')
    cfg = config_of(h)
    cfg.mkdir(parents=True)
    (cfg / "zynthian_envars.sh").write_text(USER_ENVARS)
    return h, env, zdir


def backups(cfg):
    return sorted(p.name for p in cfg.glob("zynthian_envars.sh.bak-*"))


def assert_kit_merged(text):
    d = envars_dict(text)
    # The kit's hardware, each key once
    assert d["ZYNTHIAN_KIT_VERSION"] == ['"V5"']
    assert d["SOUNDCARD_NAME"] == ['"V5 ADAC"']
    assert d["SOUNDCARD_CONFIG"] == ['"dtoverlay=hifiberry-dacplusadcpro\\nforce_eeprom_read=0"']
    assert d["SOUNDCARD_MIXER"] == ['"Digital_0,Digital_1,Headphone"']
    assert d["DISPLAY_WIDTH"] == ['"800"'] and d["DISPLAY_HEIGHT"] == ['"480"']
    assert d["DISPLAY_ROTATION"] == ['"Inverted"'] and d["FRAMEBUFFER"] == ['""']
    assert d["ZYNTHIAN_WIRING_LAYOUT"] == ['"V5"']
    assert d["ZYNTHIAN_WIRING_MCP23017_I2C_ADDRESS"] == ['"0x20"']
    assert d["ZYNTHIAN_WIRING_ZYNAPTIK_CONFIG"] == ['""']
    assert d["ZYNTHIAN_UI_FONT_SIZE"] == ['"16"'] and d["ZYNTHIAN_UI_TOUCH_NAVIGATION"] == ['""']
    # The previous kit's hardware settings the kit hasn't: gone
    for k in ("DISPLAY_KERNEL_OPTIONS", "ZYNTHIAN_WIRING_ENCODER_A", "ZYNTHIAN_UI_GRAPHIC_LAYOUT"):
        assert k not in d, k
    # Never from the kit: paths, references, ZynthianOS' jackd, preferences; the user's stay
    assert d["ZYNTHIAN_SCRIPT_MIDI_PROFILE"] == ['"$ZYNTHIAN_CONFIG_DIR/midi-profiles/default.sh"']
    assert d["ZYNTHIAN_WIRING_LAYOUT_CUSTOM_PROFILE"] == ['"mine"']
    assert d["JACKD_OPTIONS"] == ['""']
    assert d["ZYNTHIAN_UI_COLOR_BG"] == ['"#123456"']
    assert d["MINE"] == ["1"]
    for k in ("ZYNTHIAN_DIR", "ZYNTHIAN_CONFIG_DIR", "ZYNTHIAN_UI_DIR", "ZYNTHIAN_EX_DATA_DIR", "LV2_PATH",
              "ZYNTHIAN_OVERCLOCKING"):
        assert k not in d, k
    assert "/zynthian" not in text.replace("$ZYNTHIAN_CONFIG_DIR/", "") and "/media" not in text
    # Other lines and the order of the user's lines kept
    assert text.startswith("#!/bin/bash\n# mine\nexport ZYNTHIAN_KIT_VERSION=")


def test_kit_merges_only_hardware(kit_home):
    h, env, _ = kit_home
    cfg = config_of(h)
    proc = run([str(DESKTOP / "zynthian_kit_envars.sh"), "V5"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = (cfg / "zynthian_envars.sh").read_text()
    assert_kit_merged(text)
    # It says what it did
    out = proc.stdout
    assert 'set     ZYNTHIAN_WIRING_LAYOUT="V5"' in out
    assert "removed ZYNTHIAN_WIRING_ENCODER_A" in out
    skipped_value = next(line for line in out.splitlines() if "skipped (path" in line)
    assert "ZYNTHIAN_WIRING_LAYOUT_CUSTOM_PROFILE" in skipped_value
    skipped_other = next(line for line in out.splitlines() if "skipped (not hardware)" in line)
    for k in ("ZYNTHIAN_DIR", "ZYNTHIAN_SCRIPT_MIDI_PROFILE", "JACKD_OPTIONS", "LV2_PATH", "ZYNTHIAN_UI_COLOR_BG"):
        assert k in skipped_other, k
    # A backup of what it replaced
    [bak] = backups(cfg)
    assert (cfg / bak).read_text() == USER_ENVARS


def test_kit_is_idempotent(kit_home):
    h, env, _ = kit_home
    cfg = config_of(h)
    assert run([str(DESKTOP / "zynthian_kit_envars.sh"), "V5"], env).returncode == 0
    first = (cfg / "zynthian_envars.sh").read_text()
    proc = run([str(DESKTOP / "zynthian_kit_envars.sh"), "V5"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "unchanged" in proc.stdout
    assert (cfg / "zynthian_envars.sh").read_text() == first
    assert len(backups(cfg)) == 1


def test_kit_dry_run_writes_nothing(kit_home):
    h, env, _ = kit_home
    cfg = config_of(h)
    proc = run([str(DESKTOP / "zynthian_kit_envars.sh"), "-n", "V5"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert 'set     ZYNTHIAN_KIT_VERSION="V5"' in proc.stdout and "dry run" in proc.stdout
    assert (cfg / "zynthian_envars.sh").read_text() == USER_ENVARS
    assert backups(cfg) == []


def test_unknown_kit_lists_the_known_ones(kit_home):
    h, env, _ = kit_home
    for cmd in ([str(DESKTOP / "zynthian_kit_envars.sh"), "V9"], [str(DESKTOP / "zynthian_firstrun.sh"), "--kit", "V9"]):
        proc = run(cmd, env)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert "no configuration for kit 'V9'" in proc.stderr
        assert "V5" in proc.stderr and "Z2" in proc.stderr
    assert (config_of(h) / "zynthian_envars.sh").read_text() == USER_ENVARS
    proc = run([str(DESKTOP / "zynthian_kit_envars.sh"), "--list"], env)
    assert proc.stdout.split() == ["V5", "Z2"]


def test_kit_file_by_path_and_envars_option(kit_home, tmp_path):
    h, env, zdir = kit_home
    target = tmp_path / "other_envars.sh"
    target.write_text(USER_ENVARS)
    kit_file = zdir / "zynthian-sys" / "config" / "zynthian_envars_V5.sh"
    proc = run([str(DESKTOP / "zynthian_firstrun.sh"), "--kit", str(kit_file), "--envars", str(target)], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_kit_merged(target.read_text())
    # Only the file: the user's envars untouched, no first run of the user's directories
    assert (config_of(h) / "zynthian_envars.sh").read_text() == USER_ENVARS
    assert not (config_of(h) / "wiring-profiles").exists()


def test_first_run_with_kit(home):
    h, env, zdir = home
    (zdir / "zynthian-sys" / "config" / "zynthian_envars_V5.sh").write_text(KIT_FILE)
    proc = run([str(DESKTOP / "zynthian_firstrun.sh"), "--kit", "V5"], env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    cfg = config_of(h)
    # The directories made, then the kit's hardware into the desktop's envars
    assert (cfg / "wiring-profiles" / "v5").is_file() and (cfg / "jalv").is_dir()
    d = envars_dict((cfg / "zynthian_envars.sh").read_text())
    desktop = envars_dict((DESKTOP / "zynthian_envars_desktop.sh").read_text())
    assert d["ZYNTHIAN_WIRING_LAYOUT"] == ['"V5"'] and d["DISPLAY_WIDTH"] == ['"800"']
    assert d["ZYNTHIAN_SCRIPT_MIDI_PROFILE"] == desktop["ZYNTHIAN_SCRIPT_MIDI_PROFILE"]
    assert d["JACKD_OPTIONS"] == desktop["JACKD_OPTIONS"]
    assert "ZYNTHIAN_DIR" not in d and "ZYNTHIAN_CONFIG_DIR" not in d


def test_kit_without_envars_fails(home):
    h, env, zdir = home
    (zdir / "zynthian-sys" / "config" / "zynthian_envars_V5.sh").write_text(KIT_FILE)
    proc = run([str(DESKTOP / "zynthian_kit_envars.sh"), "V5"], env)
    assert proc.returncode == 1
    assert "doesn't exist" in proc.stderr
    assert not (config_of(h) / "zynthian_envars.sh").exists()
