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
- ShutdownDeadline: the stop of the state manager (its JACK clients) in a bounded time; past it,
  the stacks to the log and os._exit with the exit code asked for.
"""

import os
import sys
import time
import logging
import threading
import faulthandler

# Seconds without a process cycle of zynthian's clients while the server runs: a stall
# (ZYNTHIAN_JACK_STALL_SECONDS, 0 = no watchdog)
STALL_SECONDS = 10
# Seconds the stop of the state manager may take at the exit (ZYNTHIAN_SHUTDOWN_TIMEOUT, 0 = no
# deadline); below the launcher's 30 s (ZYNTHIAN_STOP_TIMEOUT) after which it kills zynthian
SHUTDOWN_SECONDS = 25
# A stall within this many seconds after the last restart for one: logged, no restart
REPEAT_SECONDS = 300
# Seconds the last state's save may take before the restart
SAVE_SECONDS = 15
# RESTART_UI's exit code: the launcher starts zynthian again (desktop/zynthian_desktop.sh)
RESTART_EXIT_CODE = 102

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


class JackWatchdog:
    """A thread: probe() -> (cycles, frame time) every interval s; on_stall(seconds) once on a stall,
    then the thread ends"""

    def __init__(self, probe, samplerate, on_stall, stall_seconds=STALL_SECONDS, interval=1.0,
                 clock=time.monotonic):
        self.probe = probe
        self.on_stall = on_stall
        self.interval = interval
        self.clock = clock
        self.detector = StallDetector(stall_seconds, samplerate)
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

    def run(self):
        while not self.stop_event.wait(self.interval):
            try:
                cycles, frame_time = self.probe()
            except Exception as e:
                logging.warning(f"JACK watchdog: {e}")
                continue
            now = self.clock()
            if self.detector.sample(now, cycles, frame_time):
                if self.stop_event.is_set():
                    return
                try:
                    self.on_stall(self.detector.stalled_seconds(now))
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
