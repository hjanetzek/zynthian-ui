# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: JACK stall watchdog
#
# Restarts zynthian when its JACK clients stop running while the JACK server goes on,
# and bounds the shutdown when closing the JACK clients hangs
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""JACK stall watchdog and shutdown deadline (docs/desktop.md, "JACK stall watchdog").

Seen with jack2 1.9.22 as a NetJACK2 slave (2026-12-30): after the master's jackd restarted, the
slave went on with its cycles, but the clients zynthian had opened before never ran again ("client
= ZynMidiRouter was not finished, state = Triggered" every cycle), and every jack_client_close
blocked for good (remove all chains, the stop at RESTART_UI). Only SIGKILL ended zynthian; a new
zynthian against the same server ran fine.

- JackWatchdog: a thread that samples the mixbus' process cycles and JACK's frame time of
  the current cycle (ZynMixer.jack_progress: two values the library keeps, no server call). Cycles
  standing still for `stall_seconds` while the frame time went on (the server runs its cycles): a
  stall. Stopped server (frame time stands still too), suspended PipeWire graph: no stall.
- On a stall the state manager saves the last state (bounded) and leaves with RESTART_UI's exit
  code through os._exit, without closing a JACK client: the launcher starts zynthian again, the
  server drops the dead process' clients. Once per REPEAT_SECONDS: a second stall soon after only
  logs (no restart loop when the server itself is the cause).
- JackCallTracker: the time each thread spends in python-jack's calls that may wait for the server
  (install_jack_call_tracking wraps python-jack's C library: every client of the process). Seen on
  the Duet (2026-12-30, after the Pi master's reboot): the UI hung, the Autoconnect thread in
  jack_port_get_all_connections' usleep (jack2's WaitGraphChange: a period's sleep per graph query
  while a graph change is pending). A thread in JACK calls for most of `request_stall_seconds` (one
  that doesn't return, or calls that each wait) while the server runs its cycles: a stall too
  (RequestStallDetector), the same exit. A long autoconnect pass or snapshot load is none: its time
  goes to Python and to the autoconnect lock's waits, not into JACK.
- ShutdownDeadline: the stop of the state manager (its JACK clients) in a bounded time; past it,
  the stacks to the log and os._exit with the exit code asked for.
- exit_backstop: the end of the Qt event loop after the shutdown in a bounded time, also while the
  GUI thread holds the GIL in a Qt call that doesn't return (no Python thread runs then).
"""

import os
import sys
import time
import ctypes
import logging
import threading
import faulthandler

# Seconds without a process cycle of zynthian's clients while the server runs: a stall
# (ZYNTHIAN_JACK_STALL_SECONDS, 0 = no watchdog)
STALL_SECONDS = 10
# The window of the JACK call watch: a thread in JACK calls for 3/4 of it while the server runs its
# cycles is stuck (ZYNTHIAN_JACK_REQUEST_STALL_SECONDS, 0 = not watched). jack2 waits 2 s per
# notification a client doesn't answer: a connect with a few deaf clients takes seconds, not 15
REQUEST_STALL_SECONDS = 20
# Seconds the stop of the state manager may take at the exit (ZYNTHIAN_SHUTDOWN_TIMEOUT, 0 = no
# deadline); below the launcher's 30 s (ZYNTHIAN_STOP_TIMEOUT) after which it kills zynthian
SHUTDOWN_SECONDS = 25
# A stall within this many seconds after the last restart for one: logged, no restart
REPEAT_SECONDS = 300
# Seconds the last state's save may take before the restart
SAVE_SECONDS = 15
# RESTART_UI's exit code: the launcher starts zynthian again (desktop/zynthian_desktop.sh)
RESTART_EXIT_CODE = 102
# Seconds the Qt event loop may take to end after the shutdown (ZYNTHIAN_QUIT_TIMEOUT, 0 = no limit)
QUIT_SECONDS = 5

U32 = 1 << 32


def env_seconds(name, default):
    """A number of seconds from the environment variable name, else default"""
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except ValueError:
        logging.warning(f"{name}: not a number of seconds, using {default}")
        return default


def u32_delta(a, b):
    """b - a for uint32 counters that wrap"""
    return (b - a) % U32


class StallDetector:
    """The decision, without threads or clocks of its own (unit tests): sample() with the time and
    the client's (cycles, frame time); True once when a stall is found"""

    def __init__(self, stall_seconds, samplerate):
        self.stall_seconds = stall_seconds
        self.samplerate = samplerate
        self.cycles = None
        self.since = None       # time of the last cycle change
        self.frame0 = None      # frame time then
        self.fired = False

    def sample(self, now, cycles, frame_time):
        if self.cycles is None or cycles != self.cycles:
            self.cycles = cycles
            self.since = now
            self.frame0 = frame_time
            self.fired = False
            return False
        elapsed = now - self.since
        if self.fired or elapsed < self.stall_seconds:
            return False
        advanced = u32_delta(self.frame0, frame_time)
        # The server ran its cycles at least half of the time, and no more than its rate allows
        # (a new server starts its frame time anew: a jump, not cycles)
        if self.samplerate * elapsed / 2 <= advanced <= self.samplerate * (elapsed * 2 + 1):
            self.fired = True
            return True
        return False

    def stalled_seconds(self, now):
        return now - self.since if self.since is not None else 0.0


# python-jack's C functions that may wait for the server: requests over the client's socket, and
# the graph queries (WaitGraphChange: a period's sleep while a change is pending). Not the process
# callback's (buffers, MIDI events, frame times) nor the ringbuffers': no wrapper in real time
TRACKED_JACK_CALLS = frozenset({
    "jack_client_open", "jack_client_close", "jack_activate", "jack_deactivate",
    "jack_connect", "jack_disconnect", "jack_port_disconnect",
    "jack_port_register", "jack_port_unregister", "jack_port_rename",
    "jack_port_set_alias", "jack_port_unset_alias",
    "jack_get_ports", "jack_port_get_all_connections", "jack_port_get_connections",
    "jack_port_by_name", "jack_port_by_id",
    "jack_set_property", "jack_remove_property", "jack_remove_properties", "jack_remove_all_properties",
    "jack_set_buffer_size", "jack_set_freewheel", "jack_release_timebase",
    "jack_get_uuid_for_client_name", "jack_get_client_name_by_uuid",
})


class _Section:
    def __init__(self, tracker, name):
        self.tracker = tracker
        self.name = name
        self.key = None

    def __enter__(self):
        key = threading.get_ident()
        sections = self.tracker.sections
        if key not in sections:         # a section within a section: the outer one names it
            self.key = key
            sections[key] = self.name
        return self

    def __exit__(self, *exc):
        if self.key is not None:
            self.tracker.sections.pop(self.key, None)
        return False


class JackCallTracker:
    """The time each thread spends in JACK calls: the calls in progress (thread ident -> (name,
    start)) and the seconds of the finished ones (thread ident -> seconds). Sections only name what a
    thread does (an autoconnect pass) for the log. A call within a call: the outer one counts. Lock
    free (single dict operations, the GIL); the watchdog reads copies"""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.calls = {}
        self.totals = {}
        self.sections = {}

    def wrap(self, name, func):
        """func(*args) as a tracked call"""
        calls = self.calls
        totals = self.totals
        clock = self.clock
        get_ident = threading.get_ident

        def tracked(*args):
            key = get_ident()
            if key in calls:
                return func(*args)
            t0 = clock()
            calls[key] = (name, t0)
            try:
                return func(*args)
            finally:
                totals[key] = totals.get(key, 0.0) + clock() - t0
                calls.pop(key, None)

        tracked.__name__ = name
        return tracked

    def call(self, name, func, *args):
        """A tracked call of func(*args) for sites outside python-jack (a native library's call that
        talks to the server)"""
        return self.wrap(name, func)(*args)

    def section(self, name):
        """with tracker.section("MIDI autoconnect pass"): ... names the block's JACK calls in the log"""
        return _Section(self, name)

    def busy(self, now=None):
        """{thread ident: (seconds in JACK calls so far, the current call in progress or None, section
        or None)}"""
        now = self.clock() if now is None else now
        calls = self.calls.copy()
        totals = self.totals.copy()
        sections = self.sections.copy()
        res = {}
        for ident in set(calls) | set(totals):
            seconds = totals.get(ident, 0.0)
            call = calls.get(ident)
            if call is not None:
                seconds += now - call[1]
            res[ident] = (seconds, call[0] if call else None, sections.get(ident))
        return res


# The process' tracker: install_jack_call_tracking() feeds it, the state manager's watchdog reads it
JACK_CALLS = JackCallTracker()


class _TrackedLib:
    """Stands in for python-jack's cffi library: the names in `names` as tracked calls, the rest as
    they are (each looked up once, then an attribute of this object)"""

    def __init__(self, lib, tracker, names):
        self._lib = lib
        self._tracker = tracker
        self._names = names

    def __getattr__(self, name):
        value = getattr(self._lib, name)
        if name in self._names and callable(value):
            value = self._tracker.wrap(name, value)
        setattr(self, name, value)
        return value


def install_jack_call_tracking(jack_module, tracker=None, names=TRACKED_JACK_CALLS):
    """python-jack's calls into libjack (module `jack`, its `_lib`) tracked by tracker (JACK_CALLS):
    every jack.Client of the process, their ports included. True if installed (or already)"""
    tracker = tracker or JACK_CALLS
    lib = getattr(jack_module, "_lib", None) if jack_module else None
    if lib is None:
        logging.warning("JACK watchdog: python-jack without _lib, its calls aren't watched")
        return False
    if not isinstance(lib, _TrackedLib):
        jack_module._lib = _TrackedLib(lib, tracker, names)
    return True


class RequestStallDetector:
    """sample() with the time, JackCallTracker.busy() and the server's frame time (None: not known);
    the ident of a thread stuck in JACK, else None. Stuck: in JACK calls for BUSY_SHARE of the last
    stall_seconds or more (one call that doesn't return, or calls that each wait, back to back: a
    graph query sleeps a period while a graph change is pending, for good if the server never switches
    the graph) while the server ran its cycles at least half of that time (a stopped server, a NetJACK2
    slave waiting for its master: their requests wait too, a restart of zynthian wouldn't help). A
    long pass or snapshot load isn't: its time goes to Python, not into JACK"""

    BUSY_SHARE = 0.75

    def __init__(self, stall_seconds, samplerate):
        self.stall_seconds = stall_seconds
        self.samplerate = samplerate
        self.history = []           # (time, frame time, {ident: seconds in JACK})

    def sample(self, now, busy, frame_time=None):
        seconds = {ident: b[0] for ident, b in busy.items()}
        self.history.append((now, frame_time, seconds))
        # The newest sample at least stall_seconds old is the window's start; older ones go
        while len(self.history) > 1 and now - self.history[1][0] >= self.stall_seconds:
            self.history.pop(0)
        t0, f0, seconds0 = self.history[0]
        window = now - t0
        if window < self.stall_seconds:
            return None
        if frame_time is not None and f0 is not None and \
                u32_delta(f0, frame_time) < self.samplerate * window / 2:
            return None
        for ident, s in sorted(seconds.items(), key=lambda i: -i[1]):
            if s - seconds0.get(ident, 0.0) >= self.BUSY_SHARE * window:
                return ident
        return None


class JackWatchdog:
    """A thread: probe() -> (cycles, frame time) every interval s; on_stall(reason) once on a stall
    (cycles standing still, or with calls a JackCallTracker: a JACK call stuck), then the thread ends"""

    def __init__(self, probe, samplerate, on_stall, stall_seconds=STALL_SECONDS, interval=1.0,
                 clock=time.monotonic, calls=None, request_stall_seconds=0):
        self.probe = probe
        self.on_stall = on_stall
        self.interval = interval
        self.clock = clock
        self.detector = StallDetector(stall_seconds, samplerate) if stall_seconds else None
        self.calls = calls if request_stall_seconds else None
        self.request_detector = RequestStallDetector(request_stall_seconds, samplerate)
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name="JACK watchdog", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)
        self.thread = None

    def check(self):
        """One sample: the stall's description, else None"""
        try:
            cycles, frame_time = self.probe()
        except Exception as e:
            logging.warning(f"JACK watchdog: {e}")
            cycles = frame_time = None
        now = self.clock()
        if self.detector and cycles is not None and self.detector.sample(now, cycles, frame_time):
            return (f"zynthian's JACK clients haven't run for {self.detector.stalled_seconds(now):.0f} s "
                    "while the JACK server runs its cycles (a NetJACK2 master restart?)")
        if self.calls:
            busy = self.calls.busy(now)
            ident = self.request_detector.sample(now, busy, frame_time)
            if ident is not None:
                _, call, section = busy[ident]
                thread = next((t.name for t in threading.enumerate() if t.ident == ident), str(ident))
                where = ", ".join(x for x in (section, f"now in {call}" if call else None) if x)
                return (f"thread '{thread}' has spent most of the last {self.request_detector.stall_seconds:.0f} s "
                        f"in JACK calls ({where or 'between calls'}) while the JACK server runs its cycles "
                        "(a request without an answer, or graph queries waiting for a graph change that "
                        "doesn't come)")
        return None

    def run(self):
        while not self.stop_event.wait(self.interval):
            reason = self.check()
            if reason is None:
                continue
            if self.stop_event.is_set():
                return
            try:
                self.on_stall(reason)
            except Exception as e:
                logging.exception(f"JACK watchdog: {e}")
            return


def run_bounded(func, seconds, what):
    """func() in a daemon thread, waiting for it at most seconds; True if it ended in time"""
    t = threading.Thread(target=func, name=what, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        logging.error(f"{what}: not done after {seconds:.0f} s, going on without it")
        return False
    return True


def hard_exit(code):
    """Leave now with code: no interpreter shutdown, no atexit handlers (the native libraries' end()
    would close their JACK clients); the log flushed, the code for zynthian_qt_main.py's qmlpreview
    parent written as report_exit() does"""
    exit_file = os.environ.get("ZYNTHIAN_QT_EXIT_FILE")
    if exit_file:
        try:
            with open(exit_file, "w") as f:
                f.write(str(code))
        except OSError:
            pass
    logging.shutdown()
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except Exception:
            pass
    os._exit(code)


def repeat_marker_path():
    run_dir = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(run_dir, f"zynthian-jack-stall-{os.getuid()}")


def restarted_recently(path=None, now=None, repeat_seconds=REPEAT_SECONDS):
    """True if a stall restarted zynthian less than repeat_seconds ago (the marker's time, wall clock:
    it outlives the process); else writes the marker for now and returns False"""
    path = path or repeat_marker_path()
    now = time.time() if now is None else now
    try:
        with open(path) as f:
            last = float(f.read().strip())
        if 0 <= now - last < repeat_seconds:
            return True
    except (OSError, ValueError):
        pass
    try:
        with open(path, "w") as f:
            f.write(f"{now}\n")
    except OSError as e:
        logging.warning(f"JACK watchdog: can't write {path} ({e})")
    return False


class ShutdownDeadline:
    """with ShutdownDeadline(code): ... ends the process with code (hard_exit) if the block takes
    longer than seconds (default ZYNTHIAN_SHUTDOWN_TIMEOUT or SHUTDOWN_SECONDS; 0 = no deadline)"""

    def __init__(self, code, seconds=None, what="stopping zynthian", exit_func=hard_exit):
        self.code = code
        self.seconds = env_seconds("ZYNTHIAN_SHUTDOWN_TIMEOUT", SHUTDOWN_SECONDS) if seconds is None else seconds
        self.what = what
        self.exit_func = exit_func
        self.done = threading.Event()

    def __enter__(self):
        if self.seconds > 0:
            threading.Thread(target=self._watch, name="Shutdown deadline", daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.done.set()
        return False

    def _watch(self):
        if self.done.wait(self.seconds):
            return
        logging.error(f"{self.what}: not done after {self.seconds:.0f} s (a JACK client's close hangs?), "
                      f"leaving with exit code {self.code}; the threads:")
        try:
            faulthandler.dump_traceback(all_threads=True)
        except Exception:
            pass
        self.exit_func(self.code)


class _Sigval(ctypes.Union):
    _fields_ = [("sival_int", ctypes.c_int), ("sival_ptr", ctypes.c_void_p)]


class _Sigevent(ctypes.Structure):
    """struct sigevent for SIGEV_THREAD (glibc and musl), padded beyond its 64 bytes"""
    _fields_ = [("sigev_value", _Sigval), ("sigev_signo", ctypes.c_int), ("sigev_notify", ctypes.c_int),
                ("sigev_notify_function", ctypes.c_void_p), ("sigev_notify_attributes", ctypes.c_void_p),
                ("_pad", ctypes.c_byte * 64)]


class _Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]


class _Itimerspec(ctypes.Structure):
    _fields_ = [("it_interval", _Timespec), ("it_value", _Timespec)]


_SIGEV_THREAD = 2
_CLOCK_MONOTONIC = 1
_backstop_timers = []   # the timer_t of each armed timer (never deleted: the process ends)


def native_exit_after(seconds, code):
    """_exit(code) after seconds from a POSIX timer's own thread (timer_create with SIGEV_THREAD and
    libc's _exit as the notify function, code as its argument): no Python, no GIL; it fires even
    while the thread holding the GIL hangs in C++. Nothing is flushed."""
    libc = ctypes.CDLL(None, use_errno=True)
    sev = _Sigevent()
    sev.sigev_notify = _SIGEV_THREAD
    sev.sigev_value.sival_int = code
    sev.sigev_notify_function = ctypes.cast(libc._exit, ctypes.c_void_p).value
    timer = ctypes.c_void_p()
    if libc.timer_create(_CLOCK_MONOTONIC, ctypes.byref(sev), ctypes.byref(timer)) != 0:
        raise OSError(ctypes.get_errno(), "timer_create")
    spec = _Itimerspec()
    spec.it_value.tv_sec = int(seconds)
    spec.it_value.tv_nsec = int((seconds - int(seconds)) * 1e9)
    if libc.timer_settime(timer, 0, ctypes.byref(spec), None) != 0:
        raise OSError(ctypes.get_errno(), "timer_settime")
    _backstop_timers.append(timer)


def exit_backstop(code, seconds=None, what="ending the Qt event loop"):
    """Arm a deadline for the rest of the exit (the state saved, the engines stopped): if the
    process is still there after seconds (default ZYNTHIAN_QUIT_TIMEOUT or QUIT_SECONDS; 0 = none),
    every thread's stack to stderr, then exit with code. Both from outside Python (faulthandler's
    watchdog thread, a POSIX timer: native_exit_after), so they work while the GUI thread holds the
    GIL in a Qt call that doesn't return: QGuiApplication.quit() waiting for the render thread,
    which waits for the GIL for a Python slot (2027-01-02, RESTART_UI with a norns chain). The code
    for zynthian_qt_main.py's qmlpreview parent is written now, as hard_exit does."""
    seconds = env_seconds("ZYNTHIAN_QUIT_TIMEOUT", QUIT_SECONDS) if seconds is None else seconds
    if seconds <= 0:
        return False
    exit_file = os.environ.get("ZYNTHIAN_QT_EXIT_FILE")
    if exit_file:
        try:
            with open(exit_file, "w") as f:
                f.write(str(code))
        except OSError:
            pass
    logging.info(f"{what}: leaving with exit code {code} if not done within {seconds:.0f} s")
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except Exception:
            pass
    faulthandler.dump_traceback_later(seconds, exit=False)
    try:
        native_exit_after(seconds + 0.5, code)
    except (OSError, AttributeError) as e:
        # Without timer_create: a Python thread, which only runs while the GIL is free
        logging.warning(f"{what}: no native exit timer ({e}), a Python one")
        timer = threading.Timer(seconds + 0.5, hard_exit, (code,))
        timer.daemon = True
        timer.start()
    return True
