# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: tests of the driver (tick thread, MIDI, state, sleep)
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

"""The Launch Control XL driver as the ctrldev manager runs it: ``__init__``, ``init`` (the
tick thread starts the core), ``midi_event`` from another thread, ``get_state``/``set_state``,
``sleep_on``/``sleep_off`` and ``end``. Real time: the controller starts after the core's 1 s
startup delay. The MIDI to the device goes to the FakeZyncore of zynstubs."""

import os
import sys
import tempfile
import threading
import time
import unittest

import zynstubs

zynstubs.install()

from zyngine.ctrldev.zynthian_ctrldev_dbm_launchcontrol_xl import zynthian_ctrldev_dbm_launchcontrol_xl  # noqa: E402
from zyngine.ctrldev.zynthian_ctrldev_dbm_maschine_jam import zynthian_ctrldev_dbm_maschine_jam  # noqa: E402
from zyngine.ctrldev.zynthian_ctrldev_dbm_maschine_mk2 import zynthian_ctrldev_dbm_maschine_mk2  # noqa: E402

TEMPLATE_SELECTION = bytes.fromhex("F000202902117708F7")
IDEV_IN, IDEV_OUT = 3, 5
def wait_for(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


class DriverTest(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dbm-zynthian-driver-")
        self.old_config = os.environ.get("ZYNTHIAN_CONFIG_DIR")
        os.environ["ZYNTHIAN_CONFIG_DIR"] = self.temp.name
        self.state = zynstubs.project()
        self.zyncore = zynstubs.lib_zyncore()
        self.zyncore.sent.clear()
        self.driver = zynthian_ctrldev_dbm_launchcontrol_xl(self.state, IDEV_IN, IDEV_OUT)
        self.driver.init()

    def tearDown(self):
        self.driver.end()
        if self.old_config is None:
            os.environ.pop("ZYNTHIAN_CONFIG_DIR", None)
        else:
            os.environ["ZYNTHIAN_CONFIG_DIR"] = self.old_config
        self.temp.cleanup()

    def sent(self):
        return [data for idev, data in list(self.zyncore.sent) if idev == IDEV_OUT]

    def started(self):
        """The device answers the template selection, as the hardware does."""
        if TEMPLATE_SELECTION in self.sent():
            return True
        return False

    def start_device(self):
        self.assertTrue(wait_for(self.started), "The core selects the template after its startup delay")
        self.driver.midi_event(TEMPLATE_SELECTION)
        time.sleep(0.2)

    def test_class(self):
        cls = zynthian_ctrldev_dbm_launchcontrol_xl
        self.assertEqual(cls.dev_ids, ["Launch Control XL IN 1"])
        self.assertTrue(cls.get_autoload_flag())
        self.assertTrue(cls.unroute_from_chains)
        self.assertEqual(cls.get_driver_name(), "DrivenByMoss Launch Control XL")

    def test_chains_midi_channels_reported(self):
        """Each track's MIDI channel (the core's JACK note input plays the cursor track's notes on
        it: MULTI), -1 for a chain without one"""
        from dbm_host.reporter import M
        if not hasattr(M, "CHANNEL_MIDI_CHANNEL"):
            self.skipTest("a DrivenByMoss without the midiChannel report")
        self.assertTrue(wait_for(lambda: self.driver.bridge is not None))
        values = lambda: self.driver.bridge.reporter.last_values
        self.assertTrue(wait_for(lambda: "/track/0/midiChannel" in values()))
        chans = {chain.chain_id: chain.midi_chan for chain in self.state.chain_manager.chains.values()}
        reported = {k: v for k, v in values().items() if k.endswith("/midiChannel")}
        self.assertEqual(reported["/track/0/midiChannel"], str(chans[1]), reported)
        self.assertEqual(reported["/track/1/midiChannel"], str(chans[2]), reported)

    def test_midi_from_another_thread(self):
        self.start_device()
        self.assertEqual(self.driver.thread.name, "dbm DrivenByMoss Launch Control XL")
        # The fast thread of the state manager calls midi_event; the driver owns the device
        result = []
        fast = threading.Thread(target=lambda: result.append(self.driver.midi_event(b"\xb8\x4d\x7f")))
        fast.start()
        fast.join()
        self.assertEqual(result, [True])
        self.assertTrue(wait_for(lambda: self.state.zctrl(1, "level").value == 1.0))
        # A word of a SysEx without status byte (§9 Z4) is dropped, but still owned
        self.assertTrue(self.driver.midi_event(b"\x11\xf7\x00"))
        # A mute in zynthian lights the LED of its button (note 0x4A of the second track)
        self.zyncore.sent.clear()
        self.state.zctrl(2, "mute").set_value(1)
        self.assertTrue(wait_for(lambda: any(d[:2] == b"\x98\x4a" for d in self.sent())))

    def test_no_core_calls_while_zynthian_is_busy(self):
        """While a snapshot loads (or zynthian is busy otherwise) the tick thread doesn't call
        into the core: its reports read zynseq, whose lists are being replaced (a crash on the
        Duet). The device's MIDI stays queued and is handled after the load."""
        self.start_device()
        self.state.busy.add("load snapshot")
        time.sleep(0.1)
        self.driver.midi_event(b"\xb8\x4d\x7f")
        time.sleep(0.3)
        self.assertNotEqual(self.state.zctrl(1, "level").value, 1.0, "Not handled while busy")
        self.state.busy.clear()
        self.assertTrue(wait_for(lambda: self.state.zctrl(1, "level").value == 1.0), "Handled after the load")

    def test_state_and_sleep(self):
        self.start_device()
        self.assertTrue(wait_for(lambda: "dbm_document" in self.driver.get_state(), 3.0))
        document = self.driver.get_state()["dbm_document"]
        # A ZS3 recall leaves the document settings alone, a snapshot load restores them
        self.driver.set_state({"dbm_document": "LAUNCH_CONTROL_XL=\"from a ZS3\"\n"})
        self.assertIsNone(self.driver.pending_document)
        self.assertEqual(self.driver.get_state()["dbm_document"], document)
        self.state.busy.add("load snapshot")
        self.driver.set_state({"dbm_document": document})
        self.state.busy.clear()
        self.assertTrue(wait_for(lambda: self.driver.pending_document is None), "Applied by the tick thread")
        self.driver.set_state({})

        self.driver.sleep_on()
        self.assertTrue(wait_for(lambda: self.driver.bridge is None), "Sleep stops the controller")
        self.driver.sleep_off()
        self.assertTrue(wait_for(lambda: self.driver.bridge is not None), "Wake up starts it again")
        self.assertTrue(wait_for(lambda: self.driver.pending_document is None), "The document settings were applied")

    def test_settings_for_the_ui(self):
        """The settings interface of zynthian's UI: the cached settings with their states, a
        change from the UI (any thread) through the tick thread into the core, the revision."""
        self.assertEqual(self.driver.get_settings(), [])
        self.assertFalse(self.driver.set_setting(1, "x"), "Nothing to set while the controller doesn't run")
        self.start_device()
        self.assertTrue(wait_for(lambda: self.driver.get_settings(), 3.0))
        settings = self.driver.get_settings()
        self.assertTrue(all({"id", "scope", "kind", "category", "label", "default", "value", "extra",
                             "visible", "enabled"} <= set(s) for s in settings))
        by_label = {(s["category"], s["label"]): s for s in settings}
        length = by_label[("Workflow", "New Clip Length")]
        self.assertEqual(length["kind"], "enum")
        self.assertEqual(length["scope"], "global")
        scale = by_label[("Scales", "Scale")]
        self.assertEqual(scale["scope"], "document")
        revision = self.driver.settings_revision
        other = next(o for o in length["extra"] if o != length["value"])
        result = []
        ui = threading.Thread(target=lambda: result.append(self.driver.set_setting(length["id"], other)))
        ui.start()
        ui.join()
        self.assertEqual(result, [True])
        self.assertGreater(self.driver.settings_revision, revision)
        self.assertEqual(next(s for s in self.driver.get_settings() if s["id"] == length["id"])["value"], other)
        self.assertTrue(wait_for(lambda: not self.driver._settings_queue), "Passed to the core")
        # A document setting goes into the snapshot state at once
        minor = next(o for o in scale["extra"] if o != scale["value"])
        self.assertTrue(wait_for(lambda: "dbm_document" in self.driver.get_state(), 3.0))
        document = self.driver.get_state()["dbm_document"]
        self.driver.set_setting(scale["id"], minor)
        self.assertTrue(wait_for(lambda: self.driver.get_state()["dbm_document"] != document, 0.5),
                        "Read again after the change")
        self.assertEqual(next(s for s in self.driver.get_settings() if s["id"] == scale["id"])["value"], minor)
        # Sleep stops the controller: no settings meanwhile
        self.driver.sleep_on()
        self.assertTrue(wait_for(lambda: self.driver.get_settings() == []))

    def test_end_stops_the_thread(self):
        thread = self.driver.thread
        self.driver.end()
        self.assertFalse(thread.is_alive())
        self.assertIsNone(self.driver.bridge)
        self.assertTrue(os.path.isdir(os.path.join(self.temp.name, "ctrldev", "dbm")))


class MaschineMk2DriverTest(unittest.TestCase):
    """The Maschine Mk2 driver on a MIDI port (a simulator's, $ZYNTHIAN_DBM_DEVICE_MASCHINE_MK2): the core's JACK note input plays the
    pads (jack_notes.py, here FakeJackNotes as if its client ran). The driver interposes it as its
    midiproc and routes the device's zmip to the chains while it runs; it plays no notes itself."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dbm-zynthian-mk2-")
        self.old_config = os.environ.get("ZYNTHIAN_CONFIG_DIR")
        os.environ["ZYNTHIAN_CONFIG_DIR"] = self.temp.name
        self.state = zynstubs.project()
        self.zyncore = zynstubs.lib_zyncore()
        self.zyncore.ui_sent.clear()
        self.zyncore.ui_chans.clear()
        self.jack_notes = zynstubs.jack_notes()
        self.jack_notes.available = True
        self.jack_notes.enabled.clear()
        self.driver = zynthian_ctrldev_dbm_maschine_mk2(self.state, IDEV_IN, IDEV_OUT)
        self.driver.init()
        self.assertTrue(wait_for(lambda: self.driver.bridge is not None and self.driver.bridge.note_inputs))

    def tearDown(self):
        self.driver.end()
        self.jack_notes.available = False
        if self.old_config is None:
            os.environ.pop("ZYNTHIAN_CONFIG_DIR", None)
        else:
            os.environ["ZYNTHIAN_CONFIG_DIR"] = self.old_config
        self.temp.cleanup()

    def test_paging_of_8_announced_while_running(self):
        """The Mk2 and the JAM page 8 controllers: announced while the driver runs
        (zynthian_ctrl_paging: zynthian's screens show the window of 8), withdrawn at its end;
        the other drivers announce nothing"""
        from zyngine import zynthian_ctrl_paging as paging
        self.assertEqual((zynthian_ctrldev_dbm_maschine_jam.ctrl_paging, zynthian_ctrldev_dbm_launchcontrol_xl.ctrl_paging), (8, None))
        self.assertEqual(paging.page_size(), 8)
        self.driver.end()
        self.assertEqual(paging.page_size(), paging.configured_size())
        self.driver.init()
        self.assertEqual(paging.page_size(), 8)

    def test_class(self):
        cls = zynthian_ctrldev_dbm_maschine_mk2
        self.assertEqual(cls.dev_ids, [], "In-process only")
        self.assertEqual(cls.dbm_controller_id, "015E4908-C049-4808-A645-A7A44BEFE36B")
        self.assertTrue(cls.get_autoload_flag())

    def test_jack_note_input_interposed(self):
        """The core's client dbm_maschine_mk2 is the driver's external midiproc (autoconnect: the
        device => in_1, out_1 => its zmip); the zmip reaches the chains while it runs"""
        driver = self.driver
        self.assertEqual(self.jack_notes.enabled, ["dbm_maschine_mk2"])
        self.assertTrue(driver.has_external_midiproc())
        self.assertEqual(driver.midiproc_jackname, "dbm_maschine_mk2")
        self.assertTrue(driver.jack_notes_on)
        self.assertTrue(wait_for(lambda: driver.jack_notes_routed), "Its ports are there")
        self.assertFalse(driver.unroute_from_chains, "The device's notes reach the chains")
        self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0)

    def test_client_gone_and_back(self):
        """The client's ports go (a restart of the controller, the JACK server gone): the zmip only
        to the driver (the device comes to it directly then); back: routed again"""
        driver = self.driver
        self.assertTrue(wait_for(lambda: driver.jack_notes_routed))
        self.jack_notes.running = False
        try:
            self.assertTrue(wait_for(lambda: not driver.jack_notes_routed))
            self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0xFFFF)
            self.assertTrue(driver.midi_event(b"\xB0\x01\x40"), "The device's MIDI: the driver's")
        finally:
            self.jack_notes.running = True
        self.assertTrue(wait_for(lambda: driver.jack_notes_routed))
        self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0)

    def test_pads_are_left_to_zynthian(self):
        """The zmip's notes (the note input's out_1): zynthian routes them (midi_event False), the
        driver only notes them as playing (the pad lights) and sends nothing"""
        bridge = self.driver.bridge
        self.assertTrue(wait_for(lambda: self.driver.jack_notes_routed))
        self.assertEqual(bridge.note_inputs[0].filters, ["80????", "90????"], "The Mk2's note input: notes on channel 1")
        played = zynstubs.translate_note(bridge, b"\x90\x24\x50")
        self.assertIsNotNone(played, "The core lets the first pad through")
        # (out_1 has the translated note)
        self.assertFalse(self.driver.midi_event(bytes(played)))
        self.assertTrue(wait_for(lambda: bridge.reporter.last_values.get("/track/0/playingnotes", "").endswith(":80")),
                        "The pad lights (the cursor track's playing notes)")
        self.assertFalse(self.driver.midi_event(bytes([0x80, played[1], 0])))
        self.assertFalse(self.driver.midi_event(b"\xB0\x01\x40"), "Also the other MIDI (zynthian's MIDI learn)")
        self.assertEqual(self.zyncore.ui_sent, [], "No note through the UI zmip")

    def test_stopped_controller_takes_the_device_back(self):
        """Asleep (the core's client is gone): the zmip only to the driver again, the device's MIDI
        for the core; awake, routed again"""
        self.assertTrue(wait_for(lambda: self.driver.jack_notes_routed))
        self.driver.midi_event(b"\x90\x26\x64")
        self.driver.sleep_on()
        self.assertTrue(wait_for(lambda: self.driver.bridge is None))
        self.assertFalse(self.driver.jack_notes_on)
        self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0xFFFF)
        self.assertTrue(self.driver.unroute_from_chains)
        self.assertEqual(self.driver.model.playing_notes, {}, "No playing notes left")
        self.assertTrue(self.driver.midi_event(b"\x90\x26\x64"), "The device's MIDI: the driver's")
        self.driver.sleep_off()
        self.assertTrue(wait_for(lambda: self.driver.jack_notes_routed))
        self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0)

    def test_end_leaves_the_zmip_to_the_manager(self):
        """The driver's end doesn't take the zmip from the chains (the ctrldev manager restores it)
        and forgets its external midiproc without terminating anything"""
        self.assertTrue(wait_for(lambda: self.driver.jack_notes_routed))
        self.driver.end()
        self.assertEqual(self.zyncore.ui_chans[IDEV_IN], 0)
        self.assertIsNone(self.driver.midiproc)
        self.assertIsNone(self.driver.midiproc_jackname)
        self.driver.init()
        self.assertTrue(wait_for(lambda: self.driver.bridge is not None))

    def test_cost_of_a_note(self):
        """The Python part of the note path (midi_event: the playing notes): reported, not asserted
        (machine dependent)."""
        self.assertTrue(wait_for(lambda: self.driver.jack_notes_routed))
        n = 2000
        start = time.perf_counter()
        for i in range(n):
            self.driver.midi_event(bytes([0x90, 0x24, 100]))
            self.driver.midi_event(bytes([0x80, 0x24, 0]))
        per_note = (time.perf_counter() - start) / (2 * n) * 1e6
        print(f"\nmidi_event of a pad note: {per_note:.1f} µs", file=sys.stderr)
        self.assertLess(per_note, 1000)


if __name__ == "__main__":
    unittest.main()
