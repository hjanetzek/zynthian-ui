# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: a Push 3 drawn on zynthian's screen (the touch Push 3)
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

"""The touch Push 3 (drivenbymoss-rust doc/TOUCH_CONTROLLER_PLAN.md §4.5): the core runs a Push 3 whose
device is a surface on zynthian's screen (dbm_sim.VirtualDevice), not hardware. No MIDI port, no USB
device: zynthian's ctrldev manager loads it on demand (load_virtual_driver("push3", ..., device=...),
uid "VIRT:push3"; zynqt/touch_controllers.py), the surface created before (on the GUI thread).

- The core's device output (LEDs, the display frames, the encoders' side channel, help lines) goes to
  the surface, the surface's bytes to the core (dbm_sim.VirtualDeviceBridgeMixin on ZynBridge).
- Its notes: the core's JACK note input in virtual mode (dbm_push3_touch:out_1 only, its own client
  name: a real Push 3 has dbm_push3), a MIDI input device of zynthian's (zynautoconnect's DBM note
  ports); ease-mpe's pads push into the note source (dbm_sim.EasePads, the UI)."""

from zyngine.ctrldev.zynthian_ctrldev_dbm_push3 import zynthian_ctrldev_dbm_push3


class zynthian_ctrldev_dbm_push3_touch(zynthian_ctrldev_dbm_push3):

    dev_ids = []                # (no device: loaded on demand, ctrldev manager's virtual devices)
    replaces_dev_ids = []
    autoload_flag = False
    virtual_name = "push3"
    driver_name = "DrivenByMoss Push 3 (touch)"
    driver_description = ("A Push 3 on zynthian's screen, run by DrivenByMoss: its pads (ease-mpe) play the active "
                          "chain, its display and knobs edit the chains, devices and parameters")

    def __init__(self, state_manager, idev_in=None, idev_out=None, device=None):
        """device: the dbm_sim.VirtualDevice (its surface made on the GUI thread)"""
        super().__init__(state_manager, idev_in, idev_out)
        if device is None:
            raise ValueError("the touch Push 3 needs its surface (dbm_sim.VirtualDevice)")
        self.device = device
        device.notify = self.wake.set       # (the surface's bytes wake the driver's thread)

    def bridge_class(self):
        import dbm_sim
        base = super().bridge_class()

        class TouchBridge(dbm_sim.VirtualDeviceBridgeMixin, base):
            pass
        return TouchBridge

    def configure_bridge(self, bridge):
        bridge.virtual_device = self.device
        bridge.jack_note_input_name = self.jack_note_client
        bridge.jack_note_input_virtual = True

    def running(self):
        """The controller runs (its virtual note source there: ease-mpe's pads may start)"""
        bridge = self.bridge
        return bridge is not None and getattr(bridge, "app", None) is not None and self.jack_notes_on
