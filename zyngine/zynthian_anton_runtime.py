# ******************************************************************************
# ZYNTHIAN PROJECT: The Anton runtime (zynthian_anton_runtime)
#
# Anton's libanton.so, the Electra One firmware running inside zynthian's process, for
# the Anton engine (zynthian_engine_anton, docs/anton-engine.md "Backends"). One
# runtime per process, created on the first Anton processor and kept until zynthian exits;
# each processor's preset is a source in a slot of it, with its own JACK client. (The standalone
# emulator, anton-ctrl's build/anton, stays for debugging outside zynthian.)
#
# Threads (anton-ctrl include/anton.h, docs/zynthian-inprocess-plan.md §11):
# - one worker runs everything that waits: anton_create, the loads, unloads, state
#   restores and saves (they may not overlap: one worker serialises them), the page views of a
#   regeneration;
# - the poller reads the rings (values, view, lanes; the log less often) and hands them to the
#   engines by slot;
# - any other thread (the UI, the modulation scheduler) only queues: anton_set_value, anton_widget_watch,
#   anton_touch_control, anton_pot_control with timeout 0. The poller also reads the widget frames
#   (anton_widget_frame, one thread only) on ANTON_VIEW_FRAME_READY.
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

import os
import re
import atexit
import logging
from threading import Thread, Lock, Event, current_thread
from concurrent.futures import ThreadPoolExecutor

from zynconf import zynthian_paths
from zynlibs.anton import anton

# ------------------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------------------

CREATE_TIMEOUT_MS = 30000   # anton_create's wait for the firmware's boot
POLL_PERIOD = 0.01          # Seconds between ring reads (lanes come at up to 200/s, kept latest)
LOG_EVERY = 10              # The log ring every LOG_EVERY polls (0.1 s)
LANE_RATE = 200             # Lane samples per second and lane, at most
WIDGET_OP_CAP = 4096        # Drawing calls a widget frame may have before it comes as one 1x bitmap (API 3)
WIDGET_RATE = 30            # Re-recordings of a watched widget per second, at most (API 3)
VIEW_FRAME_READY = 6        # ANTON_VIEW_FRAME_READY: arg the control whose widget frame is ready
MAX_SOURCES = 16            # The firmware's presets in memory
SLOTS = 72

MSG_UNAVAILABLE = "Anton engine unavailable: {}"
MSG_DEAD = "Anton runtime stopped, restart the UI"   # one runtime per process: a snapshot can't bring it back
# A preset's Lua running longer than this in one main-loop pass gets a Lua error (the library's
# watchdog, API 7: the other sources go on; logged as a warning, counted in anton_stats luaWatchdog)
LUA_WATCHDOG_MS = 250

# The log lines' severities: the wrapper's LOG_SEVERITY as it is. The library sorts its lines
# (electra-one fd44042): errors and warnings only when they are (a refused preset: error,
# ignored SysEx: warning), routine output, Lua's print and trace at debug; it no longer produces
# ANTON_LOG_INFO / ANTON_LOG_HOST, so zynthian's INFO stays quiet (the engine logs a load's result itself)


LIB_NAMES = ("libanton.so.1", "libanton.so")    # the soname first


class AntonUnavailable(RuntimeError):
    """The library can't be used (not found, API mismatch, anton_create failed, stopped)"""


def library_path():
    """libanton.so.1: $ZYNTHIAN_ANTON_LIB, else ZYNTHIAN_LIB_DIR's (/usr/lib/zynthian; also
    libanton.so), else zynlibs/anton/build's, else the system's (the dynamic linker's search:
    /usr/lib, where the anton-ctrl package puts it)"""
    path = os.environ.get("ZYNTHIAN_ANTON_LIB")
    if path:
        return path
    build_dir = os.path.join(zynthian_paths.ui_dir, "zynlibs", "anton", "build")
    for name in LIB_NAMES:
        path = zynthian_paths.native_lib(name, build_dir)
        if os.path.isfile(path):
            return path
    return LIB_NAMES[0]


def library_found():
    """Whether library_path() names a library that exists (for the engine list in desktop mode)"""
    path = library_path()
    if os.path.isabs(path) or os.sep in path:
        return os.path.isfile(path)
    for directory in ("/usr/lib", "/usr/local/lib", "/usr/lib64", "/usr/lib/x86_64-linux-gnu",
                      "/usr/lib/aarch64-linux-gnu", "/usr/lib/arm-linux-gnueabihf"):
        if os.path.isfile(os.path.join(directory, path)):
            return True
    import ctypes.util
    return ctypes.util.find_library("anton") is not None


def load_wrapper(path):
    """The ctypes wrapper on the library (tests replace this). Raises when it can't be loaded or
    speaks another API version."""
    return anton.anton(path)


def notify(message):
    """A message in the UI (queued: any thread)"""
    try:
        from zyngine.zynthian_signal_manager import zynsigman
        zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_MESSAGE, message=message)
    except Exception as e:
        logging.debug(f"Can't show '{message}' => {e}")


def is_dead(error):
    return getattr(error, "code", None) == -9    # ANTON_EDEAD


# ------------------------------------------------------------------------------
# The runtime
# ------------------------------------------------------------------------------

class AntonRuntime:
    """The one runtime of the process: its worker, its poller, the engines by slot"""

    def __init__(self, ze, worker):
        self.ze = ze                    # the anton wrapper, its runtime created
        self.worker = worker            # ThreadPoolExecutor(1): loads, unloads, states, regenerations
        self.lock = Lock()
        self.engines = {}               # slot => engine
        self.dead = False
        self.exit_flag = False
        self.stop_event = Event()       # wakes the poller at once when it should end (stop_poller)
        self.lanes_overflow_logged = False
        self.stats = {"polls": 0, "values": 0, "views": 0, "lanes": 0, "logs": 0, "resyncs": 0, "frames": 0}
        self.poller = Thread(target=self._poll_thread, name="anton poller", daemon=True)
        self.poller.start()

    # --- slots ---

    def attach(self, engine, preferred=None):
        """A slot for engine (preferred if it is free), or None when MAX_SOURCES run already"""
        with self.lock:
            if len(self.engines) >= MAX_SOURCES:
                return None
            if preferred is not None and 0 <= preferred < SLOTS and preferred not in self.engines:
                slot = preferred
            else:
                slot = next(s for s in range(SLOTS) if s not in self.engines)
            self.engines[slot] = engine
            return slot

    def detach(self, slot):
        with self.lock:
            self.engines.pop(slot, None)

    # --- calls ---

    def _guard(self, fn):
        if self.dead:
            raise AntonUnavailable(MSG_DEAD)
        try:
            return fn(self.ze)
        except Exception as e:
            if is_dead(e):
                self.on_dead(e)
                raise AntonUnavailable(MSG_DEAD) from e
            raise

    def run(self, fn, timeout=None):
        """fn(ze) on the worker, waited for: its result, or its exception"""
        if on_worker():
            return self._guard(fn)
        return self.worker.submit(self._guard, fn).result(timeout)

    def submit(self, fn):
        """fn(ze) on the worker, not waited for (a failure is logged)"""
        def task():
            try:
                return self._guard(fn)
            except Exception as e:
                logging.warning(f"Anton runtime: {getattr(fn, '__name__', 'task')} failed => {e}")
        return self.worker.submit(task)

    def now(self, fn):
        """fn(ze) on this thread: for the calls that only queue (timeout 0) or read"""
        return self._guard(fn)

    # --- the end ---

    def on_dead(self, error=None):
        """ANTON_EDEAD: the firmware asked for a reset. The library is gone for this session: no
        recreate (one runtime per process); the engines drop their lanes, the user is told once."""
        with self.lock:
            if self.dead:
                return
            self.dead = True
            engines = list(self.engines.values())
        self.stop_event.set()           # the poller ends (it reads nothing from a dead library)
        logging.error(f"Anton runtime stopped (ANTON_EDEAD{': ' + str(error) if error else ''}): "
                      f"its {len(engines)} sources are silent until zynthian restarts")
        notify(MSG_DEAD)
        for engine in engines:
            try:
                engine.on_runtime_dead()
            except Exception as e:
                logging.warning(f"Anton runtime: {engine.jackname} after the stop => {e}")

    def destroy(self):
        """anton_destroy (at exit): the sources' JACK clients and the firmware thread end (also after
        ANTON_EDEAD: a dead runtime's JACK clients close then)"""
        self.stop_poller()
        if self.poller.is_alive() and self.poller is not current_thread():
            self.poller.join(timeout=1.0)
        try:
            self.ze.destroy()
        except Exception as e:
            logging.debug(f"Anton runtime: destroy => {e}")

    # --- the rings ---

    def poll(self, read_log=True):
        """One pass over the rings (the poller's; tests call it). After a firmware reset the
        values, view and lanes rings hand out what is left, then raise ANTON_EDEAD; the log is read
        first then, so its last lines (the cause) come before the notice."""
        ze = self.ze
        self.stats["polls"] += 1
        dead = None
        if not ze.alive():
            self.forward_log()
            read_log = False

        def read(ring):
            # a dead runtime's ring: what is left, then ANTON_EDEAD (raised after the others' events)
            nonlocal dead
            try:
                return ring()
            except Exception as e:
                if not is_dead(e):
                    raise
                dead = e
                return [], False

        values, values_overflow = read(ze.read_values)
        views, views_overflow = read(ze.read_view)
        lanes, lanes_overflow = read(ze.read_lanes)
        if read_log:
            self.forward_log()
        with self.lock:
            engines = dict(self.engines)
        for event in values:
            engine = engines.get(event[0])
            if engine is not None:
                self.stats["values"] += 1
                engine.on_lib_value(event)
        frames = []         # (slot, control) of the FRAME_READYs, each once
        for slot, kind, page, arg in views:
            engine = engines.get(slot)
            if engine is None:
                continue
            if kind == VIEW_FRAME_READY:
                if (slot, arg) not in frames:
                    frames.append((slot, arg))
                continue
            self.stats["views"] += 1
            engine.on_lib_view(kind, page, arg)
        for slot, control in frames:
            # One read per widget and tick (anton_widget_frame from this thread only); the bytes are
            # a copy, handed to the engine (which hands them to the UI thread)
            try:
                data, generation = ze.widget_frame(slot, control)
            except Exception as e:
                if is_dead(e):
                    raise
                logging.debug(f"Anton runtime: widget frame {slot}/{control} => {e}")
                continue
            if data:
                self.stats["frames"] += 1
                engines[slot].on_lib_frame(control, data, generation)
        for slot, name, value, seq in lanes:
            engine = engines.get(slot)
            if engine is not None:
                self.stats["lanes"] += 1
                engine.on_lib_lane(name, value)
        if values_overflow or views_overflow:
            # Events were lost: the page views say what is true now
            logging.warning("Anton runtime: the event rings overflowed, re-reading the page views")
            self.stats["resyncs"] += 1
            for engine in engines.values():
                engine.request_resync()
        if lanes_overflow and not self.lanes_overflow_logged:
            self.lanes_overflow_logged = True
            logging.warning("Anton runtime: more than 64 lanes, some are not offered")
        if dead is not None:
            raise dead

    def forward_log(self):
        lines, overflow = self.ze.read_log()
        if overflow:
            logging.debug("Anton runtime: log lines were lost")
        for level, time_ms, text in lines:
            self.stats["logs"] += 1
            logging.log(anton.LOG_SEVERITY.get(level, logging.DEBUG), f"Anton: {text}")

    def stop_poller(self):
        """The poller ends now, not after its wait (POLL_PERIOD): destroy, the tests' reset"""
        self.exit_flag = True
        self.stop_event.set()

    def _poll_thread(self):
        n = 0
        stop = self.stop_event
        while not self.exit_flag and not self.dead:
            n += 1
            try:
                self.poll(read_log=n % LOG_EVERY == 0)
            except Exception as e:
                if is_dead(e):
                    self.on_dead(e)
                    break
                logging.exception(f"Anton runtime: ring read failed => {e}")
                stop.wait(1.0)
            stop.wait(POLL_PERIOD)


# ------------------------------------------------------------------------------
# The process's runtime, created once
# ------------------------------------------------------------------------------

_lock = Lock()
_runtime = None
_failure = None         # Why the library can't be used (said once)
_worker = None


WORKER_NAME = "anton worker"


def on_worker():
    return current_thread().name.startswith(WORKER_NAME)


def _get_worker():
    global _worker
    if _worker is None:
        _worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix=WORKER_NAME)
    return _worker


def instance_dir():
    return os.path.join(zynthian_paths.my_data_dir, "anton", "runtime")


def _create():
    """On the worker: load the library, check its API, create the runtime"""
    path = library_path()
    ze = load_wrapper(path)
    directory = instance_dir()
    os.makedirs(directory, exist_ok=True)
    logging.info(f"Anton runtime: {path} ({ze.version()}), instance {directory}")
    ze.create(directory, transport=1, lane_rate=LANE_RATE, clock_port=3,   # JACK transport, MIDI IO 1
              timeout_ms=CREATE_TIMEOUT_MS, widget_op_cap=WIDGET_OP_CAP,
              widget_rate=WIDGET_RATE,
              paint_purity=anton.ANTON_PAINT_PURITY_WARN,   # side effects in Lua paint code: log (API 5)
              lua_watchdog_ms=LUA_WATCHDOG_MS)                # a preset's runaway Lua: cut (API 7)
    return ze


def get_runtime():
    """The runtime, created on the first call (on the worker, waited for). Raises
    AntonUnavailable with the reason when the library can't be used; the first failure is
    logged and shown in the UI once."""
    global _runtime, _failure
    with _lock:
        if _runtime is not None:
            if _runtime.dead:
                raise AntonUnavailable(MSG_DEAD)
            return _runtime
        if _failure is not None:
            raise AntonUnavailable(MSG_UNAVAILABLE.format(_failure))
        worker = _get_worker()
        try:
            ze = _create() if on_worker() else worker.submit(_create).result()
        except Exception as e:
            _failure = re.sub(r"\s+", " ", str(e)).strip() or type(e).__name__
            message = MSG_UNAVAILABLE.format(_failure)
            logging.error(message)
            notify(message)
            raise AntonUnavailable(message) from e
        _runtime = AntonRuntime(ze, worker)
        atexit.register(shutdown)
        return _runtime


def current_runtime():
    """The runtime if one was created (no creation)"""
    return _runtime


def shutdown():
    """anton_destroy at zynthian's exit (a dead runtime too: its JACK clients close, API 4)"""
    global _runtime
    with _lock:
        runtime, _runtime = _runtime, None
    if runtime is not None:
        runtime.destroy()


def _reset_for_tests():
    global _runtime, _failure, _worker
    with _lock:
        if _runtime is not None:
            _runtime.stop_poller()
        _runtime = None
        _failure = None
        if _worker is not None:
            _worker.shutdown(wait=False)
        _worker = None
