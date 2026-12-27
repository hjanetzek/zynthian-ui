#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# Zynthian Control Device Driver for "Native Instruments Maschine Mk2", run by DrivenByMoss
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

from zyngine.ctrldev.zynthian_ctrldev_base_dbm import zynthian_ctrldev_base_dbm

# ------------------------------------------------------------------------------------------------------------------
# Native Instruments Maschine Mk2 (DrivenByMoss), in-process
# ------------------------------------------------------------------------------------------------------------------


class zynthian_ctrldev_dbm_maschine_mk2(zynthian_ctrldev_base_dbm):

    # The Mk2 has no MIDI driver on Linux (its own USB MIDI port is its MIDI mode, without displays):
    # only in-process (hid_ids). $ZYNTHIAN_DBM_DEVICE_MASCHINE_MK2 (comma-separated device IDs) loads
    # the driver on MIDI ports, e.g. a simulator's
    dev_ids = []
    dbm_controller_id = "015E4908-C049-4808-A645-A7A44BEFE36B"
    driver_name = "DrivenByMoss Maschine Mk2"
    driver_description = ("Native Instruments Maschine Mk2 (in-process), run by DrivenByMoss: the displays show "
                          "the chains, devices and parameters; the pads play the active chain")
    autoload_flag = True  # zynthian has no other driver for this device
    # The strips / encoders page 8 controllers (two screens): zynthian's screens show that window
    ctrl_paging = 8
    # In-process (zynthian's ctrldev manager with HID drivers): the core drives the Mk2 itself
    # over hidraw with libdbm_nihost (device_transport)
    hid_ids = [(0x17CC, 0x1140)]
    # The Mk2's own USB MIDI ports (its MIDI mode): zynthian must not connect them while this
    # driver's core drives the device over hidraw, using them disturbs the HID connection (the device
    # drops out and re-enumerates)
    hid_claimed_midi_dev_ids = ["Maschine Controller MK2 IN 1", "Maschine Controller MK2 OUT 1"]
    # The "+" group button enters the browse mode on zynthian's Add Chain view (the core's browse
    # mode follows the browser opened by the host)
    browse_add_chain = True

# ------------------------------------------------------------------------------------------------------------------
