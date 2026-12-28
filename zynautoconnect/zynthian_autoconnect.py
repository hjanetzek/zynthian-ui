# ********************************************************************
# ZYNTHIAN PROJECT: Zynthian Autoconnector
#
# Autoconnect Jack clients
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#
# ********************************************************************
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
# ********************************************************************

import os
import re
import usb
import json
import jack
import psutil
import pexpect
import logging
import alsaaudio
import traceback
from time import sleep, monotonic
from threading import Thread, Event, Lock

# Zynthian specific modules
import zynconf
from zyncoder.zyncore import lib_zyncore
from zynlibs.zynsmf import zynsmf
from zyngui import zynthian_gui_config
from zyngine.zynthian_mainloop_lock import MainLoopLock
from zyngine.zynthian_jack_watchdog import JACK_CALLS
from zynautoconnect import zynthian_pipewire_ports

# -------------------------------------------------------------------------------
# Configure logging
# -------------------------------------------------------------------------------

log_level = int(os.environ.get('ZYNTHIAN_LOG_LEVEL', logging.WARNING))

logger = logging.getLogger(__name__)
logger.setLevel(log_level)

# if log_level==logging.DEBUG:
# import inspect

# -------------------------------------------------------------------------------
# Fake port class
# -------------------------------------------------------------------------------


class fake_port:
    def __init__(self, name):
        self.name = name
        self.short_name = name
        self.aliases = [name, name]

    def set_alias(self, alias):
        if len(self.aliases < 2):
            self.aliases.append(alias)

    def unset_alias(self, alias):
        try:
            self.aliases.remove(alias)
        except:
            pass

# -------------------------------------------------------------------------------
# Port aliases for JACK servers that refuse them
# -------------------------------------------------------------------------------
# zynthian keeps a port's uid and friendly name in its JACK aliases 0 & 1.
# jackd lets any client set aliases on any port. PipeWire (pipewire-jack) only
# lets the client that owns a port set its aliases and returns EINVAL for the
# hardware ports, which are owned by PipeWire. For those, keep the aliases in
# this process, indexed by port name. jack.Port.aliases returns them in place of
# the server's, so the rest of the code doesn't need to know.


local_port_aliases = {}  # Aliases the server refused, indexed by port name

_jack_port_aliases = jack.Port.aliases
_jack_port_set_alias = jack.Port.set_alias
_jack_port_unset_alias = jack.Port.unset_alias


def _port_get_aliases(port):
    try:
        return list(local_port_aliases[port.name])
    except KeyError:
        return _jack_port_aliases.fget(port)


def _port_set_alias(port, alias):
    if port.name not in local_port_aliases:
        try:
            _jack_port_set_alias(port, alias)
            return
        except jack.JackError:
            local_port_aliases[port.name] = []
    aliases = local_port_aliases[port.name]
    if len(aliases) >= 2:
        raise jack.JackError(f"Port {port.name} already has two aliases")
    aliases.append(alias)


def _port_unset_alias(port, alias):
    aliases = local_port_aliases.get(port.name)
    if aliases is None:
        _jack_port_unset_alias(port, alias)
    elif alias in aliases:
        aliases.remove(alias)
        if not aliases:
            del local_port_aliases[port.name]


jack.Port.aliases = property(_port_get_aliases, doc=_jack_port_aliases.__doc__)
jack.Port.set_alias = _port_set_alias
jack.Port.unset_alias = _port_unset_alias

# -------------------------------------------------------------------------------
# Define some Constants and Global Variables
# -------------------------------------------------------------------------------

jclient = None					# JACK client
thread = None					# Thread to check for changed MIDI ports
lock = None						# Manage concurrence
exit_flag = False				# True to exit thread
wake_event = Event()			# Set to wake the thread before its next port check (stop)
paused_flag = False				# True id autoconnect task is paused
state_manager = None			# State Manager object
chain_manager = None			# Chain Manager object
xruns = 0						# Quantity of xruns since startup or last reset
# True to perform MIDI connect on next port check cycle
deferred_midi_connect = False
# True to perform audio connect on next port check cycle
deferred_audio_connect = False
# Audio to MIDI converter (global processor): JACK client and the UID of its MIDI port
AUDIO2MIDI_CLIENT = "audio2midi"
AUDIO2MIDI_PORTS = (f"{AUDIO2MIDI_CLIENT}:midi_out", f"{AUDIO2MIDI_CLIENT}:midi_out_2")  # MIDI port of each output
AUDIO2MIDI_INPUTS = (f"{AUDIO2MIDI_CLIENT}:input", f"{AUDIO2MIDI_CLIENT}:input_2")  # Audio port of each input
AUDIO2MIDI_UIDS = ("AUDIO2MIDI:in", "AUDIO2MIDI:in_2")  # UID of each output's MIDI port
AUDIO2MIDI_UID = AUDIO2MIDI_UIDS[0]
# The ease-mpe keygrid (libeasempe, a JACK client in zynthian's process; docs/modulation.md "Screens
# that send MPE"): clients named "ease-mpe" or "ease-mpe<suffix>" with the MIDI output "mpe_out", an
# internal MIDI input device in MULTI mode (its MPE member channels reach the chains unchanged)
MPE_KEYGRID_CLIENT = "ease-mpe"
MPE_KEYGRID_PORT = "mpe_out"
MPE_KEYGRID_NAME = "MPE keygrid"
# A norns' record output (matron-midi-N:"record out": what its script plays, translated to notes, for zynseq to
# record): an internal MIDI input device "norns N record", routed to zynseq only, never to chains (the script's
# chain would play it back into itself)
NORNS_RECORD_RE = re.compile(r"^matron-midi-(\d+):record out$")
# DrivenByMoss's note input (zyngine/ctrldev/dbm_zynthian/jack_notes.py): one JACK client per
# controller, "dbm_<model>", with in_1 (the controller's MIDI) and out_1 (its notes). A driver on a
# MIDI device interposes it as its midiproc; the out_1 of a device without a MIDI port (a HID driver:
# the Maschines over libdbm_nihost) is a MIDI input device of its own (get_dbm_note_ports)
DBM_NOTE_CLIENT_PREFIX = "dbm_"
DBM_NOTE_PORT = "out_1"
# List of hardware MIDI  source ports (including network, audio to MIDI, etc.)
hw_midi_src_ports = []
# List of hardware MIDI destination ports (including network, etc.)
hw_midi_dst_ports = []
hw_audio_dst_ports = []			# List of physical audio output ports
sidechain_map = {}				# Map of all audio target port names to use as sidechain inputs, indexed by jack client regex
sidechain_ports = []			# List of currently active audio destination port names not to autoroute, e.g. sidechain inputs
alsa_audio_srcs = {}			# Map of alsa_in processes, indexed by alsa device name
alsa_audio_dests = {}			# Map of alsa_out processes, indexed by alsa device name

# These variables are initialized in the init() function. These are "example values".
max_num_devs = 16     			# Max number of MIDI devices
max_num_chains = 16  		 	# Max number of chains
devices_in = []       			# List of MIDI input devices
devices_in_mode = []  			# List of MIDI input devices modes
devices_out = []      			# List of MIDI output devices
devices_out_name = []           # List of MIDI output devices names

# zyn_routed_* are used to avoid changing routes made by other jack clients
# Map of lists of audio sources routed by zynautoconnect, indexed by destination
zyn_routed_audio = {}
# Map of lists of MIDI sources routed by zynautoconnect, indexed by destination
zyn_routed_midi = {}

# Processors sending control feedback (connected to zynmidirouter:ctrl_in)
ctrl_fb_procs = []

# Map of user friendly names indexed by device uid (alias[0])
midi_port_names = {}

# The uid of each MIDI input device slot's device (devices_in), set when it takes the slot
devices_in_uid = {}
# The slot (zmip) each MIDI input device had when it went, indexed by uid: it takes it again when
# it comes back (if free) and new devices take other free slots first
last_zmip_by_uid = {}

# External MIDI clock device to sync
ext_clock_zmip = -1
ext_clock_device_name = None

# List of MIDI output ports to which to send MIDI clock
midi_clock_output_ports = []

# List of MIDI zmips not feeding zynseq
zynseq_input_exclude_ports = []

# The "MPE device" option of each MIDI input device that has one set (docs/modulation.md "MPE devices"), indexed
# by uid: True / False. A device without an entry has its default: on for the ease-mpe keygrids, off for others
# (mpe_device_default). Kept while a device is away; the MIDI capture state (snapshot, ZS3) saves and restores it
mpe_device_uids = {}
# An MPE device's zone: the lower zone, master channel 1, 15 member channels (2..16)
MPE_DEVICE_LOWER_MEMBERS = 15
# An MPE device's zone layout (docs/modulation.md "MPE devices"), by uid: "lower" (master channel 1, members 2..16;
# the default), "upper" (master 16, members 1..15), "both" (7 + 7: members 2..8 and 9..15), "auto" (as the device's
# own MPE configuration messages say, learned by the router; the lower zone until one comes). Saved with the MIDI
# capture state ("mpe_zone")
MPE_ZONES = ("lower", "upper", "both", "auto")
MPE_ZONE_LABELS = {"lower": "Lower zone", "upper": "Upper zone", "both": "Both zones", "auto": "Auto (from the device)"}
mpe_zone_uids = {}
# A per-source override of the chains' "Repeated key" option (per-note modulation, docs/zynmod.md "MPE expander"),
# by uid: "new_voice" or "retrigger"; a device without an entry follows each chain's option ("chain"). The expanders
# apply it by the input a note comes from (zynmod_set_source_repeat). Saved with the MIDI capture state ("repeat_key")
REPEAT_KEY_MODES = ("chain", "new_voice", "retrigger")
REPEAT_KEY_LABELS = {"chain": "As the chain says", "new_voice": "New voice", "retrigger": "Retrigger"}
repeat_key_uids = {}
_repeat_key_applied = {}        # zmip -> the mode the renderer has


def get_repeat_key_uid(uid):
    mode = repeat_key_uids.get(uid, "chain")
    return mode if mode in REPEAT_KEY_MODES else "chain"


def set_repeat_key_uid(uid, mode):
    """A device's "Repeated key" override by uid ("chain", None: none)"""
    if mode in (None, "chain") or mode not in REPEAT_KEY_MODES:
        repeat_key_uids.pop(uid, None)
    else:
        repeat_key_uids[uid] = mode


def get_repeat_key(zmip):
    return get_repeat_key_uid(_zmip_uid(zmip))


def set_repeat_key(zmip, mode):
    """An input device's "Repeated key" override, applied now"""
    uid = _zmip_uid(zmip)
    if uid is None or mode not in REPEAT_KEY_MODES:
        return False
    set_repeat_key_uid(uid, mode)
    apply_repeat_keys()
    return True


def apply_repeat_keys():
    """The devices' "Repeated key" overrides to the modulation renderer (by their zmips now); changes only"""
    renderer = getattr(getattr(state_manager, "modulation", None), "renderer", None)
    setter = getattr(renderer, "set_source_repeat", None)
    if not callable(setter):
        _repeat_key_applied.clear()
        return
    for zmip in range(max_num_devs):
        mode = get_repeat_key(zmip) if devices_in[zmip] is not None else "chain"
        if _repeat_key_applied.get(zmip) != mode:
            try:
                setter(zmip, mode)
                _repeat_key_applied[zmip] = mode
            except Exception as e:
                logger.warning(f"Can't set the repeated key mode of MIDI input {zmip} => {e}")
                return


def mpe_zone_members(zone):
    """(lower, upper) member channels of a zone layout"""
    if zone == "upper":
        return 0, 15
    if zone == "both":
        return 7, 7
    return MPE_DEVICE_LOWER_MEMBERS, 0


def get_mpe_zone_uid(uid):
    zone = mpe_zone_uids.get(uid, "lower")
    return zone if zone in MPE_ZONES else "lower"


def set_mpe_zone_uid(uid, zone):
    """An MPE device's zone layout by uid (a state for a device that may be away); None: the default (lower)"""
    if zone in (None, "lower") or zone not in MPE_ZONES:
        mpe_zone_uids.pop(uid, None)
    else:
        mpe_zone_uids[uid] = zone


def _apply_mpe_zones(zmip, on):
    """The router's zones of an input: its layout while it is an MPE device, else none"""
    zone = get_mpe_zone_uid(_zmip_uid(zmip)) if on else None
    lower, upper = mpe_zone_members(zone) if on else (0, 0)
    lib_zyncore.zmip_set_mpe_zones(zmip, lower, upper)
    lib_zyncore.zmip_set_mpe_auto(zmip, 1 if zone == "auto" else 0)

# The recording offset of each MIDI input device that has one set (docs/architecture.md "Recording offset"), indexed
# by uid: ms (> 0). How much earlier than zynthian received them the device's events were played (its latency);
# zynseq places recorded notes, lane curves and CCs that much earlier. Kept while a device is away; the MIDI capture
# state (snapshot, ZS3) saves and restores it ("record_offset_ms")
record_offset_uids = {}
RECORD_OFFSET_MAX_MS = 500
# The loops through zynthian found by the last check (update_record_offset_loops): {zmip: periods}. An input fed
# by a client downstream of ZynMidiRouter (router -> processor -> router: a cycle in the JACK graph) gets its
# events a period after the router sent what caused them: the auto part of its offset, added to the hand-set one
record_offset_loops = {}
# The JACK period (frames) and sample rate the offsets were last converted with
record_offset_period = 0
record_offset_rate = 48000
# What zynseq has (zmip: frames), to set only what changed
record_offset_applied = {}
# A connection or the buffer size changed (JACK callbacks): check the loops again on the thread's next run
record_offset_check = False

# Get the main jack audio device
jack_audio_device = ""
# Names only (the command line of jackd alone): reading every process's command line took half the
# scan's time, which runs at import
for proc in psutil.process_iter(['name']):
    try:
        if 'jackd' in proc.info['name']:
            cmdline = proc.cmdline()
            for param in cmdline:
                if param.startswith("hw:"):
                    jack_audio_device = param[3:]
                    break
    except:
        pass

# ------------------------------------------------------------------------------

# MIDI port helper functions


def get_port_friendly_name(uid):
    """Get port friendly name

    uid : Port uid (alias 2)
    returns : Friendly name or None if not set
    """

    if uid in midi_port_names:
        return midi_port_names[uid]
    return None


def set_port_friendly_name(port, friendly_name=None):
    """Set the friendly name for a JACK port

    port : JACK port object
    friendly_name : New friendly name (optional) Default:Reset to ALSA name
    """

    global midi_port_names

    if len(port.aliases) < 1:
        return

    try:
        alias1 = port.aliases[0]
        if not friendly_name:
            # Reset name
            if alias1 in midi_port_names:
                midi_port_names.pop(alias1)
            alias1, friendly_name = build_midi_port_name(port)
        else:
            midi_port_names[alias1] = friendly_name
        while len(port.aliases) > 1:
            port.unset_alias(port.aliases[1])
        port.set_alias(friendly_name)
    except:
        pass


class _VanishedPortsSkipped:
    """Stands in for jclient in python-jack's Client.get_ports: a port listed by jack_get_ports but
    unregistered before get_port_by_name wraps it (a client removing ports meanwhile, e.g. the
    modulation renderer's gc a CV input) comes out as None instead of raising JackError"""

    # python-jack's private helper Client.get_ports calls on self: if a python-jack version renames
    # it, the fallback is skipped (the pass fails and is deferred), the module still loads
    _port_list_from_pointers = getattr(jack.Client, "_port_list_from_pointers", None)

    def __init__(self, client):
        self._client = client

    def __getattr__(self, name):
        return getattr(self._client, name)

    def get_port_by_name(self, name):
        try:
            return self._client.get_port_by_name(name)
        except jack.JackError:
            return None


_jack_client_get_ports = jack.Client.get_ports


def _get_ports(*args, **kwargs):
    """jclient.get_ports(), tolerant of ports vanishing while it lists them: python-jack lists the
    names, then looks each one up, and a port unregistered in between raises JackError ("Port
    'zynmod:cv_in_1' not available"), which aborted the whole autoconnect pass. Retried once; if
    it fails again the ports are listed without the vanished ones"""
    try:
        return jclient.get_ports(*args, **kwargs)
    except jack.JackError:
        pass
    try:
        return jclient.get_ports(*args, **kwargs)
    except jack.JackError as e:
        if _VanishedPortsSkipped._port_list_from_pointers is None:
            raise
        logger.debug(f"Listing JACK ports {args} {kwargs} => {e}: skipping the vanished ports")
    ports = _jack_client_get_ports(_VanishedPortsSkipped(jclient), *args, **kwargs)
    return [port for port in ports if port is not None]


def get_ports(name, is_input=None):
    return _get_ports(name, is_input=is_input)


def get_client_names():
    """The names of the JACK clients with ports (empty without a JACK client)"""
    try:
        return {port.name.split(":", 1)[0] for port in _get_ports()}
    except Exception:
        return set()

def is_mpe_keygrid_port_name(name):
    """True for the ease-mpe keygrid's MIDI output: "<client>:mpe_out" with a client name starting with
    "ease-mpe" (matched on the name: JACK metadata isn't reliable under PipeWire)"""
    try:
        client, port = name.split(":", 1)
    except (AttributeError, ValueError):
        return False
    return client.startswith(MPE_KEYGRID_CLIENT) and port == MPE_KEYGRID_PORT


def mpe_keygrid_name(name):
    """The device name of an ease-mpe keygrid port: "MPE keygrid" for the client "ease-mpe", its
    suffix appended for further instances ("ease-mpe-2" => "MPE keygrid 2")"""
    suffix = name.split(":", 1)[0][len(MPE_KEYGRID_CLIENT):].lstrip("-_ .")
    return f"{MPE_KEYGRID_NAME} {suffix}" if suffix else MPE_KEYGRID_NAME


def is_norns_record_port_name(name):
    """True for a norns' record output (matron-midi-N:"record out")"""
    return bool(NORNS_RECORD_RE.match(name or ""))


def norns_record_name(name):
    """The device name of a norns' record output: "norns N record" (N: the norns instance)"""
    m = NORNS_RECORD_RE.match(name)
    return f"norns {m.group(1)} record" if m else name


def get_norns_record_ports():
    try:
        ports = _get_ports(r"^matron-midi-[0-9]+:record out$", is_midi=True, is_output=True)
    except Exception:
        return []
    return [p for p in ports if is_norns_record_port_name(p.name)]


def is_norns_record_zmip(zmip):
    """True if a MIDI input device (zmip) is a norns' record output (not routed to chains)"""
    try:
        return is_norns_record_port_name(devices_in[zmip].aliases[0])
    except Exception:
        return False


def is_mpe_keygrid_zmip(zmip):
    """True if a MIDI input device (zmip) is an ease-mpe keygrid"""
    try:
        return is_mpe_keygrid_port_name(devices_in[zmip].aliases[0])
    except Exception:
        return False


def mpe_device_default(uid):
    """The "MPE device" option of a device that has none set: on for the ease-mpe keygrids (by name), else off"""
    return is_mpe_keygrid_port_name(uid)


def is_mpe_device_uid(uid):
    """True if the MIDI input device uid is marked "MPE device" (its setting, else its default)"""
    if uid is None:
        return False
    return bool(mpe_device_uids.get(uid, mpe_device_default(uid)))


def _zmip_uid(zmip):
    try:
        return devices_in[zmip].aliases[0]
    except Exception:
        return None


def is_mpe_input_zmip(zmip):
    """True if a MIDI input device (zmip) is an MPE device: its option "MPE device" is on (docs/modulation.md "MPE
    devices"; the keygrids by default). The router marks its lower zone (zmip_set_mpe_zones: master channel 1,
    15 member channels) for recording, zynthian's MIDI master channel doesn't apply to it, it is in MULTI mode,
    and "MPE input here" routes its member channels to one chain"""
    if not (0 <= zmip < len(devices_in)) or devices_in[zmip] is None:
        return False
    return is_mpe_device_uid(_zmip_uid(zmip))


def get_mpe_input_zmips():
    """The zmips of the MPE devices there now"""
    return [i for i in range(min(max_num_devs, len(devices_in)))
            if devices_in[i] is not None and is_mpe_input_zmip(i)]


def get_mpe_device_name(zmip):
    """The name an MPE device is shown with (its friendly name, alias 1)"""
    try:
        return devices_in[zmip].aliases[1]
    except Exception:
        return f"MIDI input {zmip + 1}"


def apply_mpe_device(zmip):
    """Give a MIDI input device the router settings of its "MPE device" option: on, its lower zone and MULTI mode
    (the member channels reach the chains as sent); off, no zone"""
    on = is_mpe_input_zmip(zmip)
    _apply_mpe_zones(zmip, on)
    if on:
        lib_zyncore.zmip_set_flag_active_chain(zmip, 0)
        update_midi_in_dev_mode(zmip)


def set_mpe_device(zmip, on):
    """Switch the "MPE device" option of a MIDI input device (zmip): applied now (zone, input mode: on => MULTI,
    off => active chain, the default of other devices), the step ring's marks and the routes with the next MIDI
    autoconnect pass (requested)"""
    uid = _zmip_uid(zmip)
    if uid is None:
        return False
    on = bool(on)
    if on == mpe_device_default(uid):
        mpe_device_uids.pop(uid, None)
    else:
        mpe_device_uids[uid] = on
    apply_mpe_device(zmip)
    if not on:
        lib_zyncore.zmip_set_flag_active_chain(zmip, 1)
        update_midi_in_dev_mode(zmip)
    apply_mpe_chain_routes()
    request_midi_connect()
    return True


def get_mpe_device_zone(zmip):
    """An input device's zone layout (MPE_ZONES)"""
    return get_mpe_zone_uid(_zmip_uid(zmip))


def set_mpe_device_zone(zmip, zone):
    """An MPE device's zone layout (MPE_ZONES), applied now"""
    uid = _zmip_uid(zmip)
    if uid is None or zone not in MPE_ZONES:
        return False
    set_mpe_zone_uid(uid, zone)
    apply_mpe_device(zmip)
    request_midi_connect()
    return True


def set_mpe_device_uid(uid, on):
    """The "MPE device" option of a device by uid (a state for a device that may be away); None: its default"""
    if on is None or bool(on) == mpe_device_default(uid):
        mpe_device_uids.pop(uid, None)
    else:
        mpe_device_uids[uid] = bool(on)


def reset_mpe_devices():
    """Every device back to its default "MPE device" option (a state reset)"""
    mpe_device_uids.clear()
    mpe_zone_uids.clear()
    repeat_key_uids.clear()


# ------------------------------------------------------------------------------
# The recording offset (docs/architecture.md "Recording offset")
# ------------------------------------------------------------------------------

def _clamp_record_offset_ms(ms):
    try:
        ms = float(ms)
    except (TypeError, ValueError):
        return 0
    if ms != ms:    # NaN
        return 0
    ms = round(min(max(ms, 0.0), RECORD_OFFSET_MAX_MS), 1)
    return int(ms) if ms == int(ms) else ms


def get_record_offset_uid(uid):
    """The hand-set recording offset (ms) of the MIDI input device uid (0: none)"""
    return record_offset_uids.get(uid, 0) if uid is not None else 0


def set_record_offset_uid(uid, ms):
    """The hand-set recording offset of a device by uid (a state for a device that may be away): ms, clamped to
    0..RECORD_OFFSET_MAX_MS (None, 0: none). Applied to zynseq at once if the device is there"""
    if uid is None:
        return
    ms = _clamp_record_offset_ms(ms)
    if ms:
        record_offset_uids[uid] = ms
    else:
        record_offset_uids.pop(uid, None)
    apply_record_offsets()


def get_record_offset_ms(zmip):
    """The hand-set recording offset (ms) of a MIDI input device (zmip)"""
    return get_record_offset_uid(_zmip_uid(zmip))


def set_record_offset_ms(zmip, ms):
    """Set the hand-set recording offset (ms) of a MIDI input device (zmip): False if there is no device"""
    uid = _zmip_uid(zmip)
    if uid is None:
        return False
    set_record_offset_uid(uid, ms)
    return True


def reset_record_offsets():
    """Every device without a hand-set recording offset (a state reset)"""
    record_offset_uids.clear()
    apply_record_offsets()


def get_record_offset_auto(zmip):
    """The auto part of a MIDI input device's recording offset: (periods, frames), (0, 0) without a loop"""
    periods = record_offset_loops.get(zmip, 0)
    return periods, periods * record_offset_period


def record_offset_frames(zmip):
    """A MIDI input device's whole recording offset in frames: the hand-set ms at the sample rate plus the auto
    part (the loops' periods)"""
    ms = get_record_offset_ms(zmip) if 0 <= zmip < len(devices_in) and devices_in[zmip] is not None else 0
    return int(round(ms * record_offset_rate / 1000.0)) + get_record_offset_auto(zmip)[1]


def record_offset_label(zmip):
    """The option's text: "12 ms", "0 ms (auto: +1 period)", "5 ms (auto: +2 periods)"
    """
    ms = get_record_offset_ms(zmip)
    text = f"{ms:g} ms"
    periods = get_record_offset_auto(zmip)[0]
    if periods:
        text += f" (auto: +{periods} period{'s' if periods > 1 else ''})"
    return text


def apply_record_offsets(force=False):
    """Give the recorders each MIDI input device's recording offset in frames (only what changed, unless force):
    zynseq (patterns, lanes) and zynsmf (MIDI files), the same offsets. Not before the state manager has zynseq
    (what was applied is kept once for both)"""
    zynseq = getattr(state_manager, "zynseq", None) if state_manager is not None else None
    if not callable(getattr(zynseq, "set_record_offset", None)):
        return
    setters = (zynseq.set_record_offset, zynsmf.set_record_offset)
    for zmip in range(max_num_devs):
        frames = record_offset_frames(zmip)
        if force or record_offset_applied.get(zmip, 0) != frames:
            try:
                for setter in setters:
                    setter(zmip, frames)
            except Exception as e:
                logger.warning(f"Can't set the recording offset of MIDI input {zmip} => {e}")
                continue
            record_offset_applied[zmip] = frames


def get_record_offset_measure_ports(zmip):
    """The JACK ports a MIDI input device's round trip is measured through: (its MIDI output's port, its input's
    port), None if it has no output (dev_in_2_dev_out) or is no JACK device"""
    try:
        src = devices_in[zmip]
        izmop = dev_in_2_dev_out(zmip)
        if src is None or izmop is None or isinstance(src, fake_port):
            return None
        return devices_out[izmop].name, src.name
    except Exception:
        return None


def measure_record_offset(zmip, apply=True):
    """Measure a MIDI input device's round trip (a probe note out of its MIDI output, back on its input: a
    loopback cable or the device's MIDI thru, zynthian_midi_latency) and, if apply, make it its hand-set
    recording offset. Returns the round trip in ms, None if nothing came back (or the device has no output).
    Blocks up to ~2 s (call it off the UI's main loop where that matters)"""
    ports = get_record_offset_measure_ports(zmip)
    if ports is None:
        return None
    from zynautoconnect.zynthian_midi_latency import measure_round_trip
    frames = measure_round_trip(*ports)
    if frames is None:
        return None
    try:
        rate = int(jclient.samplerate)
    except Exception:
        rate = record_offset_rate
    ms = round(frames * 1000.0 / rate, 1)
    if apply:
        set_record_offset_ms(zmip, ms)
    return ms


def find_record_loops(edges, zmip_ports, terminal=(), router="ZynMidiRouter"):
    """The MIDI inputs fed through zynthian itself: {zmip: 1} for each router input (zmip_ports: {zmip: port
    name}) that a client downstream of the router feeds, i.e. a connection that closes a cycle through the
    router (router -> processor (-> processor ...) -> router). JACK runs a cycle's clients in one order, so what
    such an input gets comes a period after the router sent its cause (docs/architecture.md "Recording offset").

    edges: {output port name: [input port names]} (MIDI); terminal: input ports that end a path (hardware
    outputs and the ports treated as hardware: the MIDI network bridges; what comes back from them is the
    device's latency, set by hand). A client is downstream when one of its input ports is reached; then all its
    output ports are (a processor's MIDI output follows its input)"""
    def client(name):
        return name.split(":", 1)[0]

    outs_by_client = {}
    for src in edges:
        outs_by_client.setdefault(client(src), []).append(src)
    reached = set()
    todo = list(outs_by_client.get(router, ()))
    seen = set(todo)
    while todo:
        src = todo.pop()
        for dst in edges.get(src, ()):
            c = client(dst)
            if dst in terminal or c == router or c in reached:
                continue
            reached.add(c)
            for out in outs_by_client.get(c, ()):
                if out not in seen:
                    seen.add(out)
                    todo.append(out)
    loops = {}
    for zmip, port in zmip_ports.items():
        if any(client(src) in reached and dst == port for src, dsts in edges.items() for dst in dsts):
            loops[zmip] = 1
    return loops


def _midi_edges():
    """The JACK graph's MIDI connections: {output port name: [input port names]}"""
    edges = {}
    for src in _get_ports(is_output=True, is_midi=True):
        try:
            dsts = jclient.get_all_connections(src)
        except Exception:
            continue
        if dsts:
            edges[src.name] = [d.name for d in dsts]
    return edges


def update_record_offset_loops():
    """Check the JACK graph for the MIDI inputs fed through zynthian (find_record_loops), read the period and the
    sample rate, give zynseq the offsets (each autoconnect pass, a connection or buffer size change)"""
    global record_offset_loops, record_offset_period, record_offset_rate, record_offset_check
    record_offset_check = False
    if jclient is None:
        return
    try:
        record_offset_period = int(jclient.blocksize)
        record_offset_rate = int(jclient.samplerate) or record_offset_rate
    except Exception:
        pass
    zmip_ports = {i: f"ZynMidiRouter:dev{i}_in" for i in range(max_num_devs)
                  if i < len(devices_in) and devices_in[i] is not None}
    try:
        terminal = {p.name for p in _get_ports(is_input=True, is_physical=True, is_midi=True)}
        terminal |= {p.name for p in hw_midi_dst_ports}
        loops = find_record_loops(_midi_edges(), zmip_ports, terminal)
    except Exception as e:
        logger.warning(f"Can't check the MIDI loops => {e}")
        loops = {}
    if loops != record_offset_loops:
        logger.info(f"MIDI inputs fed through zynthian (recording offset +1 period): {sorted(loops)}")
    record_offset_loops = loops
    apply_record_offsets()


def is_dbm_note_port_name(name):
    """True for a DrivenByMoss note input's output ("dbm_<model>:out_1")"""
    try:
        client, port = name.split(":", 1)
    except (AttributeError, ValueError):
        return False
    return client.startswith(DBM_NOTE_CLIENT_PREFIX) and len(client) > len(DBM_NOTE_CLIENT_PREFIX) \
        and port == DBM_NOTE_PORT


def interposed_midiproc_clients():
    """The JACK clients the loaded drivers interpose between their device and its zmip (midiproc)"""
    try:
        drivers = list(state_manager.ctrldev_manager.drivers.values())
    except Exception:
        return set()
    return {d.midiproc_jackname for d in drivers if getattr(d, "midiproc", None) and getattr(d, "midiproc_jackname", None)}


def get_dbm_note_ports():
    """The DrivenByMoss note outputs which are MIDI input devices of their own (treated as hardware): those
    of the controllers without a MIDI port. Not the ones a driver interposes as its midiproc: their notes
    reach the zmip of the driver's device (one device, one uid)."""
    try:
        ports = _get_ports(f"^{DBM_NOTE_CLIENT_PREFIX}[^:]+:{DBM_NOTE_PORT}$", is_midi=True, is_output=True)
    except Exception:
        return []
    interposed = interposed_midiproc_clients()
    return [p for p in ports if is_dbm_note_port_name(p.name) and p.name.split(":", 1)[0] not in interposed]


def dbm_note_port_friendly_name(name):
    """The name of a DrivenByMoss note output: its driver's (the HID driver with that client), else the client's"""
    client = name.split(":", 1)[0]
    try:
        for driver in list(state_manager.ctrldev_manager.hid_drivers.values()):
            if getattr(driver, "jack_note_client", None) == client:
                return driver.get_driver_name()
    except Exception:
        pass
    return client


def get_mpe_keygrid_ports():
    """The ease-mpe keygrids' MIDI outputs, as JACK ports"""
    try:
        ports = _get_ports(f"^{MPE_KEYGRID_CLIENT}[^:]*:{MPE_KEYGRID_PORT}$", is_midi=True, is_output=True)
    except Exception:
        return []
    return [p for p in ports if is_mpe_keygrid_port_name(p.name)]


def take_free_zmip(uid):
    """A free MIDI input device slot (zmip) for a new device: the one it had when it went, if free;
    else the first free slot no departed device had; else the first free one. None if all are taken."""
    last = last_zmip_by_uid.get(uid)
    if last is not None and 0 <= last < max_num_devs and devices_in[last] is None:
        return last
    free = [i for i in range(max_num_devs) if devices_in[i] is None]
    reserved = set(last_zmip_by_uid.values())
    for i in free:
        if i not in reserved:
            return i
    return free[0] if free else None


def get_a2m_ports():
    """ Returns list of audio to midi (port name, title)"""

    ports = []
    for processor in chain_manager.get_processors(type="Audio Effect"):
        jackname = processor.get_jackname()
        if jackname:
            proc_ports = _get_ports(jackname, is_midi=True, is_output=True)
            if proc_ports:
                title = processor.chain.title
                if not title:
                    title = f"Chain {chain_manager.get_chain_index(processor.chain.chain_id) + 1}"
                ports.append((proc_ports[0].name, f"{title} {processor.name}"))
    return ports

def dev_in_2_dev_out(zmip):
    """Get index of output devices from its input device index

    zmip : Input port index
    returns : Output port index or None if not found
    """

    try:
        name = devices_in[zmip].aliases[0]
        if name == "ttymidi:MIDI_in":
            name = "ttymidi:MIDI_out"
        else:
            # Only the direction of the device ID, not every "IN" of the name
            name = zynthian_pipewire_ports.dev_out_uid(name) or name
        for i, port in enumerate(devices_out):
            if port.aliases[0] == name:
                return i
    except:
        return None


def set_midi_port_names(port_names):
    """Set port friendly names from map

    port_names - Map of friendly names indexed by uid
    """

    global midi_port_names
    midi_port_names = port_names.copy()
    for port in hw_midi_src_ports + hw_midi_dst_ports:
        try:
            port.aliases[1] = port_names[port.aliases[0]]
        except:
            pass


def get_port_aliases(midi_port):
    """Get port alias for a MIDI port

    midi_port : Jack MIDI port
    returns : List of aliases or port name if alias not set
    """

    try:
        return midi_port.aliases[0], midi_port.aliases[1]
    except:
        return midi_port.name, midi_port.name


def get_port_dev_id(midi_port):
    """The device ID of a MIDI port (its uid without the client part, e.g. "Maschine Controller
    MK2 IN 1"), or None"""

    try:
        return midi_port.aliases[0].split('/', 1)[1]
    except:
        return None


def get_port_from_name(name):
    """Get a JACK port from its name

    name : Port name
    returns : JACK port or None if not found
    """

    try:
        return jclient.get_port_by_name(name)
    except:
        return None


def get_midi_in_uid(idev):
    """Get the UID of an input port
    idev - Index of ZMIP port
    returns - Port UID (aliases[0]) or None if not connected
    """

    try:
        return devices_in[idev].aliases[0]
    except:
        return None


def get_midi_in_devid(idev):
    """Get the ALSA name of the port connected to ZMIP port

    idev : Index of ZMIP port
    returns : ALSA name or None if not found
    """

    try:
        return devices_in[idev].aliases[0].split('/', 1)[1]
    except:
        return None


def get_midi_out_dev(idev):
    """Get the jack port connected from ZMOP port

    idev : Index of ZMOP port
    returns : Jack port or None if not found
    """

    try:
        return devices_out[idev]
    except:
        return None


def get_midi_in_devid_by_uid(uid, mapped=False):
    """Get the index of the ZMIP connected to physical input

    uid : The uid name of the port (jack alias [0])
    mapped : True to use physical port mapping
    """

    for devices in (devices_in, devices_out):
        for i, port in enumerate(devices):
            try:
                if mapped:
                    if port.aliases[0] == uid:
                        return i
                else:
                    uid_parts = uid.split('/', 1)
                    if len(uid_parts) > 1:
                        if uid_parts[1] == port.aliases[0].split('/', 1)[1]:
                            return i
                    elif port.aliases[0] == uid:
                        return i
            except:
                pass
    return None


def get_midi_in_dev_mode(idev):
    """Get mode for a midi input device

    returns: mode (1=ACTI, 0=MULTI, None if idev out of range)
    """
    if 0 <= idev < len(devices_in_mode):
        return devices_in_mode[idev]
    else:
        return None


def update_midi_in_dev_mode(idev):
    """Update mode cache for a midi input device

    idev : midi input device index
    """
    if 0 <= idev < len(devices_in_mode):
        devices_in_mode[idev] = lib_zyncore.zmip_get_flag_active_chain(idev)


def update_midi_in_dev_mode_all():
    """Update mode cache for all midi input devices"""

    for idev in range(len(devices_in_mode)):
        devices_in_mode[idev] = lib_zyncore.zmip_get_flag_active_chain(idev)


def reset_midi_in_dev_all():
    """Set all MIDI input devices to Active Chain mode (the MPE devices, e.g. the ease-mpe keygrids, to MULTI mode
    with their zone), SysEx disabled and route to all chains (except the audio to MIDI converter)"""

    for zmip in range(len(devices_in_mode)):
        mpe = is_mpe_input_zmip(zmip)
        mode = 0 if mpe else 1
        lib_zyncore.zmip_set_flag_active_chain(zmip, mode)
        if zmip < max_num_devs:
            _apply_mpe_zones(zmip, mpe)
        lib_zyncore.zmip_set_flag_sysex(zmip, 0)
        devices_in_mode[zmip] = mode
        route = 0 if is_audio2midi_zmip(zmip) or is_norns_record_zmip(zmip) else 1
        for zmop in range(16):
            lib_zyncore.zmop_set_route_from(zmop, zmip, route)


def is_audio2midi_zmip(zmip):
    """Check if a MIDI input device (zmip) is an output of the audio to MIDI converter. These are not routed to
    chains by default: an output is only analysed (costs CPU) while routed to a chain."""

    try:
        return devices_in[zmip].aliases[0] in AUDIO2MIDI_UIDS
    except:
        return False


def get_audio2midi_zmips():
    """List of the zmip of each audio to MIDI converter output (None if the port doesn't exist)"""

    zmips = [None] * len(AUDIO2MIDI_UIDS)
    for zmip, dev in enumerate(devices_in):
        try:
            zmips[AUDIO2MIDI_UIDS.index(dev.aliases[0])] = zmip
        except:
            pass
    return zmips


# ------------------------------------------------------------------------------
# Audio port helpers

def _port_uuid(port):
    try:
        return port.uuid
    except Exception:
        return 0


def port_registration_order(ports):
    """The ports in their client's registration order, the clients in the order given.

    Audio routes pair ports by position (the 1st output to the 1st input: left to left).
    jackd lists a client's ports in registration order. PipeWire (pipewire-jack) lists them by
    their port id, which it reuses, last freed first: a client that unregisters ports and
    registers them again, as zynmixer does with a chain's strip, gets them listed in reverse
    (input_02b before input_02a), and the routes swap left and right. A port's JACK UUID follows
    the registration order with both: pipewire-jack's is the port's serial (never reused),
    jackd's its port index (the order jackd lists the ports in)."""
    clients = {}
    for port in ports:
        clients.setdefault(port.name.split(":", 1)[0], []).append(port)
    return [port for group in clients.values() for port in sorted(group, key=_port_uuid)]


def get_audio_ports(*args, **kwargs):
    """_get_ports() for audio ports that are paired by position: each client's ports in
    registration order (port_registration_order)"""
    return port_registration_order(_get_ports(*args, **kwargs))


# JACK metadata key of a port's signal type: jalv sets "CV" on an LV2 CV port, which is a JACK audio port
JACK_SIGNAL_TYPE = "http://jackaudio.org/metadata/signal-type"


def get_cv_port_names():
    """The JACK names of the processors' CV ports, from their LV2 descriptions (jalv engines:
    get_cv_port_names), without asking the JACK server"""
    names = set()
    for proc in list(getattr(chain_manager, "processors", {}).values()):
        get_names = getattr(getattr(proc, "engine", None), "get_cv_port_names", None)
        if callable(get_names):
            try:
                names.update(get_names())
            except Exception as e:
                logger.warning(f"Can't get the CV ports of {proc.get_jackname(True)} => {e}")
    return names


# jalv's order port (--automation-order, docs/zynmod.md "Graph order"): an audio input carrying
# nothing, for the modulation renderer's order_out (signal-type "order")
ORDER_PORT_SUFFIX = ":automation_in"


def is_cv_port(port, cv_names=()):
    """True if an audio port carries no audio: CV (an LV2 CV port, docs/zynmod.md), named in cv_names
    (the processors' LV2 descriptions) or with the JACK metadata signal-type=CV, or a jalv's order
    port (automation_in, signal-type=order). jalv registers CV ports only where it was built with
    JACK metadata, and sets the type then; the LV2 description and the order port's name also cover
    the moment before PipeWire passed the metadata on."""
    if port.name in cv_names or port.name.endswith(ORDER_PORT_SUFFIX):
        return True
    try:
        prop = jack.get_property(port.uuid, JACK_SIGNAL_TYPE)
    except Exception:
        return False
    return prop is not None and prop[0] in (b"CV", b"order")


def without_cv_ports(ports, cv_names=()):
    """The audio ports that carry audio: CV ports and order ports never get audio routes"""
    return [port for port in ports if not is_cv_port(port, cv_names)]


def update_system_audio_aliases():
    for dir in (False, True):
        ports = get_audio_ports("system:", is_audio=True, is_input=dir, is_output=not dir)
        for i, port in enumerate(ports):
            if port.aliases:
                parts = port.aliases[0].split(":")
                if len(parts) != 4 or parts[0] != "alsa_pcm" and parts[1] != "hw":
                    continue
                alias = f"{parts[2]} {i + 1}"
                for a in port.aliases:
                    port.unset_alias(a)
                port.set_alias(alias)


def add_sidechain_ports(jackname):
    """Add ports that should be treated as sidechain inputs

    jackname : Jack client name of processor
    """

    client_name = jackname[:-3]
    if client_name in sidechain_map:
        for port_name in sidechain_map[client_name]:
            if f"{jackname}:{port_name}" not in sidechain_ports:
                sidechain_ports.append(f"{jackname}:{port_name}")


def remove_sidechain_ports(jackname):
    """Removes ports that are treated as sidechain inputs

    jackname : Jack client name of processor"""

    if not jackname:
        return
    client_name = jackname[:-3]
    if client_name in sidechain_map:
        for port_name in sidechain_map[client_name]:
            try:
                sidechain_ports.remove(f"{jackname}:{port_name}")
            except:
                pass


def get_sidechain_portnames(jackname=None):
    """Get list of sidechain input port names for a given jack client

    jackname : Name of jack client (Default: Get sidechain inputs for all processors)
    returns : List of jack port names
    """

    if jackname is None:
        return sidechain_ports.copy()
    result = []
    for portname in sidechain_ports:
        try:
            if portname.split(':')[0] == jackname:
                result.append(portname)
        except:
            pass
    return result

# ------------------------------------------------------------------------------

def request_audio_connect(fast=False):
    """Request audio connection graph refresh

    fast : True for fast update (default=False to trigger on next 2s cycle
    """

    # if paused_flag:
    # return
    if fast:
        audio_autoconnect()
    else:
        global deferred_audio_connect
        deferred_audio_connect = True


def request_midi_connect(fast=False):
    """Request MIDI connection graph refresh

    fast : True for fast update (default=False to trigger on next 2s cycle
    """

    # if paused_flag:
    # return
    if fast:
        update_hw_midi_ports()
        midi_autoconnect()
    else:
        global deferred_midi_connect
        deferred_midi_connect = True


def find_usb_gadget_device():
    for devid in ["fe980000", "1000480000"]:
        if os.path.isdir(f"/sys/bus/platform/devices/{devid}.usb/gadget.0"):
            return devid
    return None


def is_host_usb_connected():
    """Check if the USB host (e.g. USB-Type B connection) is connected

    returns : True if connected to USB host (not necessarily a MIDI port!)
    """

    usb_gadget_devid = find_usb_gadget_device()
    if usb_gadget_devid:
        try:
            with open(f"/sys/bus/platform/devices/{usb_gadget_devid}.usb/udc/{usb_gadget_devid}.usb/state") as f:
                if f.read() != "configured\n":
                    return False
            with open(f"/sys/class/udc/{usb_gadget_devid}.usb/device/gadget.0/suspended") as f:
                if f.read() == "1\n":
                    return False
        except:
            return False
        return True
    return False


def add_hw_port(port):
    """Add a hardware port to the global list

    port - Jack port object to add
    returns - True if added, i.e. list has changed
    """

    global hw_midi_src_ports, hw_midi_dst_ports
    if port.is_input and port not in hw_midi_dst_ports:
        hw_midi_dst_ports.append(port)
        return True
    elif port.is_output and port not in hw_midi_src_ports:
        hw_midi_src_ports.append(port)
        return True
    return False


# The ALSA sequencer's "Midi Through" client (snd-seq-dummy) sends back what it receives: as a
# MIDI device, its output would come straight back as input. Its JACK ports, by backend:
#   a2jmidid:           "a2j:Midi Through [14] (capture): Midi Through Port-0", no aliases
#   jackd -X seq:       "system:midi_capture_1", aliases "alsa_pcm:Midi-Through/midi_playback_1"
#                       and "Midi-Through:midi/playback_1"
#   PipeWire (1.6):     "Midi-Bridge:Midi Through: Port-0 (capture)", no aliases
#   older PipeWire:     "Midi-Bridge:Midi Through:(capture_0) Midi Through Port-0" (not checked)
MIDI_THROUGH_PORT_RE = re.compile(r"^(a2j:Midi Through \[|Midi-Bridge:Midi Through:|alsa_pcm:Midi-Through/|Midi-Through:)")


def is_midi_through_port(port):
    """True if port is a port of the ALSA "Midi Through" client, by its name or its aliases"""

    try:
        names = [port.name] + list(port.aliases)
    except Exception:
        return False
    return any(MIDI_THROUGH_PORT_RE.match(name) for name in names if name)


def remove_hw_port(port):
    """Remove a hardware port from the global list

    port - Jack port object to remove
    returns - True if removed, i.e. list has changed
    """

    global hw_midi_src_ports, hw_midi_dst_ports
    if port.is_input and port in hw_midi_dst_ports:
        hw_midi_dst_ports.remove(port)
        return True
    elif port.is_output and port in hw_midi_src_ports:
        hw_midi_src_ports.remove(port)
        return True
    return False

# MIDI clock input management

def set_ext_clock_zmip(idev):
    global ext_clock_zmip, ext_clock_device_name
    ext_clock_zmip = idev
    try:
        ext_clock_device_name = devices_in[idev].aliases[0]
    except:
        pass
    request_midi_connect()

def get_ext_clock_zmip():
    return ext_clock_zmip

def set_ext_clock_device_name(devname):
    global ext_clock_zmip, ext_clock_device_name
    ext_clock_zmip = -1
    ext_clock_device_name = devname
    request_midi_connect()

def get_ext_clock_device_name():
    return ext_clock_device_name

# MIDI clock outputs management

def set_midi_clock_output_zmop(izmop, send):
    global midi_clock_output_ports
    port_name = devices_out[izmop].aliases[0]
    if send:
        if port_name not in midi_clock_output_ports:
            midi_clock_output_ports.append(port_name)
            request_midi_connect()
    else:
        if port_name in midi_clock_output_ports:
            midi_clock_output_ports.remove(port_name)
            request_midi_connect()

def toggle_midi_clock_output_zmop(izmop):
    global midi_clock_output_ports
    port_name = devices_out[izmop].aliases[0]
    if port_name in midi_clock_output_ports:
        midi_clock_output_ports.remove(port_name)
    else:
        midi_clock_output_ports.append(port_name)
    request_midi_connect()

def set_midi_clock_output_ports(port_names):
    global midi_clock_output_ports
    if not port_names:
        midi_clock_output_ports = []
    else:
        midi_clock_output_ports = port_names
    request_midi_connect()

def get_midi_clock_output_ports():
    return midi_clock_output_ports

# Zynseq inputs management

def set_zynseq_input_zmop(izmop, enable):
    global zynseq_input_exclude_ports
    port_name = devices_in[izmop].aliases[0]
    if enable and port_name in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.remove(port_name)
        request_midi_connect()
    elif not enable and port_name not in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.append(port_name)
        request_midi_connect()

def toggle_zynseq_input_zmop(izmop):
    global zynseq_input_exclude_ports
    port_name = devices_in[izmop].aliases[0]
    if port_name in zynseq_input_exclude_ports:
        zynseq_input_exclude_ports.remove(port_name)
    else:
        zynseq_input_exclude_ports.append(port_name)
    request_midi_connect()

def set_zynseq_exclude_ports(port_names):
    global zynseq_input_exclude_ports
    if not port_names:
        zynseq_input_exclude_ports = []
    else:
        zynseq_input_exclude_ports = port_names
    request_midi_connect()

def get_zynseq_exclude_ports():
    return zynseq_input_exclude_ports

# MIDI routing

def update_hw_midi_ports(force=False):
    """Update lists of external (hardware) source and destination MIDI ports

    force - True to force update of port names / aliases
    returns - True if changed since last call
    """

    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        with JACK_CALLS.section("hardware MIDI ports"):
            return _update_hw_midi_ports(force)
    finally:
        release_lock()


def _update_hw_midi_ports(force):
    """update_hw_midi_ports() body: the caller holds the mutex lock"""

    global hw_midi_src_ports, hw_midi_dst_ports

    # -----------------------------------------------------------
    # Get Input/Output MIDI Ports:
    #  - sources including physical inputs are jack outputs
    #  - destinations including physical outputs are jack inputs
    # -----------------------------------------------------------

    hw_port_fingerprint = hw_midi_src_ports + hw_midi_dst_ports

    # List of physical MIDI source ports
    hw_midi_src_ports = _get_ports(
        is_output=True, is_physical=True, is_midi=True)

    # List of physical MIDI destination ports
    hw_midi_dst_ports = _get_ports(
        is_input=True, is_physical=True, is_midi=True)

    # Treat some virtual MIDI ports as hardware
    for port_name in ("QmidiNet:in", "jackrtpmidid:rtpmidi_in", "jacknetumpd:netump_in", "RtMidiIn Client:TouchOSC Bridge", "ZynMaster:midi_in", "ZynMidiRouter:seq_in"):
        try:
            ports = _get_ports(port_name, is_midi=True, is_input=True)
            hw_midi_dst_ports += ports
        except:
            pass
    for port_name in ("QmidiNet:out", "jackrtpmidid:rtpmidi_out", "jacknetumpd:netump_out", "RtMidiOut Client:TouchOSC Bridge", f"{AUDIO2MIDI_CLIENT}:midi_out"):  # (regex: all converter outputs)
        try:
            ports = _get_ports(port_name, is_midi=True, is_output=True)
            hw_midi_src_ports += ports
        except:
            pass
    # The ease-mpe keygrids (an internal device, docs/modulation.md "Screens that send MPE")
    hw_midi_src_ports += [p for p in get_mpe_keygrid_ports() if p not in hw_midi_src_ports]
    # The norns' record outputs (internal devices for zynseq only)
    hw_midi_src_ports += [p for p in get_norns_record_ports() if p not in hw_midi_src_ports]
    # DrivenByMoss's note outputs of the controllers without a MIDI port
    hw_midi_src_ports += [p for p in get_dbm_note_ports() if p not in hw_midi_src_ports]

    update = False
    host_usb_connected = is_host_usb_connected()
    fingerprint = hw_port_fingerprint.copy()
    for port in hw_midi_src_ports + hw_midi_dst_ports:
        if is_midi_through_port(port):
            remove_hw_port(port)
        elif len(port.aliases) > 0 and port.aliases[0].startswith("USB:f_midi") and not host_usb_connected:
            remove_hw_port(port)
        elif port not in hw_port_fingerprint or force:
            update_midi_port_aliases(port)
            update = True
        else:
            fingerprint.remove(port)
            # A port re-registered quickly (e.g. its client restarted within one
            # autoconnect cycle) may reuse the JACK port slot, so it compares equal
            # to the old port but has lost its aliases: set them again.
            if len(port.aliases) < 2:
                update_midi_port_aliases(port)
                update = True
    update |= len(fingerprint) != 0

    return update


def _port_name(port):
    """Name of a port for log messages; a port that is gone (unregistered) has none: reading
    .name raises, which left the device in its slot and failed every MIDI autoconnect"""
    try:
        return port.name
    except Exception:
        return "(gone)"


def apply_mpe_chain_routes():
    """Every chain's per-input channel rule (zynthian_chain.apply_mpe_routes): a chain taking MPE gets all the
    channels of the MPE devices (and the UI input), its own channel from other inputs"""
    if chain_manager is None:
        return
    try:
        for chain in list(chain_manager.chains.values()):
            apply = getattr(chain, "apply_mpe_routes", None)
            if callable(apply):
                apply()
    except Exception as e:
        logger.warning(f"Can't apply the MPE chains' routes => {e}")


def route_zynseq_record_inputs():
    """Route the MIDI inputs to zmop_step, what zynseq records (pattern recording, step entry, song
    select): the router writes what it sends there into its step ring, which zynseq reads
    (zmop_get_step_ring; the JACK port step_out stays for other listeners, e.g. webconf's MIDI log).
    The MPE input devices are marked (their member channels, MPE lower zone): the ring's records say
    so (ZYNRING_MIDI_MPE, ZYNRING_MIDI_MASTER for the zone's master channel)"""

    izmop = state_manager.get_zmop_step_index()
    # The devices, as configured in zynseq_input_exclude_ports
    for idev, port in enumerate(devices_in):
        if idev >= max_num_devs:
            break
        if port:
            if port.aliases and port.aliases[0] in zynseq_input_exclude_ports:
                lib_zyncore.zmop_set_route_from(izmop, idev, 0)
            else:
                lib_zyncore.zmop_set_route_from(izmop, idev, 1)
        mpe = bool(port and is_mpe_input_zmip(idev))
        # (an auto device keeps the zones it learned from its MCMs)
        if not (mpe and get_mpe_device_zone(idev) == "auto" and lib_zyncore.zmip_get_mpe_auto(idev) == 1):
            _apply_mpe_zones(idev, mpe)
    # The chains taking MPE: their MPE devices' routes on all channels
    apply_mpe_chain_routes()
    # The devices' "Repeated key" overrides (the expanders, by zmip)
    try:
        apply_repeat_keys()
    except Exception as e:
        logger.warning(f"Can't apply the repeated key overrides => {e}")
    # The notes played through the UI zmip too: ctrldev drivers which take the device's MIDI from
    # the chains and play the notes themselves (ui_send_note_on, e.g. the APC mini mk2's) and the
    # websocket keyboard. init_zyncore routes ZMIP_FAKE_UI to the chain zmops only.
    lib_zyncore.zmop_set_route_from(izmop, state_manager.get_zmip_ui_index(), 1)


def chain_midi_input_ports(chain):
    """The JACK MIDI input ports a chain is fed on (as chain-to-chain routing connects them): its
    first MIDI processors', else its first synth's"""
    if chain is None:
        return []
    procs = list(chain.midi_slots[0]) if chain.midi_slots else []
    if not procs and chain.synth_slots:
        procs = [chain.synth_slots[0][0]]
    names = []
    for proc in procs:
        if proc.eng_code == "CL":
            continue
        ports = _get_ports(proc.get_jackname(True), is_midi=True, is_input=True)
        if ports:
            names.append(ports[0].name)
    return names


# Chain-to-chain MIDI through the router (the note-ids design Q8, docs/architecture.md "Chain-to-chain MIDI"): a chain's
# MIDI that feeds another chain comes back into the router as its chain return input (zmip_get_chain_index), and a
# return stage (the JACK client ZynMidiReturn<stage>) gives it to the destination through the destination's zmop:
# its channel, note range, transpose and filters apply, its notes keep their ids. A destination's stage is one more
# than its sources' highest (ZMR_MAX_STAGES at most: a deeper chain of chains, or a source without a zmop, is
# connected past the zmop as before)
ZMR_MAX_STAGES = 4
chain_return_stage = {}         # chain id -> its zmop's return stage (0: the router's own output)
direct_chain_inputs = set()     # chain ids fed by another chain past their zmop (no stage: see above)
_chain_return_routes = {}       # (destination zmop, source zmop) -> routed, as set in the router


_tool_rings = {}               # ("in", tool processor id) / ("chain", zmop) -> the ring set
_tool_rings_seen = {}          # chain id -> its last MIDI tool's ring (chain_tool_ring) when the expanders last heard


def is_ring_tool(proc):
    """A MIDI tool that gives its notes by a ring, with their ids and parents: ZM Arp (docs/zynmod.md "ZM Arp"),
    Anton (docs/anton-engine.md "Note ids")"""
    code = getattr(proc, "eng_code", None) or ""
    return code == "ZA" or code[:2] == "AT"


def chain_ring_tool(chain):
    """A chain's last MIDI tool if it is a ring tool (is_ring_tool) alone in its slot (its output ring has the chain's
    notes with their ids and parents), else None"""
    slots = getattr(chain, "midi_slots", None) or ()
    if not slots or len(slots[-1]) != 1:
        return None
    proc = slots[-1][0]
    return proc if is_ring_tool(proc) else None


def _engine_ring(proc, name):
    get = getattr(getattr(proc, "engine", None), name, None)
    return (get() or None) if callable(get) else None


def chain_tool_ring(chain):
    """The output ring of a chain's last MIDI tool if it is a ring tool (chain_ring_tool), None: what an expander
    behind it reads"""
    return _engine_ring(chain_ring_tool(chain), "output_ring")


def chain_return_ring(chain):
    """The ring the router's chain return of a chain reads instead of its port (zmip_set_chain_ring): its last ring
    tool's chain_return_ring (Anton: none while its own ports send to other chains: they come by the port), else its
    output_ring"""
    proc = chain_ring_tool(chain)
    if callable(getattr(getattr(proc, "engine", None), "chain_return_ring", None)):
        return _engine_ring(proc, "chain_return_ring")
    return _engine_ring(proc, "output_ring")


def update_tool_rings(chains):
    """The ring tools' rings (ZM Arp, Anton): one as its chain's first MIDI tool reads the chain's zmop ring (the
    input notes' ids; Anton keeps it for N2), else its JACK input; one as a chain's last MIDI tool gives the chain's
    notes to the router's chain return by its ring (ids and parents). Changes only; the expanders hear of a chain
    whose last tool's ring changed (ModulationManager.router_rings_changed)"""
    want = {}
    for chain in chains.values():
        iz = getattr(chain, "zmop_index", None)
        slots = getattr(chain, "midi_slots", None) or ()
        for i, slot in enumerate(slots):
            for proc in slot:
                if not is_ring_tool(proc) or not callable(getattr(getattr(proc, "engine", None), "set_input_ring", None)):
                    continue
                ring = None
                if i == 0 and iz is not None and iz >= 0:
                    ring = lib_zyncore.zmop_get_out_ring(iz) or None
                want[("in", proc.id)] = (proc, ring)
        if iz is not None and iz >= 0:
            want[("chain", iz)] = (None, chain_return_ring(chain))
    for key, (proc, ring) in want.items():
        if _tool_rings.get(key, "unset") == ring:
            continue
        if key[0] == "in":
            proc.engine.set_input_ring(ring)
        elif lib_zyncore.zmip_set_chain_ring(key[1], ring) != 0:
            logger.warning(f"The router refused a MIDI tool's ring for chain zmop {key[1]}")
            continue
        _tool_rings[key] = ring
    for key in [k for k in _tool_rings if k not in want]:
        if key[0] == "chain":
            lib_zyncore.zmip_set_chain_ring(key[1], None)
        del _tool_rings[key]
    seen = {cid: chain_tool_ring(chain) for cid, chain in chains.items()}
    seen = {cid: ring for cid, ring in seen.items() if ring}
    if seen != _tool_rings_seen:
        _tool_rings_seen.clear()
        _tool_rings_seen.update(seen)
        _tell_expanders()


def _tell_expanders():
    """The modulation manager's expanders read their chains' rings again (a thread of its own: the caller holds
    the autoconnect lock)"""
    modulation = getattr(state_manager, "modulation", None)
    tell = getattr(modulation, "router_rings_changed", None)
    if callable(tell):
        Thread(target=tell, name="tool rings", daemon=True).start()


def chain_midi_sources(chains):
    """For each chain id, the chain ids whose MIDI goes to it: their MIDI outputs to chains, the processors' own
    ports mapped to a chain (Anton's port map)"""
    feeds = {cid: set() for cid in chains}
    for sid, chain in chains.items():
        for out in getattr(chain, "midi_out", None) or ():
            if isinstance(out, int) and out in feeds and out != sid:
                feeds[out].add(sid)
    for proc in list(chain_manager.processors.values()):
        get_routes = getattr(getattr(proc, "engine", None), "get_midi_port_routes", None)
        if not callable(get_routes):
            continue
        try:
            routes = get_routes()
        except Exception:
            continue
        for _src, kind, arg in routes:
            sid = getattr(proc, "chain_id", None)
            if kind == "to-chain" and arg in feeds and sid in chains and sid != arg:
                feeds[arg].add(sid)
    return feeds


def _has_zmop(chain):
    iz = getattr(chain, "zmop_index", None)
    return iz is not None and iz >= 0


def chain_return_port(dst_chain, src_chain):
    """The return stage input a source chain's MIDI to a destination chain goes to, None: past the destination's
    zmop (its first processors, as before)"""
    stage = chain_return_stage.get(getattr(dst_chain, "chain_id", None), 0)
    if not stage or not _has_zmop(src_chain):
        return None
    return f"ZynMidiReturn{stage}:ch{src_chain.zmop_index}_in"


def update_chain_returns():
    """The return stages of the chains fed by other chains and the chain return routes in the router; a staged
    chain's input (chain.midi_in) is its stage's output port then. The caller holds the lock"""
    chains = dict(chain_manager.chains)
    feeds = chain_midi_sources(chains)
    depth = {}

    def stage_of(cid, seen=()):
        if cid in depth:
            return depth[cid]
        srcs = [s for s in feeds.get(cid, ()) if _has_zmop(chains[s]) and s not in seen]
        d = 0
        if srcs and _has_zmop(chains[cid]):
            d = 1 + max(stage_of(s, seen + (cid,)) for s in srcs)
        depth[cid] = d
        return d

    direct_chain_inputs.clear()
    for cid, chain in chains.items():
        stage = stage_of(cid)
        if stage > ZMR_MAX_STAGES:
            logger.warning(f"Chain {cid} is fed through {stage} chains: its chains' MIDI reaches it past its zmop")
            stage = 0
        if feeds.get(cid) and (not stage or any(not _has_zmop(chains[s]) for s in feeds[cid])):
            direct_chain_inputs.add(cid)
        chain_return_stage[cid] = stage
    for cid in [c for c in chain_return_stage if c not in chains]:
        del chain_return_stage[cid]
    want = {}
    for cid, chain in chains.items():
        if not _has_zmop(chain):
            continue
        iz = chain.zmop_index
        stage = chain_return_stage.get(cid, 0)
        if lib_zyncore.zmop_get_return_stage(iz) != stage and not lib_zyncore.zmop_set_return_stage(iz, stage):
            logger.error(f"Can't give chain {cid} the MIDI return stage {stage}")
            chain_return_stage[cid] = stage = 0
            direct_chain_inputs.add(cid)
        port = f"ZynMidiReturn{stage}:ch{iz}_out" if stage else f"ZynMidiRouter:ch{iz}_out"
        if getattr(chain, "midi_in", None) != [port]:
            chain.midi_in = [port]
            rebuild = getattr(chain, "_rebuild_midi_routes", None)
            if callable(rebuild):
                rebuild()
        for sid in feeds.get(cid, ()):
            if stage and _has_zmop(chains[sid]):
                want[(iz, chains[sid].zmop_index)] = 1
    for (iz, isrc), routed in list(_chain_return_routes.items()):
        if (iz, isrc) not in want:
            lib_zyncore.zmop_set_route_from(iz, lib_zyncore.zmip_get_chain_index(isrc), 0)
            del _chain_return_routes[(iz, isrc)]
    for key in want:
        if key not in _chain_return_routes:
            lib_zyncore.zmop_set_route_from(key[0], lib_zyncore.zmip_get_chain_index(key[1]), 1)
            _chain_return_routes[key] = 1
    # (the chains' own MIDI routes were rebuilt with the new inputs above: their outputs to chains are
    # resolved to the stages' inputs in _midi_autoconnect)
    try:
        update_tool_rings(chains)
    except Exception as e:
        logger.warning(f"Can't set the MIDI tools' rings => {e}")


def chain_zmop_procs(chain):
    """The processors a chain's MIDI input (its zmop) feeds: its first MIDI tools, else its first
    synth; and all its modulators, side by side (those with a MIDI input get it): a modulation
    chain's (docs/modulation.md "Modulation chains"), an instrument chain's local modulators
    (docs/modulation.md "Local modulators": the chain's own notes)"""
    procs = list(chain.get_processors(type="MIDI Tool", slot=0))
    if not procs and not chain.is_modulation():
        procs = list(chain.get_processors(type="Synth", slot=0))
    return procs + chain.get_modulators()


def add_processor_port_routes(required_routes):
    """Routes from processors' own MIDI outputs to destinations (engines with
    get_midi_port_routes(): Anton's port map, docs/anton-engine.md "Port map"): a MIDI output
    device by its uid (hardware outs, USB devices, the USB gadget) or another chain's input; and
    "port": any MIDI output (a regex, e.g. a controller's) to the engine's own input port arg (norns:
    a controller's pad notes into its "grid in")"""
    for proc in list(chain_manager.processors.values()):
        get_routes = getattr(getattr(proc, "engine", None), "get_midi_port_routes", None)
        if not callable(get_routes):
            continue
        try:
            routes = get_routes()
        except Exception as e:
            logger.warning(f"Can't get the MIDI port routes of {proc.get_jackname(True)} => {e}")
            continue
        for src, kind, arg in routes:
            if kind == "dev":
                dsts = [p.name for p in devices_out if p is not None and p.aliases and p.aliases[0] == arg]
            elif kind == "to-chain":
                dst_chain = chain_manager.get_chain(arg)
                ret = chain_return_port(dst_chain, chain_manager.get_chain(getattr(proc, "chain_id", None)))
                dsts = [ret] if ret else chain_midi_input_ports(dst_chain)
            elif kind == "port":
                if arg in required_routes:
                    for port in _get_ports(src, is_midi=True, is_output=True):
                        required_routes[arg].add(port.name)
                continue
            else:
                dsts = []
            for dst in dsts:
                if dst in required_routes:
                    required_routes[dst].add(src)


def add_internal_midi_devices():
    """zynthian's internal MIDI sources as input devices (devices_in): zynseq (ZMIP_STEP), the SMF
    player (ZMIP_SEQ) and CV/Gate (a stand-in without a JACK port), when they aren't yet. Before the
    renderer's MIDI routes, which resolve "any device" from devices_in"""
    idev = state_manager.get_zmip_step_index()
    if devices_in[idev] is None:
        src_ports = _get_ports("zynseq:output", is_midi=True, is_output=True)
        if src_ports:
            devices_in[idev] = src_ports[0]
            update_midi_port_aliases(src_ports[0])
    idev = state_manager.get_zmip_seq_index()
    if devices_in[idev] is None:
        src_ports = _get_ports("zynsmf:midi_out", is_midi=True, is_output=True)
        if src_ports:
            devices_in[idev] = src_ports[0]
            update_midi_port_aliases(src_ports[0])
    idev = state_manager.get_zmip_int_index()
    if devices_in[idev] is None:
        devices_in[idev] = fake_port("CV/Gate")


def add_renderer_midi_routes(required_routes):
    """Routes into the modulation renderer's MIDI inputs (zynmod:midi_in_N, docs/zynmod.md "M2b"):
    a modulation chain's zmop output (its ZM modulators taking notes), a MIDI input device, all of
    them, or the ones routed to a chain (MIDI CC modulators), resolved here so they follow zmops,
    devices and routing coming and going"""
    try:
        modulation = getattr(state_manager, "modulation", None)
        get = getattr(modulation, "get_renderer_midi_routes", None)
        routes = get() if callable(get) else ()
    except Exception as e:
        logger.warning(f"Can't get the modulation renderer's MIDI routes => {e}")
        return
    for spec, dst in routes:
        if not dst or dst not in required_routes:
            continue
        kind, arg = spec
        srcs = []
        if kind == "chain":
            chain = chain_manager.get_chain(arg)
            for port_name in (chain.midi_in if chain is not None else []):
                srcs += [p.name for p in _get_ports(port_name, is_midi=True, is_output=True)]
        elif kind == "device":
            srcs = [p.name for p in devices_in if p is not None and not isinstance(p, fake_port)
                    and p.aliases and p.aliases[0] == arg]
        elif kind == "devices":
            # (not CV/Gate's stand-in: no JACK port)
            srcs = [p.name for p in devices_in if p is not None and not isinstance(p, fake_port)]
        elif kind == "chain_cc":
            # a MIDI CC's chain input: the devices routed to the chain's zmop (the modulator filters
            # the chain's channel; the zmop's own output drops CCs in synth chains)
            chain = chain_manager.get_chain(arg[0])
            iz = getattr(chain, "zmop_index", None)
            if iz is not None and iz >= 0:
                for i, p in enumerate(devices_in):
                    if p is None or isinstance(p, fake_port):
                        continue
                    try:
                        if lib_zyncore.zmop_get_route_from(iz, i) > 0:
                            srcs.append(p.name)
                    except Exception:
                        pass
        for src in srcs:
            required_routes[dst].add(src)


def add_renderer_expander_routes(required_routes):
    """MPE expanders (docs/zynmod.md "MPE expander"): an instrument chain with an expander gets its
    MIDI through it. Whatever would feed the chain's synth (its zmop, its last MIDI tool, other chains'
    MIDI) goes into the expander's input (zynmod:mpe_in_N) instead, and the synth gets the expander's
    output (zynmod:mpe_out_N) only. Without the expander the routes are the usual ones again."""
    try:
        modulation = getattr(state_manager, "modulation", None)
        get = getattr(modulation, "get_renderer_expander_routes", None)
        routes = get() if callable(get) else ()
    except Exception as e:
        logger.warning(f"Can't get the MPE expanders' routes => {e}")
        return
    for chain_id, xin, xout in routes:
        chain = chain_manager.get_chain(chain_id)
        if chain is None or not xin or not xout:
            continue
        if xin not in required_routes:
            continue
        if not chain.synth_slots:
            add_midi_out_expander_routes(required_routes, chain, xin, xout)
            continue
        proc = chain.synth_slots[0][0]
        jackname = proc.get_jackname(True)
        if not jackname:
            continue
        dst_ports = _get_ports(jackname, is_midi=True, is_input=True)
        if not dst_ports:
            continue
        dst = dst_ports[0].name
        srcs = required_routes.get(dst, set())
        required_routes[xin] |= {src for src in srcs if src != xout}
        required_routes[dst] = {xout}


def _midi_dst_port(dst_name):
    """A MIDI input port by its name or an alias (a chain's MIDI output device), None"""
    dst_ports = _get_ports(re.escape(dst_name), is_input=True, is_midi=True)
    if dst_ports:
        return dst_ports[0].name
    try:
        port = jclient.get_port_by_name(dst_name)
    except Exception:
        return None
    return port.name if port is not None and port.is_midi and port.is_input else None


def add_midi_out_expander_routes(required_routes, chain, xin, xout):
    """A MIDI-out chain with per-note modulation (docs/zynmod.md "External MPE devices"): what the chain
    sends to its output devices (its zmop's port, its last MIDI tool) goes into the expander's input,
    and each device gets the expander's output instead. The devices' other sources (other chains, the
    router's device output, the clock) stay. Outputs to other chains keep the chain's plain MIDI"""
    routes = chain_manager.get_chain_midi_routing(chain.chain_id) or {}
    for out in chain.get_midi_out_devices():
        dst = _midi_dst_port(out)
        if dst is None or dst not in required_routes:
            continue
        srcs = set()
        for src_name in routes.get(out, ()):
            src_ports = _get_ports(src_name, is_output=True, is_midi=True)
            if src_ports:
                srcs.add(src_ports[0].name)
        srcs.discard(xout)
        required_routes[dst] -= srcs
        required_routes[xin] |= srcs
        required_routes[dst].add(xout)


# The autoconnect passes failing since their last complete one ("audio", "MIDI"): logged once
_failed_passes = set()


def _pass_result(kind, err):
    """Log an autoconnect pass that failed (err) once until one completes (err None). The caller
    has set its deferred flag again: the autoconnect thread redoes the pass"""
    if err is None:
        if kind in _failed_passes:
            _failed_passes.discard(kind)
            logger.info(f"Autoconnect: the {kind} pass completes again")
        return
    if kind in _failed_passes:
        logger.debug(f"Autoconnect: the {kind} pass failed again => {err}")
        return
    _failed_passes.add(kind)
    # A JACK port gone meanwhile is a race the next pass resolves; anything else wants its traceback
    logger.warning(f"Autoconnect: the {kind} pass failed, retried on the next cycle => {err}",
                   exc_info=not isinstance(err, jack.JackError))


def midi_autoconnect():
    """Connect all expected MIDI routes"""

    global deferred_midi_connect
    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        # The time in JACK calls of a pass: the JACK watchdog's (zynthian_jack_watchdog.py)
        with JACK_CALLS.section("MIDI autoconnect pass"):
            _midi_autoconnect()
    except Exception as e:
        deferred_midi_connect = True
        _pass_result("MIDI", e)
    else:
        _pass_result("MIDI", None)
    finally:
        release_lock()


def _midi_autoconnect():
    """midi_autoconnect() body: the caller holds the mutex lock"""

    global deferred_midi_connect
    deferred_midi_connect = False
    # This pass covers the ports registered so far (the requests during it start a new burst)
    prompt_pass.cancel()

    # logger.info("ZynAutoConnect: MIDI ...")
    global zyn_routed_midi, ext_clock_zmip

    new_idev = []  # List of newly detected input ports
    reused_idev = []  # Those of them not in their own former slot (its input mode may be another device's)

    # Chain-to-chain MIDI through the router: the return stages (their clients' ports before the graph is
    # read), the chains' inputs
    update_chain_returns()

    # Create graph of required chain routes as sets of sources indexed by destination
    required_routes = {}
    all_midi_dst = _get_ports(is_input=True, is_midi=True)
    for dst in all_midi_dst:
        required_routes[dst.name] = set()
    # (a port registered meanwhile, e.g. a new chain's, can be listed by the lookups below but not here: the
    # routes to it are added with setdefault, and connected in this pass)

    # The MIDI ports which loaded HID drivers keep away from zynthian (e.g. the Maschine Mk2's
    # own USB MIDI port: using it disturbs the HID connection which its driver uses)
    claimed = state_manager.ctrldev_manager.get_hid_claimed_midi_dev_ids()

    # Connect MIDI Input Devices to ZynMidiRouter ports (zmips)
    busy_idevs = []
    for hwsp in hw_midi_src_ports:
        if claimed and get_port_dev_id(hwsp) in claimed:
            continue
        devnum = None
        # logger.debug("Connecting MIDI Input {}".format(hwsp))
        try:
            # Device is already registered, takes the number
            devnum = devices_in.index(hwsp)
        except:
            # else register it, taking its last slot if free, else the first free one
            uid = hwsp.aliases[0] if hwsp.aliases else hwsp.name
            devnum = take_free_zmip(uid)
            if devnum is not None:
                if last_zmip_by_uid.get(uid) != devnum:
                    reused_idev.append(devnum)
                devices_in[devnum] = hwsp
                devices_in_uid[devnum] = uid
                last_zmip_by_uid.pop(uid, None)
                new_idev.append(devnum)
                logger.debug(f"Connected MIDI-in device {devnum}: {hwsp.name}")
        if devnum is not None:
            busy_idevs.append(devnum)

            # Enable external MIDI-clock sync for the configured device
            if ext_clock_device_name and devices_in[devnum].aliases and devices_in[devnum].aliases[0] == ext_clock_device_name:
                ext_clock_zmip = devnum

            # Try to connect ctrldev driver's RT MIDI processor between input device and zmip
            try:
                driver = state_manager.ctrldev_manager.drivers[devnum]
            except:
                driver = None
            if driver and driver.midiproc:
                mpjn = driver.midiproc_jackname
                logger.debug(f"Found a ctrldev MIDI processor for zmip {devnum} => {mpjn}")
                # Only while its client is there (one starting later, e.g. an external one, see
                # set_external_midiproc: its ports' registration brings a prompt pass), else the
                # device to the zmip directly
                zmip_port = f"ZynMidiRouter:dev{devnum}_in"
                mp_in = f"{mpjn}:in_1"
                if zmip_port in required_routes and mp_in in required_routes:
                    required_routes[zmip_port].add(f"{mpjn}:out_1")
                    required_routes[mp_in].add(hwsp.name)
                    continue
            # else => Connect input device to zmip directly
            zmip_port = f"ZynMidiRouter:dev{devnum}_in"
            if zmip_port not in required_routes:
                # ZynMidiRouter's ports are not there yet (startup): connect at the next run
                deferred_midi_connect = True
                continue
            required_routes[zmip_port].add(hwsp.name)

    for i in range(0, max_num_devs):
        # Delete disconnected input devices from list and unload driver
        if i not in busy_idevs and devices_in[i] is not None:
            logger.debug(f"Disconnected MIDI-in device {i}: {_port_name(devices_in[i])}")
            if is_audio2midi_zmip(i):
                state_manager.forget_audio2midi_port(i, devices_in[i].aliases[0])
            elif is_norns_record_zmip(i):
                # (the next device in the slot: the defaults, routed to all chains)
                lib_zyncore.zmip_set_flag_active_chain(i, 1)
                update_midi_in_dev_mode(i)
                for zmop in range(16):
                    lib_zyncore.zmop_set_route_from(zmop, i, 1)
            uid = devices_in_uid.pop(i, None)
            if uid is not None and not isinstance(devices_in[i], fake_port):
                last_zmip_by_uid[uid] = i
                if is_mpe_keygrid_port_name(uid):
                    state_manager.forget_mpe_keygrid_port(i, uid)
                elif is_mpe_device_uid(uid):
                    # (an MPE device's MULTI mode isn't the default of the device that takes the slot next)
                    lib_zyncore.zmip_set_flag_active_chain(i, 1)
                    update_midi_in_dev_mode(i)
            devices_in[i] = None
            # Disable external MIDI clock sync when device is disconnected
            if ext_clock_zmip == i:
                ext_clock_zmip = -1
            # Unload device drivers
            state_manager.ctrldev_manager.unload_driver(i)
            state_manager.ctrldev_manager.forget_identity(i)

    # Connect MIDI Output Devices
    busy_odevs = []
    for hwdp in hw_midi_dst_ports:
        if claimed and get_port_dev_id(hwdp) in claimed:
            continue
        devnum = None
        # logger.debug("Connecting MIDI Output {}".format(hwdp))
        try:
            # if the device is already registered, takes the number
            devnum = devices_out.index(hwdp)
        except:
            # else register it, taking the first free port
            for i in range(max_num_devs):
                if devices_out[i] is None:
                    devnum = i
                    devices_out[devnum] = hwdp
                    devices_out_name[devnum] = hwdp.aliases[0]
                    logger.debug(f"Connected MIDI-out device {devnum}: {hwdp.name}")
                    break
        if devnum is not None:
            required_routes[hwdp.name].add(f"ZynMidiRouter:dev{devnum}_out")
            busy_odevs.append(devnum)

    # Delete disconnected output devices from list
    for i in range(0, max_num_devs):
        if i not in busy_odevs and devices_out[i] is not None:
            logger.debug(f"Disconnected MIDI-out device {i}: {_port_name(devices_out[i])}")
            devices_out[i] = None
            devices_out_name[i] = None

    # Chain MIDI routing
    # TODO: Handle processors with multiple MIDI ports
    for chain_id, chain in chain_manager.chains.items():
        # Add chain internal routes
        routes = dict(chain_manager.get_chain_midi_routing(chain_id))
        for dst in list(routes):
            if isinstance(dst, int):
                # Destination is a chain: through the router (its return stage), else its first processors
                route = routes.pop(dst)
                dst_chain = chain_manager.get_chain(dst)
                ret = chain_return_port(dst_chain, chain) if dst_chain else None
                if ret:
                    routes[ret] = route
                elif dst_chain:
                    if dst_chain.midi_slots:
                        for proc in dst_chain.midi_slots[0]:
                            routes[proc.engine.get_jackname()] = route
                    elif dst_chain.synth_slots:
                        proc = dst_chain.synth_slots[0][0]
                        routes[proc.engine.get_jackname()] = route

        for dst_name in routes:
            dst_ports = _get_ports(re.escape(dst_name), is_input=True, is_midi=True)
            if not dst_ports:
                # Try to get destiny port by alias
                try:
                    dst_ports = [jclient.get_port_by_name(dst_name)]
                except:
                    pass
            if dst_ports:
                for src_name in routes[dst_name]:
                    src_ports = _get_ports(src_name, is_output=True, is_midi=True)
                    if src_ports:
                        required_routes.setdefault(dst_ports[0].name, set()).add(src_ports[0].name)

        if chain.is_midi():
            # Add chain MIDI outputs => Route chain's MIDI output to other chains
            if chain.midi_thru:
                dests = []
                for out in chain.midi_out:
                    ret = chain_return_port(chain_manager.get_chain(out), chain) if out in chain_manager.chains else None
                    if ret:
                        dests.append(ret)
                    elif out in chain_manager.chains:
                        chain_midi_first_procs = chain_manager.get_processors(out, "MIDI Tool", 0)
                        if not chain_midi_first_procs:
                            chain_midi_first_procs = chain_manager.get_processors(out, "Synth", 0)
                        for processor in chain_midi_first_procs:
                            for dst in _get_ports(processor.get_jackname(True), is_midi=True, is_input=True):
                                dests.append(dst.name)
                    else:
                        pass
                        # dests.append(out)
                # ... from last MIDI processor (MIDI2MIDI)
                if chain.midi_slots:
                    for processor in chain.midi_slots[-1]:
                        proc_jack_name = processor.get_jackname(True)
                        if proc_jack_name:
                            src_ports = _get_ports(proc_jack_name, is_midi=True, is_output=True)
                            if src_ports:
                                for dst in dests:
                                    required_routes.setdefault(dst, set()).add(src_ports[0].name)
                # ... from an audio2MIDI processor
                for slot in chain.audio_slots:
                    for processor in slot:
                        proc_jack_name = processor.get_jackname(True)
                        if proc_jack_name:
                            src_ports = _get_ports(proc_jack_name, is_midi=True, is_output=True)
                            if src_ports:
                                for dst in dests:
                                    required_routes.setdefault(dst, set()).add(src_ports[0].name)

            # Add MIDI router outputs => Connects zmop to chain's input
            src_ports = []
            for port_name in chain.midi_in:
                src_ports += _get_ports(port_name, is_midi=True, is_output=True)
            if src_ports:
                # Connect to first slot, excluding clippy and processors without a JACK client (ZM
                # modulators, the MM strip: an empty name would match every MIDI input)
                for dst_proc in chain_zmop_procs(chain):
                    if dst_proc.eng_code == "CL" or not dst_proc.get_jackname(True):
                        continue
                    dst_ports = _get_ports(dst_proc.get_jackname(True), is_midi=True, is_input=True)
                    if dst_ports:
                        for src in src_ports:
                            dst = dst_ports[0]
                            required_routes.setdefault(dst.name, set()).add(src.name)

    # Processors with MIDI outputs of their own mapped to destinations (Anton's port map)
    add_processor_port_routes(required_routes)

    # MPE expanders in instrument chains' MIDI paths (docs/zynmod.md "MPE expander")
    add_renderer_expander_routes(required_routes)

    # zynseq, the SMF player and CV/Gate as MIDI input devices
    add_internal_midi_devices()

    # The modulation renderer's MIDI inputs (ZM modulators, docs/zynmod.md "M2b"): after the internal
    # devices are in devices_in, so a MIDI CC listening to any device has zynseq from the first run on
    add_renderer_midi_routes(required_routes)

    # Connect zynseq output to ZynMidiRouter:step_in: the only JACK edge between the two, so the
    # router runs after zynseq in every cycle (zynseq reads what it records from the router's step
    # ring, not from a port: no feedback edge, sequenced notes reach the chains in the same cycle)
    required_routes["ZynMidiRouter:step_in"].add("zynseq:output")
    route_zynseq_record_inputs()

    # Connect MIDI clock output to selected MIDI output devices
    if midi_clock_output_ports:
        for idev, port in enumerate(devices_out):
            if port and port.aliases and port.aliases[0] in midi_clock_output_ports:
                try:
                    required_routes[port.name].add("zynseq:clock")
                except:
                    logger.warning(f"Unable to connect MIDI clock to '{port}'")

    # Connect zynseq clock input
    if 0 <= ext_clock_zmip <= len(devices_in) and devices_in[ext_clock_zmip]:
        required_routes["zynseq:clock_in"] = {devices_in[ext_clock_zmip].name}
    else:
        ext_clock_zmip = -1

    # Connect zynsmf output to ZynMidiRouter:seq_in
    required_routes["ZynMidiRouter:seq_in"].add("zynsmf:midi_out")

    # zynsmf records the chains' MIDI outputs from the router's output rings (state manager
    # attach_zynsmf_record_rings), not through JACK: no router -> zynsmf -> router loop

    # Add engine's controller-feedback to ZynMidiRouter:ctrl_in
    # Each engine sending controller feedback should use a different zmip
    # Only setBfree is using this, so we have just one: "ctrl_in"
    for proc in chain_manager.processors.values():
        try:
            if proc.engine.options["ctrl_fb"]:
                ports = _get_ports(proc.get_jackname(True), is_midi=True, is_output=True)
                required_routes["ZynMidiRouter:ctrl_in"].add(ports[0].name)
                ctrl_fb_procs.append(proc)
                # logger.debug(f"Routed controller feedback from {proc.get_jackname(True)}")
        except Exception as e:
            # logger.error(f"Can't route controller feedback from {proc.get_name()} => {e}")
            pass

    # Remove from control feedback list those processors removed from chains
    for i, proc in enumerate(ctrl_fb_procs):
        if proc.id not in chain_manager.processors:
            del ctrl_fb_procs[i]

    # Connect ZynMidiRouter:ctrl_out to enabled MIDI-FB ports (MIDI-Controller FeedBack)
    # TODO => We need a new mechanism for this!! Or simply use the ctrldev drivers
    # for port in hw_midi_dst_ports:
    # if get_port_aliases(port)[0] in zynthian_gui_config.enabled_midi_fb_ports:
    # required_routes[port.name].add("ZynMidiRouter:ctrl_out")

    # Remove mod-ui routes
    for dst in list(required_routes.keys()):
        if dst.startswith("effect_"):
            required_routes.pop(dst)
    # Workaround for mod-host auto routing
    try:
        port = jclient.get_port_by_name("mod-host:midi_in")
        current_routes = jclient.get_all_connections(port)
        for src in current_routes:
            if not src.name.startswith("ZynMidiRouter"):
                jclient.disconnect(src, port)
    except:
        pass

    # Connect and disconnect routes
    for dst, sources in required_routes.items():
        if dst not in zyn_routed_midi:
            zyn_routed_midi[dst] = []
        try:
            current_routes = jclient.get_all_connections(dst)
        except Exception as e:
            current_routes = []
            logger.warning(e)
        for src in current_routes:
            if src.name in sources:
                sources.remove(src.name)
                continue
            if src.name in zyn_routed_midi[dst]:
                try:
                    jclient.disconnect(src, dst)
                except:
                    pass
                zyn_routed_midi[dst].remove(src.name)
        for src in sources:
            try:
                jclient.connect(src, dst)
                zyn_routed_midi[dst].append(src)
            except:
                pass

    # The recording offsets: the loops through zynthian as now connected
    update_record_offset_loops()

    # Connect clippy
    for port in _get_ports("clippy", is_midi=True, is_input=True):
        try:
            jclient.connect("zynseq:clippy", port)
        except:
            pass  # Don't care about already connected ports

    # Reapply existing config (e.g. device connected after startup or autoload new drivers
    midi_capture_state = {}
    for i in new_idev:
        try:
            uid = devices_in[i].aliases[0]
            state = state_manager.zs3['zs3-0']['midi_capture'][uid]
            try:
                state = state_manager.zs3[state_manager.last_zs3_id]['midi_capture'][uid]
            except:
                pass # Only load last state if it exists, else use zs3-0
            midi_capture_state[uid] = state
        except:
            if i in reused_idev:
                # A device without a stored state starts in active chain mode (the MPE devices in MULTI,
                # below), not in the mode of the device the slot had; its own slot keeps its mode
                lib_zyncore.zmip_set_flag_active_chain(i, 1)
                update_midi_in_dev_mode(i)
            state_manager.ctrldev_manager.load_driver(i)
    if midi_capture_state:
        state_manager.set_midi_capture_state(midi_capture_state)
    # Audio to MIDI converter outputs are routed only as configured (not to every chain by default)
    for i in new_idev:
        if is_audio2midi_zmip(i):
            uid = devices_in[i].aliases[0]
            state_manager.restore_audio2midi_port(i, uid, uid in midi_capture_state)
    # A norns' record output: zynseq only (MULTI mode: the channels as the script plays them), no chain
    for i in new_idev:
        if is_norns_record_zmip(i):
            lib_zyncore.zmip_set_flag_active_chain(i, 0)
            update_midi_in_dev_mode(i)
            for zmop in range(16):
                lib_zyncore.zmop_set_route_from(zmop, i, 0)
    # The ease-mpe keygrids: their settings again when they come back
    for i in new_idev:
        if is_mpe_keygrid_zmip(i):
            uid = devices_in[i].aliases[0]
            state_manager.restore_mpe_keygrid_port(i, uid, uid in midi_capture_state)
    # The MPE devices (the keygrids by default): MULTI mode, their zone
    for i in new_idev:
        if is_mpe_input_zmip(i):
            apply_mpe_device(i)
    # Only the converter outputs routed to chains are analysed
    state_manager.update_audio2midi_outputs()


def audio_autoconnect():
    global deferred_audio_connect
    # Get Mutex Lock
    if not acquire_lock():
        return
    try:
        with JACK_CALLS.section("audio autoconnect pass"):
            _audio_autoconnect()
    except Exception as e:
        deferred_audio_connect = True
        _pass_result("audio", e)
    else:
        _pass_result("audio", None)
    finally:
        release_lock()


def _audio_autoconnect():
    """audio_autoconnect() body: the caller holds the mutex lock"""

    global deferred_audio_connect
    deferred_audio_connect = False

    # Workaround for mod-monitor auto routing
    for port in hw_audio_dst_ports:
        for i in range(1, 3):
            try:
                jclient.disconnect(f"mod-monitor:out_{i}", port)
            except:
                pass

    # Create graph of required chain routes as sets of sources indexed by destination
    required_routes = {}

    all_audio_dst = _get_ports(is_input=True, is_audio=True)
    for dst in all_audio_dst:
        required_routes[dst.name] = set()
    # (a port registered meanwhile, e.g. a new chain's, can be listed by the lookups below but not here: the
    # routes to it are added with setdefault, and connected in this pass)

    # Chain audio routing. The processors' CV ports are audio ports, but not part of the audio routes
    cv_names = get_cv_port_names()
    for chain_id in chain_manager.chains:
        chain = chain_manager.get_chain(chain_id)
        if not chain.is_audio():
            continue
        routes = chain_manager.get_chain_audio_routing(chain_id)
        for dst in list(routes):
            if isinstance(dst, int):
                # Destination is a chain
                route = routes.pop(dst)
                dst_chain = chain_manager.get_chain(dst)
                if dst_chain:
                    if dst_chain.is_synth():
                        proc = dst_chain.synth_slots[0][0]
                        if proc.type == "Special":
                            routes[proc.get_jackname()] = route
                    else:
                        for proc in chain_manager.chains[dst].audio_slots[0]:
                            #TODO: Handle empty chain
                            jackname = proc.get_jackname()
                            if jackname.startswith("zynmixer"):
                                jackname += f":input_{proc.mixer_chan:02d}"
                            routes[jackname] = route
        for dst in routes:
            mapped = map_hw_audio_dst(dst)
            if mapped is not None:
                # The main output setting, or system:playback_N without "system" ports (PipeWire)
                dst_ports = mapped
            elif dst in sidechain_ports:
                # This is an exact match so we do want to route exactly this
                dst_ports = get_audio_ports(f"^{dst}$", is_input=True, is_audio=True)
            else:
                # This may be a client name that will return all input ports, including side-chain inputs
                dst_ports = without_cv_ports(get_audio_ports(dst, is_input=True, is_audio=True), cv_names)
                # Remove side-chain (no route) destinations
                for port in list(dst_ports):
                    if port.name in sidechain_ports:
                        dst_ports.remove(port)
            dst_count = len(dst_ports)

            for src_name in routes[dst]:
                src_ports = without_cv_ports(get_audio_ports(src_name, is_output=True, is_audio=True), cv_names)
                # Auto mono/stereo routing
                source_count = len(src_ports)
                if source_count and dst_count:
                    for i in range(min(2, max(source_count, dst_count))):
                        src = src_ports[min(i, source_count - 1)]
                        dst = dst_ports[min(i, dst_count - 1)]
                        required_routes.setdefault(dst.name, set()).add(src.name)

    try:
        # Connect metronome to aux
        required_routes["zynmixer_bus:input_01a"].add("zynseq:metronome")
        required_routes["zynmixer_bus:input_01b"].add("zynseq:metronome")

        # Connect solo trunk
        required_routes[f"zynmixer_bus:solo_a"].add("zynmixer_chan:solo_a")
        required_routes[f"zynmixer_bus:solo_b"].add("zynmixer_chan:solo_b")

        # Connect PFL
        required_routes[f"zynmixer_bus:pfl_in_a"].add("zynmixer_chan:pfl_out_a")
        required_routes[f"zynmixer_bus:pfl_in_b"].add("zynmixer_chan:pfl_out_b")
        try:
            outs = zynthian_gui_config.pfl_output.split("+")
            if len(outs) == 1:
                outs.append(outs[0])
            hw_ports = get_hw_audio_dst_ports()
            required_routes[hw_ports[int(outs[0])-1].name].add("zynmixer_bus:pfl_out_a")
            required_routes[hw_ports[int(outs[1])-1].name].add("zynmixer_bus:pfl_out_b")
        except:
            pass

        # Connect global audio player to aux
        if state_manager.audio_player and state_manager.audio_player.jackname:
            ports = get_audio_ports(state_manager.audio_player.jackname, is_output=True, is_audio=True)
            required_routes["zynmixer_bus:input_01a"].add(ports[0].name)
            required_routes["zynmixer_bus:input_01b"].add(ports[1].name)
    except Exception as e:
        logger.warning(e)

    # Connect audio inputs to the audio to MIDI converter inputs (mixed into each). Not connected by default: a
    # converter input only analyses audio while connected.
    capture_ports = None
    for a2m_input, audio_in in zip(AUDIO2MIDI_INPUTS, state_manager.audio2midi_in):
        if a2m_input in required_routes:
            if capture_ports is None:
                capture_ports = get_audio_capture_ports()
            for i in audio_in:
                try:
                    required_routes[a2m_input].add(capture_ports[i - 1].name)
                except:
                    pass

    # The modulation renderer's routes (docs/zynmod.md): a CV source => zynmod:cv_in_N,
    # zynmod:cv_out_N => a CV input, zynmod:order_out => a jalv's order port (automation_in). Kept
    # here so they come back after an engine restarts.
    try:
        modulation = getattr(state_manager, "modulation", None)
        for src, dst in (modulation.get_renderer_routes() if modulation is not None else ()):
            if dst in required_routes:
                required_routes[dst].add(src)
    except Exception as e:
        logger.warning(f"Can't get the modulation renderer's routes => {e}")

    # Remove mod-ui routes
    for dst in list(required_routes.keys()):
        if dst.startswith("mod-monitor:"):
            required_routes.pop(dst)

    # Replicate main output to headphones
    hp_ports = get_audio_ports("Headphones:playback", is_input=True, is_audio=True)
    main_ports = get_main_output_ports()
    if len(hp_ports) >= 2 and main_ports:
        required_routes[hp_ports[0].name] = required_routes[main_ports[0].name]
        required_routes[hp_ports[1].name] = required_routes[main_ports[-1].name]

    # Enable zynmixer internal normalised routes and remove corresponding jack graph connections
    if "zynmixer_bus:input_00a" in required_routes and "zynmixer_bus:input_00b" in required_routes:
        for chan in range(2, state_manager.zynmixer_bus.MAX_NUM_CHANNELS):
            bus_route_a = f"zynmixer_bus:output_{chan:02d}a"
            bus_route_b = f"zynmixer_bus:output_{chan:02d}b"
            if bus_route_a in required_routes["zynmixer_bus:input_00a"] and bus_route_b in required_routes["zynmixer_bus:input_00b"]:
                required_routes["zynmixer_bus:input_00a"].remove(bus_route_a)
                required_routes["zynmixer_bus:input_00b"].remove(bus_route_b)
                state_manager.zynmixer_bus.normalise(chan, 1)
            else:
                state_manager.zynmixer_bus.normalise(chan, 0)

    # Connect and disconnect routes
    for dst, sources in required_routes.items():
        if dst not in zyn_routed_audio:
            zyn_routed_audio[dst] = sources
        else:
            zyn_routed_audio[dst] = zyn_routed_audio[dst].union(sources)
        try:
            current_routes = jclient.get_all_connections(dst)
        except Exception as e:
            current_routes = []
            logger.warning(e)
        for src in current_routes:
            if src.name in sources:
                continue
            if src.name in zyn_routed_audio[dst]:
                try:
                    jclient.disconnect(src.name, dst)
                except:
                    pass
                zyn_routed_audio[dst].remove(src.name)
        for src in sources:
            try:
                jclient.connect(src, dst)
                zyn_routed_audio[dst].append(src.name)
            except:
                pass


# The main mix bus's default output (zynthian_chain.reset): the first two hardware outputs
MAIN_OUTPUT_DEFAULT = "^system:playback_1$|^system:playback_2$"


def _port_regex(name):
    """A jack port name as an exact-match regular expression"""
    return "^" + "".join("\\" + c if c in ".^$*+?()[]{}|\\" else c for c in name) + "$"


def get_main_output_ports():
    """The main mix bus's output ports: the configured ones (ZYNTHIAN_AUDIO_MAIN_OUTPUT: port names
    separated by "|") when present, else the first two hardware outputs"""
    names = [n for n in zynthian_gui_config.main_output.split("|") if n]
    if names:
        ports = []
        for name in names:
            ports += get_audio_ports(_port_regex(name), is_input=True, is_audio=True)
        if len(ports) == len(names):
            return ports
    return get_hw_audio_dst_ports()[:2]


def map_hw_audio_dst(dst):
    """The ports of a chain output that names hardware outputs by zynthian's conventions, or None
    to resolve dst as it is: the main default output -> the main output setting;
    "system:playback_N" when there are no "system" ports (PipeWire names them after the device)
    -> the N-th hardware output"""
    if dst == MAIN_OUTPUT_DEFAULT:
        return get_main_output_ports()
    if "system:playback_" not in dst or _get_ports("system:playback", is_input=True, is_audio=True):
        return None
    hw_ports = get_hw_audio_dst_ports()
    ports = []
    for n in re.findall(r"system:playback_(\d+)", dst):
        i = int(n) - 1
        if 0 <= i < len(hw_ports) and hw_ports[i] not in ports:
            ports.append(hw_ports[i])
    return ports


def get_hw_audio_dst_ports():
    ports = get_audio_ports("system:playback", is_input=True, is_audio=True, is_physical=True)
    if not ports:
        # PipeWire (pipewire-jack) names the hardware ports after their device, not "system"
        ports = get_audio_ports(is_input=True, is_audio=True, is_physical=True)
    if jack_audio_device == "Dummy":
        # Remove first two ports
        for port in list(ports):
            if port.name in ["system:playback_1", "system:playback_2"]:
                ports.remove(port)
    return ports + get_audio_ports("zynaout", is_input=True, is_audio=True)


def update_hw_audio_ports():
    global alsa_audio_srcs, alsa_audio_dests

    dirty = False
    if zynthian_gui_config.hotplug_audio_enabled:
        # Add new devices
        for device in get_alsa_audio_devices(True, "hotplug"):
            if device not in zynthian_gui_config.disabled_audio_out:
                dirty |= start_alsa_out(device)
        for device in get_alsa_audio_devices(False, "hotplug"):
            if device not in zynthian_gui_config.disabled_audio_in:
                dirty |= start_alsa_in(device)

        # Remove disconnected devices
        for device in list(alsa_audio_srcs):
            try:
                while True:
                    # Flush all messages or remove device
                    proc = alsa_audio_srcs[device]
                    line = proc.readline()
                    if line.startswith("err"):
                        proc.terminate()
                        alsa_audio_srcs.pop(device)
                        dirty = True
                        break
                    elif not line:
                        break
            except:
                continue
        for device in list(alsa_audio_dests):
            try:
                while True:
                    # Flush all messages or remove device
                    proc = alsa_audio_dests[device]
                    line = proc.readline()
                    if line.startswith("err"):
                        proc.terminate()
                        alsa_audio_dests.pop(device)
                        dirty = True
                        break
                    elif not line:
                        break
            except:
                continue
    if dirty:
        # Rebuild chain audio routes
        try:
            sleep(0.5) # Have to wait for jack to finish registering ports
            for chain in chain_manager.chains.values():
                chain.rebuild_audio_graph()
        except Exception as e:
            logger.error(e)

    return dirty


def enable_hotplug():
    zynthian_gui_config.hotplug_audio_enabled = 1
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO": str(zynthian_gui_config.hotplug_audio_enabled)}, True)
    update_hw_audio_ports()
    audio_autoconnect()


def disable_hotplug():
    zynthian_gui_config.hotplug_audio_enabled = 0
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO": str(zynthian_gui_config.hotplug_audio_enabled)}, True)
    stop_all_alsa_in_out()


def enable_audio_input_device(device, enable=True):
    if enable:
        if start_alsa_in(device):
            if device in zynthian_gui_config.disabled_audio_in:
                zynthian_gui_config.disabled_audio_in.remove(device)
            audio_autoconnect()
    else:
        stop_alsa_in(device)
        if device not in zynthian_gui_config.disabled_audio_in:
            zynthian_gui_config.disabled_audio_in.append(device)
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO_DISABLED_IN": ",".join(zynthian_gui_config.disabled_audio_in)}, True)


def enable_audio_output_device(device, enable=True):
    if enable:
        if start_alsa_out(device):
            if device in zynthian_gui_config.disabled_audio_out:
                zynthian_gui_config.disabled_audio_out.remove(device)
            audio_autoconnect()
    else:
        stop_alsa_out(device)
        if device not in zynthian_gui_config.disabled_audio_out:
            zynthian_gui_config.disabled_audio_out.append(device)
    zynconf.save_config({"ZYNTHIAN_HOTPLUG_AUDIO_DISABLED_OUT": ",".join(zynthian_gui_config.disabled_audio_out)}, True)


def get_alsa_audio_devices(playback, filter):
    devices = []
    for card in alsaaudio.pcms(alsaaudio.PCM_PLAYBACK if playback else alsaaudio.PCM_CAPTURE):
        if card == jack_audio_device:
            continue
        if card.startswith("hw:"):
            device = card[8:card.find(",")]
            if device == "Dummy" or device == jack_audio_device:
                continue
            if playback:
                if filter == "hotplug" and zynthian_gui_config.tts_enabled and device == zynthian_gui_config.tts_soundcard:
                    continue
                elif filter == "tts" and zynthian_gui_config.hotplug_audio_enabled and device not in zynthian_gui_config.disabled_audio_out:
                    continue
            devices.append(device)
    return devices

def _drain_output(proc, name):
    """Read alsa_in/alsa_out's output (it prints on xruns): a full pty would block it"""
    # Imported here: zyngine imports zynautoconnect
    from zyngine.zynthian_pty_drain import pty_drain
    pty_drain(proc, name)


def _end_alsa_proc(proc):
    from zyngine.zynthian_pty_drain import stop_pty_drain
    stop_pty_drain(proc)
    try:
        proc.terminate(force=True)
        proc.close(force=True)
    except Exception as e:
        logger.debug(f"Can't end {proc.args} => {e}")


def start_alsa_in(device):
    global alsa_audio_srcs
    if device in alsa_audio_srcs:
        return False
    proc = pexpect.spawn(f"alsa_in -d hw:{device} -j zynain_{device}", encoding="utf-8", timeout=0.1)
    if proc.exitstatus:
        return False
    _drain_output(proc, f"alsa_in {device}")
    alsa_audio_srcs[device] = proc
    for i in range(10):
        ports = get_audio_ports(f"zynain_{device}")
        if ports:
            for i, port in enumerate(ports):
                port.set_alias(f"{device} {i + 1}")
            return True
        sleep(0.1)
    logger.warning(f"Failed to set {device} aliases")
    return True


def stop_alsa_in(device):
    global alsa_audio_srcs
    if device not in alsa_audio_srcs:
        return False
    _end_alsa_proc(alsa_audio_srcs.pop(device))
    return True


def start_alsa_out(device):
    global alsa_audio_dests
    if device in alsa_audio_dests:
        return False
    proc = pexpect.spawn(f"alsa_out -d hw:{device} -j zynaout_{device}", encoding="utf-8", timeout=0.1)
    if proc.exitstatus:
        return False
    _drain_output(proc, f"alsa_out {device}")
    alsa_audio_dests[device] = proc
    for i in range(10):
        ports = get_audio_ports(f"zynaout_{device}")
        if ports:
            for i, port in enumerate(ports):
                port.set_alias(f"{device} {i + 1}")
            return True
        sleep(0.1)
    logger.warning(f"Failed to set {device} aliases")
    return True


def stop_alsa_out(device):
    global alsa_audio_dests
    if device not in alsa_audio_dests:
        return False
    _end_alsa_proc(alsa_audio_dests.pop(device))
    return True


def stop_all_alsa_in_out():
    for device in get_alsa_audio_devices(False, "hotplug"):
        stop_alsa_in(device)
    for device in get_alsa_audio_devices(True, "hotplug"):
        stop_alsa_out(device)


# Connect mixer to the ffmpeg recorder
def audio_connect_ffmpeg(timeout=2.0):
    t = 0
    while t < timeout:
        try:
            # TODO: Do we want post fader, post effects feed?
            #  => It's just for recording video tutorials, but if the recorded video is about post-fader effects ...
            jclient.connect("zynmixer_bus:output_00a", "ffmpeg:input_1")
            jclient.connect("zynmixer_bus:output_00b", "ffmpeg:input_2")
            return
        except:
            sleep(0.1)
            t += 0.1


def get_audio_capture_ports():
    """Get list of hardware audio inputs"""

    ports = get_audio_ports("system", is_output=True, is_audio=True, is_physical=True)
    if not ports:
        # PipeWire (pipewire-jack) names the hardware ports after their device, not "system"
        ports = get_audio_ports(is_output=True, is_audio=True, is_physical=True)
    if jack_audio_device == "Dummy":
        # Remove first two ports
        for port in list(ports):
            if port.name in ["system:capture_1", "system:capture_2"]:
                ports.remove(port)
    return ports + get_audio_ports("zynain", is_output=True, is_audio=True)


def build_midi_port_name(port):
    """Get default uid and friendly name for a port

    port - Jack port object
    returns - Tuple (uid, name)
    """

    if port is None:
        return "", ""
    if port.name.startswith("ttymidi:MIDI"):
        return port.name, "DIN-5 MIDI"
    elif port.name.startswith("ZynMaster"):
        return port.name, "CV/Gate"
    elif port.name.startswith("zynseq"):
        return port.name, "Step Sequencer"
    elif port.name.startswith("zynsmf"):
        return port.name, "MIDI player"
    elif port.name.startswith("ZynMidiRouter:seq_in"):
        return port.name, "Router Feedback"
    elif port.name.startswith("jackmidiola"):
        return port.name, "DMX"
    elif port.name.startswith("jacknetumpd:netump_"):
        ep_name = jack.get_property(port.uuid, "UMPEndpointName")
        if ep_name:
            ep_name = ep_name[0].decode("utf-8")
            return f"NET:ump_{port.name[19:]}/{ep_name}", ep_name
        return f"NET:ump_{port.name[19:]}", "Network MIDI 2.0"
    elif port.name.startswith("jackrtpmidid:rtpmidi_"):
        return f"NET:rtp_{port.name[21:]}", "RTP MIDI"
    elif port.name.startswith("QmidiNet:"):
        return f"NET:qmidi_{port.name[9:]}", "QmidiNet"
    elif port.name.endswith(" Client:TouchOSC Bridge"):
        return f"NET:touchosc_{port.name.split()[0][6:]}", "TouchOSC"
    elif port.name in AUDIO2MIDI_PORTS:
        output = AUDIO2MIDI_PORTS.index(port.name)
        return AUDIO2MIDI_UIDS[output], f"Audio \u2794 MIDI {output + 1}"
    elif port.name.startswith("BLE_MIDI:"):
        return port.aliases[0], port.aliases[1]
    elif is_mpe_keygrid_port_name(port.name):
        return port.name, mpe_keygrid_name(port.name)
    elif is_norns_record_port_name(port.name):
        return port.name, norns_record_name(port.name)
    elif is_dbm_note_port_name(port.name):
        # (the uid is the port's name: the client's name is the controller's model)
        return port.name, dbm_note_port_friendly_name(port.name)
    elif zynthian_pipewire_ports.is_pipewire_midi_port(port.name):
        # PipeWire (pipewire-jack): no ALSA aliases, uid and device ID from the port name
        try:
            siblings = [p.name for p in _get_ports("Midi-Bridge:", is_midi=True,
                                                          is_output=port.is_output, is_input=port.is_input)]
        except Exception:
            siblings = []
        names = zynthian_pipewire_ports.pipewire_midi_port_name(port.name, siblings)
        if names:
            return names

    idx = 0
    port_name = port.shortname  # an alias without the device name parts

    if port.aliases and (port.aliases[0].startswith("in-hw-") or port.aliases[0].startswith("out-hw-")):
        # Uninitiated port
        try:
            # USB ports
            io, hw, card, slot, idx, port_name = port.aliases[0].split('-', 5)
            with open(f"/proc/asound/card{card}/midi0", "r") as f:
                config = f.readlines()
                port_name = config[0].strip()
                n_inputs = 0
                n_outputs = 0
                for line in config:
                    if line.startswith("Input"):
                        n_inputs += 1
                    elif line.startswith("Output"):
                        n_outputs += 1
            if port_name == "f_midi":
                port_name = "USB HOST"
                if port.is_output:
                    uid = "USB:f_midi OUT 1"
                else:
                    uid = "USB:f_midi IN 1"
            else:
                with open(f"/proc/asound/card{card}/usbbus", "r") as f:
                    usbbus = f.readline()
                tmp = re.findall(r'\d+', usbbus)
                bus = int(tmp[0])
                address = int(tmp[1])
                usb_port_nos = usb.core.find(
                    bus=bus, address=address).port_numbers
                uid = f"{bus}"
                for i in usb_port_nos:
                    uid += f".{i}"
                uid = f"USB:{uid}/{port_name}"
                if port.is_input and n_inputs > 1:
                    port_name = f"{port_name} {int(idx) + 1}"
                elif port.is_output and n_outputs > 1:
                    port_name = f"{port_name} {int(idx) + 1}"

        except:
            uid = port.name
        if port.is_input:
            uid += f" OUT {int(idx) + 1}"
        else:
            uid += f" IN {int(idx) + 1}"
        return uid, port_name
    elif len(port.aliases) > 1:
        return port.aliases[0], port.aliases[1]
    elif len(port.aliases) > 0:
        return port.aliases[0], port.shortname
    else:
        return port.name, port.shortname


def get_port_friendly_names():
    return midi_port_names


def update_midi_port_aliases(port):
    """Set the uid and friendly name of port in aliases 0 & 1

    port - JACK port object
    returns - True if port aliases have changed
    """

    alias1 = alias2 = None
    try:
        alias1, alias2 = (build_midi_port_name(port))
        if len(port.aliases) == 2 and port.aliases[0] == alias1 and port.aliases[1] == alias2:
            return False

        # Clear current aliases - blunt!
        for alias in port.aliases:
            port.unset_alias(alias)

        # Set aliases
        port.set_alias(alias1)
        if alias1 in midi_port_names:  # User defined names
            port.set_alias(midi_port_names[alias1])
        else:
            if alias2:
                port.set_alias(alias2)
            else:
                port.set_alias(alias1)
    except:
        #logger.warning(f"Unable to set alias for port {port.name}")
        if alias1 is None:  # no name for the port
            return False
        # Do the trick for pw-jack
        port.aliases = [alias1, alias2]
        return True
    return True


def update_hid_drivers():
    """Load the drivers of the HID devices which are there (drivers without MIDI port, see
    zynthian_ctrldev_manager), with the state the last ZS3 has for them, as midi_autoconnect
    does for new MIDI devices"""
    global deferred_midi_connect
    try:
        manager = state_manager.ctrldev_manager
    except AttributeError:
        return
    for uid in manager.update_hid_drivers():
        # The driver may claim MIDI ports (get_hid_claimed_midi_dev_ids): connect again
        deferred_midi_connect = True
        try:
            state = state_manager.zs3['zs3-0']['midi_capture'][uid]
            try:
                state = state_manager.zs3[state_manager.last_zs3_id]['midi_capture'][uid]
            except:
                pass
            state_manager.set_midi_capture_state({uid: state})
        except:
            pass


def autoconnect():
    """Connect expected routes and disconnect unexpected routes"""
    update_hw_midi_ports()
    midi_autoconnect()
    audio_autoconnect()


def get_hw_src_ports():
    return hw_midi_src_ports


def get_hw_dst_ports():
    return hw_midi_dst_ports


def auto_connect_thread():
    """Thread to run autoconnect, checking if physical (hardware) interfaces have changed, e.g. USB plug"""

    deferred_timeout = 2  # Period to run deferred connect (in seconds)
    next_check = monotonic()  # Run at startup
    do_audio = False
    do_midi = False

    while not exit_flag:
        if not paused_flag:
            # One section per round (its passes, the port and device checks): the time the thread spends
            # in JACK calls, for the JACK watchdog (zynthian_jack_watchdog.py); not its waits for the lock
            with JACK_CALLS.section("autoconnect round"):
                try:
                    prompt = prompt_pass.take(monotonic())
                    if prompt:
                        # A port that matters registered (cb_jack_port_registration): the MIDI pass now
                        update_hw_midi_ports()
                        do_midi = True
                    if monotonic() >= next_check:
                        next_check = monotonic() + deferred_timeout
                        # Check if hardware MIDI ports changed, e.g. USB inserted/removed
                        if update_hw_midi_ports():
                            do_midi = True
                        # Load the drivers of HID devices which were plugged in
                        update_hid_drivers()
                        # Check if requested to run midi connect (slow)
                        if deferred_midi_connect:
                            do_midi = True
                        # Check if dynamic (hot-plug) audio changed
                        if update_hw_audio_ports():
                            do_audio = True
                        # Check if requested to run audio connect (slow)
                        if deferred_audio_connect:
                            do_audio = True

                    if do_midi:
                        try:
                            midi_autoconnect()
                        finally:
                            if prompt:
                                prompt_pass.done(monotonic())
                        do_midi = False
                    elif record_offset_check and acquire_lock():
                        # A connection or the buffer size changed (not by a pass): the loops again
                        try:
                            update_record_offset_loops()
                        finally:
                            release_lock()

                    if do_audio:
                        audio_autoconnect()
                        do_audio = False

                except Exception as err:
                    #logger.error(err)
                    logging.exception(traceback.format_exc())

        # Sleep until the next port check instead of polling (stop() wakes the thread)
        # (or a prompt pass is due: cb_jack_port_registration wakes the thread, PromptPass says when)
        if paused_flag:
            timeout = deferred_timeout
        else:
            wake_at = next_check
            due = prompt_pass.due()
            if due is not None:
                wake_at = min(wake_at, due)
            timeout = max(0.0, wake_at - monotonic())
        wake_event.wait(timeout)
        wake_event.clear()


def acquire_lock():
    """Acquire mutex lock

    Returns : True on success or False if lock not available
    """

    # if log_level==logging.DEBUG:
    # calframe = inspect.getouterframes(inspect.currentframe(), 2)
    # logger.debug("Waiting for lock, requested from '{}'...".format(format(calframe[1][3])))
    try:
        lock.acquire()
    except:
        return False
    # logger.debug("... lock acquired!!")
    return True


def release_lock():
    """Release mutex lock"""

    # if log_level==logging.DEBUG:
    # calframe = inspect.getouterframes(inspect.currentframe(), 2)
    # logger.debug("Lock released from '{}'".format(calframe[1][3]))
    try:
        lock.release()
    except:
        logger.warning("Attempted to release unlocked mutex")


def init():
    global num_devs_in, num_devs_out, max_num_devs, max_num_chains
    global devices_in, devices_out, devices_out_name

    num_devs_in = state_manager.get_num_midi_devs_in()
    num_devs_out = state_manager.get_num_midi_devs_out()
    max_num_devs = state_manager.get_max_num_midi_devs()
    max_num_chains = state_manager.get_num_zmop_chains()

    logger.info(f"Initializing {num_devs_in} slots for MIDI input devices")
    while len(devices_in) < num_devs_in:
        devices_in.append(None)
    while len(devices_in_mode) < num_devs_in:
        devices_in_mode.append(None)
    logger.info(f"Initializing {num_devs_out} slots for MIDI output devices")
    while len(devices_out) < num_devs_out:
        devices_out.append(None)
        devices_out_name.append(None)

    update_midi_in_dev_mode_all()
    update_system_audio_aliases()


def start(sm):
    """Initialise autoconnect and start MIDI port checker

    sm : State manager object
    """

    global exit_flag, jclient, thread, lock, chain_manager, state_manager, hw_audio_dst_ports, sidechain_map

    if jclient:
        return  # Already started

    exit_flag = False
    state_manager = sm
    chain_manager = sm.chain_manager

    try:
        jclient = jack.Client("Zynthian_autoconnect")
        jclient.set_xrun_callback(cb_jack_xrun)
        jclient.set_port_registration_callback(cb_jack_port_registration)
        jclient.set_property_change_callback(cb_jack_property_change)
        jclient.set_port_connect_callback(cb_jack_port_connect)
        jclient.set_blocksize_callback(cb_jack_blocksize)
        jclient.activate()
    except Exception as e:
        logger.error(f"Can't connect with Jack Audio Server ({e})")

    init()

    # Get System Playback Ports
    hw_audio_dst_ports = get_hw_audio_dst_ports()
    try:
        with open(f"{zynconf.config_dir}/sidechain.json", "r") as file:
            sidechain_map = json.load(file)
    except Exception as e:
        logger.error(f"Can't load sidechain map ({e})")

    # Create Lock object (Mutex) to avoid concurrence problems. The UI main thread takes it (e.g. chain
    # routing changes) while the autoconnect thread may reach UI code holding it: MainLoopLock avoids deadlocks.
    lock = MainLoopLock(reentrant=False)

    # Start port change checking thread
    thread = Thread(target=auto_connect_thread, args=())
    thread.daemon = True  # thread dies with the program
    thread.name = "Autoconnect"
    thread.start()


def stop():
    """Reset state and stop autoconnect thread"""

    global exit_flag, jclient, thread, lock, hw_audio_dst_ports
    exit_flag = True
    wake_event.set()
    if thread:
        thread.join()
        thread = None

    if acquire_lock():
        release_lock()
        lock = None

    hw_audio_dst_ports = []

    stop_all_alsa_in_out()

    if jclient:
        jclient.deactivate()
        jclient = None


def pause():
    global paused_flag
    paused_flag = True


def resume():
    global paused_flag
    paused_flag = False


def is_running():
    """Check if autoconnect thread is running

    Returns : True if running"""

    global thread
    if thread:
        return thread.is_alive()
    return False

def reset_xruns():
    """Reset the xrun counter"""

    global xruns
    xruns = 0

class PromptPass:
    """A prompt MIDI pass after the registration of a port that matters (prompt_pass_port): a replugged
    device, a restarted client of a chain's MIDI output. Without it the port waits for the thread's
    deferred pass (up to 2 s; 0.85..1.76 s measured on PipeWire), and the notes played meanwhile are lost.

    Coalesced: the first request of a burst (a USB device registers several ports, a client restart
    unregisters and registers) is due after `debounce` s, each further one moves that on by `debounce`,
    at most to `max_delay` s after the first. Rate-limited: a pass is not due before `min_interval` s
    after the previous prompt pass ended, so a burst of registrations (startup, a snapshot load opening
    many clients) costs one pass per interval at most, not one per port. The clock is the caller's
    (monotonic seconds): unit-testable with fake times. The JACK notification thread requests, the
    autoconnect thread takes; a small lock of its own keeps the two consistent."""

    def __init__(self, debounce=0.03, max_delay=0.12, min_interval=0.25):
        self.debounce = debounce
        self.max_delay = max_delay
        self.min_interval = min_interval
        self._lock = Lock()
        self._first = None      # the burst's first request, None: none pending
        self._due = None        # when the burst's pass is due (before the rate limit)
        self._last_end = None   # when the last prompt pass ended
        self.requests = 0       # counters (tests, measurements)
        self.passes = 0

    def request(self, now):
        with self._lock:
            self.requests += 1
            if self._first is None:
                self._first = now
            self._due = min(now + self.debounce, self._first + self.max_delay)

    def due(self):
        """When the pending pass may run, None: none pending"""
        with self._lock:
            if self._due is None:
                return None
            if self._last_end is None:
                return self._due
            return max(self._due, self._last_end + self.min_interval)

    def take(self, now):
        """True (and the request cleared) if the pending pass is due: the caller runs it, then done().
        A request during the pass starts a new burst"""
        due = self.due()
        if due is None or now < due:
            return False
        with self._lock:
            self._first = self._due = None
            self.passes += 1
        return True

    def done(self, now):
        with self._lock:
            self._last_end = now

    def cancel(self):
        """A MIDI pass starting (_midi_autoconnect: a prompt one, the deferred one, a load's request)
        covers what is pending"""
        with self._lock:
            self._first = self._due = None


prompt_pass = PromptPass()

# The virtual MIDI ports treated as hardware (_update_hw_midi_ports), by client (the DrivenByMoss note
# clients also where a driver interposes them: the pass wires them)
_HW_LIKE_MIDI_CLIENTS = ("QmidiNet", "jackrtpmidid", "jacknetumpd", "RtMidiIn Client", "RtMidiOut Client",
                         AUDIO2MIDI_CLIENT, MPE_KEYGRID_CLIENT, DBM_NOTE_CLIENT_PREFIX)


def prompt_pass_port(port):
    """True if a newly registered port wants a prompt MIDI pass (PromptPass): a MIDI port of a hardware
    device (or a virtual one treated as such), a port a chain's MIDI output names (name or alias), a
    known MPE device's, a MIDI return stage's (ZynMidiReturn*), an Anton or clapjack processor's. Other
    ports (a new engine's during a load: the load requests its own pass) keep the deferred pass. Runs in
    JACK's notification thread: reads only, any error means "no"."""
    try:
        if not port.is_midi:
            return False
        name = port.name
        client = name.split(":", 1)[0]
        if port.is_physical or client.startswith("ZynMidiReturn") or client.startswith(_HW_LIKE_MIDI_CLIENTS):
            return True
        aliases = None
        if chain_manager is not None:
            for chain in list(chain_manager.chains.values()):
                for out in getattr(chain, "midi_out", None) or ():
                    if not isinstance(out, str):
                        continue
                    if out == name:
                        return True
                    if aliases is None:
                        aliases = port.aliases
                    if out in aliases:
                        return True
            for proc in list(chain_manager.processors.values()):
                code = getattr(proc, "eng_code", "") or ""
                if (code == "AT" or code.startswith("CP")) and proc.get_jackname(True) == client:
                    return True
        if mpe_device_uids:
            if aliases is None:
                aliases = port.aliases
            if any(mpe_device_uids.get(uid) for uid in aliases[:1] or (name,)):
                return True
    except Exception:
        return False
    return False


def cb_jack_port_registration(port, register):
    """A port appeared: autoconnect on the thread's next pass (deferred, in at most 2 s); a MIDI port
    that matters (prompt_pass_port) gets a prompt MIDI pass, a few tens of ms later (PromptPass).

    The routes are only made when requested, mostly right after a change (snapshot load, chain
    edit). With PipeWire (pipewire-jack) the ports another client registers reach this client
    asynchronously: an engine has started (jalv showed its prompt) before its ports are listed
    here, so the pass right after a change can miss them, and nothing connected them until the
    next request (factory snapshot 006-Tide in CI: the main chain's compressor, the last
    processor started, never connected to the main output). jackd lists new ports at once; there
    this is a redundant deferred pass. Runs in JACK's notification thread: only sets the flags (and
    requests the prompt pass, waking the thread)."""
    global deferred_audio_connect, deferred_midi_connect
    if register:
        deferred_audio_connect = True
        deferred_midi_connect = True
        if prompt_pass_port(port):
            prompt_pass.request(monotonic())
            wake_event.set()


def wait_for_ports(names, timeout=2.0):
    """Wait until each JACK port name pattern (a processor's jackname, as the routes use them)
    matches a port, at most timeout seconds. With pipewire-jack a client's new ports are listed
    here a while after the client registered them (cb_jack_port_registration); jackd lists them
    at once. Returns the patterns still without a port."""
    pending = [name for name in dict.fromkeys(names) if name]
    if jclient is None:
        return pending
    deadline = monotonic() + timeout
    while True:
        still = []
        for name in pending:
            try:
                if not _get_ports(name):
                    still.append(name)
            except Exception:
                pass
        pending = still
        if not pending or monotonic() >= deadline:
            return pending
        sleep(0.02)


def cb_jack_xrun(delayed_usecs: float):
    """Jack xrun callback

    delayed_usecs : Period of delay caused by last jack xrun
    """

    if not state_manager.power_save_mode and not paused_flag:
        global xruns
        xruns += 1
        logger.warning(f"Jack Audio XRUN! =>count: {xruns}, delay: {delayed_usecs}us")
        if delayed_usecs:
            state_manager.status_xrun = 2
        else:
            state_manager.status_xrun = 1


def cb_jack_port_connect(a, b, connect):
    """A connection was made or broken: the recording offsets' loops again (the thread's next run, at once).
    Runs in JACK's notification thread: only sets the flag"""
    global record_offset_check
    record_offset_check = True
    wake_event.set()


def cb_jack_blocksize(blocksize):
    """The period changed: the auto part of the recording offsets (a period per loop) again. Runs in JACK's
    notification thread: only sets the flag"""
    global record_offset_check
    record_offset_check = True
    wake_event.set()


def cb_jack_property_change(subject, key, change):
    """Jack property change callback

    subject : Jack object UUID
    key : Property name
    change : Property change (created, changed, deleted)
    """

    if key != "UMPEndpointName":
        return
    if change not in (jack.PROPERTY_CREATED, jack.PROPERTY_DELETED):
        return

    logger.debug(f"UMP Endpoint change")
    netump_out_ports = _get_ports("jacknetumpd", is_midi=True, is_output=True)
    for port in netump_out_ports:
        update_midi_port_aliases(port)
    request_midi_connect(False)


def get_jackd_cpu_load():
    """Get the JACK CPU load"""

    return jclient.cpu_load()


def get_jackd_samplerate():
    """Get JACK samplerate"""

    return jclient.samplerate


def get_jackd_blocksize():
    """Get JACK block size"""

    return jclient.blocksize


# ------------------------------------------------------------------------------
