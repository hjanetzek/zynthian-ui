# ****************************************************************************
# ZYNTHIAN PROJECT: Zynthian Chain Manager (zynthian_chain_manager)
#
# zynthian chain manager
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
#
# ****************************************************************************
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
# ****************************************************************************

import re
import shutil
import logging
from threading import Lock, Thread, get_ident
from time import monotonic

# Zynthian specific modules
import zynautoconnect
from zyncoder.zyncore import lib_zyncore

from zyngine import *
import zynconf
from zyngine import zynthian_lv2
from zyngine import zynthian_anton_runtime
from zyngine.zynthian_chain import *
from zyngine.zynthian_engine_jalv import *
from zyngine.zynthian_engine_clap import *
from zyngine.zynthian_engine_pianoteq import *
from zyngine.zynthian_signal_manager import zynsigman
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_cc_feedback import zynthian_cc_feedback
from zyngui import zynthian_gui_config

# ----------------------------------------------------------------------------
# Some constants & definitions
# ----------------------------------------------------------------------------

MAX_NUM_MIDI_CHANS = 32
NUDGE_UP    = 0
NUDGE_DOWN  = 1
NUDGE_LEFT  = 2
NUDGE_RIGHT = 3

# Get ZynMidiRouter parameters and limits from lib_zyncore
NUM_ZMOP_CHAINS = lib_zyncore.zmop_get_num_chains()
MAX_NUM_ZMOPS = NUM_ZMOP_CHAINS - 1
NUM_MIDI_DEVS_IN = lib_zyncore.zmip_get_num_devs() + 3  #TODO: Use a constant for this extra capacity
NUM_MIDI_DEVS_OUT = lib_zyncore.zmop_get_num_devs()
MAX_NUM_MIDI_DEVS = min(NUM_MIDI_DEVS_IN, NUM_MIDI_DEVS_OUT)
ZMIP_SEQ_INDEX = lib_zyncore.zmip_get_seq_index()
ZMIP_STEP_INDEX = lib_zyncore.zmip_get_step_index()
ZMIP_INT_INDEX = lib_zyncore.zmip_get_int_index()
ZMIP_CTRL_INDEX = lib_zyncore.zmip_get_ctrl_index()
# MIDI sent by the UI (ui_send_*: ctrldev drivers, websocket keyboard): zyncore has no getter for
# it, ZMIP_FAKE_UI follows ZMIP_CTRL (zynmidirouter.h)
ZMIP_UI_INDEX = ZMIP_CTRL_INDEX + 1
ZMOP_MOD_INDEX = lib_zyncore.zmop_get_mod_index()
ZMOP_STEP_INDEX = lib_zyncore.zmop_get_step_index()

engine2class = {
    "ZY": zynthian_engine_zynaddsubfx,
    "FS": zynthian_engine_fluidsynth,
    "SF": zynthian_engine_sfizz,
    "LS": zynthian_engine_linuxsampler,
    "BF": zynthian_engine_setbfree,
    'JV': zynthian_engine_jalv,
    "CP": zynthian_engine_clap,
    "AE": zynthian_engine_aeolus,
    "PT": zynthian_engine_pianoteq,
    "AP": zynthian_engine_audioplayer,
    "SL": zynthian_engine_sooperlooper,
    "SX": zynthian_engine_sysex,
    "AT": zynthian_engine_anton,
    "MC": zynthian_engine_midi_control,
    "PD": zynthian_engine_puredata,
    "NR": zynthian_engine_norns,
    "MD": zynthian_engine_modui,
    "IR": zynthian_engine_inet_radio,
    "MI": zynthian_engine_audio_mixer,
    "MR": zynthian_engine_audio_mixer,
    "MM": zynthian_engine_modulation_strip,
    "ZM": zynthian_engine_zynmod_modulators,
    "ZA": zynthian_engine_zm_arp,
    "MX": zynthian_engine_alsa_mixer,
    "TP": zynthian_engine_tempo,
    "AM": zynthian_engine_audio2midi,
    'CL': zynthian_engine_clippy
}

CC_NAMES = {
    1: "ModWheel",
    2: "Breath",
    5: "Portamento",
    7: "Volume",
    8: "Balance",
    10: "Pan",
    11: "Expression",
    64: "Sustain Pedal",
    66: "Sostenuto Pedal",
    67: "Soft Pedal",
    71: "Resonance",
    72: "Release",
    73: "Attack",
    74: "Cutoff",
    91: "Reverb",
    92: "Tremolo",
    93: "Chorus",
    94: "Detune"
}

# ----------------------------------------------------------------------------
# MIDI Binding for MIDI output Class
# ----------------------------------------------------------------------------

class zynthian_midi_output_cc_binding:

    def __init__(self, cc):
        self.midi_cc = cc
        self.name = f"CC#{cc}"
        if cc in CC_NAMES:
            self.name += f"-{CC_NAMES[cc]}"

    def midi_control_change(self, val):
        #TODO: Implement send CC to MIDI outputs
        pass


# Programs that engines run, by engine code. In desktop mode an engine whose program isn't
# installed is left out (ZynthianOS has them all): selecting it would add a silent chain.
engine2program = {
    "ZY": "zynaddsubfx",
    "FS": "fluidsynth",
    "SF": "sfizz_jack",
    "LS": "linuxsampler",
    "BF": "setBfree",
    "JV": "jalv",
    "CP": "clapjack",
    "AE": "aeolus",
    "SL": "sooperlooper",
    "NR": "norns-run",
    "PD": "pd",
    "IR": "vlc"
}

# ----------------------------------------------------------------------------
# Zynthian Chain Manager Class
# ----------------------------------------------------------------------------


class zynthian_chain_manager:

    engine_info = None
    single_processor_engines = ["BF", "MD", "PT", "AE", "SL", "IR"]

    def __init__(self, state_manager):
        """ Create an instance of a chain manager

        Manages chains of audio and MIDI processors.
        Each chain consists of zero or more slots.
        Each slot may contain one or more processors.

        state_manager : State manager object
        """

        logging.info("Creating chain manager")

        self.state_manager = state_manager

        self.chains = {}  # Map of chain objects indexed by chain id
        self.zyngine_counter = 0
        self.engine_error = ""          # why the last engine couldn't start (start_engine)  # Appended to engine names for uniqueness
        self.jackname_lock = Lock()  # get_next_jackname: one allocation at a time
        self.jacknames_reserved = {}  # Names given by get_next_jackname, not yet held by an engine: name => (thread id, time)
        self.zyngines = {}  # Map of instantiated engines, indexed by engine code
        self.processors = {}  # Dictionary of processor objects indexed by UID
        self.active_chain = None  # Active chain object => This should NEVER be None!!!
        self.active_midi_chain = None # Chain currently receiving active MIDI input
        self._pinned_chains = 1 # Quantity of pinned chains (shown pinned to right edge of mixer in UI)
        self.last_modulation_chain_id = None # The modulation chain active last (new ZM modulators go there)
        self._removing_all_chains = False # remove_all_chains running: per-chain work done once at the end
        self._restoring_state = 0 # set_state running (nested): chains load as saved, no automatic mixer strip
        self._unused_automate_zctrls = [] # zctrls whose automation binding is checked at the end of remove_all_chains

        self.midi_cc_binding = {} # Lists of zctrls indexed by 32-bit [chain,zmip,chan,cc]
        self.cc_feedback = zynthian_cc_feedback(self) # Sends bound controllers' values back to devices
        self._automate_cc_filter = set() # Set of (chan, cc) of parameter automation CC currently blocked from MIDI outputs in zynmidirouter
        self.midi_output_cc_objs = []
        for i in range(128):
            self.midi_output_cc_objs.append(zynthian_midi_output_cc_binding(i))
        self.rebuild_optimisation_cache()

    # ------------------------------------------------------------------------
    # Engine Management
    # ------------------------------------------------------------------------

    @classmethod
    def get_engine_info(cls):
        """Get engine config from file and add extra info"""

        # Get engines info from file, including standalone engines.
        # Yes, names aren't good. They should be refactored!
        eng_info = zynthian_lv2.get_engines()

        # Don't recalculate if info not changed
        if eng_info == cls.engine_info:
            return cls.engine_info

        cls.engine_info = eng_info
        cls.engine_info["MI"] = {
            "ID": "0",
            "NAME": "Mixer Channel Strip",
            "TITLE": "Mixer Channel Strip",
            "TYPE": "Audio Effect",
            "CAT": "Other",
            "ENABLED": False,
            "INDEX": 0,
            "URL": "",
            "UI": "",
            "DESCR": "Audio mixer channel strip. Provides: fader, balance, mute, solo, mono, phase reverse, M+S, multitrack record arm and effects send level and pre/post fader switching to any mixbus chains.",
            "QUALITY": 5,
            "COMPLEX": 3,
            "EDIT": 0
        }
        cls.engine_info["MR"] = {
            "ID": "1",
            "NAME": "Mixer Return Strip",
            "TITLE": "Mixer Effect Return Strip",
            "TYPE": "Audio Effect",
            "CAT": "Other",
            "ENABLED": False,
            "INDEX": 1,
            "URL": "",
            "UI": "",
            "DESCR": "Audio mixer effect return strip. Provides: fader, balance, mute, solo, mono, phase reverse, M+S & multitrack record arm ",
            "QUALITY": 5,
            "COMPLEX": 2,
            "EDIT": 0
        }
        # The modulation strip of a modulation chain (as MR of a mixbus; not user-listed)
        cls.engine_info["MM"] = {
            "ID": "2",
            "NAME": "Modulation Strip",
            "TITLE": "Modulation Strip",
            "TYPE": "Modulator",
            "CAT": None,
            "ENABLED": False,
            "INDEX": 2,
            "URL": "",
            "UI": "",
            "DESCR": "Modulation chain strip. Provides: amount (scales all the chain's modulation bindings) and hold (suspends them).",
            "QUALITY": 5,
            "COMPLEX": 1,
            "EDIT": 0
        }
        # The ZM modulators (built in, modulation chains only; also in zynthian_lv2's list)
        for key, info in zynthian_lv2.zm_engine_entries().items():
            cls.engine_info.setdefault(key, info)
        # ZM Arp, the native arpeggiator (a MIDI tool, built in)
        cls.engine_info.setdefault("ZA", arp_engine_entry())
        cls.engine_info["MX"] = {
            "NAME": "Audio Levels",
            "TITLE": "Audio Levels",
            "TYPE": "Global",
            "CAT": None,
            "ENGINE": zynthian_engine_alsa_mixer,
            "ENABLED": False
        }
        cls.engine_info["TP"] = {
            "NAME": "Tempo",
            "TITLE": "Tempo",
            "TYPE": "Global",
            "CAT": None,
            "ENGINE": zynthian_engine_tempo,
            "ENABLED": False
        }
        cls.engine_info["AM"] = {
            "NAME": "Audio \u2794 MIDI",
            "TITLE": "Audio \u2794 MIDI",
            "TYPE": "Global",
            "CAT": None,
            "ENGINE": zynthian_engine_audio2midi,
            "ENABLED": False
        }
        # Look for an engine class for each one
        for key, info in cls.engine_info.items():
            try:
                info['ENGINE'] = engine2class[key[0:2]]
                # logging.debug(f"Found engine class for {key}")
            except:
                logging.error(
                    f"Engine {key} has been disabled. Can't find an engine class for it.")
                info['ENGINE'] = None
                info['ENABLED'] = False

        # Desktop mode: leave out engines that can't run here
        if zynconf.desktop_mode:
            for key, info in cls.engine_info.items():
                program = engine2program.get(key[0:2])
                if info['ENGINE'] and program and not shutil.which(program):
                    logging.info(f"Engine {key} not available: '{program}' is not installed")
                    info['ENGINE'] = None
                elif info['ENGINE'] and key[0:2] == "AT" and not zynthian_anton_runtime.library_found():
                    # The Anton runtime is a library (libanton.so.1), not a program
                    logging.info(f"Engine {key} not available: libanton.so.1 is not installed")
                    info['ENGINE'] = None
                elif key[0:2] == "MD":
                    # MOD-UI runs as a ZynthianOS system service
                    info['ENGINE'] = None

        # Complete Pianoteq config
        pt_info = get_pianoteq_binary_info()
        if pt_info and pt_info['api']:
            cls.engine_info['PT']['TITLE'] = pt_info['name']
        else:
            cls.engine_info['PT']['ENGINE'] = None
            cls.engine_info['PT']['ENABLED'] = False

        return cls.engine_info

    @classmethod
    def save_engine_info(cls):
        """Save the engine config to file"""

        zynthian_lv2.save_engines()

    def engine_takes_mpe(self, eng_code):
        """An engine's MPE flag (zynthian_lv2.is_mpe_engine)"""
        return zynthian_lv2.is_mpe_engine(eng_code, (self.engine_info or {}).get(eng_code))

    def set_engine_mpe(self, eng_code, value):
        """Set an engine's MPE flag (the engine config's "MPE", saved): its chains' MPE zones and the MPE
        expanders follow (docs/zynmod.md "Per-note modulation")"""
        info = (self.engine_info or {}).get(eng_code)
        if info is None:
            return False
        info["MPE"] = bool(value)
        if info.get("EDIT", 0) == 0:
            info["EDIT"] = 1
        self.save_engine_info()
        for chain in list(self.chains.values()):
            if chain.synth_slots and chain.synth_slots[0] and chain.synth_slots[0][0].eng_code == eng_code:
                chain.init_MPE()
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None and hasattr(modulation, "poly_changed"):
            modulation.poly_changed()
        return True

    _UNSET = object()

    def set_chain_per_note(self, chain_id, on=None, voices=_UNSET, legato=None, mpe_input=None,
                           bend_range=None, master_bend_range=None, retrigger=None, follow_tool_notes=None,
                           mpe_zone=None, release=None):
        """Per-note modulation of an instrument chain (docs/zynmod.md "Per-note modulation"): on/off,
        voices (1..15, None: the synth's polyphony, else 4; a MIDI-out chain's device 15), legato, a
        repeated key (retrigger: its voice restarts; else a new voice, note-offs end the oldest), notes from MIDI
        tools (follow_tool_notes: they follow the original note's lanes; else rest values), MPE
        controller input (the zmop passes all channels, read as MPE), the bend ranges (semitones: the
        member channels', the master channel's; a MIDI-out chain sends them to its device), the release time
        (release, seconds: a released voice counts as sounding this long without the synth's note ends). Only for a
        synth chain whose synth has the MPE flag or a MIDI-out chain (to switch it off always). The
        modulation manager makes or removes the chain's expander, its local ZM modulators follow it.
        Returns True when applied"""
        chain = self.chains.get(chain_id)
        if chain is None:
            return False
        state = dict(chain.get_per_note_state() or {"voices": chain.per_note_voices,
                                                    "legato": chain.per_note_legato,
                                                    "retrigger": chain.per_note_retrigger,
                                                    "tool_notes": "follow" if chain.per_note_follow_tool_notes
                                                    else None,
                                                    "mpe_input": chain.mpe_input,
                                                    "mpe_zone": chain.mpe_input_zone,
                                                    "bend_range": chain.per_note_bend_range,
                                                    "master_bend_range": chain.per_note_master_bend_range,
                                                    "release": chain.per_note_release})
        want_on = chain.per_note if on is None else bool(on)
        if want_on and not chain.takes_per_note():
            return False
        if voices is not self._UNSET:
            state["voices"] = voices
        if legato is not None:
            state["legato"] = bool(legato)
        if retrigger is not None:
            state["retrigger"] = bool(retrigger)
        if follow_tool_notes is not None:
            state["tool_notes"] = "follow" if follow_tool_notes else None
        if mpe_input is not None:
            state["mpe_input"] = bool(mpe_input)
        if mpe_zone is not None:
            # (MPE controller input's zones: lower, upper, both, auto)
            state["mpe_zone"] = mpe_zone
        if release is not None:
            state["release"] = release
        if bend_range is not None:
            state["bend_range"] = bend_range
        if master_bend_range is not None:
            state["master_bend_range"] = master_bend_range
        if want_on:
            chain.set_per_note_state(state)
        else:
            # (off: the settings stay for the next time)
            chain.set_per_note_state(None)
            chain.per_note_voices = state.get("voices")
            chain.per_note_legato = bool(state.get("legato", False))
            chain.per_note_retrigger = bool(state.get("retrigger", False))
            chain.per_note_follow_tool_notes = state.get("tool_notes") == "follow"
            chain.per_note_release = chain._release(state.get("release"))
            chain.mpe_input = bool(state.get("mpe_input", False))
            zone = state.get("mpe_zone", "lower")
            chain.mpe_input_zone = zone if zone in chain.MPE_INPUT_ZONES else "lower"
            chain.per_note_bend_range = chain._bend_range(state.get("bend_range"), chain.PER_NOTE_BEND_RANGE)
            chain.per_note_master_bend_range = chain._bend_range(state.get("master_bend_range"),
                                                                 chain.PER_NOTE_MASTER_BEND_RANGE)
        self._per_note_changed(chain)
        return True

    def mpe_input_mode(self, chain=None):
        """How a screen that plays a chain through the UI MIDI input (lib_zyncore.ui_send_*) should send
        (docs/modulation.md "Screens that send MPE"). chain: a chain or chain id, None: the active chain.

        {"mode": "mpe", "master": 0 | None, "members": [1..15], "channel": None, "shared": {ch: [ids]}}
            the chain takes MPE: an MPE synth (init_MPE's lower zone, 15 members; on its own channel the
            UI input's and its MPE devices' routes pass all channels), or per-note modulation running with
            "MPE controller input". Lower zone: master channel 0, the
            members 1..15 without zynthian's MIDI master channel (the router drops that channel's
            events from every input). With the MIDI master channel on 0 the zone's master is dropped:
            "master" None, only per-note messages on the members get through.
        {"mode": "channel", "master": None, "members": [], "channel": ch | None, "shared": {}}
            plain notes on the chain's MIDI channel; None (as the UI keyboards: the active chain's
            channel 0..15, else nothing) for a chain on all channels, without a MIDI channel or on
            the MIDI master channel.

        Channels are 0-based. "shared": the MPE channels other chains also receive (the UI input
        reaches every chain's zmop, whatever chain is active): their chain ids by channel; a screen
        may leave those members out."""
        if chain is None:
            chain = self.active_chain
        elif isinstance(chain, int):
            chain = self.chains.get(chain)
        master_chan = zynthian_gui_config.master_midi_channel
        midi_chan = getattr(chain, "midi_chan", None)
        if chain is not None and chain.zmop_index is not None and self._takes_mpe_input(chain):
            master = None if master_chan == 0 else 0
            members = [ch for ch in range(1, 16) if ch != master_chan]
            shared = {}
            for ch in ([master] if master is not None else []) + members:
                ids = [c.chain_id for c in self.chains.values()
                       if c is not chain and c.zmop_index is not None and self._chain_receives(c, ch)]
                if ids:
                    shared[ch] = ids
            return {"mode": "mpe", "master": master, "members": members, "channel": None, "shared": shared}
        channel = midi_chan if isinstance(midi_chan, int) and 0 <= midi_chan < 16 and midi_chan != master_chan else None
        return {"mode": "channel", "master": None, "members": [], "channel": channel, "shared": {}}

    # MPE input devices: which chain they play (docs/modulation.md "MPE input here")

    def _chain_arg(self, chain):
        if chain is None:
            return self.active_chain
        if isinstance(chain, int):
            return self.chains.get(chain)
        return chain

    @staticmethod
    def _mpe_zmips(zmips=None):
        """The MPE devices there (zynautoconnect.get_mpe_input_zmips), only those of zmips if given"""
        there = zynautoconnect.get_mpe_input_zmips()
        if zmips is None:
            return there
        if isinstance(zmips, int):
            zmips = [zmips]
        return [z for z in there if z in zmips]

    def mpe_input_routing(self, chain=None, zmips=None):
        """How the MPE devices (those marked "MPE device", e.g. the keygrids: zynautoconnect.get_mpe_input_zmips;
        zmips: only these, a zmip or a list) reach a chain (chain, chain id, None: the active chain): "on" (all of
        them routed to it and to no other chain), "shared" (routed to it and elsewhere, e.g. the MULTI default:
        every chain), "off" (none routed to it); None without an MPE device or for a chain without MIDI input
        (no zmop: Main, an audio chain)"""
        chain = self._chain_arg(chain)
        zmips = self._mpe_zmips(zmips)
        if not zmips or chain is None or chain.zmop_index is None or chain.zmop_index < 0:
            return None
        here = [bool(lib_zyncore.zmop_get_route_from(chain.zmop_index, zmip)) for zmip in zmips]
        if not any(here):
            return "off"
        others = [c.zmop_index for c in self.chains.values()
                  if c is not chain and c.zmop_index is not None and c.zmop_index >= 0]
        if all(here) and not any(lib_zyncore.zmop_get_route_from(iz, zmip) for iz in others for zmip in zmips):
            return "on"
        return "shared"

    def route_mpe_input(self, chain=None, how="here", zmips=None):
        """Route the MPE devices (zmips: only these, a zmip or a list): "here" only to the chain (unrouted from
        every other zmop), "all" to every chain (the MULTI default), "off" not to the chain (the others
        unchanged), "only" the given devices only to the chain and the other MPE devices not to it (the chain's
        MPE device: each chain its own, several at once). The routing is the devices' (the MIDI capture state,
        kept across a keygrid's re-creation). Returns True when there was something to route"""
        chain = self._chain_arg(chain)
        if how == "only":
            chosen = self._mpe_zmips(zmips)
            others = [z for z in self._mpe_zmips() if z not in chosen]
            if not chosen:
                return False
            if others:
                self.route_mpe_input(chain, "off", others)
            return self.route_mpe_input(chain, "here", chosen)
        zmips = self._mpe_zmips(zmips)
        if not zmips:
            return False
        iz = chain.zmop_index if chain is not None and chain.zmop_index is not None else -1
        if how in ("here", "off") and iz < 0:
            return False
        for zmip in zmips:
            for zmop in range(MAX_NUM_ZMOPS):
                if how == "all":
                    route = True
                elif how == "here":
                    route = zmop == iz
                elif zmop == iz:
                    route = False
                else:
                    continue
                lib_zyncore.zmop_set_route_from(zmop, zmip, route)
        return True

    def mpe_input_devices(self, chain=None):
        """The MPE devices there and how each reaches a chain (chain, chain id, None: the active chain), for the
        MPE input button's choice: [{"zmip", "name", "routing"}] (routing as mpe_input_routing, per device), []
        without an MPE device or for a chain without MIDI input"""
        chain = self._chain_arg(chain)
        result = []
        for zmip in self._mpe_zmips():
            routing = self.mpe_input_routing(chain, [zmip])
            if routing is None:
                return []
            result.append({"zmip": zmip, "name": zynautoconnect.get_mpe_device_name(zmip), "routing": routing})
        return result

    def mpe_input_fixes(self, chain=None):
        """What would make a chain take MPE input (mpe_input_mode "mpe"), for "MPE input here" to offer
        (docs/modulation.md): [] when it takes it, or when nothing would (no synth, per-note modulation
        refused). "per_note": per-note modulation on with MPE controller input (the chain keeps its
        channel for the rest); "mpe_input": per-note modulation on, MPE controller input off: on;
        "mpe_synth": a synth without the MPE flag: the flag (the engine's, everywhere; an MPE synth takes
        MPE on its own channel from its MPE devices)"""
        chain = self._chain_arg(chain)
        if chain is None or chain.zmop_index is None or chain.zmop_index < 0 or chain.takes_mpe_input():
            return []
        try:
            if not chain.is_synth() or not chain.synth_slots or not chain.synth_slots[0]:
                return []
        except Exception:
            return []
        modulation = getattr(self.state_manager, "modulation", None)
        poly = bool(modulation is not None and hasattr(modulation, "poly_supported") and modulation.poly_supported())
        if not chain.takes_per_note():
            return ["mpe_synth"]
        if chain.per_note:
            return ["mpe_input"] if poly and not chain.mpe_input else []
        # (an MPE synth takes MPE on any channel of its own: takes_mpe_input, zynthian_chain.apply_mpe_routes)
        return ["per_note"] if poly else []

    def apply_mpe_input_fix(self, chain, fix):
        """Apply one of mpe_input_fixes(chain); True when applied"""
        chain = self._chain_arg(chain)
        if chain is None or fix not in self.mpe_input_fixes(chain):
            return False
        if fix == "mpe_synth":
            # (an MPE synth takes MPE on its own channel too: from its MPE devices, zynthian_chain.apply_mpe_routes)
            self.set_engine_mpe(chain.synth_slots[0][0].eng_code, True)
            chain.apply_mpe_routes()
        elif fix == "per_note":
            self.set_chain_per_note(chain.chain_id, on=True, mpe_input=True)
        elif fix == "mpe_input":
            self.set_chain_per_note(chain.chain_id, mpe_input=True)
        return True

    def _mpe_input_narrowed(self, zmip, new_zmop):
        """An MPE input device routed to only some of the chains (route_mpe_input "here"): a new
        chain doesn't get it (the default "all chains" does)"""
        others = [c.zmop_index for c in self.chains.values()
                  if c.zmop_index is not None and 0 <= c.zmop_index != new_zmop]
        return any(not lib_zyncore.zmop_get_route_from(iz, zmip) for iz in others)

    @staticmethod
    def _takes_mpe_input(chain):
        """The chain's zmop passes all channels and its synth reads them as MPE (mpe_input_mode)"""
        return chain.takes_mpe_input()

    @staticmethod
    def _chain_receives(chain, ch):
        """The chain's zmop takes MIDI channel ch from the UI input"""
        # (a chain taking MPE gets every channel of the UI input: zynthian_chain.apply_mpe_routes)
        return (chain.midi_chan == ch or chain.midi_chan == 0xFFFF or chain.takes_mpe_input())

    def _per_note_changed(self, chain):
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None and hasattr(modulation, "poly_changed"):
            modulation.poly_changed()
        zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_RENAME_CHAIN, chain_id=chain.chain_id,
                              title=chain.get_title())

    # ------------------------------------------------------------------------
    # Chain Management
    # ------------------------------------------------------------------------

    def add_chain(self, chain_id, midi_chan=None, midi_thru=False, audio_thru=False, zmop_index=None,
                  title="", chain_pos=None, fast_refresh=True):
        """Add a chain

        chain_id: UID of chain (None to get next available)
        midi_chan : MIDI channel associated with chain
        midi_thru : True to enable MIDI thru for empty chain (Default: False)
        audio_thru : True to enable audio thru for empty chain (Default: False)
        zmop_index : MIDI router output (Default: None)
        title : Chain title (Default: None)
        chain_pos : Position to insert chain (Default: End)
        fast_refresh : False to trigger slow autoconnect (Default: Fast autoconnect)
        Returns : Chain ID or None if chain could not be created
        """

        self.state_manager.start_busy("add_chain", "Adding Chain")

        # If not chain ID has been specified, create new unique chain ID
        if chain_id is None:
            chain_id = 1
            while chain_id in self.chains:
                chain_id += 1
        chain_id = int(chain_id)

        if chain_pos is None:
            chain_pos = len(self.chains) - 1

        # If Main chain ...
        if chain_id == 0:  # main
            midi_thru = False
            audio_thru = True

        # If the chain already exists, update and return
        if chain_id in self.chains:
            self.chains[chain_id].midi_thru = midi_thru
            self.chains[chain_id].audio_thru = audio_thru
            self.state_manager.end_busy("add_chain")
            return chain_id

        # Enable sequencer channel
        if midi_chan is not None:
            self.state_manager.zynseq.enable_channel(midi_chan, True)

        """
        # Enable launcher sequences if not used by other chain
        if midi_chan is not None:
            enable_sequences = True
            for chain in self.chains.values():
                if chain.midi_chan == midi_chan:
                    enable_sequences = False
                    break
            if enable_sequences:
                self.state_manager.zynseq.enable_channel(midi_chan, True)
        """

        # Create chain instance
        chain = zynthian_chain(chain_id, midi_chan, midi_thru, audio_thru)
        if not chain:
            self.state_manager.end_busy("add_chain")
            return None

        # Insert chain into dict
        items = list(self.chains.items())
        items.insert(chain_pos, (chain_id, chain))
        self.chains = dict(items)
        self.chains[chain_id] = chain
        # Update pinned chains
        if self._pinned_chains > 1 and chain_pos >= self.get_pinned_pos():
            self._pinned_chains += 1

        # Setup chain
        chain.set_title(title)

        # Set MIDI channel
        self.set_midi_chan(chain_id, midi_chan)

        # Setup MIDI routing
        if isinstance(midi_chan, int) and (0 <= midi_chan < 16 or midi_chan == 0xffff):
            # Restore zmop_index if it's free for assignment
            self._init_chain_zmop(chain, zmop_index)

        chain.rebuild_graph()
        zynautoconnect.request_audio_connect(fast_refresh)
        zynautoconnect.request_midi_connect(fast_refresh)

        logging.debug(f"ADDED CHAIN {chain_id} => midi_chan={chain.midi_chan}, zmop_index={chain.zmop_index}")

        self.set_active_chain_by_id(chain_id)
        if fast_refresh:
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_CHAIN)
        else:
            self.rebuild_optimisation_cache()
        self.state_manager.end_busy("add_chain")
        return chain_id

    def _init_chain_zmop(self, chain, zmop_index=None):
        """Give a chain a MIDI router output (zmop), the given one if it is free, with the default
        routes: all MIDI inputs (but audio to MIDI), the sequencers, CV/Gate, the pedals' CCs"""
        if zmop_index is None or not self.is_free_zmop_index(zmop_index):
            zmop_index = self.get_next_free_zmop_index()
        chain.set_zmop_index(zmop_index)
        # Enable all MIDI input devices by default => TODO: Should we allow user to define default routing?
        # except the audio to MIDI converter outputs: each costs CPU once routed, so they are routed manually
        # and an MPE input device (the keygrid) only while it plays all chains (not narrowed to some by
        # "MPE input here", docs/modulation.md)
        for zmip in range(MAX_NUM_MIDI_DEVS):
            route = not zynautoconnect.is_audio2midi_zmip(zmip) and not zynautoconnect.is_norns_record_zmip(zmip)
            if route and zynautoconnect.is_mpe_input_zmip(zmip):
                route = not self._mpe_input_narrowed(zmip, chain.zmop_index)
            lib_zyncore.zmop_set_route_from(chain.zmop_index, zmip, route)
        # Enable StepSeq MIDI intput
        lib_zyncore.zmop_set_route_from(chain.zmop_index, ZMIP_STEP_INDEX, True)
        # Enable SMF sequencer MIDI intput
        lib_zyncore.zmop_set_route_from(chain.zmop_index, ZMIP_SEQ_INDEX, True)
        # Enable CV/Gate MIDI input (fake port zmip)
        lib_zyncore.zmop_set_route_from(chain.zmop_index, ZMIP_INT_INDEX, True)
        # Enable default native CC handling of pedals
        cc_route_ct = (ctypes.c_uint8 * 128)()
        for ccnum in (64, 66, 67, 69):
            cc_route_ct[ccnum] = 1
        lib_zyncore.zmop_set_cc_route(zmop_index, cc_route_ct)

    # ------------------------------------------------------------------------
    # Modulation chains (docs/modulation.md "Modulation chains")
    # ------------------------------------------------------------------------

    def get_modulation_chain_pos(self):
        """Where a new modulation chain goes: after the other modulation chains, the instrument
        and other chains, before the mixbuses and the pinned chains (main)"""
        ids = list(self.chains)
        end = self.get_pinned_pos()
        pos = end
        for i, chain_id in enumerate(ids[:end]):
            if self.chains[chain_id].is_mixbus():
                pos = i
                break
        return pos

    def add_modulation_chain(self, midi_chan=None, title="", chain_pos=None, fast_refresh=True):
        """Add a modulation chain: a chain whose strip is a modulation strip (MM: amount, hold), no
        audio, a MIDI input (zmop) only with a MIDI channel. Returns its chain id, None on failure"""
        if chain_pos is None:
            chain_pos = self.get_modulation_chain_pos()
        chain_id = self.add_chain(None, midi_chan, midi_thru=False, audio_thru=False, title=title,
                                  chain_pos=chain_pos, fast_refresh=fast_refresh)
        if chain_id is None:
            return None
        if self.add_processor(chain_id, "MM", fast_refresh=fast_refresh) is None:
            self.remove_chain(chain_id)
            return None
        return chain_id

    def get_current_modulation_chain_id(self):
        """The modulation chain new modulators go to: the active chain if it is one, else the one
        active last, else the first; None without modulation chains"""
        ids = self.get_modulation_chain_ids()
        if not ids:
            return None
        if self.active_chain is not None and self.active_chain.chain_id in ids:
            return self.active_chain.chain_id
        if self.last_modulation_chain_id in ids:
            return self.last_modulation_chain_id
        return ids[0]

    def add_zm_modulator(self, kind, chain_id=None, params=None):
        """A ZM modulator (kind: LFO, Random, CC, Note, Envelope; zynthian_engine_zynmod_modulators) in
        chain_id (a modulation chain, or an instrument chain: a local modulator), else in the
        current modulation chain, else a new one. params: controller values {symbol: value}.
        Returns its processor, None on failure (a new chain made for it goes again)"""
        new_chain = False
        if chain_id is None:
            chain_id = self.get_current_modulation_chain_id()
        if chain_id is None:
            chain_id = self.add_modulation_chain()
            new_chain = True
        chain = self.chains.get(chain_id)
        if chain is None or not chain.takes_modulators():
            logging.error(f"Chain {chain_id} takes no modulators")
            return None
        processor = self.add_processor(chain_id, f"ZM/{kind}")
        if processor is None:
            if new_chain:
                self.remove_chain(chain_id)
            return None
        for symbol, value in (params or {}).items():
            zctrl = processor.controllers_dict.get(symbol)
            if zctrl is not None:
                zctrl.set_value(value, True)
        return processor

    def get_modulation_chain_ids(self):
        return [chain_id for chain_id, chain in self.chains.items() if chain.is_modulation()]

    def set_modulation_midi_chan(self, chain_id, midi_chan):
        """A modulation chain's optional MIDI channel: with one (0..15, 0xffff: all) the chain gets
        a zmop and its modulators get its MIDI; None: no zmop, no MIDI"""
        chain = self.chains.get(chain_id)
        if chain is None or not chain.is_modulation():
            return False
        if midi_chan is None:
            if chain.zmop_index is not None:
                chain.free_zmop()
            self.set_midi_chan(chain_id, None, send_signal=True)
        else:
            if chain.zmop_index is None:
                self._init_chain_zmop(chain)
            self.set_midi_chan(chain_id, midi_chan, send_signal=True)
        chain.rebuild_graph()
        self.update_midi_mutes()
        zynautoconnect.request_midi_connect(True)
        zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_RENAME_CHAIN, chain_id=chain_id,
                              title=chain.get_title())
        return True

    def add_chain_from_state(self, chain_id, chain_state):
        if 'title' in chain_state:
            title = chain_state['title']
        else:
            title = ""
        if 'midi_chan' in chain_state:
            midi_chan = chain_state['midi_chan']
        else:
            midi_chan = None
        if 'midi_thru' in chain_state:
            midi_thru = chain_state['midi_thru']
        else:
            midi_thru = False
        if 'audio_thru' in chain_state:
            audio_thru = chain_state['audio_thru']
        else:
            audio_thru = False
        if 'zmop_index' in chain_state:
            zmop_index = chain_state['zmop_index']
        else:
            zmop_index = None

        chain_id = self.add_chain(chain_id, midi_chan=midi_chan, midi_thru=midi_thru, audio_thru=audio_thru,
                       zmop_index=zmop_index, title=title, fast_refresh=False)

        chain = self.chains[chain_id]
        chain.set_per_note_state(chain_state.get("per_note"))
        chain.midi_mute = bool(chain_state.get("midi_mute", False))
        chain.midi_solo = bool(chain_state.get("midi_solo", False))
        self.update_midi_mutes()

        # Set CC route state
        zmop_index = self.chains[chain_id].zmop_index
        if 'cc_route' in chain_state and zmop_index is not None and zmop_index >= 0:
            cc_route_ct = (ctypes.c_uint8 * 128)()
            for ccnum in chain_state['cc_route']:
                cc_route_ct[ccnum] = 1
            lib_zyncore.zmop_set_cc_route(zmop_index, cc_route_ct)
        return chain_id

    # ------------------------------------------------------------------------
    # Mute and solo of any chain: the mixer strip's, or a MIDI-only chain's MIDI input
    # ------------------------------------------------------------------------

    def get_chain_mute(self, chain_id):
        """True if the chain is muted: its mixer strip, or a MIDI-only chain's own mute"""
        chain = self.chains.get(chain_id)
        if chain is None:
            return False
        if chain.zynmixer_proc:
            return bool(chain.zynmixer_proc.controllers_dict["mute"].value)
        if chain.modulation_proc:
            # A modulation chain's mute is its strip's hold
            return bool(chain.modulation_proc.controllers_dict["hold"].value)
        return chain.midi_mute

    def set_chain_mute(self, chain_id, value):
        """Mute a chain: its mixer strip (audio), or a MIDI-only chain's notes at its MIDI input
        (MIDI tools and the chains they feed get no notes; the notes sounding get note offs)"""
        chain = self.chains.get(chain_id)
        if chain is None:
            return
        if chain.zynmixer_proc:
            chain.zynmixer_proc.controllers_dict["mute"].set_value(int(bool(value)))
        elif chain.modulation_proc:
            chain.modulation_proc.controllers_dict["hold"].set_value(int(bool(value)))
        elif chain.is_midi_only():
            chain.midi_mute = bool(value)
            self.update_midi_mutes()

    def get_chain_solo(self, chain_id):
        chain = self.chains.get(chain_id)
        if chain is None:
            return False
        if chain.zynmixer_proc:
            return bool(chain.zynmixer_proc.controllers_dict["solo"].value)
        return chain.midi_solo

    def set_chain_solo(self, chain_id, value):
        """Solo a chain: its mixer strip (audio: the mixer's solo), or among the MIDI-only chains:
        while one is soloed, the MIDI-only chains not soloed drop notes"""
        chain = self.chains.get(chain_id)
        if chain is None:
            return
        if chain.zynmixer_proc:
            chain.zynmixer_proc.controllers_dict["solo"].set_value(int(bool(value)))
        elif chain.is_midi_only():
            chain.midi_solo = bool(value)
            self.update_midi_mutes()

    def update_midi_mutes(self):
        """Apply the MIDI-only chains' mute and solo to their MIDI inputs (zmop drop-notes flag;
        notes from the UI itself pass, as zynmidirouter does); clear it where a chain isn't
        MIDI-only (any more)"""
        midi_only = [c for c in self.chains.values() if c.is_midi_only()]
        solo = any(c.midi_solo for c in midi_only)
        for chain in self.chains.values():
            if chain.zmop_index is None or chain.zmop_index < 0:
                continue
            drop = chain.is_midi_only() and (chain.midi_mute or (solo and not chain.midi_solo))
            if drop != getattr(chain, "_midi_dropping", False):
                lib_zyncore.zmop_set_flag_dropnote(chain.zmop_index, int(drop))
                if drop:
                    # The notes sounding through the chain: their note offs are dropped from now
                    lib_zyncore.ui_send_all_notes_off_chain(chain.zmop_index)
                chain._midi_dropping = drop

    def remove_chain(self, chain_id, stop_engines=True, fast_refresh=True):
        """Removes a chain or resets main chain

        chain_id : ID of chain to remove
        stop_engines : True to stop unused engines
        fast_refresh : False to trigger slow autoconnect (Default: Fast autoconnect)
        Returns : True on success
        """

        if chain_id not in self.chains:
            return False
        self.state_manager.start_busy("remove_chain", "Removing Chain")
        try:
            return self._remove_chain(chain_id, stop_engines, fast_refresh)
        finally:
            self.state_manager.end_busy("remove_chain")

    def _remove_chain(self, chain_id, stop_engines, fast_refresh):
        """remove_chain() body: the caller manages the busy state"""

        chain_pos = self.get_chain_index(chain_id)
        # List of associated chains that shold be removed simultaneously
        chains_to_remove = [chain_id]
        chain = self.chains[chain_id]
        midi_chan = chain.midi_chan
        if chain.synth_slots:
            if chain.synth_slots[0][0].eng_code in ["BF", "AE"]:
                # TODO: We remove all setBfree and Aeolus chains but maybe we should allow chain manipulation
                for id, ch in self.chains.items():
                    if ch != chain and ch.synth_slots and ch.synth_slots[0][0].eng_code == chain.synth_slots[0][0].eng_code:
                        chains_to_remove.append(id)

        for chain_id in chains_to_remove:
            chain = self.chains[chain_id]
            if chain == self.active_midi_chain:
                self.active_midi_chain = None
            if isinstance(chain.midi_chan, int):
                if chain.midi_chan < MAX_NUM_MIDI_CHANS:
                    lib_zyncore.ui_send_ccontrol_change(chain.midi_chan, 120, 0)
                elif chain.midi_chan == 0xffff:
                    for mc in range(16):
                        lib_zyncore.ui_send_ccontrol_change(mc, 120, 0)
            if self._pinned_chains > 1 and chain_pos >= self.get_pinned_pos():
                self._pinned_chains -= 1

            update_fxreturns = False
            if chain.zynmixer_proc:
                if not self._removing_all_chains:  # remove_all_chains muted all chains already
                    chain.zynmixer_proc.zynmixer.set_mute(chain.zynmixer_proc.mixer_chan, True) # Mute chain whilst removing
                    sleep(self.state_manager.jack_period)
                if chain.zynmixer_proc.eng_code == "MR" and chain.chain_id:
                    update_fxreturns = True

            for processor in chain.get_processors():
                self.remove_processor(chain_id, processor, False)
            modulation = getattr(self.state_manager, "modulation", None)
            if chain_id and modulation is not None and hasattr(modulation, "remove_mpe_device"):
                # (a MIDI-out chain's MPE device: its per-voice targets and their bindings)
                modulation.remove_mpe_device(chain_id)
            chain.reset()
            if chain_id == 0:
                chain.zynmixer_proc.zynmixer.set_mute(chain.zynmixer_proc.mixer_chan, False) # Unmute main chain
            else:
                self.chains.pop(chain_id)
                del chain

        self.rebuild_optimisation_cache()
        # A removed soloed MIDI chain no longer mutes the others
        self.update_midi_mutes()

        if not self._removing_all_chains:
            zynautoconnect.request_audio_connect(fast_refresh)
            zynautoconnect.request_midi_connect(fast_refresh)
            if stop_engines:
                self.stop_unused_engines()
        if self.active_chain not in self.chains.values():
            if chain_pos + 1 >= len(self.chains):
                chain_pos -= 1
            self.set_active_chain_by_index(chain_pos)

        # Disable launcher sequences if not used by other chain
        if midi_chan is not None:
            disable_sequences = True
            for chain in self.chains.values():
                if chain.midi_chan == midi_chan:
                    disable_sequences = False
                    break
            if disable_sequences:
                self.state_manager.zynseq.enable_channel(midi_chan, False, refresh_state=not self._removing_all_chains)

        if not self._removing_all_chains:
            self.state_manager.purge_zs3()

        if update_fxreturns:
            i = 1
            for chain_id in self.chains:
                chain = self.chains[chain_id]
                if chain.title.startswith("Effect Return "):
                    chain.title = f"Effect Return {i}"
                    i += 1
        if fast_refresh:
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_CHAIN)

        return True

    def remove_all_chains(self, stop_engines=True):
        """Remove all chains

        stop_engines : True to stop orphaned engines
        Returns : True if all chains removed
        Note: Main chain is retained but reset
        """

        success = True
        # Work that remove_chain does for each chain is done once here: muting (one JACK period to
        # let it take effect), routing, the sequencer state refresh, checking automation bindings,
        # purging ZS3s, stopping engines
        for chain in self.chains.values():
            if chain.zynmixer_proc:
                chain.zynmixer_proc.zynmixer.set_mute(chain.zynmixer_proc.mixer_chan, True)
        sleep(self.state_manager.jack_period)
        self._removing_all_chains = True
        self._unused_automate_zctrls = []
        try:
            for chain_id in list(self.chains.keys()):
                success &= self.remove_chain(chain_id, stop_engines, fast_refresh=False)
        finally:
            self._removing_all_chains = False
            if 0 in self.chains and self.chains[0].zynmixer_proc:
                self.chains[0].zynmixer_proc.zynmixer.set_mute(self.chains[0].zynmixer_proc.mixer_chan, False)
            for chain in self.chains.values():
                chain.rebuild_graph()
            self.state_manager.zynseq.refresh_state()
            automated = {}  # get_automated_patterns() results indexed by (cc, chan)
            for zctrl in self._unused_automate_zctrls:
                self.remove_unused_automate(zctrl, automated)
            self._unused_automate_zctrls = []
            self.cc_feedback.bindings_changed()  # once for all the bindings the chains had
            self.state_manager.purge_zs3()
            zynautoconnect.request_audio_connect(False)
            zynautoconnect.request_midi_connect(False)
            if stop_engines:
                self.stop_unused_engines()
        self._pinned_chains = 1
        zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_ALL_CHAINS)
        return success

    def set_chain_title(self, chain_id, title):
        try:
            chain = self.chains[chain_id]
            if chain.get_title() == title:
                return
            chain.set_title(title)
            if chain.chain_id and chain.zynmixer_proc and chain.zynmixer_proc.eng_code == "MR":
                self.refresh_mixbus_sends()
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_RENAME_CHAIN, chain_id=chain_id, title=title)
        except:
            pass

    def nudge_chain(self, offset):
        """Move active chain's position relative to current position

        offset - Position to move to relative to current position (+/-)
        Returns - New position of chain
        """

        try:
            pos = list(self.chains).index(self.active_chain.chain_id) + offset
        except:
            return None
        return self.move_chain(self.active_chain.chain_id, pos)

    def move_chain(self, chain_id, pos):
        """Move a chain's position

        chain_id - Chain id
        pos - Position to move to
        Returns - New position of chain or None on failure
        """

        if chain_id is None:
            chain_id = self.active_chain.chain_id
        if not chain_id or chain_id not in self.chains:
            return None
        index = list(self.chains).index(chain_id)
        div = self.get_pinned_pos()
        if index < div and pos >= div:
            self._pinned_chains += 1
            pos -= 1
        elif index >= div and pos < div:
            if self._pinned_chains > 1:
                self._pinned_chains -= 1
            pos += 1
        pos = min(pos, len(self.chains) - 2)
        pos = max(pos, 0)

        if pos == index:
            return pos

        value = self.chains.pop(chain_id)
        items = list(self.chains.items())
        items.insert(pos, (chain_id, value))
        self.chains = dict(items)

        chain = self.chains[chain_id]
        if chain.zynmixer_proc and chain.zynmixer_proc.eng_code == "MR":
            # Moved a mixbus (effects return) so update sends and default mixbus names
            self.refresh_mixbus_sends()

        self.rebuild_optimisation_cache()
        zynsigman.send(zynsigman.S_CHAIN_MAN, zynsigman.SS_MOVE_CHAIN)
        return pos

    # --- Chain getter functions ---

    def get_active_chain(self):
        """Get the active chain object or None if no active chain

        Returns: Chain object or None on failure
        """

        return self.active_chain

    def get_active_chain_index(self):
        """Get the active chain object or None if no active chain

        Returns: Chain object or None on failure
        """

        return self.get_chain_index(self.active_chain.chain_id)

    def get_chain_index(self, chain_id):
        """ Get the index of a chain from its displayed order
        Args:
            chain_id: Chain id
            Returns: Index of chain or last chain if chain_id not found
        """

        if chain_id in self.chains:
            return list(self.chains).index(chain_id)
        return len(self.chains) - 1

    def get_chain_count(self, audio=True, midi=True, synth=True):
        """ Get the quantity of chains
        Args:
            audio : True to include audio chains
            midi : True to include MIDI chains
            synth : True to include synth chains
        Returns: Quantity of chains
        """

        if audio and midi and synth:
            return len(self.chains)

        count = 0
        for chain in self.chains.values():
            if chain.is_midi() == midi or chain.is_audio() == audio or chain.is_synth() == synth:
                count += 1
        return count

    def get_chain(self, chain_id):
        """ Get a chain object by its id
        Args:
            chain_id: Chain identifier (int)
        Returns: Chain object or None on failure
        """

        try:
            return self.chains[chain_id]
        except KeyError:
            return None

    def get_chain_id_by_index(self, index):
        """ Get a chain ID by its display index
        Args:
            index: Display position
        Returns: Chain identifier (int) or None on failure
        Note: You may use negative index to count back from end, e.g. index=-1 for last chain (which is always the main mixbus)
        """

        try:
            return list(self.chains)[index]
        except IndexError:
            return None

    def get_chain_by_index(self, index):
        """ Get a chain object by its display index
        Args:
            index: Display position
        Returns: Chain object or None on failure
        Note: You may use negative index to count back from end, e.g. index=-1 for last chain (which is always the main mixbus)
        """

        try:
            return self.chains[self.get_chain_id_by_index(index)]
        except KeyError:
            return None

    def get_chain_by_position(self, pos, audio=True, midi=True, synth=True):
        """ Get a chain by its (display) position with option to filter
        Args:
            pos : Display position (0..no of chains)
            audio : True to include audio chains
            midi : True to include MIDI chains
            synth : True to include synth chains
        Returns : Chain object or None if not found
        """

        if audio and midi and synth:
            return self.get_chain_by_index(pos)

        for chain in self.chains.values():
            if chain.is_midi() == midi or chain.is_audio() == audio or chain.is_synth() == synth:
                if pos == 0:
                    return chain
                pos -= 1

        return None

    def get_chain_ids_filtered(self, filter=None):
        """ Get chain list filtered and ordered in display order
        Args:
            filter : A list of chain types to filter => ["audio", "midi", "synth", "generator", "audio_out", "audio_in", "mixbus"]
        Returns : List of chain identifiers
        """

        if not filter:
            return list(self.chains)

        chain_ids_filtered = []
        for chain_id, chain in self.chains.items():
            for type in filter:
                try:
                    if getattr(chain, f"is_{type}")():
                        chain_ids_filtered.append(chain_id)
                except:
                    pass
        return chain_ids_filtered

    def get_chain_id_by_mixer_chan(self, chan, mixbus=False):
        """ Get a chain by the mixer channel
        Args:
            chan: Mixer channel index
            mixbus: True to look for mixbus channels
        Returns: Chain identifier or None on failure
        """

        try:
            pos = self._mixer_chan_2_pos[mixbus][chan]
            return list(self.chains)[pos]
        except:
            return None

        #if mixbus:
        #    eng_code = "MR"
        #else:
        #    eng_code = "MI"
        #for chain_id, chain in self.chains.items():
        #    if chain.zynmixer_proc and chain.zynmixer_proc.mixer_chan == chan and chain.zynmixer_proc.eng_code == eng_code:
        #        return chain_id
        #return None

    def get_mixer_zctrl(self, chan, symbol, mixbus=False):
        """ Get the mixer controller for a mixer strip
        Args:
            chan: Mixer channel index
            symbol: Controller symbol
            mixbus: True for a mixbus channel (main=0, aux=1, fx returns from 2)
        Returns: Controller or None if there is no such strip or controller
        """

        if mixbus and chan == 1:
            chain = self.chains.get(0)
            symbol = f"aux_{symbol}"
        else:
            chain = self.chains.get(self.get_chain_id_by_mixer_chan(chan, mixbus))
        try:
            return chain.zynmixer_proc.controllers_dict[symbol]
        except (AttributeError, KeyError):
            return None

    def get_pos_by_mixer_chan(self, chan, mixbus=False):
        """ Get display position of a chain by the mixer channel
        Args:
            chan: Mixer channel index
            mixbus: True to look for mixbus channels
        Returns: Chain position or None on failure
        """

        try:
            return self._mixer_chan_2_pos[mixbus][chan]
        except:
            return None

    def get_pos_by_midi_chan(self, chan):
        """ Get a list of display positions (columns) for chains with specified MIDI channel

        Args:
            chan: MIDI channel
        Returns: List of display positions (columns). May be empty list.
        """

        try:
            return self._midi_chan_2_pos[chan]
        except IndexError:
            return []

    def get_chain_ids_by_midi_chan(self, chan):
        """ Get a list of chain identifiers for chains with specified MIDI channel

        Args:
            chan: MIDI channel
        Returns: List of chain identifiers. May be empty list.
        """

        try:
            return self._midi_chan_2_chain_ids[chan]
        except IndexError:
            return []

    def get_send_id(self, idx):
        """ Get chain identifier for an effects send/return mixbus

        Args:
            idx: Index of the effect send/return/mixbus
        Returns:
            Chain identifier or None on failure.
        """
        try:
            return self._sends[idx]
        except IndexError:
            return None

    def rebuild_optimisation_cache(self):
        self._midi_chan_2_chain_ids = [list() for _ in range(MAX_NUM_MIDI_CHANS)] # List of lists of chain ids, indexed by midi channel.
        self._midi_chan_2_pos = [list() for _ in range(MAX_NUM_MIDI_CHANS)] # List of lists of chain positions, indexed by midi channel.
        self._mixer_chan_2_pos = [{},{}] # Map of chain positions, indexed by mixer chan. First map is for chains. Second map is for mixbuses.
        self._sends = [] # List of FX send/return mixbus chain_ids
        for pos, chain in enumerate(self.chains.values()):
            try:
                self._midi_chan_2_chain_ids[chain.midi_chan].append(chain.chain_id)
                self._midi_chan_2_pos[chain.midi_chan].append(pos)
            except:
                pass
            if chain.zynmixer_proc:
                self._mixer_chan_2_pos[chain.zynmixer_proc.eng_code == "MR"][chain.zynmixer_proc.mixer_chan] = pos
                if chain.zynmixer_proc.eng_code == "MR":
                    self._mixer_chan_2_pos[1][chain.zynmixer_proc.mixer_chan] = pos
                    if chain.chain_id:
                        self._sends.append(chain.chain_id)

    # --- Pinned chain managment---
    def set_pinned(self, count):
        """ Set the quantity of pinned chains
        Args:
            count: Quantity of chains to pin to right hand edge of UI
        Note: Includes main mixbus which must always be pinned, so minimum count is 1
        """

        if count:
            self._pinned_chains = count

    def get_pinned_count(self):
        """ Get the quantity of pinned chains
        Returns: Quantity of pinned chains
        """
        return self._pinned_chains

    def get_pinned_pos(self):
        """ Get the index of the first pinned chain
        Returns:
            Position of first pinned chain
        """

        return max(0, len(self.chains) - self._pinned_chains)

    # ------------------------------------------------------------------------
    # Chain Input/Output and Routing Management
    # ------------------------------------------------------------------------

    def get_chain_audio_inputs(self, chain_id):
        """Get list of audio inputs for a chain"""

        if chain_id in self.chains:
            return self.chains[chain_id].audio_in
        return []

    def set_chain_audio_inputs(self, chain_id, inputs):
        """Set chain's audio inputs

        chain_id : Chain id
        inputs : List of jack sources or aliases (None to reset)
        """
        if chain_id in self.chains:
            if inputs:
                self.chains[chain_id].audio_in = inputs
            else:
                self.chains[chain_id].audio_in = ["SYSTEM"]
            self.chains[chain_id].rebuild_audio_graph()

    def get_chain_audio_ouputs(self, chain_id):
        """Get list of audio outputs for a chain"""

        if chain_id in self.chains:
            return self.chains[chain_id].audio_out
        return []

    def set_chain_audio_outputs(self, chain_id, outputs):
        """Set chain's audio outputs

        chain_id : Chain id
        outputs : List of jack destinations or aliases (None to reset)
        """
        if chain_id in self.chains:
            if outputs:
                self.chains[chain_id].audio_out = outputs
            else:
                self.chains[chain_id].audio_out = [0]
            self.chains[chain_id].rebuild_audio_graph()

    def enable_chain_audio_thru(self, chain_id, enable=True):
        """Enable/disable audio pass-through

        enable : True to pass chain's audio input to output when chain is empty
        """
        if chain_id in self.chains and self.chains[chain_id].audio_thru != enable:
            self.chains[chain_id].audio_thru = enable
            self.chains[chain_id].rebuild_audio_graph()

    def get_chain_audio_routing(self, chain_id):
        """Get dictionary of lists of destinations mapped by source"""

        if chain_id in self.chains:
            return self.chains[chain_id].audio_routes
        return {}

    def get_chain_midi_inputs(self, chain_id):
        """Get list of MIDI inputs for a chain"""

        if chain_id in self.chains:
            return self.chains[chain_id].midi_in
        return []

    def set_chain_midi_inputs(self, chain_id, inputs):
        """Set chain's MIDI inputs

        chain_id : Chain id
        inputs : List of jack sources or aliases (None to reset)
        """
        if chain_id in self.chains:
            if inputs:
                self.chains[chain_id].midi_in = inputs
            else:
                self.chains[chain_id].midi_in = ["MIDI-IN"]
            self.chains[chain_id].rebuild_midi_graph()

    def get_chain_midi_ouputs(self, chain_id):
        """Get list of MIDI outputs for a chain"""

        if chain_id in self.chains:
            return self.chains[chain_id].midi_out
        return []

    def set_chain_midi_outputs(self, chain_id, outputs):
        """Set chain's MIDI outputs

        chain_id : Chain id
        outputs : List of jack destinations or aliases (None to reset)
        """
        if chain_id in self.chains:
            if outputs:
                self.chains[chain_id].midi_out = outputs
            else:
                self.chains[chain_id].midi_out = ["MIDI-OUT", "NET-OUT"]
            self.chains[chain_id].rebuild_midi_graph()

    def enable_chain_midi_thru(self, chain_id, enable=True):
        """Enable/disable MIDI pass-through

        enable : True to pass chain's MIDI input to output when chain is empty
        """
        if chain_id in self.chains and self.chains[chain_id].midi_thru != enable:
            self.chains[chain_id].midi_thru = enable
            self.chains[chain_id].rebuild_midi_graph()

    def get_chain_midi_routing(self, chain_id):
        """Get dictionary of lists of destinations mapped by source"""

        if chain_id in self.chains:
            return self.chains[chain_id].midi_routes
        return {}

    def will_midi_howl(self, src_id, dst_id, node_list=None):
        """Checks if adding a connection will cause a MIDI howl-round loop

        src_id : Chain ID of the source chain
        dst_id : Chain ID of the destination chain
        node_list : Do not use - internal function parameter
        Returns : True if adding the route will cause howl-round feedback loop
        """

        if dst_id not in self.chains:
            return False
        if src_id is not None:
            # src_id only provided on first call (not re-entrant cycles)
            if src_id not in self.chains:
                return False
            node_list = [src_id]  # Init node_list on first call
        if dst_id in node_list:
            return True
        node_list.append(dst_id)
        for chain_id in self.chains[dst_id].midi_out:
            if chain_id in self.chains:
                if self.will_midi_howl(None, chain_id, node_list):
                    return True
                node_list.append(chain_id)
        return False

    def will_audio_howl(self, src_id, dst_id, node_list=None):
        """Checks if adding a connection will cause an audio howl-round loop

        src_id : Chain ID of the source chain
        dst_id : Chain ID of the destination chain
        node_list : Do not use - internal function parameter
        Returns : True if adding the route will cause howl-round feedback loop
        """

        if dst_id not in self.chains:
            return False
        if src_id is not None:
            # src_id only provided on first call (not re-entrant cycles)
            if src_id not in self.chains:
                return False
            node_list = [src_id]  # Init node_list on first call
        if dst_id in node_list:
            return True
        node_list.append(dst_id)
        for chain_id in self.chains[dst_id].audio_out:
            if chain_id in self.chains:
                if self.will_audio_howl(None, chain_id, node_list):
                    return True
                node_list.append(chain_id)
        return False

    # ------------------------------------------------------------------------
    # Chain Selection
    # ------------------------------------------------------------------------

    def set_active_chain_by_id(self, chain_id=None):
        """Select the active chain

        chain_id : ID of chain (Default: Reassert current active channel)
        Returns : ID of active chain
        """

        if chain_id is None:
            chain = self.active_chain
        else:
            try:
                chain = self.chains[chain_id]
            except:
                chain = None

        #zynthian_gui_config.logging_call_stack()

        # If no better candidate, set active the first chain (Main)
        if chain is None:
            chain = next(iter(self.chains.values()))

        if chain.is_modulation():
            self.last_modulation_chain_id = chain.chain_id
        if self.active_chain != chain:
            self.active_chain = chain
            if chain and chain.midi_chan is not None and chain.midi_chan < 16:
                self.active_midi_chain = chain
            self.state_manager.zynseq.chan = chain.midi_chan
            self.cc_feedback.active_chain_changed()
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_ACTIVE_CHAIN, active_chain_id=self.active_chain.chain_id)
            # If chain receives MIDI, set the active chain in ZynMidiRouter (lib_zyncore)
            if isinstance(chain.zmop_index, int):
                try:
                    lib_zyncore.set_active_chain(chain.zmop_index)
                except Exception as e:
                    logging.error(e)

        return self.active_chain.chain_id

    def set_active_chain_by_object(self, chain_object):
        """Select the active chain

        chain_object : Chain object
        Returns : ID of active chain
        """

        for id in self.chains:
            if self.chains[id] == chain_object:
                self.set_active_chain_by_id(id)
                break
        return self.active_chain.chain_id

    def set_active_chain_by_index(self, index):
        """Select the active chain by display index

        index : Index of chain in display order
        Returns : ID of active chain
        """

        if 0 <= index < len(self.chains):
            return self.set_active_chain_by_id(self.get_chain_id_by_index(index))
        else:
            return self.set_active_chain_by_id(0)

    def next_chain(self, nudge=1):
        """Set active the next chain from the ordered list

        nudge : Quantity of chains to step (may be negative, default: 1)
        Returns : Chain ID
        """

        index = self.get_chain_index(self.active_chain.chain_id)
        index += nudge
        index = max(index, 0)
        index = min(index, len(self.chains) - 1)
        return self.set_active_chain_by_index(index)

    def previous_chain(self, nudge=1):
        """Set active the previous chain from the ordered list

        nudge : Quantity of chains to step (may be negative, default: 1)
        Returns : Chain ID
        """

        return self.next_chain(-nudge)

    def rotate_chain(self):
        if self.active_chain.chain_id > 0:
            return self.next_chain()
        else:
            return self.set_active_chain_by_index(0)

    # ------------------------------------------------------------------------
    # Processor Management
    # ------------------------------------------------------------------------

    def get_available_processor_id(self):
        """Get the next available processor ID"""

        proc_ids = list(self.processors)
        proc_ids.sort()
        id = 1
        while id in proc_ids:
            id += 1
        return id

    def add_processor(self, chain_id, eng_code, slot=None, proc_id=None, fast_refresh=True, eng_config=None,
                      midi_autolearn=True, as_modulator=False):
        """Add a processor to a chain

        chain : Chain ID
        eng_code : Engine's code
        slot : Slot (position) within subchain (0..last slot, Default: last slot)
        proc_id : Processor UID (Default: Use next available ID)
        eng_config: Extended configuration for the engine (optional)
        midi_autolearn: True to auto-learn MIDI-CC based controllers (i.e. False when creating from state)
        as_modulator: True to add it as a modulator (type "Modulator", in mod_slots) to an instrument
            chain: a local modulator (docs/modulation.md "Local modulators"). In a modulation chain
            every processor is one; a ZM modulator is one anywhere.
        Returns : processor object or None on failure
        """

        if chain_id is not None and chain_id not in self.chains:
            logging.error(f"Chain '{chain_id}' doesn't exist!")
            return None

        if eng_code not in self.engine_info:
            if eng_code.startswith("AT/"):
                # an Anton preset's entry (zynthian_lv2.add_anton_preset_engines): its file is gone
                logging.error(f"Engine '{eng_code}' not found: no Anton preset '{eng_code[3:]}'!")
            elif eng_code.startswith("NR/"):
                # a norns script's entry (zynthian_lv2.add_norns_script_engines): not installed
                logging.error(f"Engine '{eng_code}' not found: no norns script '{eng_code[3:]}' in dust/code!")
            elif eng_code != 'None':
                logging.error(f"Engine '{eng_code}' not found!")
            return None
        if (proc_id is None and eng_code in ("MI", "MR") and chain_id is not None
                and self.chains[chain_id].zynmixer_proc is not None):
            # One mixer strip per new add: a new synth gets its MI strip right away (_add_mixer_strip),
            # so the UI flow's own "MI" after it finds it there. A restored strip (with its id: a
            # snapshot, chain state, a reload) loads as saved, as a second strip in Main too
            # (007-DronX7 saved an MI in Main beside Main's MR)
            strip = self.chains[chain_id].zynmixer_proc
            if strip.eng_code == eng_code:
                return strip
            logging.error(f"Chain {chain_id} has a mixer strip ({strip.eng_code}) already!")
            return None
        if proc_id is None:
            proc_id = self.get_available_processor_id()
            send_signal = True
        elif proc_id in self.processors:
            logging.error(f"Processor '{proc_id}' already exists!")
            return None
        else:
            send_signal = False

        if self.state_manager.is_busy():
            self.state_manager.start_busy("add_processor", None, f"adding {eng_code} to chain {chain_id}")
        else:
            self.state_manager.start_busy("add_processor", "Adding Processor", f"adding {eng_code} to chain {chain_id}")

        logging.debug(f"Adding processor '{eng_code}' with ID '{proc_id}'")
        processor = zynthian_processor(eng_code, self.engine_info[eng_code], proc_id)
        processor.set_midi_autolearn(midi_autolearn)
        if chain_id is not None and eng_code != "MM" and self.chains[chain_id].is_modulation():
            # In a modulation chain every processor is a modulator, whatever its engine's type
            processor.type = "Modulator"
        elif eng_code == "MM" and chain_id is not None and self.chains[chain_id].modulation_proc is not None:
            logging.error(f"Chain {chain_id} has a modulation strip already!")
            self.state_manager.end_busy("add_processor")
            return None
        elif (eng_code[0:3] == "ZM/" or as_modulator) and eng_code != "MM":
            # A modulator outside a modulation chain: a local modulator of an instrument chain
            # (no strip: amount 1, never held), not chainless, not in Main or a mixbus
            if chain_id is None or not self.chains[chain_id].takes_local_modulators():
                logging.error(f"A modulator ({eng_code}) goes into a modulation or an instrument chain only!")
                self.state_manager.end_busy("add_processor")
                return None
            processor.type = "Modulator"
        # Add proc early to allow engines to add more as required, e.g. Aeolus
        self.processors[proc_id] = processor

        if chain_id is not None:
            chain = self.chains[chain_id]
            if processor.type == "MIDI Synth" and chain.synth_slots:
                self.remove_processor(chain_id, chain.synth_slots[0][0])   # Cannot have multiple synth engines
            chain.insert_processor(processor, slot)

        try:
            engine = self.start_engine(processor, eng_code, eng_config)
        except Exception as e:
            # handled as a failed start: otherwise the processor stays without engine and the busy
            # state ("Adding Processor"/"Adding Chain" overlay) is never ended
            logging.exception(f"Starting engine '{eng_code}' failed: {e}")
            engine = None
        if not engine:
            # Failed!! => Remove processor from chain and list. A processor left in the chain
            # without engine breaks the next rebuild_graph() (e.g. loading a snapshot).
            if chain_id is not None:
                chain.remove_processor(processor)
            del self.processors[proc_id]
            self.state_manager.set_busy_error(f"Can't start {processor.name}")
            sleep(2)
            self.state_manager.end_busy("add_processor")
            return None

        if chain_id is None:
            # Global processors not in any chain
            self.state_manager.end_busy("add_processor")
            return processor

        if eng_code in ("MI", "MR"):
            chain.zynmixer_proc = processor
            # Add FX sends to existing chains
            self.refresh_mixbus_sends()
        elif eng_code == "MM":
            # A modulation chain: no audio (its sources reach targets through the modulation manager)
            chain.modulation_proc = processor
            chain.audio_out = []
            chain.audio_in = []
            chain.midi_thru = False
            modulation = getattr(self.state_manager, "modulation", None)
            if modulation is not None:
                modulation.strip_changed(processor)

        # Update group chains
        for src_chain in self.chains.values():
            if chain_id in src_chain.audio_out:
                src_chain.rebuild_graph()
        chain.rebuild_graph()

        # A MIDI chain that got a mixer strip (a synth) mutes by its strip from now on
        self.update_midi_mutes()

        # A new processor that makes sound gets the chain's mixer strip: no chain is left with a silent synth
        if send_signal:
            self._add_mixer_strip(chain, processor, fast_refresh)

        # Signal processor creation, except when creating from state (loading snapshot)
        if send_signal:
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_PROCESSOR)
        self.state_manager.end_busy("add_processor")

        # Success!! => Return processor
        return processor

    def _add_mixer_strip(self, chain, processor, fast_refresh=True):
        """Give an instrument chain the "MI" mixer strip when a new processor in its synth slots
        (MIDI Synth, Audio Generator, Special: what the add-chain flow gives a strip) goes into it
        and it has none: its audio reaches zynmixer and Main. Not for Main, a mixbus (MR), a
        modulation chain or a modulator. Not while a state loads (set_state: a snapshot, a chain
        state): processors restored with their ids don't come here, and a chain loads with its
        strips as saved (its own MI, with its id, mixer channel and state)."""
        if self._restoring_state or chain.chain_id == 0 or chain.zynmixer_proc is not None or chain.is_modulation():
            return None
        if processor.type == "Modulator" or not any(processor in slot for slot in chain.synth_slots):
            return None
        logging.debug(f"Chain {chain.chain_id}: adding the mixer strip for {processor.eng_code}")
        strip = self.add_processor(chain.chain_id, "MI", fast_refresh=fast_refresh)
        if strip is not None:
            zynautoconnect.request_audio_connect(fast_refresh)
        return strip

    def reload_processor(self, processor):
        """Reload a processor: stop its engine and start the same engine again, keeping its
        position in the chain, ID, state (bank, preset & controllers), MIDI-learn and automation
        bindings. Used to load an updated plugin or widget, or to recover a stuck processor.

        processor : processor object
        Returns : new processor object or None on failure
        """

        chain = processor.chain
        if chain is None or self.processors.get(processor.id) != processor:
            logging.error(f"Can't reload processor '{processor.id}': not in a chain!")
            return None
        eng_code = processor.eng_code
        # Refresh engine info (the plugin may have been updated) and check it is still available
        self.get_engine_info()
        if eng_code not in self.engine_info:
            logging.error(f"Can't reload processor '{processor.id}': engine '{eng_code}' not available!")
            return None

        # Save everything needed to restore the processor
        chain_id = chain.chain_id
        proc_id = processor.id
        slots = chain.get_slots_by_type(processor.type)
        slot_index = chain.get_slot(processor)
        pos_in_slot = slots[slot_index].index(processor)
        parallel = len(slots[slot_index]) > 1
        is_current = chain.current_processor == processor
        proc_state = processor.get_state()
        zctrl_state = (chain.zctrl_pages.get_state(), chain.zctrl_pages.current)
        midi_bindings = []
        for key, zctrls in self.midi_cc_binding.items():
            for zctrl in zctrls:
                if zctrl.processor == processor:
                    midi_bindings.append((key, zctrl.symbol))

        self.state_manager.start_busy("reload_processor", "Reloading processor", f"reloading {processor.get_basepath()}")
        try:
            if not self.remove_processor(chain_id, processor):
                logging.error(f"Can't reload processor '{proc_id}': can't remove it!")
                return None
            # Drop bindings still pointing to the old controllers (automation bindings are kept on remove)
            for key in list(self.midi_cc_binding):
                zctrls = [zctrl for zctrl in self.midi_cc_binding[key] if zctrl.processor != processor]
                if zctrls:
                    self.midi_cc_binding[key] = zctrls
                else:
                    self.midi_cc_binding.pop(key)

            new_processor = self.add_processor(chain_id, eng_code, slot_index, proc_id=proc_id, midi_autolearn=False,
                                               as_modulator=processor.type == "Modulator")
            if new_processor is None:
                logging.error(f"Can't reload processor '{proc_id}': can't start engine '{eng_code}'!")
                return None
            if parallel and slots[slot_index] == [new_processor]:
                # add_processor inserts in a new slot => move back into its parallel slot
                slots.pop(slot_index)
                slots[slot_index].insert(pos_in_slot, new_processor)
                chain.rebuild_graph()

            new_processor.set_state(proc_state)
            for key, symbol in midi_bindings:
                zctrl = new_processor.controllers_dict.get(symbol)
                if zctrl is None:
                    logging.warning(f"Can't restore MIDI binding for '{symbol}': controller not found")
                    continue
                zctrls = self.midi_cc_binding.setdefault(key, [])
                if zctrl not in zctrls:
                    zctrls.append(zctrl)
            self.midi_bindings_changed()
            chain.zctrl_pages.set_state(*zctrl_state)
            if is_current:
                chain.set_current_processor(new_processor)
            logging.info(f"Reloaded processor '{proc_id}' ({eng_code})")
            return new_processor
        finally:
            self.state_manager.end_busy("reload_processor")

    def can_move_processor(self, processor):
        """ Can processor be moved?
        Args:
            Processor: Processor object
        Returns: True if processor can be moved within chain or to another chain
        """

        if not processor or processor.type in ("MIDI Synth", "Audio Generator"):
            return False
        if processor.type == "Modulator":
            # Among the chain's modulators, or to another chain that takes modulators; the strip not at all
            return processor.eng_code != "MM" and (len(processor.chain.get_modulators()) > 1
                                                   or bool(self.modulator_destination_ids(processor)))
        if processor.type == "Audio Effect" and processor.eng_code not in ["MI", "MR"] and self.get_chain_count(True, False, True) > 1:
            return True
        elif processor.type == "MIDI Tool" and self.get_chain_count(False, True, True) > 1:
            return True
        slots = processor.chain.get_slots_by_type(processor.type)
        if len(slots) > 1 or len(slots) and len(slots[0]) > 1:
            return True
        return False

    def nudge_processor(self, chain_id, processor, dir):
        """ Nudge a processor in graph
        Args:
            chain_id: ID of chain containing processor
            processor: ID of processor to move
            dir: Direction to move [NUDGE_UP|NUDGE_DOWN|NUDGE_LEFT|NUDGE_RIGHT]
        Returns: True on succuss
        """

        if chain_id not in self.chains:
            return False
        chain = self.chains[chain_id]
        if dir in [NUDGE_DOWN, NUDGE_UP]:
            if not chain.nudge_processor(processor, dir==NUDGE_UP):
                return False
            for src_chain in self.chains.values():
                if chain_id in src_chain.audio_out:
                    src_chain.rebuild_graph()

            if chain.is_audio():
                # Audio chain so mute main output whilst making change (blunt but effective)
                mute = self.state_manager.zynmixer_bus.get_mute(0)
                self.state_manager.mute()
                zynautoconnect.request_audio_connect(True)
                self.state_manager.mute(mute)
            zynautoconnect.request_midi_connect(True)
            return True
        else:
            delta = +1 if dir==NUDGE_RIGHT else -1
            try:
                ordered_chains = list(self.chains)
                chain = self.chains[chain_id]
                chain_idx = ordered_chains.index(chain_id)
                offset = chain_idx + delta
                while 0 <= offset < len(ordered_chains):
                    chain_dest_id = ordered_chains[offset]
                    chain_dst = self.chains[chain_dest_id]
                    offset += delta
                    # Constrain which chains a process may be moved to
                    if processor.type == "MIDI Tool":
                        if not chain_dst.is_midi():
                            continue
                    elif processor.type == "Audio Effect":
                        if not chain_dst.is_audio():
                            continue
                    elif processor.type == "Modulator":
                        # A modulator moves to the next chain that takes modulators (a modulation
                        # or an instrument chain), keeping its id, state and bindings; the strip never moves
                        if processor.eng_code == "MM" or not chain_dst.takes_modulators():
                            continue
                        return self.move_modulator(processor, chain_dest_id)
                    chain.remove_processor(processor)
                    chain_dst.insert_processor(processor)
                    # Rebuild routing in both chains
                    if processor.type == "MIDI Tool":
                        chain.rebuild_midi_graph()
                        chain_dst.rebuild_midi_graph()
                        zynautoconnect.request_midi_connect(True)
                    elif processor.type == "Audio Effect":
                        chain.rebuild_audio_graph()
                        chain_dst.rebuild_audio_graph()
                        zynautoconnect.request_audio_connect(True)
                    return True
            except Exception as e:
                logging.error(f"Can't move processor! => {e}")
        return False

    # ------------------------------------------------------------------------
    # Moving modulators between chains (docs/modulation.md "Moving a modulator")
    # ------------------------------------------------------------------------

    def modulator_destination_ids(self, processor):
        """The chains a modulator may move to, in chain order: the other chains that take
        modulators (modulation chains and instrument chains); [] for the strip or a non-modulator"""
        if processor is None or processor.type != "Modulator" or processor.eng_code == "MM":
            return []
        src = getattr(processor, "chain", None)
        return [chain_id for chain_id, chain in self.chains.items()
                if chain is not src and chain.takes_modulators()]

    def move_modulator(self, processor, chain_id):
        """Move a modulator to another chain: a modulation chain or an instrument chain (a local
        modulator). chain_id None: a new modulation chain. The processor stays the same object (its
        id, state, engine and sources), so its bindings ("zm:<id>:...", "proc:<id>:...") and those
        to its controllers stay; its MIDI (the new chain's zmop) and the renderer's routes follow.
        An emptied modulation chain stays. Returns the destination chain id, None on failure."""
        if processor is None or processor.type != "Modulator" or processor.eng_code == "MM":
            return None
        src = processor.chain
        if src is None or src.get_slot(processor) is None:
            logging.error(f"Can't move modulator {processor.id}: not in a chain")
            return None
        new_chain = False
        if chain_id is None:
            chain_id = self.add_modulation_chain()
            new_chain = True
            if chain_id is None:
                return None
        dst = self.chains.get(chain_id)
        if dst is None or dst is src or not dst.takes_modulators():
            logging.error(f"Can't move modulator {processor.id} to chain {chain_id}")
            if new_chain:
                self.remove_chain(chain_id)
            return None

        # Out of the source chain's slots without its engine's remove_processor (which would
        # drop its sources and their bindings, a ZM modulator's state)
        slot = src.get_slot(processor)
        src.mod_slots[slot].remove(processor)
        if not src.mod_slots[slot]:
            src.mod_slots.pop(slot)
        if src.current_processor is processor:
            mods = src.get_modulators()
            procs = src.get_processors()
            src.current_processor = (src.synth_slots[0][0] if src.synth_slots and src.modulation_proc is None
                                     else mods[0] if mods else procs[0] if procs else None)
        src.purge_zctrls()

        # Into the destination's (after its strip)
        dst.mod_slots.append([processor])
        processor.set_chain(dst)
        processor.set_midi_chan(dst.midi_chan)
        if dst.current_processor is None:
            dst.current_processor = processor

        # Chain-scoped MIDI learn of its controllers follows it to the new chain
        src_id, dst_id = src.chain_id, dst.chain_id
        moved = False
        for key in list(self.midi_cc_binding):
            if (key >> 24) & 0xff != src_id or (key >> 24) == 0xff:
                continue
            zctrls = self.midi_cc_binding[key]
            mine = [z for z in zctrls if z.processor is processor]
            if not mine:
                continue
            rest = [z for z in zctrls if z.processor is not processor]
            if rest:
                self.midi_cc_binding[key] = rest
            else:
                del self.midi_cc_binding[key]
            new_key = (key & 0x00ffffff) | (dst_id << 24)
            zs = self.midi_cc_binding.setdefault(new_key, [])
            zs += [z for z in mine if z not in zs]
            moved = True
        if moved:
            self.midi_bindings_changed()

        src.rebuild_graph()
        dst.rebuild_graph()
        zynautoconnect.request_midi_connect(True)
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None and hasattr(modulation, "modulator_moved"):
            modulation.modulator_moved(processor)
        if dst.is_modulation():
            self.last_modulation_chain_id = dst.chain_id
        # (as a processor removed from one chain and added to the other: the views rebuild)
        zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_PROCESSOR)
        zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_PROCESSOR)
        return dst.chain_id

    def remove_processor(self, chain_id, processor, stop_engine=True):
        """Remove a processor from a chain

        chain : Chain id
        processor : Instance of processor
        stop_engine : True to stop unused engine
        Returns : True on success
        """

        if chain_id is not None and chain_id not in self.chains:
            logging.error(f"Chain '{chain_id}' doesn't exist!")
            return False

        if not isinstance(processor, zynthian_processor):
            logging.error(f"Invalid processor instance '{processor}' can't be removed from chain {chain_id}!")
            return False

        if self.state_manager.is_busy():
            self.state_manager.start_busy("remove_processor", None, f"removing {processor.get_basepath()} from chain {chain_id}")
        else:
            self.state_manager.start_busy("remove_processor", "Removing Processor", f"removing {processor.get_basepath()} from chain {chain_id}")

        for symbol in processor.controllers_dict:
            self.clear_midi_binding(processor, symbol)

        id = None
        for i, p in self.processors.items():
            if processor == p:
                id = i
                break

        # Its modulation bindings go with it (its id may be reused)
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None and id is not None:
            modulation.remove_processor(id)

        if chain_id is None:
            # A processor without chain (audio player, tempo, ALSA mixer): remove it from its
            # engine, as zynthian_chain.remove_processor does, so the engine is stopped when unused.
            # Otherwise the audio player's file thread outlived the interpreter and crashed at exit.
            if processor.engine:
                processor.engine.remove_processor(processor)
            success = True
        else:
            success = self.chains[chain_id].remove_processor(processor)
        if success:
            try:
                self.processors.pop(id)
            except:
                pass
            if stop_engine:
                self.stop_unused_engines()

            if processor.eng_code == "MR":
                self.chains[chain_id].zynmixer_proc = None
                # Remove FX sends from existing chains
                self.refresh_mixbus_sends()
            elif processor.eng_code == "MM" and chain_id is not None:
                self.chains[chain_id].modulation_proc = None
                if modulation is not None:
                    modulation.strip_changed(None)

            # Update chain routing (may have effected lots of chains); remove_all_chains does it once
            if not self._removing_all_chains:
                for chain in self.chains.values():
                    chain.rebuild_graph()
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_REMOVE_PROCESSOR)

        self.state_manager.end_busy("remove_processor")
        return success

    def refresh_mixbus_sends(self):
        mixbus_chain_ids = self.get_chain_ids_filtered(["mixbus"])
        idx = 1
        for chain_id in mixbus_chain_ids:
            if chain_id == 0:
                continue
            chain = self.chains[chain_id]
            procs = chain.get_processors("Audio Effect")
            for proc in procs:
                if proc.eng_code != "MR":
                    continue
                proc.name = f"Aux Mixbus {idx}"
                if chain.title.startswith("Aux Mixbus "):
                    chain.title = proc.name
                idx += 1
                break

        for processor in self.processors.values():
            if processor.eng_code != "MI":
                continue

            # Remove send controller pages
            for page in list(processor.ctrl_screens_dict):
                if page.startswith("send "):
                    processor.ctrl_screens_dict.pop(page)
            # Create each send page
            for send_idx, send_chain_id in enumerate(mixbus_chain_ids):
                if send_chain_id == 0:  # Exclude main mixbus
                    continue
                send_chain = self.chains[send_chain_id]
                level_symbol = f"send_{send_chain_id}_level"
                mode_symbol = f"send_{send_chain_id}_mode"
                name_prefix = f"send {send_idx + 1}"
                # Generate a decent title for the ctrl_screen
                ctrl_screen_title = name_prefix
                if send_chain.title:
                    send_chain_name = send_chain.title
                else:
                    send_chain_name = send_chain.get_processors("Audio Effect")[0].get_name()
                if send_chain_name:
                    ctrl_screen_title += f" - {send_chain_name}"
                # Create or update send controllers
                if level_symbol in processor.controllers_dict:
                    processor.controllers_dict[level_symbol].name = f"{name_prefix} level"
                    processor.controllers_dict[level_symbol].short_name = f"{name_prefix} level"
                    processor.controllers_dict[mode_symbol].name = f"{name_prefix} mode"
                    processor.controllers_dict[mode_symbol].short_name = f"{name_prefix} mode"
                else:
                    send = send_chain.zynmixer_proc.mixer_chan - 2 # FX returns start at 2, after main and aux
                    processor.controllers_dict[level_symbol] = zynthian_controller(processor.engine, level_symbol, {
                        'name': f'{name_prefix} level',
                        'value_max': 1.0,
                        'value_default': 0.0,
                        'value': processor.zynmixer.get_send_level(processor.mixer_chan, send),
                        'processor': processor,
                        'graph_path': ["send_level", send]
                    })
                    processor.controllers_dict[mode_symbol] = zynthian_controller(processor.engine, mode_symbol, {
                        'name': f'{name_prefix} mode',
                        'value_max': 1,
                        'value_default': 0,
                        'value': processor.zynmixer.get_send_mode(processor.mixer_chan, send),
                        'labels': ['post fader', 'pre fader'],
                        'processor': processor,
                        'graph_path': ["send_mode", send]
                    })
                # Add the control screen
                processor.ctrl_screens_dict[ctrl_screen_title] = [processor.controllers_dict[level_symbol], processor.controllers_dict[mode_symbol]]
            # Remove send controllers that doesn't exist anymore
            for symbol in list(processor.controllers_dict):
                if not symbol.startswith("send_"):
                    continue
                s, c, t = symbol.split("_")
                if int(c) not in mixbus_chain_ids:
                    del processor.controllers_dict[symbol]

    def get_slot_count(self, chain_id, type=None):
        """Get the quantity of slots in a chain

        id : Chain id
        type : Processor type to filter result (Default: all types)
        Returns : Quantity of slots in chain or subchain
        """

        if chain_id not in self.chains:
            return 0
        return self.chains[chain_id].get_slot_count(type)

    def get_processor_count(self, chain_id=None, type=None, slot=None, eng_code=None):
        """Get the quantity of processors in a slot

        chain_id : Chain id (Default: all processors in all chains)
        type : Processor type to filter result (Default: all types)
        slot : Index of slot or None for whole chain (Default: whole chain)
        eng_code: Optional engine code to filter by engine type
        Returns : Quantity of processors in (sub)chain or slot
        """

        if chain_id is None:
            count = 0
            for chain in self.chains:
                count += self.chains[chain].get_processor_count(type, slot, eng_code)
            return count
        if chain_id not in self.chains:
            return 0
        return self.chains[chain_id].get_processor_count(type, slot, eng_code)

    def get_processor_id(self, processor):
        """Get processor uid from processor object

        processor : Processor object
        Returns : Processor UID or None if not found
        """

        for uid, proc in self.processors.items():
            if proc == processor:
                return uid
        return None

    def get_processors(self, chain_id=None, type=None, slot=None):
        """Get a list of processors in (sub)chain (slot)

        chain_id : Chain id (Default: all processors)
        type : Processor type to filter result (Default: all types)
        slot : Index of slot or None for whole chain (Default: whole chain)
        Returns : List of processor objects
        """

        if chain_id is None:
            processors = []
            for chain in self.chains:
                processors += (self.chains[chain].get_processors(type, slot))
            return processors
        if chain_id not in self.chains:
            return []
        return self.chains[chain_id].get_processors(type, slot)

    # ------------------------------------------------------------------------
    # Engine Management
    # ------------------------------------------------------------------------

    def start_engine(self, processor, eng_code, eng_config=None):
        """Starts or reuse an existing engine

        processor : processor owning engine
        eng_code : Engine short code
        eng_config: Extended configuration (optional)
        Returns : engine object
        """

        if eng_code not in self.engine_info:
            logging.error(f"Engine '{eng_code}' not found!")
            return None
        if self.engine_info[eng_code]["ENGINE"] is None:
            # Not available here (e.g. its program isn't installed, see get_engine_info)
            logging.error(f"Engine '{eng_code}' is not available!")
            return None

        if eng_code in self.zyngines and eng_code[0:2] != "AT":
            # Engine already started (an Anton preset's entry "AT/<preset>" is no engine key,
            # even when the preset is called e.g. "3")
            zyngine = self.zyngines[eng_code]
        else:
            # Start new engine instance
            info = self.engine_info[eng_code]
            zynthian_engine_class = info["ENGINE"]
            try:
                if eng_code[0:3] in ("JV/", "CP/"):
                    # an LV2 or CLAP plugin: a jalv / clapjack per processor
                    eng_key = f"{eng_code[0:2]}/{self.zyngine_counter}"
                    zyngine = zynthian_engine_class(eng_code, self.state_manager, False)
                elif eng_code[0:3] == "ZM/":
                    # one ZM engine per kind (its controllers and pages), shared by its processors
                    eng_key = eng_code
                    zyngine = zynthian_engine_class(self.state_manager, eng_code[3:])
                elif eng_code in ("SF", "PD", "ZA") or eng_code[0:2] in ("AT", "NR"):
                    # an Anton preset's entry "AT/<preset>" (zynthian_lv2.add_anton_preset_engines)
                    # too: one engine per processor, "AT/<n>"
                    eng_key = f"{eng_code[0:2]}/{self.zyngine_counter}"
                    zyngine = zynthian_engine_class(self.state_manager)
                else:
                    eng_key = eng_code
                    zyngine = zynthian_engine_class(self.state_manager)
            except Exception as e:
                self.release_jacknames()
                logging.error(f"Can't start engine '{eng_code}' => {e}")
                self.engine_error = str(e)      # (the UI's message: ChainEdit)
                return None

            self.zyngines[eng_key] = zyngine
            self.release_jacknames()
            self.zyngine_counter += 1
            # Force Jack Tempo to update
            self.state_manager.zynseq.libseq.updateJackPosition()

        # Set extended configuration (optional)
        if eng_config:
            zyngine.set_extended_config(eng_config)

        processor.set_engine(zyngine)
        return zyngine

    def stop_engines(self, eng_keys):
        """Stop engines and remove them from the engine list. Several engines are stopped in
        parallel: each stop waits for its process to end (jalv: 0.1-0.4 s, sfizz up to 1 s: it acts on quit once a second).

        eng_keys : List of engine keys
        """
        engines = [self.zyngines.pop(eng_key) for eng_key in eng_keys]
        if not engines:
            return
        names = ", ".join(engine.get_name() for engine in engines)
        logging.debug(f"Stopping Unused Engines {eng_keys} ...")
        self.state_manager.set_busy_details(f"stopping engine{'s' if len(engines) > 1 else ''} {names}")

        def stop(engine):
            t = monotonic()
            try:
                engine.stop()
            except Exception as e:
                logging.error(f"Can't stop engine {engine.get_name()} => {e}")
            if monotonic() - t > 1.0:
                # which one held up a snapshot load
                logging.warning(f"Stopping engine {engine.get_name()} ({getattr(engine, 'jackname', '')}) took {monotonic() - t:.2f} s")
        if len(engines) == 1:
            stop(engines[0])
            return
        threads = [Thread(target=stop, args=(engine,), name=f"stop {engine.get_name()}") for engine in engines]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    def stop_unused_engines(self):
        """Stop engines that are not used by any processors"""
        self.stop_engines([eng_key for eng_key, engine in self.zyngines.items() if not engine.processors])

    def stop_unused_single_proc_engines(self):
        """Stop engines that need restart and are not used by any processors.
        Engines with one process per processor (jalv, clapjack, sfizz, Pure Data: keys "JV/<n>",
        "CP/<n>", "SF/<n>", "PD/<n>", see start_engine) are never reused, so the old ones are stopped here, in parallel,
        before set_state loads the new chains: otherwise the old sfizz and Pure Data processes (and
        their samples) stayed until stop_unused_engines after the load."""
        self.stop_engines([eng_key for eng_key, engine in self.zyngines.items()
                           if not engine.processors and (eng_key.startswith(("JV/", "CP/", "SF/", "PD/", "AT/", "NR/"))
                                                         or eng_key in self.single_processor_engines)])

    def filtered_engines_by_cat(self, etype, all=False):
        """Get dictionary of engine info filtered by type and indexed by catagory
            etype: type of engine
            all: include "disabled" engine too
        """
        result = {}
        if etype == "norns":
            # (a view of the norns script entries by tag: zynthian_lv2.norns_engines_by_cat)
            by_cat = zynthian_lv2.norns_engines_by_cat(all)
            return {cat: {k: i for k, i in es.items() if i.get("ENGINE", True) is not None}
                    for cat, es in by_cat.items() if es}
        if etype in zynthian_lv2.engines_by_type:
            # Add categories in right order
            for eng_cat in zynthian_lv2.engine_categories[etype]:
                result[eng_cat] = {}
            if etype == "Modulator":
                # A view of other types' engines, made now (their ENABLED as it is now)
                by_type = zynthian_lv2.get_modulator_engines()
            else:
                by_type = zynthian_lv2.engines_by_type[etype]
            # Add engines to each category
            for eng_code, info in by_type.items():
                if eng_code.startswith("NR/"):
                    continue                # (norns' scripts: Add chain's own "norns", not Special's)
                eng_cat = info["CAT"]
                if eng_cat in result:
                    hide_if_single_proc = eng_code not in self.single_processor_engines or eng_code not in self.zyngines
                    # ENGINE is None for engines that can't run (see get_engine_info)
                    available = info.get("ENGINE", True) is not None
                    if (info["ENABLED"] or all) and hide_if_single_proc and available:
                        result[eng_cat][eng_code] = info
                else:
                    logging.error(f"Engine '{eng_code}' has invalid category '{eng_cat}'!")
            # Remove empty categories
            for eng_cat in list(result.keys()):
                if not result[eng_cat]:
                    del result[eng_cat]
        return result

    # Seconds a name given by get_next_jackname stays reserved for its engine when start_engine
    # doesn't release it (an engine created elsewhere): longer than a jalv may take to start
    JACKNAME_RESERVE_SECONDS = 120

    def get_next_jackname(self, jackname, sanitize=True):
        """Get the next available jackname: "<stub>-NN" with the lowest NN no processor, engine
        or JACK client has. A name counts as NN's whatever follows "<stub>-NN" ("Obxd-01-237", a
        client PipeWire renamed; "Obxd-01-01", jackd's rename) and also with pipewire-jack's
        placeholder prefix "pw-". The name is reserved until start_engine has the engine (or
        JACKNAME_RESERVE_SECONDS): engines started at the same time get different names.

        jackname : stub of jackname
        """

        try:
            # Jack, when listing ports, accepts regular expressions as the jack name.
            # So, for avoiding problems, jack names shouldn't contain regex characters.
            if sanitize:
                jackname = re.sub(r"[\_]{2,}", "_", re.sub(r"[\s\'\*\(\)\[\]]", "_", jackname))
            with self.jackname_lock:
                now = monotonic()
                for name, (thread_id, t) in list(self.jacknames_reserved.items()):
                    if now - t > self.JACKNAME_RESERVE_SECONDS:
                        del self.jacknames_reserved[name]
                names = set(self.jacknames_reserved)
                for processor in self.get_processors():
                    names.add(processor.get_jackname())
                for engine in list(self.zyngines.values()):
                    names.add(getattr(engine, "jackname", None))
                names |= zynautoconnect.get_client_names()
                pattern = re.compile(r"(?:pw-)?" + re.escape(jackname) + r"-(\d+)(?:-|:|$)")
                used = set()
                for name in names:
                    m = pattern.match(name) if name else None
                    if m:
                        used.add(int(m.group(1)))
                i = 1
                while i in used:
                    i += 1
                name = f"{jackname}-{i:02}"
                self.jacknames_reserved[name] = (get_ident(), now)
                return name
        except Exception as e:
            logging.error(e)
            return f"{jackname}-00"

    def release_jacknames(self):
        """Release the names get_next_jackname reserved for this thread's engine: start_engine,
        when the engine and its processor have it (or its start failed)"""
        with self.jackname_lock:
            for name, (thread_id, t) in list(self.jacknames_reserved.items()):
                if thread_id == get_ident():
                    del self.jacknames_reserved[name]

    def reload_engine_preset_info(self, eng_code):
        """Reload preset info for an engine

        eng_code : engine code
        """

        self.state_manager.start_busy("reload_engine_preset_info", "Scanning for banks & presets")
        if eng_code.startswith("JV/"):
            try:
                plugin_uri = self.engine_info[eng_code]['URL']
                #zynthian_lv2.generate_presets_cache_workaround()
                zynthian_lv2.generate_plugin_presets_cache(plugin_uri, True)
            except Exception as e:
                logging.error(e)

        for proc in self.processors.values():
            if eng_code and proc.eng_code.startswith(eng_code):
                try:
                    proc.engine.load_preset_info()
                except:
                    pass
        self.state_manager.end_busy("reload_engine_preset_info")

    # ------------------------------------------------------------------------
    # State Management
    # ------------------------------------------------------------------------

    def get_state(self):
        """Get dictionary of chain slot states indexed by chain id"""

        state = {}
        for chain_id in self.chains:
            state[chain_id] = self.chains[chain_id].get_state()
        return state

    def set_state(self, state, engine_config, merge=False):
        """Create chains from state

        state : List of chain states
        engine_config: Extended engine config
        Returns : True on success
        """

        # Not at the top: zynthian_state_manager imports this module, and an import cycle breaks
        # importing this module first (zynthian-webconf's presets page)
        from zyngine.zynthian_state_manager import MAIN_MIXBUS_ID

        self.state_manager.start_busy("set_chain_state", None, "loading chains")
        self._restoring_state += 1
        try:
            self._set_state(state, engine_config, merge, MAIN_MIXBUS_ID)
        finally:
            self._restoring_state -= 1
            self.state_manager.end_busy("set_chain_state")

    def _set_state(self, state, engine_config, merge, MAIN_MIXBUS_ID):

        if not merge:
            # Remove all chains but don't the unused engines yet
            self.remove_all_chains(False)

        # Stop those unused engines that need restart
        self.stop_unused_single_proc_engines()

        # The LV2 data (built on first use) at once, before the first LV2 processor needs it
        if not zynthian_lv2.is_world_loaded() and any(
                str(eng_code).startswith("JV/") for chain_state in state.values()
                for slot_state in chain_state.get("slots", []) for eng_code in slot_state.values()):
            self.state_manager.start_busy("lv2_data", None, "loading LV2 data")
            try:
                zynthian_lv2.get_world()
            finally:
                self.state_manager.end_busy("lv2_data")

        for chain_id, chain_state in state.items():
            if merge:
                chain_id = None
            chain_id = self.add_chain_from_state(chain_id, chain_state)
            self.state_manager.step_busy_progress()
            if "slots" in chain_state:
                local_modulators = {str(pid) for pid in chain_state.get("modulators", [])}
                slot = 0
                for slot_state in chain_state["slots"]:
                    # slot_state is a dict of proc_id:proc_type for procs in this slot
                    for proc_id, eng_code in slot_state.items():
                        self.state_manager.step_busy_progress()
                        if proc_id == str(MAIN_MIXBUS_ID):
                            continue  # Do not replace main mixbus audio mixer processor
                        try:
                            eng_config = engine_config[eng_code]
                        except:
                            eng_config = None
                        # TODO: insert in correct slot, accounting for slot being relative to subchain type
                        # Use index to identify first proc in slot (add in series)
                        # (an instrument chain's local modulators: by their ids)
                        processor = self.add_processor(chain_id, eng_code, slot, proc_id=int(proc_id), eng_config=eng_config,
                                                       midi_autolearn=False,
                                                       as_modulator=str(proc_id) in local_modulators)
                        if processor:
                            slot = self.chains[chain_id].get_slot(processor)
                    slot += 1
            # Chain controllers: their pages, else upstream's list (pages of 4, in order)
            if "zctrl_pages" in chain_state:
                self.chains[chain_id].zctrl_pages.set_state(chain_state["zctrl_pages"],
                                                             chain_state.get("zctrl_pages_current", 0))
            elif "zctrls" in chain_state:
                self.chains[chain_id].set_zctrls_state(chain_state["zctrls"])
            ease = chain_state.get("ease")
            self.chains[chain_id].ease = dict(ease) if isinstance(ease, dict) else {}
        self.rebuild_optimisation_cache()

    def restore_presets(self):
        """Restore presets in active chain"""

        for processor in self.get_processors(self.active_chain.chain_id):
            processor.restore_preset()

    # ----------------------------------------------------------------------------
    # MIDI CC
    # ----------------------------------------------------------------------------

    def pack_midi_bind_key(self, cc, chan, zmip, chain_id):
        chan = min(chan, 255)
        return (chain_id << 24) | (zmip << 16) | (chan << 8) | cc

    def unpack_midi_bind_key(self, key):
        """ Unpack the 32-bit MIDI bindingin key
            Returns: Tuple (cc, chan, zmip, chain_id)
        """
        return (key & 0xff, (key >> 8) & 0xff, (key >> 16) & 0xff, (key >> 24) & 0xff)

    def add_midi_binding(self, zctrl, midi_cc, midi_chan=None, zmip=None, chain_id=None):
        """ Adds a midi CC binding for a zctrl

        zctrl : Controller object
        midi_cc : CC number of CC message
        midi_chan : MIDI channel to bind (Optional: Default - None (or 0xFF) to bind to all MIDI channels)
        zmip : ZMIP of MIDI device (Optional: Default - None to bind all MIDI inputs)
        chain_id : Id of chain to bind (Optional: Default - None (or 0xFF) for global binding)
        """

        if zctrl is None:
            return
        if midi_chan is None:
            midi_chan = 0xff # Allow for any MIDI channel (I don't think this is used)
        zmips = []
        if zmip is None:
            for i in range(ZMIP_STEP_INDEX + 1):
                zmips.append(i)
        else:
            zmips = [zmip]
        if chain_id is None:
            chain_id = 0xff # No chain so global binding

        # Remove existing automate binding
        if ZMIP_STEP_INDEX in zmips:
            mask = ZMIP_STEP_INDEX << 16
            for key in list(self.midi_cc_binding):
                if key & mask == mask and zctrl in self.midi_cc_binding[key]:
                    self._remove_midi_binding(zctrl, key)

        for zmip in zmips:
            key = self.pack_midi_bind_key(midi_cc, midi_chan, zmip, chain_id)
            if zmip == ZMIP_STEP_INDEX:
                key |= 0xff000000
            if key in self.midi_cc_binding:
                if zctrl not in self.midi_cc_binding[key]:
                    self.midi_cc_binding[key].append(zctrl)
            else:
                self.midi_cc_binding[key] = [zctrl]
        self.midi_bindings_changed()

    def _remove_midi_binding(self, zctrl, key):
        """ Remove a midi learn binding for a zctrl

        zctrl : Controller object
        key : 32-bit packed key
        """

        try:
            self.midi_cc_binding[key].remove(zctrl)
            if not self.midi_cc_binding[key]:
                del self.midi_cc_binding[key]
        except:
            pass
        self.midi_bindings_changed()

    def add_default_midi_binding(self, zctrl, processor):
        """ Add the engine's default MIDI CC binding for a zctrl (if it has one), bound to ALL MIDI channels

        zctrl : Controller object
        processor : Processor that owns the controller
        """

        if zctrl.midi_cc is None or not zctrl.midi_autolearn:
            return
        try:
            chain_id = processor.chain.chain_id
        except AttributeError:
            return
        self.add_midi_binding(zctrl, zctrl.midi_cc, None, None, chain_id)

    def restore_default_midi_binding(self, obj=None):
        """ Clear all MIDI bindings then re-apply the engines' default bindings

        obj : Object to restore [chain_id | processor | zctrl] (Default: active chain)
        """

        if obj is None:
            obj = self.active_chain.chain_id
        if obj is None:
            return
        self.clean_midi_binding(obj)

        if isinstance(obj, zynthian_controller):
            self.add_default_midi_binding(obj, obj.processor)
        elif isinstance(obj, zynthian_processor):
            for zctrl in obj.controllers_dict.values():
                self.add_default_midi_binding(zctrl, obj)
        elif isinstance(obj, int):
            for proc in self.get_processors(obj):
                for zctrl in proc.controllers_dict.values():
                    self.add_default_midi_binding(zctrl, proc)

    def midi_bindings_changed(self):
        """ Call after any change to midi_cc_binding """

        self.update_automate_cc_filter()
        self.cc_feedback.bindings_changed()

    def update_automate_cc_filter(self):
        """ Block parameter automation CC from being routed to MIDI outputs """

        automate = set()
        for key in self.midi_cc_binding:
            cc, chan, zmip, chain_id = self.unpack_midi_bind_key(key)
            if zmip == ZMIP_STEP_INDEX and chan < 16 and cc < 128:
                automate.add((chan, cc))
        try:
            for chan, cc in automate - self._automate_cc_filter:
                lib_zyncore.zmip_set_cc_ui_only(ZMIP_STEP_INDEX, chan, cc, 1)
            for chan, cc in self._automate_cc_filter - automate:
                lib_zyncore.zmip_set_cc_ui_only(ZMIP_STEP_INDEX, chan, cc, 0)
            self._automate_cc_filter = automate
        except Exception as e:
            logging.warning(f"Failed to update automation CC filter in zynmidirouter: {e}")

    def toggle_midi_binding(self, zctrl, midi_cc, midi_chan, zmip, chain_id=None):
        """ Add or remove a midi learn binding for a zctrl

        zctrl : Controller object
        midi_cc : CC number of CC message
        midi_chan : MIDI channel
        zmip : ZMIP of MIDI device
        chain_id : Id of chain to bind (Optional: Default - None (or 0xFF) for global binding)
        """

        if chain_id is None:
            chain_id = 0xff
        key = self.pack_midi_bind_key(midi_cc, midi_chan, zmip, chain_id)

        try:
            exists = zctrl in self.midi_cc_binding[key]
        except:
            exists = False
        if exists:
            self._remove_midi_binding(zctrl, key)
            if not self.get_midi_binding_from_zctrl(zctrl, filter_automate=False, max_results=1):
                self.remove_unused_automate(zctrl)
        else:
            self.add_midi_binding(zctrl, midi_cc, midi_chan, zmip, chain_id)

    def remove_unused_automate(self, zctrl, automated=None):
        """ Remove automation binding from a zctrl if no patterns are automated by it

        zctrl : Controller object
        automated : Dictionary of get_automated_patterns results indexed by (cc, chan), to fill and reuse (optional)
        """

        result = self.get_midi_binding_from_zctrl(zctrl, filter_chain=False, filter_global=False, max_results=1)
        if not result:
            return
        key = result[0][0]
        cc, chan, zmip, chain_id = self.unpack_midi_bind_key(key)
        try:
            if automated is None:
                remove_automate = self.state_manager.zynseq.get_automated_patterns(cc, chan) == []
            else:
                if (cc, chan) not in automated:
                    automated[(cc, chan)] = self.state_manager.zynseq.get_automated_patterns(cc, chan)
                remove_automate = automated[(cc, chan)] == []
        except:
            remove_automate = True
        if remove_automate:
            self._remove_midi_binding(zctrl, key)

    def clear_midi_binding(self, proc, symbol):
        """Removes all midi bindings from a zctrl, including automation only if no patterns automated by this control

        proc : Processor object
        symbol : Control symbol
        """

        try:
            zctrl = proc.controllers_dict.get(symbol)
        except AttributeError:
            return
        if zctrl is not None:
            self.clear_zctrl_midi_binding(zctrl)

    def clear_zctrl_midi_binding(self, zctrl):
        """Removes all midi bindings from a zctrl, including automation only if no patterns automated by this control

        zctrl : Controller object
        """

        for key in list(self.midi_cc_binding):
            if zctrl not in self.midi_cc_binding[key]:
                continue
            cc, chan, zmip, chain_id = self.unpack_midi_bind_key(key)
            if zmip == ZMIP_STEP_INDEX:
                continue
            zctrls = self.midi_cc_binding[key]
            try:
                zctrls.remove(zctrl)
            except:
                pass
            if not zctrls:
                self.midi_cc_binding.pop(key)

        if self._removing_all_chains:
            self._unused_automate_zctrls.append(zctrl)
        else:
            self.remove_unused_automate(zctrl)
            self.cc_feedback.bindings_changed()

    def get_midi_binding_from_zctrl(self, zctrl, filter_chain=True, filter_global=True, filter_automate=True, max_results=None):
        """ Get list of MIDI learn binding for a zctrl

        zctrl: zctrl object
        filter_chain: True to include chain bindings (Optional: Default - True)
        filter_abs: True to include global bindings (Optional: Default - True)
        filter_automate: True to include sequencer automate bindings (Optional: Default - True)
        max_results: Maximum quantity of results (Optional: Default - None for unlimited)

        Returns: List of tuples (key, type) where key is 32-bit packed key (chain_id,zmip,chan,cc) and type is "chain", "global" or "automate"
        """

        result = []
        for key, zctrls in self.midi_cc_binding.items():
            if max_results is not None and len(result) == max_results:
                return result
            if zctrl in zctrls:
                cc, chan, zmip, chain_id = self.unpack_midi_bind_key(key)
                if zmip == ZMIP_STEP_INDEX:
                    if filter_automate:
                        result.append([key, "automate"])
                    continue
                if filter_chain and chain_id != 0xff:
                    result.append([key, "chain"])
                if filter_global and chain_id == 0xff:
                    result.append([key, "global"])
        return result

    def get_spare_automate_cc(self, chan, exclude=()):
        """ Get the lowest CC that is available for parameter automation on a MIDI channel

        chan: MIDI channel
        exclude: Sequence of CC numbers that must not be used (Optional)

        Returns: CC number or None if there are no spare CC
        """

        zynseq = self.state_manager.zynseq
        exclude = exclude + (64,) # Sustain pedal is always available for automation.
        for cc in range(128):
            if cc in exclude:
                continue
            if self.pack_midi_bind_key(cc, chan, ZMIP_STEP_INDEX, 0xff) in self.midi_cc_binding:
                continue
            try:
                if zynseq.is_cc_used(cc, chan):
                    continue
            except Exception as e:
                logging.warning(f"Failed to check if CC{cc} is used on channel {chan}: {e}")
            return cc
        return None

    def is_automate_cc(self, chan, cc):
        """ Check if a CC is used for parameter automation on a MIDI channel

        chan: MIDI channel
        cc: CC number

        Returns: True if used
        """

        return self.pack_midi_bind_key(cc, chan, ZMIP_STEP_INDEX, 0xff) in self.midi_cc_binding

    def reassign_automate_cc(self, chan, cc):
        """ Move parameter automation from a CC to the next spare CC

        chan: MIDI channel
        cc: CC number of the parameter automation to move

        Returns: New CC number or None if there is no spare CC or nothing is automated with the CC
        """

        key = self.pack_midi_bind_key(cc, chan, ZMIP_STEP_INDEX, 0xff)
        if key not in self.midi_cc_binding:
            return None
        new_cc = self.get_spare_automate_cc(chan, exclude=(cc,))
        if new_cc is None:
            logging.warning(f"No more CC available for automation on channel {chan}")
            return None
        self.state_manager.zynseq.move_cc(cc, new_cc, chan)
        self.midi_cc_binding[self.pack_midi_bind_key(new_cc, chan, ZMIP_STEP_INDEX, 0xff)] = self.midi_cc_binding.pop(key)
        self.midi_bindings_changed()
        logging.debug(f"Moved automation on channel {chan} from CC{cc} to CC{new_cc}")
        return new_cc

    def claim_output_cc(self, chan, cc):
        """ Make a CC available for MIDI output automation on a MIDI channel

        chan: MIDI channel
        cc: CC number

        Returns: True if the CC is available for MIDI output, False if parameter automation could not be moved
        """

        if not self.is_automate_cc(chan, cc):
            return True
        return self.reassign_automate_cc(chan, cc) is not None

    def enable_automate_zctrl(self, zctrl):
        """ Add automation MIDI binding to a zctrl using the next spare CC on its MIDI channel

        zctrl: Controller object

        Returns: CC number of automation or None if failed
        """

        try:
            chan = zctrl.processor.midi_chan
        except:
            return # Can't do anything without a valid zctl and midi chan
        if chan is None:
            return

        result = self.get_midi_binding_from_zctrl(zctrl)
        automate_cc = None
        for ml in result:
            if ml[1] == "automate":
                automate_cc = ml[0] & 0xff
                break
        if automate_cc is None:
            automate_cc = self.get_spare_automate_cc(chan)
            if automate_cc is None:
                logging.warning(f"No more CC available for automation on channel {chan}")
                return
            self.midi_cc_binding[self.pack_midi_bind_key(automate_cc, chan, ZMIP_STEP_INDEX, 0xff)] = [zctrl]
            self.midi_bindings_changed()
        return automate_cc

    def disable_automate_zctrl(self, zctrl):
        result = self.get_midi_binding_from_zctrl(zctrl, filter_chain=False, filter_global=False)
        for ml in result:
            self._remove_midi_binding(zctrl, ml[0])
        return True

    def toggle_automate_zctrl(self, zctrl):
        """ Toggle automation MIDI binding of a zctrl

        zctrl: Controller to add
        """

        if self.get_midi_binding_from_zctrl(zctrl, filter_chain=False, filter_global=False):
            self.disable_automate_zctrl(zctrl)
        else:
            self.enable_automate_zctrl(zctrl)

    def get_automate_zctrls(self, chan):
        """ Get a dictionary of automated zctrls, indexed by MIDI CC

        chan: MIDI channel
        """

        result = {}
        for cc in range(128):
            key = self.pack_midi_bind_key(cc, chan, ZMIP_STEP_INDEX, 0xff)
            zctrls = self.midi_cc_binding.get(key)
            if zctrls:
                result[cc] = zctrls
        return result

    def midi_control_change(self, zmip, midi_chan, cc_num, cc_val):
        """Send MIDI CC message to relevant chain

        zmip : Index of MIDI input device
        midi_chan : MIDI channel
        cc_num : CC number
        cc_val : CC value
        """

        # Handle bank change (CC0/32)
        # TODO: Validate and optimise bank change code
        if zynthian_gui_config.midi_bank_change:
            for chain_id in self._midi_chan_2_chain_ids[midi_chan]:
                chain = self.chains[chain_id]
                if cc_num == 0:
                    for processor in chain.get_processors():
                        processor.midi_bank_msb(cc_val)
                        break
                    return
                elif cc_num == 32:
                    for processor in chain.get_processors():
                        processor.midi_bank_lsb(cc_val)
                        break
                    return

        # Handle controller feedback from setBfree engine => setBfree sends feedback in assigned MIDI channels
        # Each engine sending feedback should use a separated zmip, currently only setBfree does.
        if zmip == ZMIP_CTRL_INDEX:
            #logging.debug(f"MIDI CONTROL FEEDBACK {midi_chan}, {cc_num} => {cc_val}")
            for proc in zynautoconnect.ctrl_fb_procs:
                try:
                    if proc.part_i == midi_chan:
                        for symbol, zctrl in proc.controllers_dict.items():
                            if zctrl.midi_cc == cc_num:
                                logging.debug(f"CONTROLLER FEEDBACK {proc.id}:{symbol} ({midi_chan}:{cc_num}) => {cc_val}")
                                #zctrl.midi_control_change(cc_val, send=False)
                                if zctrl.get_ignore_engine_fb():
                                    logging.debug(f"IGNORED!!!")
                                else:
                                    zctrl.set_value(cc_val, send=False)
                                return
                except Exception as e:
                    logging.warning(f"Can't manage control feedback for CH{midi_chan}:CC{cc_num} => {e}")
            return

        self.cc_feedback.cc_received(zmip, midi_chan, cc_num, cc_val)
        try:
            self._midi_control_change(zmip, midi_chan, cc_num, cc_val)
        finally:
            self.cc_feedback.cc_handled()

    def _midi_control_change(self, zmip, midi_chan, cc_num, cc_val):
        """Send MIDI CC message to the controllers bound to it"""

        # Handle global CC binding
        key = self.pack_midi_bind_key(cc_num, midi_chan, zmip, 0xff)
        zctrls = self.midi_cc_binding.get(key)
        if zctrls:
            for zctrl in zctrls:
                zctrl.midi_control_change(cc_val)

        # Handle active chain CC binding
        # Bound to specific MIDI channel
        key = key & 0xffffff | self.active_chain.chain_id << 24
        zctrls = self.midi_cc_binding.get(key)
        if zctrls:
            for zctrl in zctrls:
                zctrl.midi_control_change(cc_val)

        # Bound to any MIDI channel TODO: I don't know if this is used {BW}
        key |= (0xff << 8)
        zctrls = self.midi_cc_binding.get(key)
        if zctrls:
            for zctrl in zctrls:
                zctrl.midi_control_change(cc_val)

    def clean_midi_binding(self, obj):
        """ Removes all MIDI bindings from controls

        obj : Object to clean [chain_id | processor | zctrl] (Default: active chain)
        """

        if obj is None:
            obj = self.active_chain.chain_id
        if obj is None:
            return

        if isinstance(obj, zynthian_controller):
            self.clear_zctrl_midi_binding(obj)

        elif isinstance(obj, zynthian_processor):
            for symbol in obj.controllers_dict:
                self.clear_midi_binding(obj, symbol)

        elif isinstance(obj, int):
            for proc in self.get_processors(obj):
                for symbol in proc.controllers_dict:
                    self.clear_midi_binding(proc, symbol)

    # ----------------------------------------------------------------------------
    # MIDI Program Change (when ZS3 is disabled!)
    # ----------------------------------------------------------------------------

    def set_midi_prog_preset(self, midi_chan, midi_prog):
        """Send MIDI PC message to relevant chain

        midi_chan : MIDI channel
        midi_prog : Program change value
        """

        changed = False
        for processor in self.get_processors(type="MIDI Synth"):
            try:
                mch = processor.midi_chan
                if mch is None or mch == midi_chan:
                    # TODO This is really DIRTY!!
                    # Fluidsynth engine => ignore Program Change on channel 10
                    if processor.engine.nickname == "FS" and mch == 9:
                        continue
                    changed |= processor.set_preset(midi_prog, True)
            except Exception as e:
                logging.error(f"Can't set preset for CH#{midi_chan}:PC#{midi_prog} => {e}")
        return changed

    def set_midi_chan(self, chain_id, midi_chan, send_signal=False):
        """Set chain MIDI channel

        chain_id : Chain ID
        midi_chan : MIDI channel
        send_signal : True to send SS_SET_MIDI_CHAN (user action). False when creating chains or loading state.
        """

        if chain_id not in self.chains:
            return
        chain = self.chains[chain_id]

        # Remove current midi_chan(s) from dictionary
        if isinstance(chain.midi_chan, int):
            midi_chans = []
            # Single MIDI channel
            if 0 <= chain.midi_chan < MAX_NUM_MIDI_CHANS:
                midi_chans = [chain.midi_chan]
            # ALL MIDI channels
            elif chain.midi_chan == 0xffff:
                midi_chans = list(range(MAX_NUM_MIDI_CHANS))

        chain.set_midi_chan(midi_chan)
        for mc in range(16):
            if not self._midi_chan_2_chain_ids[mc]:
                self.state_manager.zynseq.enable_channel(mc, False, refresh_state=False)
        self.state_manager.zynseq.enable_channel(midi_chan, True, refresh_state=True)

        # Add new midi_chan(s) to dictionary
        if isinstance(midi_chan, int):
            midi_chans = []
            # Single MIDI channel
            if 0 <= midi_chan < MAX_NUM_MIDI_CHANS:
                midi_chans = [midi_chan]
            # ALL MIDI channels
            elif midi_chan == 0xffff:
                midi_chans = list(range(MAX_NUM_MIDI_CHANS))
        self.rebuild_optimisation_cache()
        if send_signal:
            zynsigman.send_queued(zynsigman.S_CHAIN_MAN, zynsigman.SS_SET_MIDI_CHAN, chain_id=chain_id, midi_chan=midi_chan)

    def get_free_midi_chans(self):
        """Get list of unused MIDI channels"""

        free_chans = list(range(MAX_NUM_MIDI_CHANS))
        try:
            free_chans.remove(zynthian_gui_config.master_midi_channel)
        except:
            pass
        for chain_id in self.chains:
            try:
                free_chans.remove(self.chains[chain_id].midi_chan)
            except:
                pass
        return free_chans

    def get_next_free_midi_chan(self, chan=0):
        """Get next unused MIDI channel

        chan : MIDI channel to search from (Default: 0)
        """

        free_chans = self.get_free_midi_chans()
        if chan is None:
            chan = 0
        for i in range(chan, MAX_NUM_MIDI_CHANS):
            if i in free_chans:
                return i
        for i in range(chan):
            if i in free_chans:
                return i
        raise Exception("No available free MIDI channels!")

    def get_auto_midi_chan(self):
        """Get the MIDI channel for a new chain when it is chosen automatically

        Returns : Lowest MIDI channel (0-15) not used by any chain and not the master channel,
        None if there is none
        """

        free_chans = self.get_free_midi_chans()
        for chan in range(16):
            if chan in free_chans:
                return chan
        return None

    def get_num_chains_midi_chan(self, chan):
        """Get num of chains with MIDI channel

        chan : MIDI channel to search
        """

        try:
            return len(self._midi_chan_2_chain_ids[chan])
        except:
            return 0

    def is_free_zmop_index(self, zmop_index):
        """Get next unused zmop index
        """

        for chain in self.chains.values():
            if chain.zmop_index is not None and chain.zmop_index == zmop_index:
                return False
        return True

    def get_next_free_zmop_index(self):
        """Get next unused zmop index
        """

        busy_zmops = [0] * MAX_NUM_ZMOPS
        for chain_id in self.chains:
            try:
                busy_zmops[self.chains[chain_id].zmop_index] = 1
            except:
                pass
        for i in range(0, MAX_NUM_ZMOPS):
            if not busy_zmops[i]:
                return i
        return None

    def get_synth_chain(self, midi_chan):
        """Get a chain in a given MIDI channel, preferably, a synth chain.
           If several synth chains in the same MIDI channel, take the first one.

        chan : MIDI channel
        Returns : Chain ID or None if not found
        """
        # Try to find a Synth processor in the specified MIDI channel ...
        for chain_id in self._midi_chan_2_chain_ids[midi_chan]:
            processors = self.get_processors(chain_id, "MIDI Synth")
            if len(processors) > 0:
                return self.chains[chain_id]
        # If not synth processors, return first chain in the MIDI channel
        for chain_id in self._midi_chan_2_chain_ids[midi_chan]:
            return self.chains[chain_id]
        return None

    def get_synth_processor(self, midi_chan):
        """Get a synth processor on MIDI channel
           If several synth chains in the same MIDI channel, take the first one.
           if not synth processors, try other processor types.

        chan : MIDI channel
        Returns : Processor or None on failure
        """
        # Try to find a Synth processor in the specified MIDI channel ...
        for chain_id in self._midi_chan_2_chain_ids[midi_chan]:
            processors = self.get_processors(chain_id, "MIDI Synth")
            if len(processors) > 0:
                return processors[0]
        # If not synth processors, try other processor types...
        for chain_id in self._midi_chan_2_chain_ids[midi_chan]:
            processors = self.get_processors(chain_id)
            if len(processors) > 0:
                return processors[0]
        return None

    def get_synth_preset_name(self, midi_chan):
        """Get the preset name for a synth on MIDI channel
           If several synth chains in the same MIDI channel, take the first one.
           if not synth processors, try other processor types.

        chan : MIDI channel
        Returns : Preset name or None on failure
        """
        proc = self.get_synth_processor(midi_chan)
        if proc:
            res = proc.get_preset_name()
            if not res:
                res = proc.get_bank_name()
            if not res:
                res = proc.get_name()
            if res:
                return res.replace("_", " ")
        return ""

    def init_MPE(self):
        for chain in self.chains.values():
            chain.init_MPE()

    # ---------------------------------------------------------------------------
    # Extended Config
    # ---------------------------------------------------------------------------

    def get_zyngines_state(self):
        """Get state model for engines extended configuration as a dictionary"""

        # TODO: Although this relates to zyngine it may be advantageous to move to processor state
        state = {}
        for zyngine in self.zyngines.values():
            state[zyngine.nickname] = zyngine.get_extended_config()
        return state

# -----------------------------------------------------------------------------


# Call class method to get engine info into the "engine_info" class variable
zynthian_chain_manager.get_engine_info()

# -----------------------------------------------------------------------------
