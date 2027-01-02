# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Control Device Manager Class
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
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

from zynconf import zynthian_paths
import os
import sys
import glob
import types
import logging
import importlib
import traceback
from pathlib import Path
from time import monotonic

# Zynthian specific modules
import zynautoconnect
from zyngui import zynthian_gui_config
from zyncoder.zyncore import lib_zyncore

# SysEx Identity Request (Universal Non-Realtime, General Information), to any device ID
SYSEX_ID_REQUEST = bytes.fromhex("F0 7E 7F 06 01 F7")
IDENTITY_RETRY_SECS = 5  # Least time between identity requests to a device that has not answered

# TODO! GET TO WORK DYNAMIC MODULE LOADING
DRIVER_DEVELOPMENT = False
#DRIVER_DEVELOPMENT = True

# ------------------------------------------------------------------------------
# More driver folders
# ------------------------------------------------------------------------------
# $ZYNTHIAN_CTRLDEV_PATH: folders (separated by ":") with drivers that are not in
# zyngine/ctrldev, e.g. a driver package's own folder or a development checkout.
# They become part of the package zyngine.ctrldev, so their modules (and helper
# packages in them) import as if they were in zyngine/ctrldev. Scanned after
# zyngine/ctrldev; a module name that exists there already is not loaded again.

extra_ctrldev_dirs = [d for d in os.environ.get("ZYNTHIAN_CTRLDEV_PATH", "").split(":") if d]


def setup_extra_ctrldev_dirs():
    import zyngine.ctrldev
    for dpath in extra_ctrldev_dirs:
        if not os.path.isdir(dpath):
            logging.warning(f"Driver folder '{dpath}' in ZYNTHIAN_CTRLDEV_PATH doesn't exist")
        elif dpath not in zyngine.ctrldev.__path__:
            zyngine.ctrldev.__path__.append(dpath)


setup_extra_ctrldev_dirs()

# ------------------------------------------------------------------------------
# HID drivers
# ------------------------------------------------------------------------------
# A driver class with hid_ids = [(vendor_id, product_id), ...] drives a USB HID
# device itself (over hidraw), without a MIDI port: it is loaded with
# idev_in = idev_out = None when such a device is there (update_hid_drivers, on
# the autoconnect thread's hardware check), kept in hid_drivers by the uid
# "HID:vvvv:pppp" (for the state of the snapshots), and stays loaded when the
# device goes away (it handles absence and replugs itself). E.g. the
# DrivenByMoss Maschine drivers, which have no MIDI ports on Linux.

hidraw_sysfs_root = "/sys/class/hidraw"


def find_hid_ids(sysfs_root=None):
    """The (vendor_id, product_id) of the hidraw devices (HID_ID of their uevent)"""
    ids = set()
    for uevent in glob.glob(f"{sysfs_root or hidraw_sysfs_root}/hidraw*/device/uevent"):
        try:
            with open(uevent) as f:
                for line in f:
                    if line.startswith("HID_ID="):
                        _bus, vendor, product = line.strip()[7:].split(":")
                        ids.add((int(vendor, 16), int(product, 16)))
                        break
        except (OSError, ValueError):
            pass
    return ids


def hid_uid(vendor_id, product_id):
    return f"HID:{vendor_id:04x}:{product_id:04x}"

# ------------------------------------------------------------------------------
# Zynthian Control Device Manager Class
# ------------------------------------------------------------------------------


class zynthian_ctrldev_manager():

    ctrldev_path_base = zynthian_paths.ui_dir + "/zyngine"
    ctrldev_dirnames = ["ctrldev_user", "ctrldev"]
    # User drivers, imported as package "zyngine.ctrldev_user" (see setup_user_package)
    ctrldev_user_dpath = f"{zynthian_paths.my_data_dir}/ctrldev"

    # Function to initialise class
    def __init__(self, state_manager):
        """Initialise ctrldev_manager

        state_manager : State manager object
        """

        self.state_manager = state_manager
        self.driver_classes = {}  # Dictionary of driver classes indexed by module name
        self.available_drivers = {}  # Dictionary of lists of available driver classes indexed by device ID
        self.drivers = {}  # Map of device driver instances indexed by zmip
        self.hid_drivers = {}  # Map of HID driver instances (no zmip) indexed by uid ("HID:vvvv:pppp")
        self.disabled_devices = []  # List of device uid disabled from loading driver
        self.sysex_drivers = []  # List of (SysEx identity prefix, driver class)
        self.identities = {}  # SysEx identity of the device on each zmip (bytes from the manufacturer ID to the version), indexed by zmip
        self.identity_asked = {}  # Time of the last identity request to each zmip, indexed by zmip
        self.identity_replies = {}  # Last identity reply (whole SysEx message) from each zmip, indexed by zmip
        self.update_available_drivers()

    @classmethod
    def setup_user_package(cls):
        """Register package "zyngine.ctrldev_user" with the user drivers directory.
        It was a symlink in zyngine to that directory, created only once, and removed
        by the software update ("git clean"), so the user drivers weren't loaded anymore."""
        pkg_name = "zyngine.ctrldev_user"
        if pkg_name in sys.modules:
            return
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [cls.ctrldev_user_dpath]
        pkg.__package__ = pkg_name
        sys.modules[pkg_name] = pkg
        setattr(sys.modules["zyngine"], "ctrldev_user", pkg)

    # The packages of the optional DrivenByMoss drivers (zynthian_ctrldev_dbm_*)
    DBM_PACKAGES = ("drivenbymoss", "dbm_host")

    @classmethod
    def log_driver_import_error(cls, module_name, e, reported):
        """Log why a driver module couldn't be imported. A missing DrivenByMoss package (optional) is
        one INFO line for all dbm drivers; a DrivenByMoss protocol mismatch is logged once by
        dbm_zynthian itself. Other errors, also those inside an installed DrivenByMoss, are errors."""

        if isinstance(e, ModuleNotFoundError) and e.name in cls.DBM_PACKAGES:
            if "dbm_missing" not in reported:
                reported.add("dbm_missing")
                logging.info("DrivenByMoss drivers not loaded: drivenbymoss not installed")
            logging.debug(f"Skipped ctrldev driver module '{module_name}' => {e}")
        elif type(e).__name__ == "DbmProtocolError":
            logging.debug(f"Skipped ctrldev driver module '{module_name}' => {e}")
        else:
            logging.error(f"Can't load ctrldev driver module '{module_name}' => {e}")

    def update_available_drivers(self, reload_modules=False):
        """Update map of available driver names"""

        self.available_drivers = {"*": []}
        self.sysex_drivers = []
        if reload_modules:
            self.driver_classes = {}

        self.setup_user_package()
        reported = set()

        # Find and load new driver modules
        for dirname in self.ctrldev_dirnames:
            if dirname == "ctrldev_user":
                dpaths = [self.ctrldev_user_dpath]
            else:
                dpaths = [f"{self.ctrldev_path_base}/{dirname}"]
            if dirname == "ctrldev":
                dpaths += extra_ctrldev_dirs
            module_paths = [module_path for dpath in dpaths for module_path in glob.glob(f"{dpath}/*.py")]
            for module_path in module_paths:
                module_name = Path(module_path).stem
                if not module_name.startswith("__") and not module_name.startswith("zynthian_ctrldev_base") and module_name not in self.driver_classes:
                    try:
                        #spec = importlib.util.spec_from_file_location(module_name, module_path)
                        #module = importlib.util.module_from_spec(spec)
                        #spec.loader.exec_module(module)
                        module = importlib.import_module(f"zyngine.{dirname}.{module_name}")
                        if reload_modules:
                            module = importlib.reload(module)
                    except Exception as e:
                        self.log_driver_import_error(module_name, e, reported)
                        continue
                    try:
                        self.driver_classes[module_name] = getattr(module, module_name)
                        logging.debug(f"Loaded ctrldev driver class '{module_name}'")
                    except:
                        logging.error(f"Ctrldev driver class '{module_name}' not found in module '{module_name}'")

        # Regenerate available drivers dict
        for module_name, driver_class in self.driver_classes.items():
            for dev_id in driver_class.dev_ids:
                logging.info(f"Found ctrldev driver '{module_name}' for devices with ID '{dev_id}'")
                if dev_id in self.available_drivers:
                    self.available_drivers[dev_id].append(driver_class)
                else:
                    self.available_drivers[dev_id] = [driver_class]
            for sysex_id in getattr(driver_class, "sysex_ids", []):
                if not isinstance(sysex_id, bytes):
                    logging.error(f"SysEx identity {sysex_id!r} in ctrldev driver '{module_name}' is not bytes")
                    continue
                logging.info(f"Found ctrldev driver '{module_name}' for devices with SysEx identity '{sysex_id.hex(' ')}'")
                self.sysex_drivers.append((sysex_id, driver_class))

    # --------------------------------------------------------------------------
    # SysEx device identity
    # --------------------------------------------------------------------------

    @staticmethod
    def is_external(izmip):
        """True if izmip is a device port (not the sequencer or another internal port)"""

        try:
            return izmip is not None and 0 <= izmip < lib_zyncore.zmip_get_seq_index()
        except Exception:
            return False

    def request_identity(self, izmip, force=False):
        """Ask the device on a port for its SysEx identity. Its reply (handled by midi_event) may
        autoload a driver. Called when it is needed (a new device without a driver for its ID, the
        MIDI input menu), never periodically.

        izmip : Index of zmip
        force : True to ask even if the identity is known or was asked for recently
        returns : True if the request was sent
        """

        if not self.is_external(izmip):
            return False
        if not force:
            if izmip in self.identities:
                return False
            if izmip in self.identity_asked and monotonic() < self.identity_asked[izmip] + IDENTITY_RETRY_SECS:
                return False
        izmop = zynautoconnect.dev_in_2_dev_out(izmip)
        if izmop is None:
            return False
        self.identity_asked[izmip] = monotonic()
        try:
            lib_zyncore.dev_send_midi_event(izmop, SYSEX_ID_REQUEST, len(SYSEX_ID_REQUEST))
        except Exception as e:
            logging.warning(f"Can't send identity request to MIDI device {izmip} => {e}")
            return False
        return True

    def forget_identity(self, izmip):
        """Forget the identity of the device on a port (disconnected)"""

        self.identities.pop(izmip, None)
        self.identity_asked.pop(izmip, None)
        self.identity_replies.pop(izmip, None)

    def get_identity(self, izmip):
        """Get the SysEx identity of the device on a port

        returns : bytes from the manufacturer ID to the version, or None if unknown
        """

        return self.identities.get(izmip)

    def get_identity_reply(self, izmip):
        """Get the last identity reply from the device on a port: the whole SysEx message (its byte 2
        is the device ID, which some devices set to their MIDI channel), or None if none came"""

        return self.identity_replies.get(izmip)

    def get_identity_str(self, izmip):
        """Get the SysEx identity of the device on a port as text, or None if unknown"""

        identity = self.identities.get(izmip)
        if identity is None:
            return None
        n = 3 if identity[0] == 0 else 1
        manufacturer = identity[:n].hex(" ").upper()
        rest = identity[n:]
        return (f"manufacturer {manufacturer}, family {rest[0:2].hex(' ').upper()}, "
                f"model {rest[2:4].hex(' ').upper()}, version {rest[4:8].hex(' ').upper()}")

    def get_identity_drivers(self, izmip):
        """Get the driver classes matching the SysEx identity of the device on a port"""

        identity = self.identities.get(izmip)
        if identity is None:
            return []
        result = []
        for prefix, driver_class in self.sysex_drivers:
            if identity.startswith(prefix) and driver_class not in result:
                result.append(driver_class)
        return result

    def get_device_drivers(self, izmip):
        """Get the driver classes available for the device on a port: those for its device ID,
        those for its SysEx identity, then the generic ones (external devices only)"""

        result = []
        dev_id = zynautoconnect.get_midi_in_devid(izmip)
        candidates = list(self.available_drivers.get(dev_id, [])) if dev_id != "*" else []
        candidates += self.get_identity_drivers(izmip)
        if self.is_external(izmip):
            candidates += self.available_drivers.get("*", [])
        for driver_class in candidates:
            if driver_class not in result:
                result.append(driver_class)
        return result

    def on_identity(self, izmip, ev):
        """Handle a SysEx identity reply, asked for or not (a device announcing itself at power-on)

        izmip : Index of zmip it came from
        ev : The SysEx message as bytes (F0 7E <device> 06 02 <manufacturer> <family> <model> <version> F7)
        """

        identity = ev[5:-1] if ev[-1] == 0xF7 else ev[5:]
        if len(identity) < 1:
            return
        self.identity_replies[izmip] = ev
        if self.identities.get(izmip) != identity:
            self.identities[izmip] = identity
            logging.info(f"MIDI device {izmip} identity: {self.get_identity_str(izmip)}")
        # Autoload a driver for it, unless one is loaded or the user disabled drivers for it
        if izmip in self.drivers:
            return
        uid = zynautoconnect.get_midi_in_uid(izmip)
        if uid in self.disabled_devices:
            return
        for driver_class in self.get_identity_drivers(izmip):
            if driver_class.get_sysex_autoload():
                self.load_driver(izmip, driver_class.__name__)
                return

    def load_driver(self, izmip, driver_name=None):
        """Loads a device driver

        izmip : Index of zmip to attach driver
        driver_name: Name of driver to load and attach to izmip or None to load first autoload driver
        returns : True if new driver loaded
        """

        if driver_name == "":
            return False

        if DRIVER_DEVELOPMENT:
            self.update_available_drivers()

        # Get ID for the device attached to izmip
        dev_id = zynautoconnect.get_midi_in_devid(izmip)
        uid = zynautoconnect.get_midi_in_uid(izmip)

        driver_class = None
        if driver_name is None:  # Autoload
            if izmip in self.drivers:
                return False  # Don't autoload already loaded driver
            if zynautoconnect.is_dbm_note_port_name(uid):
                return False  # The notes of a DrivenByMoss controller (its driver runs on the device)
            if dev_id != "*":  # Never autoload a generic driver by device ID
                for cls in self.available_drivers.get(dev_id, []):
                    if cls.get_autoload_flag():
                        driver_class = cls
                        break
            if driver_class is None:
                for cls in self.get_identity_drivers(izmip):
                    if cls.get_sysex_autoload():
                        driver_class = cls
                        break
            if driver_class is None:
                # Ask the device who it is: a driver for its identity loads when it answers
                self.request_identity(izmip)
                return False
        else:
            try:
                driver_class = self.driver_classes[driver_name]
            except:
                logging.warning(f"Requested driver {driver_name} is not available")

        if driver_class is None:
            return False

        # If a driver is already loaded for this device ...
        if izmip in self.drivers:
            # If it's the requested driver ...
            if type(self.drivers[izmip]) is driver_class:
                return False
            # Unload the current driver if requested a different one
            else:
                self.unload_driver(izmip)

        # Load requested driver
        izmop = zynautoconnect.dev_in_2_dev_out(izmip)
        try:
            # Create the driver instance
            driver = driver_class(self.state_manager, izmip, izmop)
            # Unroute from chains if driver want it
            if driver.unroute_from_chains:
                if isinstance(driver.unroute_from_chains, bool):
                    lib_zyncore.zmip_set_ui_midi_chans(izmip, 0xFFFF)
                elif isinstance(driver.unroute_from_chains, int):
                    lib_zyncore.zmip_set_ui_midi_chans(izmip, driver.unroute_from_chains)
            else:
                lib_zyncore.zmip_set_ui_midi_chans(izmip, 0)
            # Enable driver's MIDI handler before initializing, so we can manage SysEX responses while initializing!
            self.drivers[izmip] = driver
            # Initialize the driver
            driver.init()
            if uid in self.disabled_devices:
                self.disabled_devices.remove(uid)
            logging.info(f"Loaded ctrldev driver '{driver_class.get_driver_name()}' for '{dev_id}'.")
            return True
        except Exception as e:
            try:
                self.drivers.pop(izmip)
            except:
                pass
            logging.error(f"Can't load ctrldev driver '{driver_class.get_driver_name()}' for '{dev_id}' => {e}")
            logging.exception(traceback.format_exc())
            return False

    def unload_driver(self, izmip, disable=False):
        """Unloads a device driver

        izmip : Index of zmip to detach driver
        disable : True to disable driver for this device (Default: False)
        returns : True if existing driver detached
        """

        # If driver is loaded, unload it!
        if izmip in self.drivers:
            dev_id = zynautoconnect.get_midi_in_devid(izmip)
            uid = zynautoconnect.get_midi_in_uid(izmip)
            # Drop the driver instance from the list
            driver = self.drivers[izmip]
            self.drivers.pop(izmip)
            # Restore route to chains
            if driver.unroute_from_chains:
                lib_zyncore.zmip_set_ui_midi_chans(izmip, 0)
            # Terminate driver instance
            driver.end()
            logging.info(f"Unloaded ctrldev driver '{driver.get_driver_name()}' for '{dev_id}'.")
            if disable and uid not in self.disabled_devices:
                self.disabled_devices.append(uid)
            return True
        return False

    def unload_all_drivers(self):
        for izmip in list(self.drivers):
            self.unload_driver(izmip)
        for uid in list(self.hid_drivers):
            self.unload_hid_driver(uid)

    def update_hid_drivers(self, sysfs_root=None):
        """Load the autoload HID drivers of the HID devices which are there and have none yet
        (nor a disabled one)

        returns : List of uids of the loaded drivers
        """
        classes = [cls for cls in self.driver_classes.values() if getattr(cls, "hid_ids", None) and cls.get_autoload_flag()]
        if not classes:
            return []
        present = find_hid_ids(sysfs_root)
        loaded = []
        for cls in classes:
            for vendor_id, product_id in cls.hid_ids:
                uid = hid_uid(vendor_id, product_id)
                if (vendor_id, product_id) in present and uid not in self.hid_drivers and uid not in self.disabled_devices:
                    if self.load_hid_driver(uid, cls):
                        loaded.append(uid)
        return loaded

    def get_hid_claimed_midi_dev_ids(self):
        """The device IDs of the MIDI ports which the loaded HID drivers keep away from zynthian
        (their attribute hid_claimed_midi_dev_ids, e.g. the device's own USB MIDI port)"""

        claimed = set()
        for driver in self.hid_drivers.values():
            claimed.update(getattr(driver, "hid_claimed_midi_dev_ids", None) or ())
        return claimed

    def load_hid_driver(self, uid, driver_class):
        """Loads a HID driver (without zmip) for the device uid

        returns : True if loaded
        """
        if uid in self.hid_drivers:
            return False
        try:
            driver = driver_class(self.state_manager, None, None)
            self.hid_drivers[uid] = driver
            driver.init()
            if uid in self.disabled_devices:
                self.disabled_devices.remove(uid)
            logging.info(f"Loaded ctrldev driver '{driver_class.get_driver_name()}' for '{uid}'.")
            return True
        except Exception as e:
            self.hid_drivers.pop(uid, None)
            logging.error(f"Can't load ctrldev driver '{driver_class.get_driver_name()}' for '{uid}' => {e}")
            logging.exception(traceback.format_exc())
            return False

    def unload_hid_driver(self, uid, disable=False):
        """Unloads a HID driver

        disable : True to keep it from loading again (until load_hid_driver)
        returns : True if unloaded
        """
        driver = self.hid_drivers.pop(uid, None)
        if disable and uid not in self.disabled_devices:
            self.disabled_devices.append(uid)
        if driver is None:
            return False
        driver.end()
        logging.info(f"Unloaded ctrldev driver '{driver.get_driver_name()}' for '{uid}'.")
        return True

    def is_hid_uid(self, uid):
        return isinstance(uid, str) and uid.startswith("HID:")

    # Virtual devices: a driver whose device is drawn on zynthian's screen (the DBM touch controllers,
    # dbm_sim): no zmip, no USB device; loaded on demand (the UI), under the uid "VIRT:<name>", kept
    # with the HID drivers (their state in the snapshots as theirs)

    @staticmethod
    def virtual_uid(name):
        return f"VIRT:{name}"

    def is_virtual_uid(self, uid):
        return isinstance(uid, str) and uid.startswith("VIRT:")

    def load_virtual_driver(self, name, driver_class, **kwargs):
        """Loads the driver of a virtual device (kwargs to its constructor, e.g. its surface)

        returns : the driver, or None if it couldn't load (or runs already: the running one)
        """
        uid = self.virtual_uid(name)
        if uid in self.hid_drivers:
            return self.hid_drivers[uid]
        try:
            driver = driver_class(self.state_manager, None, None, **kwargs)
            self.hid_drivers[uid] = driver
            driver.init()
            if uid in self.disabled_devices:
                self.disabled_devices.remove(uid)
            logging.info(f"Loaded ctrldev driver '{driver_class.get_driver_name()}' for '{uid}'.")
            return driver
        except Exception as e:
            self.hid_drivers.pop(uid, None)
            logging.error(f"Can't load ctrldev driver '{driver_class.get_driver_name()}' for '{uid}' => {e}")
            logging.exception(traceback.format_exc())
            return None

    def unload_virtual_driver(self, name):
        return self.unload_hid_driver(self.virtual_uid(name))

    def get_disabled_driver(self, uid):
        return uid in self.disabled_devices

    def get_driver_class_name(self, izmip):
        try:
            return self.drivers[izmip].__class__.__name__
        except:
            return ""

    def is_input_device_available_to_chains(self, idev):
        if idev in self.drivers and self.drivers[idev].unroute_from_chains:
            unroute_from_chains = self.drivers[idev].unroute_from_chains
            if (isinstance(unroute_from_chains, bool) and unroute_from_chains) or unroute_from_chains == 0xFFFF:
                return False
        return True

    def get_state_drivers(self):
        state = {}
        for izmip in self.drivers:
            uid = izmip  # in the log if the uid itself fails
            try:
                uid = zynautoconnect.get_midi_in_uid(izmip)
                dstate = self.drivers[izmip].get_state()
                if dstate:
                    state[uid] = dstate
            except Exception as e:
                logging.error(f"Driver error while getting state for '{uid}' => {e}")
        for uid, driver in self.hid_drivers.items():
            try:
                dstate = driver.get_state()
                if dstate:
                    state[uid] = dstate
            except Exception as e:
                logging.error(f"Driver error while getting state for '{uid}' => {e}")
        return state

    def set_state_drivers(self, state):
        for uid, dstate in state.items():
            if uid in self.hid_drivers:
                try:
                    self.hid_drivers[uid].set_state(dstate)
                except Exception as e:
                    logging.error(f"Driver error while restoring state for '{uid}' => {e}")
                continue
            if self.is_hid_uid(uid) or self.is_virtual_uid(uid):
                logging.warning(f"Can't restore state for '{uid}'. Device not connected or driver not loaded.")
                continue
            izmip = zynautoconnect.get_midi_in_devid_by_uid(uid, zynthian_gui_config.midi_usb_by_port)
            if izmip is not None and izmip in self.drivers:
                try:
                    self.drivers[izmip].set_state(dstate)
                except Exception as e:
                    logging.error(f"Driver error while restoring state for '{uid}' => {e}")
            else:
                logging.warning(f"Can't restore state for '{uid}'. Device not connected or driver not loaded.")

    def need_wsled_state(self):
        """Return True if some driver needs the wsled state"""
        for dev in list(self.drivers.values()) + list(self.hid_drivers.values()):
            if dev.need_wsled_state:
                return True
        return False

    def sleep_on(self):
        """Enable sleep state"""

        for dev in list(self.drivers.values()) + list(self.hid_drivers.values()):
            dev.sleep_on()

    def sleep_off(self):
        """Disable sleep state"""

        for dev in list(self.drivers.values()) + list(self.hid_drivers.values()):
            dev.sleep_off()

    def midi_event(self, idev, ev):
        """Process MIDI event from zynmidirouter

        idev - device index
        ev - bytes with MIDI message data
        """

        # SysEx identity reply (asked for or not): note it, maybe autoload a driver for it
        if len(ev) >= 6 and ev[0] == 0xF0 and ev[1] == 0x7E and ev[3] == 0x06 and ev[4] == 0x02:
            try:
                self.on_identity(idev, ev)
            except Exception as e:
                logging.error(f"Can't handle identity reply from MIDI device {idev} => {e}")

        # Try device driver ...
        if idev in self.drivers:
            return self.drivers[idev].midi_event(ev)

        # A HID driver's own MIDI input device (e.g. DrivenByMoss's note output: note_port_event,
        # for the pads' lights): it sees it, zynthian handles it
        if self.hid_drivers:
            uid = zynautoconnect.get_midi_in_uid(idev)
            for driver in list(self.hid_drivers.values()):
                if uid is not None and getattr(driver, "jack_note_port", None) == uid:
                    driver.note_port_event(ev)

        return False

# -----------------------------------------------------------------------------------------
