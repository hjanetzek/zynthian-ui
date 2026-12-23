#!/usr/bin/python3
# ******************************************************************************
# ZYNTHIAN PROJECT: JACK test environment
#
# Helpers for integration tests running against a private JACK server that uses
# the dummy backend, so no audio hardware is needed. Process cycles are run in
# freewheel mode, as fast as possible, so tests are fast and deterministic: time
# is measured in frames, not wall clock.
#
# Copyright (C) 2026 Fernando Moyano <jofemodo@zynthian.org>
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
import glob
import shutil
import time
import struct
import threading
import subprocess
import tempfile
import importlib.util
from contextlib import contextmanager
from pathlib import Path
from collections import deque

import jack
import numpy as np


def _load_jack_process():
    """zyngine/zynthian_jack_process.py, loaded by path: importing the zyngine package loads all engines (and
    zynconf, which wants /zynthian), not wanted in the child processes of the native tests."""
    path = Path(__file__).resolve().parents[1] / "zyngine" / "zynthian_jack_process.py"
    spec = importlib.util.spec_from_file_location("_jacktest_zynthian_jack_process", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


zynthian_jack_process = _load_jack_process().zynthian_jack_process


JACK_SHM_DIR = "/dev/shm"
JACK_SHM_REGISTRY = f"{JACK_SHM_DIR}/jack-shm-registry"


def reclaim_dead_test_servers(prefix="zyntest", registry=JACK_SHM_REGISTRY, shm_dir=JACK_SHM_DIR):
    """Free the JACK registry entries of test servers that died without unregistering.

    JACK2 has room for 8 servers in its shared memory registry. A server killed before it can
    unregister (SIGKILL, killed test run...) leaves its entry, and jackd only reclaims a dead
    entry when a server with the same name starts. Test servers have unique names, so leaked
    entries pile up until jackd refuses to start: "Too many servers already active".

    Each server entry is the server's pid (native int) followed by its name, "jack-<uid>:<name>:".
    Only entries of this user's servers named <prefix>... whose process is dead are cleared
    (as jackd does when reclaiming), and their leftover semaphores are removed. Leftover shared
    memory segments of dead servers are released by jackd itself when the next server starts.

    Returns the list of reclaimed server names.
    """
    uid = os.getuid()
    try:
        fd = os.open(registry, os.O_RDWR)
    except OSError:
        return []
    reclaimed = []
    try:
        data = os.pread(fd, os.fstat(fd).st_size, 0)
        pattern = re.compile(rb"jack-%d:(%s[^\x00:/]*):\x00" % (uid, re.escape(prefix.encode())))
        for m in pattern.finditer(data):
            offset = m.start()
            if offset < 4:
                continue
            pid = struct.unpack_from("=i", data, offset - 4)[0]
            if pid <= 0:
                continue
            try:
                os.kill(pid, 0)
                continue  # Alive (or another user's process) => keep it
            except ProcessLookupError:
                pass
            except PermissionError:
                continue
            name = m.group(1).decode()
            os.pwrite(fd, b"\0" * 4, offset - 4)
            os.pwrite(fd, b"\0" * (m.end() - offset), offset)
            for sem in glob.glob(f"{shm_dir}/jack_sem.{uid}_{glob.escape(name)}_*"):
                try:
                    os.remove(sem)
                except OSError:
                    pass
            reclaimed.append(name)
    finally:
        os.close(fd)
    return reclaimed


def remove_stale_metadata_db(shm_dir=JACK_SHM_DIR):
    """Remove JACK2's metadata database environment (<shm_dir>/jack_db-<uid>) when no living process uses it.

    Every JACK2 process (jackd and each libjack client, even one that finds no server) opens this Berkeley DB
    environment. A process killed while it creates the environment leaves it half built, and every later
    jackd fails to start ("BDB1546 unable to join the environment", "Cannot open metadata DB ... File exists")
    or blocks on its lock. The users of the environment map its region files (__db.*), so a directory that
    no process of this user maps is left over and is removed: jackd creates it again.

    Returns True if it was removed.
    """
    path = f"{shm_dir}/jack_db-{os.getuid()}"
    if not os.path.isdir(path):
        return False
    for maps in glob.glob("/proc/[0-9]*/maps"):
        try:
            with open(maps) as f:
                if path + "/" in f.read():
                    return False
        except OSError:
            continue  # Ended meanwhile, or another user's process
    shutil.rmtree(path, ignore_errors=True)
    return True


def _terminate_with_parent():
    """In the jackd child (Linux): ask the kernel to send SIGTERM when the parent process dies."""
    import ctypes
    import signal
    PR_SET_PDEATHSIG = 1
    ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGTERM)


class JackTestServer:
    """Private jackd instance using the dummy backend

    JACK_DEFAULT_SERVER is set to the server name, so libraries that open the
    default server (e.g. zynseq) connect to this one.
    """

    def __init__(self, name="zyntest", rate=48000, period=256, die_with_parent=False):
        self.name = name
        self.die_with_parent = die_with_parent
        self.rate = rate
        self.period = period
        self.proc = None
        self.log = None

    def output(self, limit=4000):
        """The last output of jackd (at most limit characters)"""
        if not self.log:
            return ""
        self.log.flush()
        self.log.seek(0)
        return self.log.read().decode(errors="replace")[-limit:]

    def start(self, timeout=10):
        if self.proc:
            return
        reclaim_dead_test_servers()
        remove_stale_metadata_db()
        # jackd's output, for the error when it doesn't start
        self.log = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(["jackd", "--no-realtime", "-n", self.name, "-d", "dummy",
                                      "-r", str(self.rate), "-p", str(self.period)],
                                     stdout=self.log, stderr=subprocess.STDOUT,
                                     preexec_fn=_terminate_with_parent if self.die_with_parent else None)
        os.environ["JACK_DEFAULT_SERVER"] = self.name
        # Wait for server, silencing libjack errors while it is starting
        jack.set_error_function(lambda msg: None)
        try:
            tend = time.monotonic() + timeout
            while True:
                try:
                    jack.Client("zyntest_probe", servername=self.name, no_start_server=True).close()
                    return
                except jack.JackError:
                    if self.proc.poll() is not None or time.monotonic() > tend:
                        self.stop()
                        raise RuntimeError(f"Can't start jackd server '{self.name}':\n{self.output()}")
                    time.sleep(0.05)
        finally:
            jack.set_error_function()

    def stop(self):
        if self.proc:
            # Clients still open (e.g. libraries without close function) report errors when server stops
            jack.set_error_function(lambda msg: None)
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None

    def seconds(self, secs):
        """Convert seconds to frames"""
        return int(round(secs * self.rate))

    def client_env(self, **extra):
        """A minimal environment for a child process that is a client of this server

        JACK_DEFAULT_SERVER and a plain PATH, plus LD_LIBRARY_PATH when it is set: where the jackd's
        libjack isn't the system's (Arch's test VM: jack2 in /opt/jack beside pipewire-jack, found through
        /opt/jack/env.sh) a child without it would load the other libjack and not reach this server.
        """
        env = {"JACK_DEFAULT_SERVER": self.name, "PATH": "/usr/bin:/bin"}
        if os.environ.get("LD_LIBRARY_PATH"):
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        env.update(extra)
        return env


class TestClient:
    """JACK client calling process(frame, nframes) on each cycle

    frame is the frame time (since server start) of the first frame in the cycle.
    """

    def __init__(self, server, name):
        self.server = server
        self.client = jack.Client(name, servername=server.name, no_start_server=True)
        self.frame_time = 0  # Frame time of the last processed cycle
        self.discontinuities = 0  # Quantity of frame time jumps, e.g. cycles lost by xruns
        self._next_frame = None
        self._stall = 0
        self._process_cb = zynthian_jack_process(self.client, self._process)

    def _process(self, nframes):
        self.frame_time = self.client.last_frame_time
        if self._next_frame is not None and self.frame_time != self._next_frame:
            self.discontinuities += 1
        self._next_frame = self.frame_time + nframes
        self.process(self.frame_time, nframes)
        if self._stall:
            time.sleep(self._stall)
            self._stall = 0

    def stall(self, secs):
        """Block the next process cycle for some time, to cause an xrun (only when not in freewheel mode)"""
        self._stall = secs

    def process(self, frame, nframes):
        pass

    def activate(self):
        self._process_cb.activate()

    def close(self, timeout=2.0):
        """Deactivate and close the client, its process thread ended first (zyngine/zynthian_jack_process.py:
        jack2 cancels the thread of a Python process callback, the test process hung or segfaulted). A thread
        that doesn't end within timeout leaves the client open (logged)."""
        self._process_cb.close(timeout)


class FreewheelRunner(TestClient):
    """Run process cycles in freewheel mode, for a quantity of frames or until a frame time

    On an xrun (e.g. a late cycle while the server switches in or out of freewheel, on a slow machine) JACK2
    advances the frame time by the periods it missed, which were never processed. So:
    - run(nframes) counts the frames actually processed: the clients process at least nframes of audio.
    - run_until(frame) ends at a frame time, for scenarios laid out in frame time (events scheduled at
      absolute frames), where a frame time jump is part of what is tested (e.g. a deliberate xrun).
    """

    def __init__(self, server, name="zyntest_runner"):
        super().__init__(server, name)
        self._lock = threading.Lock()
        self._remaining = None  # Frames still to process (run)
        self._until = None  # Frame time to reach (run_until)
        self._held = False  # freewheeling(): run() leaves freewheel mode on
        self.done = threading.Event()

    def process(self, frame, nframes):
        # Locked: an exception in a process callback would stop this client for good
        with self._lock:
            if self._remaining is not None:
                self._remaining -= nframes
                if self._remaining <= 0:
                    self.done.set()
            if self._until is not None and frame + nframes >= self._until:
                self.done.set()

    def run(self, nframes, timeout=60):
        """Process (at least) nframes"""
        self._run(timeout, f"{nframes} frames", remaining=nframes)

    def run_until(self, frame, timeout=60):
        """Process until the cycle that reaches frame time 'frame'"""
        self._run(timeout, f"until frame {frame}", until=frame)

    def _run(self, timeout, what, remaining=None, until=None):
        with self._lock:
            self.done.clear()
            self._remaining, self._until = remaining, until
        if not self._held:
            self.client.set_freewheel(True)
        try:
            if not self.done.wait(timeout):
                raise TimeoutError(f"Freewheel run of {what} timed out")
        finally:
            if not self._held:
                self.client.set_freewheel(False)
            with self._lock:
                self._remaining = self._until = None

    @contextmanager
    def freewheeling(self):
        """Freewheel mode for a block, one cycle run first (run() inside it leaves it on): the calls made in it
        meet cycles without a deadline. Outside freewheel the dummy driver runs in real time: a call that blocks
        a client's process callback (a library's lock held for milliseconds) makes that cycle late, and its
        output can be lost with the xrun (or a downstream client read it twice)."""
        self.client.set_freewheel(True)
        self._held = True
        try:
            self.run(256)
            yield
        finally:
            self._held = False
            self.client.set_freewheel(False)

    def run_seconds(self, secs, timeout=60):
        self.run(self.server.seconds(secs), timeout)


class MidiSource(TestClient):
    """Send scheduled MIDI events at exact frame times

    Events are (frame, bytes) tuples, using absolute frame times. Events scheduled
    in the past are sent at the start of the cycle and counted in 'late'.
    """

    def __init__(self, server, name="zyntest_midi_src"):
        super().__init__(server, name)
        self.port = self.client.midi_outports.register("out")
        self.lock = threading.Lock()
        self.events = deque()
        self.late = 0

    def schedule(self, events):
        with self.lock:
            # Stable sort keeps order of events with the same frame time
            self.events = deque(sorted(list(self.events) + list(events), key=lambda ev: ev[0]))

    def clear(self):
        with self.lock:
            self.events.clear()
            self.late = 0

    def process(self, frame, nframes):
        self.port.clear_buffer()
        end = frame + nframes
        with self.lock:
            while self.events and self.events[0][0] < end:
                f, data = self.events.popleft()
                if f < frame:
                    self.late += 1
                    f = frame
                self.port.write_midi_event(f - frame, data)


class Recorder(TestClient):
    """Record MIDI events and audio clicks, and call per-cycle hooks

    midi[port] is a list of (frame, bytes) of received MIDI events.
    clicks[port] is a list of (frame, length) of audio "clicks": non-silent sample
    runs, e.g. metronome beats.
    Hooks are called on each cycle as hook(frame, nframes), e.g. to sample the
    state of the library under test, after it has processed the cycle (the hooks
    run after the library if the recorder is connected to its outputs).
    """

    def __init__(self, server, name="zyntest_recorder", midi_ports=(), audio_ports=()):
        super().__init__(server, name)
        self.midi_ports = {name: self.client.midi_inports.register(name) for name in midi_ports}
        self.audio_ports = {name: self.client.inports.register(name) for name in audio_ports}
        self.hooks = []
        self.lock = threading.Lock()
        self.clear()

    def clear(self):
        with self.lock:
            self.midi = {name: [] for name in self.midi_ports}
            self.clicks = {name: [] for name in self.audio_ports}
            self._click_start = {name: None for name in self.audio_ports}
            self._sound_prev = {name: False for name in self.audio_ports}

    def process(self, frame, nframes):
        with self.lock:
            for name, port in self.midi_ports.items():
                for offset, data in port.incoming_midi_events():
                    self.midi[name].append((frame + offset, bytes(data)))
            for name, port in self.audio_ports.items():
                sound = np.frombuffer(port.get_buffer(), dtype=np.float32) != 0
                prev = np.concatenate(([self._sound_prev[name]], sound[:-1]))
                for i in np.flatnonzero(sound != prev):
                    if sound[i]:
                        self._click_start[name] = frame + i
                    elif self._click_start[name] is not None:
                        start = self._click_start[name]
                        self.clicks[name].append((start, frame + i - start))
                        self._click_start[name] = None
                self._sound_prev[name] = bool(sound[-1])
            for hook in self.hooks:
                hook(frame, nframes)
