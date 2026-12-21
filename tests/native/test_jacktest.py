"""The JACK test harness itself (tests/jacktest.py), on the session's dummy jackd."""

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests import jacktest
from tests.jacktest import FreewheelRunner

pytestmark = [pytest.mark.native, pytest.mark.jack]


class FrameCounter(jacktest.TestClient):  # Imported by its module: pytest would try to collect TestClient
    """Counts the frames of the process cycles it runs"""

    def __init__(self, server, name="zyntest_frame_counter"):
        super().__init__(server, name)
        self.frames = 0

    def process(self, frame, nframes):
        self.frames += nframes


def test_freewheel_run_right_after_activate_runs_the_whole_time(jack_server):
    """A runner asked to run before its first cycle runs the requested time, not just a few cycles.

    Its frame time is 0 until its first cycle: counted from there, the target is in the past once the server has run
    longer than the requested time, and the run ends at once (e.g. a note expected late in the run never comes).
    """
    secs = 2.0
    counter = FrameCounter(jack_server)
    warmup = FreewheelRunner(jack_server, "zyntest_warmup_runner")
    for c in (counter, warmup):
        c.activate()
    try:
        while warmup.client.last_frame_time < jack_server.seconds(secs + 1.0):
            warmup.run_seconds(1.0)  # The server's frame time goes beyond the requested time
        runner = FreewheelRunner(jack_server, "zyntest_fresh_runner")
        runner.activate()
        try:
            start = counter.frames
            runner.run_seconds(secs)
            assert counter.frames - start >= jack_server.seconds(secs) - jack_server.period
        finally:
            runner.close()
    finally:
        for c in (counter, warmup):
            c.close()


REPO = Path(__file__).resolve().parents[2]

CLOSE_SCRIPT = textwrap.dedent("""
    import random, sys, threading, time, types
    sys.path.insert(0, sys.argv[1])
    from tests.jacktest import TestClient
    server = types.SimpleNamespace(name=sys.argv[2])   # the session's server (TestClient uses its name)
    def busy():                                # Python threads that want the GIL all the time
        while True:
            sum(range(2000))
    for _ in range(4):
        threading.Thread(target=busy, daemon=True).start()
    class Busy(TestClient):
        def process(self, frame, nframes):
            sum(range(300))
    for i in range(int(sys.argv[3])):
        c = Busy(server, f"zyntest_close_{i}")
        c.activate()
        time.sleep(random.random() * 0.03)
        c.close()
    print("closed", flush=True)
""")


def test_close_while_other_threads_hold_the_gil(jack_server):
    """TestClient.close() while the process callback (Python) waits for the GIL or runs.

    jack2's jack_deactivate() stops the process thread with an asynchronous pthread_cancel(): it used to kill the
    thread inside the Python callback, holding the GIL (the process hung at once) or halfway through a change of the
    interpreter's state (a segfault later: the session's AudioCapture, closed in the suite's last teardown). close()
    now lets the thread end itself first. In a child process: the old way hangs or kills it.
    """
    # timeout: below the test's own (pytest-timeout's thread method would end the whole run)
    result = subprocess.run([sys.executable, "-c", CLOSE_SCRIPT, str(REPO), jack_server.name, "30"], cwd=REPO,
                            env=jack_server.client_env(), capture_output=True, text=True, timeout=40)
    assert result.returncode == 0 and "closed" in result.stdout, result.stderr[-2000:]
