# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: zynthian's ctrldev manager loads the in-process Maschine drivers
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

"""The HID drivers of zynthian-ui's ``dbm`` branch (zynthian_ctrldev_manager.update_hid_drivers):
a driver with ``hid_ids`` is loaded without a MIDI port when its device is in /sys/class/hidraw
(here a fake sysfs). Skipped with a zynthian-ui without them."""

import os
import tempfile
import time
import unittest

import zynstubs

zynstubs.install()

from zyngine import zynthian_ctrldev_manager as manager_module  # noqa: E402
from zyngine.ctrldev.zynthian_ctrldev_dbm_launchcontrol_xl import zynthian_ctrldev_dbm_launchcontrol_xl  # noqa: E402
from zyngine.ctrldev.zynthian_ctrldev_dbm_maschine_jam import zynthian_ctrldev_dbm_maschine_jam  # noqa: E402
from zyngine.ctrldev.zynthian_ctrldev_dbm_maschine_mk2 import zynthian_ctrldev_dbm_maschine_mk2  # noqa: E402

JAM_UID = "HID:17cc:1500"


def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


MK2_UID = "HID:17cc:1140"


@unittest.skipUnless(hasattr(manager_module.zynthian_ctrldev_manager, "update_hid_drivers"),
                     "zynthian-ui without HID drivers")
class HidManagerTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dbm-zynthian-hid-")
        self.sysfs = os.path.join(self.temp.name, "hidraw")
        os.makedirs(self.sysfs)
        self.old_config = os.environ.get("ZYNTHIAN_CONFIG_DIR")
        os.environ["ZYNTHIAN_CONFIG_DIR"] = self.temp.name
        self.jack_notes = zynstubs.jack_notes()
        self.jack_notes.available = True
        self.jack_notes.enabled.clear()
        self.state = zynstubs.project()
        # The manager without its __init__ (which imports the drivers of the installed zynthian)
        cls = manager_module.zynthian_ctrldev_manager
        self.manager = cls.__new__(cls)
        self.manager.state_manager = self.state
        self.manager.driver_classes = {c.__name__: c for c in (
            zynthian_ctrldev_dbm_launchcontrol_xl, zynthian_ctrldev_dbm_maschine_mk2, zynthian_ctrldev_dbm_maschine_jam)}
        self.manager.available_drivers = {}
        self.manager.drivers = {}
        self.manager.hid_drivers = {}
        self.manager.disabled_devices = []

    def tearDown(self):
        self.manager.unload_all_drivers()
        self.jack_notes.available = False
        if self.old_config is None:
            os.environ.pop("ZYNTHIAN_CONFIG_DIR", None)
        else:
            os.environ["ZYNTHIAN_CONFIG_DIR"] = self.old_config
        self.temp.cleanup()

    def plug(self, node, hid_id):
        os.makedirs(f"{self.sysfs}/{node}/device")
        with open(f"{self.sysfs}/{node}/device/uevent", "w") as f:
            f.write(f"DRIVER=hid-generic\nHID_ID={hid_id}\nHID_NAME=NI\n")

    def unplug(self, node):
        os.remove(f"{self.sysfs}/{node}/device/uevent")

    def test_load_when_present(self):
        self.plug("hidraw0", "0003:0000046D:0000C52B")
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [])
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [JAM_UID])
        driver = self.manager.hid_drivers[JAM_UID]
        self.assertIsInstance(driver, zynthian_ctrldev_dbm_maschine_jam)
        self.assertTrue(driver.in_process)
        self.assertEqual(self.manager.drivers, {}, "No zmip")
        # Once
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [])
        self.plug("hidraw4", "0003:000017CC:00001140")
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [MK2_UID])
        # Unplugged: the driver stays (the core handles the device's absence)
        self.unplug("hidraw3")
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [])
        self.assertIn(JAM_UID, self.manager.hid_drivers)

    def test_claimed_midi_ports(self):
        """The loaded Mk2 driver keeps the Mk2's own USB MIDI ports away from zynthian"""
        self.assertEqual(self.manager.get_hid_claimed_midi_dev_ids(), set())
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        self.assertEqual(self.manager.get_hid_claimed_midi_dev_ids(), set(), "The JAM claims none")
        self.plug("hidraw4", "0003:000017CC:00001140")
        self.manager.update_hid_drivers(self.sysfs)
        self.assertEqual(self.manager.get_hid_claimed_midi_dev_ids(),
                         {"Maschine Controller MK2 IN 1", "Maschine Controller MK2 OUT 1"})

    def test_disabled(self):
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        driver = self.manager.hid_drivers[JAM_UID]
        self.assertTrue(self.manager.unload_hid_driver(JAM_UID, True))
        self.assertIsNone(driver.bridge, "The controller stopped")
        self.assertEqual(self.manager.update_hid_drivers(self.sysfs), [], "Disabled: not loaded again")
        self.assertTrue(self.manager.load_hid_driver(JAM_UID, zynthian_ctrldev_dbm_maschine_jam))
        self.assertNotIn(JAM_UID, self.manager.disabled_devices)

    def test_state(self):
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        driver = self.manager.hid_drivers[JAM_UID]
        driver.document = "a"
        self.assertEqual(self.manager.get_state_drivers(), {JAM_UID: {"dbm_document": "a"}})
        received = []
        driver.set_state = received.append
        self.manager.set_state_drivers({JAM_UID: {"dbm_document": "b"}, MK2_UID: {"dbm_document": ""}})
        self.assertEqual(received, [{"dbm_document": "b"}])

    def test_core_drives_the_device(self):
        """In-process: the core drives the device (device_transport); its JACK note input runs
        without a midiproc (no MIDI port), its out_1 is a MIDI input device of its own"""
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        driver = self.manager.hid_drivers[JAM_UID]
        self.assertTrue(wait_for(lambda: driver.bridge is not None))
        self.assertTrue(driver.bridge.device_transport)
        self.assertEqual(self.jack_notes.enabled, ["dbm_maschine_jam"])
        self.assertIsNone(driver.midiproc, "No midiproc without a MIDI port")
        self.assertEqual(driver.jack_note_port, "dbm_maschine_jam:out_1")
        self.assertTrue(wait_for(lambda: driver.jack_notes_routed))
        self.assertEqual(zynstubs.lib_zyncore().ui_sent, [], "The driver plays no note")

    def test_note_port_midi_lights_the_pads(self):
        """The ctrldev manager passes the MIDI of a HID driver's note output (its own MIDI input
        device) to the driver (playing notes), and leaves it to zynthian"""
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        driver = self.manager.hid_drivers[JAM_UID]
        import zynautoconnect
        zynautoconnect.devices[7] = (None, "dbm_maschine_jam:out_1")
        try:
            self.assertFalse(self.manager.midi_event(7, b"\x90\x24\x64"))
            self.assertEqual(driver.model.playing_notes, {0x24: 0x64})
            self.assertFalse(self.manager.midi_event(7, b"\x80\x24\x00"))
            self.assertEqual(driver.model.playing_notes, {})
        finally:
            zynautoconnect.devices.pop(7, None)

    def test_sleep_and_unload_all(self):
        self.plug("hidraw3", "0003:000017CC:00001500")
        self.manager.update_hid_drivers(self.sysfs)
        driver = self.manager.hid_drivers[JAM_UID]
        self.manager.sleep_on()
        self.assertTrue(driver.sleeping)
        self.manager.sleep_off()
        self.assertFalse(driver.sleeping)
        thread = driver.thread
        self.manager.unload_all_drivers()
        self.assertEqual(self.manager.hid_drivers, {})
        time.sleep(0.1)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
