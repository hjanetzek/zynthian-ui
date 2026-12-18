"""The JACK test harness itself (tests/jacktest.py), on the session's dummy jackd."""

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
