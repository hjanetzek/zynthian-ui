"""desktop/zynthian_desktop.sh: no engine outlives zynthian, also an engine in a session of its own
(pexpect's pty: Pure Data, which ignores the pty's hangup, stayed after Ctrl-C when zynthian
didn't stop its engines). A fake zynthian_qt_main.py starts such a process and exits without
stopping it."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit,
              pytest.mark.skipif(not shutil.which("bash") or not shutil.which("flock") or not os.path.isdir("/proc"),
                                 reason="needs bash, flock, /proc")]

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"

FAKE_MAIN = """
import os, subprocess
# An engine as pexpect starts it: a session (and process group) of its own
p = subprocess.Popen(["sleep", "300"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
with open(os.environ["FAKE_PIDFILE"], "w") as f:
    f.write(str(p.pid))
os._exit(0)  # power off: the launcher ends
"""


def alive(pid):
    """Running (a zombie, not reaped by a container's init, counts as gone)"""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@pytest.fixture
def launcher(tmp_path):
    """A zynthian-ui directory with the real desktop scripts and a fake Qt UI; a set-up HOME"""
    ui = tmp_path / "ui"
    shutil.copytree(DESKTOP, ui / "desktop")
    (ui / "zyncoder").mkdir()
    (ui / "zynthian_qt_main.py").write_text(FAKE_MAIN)
    zdir = tmp_path / "share"
    (zdir / "zynthian-sys" / "config").mkdir(parents=True)
    (zdir / "zynthian-data").mkdir()
    h = tmp_path / "home"
    cfg = h / ".config" / "zynthian"
    cfg.mkdir(parents=True)
    (cfg / "zynthian_envars.sh").write_text("")
    (cfg / "engine_config.json").write_text("{}\n")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ZYNTHIAN_", "XDG_", "LV2_", "VIRTUAL_ENV"))}
    env.update(HOME=str(h), ZYNTHIAN_DIR=str(zdir), ZYNTHIAN_UI_DIR=str(ui), ZYNTHIAN_LIB_DIR=str(tmp_path / "lib"),
               ZYNTHIAN_UI="qt", FAKE_PIDFILE=str(tmp_path / "engine.pid"))
    return ui, env, tmp_path / "engine.pid"


def test_engine_in_own_session_is_stopped_after_exit(launcher):
    ui, env, pidfile = launcher
    # Not the launcher's: must stay
    other = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        proc = subprocess.run(["bash", str(ui / "desktop" / "zynthian_desktop.sh")], env=env,
                              capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        engine = int(pidfile.read_text())
        deadline = time.monotonic() + 2
        while alive(engine) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(engine), proc.stdout + proc.stderr
        assert "stopping the engines zynthian left behind: sleep" in proc.stdout
        assert alive(other.pid)
    finally:
        other.kill()
        other.wait()
        if pidfile.exists() and alive(int(pidfile.read_text())):
            os.kill(int(pidfile.read_text()), 9)


# jack_lsp lists a killed zynthian's ZynMidiRouter until jackd has noticed it is gone; meanwhile the
# new zynthian couldn't open it (exit 202). The fake jack_lsp lists it for the first $1 calls.
FAKE_JACK_LSP = """#!/bin/bash
n=$(cat "$FAKE_LSP_COUNT")
echo $((n - 1)) > "$FAKE_LSP_COUNT"
echo system:capture_1
echo ZynMidiRouterX:dev0_in
[ "$n" -gt 0 ] && echo ZynMidiRouter:dev0_in && echo ZynMidiRouter:seq_in
exit 0
"""

FAKE_MAIN_LSP = """
import os
with open(os.environ["FAKE_STARTED"], "w") as f:
    f.write(open(os.environ["FAKE_LSP_COUNT"]).read())
os._exit(0)
"""


def run_with_jack_lsp(launcher, stale_calls, timeout=None):
    ui, env, _ = launcher
    tmp = ui.parent
    (ui / "zynthian_qt_main.py").write_text(FAKE_MAIN_LSP)
    bindir = tmp / "bin"
    bindir.mkdir()
    (bindir / "jack_lsp").write_text(FAKE_JACK_LSP)
    (bindir / "jack_lsp").chmod(0o755)
    (tmp / "lsp_count").write_text(str(stale_calls))
    env = dict(env, PATH=f"{bindir}:{env['PATH']}", FAKE_LSP_COUNT=str(tmp / "lsp_count"),
               FAKE_STARTED=str(tmp / "started"))
    if timeout is not None:
        env["ZYNTHIAN_JACK_CLIENT_TIMEOUT"] = str(timeout)
    proc = subprocess.run(["bash", str(ui / "desktop" / "zynthian_desktop.sh")], env=env,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    # The lsp count when zynthian started: <= 0 = ZynMidiRouter no longer listed
    return proc.stdout, int((tmp / "started").read_text())


def test_start_waits_for_stale_zynmidirouter(launcher):
    out, count = run_with_jack_lsp(launcher, 3)
    assert "waiting until JACK drops the clients of the last zynthian: ZynMidiRouter\n" in out
    assert "starting anyway" not in out
    assert count <= 0


def test_start_without_stale_clients_does_not_wait(launcher):
    out, count = run_with_jack_lsp(launcher, 0)
    assert "waiting until JACK drops" not in out
    assert count == -1  # one jack_lsp call


def test_start_waits_bounded(launcher):
    t0 = time.monotonic()
    out, count = run_with_jack_lsp(launcher, 10000, timeout=1)
    assert "JACK clients still registered after 1s, starting anyway: ZynMidiRouter" in out
    assert count > 0
    assert time.monotonic() - t0 < 10
