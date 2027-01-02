#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# Base class of the DrivenByMoss drivers: a controller run by the DrivenByMoss core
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

# The ctrldev manager skips the modules whose names start with "zynthian_ctrldev_base",
# so this module is not a driver itself. Each controller has a thin module with a subclass
# which sets dev_ids, dbm_controller_id and the names (zynthian_ctrldev_dbm_*.py).
#
# Threads: all calls into the core (dbm_*) run on the driver's tick thread. midi_event (the
# state manager's fast thread) only queues the MIDI; get_state, set_state, sleep_on/off and the
# signal callbacks (refresh) only set flags or cached values which the tick thread uses. The
# core's commands therefore change zynthian's mixer from the tick thread, as the stock drivers
# do from the fast thread. The settings for zynthian's UI (get_settings, set_setting,
# settings_revision; zynthian-ui's docs/controller-settings.md) are a cached copy which the
# tick thread keeps up to date; set_setting queues the value for the tick thread.
#
# In-process devices (hid_ids, the Maschines): zynthian's ctrldev manager loads the driver
# without a MIDI port (idev_in None) when the HID device is there; the core drives it itself
# (device_transport: libdbm_nihost, its own reading thread, hello and gone, the LEDs and displays
# after each tick).
#
# The notes: the core plays them itself, in real time, through its JACK note input
# (dbm_zynthian/jack_notes.py: the client dbm_<model>, opened when the controller starts). The
# controller's input comes from its in_1 then (the tick thread polls it every few ms for the
# LEDs). On a MIDI device the client is the driver's midiproc (set_external_midiproc): autoconnect
# connects the device to its in_1 and its out_1 to the device's zmip; while the client's ports are
# there the driver routes the zmip to the chains (sync_jack_notes), which get the notes as any
# keyboard's (the device's settings: active chain or MULTI, MPE, filters). The zmip's MIDI is the
# note input's then: midi_event only keeps the playing notes (the pads light from them) and leaves
# it to zynthian. Without the client (the controller asleep, JACK gone) the device's MIDI comes to
# the zmip directly, kept from the chains, and the driver gives it to the core. In-process devices
# have no MIDI port: their client's out_1 is a MIDI input device of its own (the ctrldev manager
# passes its MIDI to note_port_event).

import os
import logging
from time import monotonic
from queue import SimpleQueue, Empty
from threading import Thread, Event, Lock

# Zynthian specific modules
import zynautoconnect
from zyncoder.zyncore import lib_zyncore
from zyngine.zynthian_signal_manager import zynsigman
from zyngine.ctrldev.zynthian_ctrldev_base import zynthian_ctrldev_base
from zyngine import zynthian_ctrl_paging as paging
from zyngine.ctrldev.dbm_zynthian.bridge import ZynBridge
from zyngine.ctrldev.dbm_zynthian.add_chain import AddChainUI
from zyngine.ctrldev.dbm_zynthian.browser import BrowserUI
from zyngine.ctrldev.dbm_zynthian.model import ZynthianModel
from zyngine.ctrldev.dbm_zynthian.views import ViewsUI
from zyngine.ctrldev.dbm_zynthian import jack_notes

# ------------------------------------------------------------------------------------------------------------------
# DrivenByMoss control device base class
# ------------------------------------------------------------------------------------------------------------------

# The tick of the core (doc/HOST_BRIDGE_GUIDE.md §1: every 30 ms)
TICK_SECONDS = 0.03

# How often the document settings are read for get_state
DOCUMENT_CACHE_SECONDS = 1.0

# How often the settings are asked for while the core has none yet (its startup delay)
SETTINGS_RETRY_SECONDS = 0.5

# How often the core reads the controller's input between the ticks (dbm_poll_devices: its JACK
# note input's in_1, an in-process device) for snappy LEDs
POLL_SECONDS = 0.004

# The largest message dev_send_midi_event takes: the ring buffer of a zmop has 16384 bytes
# (JACK_MIDI_BUFFER_SIZE in zynmidirouter.h), of which 16383 can be used
MAX_MIDI_OUT_BYTES = 16383


DEVICE_VAR_PREFIX = "ZYNTHIAN_DBM_DEVICE_"


def device_ids_override(model):
    """The device IDs of a driver from the environment, None if not set: $ZYNTHIAN_DBM_DEVICE_<MODEL>
    (the driver module's model, upper-cased: ZYNTHIAN_DBM_DEVICE_MASCHINE_JAM), a comma-separated list
    of zynthian device IDs, e.g. a simulator's ports"""
    value = os.environ.get(DEVICE_VAR_PREFIX + model.upper(), "").strip()
    if value:
        return [part.strip() for part in value.split(",") if part.strip()]
    return None


def launcher_palette():
    """The colors of the MIDI channels (zynthian_gui_config.LAUNCHER_COLOUR) as "#RRGGBB"."""
    try:
        from zyngui import zynthian_gui_config
        return [colour["rgb"] for colour in zynthian_gui_config.LAUNCHER_COLOUR[:16]]
    except Exception:
        return []


class zynthian_ctrldev_base_dbm(zynthian_ctrldev_base):

    dev_ids = []
    dbm_controller_id = None    # The UUID of the controller in the core (dbm_list_controllers)
    # The device's MIDI only to the driver while the controller doesn't run; the instance's flag
    # is False while the core's note input is interposed (route_notes)
    unroute_from_chains = True
    autoload_flag = False       # The subclasses decide
    replaces_dev_ids = []       # The device IDs of the device's other ports whose drivers this one replaces
    with_vu = True              # Report the peak meters of the mixer strips
    browse_add_chain = False    # The "+" track also browses the Add Chain view (dbm_zynthian/add_chain.py)
    # In-process (doc/ZYNTHIAN_INTEGRATION.md §10): the (vendor, product) USB ids of the HID
    # device which the core drives itself (device_transport). zynthian's ctrldev manager loads
    # such a driver with idev_in None when the device is there.
    hid_ids = []
    # The controllers the device pages at once, announced while the driver runs
    # (zynthian_ctrl_paging.announce: zynthian's screens show the window of 8); None: zynthian's
    # own paging
    ctrl_paging = None

    def __init_subclass__(cls, **kwargs):
        """A driver's dev_ids from the environment (device_ids_override), if set"""
        super().__init_subclass__(**kwargs)
        prefix = "zynthian_ctrldev_dbm_"
        if cls.__name__.startswith(prefix):
            ids = device_ids_override(cls.__name__[len(prefix):])
            if ids:
                logging.info(f"[{cls.__name__}] device IDs from the environment: {ids}")
                cls.dev_ids = ids

    def __init__(self, state_manager, idev_in, idev_out=None):
        super().__init__(state_manager, idev_in, idev_out)
        self.model = ZynthianModel(self.chain_manager, palette=launcher_palette(), with_vu=self.with_vu,
                                   zynseq=self.zynseq)
        self.bridge = None
        self.thread = None
        self.midi_queue = SimpleQueue()
        self.wake = Event()
        self.exit_flag = False
        self.sleeping = False
        self.dump_requested = False
        self.document = None            # The core's document settings (cached for get_state)
        self.pending_document = None    # Document settings to apply (set_state)
        self.start_failed = False
        self._oversize_logged = False
        # The settings for zynthian's UI (get_settings, set_setting, settings_revision)
        self.settings_revision = 0
        self._settings = []             # dicts, replaced as a whole (read from any thread)
        self._setting_states = {}       # ID -> (visible, enabled), from take_setting_states
        self._settings_lock = Lock()
        self._settings_queue = []       # (ID, value) set by the UI, for the tick thread
        self._settings_asked = 0.0
        # In-process: the core drives the HID device
        self.in_process = idev_in is None and bool(self.hid_ids)
        # The core's JACK note input (jack_notes.py): its client, whether the core enabled it, and
        # whether its ports are there (the zmip routed to the chains)
        self.jack_note_client = jack_notes.client_name(self.__class__.__name__)
        self.jack_note_port = f"{self.jack_note_client}:{jack_notes.OUT_PORT}"
        self.jack_notes_on = False
        self.jack_notes_routed = False
        # The core's browser shows zynthian's preset view (CUIAs)
        self.model.browser.ui = BrowserUI(state_manager)
        self.model.browser.add_chain.ui = AddChainUI(state_manager)
        self.model.browse_add_chain = self.browse_add_chain
        # The controller's views show zynthian's screens (CUIAs)
        self.model.views.ui = ViewsUI(state_manager)
        # The ZS3s as the host's snapshots (read from the state manager, changed by CUIAs)
        self.model.zs3_snapshots.state_manager = state_manager
        # The "add chain" track opens zynthian's Add Chain view (model.py)
        self.model.send_cuia = state_manager.send_cuia

    @classmethod
    def get_config_dir(cls):
        """The folder of the core's controller configurations (DrivenByMoss-<model>.config)."""
        return os.environ.get("ZYNTHIAN_CONFIG_DIR", "/zynthian/config") + "/ctrldev/dbm"

    @classmethod
    def get_app_version(cls):
        return "zynthian"

    # ---------------------------------------------------------------------------
    # Driver life cycle (called by the ctrldev manager)
    # ---------------------------------------------------------------------------

    def init(self):
        # Before the core talks to the device: no second driver on another port of it
        self.unload_replaced_drivers()
        if self.idev is not None:
            # The core's note input between the device and its zmip, while its client is there
            self.set_external_midiproc(self.jack_note_client)
        # Registers the chain and snapshot signals, which call refresh
        super().init()
        if self.ctrl_paging:
            paging.announce(self, self.ctrl_paging)
        self.exit_flag = False
        self.thread = Thread(target=self.run, args=())
        self.thread.name = f"dbm {self.get_driver_name()}"
        self.thread.daemon = True
        self.thread.start()

    def end(self):
        self.exit_flag = True
        self.wake.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(5)
        self.thread = None
        paging.withdraw(self)
        super().end()

    def unload_replaced_drivers(self):
        """A device with ports for more than one driver (the Launchpads: zynthian's own driver
        on the DAW port, DrivenByMoss on the MIDI port) can only have one of them: loading this
        driver unloads the other one, of the same device (the part of the uid before "/"), as
        "disabled", so that the ZS3 and snapshots keep the choice (doc/ZYNTHIAN_PLAN.md §7b)."""
        if not self.replaces_dev_ids:
            return
        manager = getattr(self.state_manager, "ctrldev_manager", None)
        uid = zynautoconnect.get_midi_in_uid(self.idev)
        if manager is None or not uid or "/" not in uid:
            return
        device = uid.split("/", 1)[0]
        for izmip, driver in list(manager.drivers.items()):
            other = zynautoconnect.get_midi_in_uid(izmip)
            if izmip == self.idev or not other or "/" not in other:
                continue
            other_device, dev_id = other.split("/", 1)
            if other_device == device and dev_id in self.replaces_dev_ids:
                logging.info(f"[{self.__class__.__name__}] Unloading '{driver.get_driver_name()}' on '{dev_id}': "
                             f"DrivenByMoss runs the device")
                manager.unload_driver(izmip, True)

    def refresh(self):
        """Chains added, removed or moved, a snapshot loaded: report everything again."""
        super().refresh()
        self.dump_requested = True
        self.wake.set()

    def midi_event(self, ev):
        """MIDI of the device's zmip (fast thread). While the core's note input is interposed, it is
        the note input's: only kept as playing notes (the pads light), zynthian routes it (False).
        Else the device's own: queued for the core (tick thread)."""
        if self.jack_notes_routed:
            self.note_port_event(ev)
            return False
        # Words of a SysEx which zynmidi_read takes for events have no status byte (§9 Z4)
        if ev and ev[0] >= 0x80:
            self.midi_queue.put(bytes(ev))
            self.wake.set()
        return True

    # ---------------------------------------------------------------------------
    # The notes: the core's JACK note input (jack_notes.py)
    # ---------------------------------------------------------------------------

    def note_port_event(self, ev):
        """MIDI of the note input's out_1 (the zmip's, or for an in-process device its own device's,
        from the ctrldev manager): the notes are kept as playing (the pads light from them)."""
        if len(ev) >= 3 and ev[0] & 0xE0 == 0x80:
            self.model.note_played(ev[0], ev[1], ev[2])

    def sync_jack_notes(self, app):
        """The tick thread: the zmip to the chains while the client's ports are there (it opens with
        the controller's start, closes on a restart or when the JACK server goes), else to the
        driver (the device's MIDI, connected to the zmip directly then)."""
        running = self.jack_notes_on and bool(jack_notes.ports(app))
        if running != self.jack_notes_routed:
            self.jack_notes_routed = running
            if not running:
                self.model.playing_notes.clear()
            if not self.exit_flag:
                self.route_notes(running)

    def stop_jack_notes(self):
        """The controller stops (its client with it): the device's MIDI only to the driver again,
        unless the driver ends (the ctrldev manager restores the zmip)."""
        self.jack_notes_on = False
        if self.jack_notes_routed:
            self.jack_notes_routed = False
            if not self.exit_flag:
                self.route_notes(False)
        self.model.playing_notes.clear()

    def route_notes(self, on):
        """The zmip to the chains (on: it gets the note input's notes) or only to the driver (the
        device's own MIDI). Nothing for an in-process device: its client's out_1 is a device of
        its own."""
        if self.idev is None:
            return
        self.unroute_from_chains = not on
        lib_zyncore.zmip_set_ui_midi_chans(self.idev, 0 if on else 0xFFFF)
        zynautoconnect.request_midi_connect()

    def light_off(self):
        """The core owns the LEDs; sleep_on stops the controller instead."""
        pass

    def sleep_on(self):
        """Power save: stop the controller (the core switches its LEDs off)."""
        self.sleeping = True
        self.wake.set()

    def sleep_off(self):
        """Wake up: start the controller again, with the document settings it had."""
        self.sleeping = False
        self.wake.set()

    def get_state(self):
        """The core's document settings belong to the snapshot. zynthian stores driver states
        per ZS3, so every ZS3 gets the current settings; only a snapshot load restores them."""
        if self.document:
            return {"dbm_document": self.document}
        return {}

    def set_state(self, state):
        """Restore the document settings when a snapshot is loaded (load_snapshot recalls its
        first ZS3 while it is busy with "load snapshot"); recalling a ZS3 leaves them as they are."""
        document = state.get("dbm_document") if state else None
        if document is None or not self.is_loading_snapshot():
            return
        self.pending_document = document
        self.document = document
        self.wake.set()

    def is_loading_snapshot(self):
        try:
            return self.state_manager.is_busy("load snapshot")
        except AttributeError:
            return True

    def is_zynthian_busy(self):
        """True while zynthian is busy (loading or saving a snapshot, …). The tick thread then
        doesn't call into the core: the core's reports read zynseq, whose scene and phrase lists
        are replaced while a snapshot loads, and reading them meanwhile crashed zynseq
        (SequenceManager::getSequence, seen on the Duet). The controller freezes for that time;
        its MIDI stays queued."""
        try:
            return bool(self.state_manager.is_busy())
        except AttributeError:
            return False

    # ---------------------------------------------------------------------------
    # The tick thread: the only thread which calls into the core
    # ---------------------------------------------------------------------------

    def run(self):
        try:
            self.loop()
        except Exception as e:
            logging.exception(f"[{self.__class__.__name__}] {e}")
        finally:
            self.stop_bridge()

    def loop(self):
        start = 0.0
        last_document = 0.0
        while not self.exit_flag:
            if self.sleeping or self.start_failed:
                self.stop_bridge()
                self.drain_midi()
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            if self.is_zynthian_busy():
                # No call into the core (its reports read zynseq) while zynthian is busy
                self.wake.wait(TICK_SECONDS)
                self.wake.clear()
                continue
            if self.bridge is None:
                if not self.start_bridge():
                    continue
                start = last_document = monotonic()
            self.wait_tick()
            if self.is_zynthian_busy():
                continue
            self.step((monotonic() - start) * 1000.0)
            now = monotonic()
            if now - last_document >= DOCUMENT_CACHE_SECONDS:
                last_document = now
                self.document = self.bridge.app.get_formatted_document_settings()

    def wait_tick(self):
        """Until the next tick (or a wake-up): meanwhile the core reads the controller's input every
        few ms when it reads it itself (its JACK note input, an in-process device)."""
        if not (self.jack_notes_on or self.in_process):
            self.wake.wait(TICK_SECONDS)
            self.wake.clear()
            return
        end = monotonic() + TICK_SECONDS
        while not self.exit_flag:
            left = end - monotonic()
            if left <= 0 or self.wake.wait(min(POLL_SECONDS, left)):
                break
            if self.is_zynthian_busy():
                continue
            try:
                self.bridge.app.poll_devices()
            except Exception as e:
                logging.error(f"[{self.__class__.__name__}] dbm_poll_devices: {e}")
                break
        self.wake.clear()

    def start_bridge(self):
        """Create and start the controller; False if the core can't run it."""
        config_dir = self.get_config_dir()
        try:
            os.makedirs(config_dir, exist_ok=True)
            bridge = self.bridge_class()(self.model, self.dbm_controller_id, config_dir, self.get_app_version(),
                                         midi_sink=self.send_midi, jack_note_client=self.jack_note_client)
            # An in-process device: the core drives it
            bridge.device_transport = self.in_process
            self.configure_bridge(bridge)
            bridge.start()
        except Exception as e:
            logging.error(f"[{self.__class__.__name__}] Can't start DrivenByMoss controller {self.dbm_controller_id}: {e}")
            self.start_failed = True
            return False
        self.jack_notes_on = bridge.jack_notes_enabled
        self.bridge = bridge
        if self.pending_document is None and self.document:
            # After sleep: the settings the controller had
            self.pending_document = self.document
        logging.info(f"[{self.__class__.__name__}] Started DrivenByMoss controller {self.dbm_controller_id}")
        return True

    def bridge_class(self):
        """The bridge's class: ZynBridge (a virtual device's driver: one with its surface's callbacks)"""
        return ZynBridge

    def configure_bridge(self, bridge):
        """The bridge before its start (a virtual device's driver: its device, a virtual note input)"""

    def stop_bridge(self):
        self.stop_jack_notes()
        if self.bridge is not None:
            try:
                self.document = self.bridge.app.get_formatted_document_settings()
            except Exception:
                pass
            try:
                self.bridge.close()
            except Exception as e:
                logging.error(f"[{self.__class__.__name__}] Error while stopping the controller: {e}")
            self.bridge = None
        self.clear_settings()

    def drain_midi(self):
        messages = []
        while True:
            try:
                messages.append(self.midi_queue.get_nowait())
            except Empty:
                return messages

    def step(self, now_ms):
        """One pass of the loop at now_ms (ms since the controller started)."""
        bridge = self.bridge
        if self.pending_document is not None:
            document, self.pending_document = self.pending_document, None
            bridge.app.set_formatted_document_settings(document)
        if self.dump_requested:
            self.dump_requested = False
            bridge.reporter.request_dump()
        for data in self.drain_midi():
            bridge.receive(data)
        bridge.tick(now_ms)
        for message in bridge.take_notifications():
            zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_MESSAGE, message=message)
        self.sync_settings(bridge.app)
        self.sync_jack_notes(bridge.app)

    # ---------------------------------------------------------------------------
    # The settings for zynthian's UI (zynthian-ui: docs/controller-settings.md). The UI looks for
    # get_settings, set_setting and settings_revision on the drivers; it may call them from any
    # thread. The core's settings (global and document) are cached as dicts with id, scope, kind,
    # category, label, default, value, extra (an enum's options, an integer's min and max, a
    # signal's button text), visible and enabled.
    # ---------------------------------------------------------------------------

    def get_settings(self):
        """The settings of the running controller (empty while it doesn't run). Don't change them."""
        return self._settings

    def set_setting(self, setting_id, value):
        """Set a setting (a signal: any value presses its button). The tick thread passes it to
        the core; the cached value changes at once. False while the controller doesn't run."""
        setting_id = int(setting_id)
        value = "" if value is None else str(value)
        with self._settings_lock:
            if self.bridge is None:
                return False
            self._settings_queue.append((setting_id, value))
            settings = [dict(s, value=value) if s["id"] == setting_id and s["kind"] != "signal" else s
                        for s in self._settings]
            self._publish_settings(settings)
        self.wake.set()
        return True

    def _publish_settings(self, settings):
        """Replace the cached settings, bump the revision if they changed (lock held)."""
        if settings != self._settings:
            self._settings = settings
            self.settings_revision += 1

    def clear_settings(self):
        with self._settings_lock:
            self._settings_queue = []
            self._setting_states = {}
            self._settings_asked = 0.0
            self._publish_settings([])

    def sync_settings(self, app):
        """The tick thread: the UI's changes to the core, the controller's changes and the
        visibility and enabled states to the cache."""
        with self._settings_lock:
            queued, self._settings_queue = self._settings_queue, []
            for setting_id, value in queued:
                app.set_setting(setting_id, value)
            changes = app.take_setting_changes()
            states = app.take_setting_states()
            for state in states:
                self._setting_states[state.id] = (state.visible, state.enabled)
            now = monotonic()
            # Read them all again after the UI's changes (a signal may reset others, e.g. Push's
            # display colours) and until the core has some (it creates them after its startup delay)
            reload = bool(queued) or (not self._settings and now - self._settings_asked >= SETTINGS_RETRY_SECONDS)
            if not (reload or changes or states):
                return
            if reload:
                self._settings_asked = now
                settings = [{"id": s.id, "scope": s.scope, "kind": s.kind, "category": s.category,
                             "label": s.label, "default": s.default_value, "value": s.value,
                             "extra": list(s.extra)} for s in app.get_settings()]
            else:
                settings = [dict(s) for s in self._settings]
            values = dict(changes)
            for s in settings:
                if s["id"] in values:
                    s["value"] = values[s["id"]]
                s["visible"], s["enabled"] = self._setting_states.get(s["id"], (True, True))
            self._publish_settings(settings)
        if queued:
            # A document setting changed: into the next get_state at once
            self.document = app.get_formatted_document_settings()

    # ---------------------------------------------------------------------------
    # The core's callbacks (on the tick thread, during a call into the core)
    # ---------------------------------------------------------------------------

    def send_midi(self, data):
        """MIDI from the core to the device."""
        if self.idev_out is None:
            return
        if len(data) > MAX_MIDI_OUT_BYTES:
            if not self._oversize_logged:
                self._oversize_logged = True
                logging.warning(f"[{self.__class__.__name__}] MIDI message of {len(data)} bytes dropped (max. {MAX_MIDI_OUT_BYTES})")
            return
        data = bytes(data)
        lib_zyncore.dev_send_midi_event(self.idev_out, data, len(data))

# ------------------------------------------------------------------------------------------------------------------
