#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian MIDI round trip measurement
#
# Measure a MIDI device's round trip for its recording offset (docs/architecture.md "Recording offset"): a probe note
# sent to a MIDI output comes back on a MIDI input (a loopback cable, the device's MIDI thru), timed in JACK frames
#
# Copyright (C) 2026 Hannes Janetzek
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

import time
import logging
import threading

import jack

from zyngine.zynthian_jack_process import zynthian_jack_process

# The probe: note 0 at velocity 1 on channel 16 (quiet on a synth behind the thru), its note-off a cycle later
PROBE_NOTE = 0
PROBE_ON = bytes([0x9F, PROBE_NOTE, 1])
PROBE_OFF = bytes([0x8F, PROBE_NOTE, 0])


def _is_probe(data):
    """A note-on of the probe's note on any channel (a thru may rechannel)"""
    return len(data) >= 3 and data[0] & 0xF0 == 0x90 and data[1] == PROBE_NOTE and data[2] > 0


class _Probe:
    """The measuring client's process state (the callback's; the caller waits on the events)"""

    def __init__(self, client, outport, inport):
        self.client = client
        self.outport = outport
        self.inport = inport
        self.send = threading.Event()
        self.got = threading.Event()
        self.sent_frame = None
        self.got_frame = None
        self.off_due = False

    def process(self, nframes):
        self.outport.clear_buffer()
        now = self.client.last_frame_time
        if self.sent_frame is not None and self.got_frame is None:
            for offset, data in self.inport.incoming_midi_events():
                if _is_probe(bytes(data)):
                    self.got_frame = now + offset
                    self.got.set()
                    break
        if self.off_due:
            self.outport.write_midi_event(0, PROBE_OFF)
            self.off_due = False
        if self.send.is_set() and self.sent_frame is None:
            self.send.clear()
            self.outport.write_midi_event(0, PROBE_ON)
            self.sent_frame = now
            self.off_due = True


# The measuring client per JACK server, made at the first measurement and kept: closing a client with a Python
# process callback waits for its next cycle (zynthian_jack_process), which PipeWire's JACK doesn't always run for
# an idle client (seen in the Arch VM: "its process thread didn't end, left active"). Idle, it has no connections
_probes = {}
_lock = threading.Lock()


def _probe_for(servername):
    probe = _probes.get(servername)
    if probe is None:
        kwargs = {"no_start_server": True}
        if servername:
            kwargs["servername"] = servername
        client = jack.Client("zynthian_midi_latency", **kwargs)
        outport = client.midi_outports.register("probe_out")
        inport = client.midi_inports.register("probe_in")
        probe = _Probe(client, outport, inport)
        probe.proc = zynthian_jack_process(client, probe.process)
        probe.proc.activate()
        _probes[servername] = probe
    return probe


def measure_round_trip(out_port, in_port, tries=3, timeout=0.5, servername=None):
    """The MIDI round trip from the output out_port (a device's JACK input port, name) to the input in_port (its
    JACK output port, name) in frames: the median of tries probes, each waited for up to timeout seconds.
    None if no probe came back (no loopback, the thru off). A JACK client of its own sends a probe note at a
    cycle's start and stamps its return as zynthian's router does (the cycle's frame time plus the event's
    offset), so the result is what a recording from that input is late against what zynthian sent"""
    results = []
    with _lock:
        try:
            probe = _probe_for(servername)
        except jack.JackError as e:
            logging.warning(f"Can't make the MIDI round trip client => {e}")
            return None
        client = probe.client
        try:
            client.connect(probe.outport, out_port)
            client.connect(in_port, probe.inport)
            time.sleep(0.05)   # the connections in place
            for _ in range(max(1, tries)):
                probe.got.clear()
                probe.got_frame = None
                probe.sent_frame = None
                probe.send.set()
                if probe.got.wait(timeout):
                    results.append((probe.got_frame - probe.sent_frame) & 0xFFFFFFFF)
                else:
                    probe.send.clear()
                time.sleep(0.02)  # the note-off out, a stray return over
        except jack.JackError as e:
            logging.warning(f"Can't measure the MIDI round trip {out_port} -> {in_port} => {e}")
        finally:
            for port in (probe.outport, probe.inport):
                try:
                    port.disconnect()
                except jack.JackError:
                    pass
            probe.sent_frame = probe.got_frame = None
    if not results:
        return None
    results.sort()
    return results[len(results) // 2]
