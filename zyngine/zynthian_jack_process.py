# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine
#
# A Python JACK process callback that can be stopped safely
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

# Only the standard library and jack: also loaded by the tests' JACK helpers (tests/jacktest.py)
# without the rest of zyngine.

import os
import time
import logging
import threading

import jack


# Processes whose thread didn't end when deactivated (see zynthian_jack_process)
_left_active = set()


def _no_close(*args, **kwargs):
    pass


class zynthian_jack_process:
    """The Python process callback of a jack.Client, stopped without cancelling its thread.

    jack2's jack_deactivate() (also called by jack_client_close()) stops a client's process thread
    with an asynchronous pthread_cancel(). With a Python process callback (python-jack-client, cffi)
    a thread cancelled inside it, running or waiting for the GIL while other threads hold it, dies
    holding the GIL (the process hangs) or halfway through a change of the interpreter's state (a
    segfault soon after). So deactivate() and close() let the thread end itself first: on its next
    cycle the callback raises CallbackExit, libjack then deactivates the client and ends the thread
    after the callback has returned, and jack_deactivate() finds nothing left to cancel.

    A thread that doesn't end in time (no cycle: a server that stopped; or starved of the GIL by
    busy Python threads) is not cancelled either: the client is left as it is (its callback ends
    the thread when it runs again; not closed on garbage collection either) and deactivate() /
    close() return False. The process ending soon after (a driver's midiproc task) frees the
    client in the server.

    Use this object's activate(), deactivate() and close() instead of the client's. Not from the
    process callback itself.
    """

    def __init__(self, client, callback):
        """client: a jack.Client, not active; callback(nframes): the process callback"""
        self.client = client
        self.callback = callback
        self.active = False
        self._closing = False
        self._tid = None  # Native id of the process thread (libjack's) of this activation, once it ran
        client.set_process_callback(self._process)

    def _process(self, nframes):
        if self._tid is None:
            self._tid = threading.get_native_id()
        if self._closing:
            raise jack.CallbackExit
        self.callback(nframes)

    def activate(self, timeout=2.0):
        """Activate the client. Returns False if an earlier deactivate() that returned False still can't end
        the process thread (waits up to timeout for it)."""
        if self._closing and not self.deactivate(timeout):
            return False
        if not self.active:
            self._tid = None
            self._closing = False
            # Active before jack_activate(): an exception right after it (a signal handler's) mustn't leave
            # a running thread that deactivate() and close() don't know of
            self.active = True
            try:
                self.client.activate()
            except jack.JackError:  # Not any exception: a signal handler's may come after jack_activate()
                self.active = False
                raise
        return True

    def deactivate(self, timeout=2.0):
        """Deactivate the client, its process thread ended first.

        Returns False if the thread didn't end within timeout: the client is left active then.
        """
        if not self.active:
            return True
        self._closing = True
        end = time.monotonic() + timeout
        while not self._thread_ended():
            if time.monotonic() > end:
                logging.warning(f"JACK client {self.client.name}: its process thread didn't end, left active")
                # Not closed by jack.Client.__del__ (garbage collection, the interpreter's exit), and the client,
                # its callbacks and this object kept: libjack's thread may still call them
                self.client.close = _no_close
                _left_active.add(self)
                return False
            time.sleep(0.005)
        self.active = False
        self._closing = False
        self.client.__dict__.pop("close", None)  # jack.Client.close() again
        _left_active.discard(self)
        self.client.deactivate()  # libjack already deactivated it: nothing to cancel
        return True

    def close(self, timeout=2.0):
        """Deactivate (see deactivate()) and close the client.

        Returns False if the process thread didn't end within timeout: the client is left open then.
        """
        if not self.deactivate(timeout):
            return False
        self.client.close()
        return True

    def _thread_ended(self):
        """True once the process thread has exited (not before a cycle ran)"""
        tid = self._tid
        return tid is not None and not os.path.exists(f"/proc/self/task/{tid}")
