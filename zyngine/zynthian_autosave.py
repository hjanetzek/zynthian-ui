# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Autosave
#
# Autosave of the running state and the recovery of an unsaved session after an
# unclean exit (crash, kill, power loss)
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

"""Autosave and recovery (docs/desktop.md, "Last state, autosave and recovery").

Files in the snapshot directory:
  autosave.zss           the running session's state, written every `interval` seconds while it
                         differs from the last saved or loaded snapshot; removed on every snapshot
                         save (the state is in a file then) and on a clean exit
  recovery-autosave.zss  the autosave of a session that ended uncleanly: moved there at the next
                         start, offered once ("Recover unsaved session?"), kept until the next one
  .running               the marker of a running session: written at the start, removed at the end
                         of a clean exit; found at a start => the previous session ended uncleanly
"""

import os
import logging
import hashlib
from datetime import datetime
from json import JSONEncoder
from os.path import basename, isfile, join
from threading import Event, Thread
from time import monotonic

AUTOSAVE_FNAME = "autosave.zss"
RECOVERY_FNAME = "recovery-autosave.zss"
MARKER_FNAME = ".running"

# Seconds after a snapshot save or load before the state is taken as the new baseline (the engines
# settle first) and between the tries while zynthian is busy
BASELINE_DELAY = 3
BUSY_RETRY = 2


class zynthian_autosave:

    def __init__(self, state_manager, interval=90):
        """state_manager: the zynthian_state_manager; interval: seconds between autosaves, 0 = off"""
        self.sm = state_manager
        self.interval = interval
        self.autosave_fpath = join(state_manager.snapshot_dir, AUTOSAVE_FNAME)
        self.recovery_fpath = join(state_manager.snapshot_dir, RECOVERY_FNAME)
        self.marker_fpath = join(state_manager.snapshot_dir, MARKER_FNAME)
        self.last_hash = None       # hash of the last state written or taken as the baseline
        self.baseline_pending = True  # the next tick takes the state as the baseline, writes nothing
        self.due = None             # monotonic() of the next tick
        self.thread = None
        self.stop_event = Event()
        self.writes = 0
        self.last_cost = None       # seconds the last tick's get_state + encoding took

    # --------------------------------------------------------------------------
    # Session start and end
    # --------------------------------------------------------------------------

    def begin_session(self):
        """At the start, before a snapshot is loaded: mark the session as running. After an unclean
        end of the previous session with an autosave, the autosave becomes recovery-autosave.zss
        (the new session's autosaves don't overwrite it).
        Returns : the recovery file's path to offer, or None"""
        unclean = isfile(self.marker_fpath)
        offer = None
        if unclean and isfile(self.autosave_fpath):
            try:
                os.replace(self.autosave_fpath, self.recovery_fpath)
                offer = self.recovery_fpath
                logging.info(f"recovery: the last session ended uncleanly; its autosave kept as {self.recovery_fpath}")
            except OSError as e:
                logging.error(f"recovery: can't keep the autosave as {self.recovery_fpath} => {e}")
        elif unclean:
            logging.info("recovery: the last session ended uncleanly, no autosave of it (nothing unsaved)")
        elif isfile(self.autosave_fpath):
            # A clean exit removes it: left from a session that exited without the marker
            self._remove(self.autosave_fpath, "no unclean exit")
        try:
            os.makedirs(self.sm.snapshot_dir, exist_ok=True)
            with open(self.marker_fpath, "w") as fh:
                fh.write(f"{os.getpid()} {datetime.now().isoformat(timespec='seconds')}\n")
        except OSError as e:
            logging.error(f"autosave: can't write the session marker {self.marker_fpath} => {e}")
        return offer

    def end_session(self):
        """At a clean exit, after the last state is saved (or deleted): no autosave, no marker"""
        self.stop()
        self._remove(self.autosave_fpath, "clean exit")
        self._remove(self.marker_fpath, None)

    def start(self):
        """Start the autosave thread (after the start's snapshot load)"""
        if self.interval <= 0:
            logging.info("autosave: off (ZYNTHIAN_UI_AUTOSAVE_SECONDS=0)")
            return
        if self.thread:
            return
        self.stop_event.clear()
        if self.due is None:
            self.due = monotonic() + BASELINE_DELAY
        self.thread = Thread(target=self._run, name="autosave", daemon=True)
        self.thread.start()
        logging.info(f"autosave: every {self.interval} s to {self.autosave_fpath} while the state is unsaved")

    def stop(self):
        """Stop the autosave thread (waits for a running tick): before the exit's last state save"""
        self.stop_event.set()
        if self.thread:
            self.thread.join(10)
            self.thread = None

    # --------------------------------------------------------------------------
    # Snapshot saves and loads (from the state manager)
    # --------------------------------------------------------------------------

    def is_session_file(self, fpath):
        return basename(fpath) in (AUTOSAVE_FNAME, RECOVERY_FNAME)

    def note_saved(self, fpath):
        """A snapshot was saved: the state is in a file, the autosave is superseded"""
        if basename(fpath) == AUTOSAVE_FNAME:
            return
        self._remove(self.autosave_fpath, f"state saved to {fpath}")
        self._set_baseline_pending()

    def note_loaded(self, fpath):
        """A snapshot was loaded: the state is that file's; a recovered autosave is unsaved still"""
        if basename(fpath) == RECOVERY_FNAME:
            self.last_hash = None
            self.baseline_pending = False
            self.due = monotonic() + BASELINE_DELAY
        else:
            self._set_baseline_pending()

    def _set_baseline_pending(self):
        self.baseline_pending = True
        self.last_hash = None
        self.due = monotonic() + BASELINE_DELAY

    # --------------------------------------------------------------------------
    # Ticks
    # --------------------------------------------------------------------------

    def _run(self):
        while not self.stop_event.wait(1):
            if monotonic() < self.due:
                continue
            if self.sm.busy or self.sm.exit_flag:
                self.due = monotonic() + BUSY_RETRY
                continue
            try:
                self.tick()
            except Exception as e:
                logging.warning(f"autosave: failed => {e}")
            if self.due <= monotonic():
                self.due = monotonic() + self.interval

    def tick(self):
        """Write the autosave if the state changed since the last write / the baseline.
        Returns : True if written"""
        sm = self.sm
        load_count = sm.last_snapshot_count
        t0 = monotonic()
        data = self.get_state_json()
        self.last_cost = monotonic() - t0
        # A load or save started meanwhile (the state may be half built), or the exit
        if sm.busy or sm.exit_flag or load_count != sm.last_snapshot_count or self.stop_event.is_set():
            logging.debug("autosave: skipped (zynthian became busy)")
            self.due = monotonic() + BUSY_RETRY
            return False
        digest = hashlib.sha1(data.encode()).hexdigest()
        if self.baseline_pending:
            self.baseline_pending = False
            self.last_hash = digest
            self._remove(self.autosave_fpath, "state as saved or loaded")
            logging.debug(f"autosave: baseline taken ({self.last_cost * 1000:.0f} ms)")
            return False
        if digest == self.last_hash:
            logging.debug(f"autosave: unchanged ({self.last_cost * 1000:.0f} ms)")
            return False
        sm.write_snapshot_file(self.autosave_fpath, data)
        self.last_hash = digest
        self.writes += 1
        logging.debug(f"autosave: saved {self.autosave_fpath} ({len(data)} bytes, state {self.last_cost * 1000:.0f} ms)")
        return True

    def get_state_json(self):
        """The state as JSON, as save_snapshot writes it, without changing the running state:
        get_state() stores the state as ZS3 zs3-0 ("Last state", the state at the last load or
        save, recallable): put back"""
        sm = self.sm
        had_zs3_0 = "zs3-0" in sm.zs3
        zs3_0 = sm.zs3.get("zs3-0")
        try:
            return JSONEncoder().encode(sm.get_state(busy_details=False))
        finally:
            if had_zs3_0:
                sm.zs3["zs3-0"] = zs3_0
            else:
                sm.zs3.pop("zs3-0", None)

    # --------------------------------------------------------------------------
    # Recovery
    # --------------------------------------------------------------------------

    def recovery_text(self, fpath=None):
        """The offer's question"""
        fpath = fpath or self.recovery_fpath
        try:
            when = datetime.fromtimestamp(os.path.getmtime(fpath))
            if when.date() == datetime.now().date():
                stamp = when.strftime("%H:%M")
            else:
                stamp = when.strftime("%Y-%m-%d %H:%M")
        except OSError:
            stamp = "?"
        return f"Recover unsaved session (autosave from {stamp})?"

    def recover(self, fpath=None):
        """Yes: load the recovery file. Returns : load_snapshot's result"""
        fpath = fpath or self.recovery_fpath
        logging.info(f"recovery: loading {fpath} (user chose YES)")
        return self.sm.load_snapshot(fpath)

    def decline(self, fpath=None):
        """No: keep the file (snapshot browser: "Recovered Autosave"), not offered again"""
        logging.info(f"recovery: not loaded, kept as {fpath or self.recovery_fpath} (user chose NO)")

    @staticmethod
    def _remove(fpath, reason):
        if isfile(fpath):
            try:
                os.remove(fpath)
                if reason:
                    logging.debug(f"autosave: removed {fpath} ({reason})")
            except OSError as e:
                logging.warning(f"autosave: can't remove {fpath} => {e}")
