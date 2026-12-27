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
``zynthian_ctrldev_dbm_``: ``dbm_push2``, ``dbm_maschine_jam``), with the ports

- ``in_1``: the controller's raw MIDI (zynthian's autoconnect connects the device's port to it:
  the driver's midiproc, zynthian_ctrldev_base.set_external_midiproc);
- ``out_1``: the notes the controller plays, translated by the core in its JACK process
  callback (the note inputs' filters and key/velocity tables, poly and channel pressure, MPE
  member channels, chords and note repeat). autoconnect connects it to the device's zmip, so
  zynthian routes them as any keyboard's (its device settings: active chain or MULTI, MPE).

A device without a MIDI port (the Maschines over libdbm_nihost) has no ``in_1`` source; its
``out_1`` is a MIDI input device of its own (autoconnect: is_dbm_note_port_name).

Everything about the core's API is here, so that it is easy to adjust.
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
    """Open the controller's JACK note input (dbm_enable_jack_note_input) once the controller has
    started. True if it runs; False (logged) if the core can't open it (no JACK server)."""
    method = getattr(app, "enable_jack_note_input", None)
    if method is None:
        # DEV-COMPAT(drivenbymoss 26.1.0_p20261220): remove once the package with the JACK note
        # input (drivenbymoss-rust jack-note-input) is in the repos: the controller then runs
        # without notes
        logger.warning("This DrivenByMoss has no JACK note input: the controller plays no notes")
        return False
    try:
        result = method(name)
    except Exception as e:
        logger.error(f"Can't open the JACK note input {name}: {e}")
        return False
    return result is None or bool(result)
