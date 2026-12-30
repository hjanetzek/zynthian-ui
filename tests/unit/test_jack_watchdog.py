"""The JACK stall watchdog and the shutdown deadline (zyngine.zynthian_jack_watchdog): the stall
decision on (time, process cycles, frame time) samples, the JACK call tracker and the stuck-call
decision on fake clocks, the watchdog thread on a fake probe, the once-per-REPEAT_SECONDS guard,
ShutdownDeadline with a fake exit. The state manager's part runs in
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

    def on_stall(reason):
        calls.append(reason)
        fired.set()

    wd = jw.JackWatchdog(probe, RATE, on_stall, stall_seconds=3, interval=0.005, clock=clock)
    wd.start()
    assert fired.wait(5)
    wd.thread.join(2)           # the thread ends after a stall
    assert not wd.thread.is_alive()
    assert len(calls) == 1 and "haven't run for 3 s" in calls[0]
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


# ---- JACK calls: the tracker, the stuck-call decision ----

def test_tracker_times_calls_per_thread():
    clock = FakeClock()
    tr = jw.JackCallTracker(clock)

    def slow(x):
        clock.t += 2
        return x * 2

    def outer(x):
        clock.t += 1
        return tracked_slow(x)

    tracked_slow = tr.wrap("jack_get_ports", slow)
    assert tracked_slow(3) == 6
    assert tr.wrap("jack_connect", outer)(1) == 2     # a call within a call: the outer counts once
    me = threading.get_ident()
    assert tr.busy() == {me: (5.0, None, None)}
    assert tr.calls == {}


def test_tracker_call_in_progress_and_section():
    clock = FakeClock()
    tr = jw.JackCallTracker(clock)
    entered, release = threading.Event(), threading.Event()

    def blocking():
        entered.set()
        release.wait(5)

    def worker():
        with tr.section("MIDI autoconnect pass"):
            with tr.section("inner"):
                tr.call("jack_port_get_all_connections", blocking)

    t = threading.Thread(target=worker)
    t.start()
    assert entered.wait(5)
    clock.t = 7
    busy = tr.busy()
    assert busy[t.ident] == (7.0, "jack_port_get_all_connections", "MIDI autoconnect pass")
    release.set()
    t.join(5)
    assert tr.sections == {} and tr.calls == {}


def feed(det, samples):
    """samples: (seconds, {ident: seconds in JACK}, frame_time); the results"""
    return [det.sample(t, {i: (s, None, None) for i, s in busy.items()}, f) for t, busy, f in samples]


def test_stuck_call_while_server_runs():
    det = jw.RequestStallDetector(20, RATE)
    # Thread 1 enters a call at 5 s that doesn't return; thread 2 works normally
    res = feed(det, [(t, {1: max(0, t - 5), 2: t * 0.01}, t * RATE) for t in range(40)])
    first = next(i for i, r in enumerate(res) if r is not None)
    assert res[first] == 1
    assert 20 <= first <= 21      # 3/4 of a 20 s window in JACK: 15 s after the call began, once a window is full


def test_waiting_queries_back_to_back_are_a_stall():
    """WaitGraphChange for good: every query sleeps a period, the thread spends 98 % of its time in JACK"""
    det = jw.RequestStallDetector(20, RATE)
    res = feed(det, [(t, {1: t * 0.98}, t * RATE) for t in range(30)])
    assert res[20] == 1 and not any(res[:20])


def test_slow_but_progressing_pass_no_stall():
    """A long pass (Python's work, waits for the autoconnect lock, a slow first scan with many
    connects): far less than 3/4 of the time in JACK"""
    det = jw.RequestStallDetector(20, RATE)
    assert not any(feed(det, [(t, {1: t * 0.5}, t * RATE) for t in range(120)]))


def test_short_waits_no_stall():
    """A burst of waiting queries (a reconnect's graph change, ~1 s) now and then: no stall"""
    det = jw.RequestStallDetector(20, RATE)
    samples, jack_s = [], 0.0
    for t in range(120):
        if t % 5 == 0:
            jack_s += 0.9
        samples.append((t, {1: jack_s}, t * RATE))
    assert not any(feed(det, samples))


def test_stuck_call_server_stopped_no_stall():
    """The server doesn't run its cycles (stopped, a NetJACK2 slave waiting for its master): a
    request waits for it, a restart of zynthian wouldn't help"""
    det = jw.RequestStallDetector(20, RATE)
    assert not any(feed(det, [(t, {1: t}, 123456) for t in range(60)]))
    det = jw.RequestStallDetector(20, RATE)
    assert not any(feed(det, [(t, {1: t}, t * RATE // 3) for t in range(60)]))  # a third of the time


def test_stuck_call_frame_time_unknown():
    """No mixbus probe: the call's time alone decides"""
    det = jw.RequestStallDetector(10, RATE)
    res = feed(det, [(t, {1: t}, None) for t in range(15)])
    assert res.index(1) == 10


class FakeLib:
    JackPortIsInput = 1

    def __init__(self):
        self.calls = []

    def jack_connect(self, client, a, b):
        self.calls.append((a, b))
        return 0

    def jack_port_get_buffer(self, port, n):
        return n


class FakeJackModule:
    def __init__(self):
        self._lib = FakeLib()


def test_install_jack_call_tracking():
    clock = FakeClock()
    tr = jw.JackCallTracker(clock)
    mod = FakeJackModule()
    real = mod._lib
    assert jw.install_jack_call_tracking(mod, tr)
    assert jw.install_jack_call_tracking(mod, tr)           # once
    assert mod._lib._lib is real
    assert mod._lib.jack_connect(None, "a", "b") == 0
    assert real.calls == [("a", "b")]
    assert threading.get_ident() in tr.totals               # tracked
    assert mod._lib.jack_port_get_buffer.__func__ is FakeLib.jack_port_get_buffer   # real time: as it is
    assert mod._lib.JackPortIsInput == 1
    assert not jw.install_jack_call_tracking(object(), tr)
    assert not jw.install_jack_call_tracking(None, tr)


def test_watchdog_thread_stuck_call():
    """The watchdog with the cycle check off: a thread stuck in a tracked call -> on_stall once,
    naming the thread and the call"""
    clock = FakeClock()
    tr = jw.JackCallTracker(clock)
    entered, release = threading.Event(), threading.Event()
    reasons = []
    fired = threading.Event()

    def probe():
        clock.t += 1
        return 42, int(clock.t * RATE) % jw.U32

    def on_stall(reason):
        reasons.append(reason)
        fired.set()

    def worker():
        with tr.section("audio autoconnect pass"):
            tr.call("jack_port_get_all_connections", lambda: (entered.set(), release.wait(10)))

    t = threading.Thread(target=worker, name="Autoconnect")
    t.start()
    assert entered.wait(5)
    wd = jw.JackWatchdog(probe, RATE, on_stall, stall_seconds=0, interval=0.002, clock=clock,
                         calls=tr, request_stall_seconds=5)
    wd.start()
    try:
        assert fired.wait(5)
        wd.thread.join(2)
        assert len(reasons) == 1
        assert "'Autoconnect'" in reasons[0] and "audio autoconnect pass" in reasons[0]
        assert "jack_port_get_all_connections" in reasons[0]
    finally:
        release.set()
        t.join(5)
        wd.stop()


def test_watchdog_request_watch_off():
    """request_stall_seconds 0: calls not looked at"""
    clock = FakeClock()
    tr = jw.JackCallTracker(clock)
    tr.calls[1] = ("jack_connect", -1000.0)

    def probe():
        clock.t += 1
        return clock.t, int(clock.t * RATE)

    wd = jw.JackWatchdog(probe, RATE, lambda r: None, stall_seconds=10, interval=0.001, clock=clock, calls=tr)
    assert all(wd.check() is None for _ in range(50))
