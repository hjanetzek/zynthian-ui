# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: the core's real-time JACK note input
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

"""The core's JACK client which plays a controller's notes (dbm_enable_jack_note_input).

The core opens one JACK client per controller, ``dbm_<model>`` (the driver module's name after
``zynthian_ctrldev_dbm_``: ``dbm_push2``, ``dbm_maschine_jam``), with exactly that name, when the
controller starts (dbm_start_infrastructure; enabled before it), with the ports

- ``in_1``: the controller's raw MIDI (zynthian's autoconnect connects the device's port to it:
  the driver's midiproc, zynthian_ctrldev_base.set_external_midiproc). While the note input is
  enabled the controller's input comes from here (dbm_on_midi_event for its first port is
  ignored); the core reads it at each tick and dbm_poll_devices.
- ``out_1``: the notes, translated by the core in its JACK process callback (the note inputs'
  filters and key/velocity tables, poly and channel pressure, MPE member channels and the MCM,
  the core's own notes: chords, note repeat, previews), non-MPE notes on the cursor track's MIDI
  channel (the reporter's CHANNEL_MIDI_CHANNEL per track). autoconnect connects it to the device's
  zmip, so zynthian routes them as any keyboard's (its device settings: active chain or MULTI, MPE).

The client closes (after note-offs) when the controller stops or restarts, or the JACK server goes:
``ports`` is empty then. A device without a MIDI port (the Maschines, which the core drives with
device_transport) has no ``in_1`` source; its ``out_1`` is a MIDI input device of its own
(autoconnect: is_dbm_note_port_name).

Everything about the core's API is here.
"""

import logging

logger = logging.getLogger("dbm_zynthian")

# The client's name: the prefix and the model (zynautoconnect.DBM_NOTE_CLIENT_PREFIX is the same)
CLIENT_PREFIX = "dbm_"
DRIVER_MODULE_PREFIX = "zynthian_ctrldev_dbm_"
IN_PORT = "in_1"
OUT_PORT = "out_1"


def client_name(driver_class_name):
    """The JACK client of a driver class (zynthian_ctrldev_dbm_push2 -> dbm_push2)"""
    if driver_class_name.startswith(DRIVER_MODULE_PREFIX):
        return CLIENT_PREFIX + driver_class_name[len(DRIVER_MODULE_PREFIX):]
    return CLIENT_PREFIX + driver_class_name


def enable(app, name):
    """Enable the controller's JACK note input (dbm_enable_jack_note_input): after the controller is
    created, before dbm_start_infrastructure. True if enabled; False (logged) if not: a library
    without JACK (the controller then gets its input from the host, without notes)."""
    method = getattr(app, "enable_jack_note_input", None)
    if method is None:
        # DEV-COMPAT(drivenbymoss 26.1.0_p20261220): remove once the package with the JACK note
        # input (drivenbymoss-rust jack-note-input) is in the repos
        logger.warning("This DrivenByMoss has no JACK note input: the controller plays no notes")
        return False
    try:
        enabled = bool(method(name))
    except Exception as e:
        logger.error(f"Can't enable the JACK note input {name}: {e}")
        return False
    if not enabled:
        logger.error(f"The JACK note input {name} can't be enabled (a DrivenByMoss without JACK?)")
    return enabled


def ports(app):
    """The client's ports while it runs ({"client", "input", "output"}), else {}"""
    try:
        return app.jack_note_input_ports() or {}
    except Exception:
        return {}


def midi_channel_msg(messages):
    """The report of a track's MIDI channel (Msg CHANNEL_MIDI_CHANNEL, /track/{n}/midiChannel), None
    without it"""
    # DEV-COMPAT(drivenbymoss 26.1.0_p20261220): remove the None case once the package with it is in
    # the repos (getattr -> messages.CHANNEL_MIDI_CHANNEL)
    return getattr(messages, "CHANNEL_MIDI_CHANNEL", None)
