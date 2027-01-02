"""desktop/zynthian_session.sh: a kiosk session's end stops zynthian before the compositor.
2027-01-02 (the Duet, greetd + cage): `systemctl restart greetd` sent SIGTERM to cage, which quit at
once; Qt's Wayland client ended the UI at the broken connection with _exit(-1) (exit status 255),
before the last state was saved. Here a fake compositor (quits at once on TERM or HUP, as cage),
the real launcher and a fake Qt UI (saves on TERM, then exits 101)."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit,
              pytest.mark.skipif(not shutil.which("bash") or not shutil.which("flock") or not os.path.isdir("/proc"),
                                 reason="needs bash, flock, /proc")]

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"

# As cage: runs its client, ends when the client has ended; TERM/HUP end it at once, and its
# client with it (Qt's _exit at the broken Wayland connection)
FAKE_COMPOSITOR = """#!/bin/bash
log=$FAKE_COMPOSITOR_LOG
client=
trap 'echo TERM >>"$log"; kill -KILL $client; exit 143' TERM
trap 'echo HUP >>"$log"; kill -KILL $client; exit 129' HUP
[ "$1" = -- ] && shift
"$@" &
client=$!
while kill -0 $client 2>/dev/null; do wait $client; done
echo "client ended" >>"$log"
exit 0
"""

# The Qt UI as zynthian_qt_main.py's signal handlers: stop (the last state saved), exit 101
FAKE_MAIN = """
import os, signal, time
def stop(s, f):
    time.sleep(0.3)
    with open(os.environ["FAKE_SAVED"], "w") as f:
        f.write(signal.Signals(s).name)
    os._exit(101)
for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
    signal.signal(s, stop)
with open(os.environ["FAKE_READY"], "w") as f:
    f.write(str(os.getpid()))
while True:
    time.sleep(0.05)
"""


@pytest.fixture
def session(tmp_path):
    """The real desktop scripts with a fake Qt UI and a fake compositor; a set-up HOME"""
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
    comp = tmp_path / "compositor"
    comp.write_text(FAKE_COMPOSITOR)
    comp.chmod(0o755)
    run = tmp_path / "run"
    run.mkdir()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("ZYNTHIAN_", "XDG_", "LV2_", "VIRTUAL_ENV"))}
    env.update(HOME=str(h), ZYNTHIAN_DIR=str(zdir), ZYNTHIAN_UI_DIR=str(ui), ZYNTHIAN_LIB_DIR=str(tmp_path / "lib"),
               ZYNTHIAN_UI="qt", XDG_RUNTIME_DIR=str(run), ZYNTHIAN_JACK_CLIENT_TIMEOUT="0",
               FAKE_COMPOSITOR_LOG=str(tmp_path / "compositor.log"), FAKE_SAVED=str(tmp_path / "saved"),
               FAKE_READY=str(tmp_path / "ready"))
    return ui, comp, env, tmp_path


def start(cmd, env):
    """The session's process as a display manager starts it: a session of its own"""
    return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)


def wait_for(path, timeout=30):
    deadline = time.monotonic() + timeout
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert path.exists(), f"{path} not there after {timeout}s"


def kill_client(tmp):
    """The fake Qt UI or client (its PID in the ready file), e.g. left by a compositor that was
    stopped first; it holds the session's output open"""
    try:
        os.kill(int((tmp / "ready").read_text()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


def finish(proc, tmp, timeout=15):
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        kill_client(tmp)
        out, _ = proc.communicate()
        pytest.fail(f"the session didn't end: {out}")
    return out


def read(path):
    return path.read_text() if path.exists() else ""


@pytest.mark.parametrize("how", ["TERM", "hangup", "TERM+hangup"])
def test_zynthian_stops_before_the_compositor(session, how):
    """greetd's SIGTERM to the session's process, the VT's hangup (SIGHUP to the session's
    process group), or both at once (`systemctl restart greetd`): zynthian saves and exits 101,
    the compositor is never signalled and ends after its client"""
    ui, comp, env, tmp = session
    if how == "TERM+hangup":
        slow = tmp / "slow-bin"
        slow.mkdir()
        (slow / "cat").write_text(f"#!/bin/sh\nsleep 0.5\nexec {shutil.which('cat')} \"$@\"\n")
        (slow / "cat").chmod(0o755)
        env = dict(env, PATH=f"{slow}:{env['PATH']}")
    proc = start(["bash", str(ui / "desktop" / "zynthian_session.sh"), str(comp), "--",
                  "bash", str(ui / "desktop" / "zynthian_desktop.sh")], env)
    try:
        wait_for(tmp / "ready")
        if how.startswith("TERM"):
            os.kill(proc.pid, signal.SIGTERM)
        if how == "hangup":
            os.killpg(proc.pid, signal.SIGHUP)
        elif how == "TERM+hangup":
            # greetd exits after its TERM: the session's leader ends, the VT hangs up while the script
            # still handles the TERM. A process it runs then gets the HUP too: in the VM (2027-01-02)
            # its $(cat PIDFILE) ended with status 129, the PID read as empty, the compositor stopped
            # first (status 255 again). A slow cat here (first in PATH) holds that moment.
            time.sleep(0.2)
            os.killpg(proc.pid, signal.SIGHUP)
        out = finish(proc, tmp)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        kill_client(tmp)
    assert read(tmp / "saved") == "SIGTERM", out
    assert read(tmp / "compositor.log") == "client ended\n", out
    assert "zynthian exit status: 101" in out
    assert "stopping zynthian (launcher" in out
    assert proc.returncode == 0, out
    assert not list((tmp / "run").iterdir()), "the PID file is left"


def test_no_launcher_yet_stops_the_client(session):
    """A stop while the session's setup runs (no launcher has written its PID): the compositor's
    client gets TERM, the compositor ends after it, the session at once"""
    ui, comp, env, tmp = session
    proc = start(["bash", str(ui / "desktop" / "zynthian_session.sh"), str(comp), "--",
                  "bash", "-c", 'echo $$ >"$FAKE_READY"; exec sleep 300'], env)
    try:
        wait_for(tmp / "ready")
        t = time.monotonic()
        os.kill(proc.pid, signal.SIGTERM)
        out = finish(proc, tmp, timeout=10)
        assert time.monotonic() - t < 5, out
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
    assert "no zynthian launcher yet, stopping the compositor's client" in out
    assert read(tmp / "compositor.log") == "client ended\n", out
    assert proc.returncode == 0, out


def test_compositor_left_running_is_stopped_after_the_timeout(session):
    """A launcher that doesn't end (here: ignores TERM): the compositor gets TERM after
    ZYNTHIAN_SESSION_STOP_TIMEOUT"""
    ui, comp, env, tmp = session
    env["ZYNTHIAN_SESSION_STOP_TIMEOUT"] = "1"
    proc = start(["bash", str(ui / "desktop" / "zynthian_session.sh"), str(comp), "--", "bash", "-c",
                  'trap "" TERM; echo $$ >"$ZYNTHIAN_SESSION_PIDFILE"; echo $$ >"$FAKE_READY"; '
                  'while :; do sleep 0.1; done'], env)
    try:
        wait_for(tmp / "ready")
        os.kill(proc.pid, signal.SIGTERM)
        out = finish(proc, tmp)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
        kill_client(tmp)  # left by its compositor
    assert "still running after 1s" in out
    assert read(tmp / "compositor.log") == "TERM\n", out
