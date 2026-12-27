#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# Zynthian Control Device Driver for "Native Instruments Maschine JAM", run by DrivenByMoss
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
# Native Instruments Maschine JAM (DrivenByMoss), in-process
# ------------------------------------------------------------------------------------------------------------------


class zynthian_ctrldev_dbm_maschine_jam(zynthian_ctrldev_base_dbm):

    # The JAM has no MIDI driver on Linux: only in-process (hid_ids). $ZYNTHIAN_DBM_DEVICE_MASCHINE_JAM
    # (comma-separated device IDs) loads the driver on MIDI ports, e.g. a simulator's
    dev_ids = []
    dbm_controller_id = "72F32A83-A697-446B-9016-64AA3F9476E4"
    driver_name = "DrivenByMoss Maschine JAM"
    driver_description = ("Native Instruments Maschine JAM (in-process), run by DrivenByMoss: the clip launcher "
                          "on zynseq, the touch strips on the mixer and the parameters, the pads play the active chain")
    autoload_flag = True  # zynthian has no other driver for this device
    # The strips / encoders page 8 controllers (two screens): zynthian's screens show that window
    ctrl_paging = 8
    # In-process (zynthian's ctrldev manager with HID drivers): the core drives the JAM itself
    # over hidraw with libdbm_nihost (device_transport)
    hid_ids = [(0x17CC, 0x1500)]

# ------------------------------------------------------------------------------------------------------------------
