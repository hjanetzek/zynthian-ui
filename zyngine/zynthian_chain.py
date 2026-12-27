# *****************************************************************************
# ZYNTHIAN PROJECT: Zynthian Chain (zynthian_chain)
#
# zynthian chain
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
#                         Brian Walton <riban@zynthian.org>
#
# *****************************************************************************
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
# *****************************************************************************

import ctypes
import logging

# Zynthian specific modules
import zynautoconnect
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_zctrl_pages import ZctrlPages
from zyncoder.zyncore import lib_zyncore


class zynthian_chain:

    # ------------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------------

    def __init__(self, chain_id, midi_chan=None, midi_thru=False, audio_thru=False):
        """ Create an instance of a chain

        A chain contains zero or more slots.
        Each slot may contain one or more processing processors.
        Processors receive audio/MIDI input from the previous slot.
        Processors in first slot use the chain's audio/MIDI input.
        An empty chain with audio input configured is pass-through.
        An empty chain with MIDI input configured is pass-through.
        Pass-through disabled by default.

        midi_chan : Optional MIDI channel for chain input / control
        midi_thru : True to enable MIDI thru for empty chain
        audio_thru : True to enable audio thru for empty chain
        """

        # Each slot contains a list of parallel processors
        self.midi_slots = []  # Midi subchain (list of lists of processors)
        # Synth/generator/special slots (should be single slot)
        self.synth_slots = []
        self.audio_slots = []  # Audio subchain (list of lists of processors)
        # Modulators, one per slot, side by side (the order is only for display): a modulation
        # chain's (docs/modulation.md "Modulation chains"), its strip (MM) in the first slot; an
        # instrument chain's own, local modulators (docs/modulation.md "Local modulators")
        self.mod_slots = []

        self.chain_id = chain_id  # Chain's ID
        # Chain's MIDI channel - None for purely audio chain, 0xffff for *All Chains*
        self.midi_chan = midi_chan
        self.zmop_index = None
        self.midi_thru = midi_thru  # True to pass MIDI if chain empty
        self.audio_thru = audio_thru  # True to pass audio if chain empty
        self.zynmixer_proc = None  # zynmixer (MI/MR) processor
        self.modulation_proc = None  # modulation strip (MM) processor: a modulation chain
        # Per-note modulation (docs/zynmod.md "Per-note modulation"): an instrument chain whose synth has
        # the MPE flag gets an MPE expander in its MIDI path, its local ZM modulators run per voice.
        # Settings: on, voices (None: the synth's polyphony, else 4), legato, a repeated key (retrigger: its
        # voice restarts, one key one note; else a new voice, the key's note-offs end its notes oldest first),
        # MPE controller input (the zmop passes all channels, the input read as MPE). mpe_expander: the
        # expander runs (the manager)
        self.per_note = False
        self.per_note_voices = None
        self.per_note_legato = False
        self.per_note_retrigger = False
        # notes from MIDI tools (the Q5 option): False their lanes' rest values; True they follow the original note's
        # lanes (their parent's clip lanes; only notes whose parent is known: ZM Arp's, docs/zynmod.md "ZM Arp")
        self.per_note_follow_tool_notes = False
        # the release time (seconds): a voice released by its note off counts as sounding this long (its modulation
        # goes on, a note takes it only when none is free), for synths without note ends (docs/zynmod.md "Note ends")
        self.per_note_release = self.PER_NOTE_RELEASE
        # (bend ranges in semitones: the member channels' the expander codes its pitch with, the master
        # channel's; a MIDI-out chain's expander sends both to the device, RPN 0 after its MCM)
        self.per_note_bend_range = self.PER_NOTE_BEND_RANGE
        self.per_note_master_bend_range = self.PER_NOTE_MASTER_BEND_RANGE
        self.mpe_input = False
        # MPE controller input's zones (the expander's input mode): "lower" (master channel 1), "upper" (16), "both",
        # "auto" (as the input's MPE configuration message says)
        self.mpe_input_zone = "lower"
        self.mpe_expander = None
        # Mute / solo of a MIDI-only chain (no mixer strip): its MIDI input (zmop) drops notes
        # (zynthian_chain_manager.update_midi_mutes)
        self.midi_mute = False
        self.midi_solo = False
        # The ease-mpe view of the chain (zynqt/ease_view.py): {"shown": bool, "instrument": its
        # Instrument.to_dict()}, empty while never used; saved with the chain
        self.ease = {}
        self._midi_dropping = False  # the zmop's drop-notes flag as set
        self._zmop_chan_trans = False  # the zmop translates the chain's channel to an engine channel
        self.midi_in = []
        self.midi_out = []
        self.audio_in = []
        self.audio_out = []

        self.status = ""  # Arbitary status text => THIS IS NOT USED AT ALL, RIGHT?

        self.current_processor = None  # Selected processor object
        self.title = None  # User defined title for chain
        self.midi_routes = {}  # Map of MIDI routes indexed by jackname
        self.audio_routes = {}  # Map of audio routes indexed by jackname
        # Chain controllers: named pages of 4 slots (chain.zctrls is their flat view)
        self.zctrl_pages = ZctrlPages(self)  # docs/chain-controller-pages.md
        self.reset()

    def reset(self):
        """ Resets chain, removing all processors

        Does not change midi/audio thru
        """

        if self.chain_id == 0:
            # Main mix bus
            self.title = "Main"
            self.audio_in = []
            # Default use first two physical audio outputs
            self.audio_out = ["^system:playback_1$|^system:playback_2$"]
            self.audio_thru = True
        else:
            self.title = ""
            if self.zynmixer_proc and self.zynmixer_proc.eng_code == "MR":
                self.audio_in = [] # We don't want any direct audio input connections to buses
            elif self.audio_thru:
                self.audio_in = [1, 2] # Default is to route first 2 audio inputs to audio chains
            self.audio_out = [0]

        if self.is_midi():
            lib_zyncore.zmop_reset_note_range_transpose(self.zmop_index)

        self.free_zmop()
        self.midi_out = []

        try:
            self.current_processor = self.audio_slots[0][0]
            self.current_processor.reset()
        except:
            self.current_processor = None
        self.rebuild_graph()

    def get_slots_by_type(self, type):
        """Get the list of slots

        type : Processor tye
        Returns : Slot list object
        """
        if type == "MIDI Tool":
            return self.midi_slots
        elif type == "Audio Effect":
            return self.audio_slots
        elif type == "Modulator":
            return self.mod_slots
        elif type is None:
            return self.midi_slots + self.synth_slots + self.audio_slots + self.mod_slots
        return self.synth_slots

    def get_type(self):
        if self.modulation_proc is not None:
            return "Modulation"
        if self.synth_slots:
            return "MIDI Synth"
        elif self.is_audio():
            return "Audio Effect"
        elif self.is_midi():
            return "MIDI Tool"
        else:
            return "Empty"

    # ----------------------------------------------------------------------------
    # Chain Management
    # ----------------------------------------------------------------------------

    def set_zmop_options(self):
        # Chains without a zmop (e.g. pure audio chains / Main) must not touch
        # any router port. Passing None to the C functions would be converted
        # to zmop index 0 by ctypes and clobber the first chain's flags.
        if self.zmop_index is None or self.zmop_index < 0:
            return
        if len(self.synth_slots) > 0:
            # IMPORTANT!!! Synth chains drop CC & PC messages
            # logging.info(f"Dropping MIDI CC & PC from chain {self.chain_id}")
            lib_zyncore.zmop_set_flag_droppc(self.zmop_index, 1)
            lib_zyncore.zmop_set_flag_dropcc(self.zmop_index, 1)
        else:
            # Audio & MIDI chains doesn't drop CC & PC messages
            # logging.info(f"Routing MIDI CC & PC to chain {self.chain_id}")
            lib_zyncore.zmop_set_flag_droppc(self.zmop_index, 0)
            lib_zyncore.zmop_set_flag_dropcc(self.zmop_index, 0)

    def set_zmop_index(self, iz):
        """Set chain zmop index

        iz : 0...16 (TODO: get maximum number of chains from lib_zyncore!)
        """
        self.free_zmop()
        if iz is not None and iz >= 0:
            self.zmop_index = iz
            self.midi_in = [f"ZynMidiRouter:ch{iz}_out"]
            lib_zyncore.zmop_reset_cc_route(iz)
            self.apply_zmop_midi_chan()
            # Reset drop flags in case this zmop index was previously in use
            self.set_zmop_options()

    def free_zmop(self):
        """If already using a zmop, release and reset it
        """
        if self.zmop_index is not None and self.zmop_index >= 0:
            lib_zyncore.zmop_reset_midi_chans(self.zmop_index)
            self._zmop_chan_trans = False
            if getattr(self, "_midi_dropping", False):
                # The next chain with this zmop gets its notes
                lib_zyncore.zmop_set_flag_dropnote(self.zmop_index, 0)
                self._midi_dropping = False
        self.zmop_index = None
        self.midi_in = []

    def set_midi_chan(self, chan):
        """Set chain (and its processors) MIDI channel

        chan : MIDI channel 0..15, 0xffff or None
        """

        self.midi_chan = chan
        self.apply_zmop_midi_chan()
        for processor in self.get_processors():
            processor.set_midi_chan(chan)

        self.init_MPE()

    def get_engine_midi_chan(self):
        """The MIDI channel (0..15) the chain's synth wants its events on ("Engine channel" controller),
        None for the chain's own channel"""
        for slot in self.synth_slots:
            for processor in slot:
                get_engine_midi_chan = getattr(processor, "get_engine_midi_chan", None)
                if get_engine_midi_chan:
                    engine_chan = get_engine_midi_chan()
                    if engine_chan is not None:
                        return engine_chan
        return None

    def apply_zmop_midi_chan(self):
        """Set the zmop's MIDI channel filter: the chain's channel, translated to the engine channel if the
        synth has one ("Engine channel" controller). A chain on ALL channels is never translated.

        Engines with their own translation (multitimbral parts, e.g. fluidsynth) set it after this, in their
        set_midi_chan(). Only the zmop's channel map is changed: note range, transpose, tuning, CC route stay.
        """
        iz = self.zmop_index
        if iz is None or iz < 0 or self.midi_chan is None:
            return
        # A chain taking MPE keeps its own channel: its MPE devices' routes pass all their channels
        # (apply_mpe_routes), every other input reaches it on its channel as any chain
        if 0 <= self.midi_chan < 16:
            engine_chan = self.get_engine_midi_chan()
            if engine_chan is None and getattr(self, "_zmop_chan_trans", False):
                # zmop_set_midi_chan() skips an unchanged channel: the translation would stay
                lib_zyncore.zmop_reset_midi_chans(iz)
            lib_zyncore.zmop_set_midi_chan(iz, self.midi_chan)
            if engine_chan is not None:
                lib_zyncore.zmop_set_midi_chan_trans(iz, self.midi_chan, engine_chan)
            self._zmop_chan_trans = engine_chan is not None
        elif self.midi_chan == 0xffff:
            lib_zyncore.zmop_set_midi_chan_all(iz)
            self._zmop_chan_trans = False
        self.apply_mpe_cc_route()
        self.apply_mpe_routes()

    def apply_mpe_routes(self):
        """The per-input channel rule of a chain taking MPE (docs/modulation.md "MPE devices"): the routes from
        the MPE devices (inputs marked "MPE device") and from the UI input (screens that send MPE) pass all
        their channels untouched (zmop_set_route_chans_all), so their member and master channels reach the
        chain, while every other input reaches it only on its own channel (active chain / multitimbral as
        usual). Which MPE device plays the chain is its route (MPE input here). Not taking MPE: no such route.
        A chain on ALL channels gets every channel from every input anyway (upstream's ALL)"""
        iz = self.zmop_index
        if iz is None or iz < 0:
            return
        from zynautoconnect import zynthian_autoconnect as zac
        mpe = self.takes_mpe_input()
        for zmip in range(zac.max_num_devs):
            lib_zyncore.zmop_set_route_chans_all(iz, zmip, int(bool(mpe and zac.is_mpe_input_zmip(zmip))))
        # the UI input (ZMIP_FAKE_UI follows ZMIP_CTRL, zynmidirouter.h)
        lib_zyncore.zmop_set_route_chans_all(iz, lib_zyncore.zmip_get_ctrl_index() + 1, int(bool(mpe)))
        # (MIDI tools that decode MPE themselves: Anton's chain input takes the zones)
        for slot in self.midi_slots:
            for processor in slot:
                changed = getattr(processor.engine, "chain_mpe_changed", None)
                if changed:
                    try:
                        changed()
                    except Exception as e:
                        logging.warning(f"{processor.get_name()}: the chain's MPE input => {e}")

    def takes_mpe_input(self):
        """The zmop passes all channels and the synth reads them as MPE (chain_manager.mpe_input_mode):
        per-note modulation running with MPE controller input, or (no expander) an MPE synth on all
        channels"""
        if self.mpe_expander is not None:
            # per-note modulation runs: MPE with "MPE controller input", else plain notes (its channel)
            return bool(self.mpe_input)
        # (a MIDI-out chain's device isn't known to take MPE without per-note modulation)
        try:
            return self.is_synth() and self.is_mpe() and isinstance(self.midi_chan, int) and \
                (0 <= self.midi_chan < 16 or self.midi_chan == 0xFFFF)
        except Exception:
            return False

    # The CCs a chain taking MPE input passes from devices (docs/modulation.md "Screens that send MPE"):
    # CC74, the MPE timbre (slide), for the synth and the expander
    MPE_CCS = (74,)

    def apply_mpe_cc_route(self):
        """A chain taking MPE input gets the MPE CCs (74) in its zmop's MIDI CC list: added when it
        becomes MPE (channel, MPE flag, per-note modulation, MPE controller input, a snapshot's
        init_MPE), kept in its state's "cc_route"; kept when it stops (harmless, and the user's
        list isn't second-guessed)"""
        iz = self.zmop_index
        if iz is None or iz < 0 or not self.takes_mpe_input():
            return
        cc_route = (ctypes.c_uint8 * 128)()
        lib_zyncore.zmop_get_cc_route(iz, cc_route)
        missing = [cc for cc in self.MPE_CCS if not cc_route[cc]]
        if not missing:
            return
        for cc in missing:
            cc_route[cc] = 1
        lib_zyncore.zmop_set_cc_route(iz, cc_route)

    def is_mpe(self):
        """True if the chain's synth takes MPE: its engine's MPE flag (zynthian_lv2.is_mpe_engine: the
        engine config's "MPE", else the built-in list)"""
        if not self.synth_slots or not self.synth_slots[0]:
            return False
        proc = self.synth_slots[0][0]
        try:
            from zyngine import zynthian_lv2
            return zynthian_lv2.is_mpe_engine(proc.eng_code, getattr(proc, "eng_info", None))
        except Exception:
            return False

    def set_mpe_expander(self, slot):
        """The chain's MPE expander runs (its renderer slot) or not (None), set by the modulation manager
        (docs/zynmod.md "Per-note modulation"). While it runs it owns the synth's MPE zone (its MCM), and
        the zmop passes all channels only with MPE controller input; without, the chain's channel and
        init_MPE apply again"""
        if self.mpe_expander == slot:
            return
        self.mpe_expander = slot
        self.apply_zmop_midi_chan()
        if slot is None:
            self.init_MPE()

    def takes_per_note(self):
        """Per-note modulation is offered: a synth chain whose synth has the MPE flag, or a MIDI-out
        chain (an external MPE device, the expander's output to the chain's MIDI outputs)"""
        try:
            return bool((self.is_synth() and self.is_mpe()) or self.is_midi_out())
        except Exception:
            return False

    def is_midi_out(self):
        """A MIDI chain without a synth or mixer strip (MIDI tools or none): its MIDI goes to its MIDI
        outputs (devices, other chains). Per-note modulation plays an external MPE device there"""
        return self.is_midi_only() and not self.synth_slots

    def get_midi_out_devices(self):
        """The chain's MIDI outputs that are devices (port names or aliases), not chains"""
        return [out for out in self.midi_out if not isinstance(out, int)]

    def synth_polyphony(self):
        """The synth's polyphony if a controller tells it ("polyphony", "voices"), None"""
        if not self.synth_slots or not self.synth_slots[0]:
            return None
        ctrls = getattr(self.synth_slots[0][0], "controllers_dict", None) or {}
        for symbol in ("polyphony", "voices", "num_voices", "max_voices"):
            z = ctrls.get(symbol)
            if z is None:
                continue
            for value in (getattr(z, "get_value2label", lambda: None)(), z.value):
                try:
                    n = int(float(value))
                except (TypeError, ValueError):
                    continue
                if 1 <= n:
                    return n
        return None

    # Per-note modulation's defaults: an MPE zone's (MPE spec: members 48 semitones, master 2); a
    # MIDI-out chain's device gets all 15 member channels (an internal synth its polyphony, else 4)
    PER_NOTE_BEND_RANGE = 48
    PER_NOTE_MASTER_BEND_RANGE = 2
    PER_NOTE_DEVICE_VOICES = 15
    PER_NOTE_RELEASE = 0.5
    PER_NOTE_RELEASES = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0)

    def per_note_default_voices(self):
        """The voices without a setting: the synth's polyphony, else 4; a MIDI-out chain's device 15"""
        if self.is_midi_out():
            return self.PER_NOTE_DEVICE_VOICES
        return self.synth_polyphony() or 4

    def get_per_note_voices(self):
        """The voices of per-note modulation: as set, else per_note_default_voices (1..15)"""
        n = self.per_note_voices or self.per_note_default_voices()
        return max(1, min(15, int(n)))

    def get_per_note_state(self):
        """The per-note settings for the chain and ZS3 states (None: off)"""
        if not self.per_note:
            return None
        state = {"voices": self.per_note_voices}
        if self.per_note_legato:
            state["legato"] = True
        if self.per_note_retrigger:
            state["retrigger"] = True
        if self.per_note_follow_tool_notes:
            state["tool_notes"] = "follow"
        if self.mpe_input:
            state["mpe_input"] = True
            if self.mpe_input_zone != "lower":
                state["mpe_zone"] = self.mpe_input_zone
        if self.per_note_bend_range != self.PER_NOTE_BEND_RANGE:
            state["bend_range"] = self.per_note_bend_range
        if self.per_note_master_bend_range != self.PER_NOTE_MASTER_BEND_RANGE:
            state["master_bend_range"] = self.per_note_master_bend_range
        if self.per_note_release != self.PER_NOTE_RELEASE:
            state["release"] = self.per_note_release
        return state

    def set_per_note_state(self, state):
        """Restore the per-note settings (None: off); the caller tells the modulation manager"""
        state = state or None
        self.per_note = state is not None
        state = state or {}
        voices = state.get("voices")
        self.per_note_voices = max(1, min(15, int(voices))) if voices else None
        self.per_note_legato = bool(state.get("legato", False))
        self.per_note_retrigger = bool(state.get("retrigger", False))
        self.per_note_follow_tool_notes = state.get("tool_notes") == "follow"
        self.per_note_release = self._release(state.get("release"))
        self.per_note_bend_range = self._bend_range(state.get("bend_range"), self.PER_NOTE_BEND_RANGE)
        self.per_note_master_bend_range = self._bend_range(state.get("master_bend_range"),
                                                           self.PER_NOTE_MASTER_BEND_RANGE)
        zone = state.get("mpe_zone", "lower")
        self.mpe_input_zone = zone if zone in self.MPE_INPUT_ZONES else "lower"
        mpe_input = bool(state.get("mpe_input", False))
        if mpe_input != self.mpe_input:
            self.mpe_input = mpe_input
            self.apply_zmop_midi_chan()

    MPE_INPUT_ZONES = ("lower", "upper", "both", "auto")

    @staticmethod
    def _bend_range(value, default):
        """A bend range setting: 1..96 semitones (whole ones), the default when unset or invalid"""
        try:
            return max(1, min(96, int(round(float(value)))))
        except (TypeError, ValueError):
            return default

    @classmethod
    def _release(cls, value):
        """A release time setting: 0..30 s, the default when unset or invalid"""
        try:
            value = float(value)
        except (TypeError, ValueError):
            return cls.PER_NOTE_RELEASE
        return max(0.0, min(30.0, value)) if value == value else cls.PER_NOTE_RELEASE

    # Enable/Disable MPE for synth engines with the MPE flag:
    def init_MPE(self):
        self.apply_mpe_cc_route()
        if self.mpe_expander is not None:
            # the expander configures the synth's zone (its own MCM on its output)
            return
        if self.is_synth() and self.is_mpe() and self.zmop_index is not None:
            # an MPE synth takes MPE on its own channel too (its MPE devices' routes pass all channels,
            # apply_mpe_routes): its lower zone, 15 members
            self.init_MPE_zone(0x0, 15 if self.takes_mpe_input() else 0)

    # Init MPE zone:
    #  zone => 0x0=lower, 0xF=upper
    #  nchans => 1-15, 0 to disable MPE zone
    def init_MPE_zone(self, zone=0x0, nchans=0xF):
        lib_zyncore.zmop_send_ccontrol_change(self.zmop_index, zone, 0x65, 0x0)
        lib_zyncore.zmop_send_ccontrol_change(self.zmop_index, zone, 0x64, 0x6)
        lib_zyncore.zmop_send_ccontrol_change(self.zmop_index, zone, 0x6, nchans)

    def set_title(self, title):
        """ Set user defined title

        title : Chain title (None to use processor title
        """

        self.title = title

    def get_title(self):
        """Get chain title

        Returns : User defined chain title or processor name if not set
        """

        parts = self.get_description_parts(basepath=False, preset=False)
        if parts:
            return parts[0]
        else:
            return ""

    def get_description_parts(self, basepath=False, preset=False):
        """Get chain description parts, using synth or first processor

            - basepath: use engine's basepath or name
            - preset: include the selected preset
        """
        parts = []

        if self.synth_slots:
            proc = self.synth_slots[0][0]
        elif self.get_slot_count("Audio Effect"):
            proc = self.get_processors("Audio Effect")[0]
        elif self.get_slot_count("MIDI Tool"):
            proc = self.get_processors("MIDI Tool")[0]
        else:
            proc = None

        if self.title:
            parts.append(self.title)
        else:
            if self.chain_id == 0:
                parts.append("Main")
            elif not self.synth_slots and self.audio_thru:
                if self.zynmixer_proc and self.zynmixer_proc.eng_code == "MR":
                    parts.append(f"Effect Return {self.zynmixer_proc.mixer_chan}")
                else:
                    parts.append("Audio Input " + ','.join([str(i) for i in self.audio_in]))
            elif self.modulation_proc is not None:
                parts.append("Modulation")
            elif proc:
                if basepath:
                    parts.append(proc.get_basepath())
                else:
                    name = proc.get_name()
                    if name:
                        parts.append(name)

        if proc and preset:
            if len(proc.bank_list) > 1:
                bn = proc.get_bank_name()
                if not bn:
                    bn = ""
            else:
                bn = ""
            parts.append(bn)

            pn = proc.get_preset_name()
            if not pn:
                pn = ""
            parts.append(pn)

        if not parts:
            if self.synth_slots:
                chain_type = "Synth"
            elif self.modulation_proc is not None:
                chain_type = "Modulation"
            elif self.is_audio():
                chain_type = "Audio"
            elif self.is_midi():
                chain_type = "MIDI"
            else:
                chain_type = "Chain"
            parts.append(f"{chain_type} Chain {self.chain_id}")

        return parts

    def get_description(self, n_lines=None):
        """Get chain description text

            n_lines: Max number of lines. None is "All"
        """
        parts = self.get_description_parts(basepath=False, preset=True)
        return "\n".join(parts[:n_lines])

    def get_name(self):
        """Get chain name (short title)

        Returns : User defined chain title or default processor name if not set
        """
        parts = self.get_description_parts(basepath=True, preset=False)
        if parts:
            return parts[0]
        else:
            return ""

    # ----------------------------------------------------------------------------
    # Routing Graph
    # ----------------------------------------------------------------------------

    def rebuild_audio_graph(self):
        """Build dictionary of lists of sources mapped by destination"""

        # TODO: This is called too frequently
        if not zynautoconnect.acquire_lock():
            return

        self.audio_routes = {}
        # Add audio effects chain routes
        first_slot_sources = []
        if self.synth_slots:
            for proc in self.synth_slots[-1]:
                first_slot_sources.append(proc.get_jackname())
        elif self.zynmixer_proc and self.zynmixer_proc.eng_code == "MR":
            for am_slot in self.audio_slots:
                if am_slot[0].eng_code in ("MI", "MR"):
                    first_slot_sources = [f"zynmixer_chan:send_{am_slot[0].mixer_chan:02d}"]
                    break
        elif self.audio_thru:
            first_slot_sources = self.get_input_pairs()
        prev_slot_sources = first_slot_sources

        for slot in self.audio_slots:
            sources = []
            for processor in slot:
                jackname = processor.get_jackname()
                if jackname.startswith("zynmixer"):
                    jackname += f":output_{processor.mixer_chan:02d}"
                sources.append(jackname)
            if sources:
                for jackname in sources:
                    if jackname.startswith("zynmixer"):
                        jackname = jackname.replace("output_", "input_")
                    self.audio_routes[jackname] = prev_slot_sources.copy()
                prev_slot_sources = sources

        # Add special processor inputs
        if self.is_synth():
            processor = self.synth_slots[0][0]
            if processor.type == "Special":
                sources = self.get_input_pairs()
                self.audio_routes[processor.get_jackname()] = sources

        # A synth with audio inputs (an exciter, a vocoder's carrier) gets the chain's audio input
        # (docs/architecture.md "Synths with audio inputs"): none until the user picks one
        for processor in self.get_audio_input_synths():
            self.audio_routes[processor.get_jackname()] = self.get_input_pairs()

        # Connect end of chain
        # Use end of post fader chain

        for output in self.get_audio_out():
            self.audio_routes[output] = prev_slot_sources.copy()

        zynautoconnect.release_lock()
        zynautoconnect.request_audio_connect()

    def get_audio_input_synths(self):
        """The synth slot's processors with audio inputs (real audio, not CV: the engine's
        has_audio_inputs), which get the chain's audio input. "Special" processors are left out:
        they get it as audio thru chains (rebuild_audio_graph)."""
        procs = []
        if self.synth_slots:
            for processor in self.synth_slots[0]:
                if processor.type not in ("MIDI Synth", "Audio Generator"):
                    continue
                engine = getattr(processor, "engine", None)
                try:
                    if engine is not None and engine.has_audio_inputs():
                        procs.append(processor)
                except Exception as e:
                    logging.warning(f"Can't tell whether {processor.get_jackname()} has audio inputs => {e}")
        return procs

    def synth_takes_audio(self):
        """True if the chain's synth has audio inputs: the chain then has an audio input (audio_in,
        empty by default, picked in the chain options; once set, an "Audio Input" node next to the
        synth's input)"""
        return bool(self.get_audio_input_synths())

    def get_input_pairs(self):
        """Get jack regexp for pairs of system:capture ports

        Returns : List of regexps
        """

        if self.chain_id == 0:
            return self.audio_in.copy()
        sources = []
        input_ports = zynautoconnect.get_audio_capture_ports()
        for i in range(0, len(self.audio_in), 2):
            a = self.audio_in[i]
            if a > len(input_ports):
                continue
            if i < len(self.audio_in) - 1:
                b = self.audio_in[i + 1]
                sources.append(f"^{input_ports[a-1].name}$|^{input_ports[b-1].name}$")
            else:
                sources.append(f"^{input_ports[a-1].name}$")
        return sources

    def rebuild_midi_graph(self):
        """Build dictionary of lists of sources mapped by destination"""

        if not zynautoconnect.acquire_lock():
            return
        try:
            self._rebuild_midi_routes()
        finally:
            zynautoconnect.release_lock()
        zynautoconnect.request_midi_connect()

    def _rebuild_midi_routes(self):
        self.midi_routes = {}
        for i, slot in enumerate(self.midi_slots):
            if i == 0:
                continue  # Chain inputs are handled by autoconnect
            for processor in slot:
                sources = []
                for prev_proc in self.midi_slots[i - 1]:
                    sources.append(prev_proc.get_jackname())
                self.midi_routes[processor.get_jackname()] = sources

        sources = []
        if len(self.midi_slots):
            for prev_proc in self.midi_slots[-1]:
                sources.append(prev_proc.get_jackname())
        if self.synth_slots:
            for proc in self.synth_slots[0]:
                if proc.engine is None:
                    continue  # Engine not started (yet) or failed
                # TODO: Should always use engine's get_jackname? => proc.get_jackname(True)
                dst_jackname = proc.engine.get_jackname()
                self.midi_routes[dst_jackname] = sources
                # Special Engines can generate MIDI output too!!
                if proc.type == "Special":
                    sources = [dst_jackname]
        elif len(self.midi_slots) == 0 and self.midi_thru:
            sources = self.midi_in
        for output in self.midi_out:
            self.midi_routes[output] = sources
        # Feed output of MIDI chain to all audio processors - ideally this should only feed processors with
        # MIDI inputs but it is probably as simple to let autoconnect deal with that.
        # Audio processors get what the synth gets: the last MIDI tool's output, else (no MIDI tools)
        # the chain's MIDI input, as autoconnect feeds the synth (vocoders, pitch-tracking effects, ...)
        fx_sources = sources
        if not fx_sources and len(self.midi_slots) == 0:
            fx_sources = self.midi_in
        for slot in self.audio_slots:
            for proc in slot:
                if proc.eng_code not in ["MI", "MR"] and proc.engine is not None:
                    self.midi_routes[proc.engine.jackname] = fx_sources

    def rebuild_graph(self):
        """Build dictionary of lists of destinations mapped by source"""

        self.rebuild_midi_graph()
        self.rebuild_audio_graph()

    def get_audio_out(self):
        """Get list of audio playback port names"""

        return self.audio_out.copy()

    def toggle_audio_out(self, out):
        """Toggle chain audio output

        out : Jack port regex or chain id of destination to toggle
        """

        if out not in self.audio_out:
            self.audio_out.append(out)
        else:
            try:
                self.audio_out.remove(out)
            except:
                pass
        logging.debug(f"Toggling Audio Output: {out}")

        self.rebuild_audio_graph()
        zynautoconnect.request_audio_connect(True)

    def toggle_audio_in(self, input):
        """Toggle chain audio in (physcial capture port)

        input : Index of physical audio input (1-based)
        """

        if input in self.audio_in:
            self.audio_in.remove(input)
        else:
            self.audio_in.append(input)

        self.rebuild_audio_graph()
        zynautoconnect.request_audio_connect(True)

    def toggle_midi_in(self, input):
        """ Toggle chain midi input port
        Args:
            input: Capture port
        """

        if input in self.midi_in:
            self.midi_in.remove(input)
        else:
            self.midi_in.append(input)
        self.rebuild_midi_graph()
        zynautoconnect.request_midi_connect(True)

    def get_midi_out(self):
        return self.midi_out

    def toggle_midi_out(self, dest):
        """ Set/unset a MIDI output route
        dest : destination ID. A jack port name/alias (string) or a chain ID (integer)
        """

        if dest not in self.midi_out:
            self.midi_out.append(dest)
        else:
            self.midi_out.remove(dest)

        self.rebuild_midi_graph()
        zynautoconnect.request_midi_connect(True)

    def is_audio(self):
        """Returns True if chain has audio output"""

        return self.zynmixer_proc is not None

    def is_midi(self):
        """Returns True if chain has MIDI input"""

        return self.zmop_index is not None

    def is_midi_only(self):
        """Returns True if chain has MIDI input and no mixer strip (MIDI tools, an empty MIDI
        chain): its mute and solo are the chain's MIDI input dropping notes"""

        return self.zmop_index is not None and self.zmop_index >= 0 and self.zynmixer_proc is None \
            and self.modulation_proc is None

    def is_synth(self):
        """Returns True if chain contains synth processor"""

        return self.zmop_index is not None and len(self.synth_slots) != 0

    def is_generator(self):
        """Returns True if chain is a generator => """

        return self.zynmixer_proc and self.synth_slots and self.synth_slots[0][0].type == "Audio Generator"

    def is_special(self):
        """Returns True if chain is a special chain => """

        return self.zynmixer_proc and self.synth_slots and self.synth_slots[0][0].type == "Special"

    def is_mixbus(self):
        """Returns True if chain is an Aux Mixbus chain"""

        return self.zynmixer_proc and not self.synth_slots and self.zynmixer_proc.eng_code == "MR"

    def is_modulation(self):
        """Returns True if chain is a modulation chain (its strip is a modulation strip, MM)"""

        return self.modulation_proc is not None

    def get_modulators(self):
        """The chain's modulators in display order: a modulation chain's (its processors but the
        strip), an instrument chain's local modulators"""

        return [proc for slot in self.mod_slots for proc in slot if proc is not self.modulation_proc]

    def takes_local_modulators(self):
        """True if the chain may hold modulators of its own, without a strip (docs/modulation.md
        "Local modulators"): an instrument chain (a synth, MIDI or audio processors, an empty MIDI
        or audio chain); not Main, a mixbus or a modulation chain"""

        return self.chain_id != 0 and self.modulation_proc is None and not self.is_mixbus()

    def takes_modulators(self):
        """True if modulators may go into the chain: a modulation chain, or one taking local ones"""

        return self.modulation_proc is not None or self.takes_local_modulators()

    def get_local_modulators(self):
        """An instrument chain's local modulators (no strip: amount 1, never held); [] for a
        modulation chain"""

        return [] if self.modulation_proc is not None else self.get_modulators()

    def is_audio_in(self):
        """Returns True if chain is a pure audio input"""

        return self.zynmixer_proc and not self.synth_slots and self.zynmixer_proc.eng_code == "MI"

    def set_solo(self, value):
        """Sets solo state in zynmixer, if audio chain"""
        try:
            self.zynmixer_proc.controllers_dict["solo"].set_value(value)
        except:
            pass

    def toggle_solo(self):
        """Toggles solo state in zynmixer, if audio chain"""
        try:
            self.zynmixer_proc.controllers_dict["solo"].toggle()
        except:
            pass

    # ---------------------------------------------------------------------------
    # Processor management
    # ---------------------------------------------------------------------------

    def get_slot_count(self, type=None):
        """Get quantity of slots in chain

        type : processor type ['MIDI Tool'|'Audio Effect', etc.] (Default: None=whole chain)
        Returns : Quantity of slots in chain (section)
        """

        if type is None:
            return len(self.midi_slots) + len(self.audio_slots) + len(self.synth_slots) + len(self.mod_slots)
        elif type == "MIDI Tool":
            return len(self.midi_slots)
        elif type == "Audio Effect":
            return len(self.audio_slots)
        elif type == "MIDI Synth":
            return len(self.synth_slots)
        elif type == "Modulator":
            return len(self.mod_slots)
        else:
            return 0

    def get_processor_count(self, type=None, slot=None, eng_code=None):
        """Get quantity of processors in chain (slot)

        type : processor type to filter results (Default: whole chain)
        slot : Index of slot or None for whole chain (Default: whole chain)
        eng_code: Optional engine code to filter by engine type
        Returns : Quantity of processors in (sub)chain or slot
        """

        count = 0
        slots = self.get_slots_by_type(type)
        try:
            if slot >= 0:
                slots = [slots[slot]]
        except:
            pass
        for slot in slots:
            for proc in slot:
                if not eng_code or proc.eng_code == eng_code:
                    count += 1
        return count

    def get_processors(self, type=None, slot=None):
        """Get list of processor objects in chain

        type : processor type to filter result (Default: All processors)
        slot : Index of slot or None for whole chain
        Returns : List of processor objects
        """

        processors = []
        if type is None:
            if slot is None:
                for j in self.midi_slots + self.synth_slots + self.audio_slots + self.mod_slots:
                    processors += j
                return processors
            if slot < len(self.midi_slots):
                return self.midi_slots[slot]
            slot -= len(self.midi_slots)
            if slot < len(self.synth_slots):
                return self.synth_slots[slot]
            slot -= len(self.synth_slots)
            if slot < len(self.audio_slots):
                return self.audio_slots[slot]
            slot -= len(self.audio_slots)
            if slot < len(self.mod_slots):
                return self.mod_slots[slot]
        else:
            slots = self.get_slots_by_type(type)
            if slot is None or slot < 0:
                for j in slots:
                    processors += j
            else:
                if slot < len(slots):
                    processors = slots[slot]
        return processors

    def get_processors_by_id(self):
        procs = self.get_processors()
        procs_by_id = {}
        for proc in procs:
            procs_by_id[proc.id] = proc
        return procs_by_id

    def get_clippy_processor(self):
        try:
            if self.synth_slots[0][0].eng_code == "CL":
                return self.synth_slots[0][0]
        except:
            pass
        return None

    def insert_processor(self, processor, slot=None):
        """Insert a processor in the chain

        processor : processor object to insert
        slot : Position (slot) to insert within subchain (Default: new slot at end of subchain, pre-fader)
        """

        slots = self.get_slots_by_type(processor.type)
        if processor.type == "Modulator" and processor.eng_code == "MM":
            # The modulation strip: always the first slot of mod_slots
            slots.insert(0, [processor])
        elif processor.type == "Modulator" and slot is not None and slots and slots[0][0].eng_code == "MM":
            # A modulator never goes before the strip
            slots.insert(max(1, min(slot, len(slots))), [processor])
        elif len(slots) == 0:
            # Chain is empty so create a new slot for the processor
            slots.append([processor])
        else:
            if slot is None:
                # Add processor to a new slot at end position in subchain
                slots.append([processor])
            elif slot < 0:
                # Insert into new slot at start of chain
                slots.insert(0, [processor])
            elif slot >= len(slots):
                # Invalid slot so append to end of chain
                slots.append([processor])
            else:
                # Insert processor in the specified position (slot)
                slots.insert(slot, [processor])
                # If mixer slot, insert before
                #try:
                #    if slots[slot][0].eng_code in ("MI", "MR"):
                #        slots.insert(slot, [])
                #except:
                #    pass
                # Add parallel processor to existing slot
                #slots[slot].append(processor)

        processor.set_chain(self)
        if processor.engine:
            processor.engine.add_processor(processor)
        processor.set_midi_chan(self.midi_chan)

        if self.current_processor is None:
            self.current_processor = processor

        self.set_zmop_options()

    def replace_processor(self, old_processor, new_processor):
        """Replace a processor within a chain

        old_processor : processor object to replace
        new_processor : processor object to add to chain
        Returns : True if processor was replaced
        """

        slots = self.get_slots_by_type(old_processor.type)
        for i, slot in enumerate(slots):
            for j, processor in enumerate(slot):
                if processor == old_processor:
                    self.slots[i][j] = new_processor
                    self.remove_processor(old_processor)
                    new_processor.set_midi_chan(self.midi_chan)
                    # TODO: Should we rebuild graph?
                    zynautoconnect.request_audio_connect(True)
                    zynautoconnect.request_midi_connect(True)
                    if self.current_processor == old_processor:
                        self.current_processor = new_processor
                    return True
        return False

    def remove_processor(self, processor):
        """Remove a processor from chain

        processor : processor object to remove
        Returns : True on success
        """

        if self.chain_id == 0 and processor.eng_code == "MR":
            return False

        slot = self.get_slot(processor)
        if slot is None:
            logging.error("processor is not in chain!")
            return False

        logging.debug("Removing processor {}".format(processor.get_jackname()))

        slots = self.get_slots_by_type(processor.type)
        slots[slot].remove(processor)
        if len(slots[slot]) == 0:
            slots.pop(slot)

        processor.set_chain(None)
        if processor.engine:
            processor.engine.remove_processor(processor)

        if processor.type == "MIDI Synth":
            # The removed synth's engine channel goes with it
            self.apply_zmop_midi_chan()
        self.set_zmop_options()
        self.rebuild_graph()
        self.purge_zctrls()

        if processor == self.current_processor:
            if processor.type == "Modulator" and self.modulation_proc is None:
                # a local modulator: back to the instrument (its synth, else the first processor)
                procs = self.get_processors()
                self.current_processor = self.synth_slots[0][0] if self.synth_slots else \
                    (procs[0] if procs else None)
            elif slots and slots[0][0].eng_code == "MM" and len(slots) > 1:
                self.current_processor = slots[1][0]
            elif slots:
                self.current_processor = slots[0][0]
            elif self.synth_slots:
                self.current_processor = self.synth_slots[0][0]
            elif self.audio_slots:
                self.current_processor = self.audio_slots[0][0]
            elif self.midi_slots:
                self.current_processor = self.midi_slots[0][0]
            elif self.mod_slots:
                self.current_processor = self.mod_slots[0][0]
            else:
                self.current_processor = None
        return True

    def remove_all_processors(self):
        """Remove all processors from chain

        stop_engines : True to stop the processors' worker engines
        """

        self.clean_zctrls()
        for processor in self.get_processors():
            self.remove_processor(processor)

    def nudge_processor(self, processor, up):
        try:
            slots = self.get_slots_by_type(processor.type)
            cur_slot = self.get_slot(processor)
            parallel = len(slots[cur_slot]) > 1
            is_mixer_strip = processor.eng_code in ("MI", "MR")
            if processor.type == "Modulator":
                # A modulation chain: the strip stays first, modulators move between themselves
                if processor.eng_code == "MM":
                    return False
                first = 1 if slots and slots[0][0].eng_code == "MM" else 0
                target = cur_slot - 1 if up else cur_slot + 1
                if not first <= target < len(slots):
                    return False
                slots[cur_slot], slots[target] = slots[target], slots[cur_slot]
                self.rebuild_graph()
                return True

            if up:
                if not parallel and cur_slot == 0:
                    return False
                if is_mixer_strip:
                    slots.pop(cur_slot)
                    slots.insert(cur_slot - 1, [processor])
                elif parallel:
                    slots[cur_slot].remove(processor)
                    if slots[cur_slot][0].eng_code in ("MI", "MR"):
                        slots.insert(cur_slot - 1, [processor])
                    else:
                        slots.insert(cur_slot, [processor])
                elif cur_slot > 0:
                    slots.pop(cur_slot)
                    if slots[cur_slot - 1][0].eng_code in ("MI", "MR"):
                        slots.insert(cur_slot - 1, [processor])
                    else:
                        slots[cur_slot - 1].append(processor)
                else:
                    return False
            else:
                if not parallel and cur_slot + 1 >= len(slots):
                    return False
                if is_mixer_strip:
                    slots.pop(cur_slot)
                    slots.insert(cur_slot + 1, [processor])
                elif parallel:
                    slots[cur_slot].remove(processor)
                    slots.insert(cur_slot + 1, [processor])
                else:
                    slots.pop(cur_slot)
                    if slots[cur_slot][0].eng_code in ("MI", "MR"):
                        slots.insert(cur_slot + 1, [processor])
                    else:
                        slots[cur_slot].append(processor)

            self.rebuild_graph()
        except:
            logging.error("Failed to move processor")
        return True

    def swap_processors(self, processor1, processor2):
        """Swap two processors in chain

        processor1 : First processor object to swap
        processor2 : Second processor object to swap
        Returns : True on success
        """

        if processor1.type != processor2.type or processor1.type:
            logging.error(
                "Can only swap MIDI or AudioFX processors of same type")
            return False
        slot1 = slot2 = None
        par1 = par2 = None
        slots = self.get_slots_by_type(processor1.type)
        for s, slot in enumerate(slots):
            for u, processor in enumerate(slot):
                if processor1 == processor:
                    slot1 = s
                    par1 = u
                if processor2 == processor:
                    slot2 = s
                    par2 = u

        if par1 is None or par2 is None or slot1 is None or slot2 is None:
            logging.error("processor not found")
            return False
        slots[slot1][par1] = processor2
        slots[slot2][par2] = processor1
        self.rebuild_graph()
        return True

    def get_slot(self, processor):
        """Returns the slot index which contains processor or None if processor is not in chain"""

        slots = self.get_slots_by_type(processor.type)
        for i, slot in enumerate(slots):
            for u in slot:
                if processor == u:
                    return i
        return None

    def set_current_processor(self, processor):
        if processor in self.get_processors():
            self.current_processor = processor

    # ------------------------------------------------------------------------
    # Chain zctrls Management
    # ------------------------------------------------------------------------

    # The chain controllers are pages of 4 slots (zynthian_zctrl_pages.ZctrlPages): references
    # (processor id, symbol), gaps allowed, named pages. zctrls is their flat view: slot n % 4
    # of page n // 4 (None: an empty slot), as the controller drivers' knob n.

    @property
    def zctrls(self):
        """The chain controllers: the flat slots of the chain's pages (a tuple, None for gaps)"""
        return self.zctrl_pages.flat()

    @zctrls.setter
    def zctrls(self, zctrls):
        """Set the chain controllers from a list of zctrls (pages of 4, in order)"""
        self.zctrl_pages.from_dense([(z.processor.id, z.symbol) for z in zctrls or [] if z is not None])

    def clean_zctrls(self):
        self.zctrl_pages.clear()

    def purge_zctrls(self):
        """Clear the slots of processors that aren't in the chain any more"""
        self.zctrl_pages.purge()

    def toggle_zctrl(self, zctrl):
        """Add a controller to the first free slot (a new page when all are full), or remove it
        from all pages (an empty default-named last page goes)"""
        self.zctrl_pages.toggle(zctrl)

    def set_zctrls_state(self, state):
        """The chain controllers from upstream's state (a list of (processor id, symbol)): pages
        of 4, in order"""
        self.zctrl_pages.from_dense(state)

    def get_zctrls_state(self):
        """The chain controllers as upstream's state: the filled slots, in order"""
        return self.zctrl_pages.dense_refs()

    # ------------------------------------------------------------------------
    # State Management
    # ------------------------------------------------------------------------

    def get_state(self):
        """List of slot states

        Each list entry is a list of processor states
        """

        slots_states = []
        # (a modulation chain: the strip, MM, first, so it is restored before its modulators)
        for slot in self.midi_slots + self.synth_slots + self.audio_slots + self.mod_slots:
            slot_state = {}
            for processor in slot:
                slot_state[processor.id] = processor.eng_code
            if slot_state:
                slots_states.append(slot_state)

        # Get ZMOP CC route state
        cc_route_ct = (ctypes.c_uint8 * 128)()
        if self.zmop_index is not None and self.zmop_index >= 0:
            lib_zyncore.zmop_get_cc_route(self.zmop_index, cc_route_ct)
        cc_route = []
        for cc, ccr in enumerate(cc_route_ct):
            if ccr:
                cc_route.append(cc)

        state = {
            "title": self.title,
            "midi_chan": self.midi_chan,
            "midi_thru": self.midi_thru,
            "audio_thru": self.audio_thru,
            "zmop_index": self.zmop_index,
            "cc_route": cc_route,
            "slots": slots_states,
            "zctrls": self.get_zctrls_state()  # The chain controllers as upstream's list
        }
        # An instrument chain's local modulators (docs/modulation.md "Local modulators"): their
        # processor ids, so they come back as modulators (an LV2 modulator's engine type is its
        # plugin class); only when there are any
        local = self.get_local_modulators()
        if local:
            state["modulators"] = [proc.id for proc in local]
        # Per-note modulation (only when on)
        per_note = self.get_per_note_state()
        if per_note is not None:
            state["per_note"] = per_note
        # A muted / soloed MIDI-only chain (only when set: the format is unchanged otherwise)
        if self.midi_mute:
            state["midi_mute"] = True
        if self.midi_solo:
            state["midi_solo"] = True
        # The chain controllers' pages (positions, names): read instead of "zctrls"
        if self.zctrl_pages.pages:
            state["zctrl_pages"] = self.zctrl_pages.get_state()
            state["zctrl_pages_current"] = self.zctrl_pages.current
        # The ease-mpe view (only when used)
        if self.ease:
            state["ease"] = dict(self.ease)

        return state
