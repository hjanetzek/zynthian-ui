"""The JACK stall watchdog and the shutdown deadline (zyngine.zynthian_jack_watchdog): the stall
decision on (time, process cycles, frame time) samples, the watchdog thread on a fake probe, the
once-per-REPEAT_SECONDS guard, ShutdownDeadline with a fake exit. The state manager's part runs in
the native/integration suites with a real jackd (the watchdog starts with every state manager)."""

import threading
import time

from zyngine import zynthian_jack_watchdog as jw

RATE = 48000
PERIOD = 256


def run_samples(det, samples):
    """samples: (seconds, cycles, frame_time); the results"""
    return [det.sample(t, c, f) for t, c, f in samples]


def test_running_client_no_stall():
    det = jw.StallDetector(10, RATE)
    assert not any(run_samples(det, [(t, t * 187, t * RATE) for t in range(60)]))


def test_stall_while_server_runs():
    det = jw.StallDetector(10, RATE)
    res = run_samples(det, [(t, 500, t * RATE) for t in range(15)])
    assert res.index(True) == 10
    assert res.count(True) == 1     # once
    assert det.stalled_seconds(14) == 14


def test_stopped_server_no_stall():
    """No cycles and no frame time: a stopped server (its shutdown is another matter)"""
    det = jw.StallDetector(10, RATE)
    assert not any(run_samples(det, [(t, 500, 123456) for t in range(60)]))


def test_server_mostly_away_no_stall():
    """The frame time went on for less than half of the time: no stall (e.g. a NetJACK2 slave whose
    master is gone and whose driver waits)"""
    det = jw.StallDetector(10, RATE)
    assert not any(run_samples(det, [(t, 500, min(t, 4) * RATE) for t in range(11)]))


def test_frame_time_jump_no_stall():
    """A new server's frame time starts anew: a jump back (huge as uint32) isn't a running server"""
    det = jw.StallDetector(10, RATE)
    assert not any(run_samples(det, [(0, 500, 10 ** 9)] + [(t, 500, t * RATE) for t in range(1, 20)]))


def test_frame_time_wraps():
    det = jw.StallDetector(10, RATE)
    start = jw.U32 - 3 * RATE
    res = run_samples(det, [(t, 7, (start + t * RATE) % jw.U32) for t in range(12)])
    assert res.index(True) == 10


def test_cycles_wrap_and_resume():
    """Any change of the cycle count is progress (it wraps); after a stall that resolved, a new one
    is found again"""
    det = jw.StallDetector(5, RATE)
    assert not det.sample(0, jw.U32 - 1, 0)
    assert not det.sample(1, 0, RATE)
    assert [det.sample(t, 0, t * RATE) for t in range(2, 8)].count(True) == 1
    assert not det.sample(8, 1, 8 * RATE)
    assert [det.sample(t, 1, t * RATE) for t in range(9, 15)].count(True) == 1


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_watchdog_thread_calls_on_stall_once():
    clock = FakeClock()
    calls = []
    fired = threading.Event()

    def probe():
        clock.t += 1            # one "second" per sample
        return 42, int(clock.t * RATE) % jw.U32

    def on_stall(seconds):
        calls.append(seconds)
        fired.set()

    wd = jw.JackWatchdog(probe, RATE, on_stall, stall_seconds=3, interval=0.005, clock=clock)
    wd.start()
    assert fired.wait(5)
    wd.thread.join(2)           # the thread ends after a stall
    assert not wd.thread.is_alive()
    assert calls == [3]
    wd.stop()


def test_watchdog_stop_and_probe_errors():
    clock = FakeClock()
    state = {"n": 0}

    def probe():
        state["n"] += 1
        clock.t += 1
        if state["n"] % 2:
            raise OSError("no client")
        return state["n"], int(clock.t * RATE)

    wd = jw.JackWatchdog(probe, RATE, lambda s: (_ for _ in ()).throw(AssertionError("stall")),
                         stall_seconds=2, interval=0.002, clock=clock)
    wd.start()
    time.sleep(0.1)
    thread = wd.thread
    wd.stop()
    assert not thread.is_alive()
    assert state["n"] > 5


def test_restarted_recently(tmp_path):
    marker = tmp_path / "stall"
    assert not jw.restarted_recently(str(marker), now=1000.0)      # first: marker written
    assert float(marker.read_text()) == 1000.0
    assert jw.restarted_recently(str(marker), now=1000.0 + jw.REPEAT_SECONDS - 1)
    assert not jw.restarted_recently(str(marker), now=1000.0 + jw.REPEAT_SECONDS + 1)
    assert not jw.restarted_recently(str(marker), now=10.0)         # clock went back: not recent
    marker.write_text("garbage")
    assert not jw.restarted_recently(str(marker), now=5.0)


def test_shutdown_deadline_passes():
    exits = []
    with jw.ShutdownDeadline(102, seconds=0.5, exit_func=exits.append):
        pass
    time.sleep(0.7)
    assert exits == []


def test_shutdown_deadline_hit():
    exits = []
    hit = threading.Event()

    def exit_func(code):
        exits.append(code)
        hit.set()

    with jw.ShutdownDeadline(102, seconds=0.1, exit_func=exit_func):
        assert hit.wait(3)      # a hanging close: the deadline acts during the block
    assert exits == [102]


def test_shutdown_deadline_env(monkeypatch):
    monkeypatch.setenv("ZYNTHIAN_SHUTDOWN_TIMEOUT", "7")
    assert jw.ShutdownDeadline(0).seconds == 7
    monkeypatch.setenv("ZYNTHIAN_SHUTDOWN_TIMEOUT", "x")
    assert jw.ShutdownDeadline(0).seconds == jw.SHUTDOWN_SECONDS
    monkeypatch.setenv("ZYNTHIAN_SHUTDOWN_TIMEOUT", "0")
    exits = []
    with jw.ShutdownDeadline(0, exit_func=exits.append):
        time.sleep(0.05)
    assert exits == []


def test_run_bounded():
    assert jw.run_bounded(lambda: None, 1, "quick")
    block = threading.Event()
    assert not jw.run_bounded(block.wait, 0.05, "blocked")
    block.set()
