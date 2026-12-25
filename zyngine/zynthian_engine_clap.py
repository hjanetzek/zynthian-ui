# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_clap)
#
# zynthian_engine implementation for CLAP plugins, hosted by clapjack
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

"""The CLAP engine (docs/clap-engine.md): a clapjack per processor, as the jalv engine runs a
jalv per LV2 plugin. clapjack is zynthian's jalv with CLAP hosting and speaks jalv's line protocol
(clapjack's CLAPJACK.md, "The protocol, where it differs from LV2"), so the process handling, the
controller commands and echoes, timed automation, the bypass, the plugin state in snapshots and
the preset commands are zynthian_engine_jalv_base's. What differs:

- the plugin list: zynthian_clap (clapjack --scan, cached), engine codes "CP/<clap id>";
- the controllers: the plugin's parameters from clapjack --describe (cached), their CLAP id as
  symbol, the pages by the parameters' module paths; the plugin's rescans ("#PAR> changed")
  update them;
- the presets: listed by the running clapjack ("presets": the plugin's own clap-preset: URIs, then
  the host-side presets, file:// URIs, then "#PRS> end N"), banks by the presets' folders and
  preset.txt;
- the state: "save state" writes plugin.id and state.clap;
- note ends ("#NOTE> end ID KEY CHAN plugin|timeout", "#NOTE> lost N"): posted to the chain's MPE expander
  (set_note_end_target, by the modulation manager), which frees its voices by them (docs/clap-engine.md "Note
  ends");
- the note ring (N3, docs/clap-engine.md "The note ring"): that expander's notes, per-note expression and
  per-note parameter modulation by note id, in a shared-memory zynring zynmod writes and clapjack reads
  (a memfd: "notes attach /proc/PID/fd/N" at run time, --notes-fd at a (re)start).
"""

import os
import re
import json
import shutil
import logging
import subprocess
from time import sleep
from threading import Event, Timer
from urllib.parse import unquote

from zyngine import zynthian_lv2
from zyngine import zynthian_clap
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_jalv import zynthian_engine_jalv_base, zynthian_engine_jalv, set_plugin_qt_platform
from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_signal_manager import zynsigman


class zynthian_engine_clap(zynthian_engine_jalv_base):

    automation_programs = ("clapjack",)
    STATE_FILE = "state.clap"
    # The bank of host-side presets saved without one
    USER_BANK = "User"
    # Seconds to wait for the end of the "presets" answer ("#PRS> end N")
    PRESETS_TIMEOUT = 10
    # The note ring (N3): clapjack detaches this long after its expander went (zynmod ends the expander's notes in the
    # ring at the table swap: clapjack reads them first)
    NOTE_RING_DETACH_DELAY = 0.5
    _note_ring_option = None    # clapjack has the note ring (its --help names --notes-fd): probed once

    # ----------------------------------------------------------------------------
    # Initialization
    # ----------------------------------------------------------------------------

    def __init__(self, eng_code, state_manager, dryrun=False, jackname=None):
        zynthian_engine.__init__(self, state_manager)
        self.init_host_state()

        if state_manager:
            self.eng_info = self.chain_manager.engine_info[eng_code]
        else:
            self.eng_info = zynthian_lv2.get_engines()[eng_code]

        clap = self.eng_info.get("CLAP") or {}
        self.clap_id = clap.get("id")
        self.clap_path = clap.get("path")
        if not self.clap_id or not self.clap_path:
            raise RuntimeError(f"Engine '{eng_code}' isn't a CLAP plugin")

        self.type = self.eng_info["TYPE"]
        self.name = "CLAP/" + self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_name = self.eng_info["NAME"]
        self.plugin_url = zynthian_clap.plugin_ref(clap)    # PATH#ID, what clapjack runs

        self.bypass_zctrl = None
        # The plugin's own window (Processor options > Plugin GUI): offered where --describe's "gui" has
        # an X11 window (zynthian_clap.notes_x11_gui), until clapjack can't show it ("Plugin has no window here")
        self.native_gui = False
        self.preset_info = {}
        self.presets_listing = None     # the #PRS> lines of a "presets" answer, while it comes
        self.presets_done = Event()
        self.presets_done.set()
        self.params_changed = False     # the plugin changed its parameter list ("#PAR> changed all")
        self.params_rescan = None       # while a rescan's #PAR> lines come: "all", "info" or "text"
        self.params_lines = []          # their parameters
        self.clap_monitors = {}         # the read-only parameters (#MON>): their names by symbol
        self.has_lv2_state = True       # a CLAP plugin without the state extension saves nothing
        # Note ends (clapjack's "#NOTE>" lines): the expander they go to ((renderer, slot), None), whether the
        # plugin sent one (NOTE_END: then the expander frees voices by them, not after its release time), the counts
        self.note_end_target = None
        self.reports_note_ends = False
        self.note_end_counts = {"plugin": 0, "timeout": 0, "lost": 0, "dropped": 0, "bad": 0}
        self.clap_notes = None          # the plugin's notes entry (zynthian_clap.get_notes: --describe's "notes")
        # The note ring (N3): {"fd", "attached", "renderer", "slot"} while the expander writes one clapjack reads
        # (attached: its "#NOTE> ring attached"; fd: the memfd, open until clapjack has it), None; the memfd a
        # (re)start passes (--notes-fd) until it started
        self.note_ring = None
        self.note_ring_stats = {}
        self.automation_stats = {}
        self._notes_starting = None

        if not dryrun:
            self.jackname = jackname or self.chain_manager.get_next_jackname(self.plugin_name)
            logging.debug(f"CREATING CLAP ENGINE => {self.jackname}")

            self.command = [zynthian_clap.PROGRAM, "-n", self.jackname, self.plugin_url]
            self.command_prompt = ">"
            # clapjack saves the host-side presets in PWD/PLUGIN.presets.clap (as jalv its LV2
            # presets in PWD/PLUGIN.presets.lv2). Not jalv's directory: it is in LV2_PATH, and lilv
            # takes each directory there for a bundle (errors for a .presets.clap)
            self.command_cwd = self.presets_dir()
            os.makedirs(self.command_cwd, exist_ok=True)

            # The MIDI controllers of a synth, as jalv's default
            self._ctrls = []
            self._ctrl_screens = []
            if self.type == "MIDI Synth":
                info = zynthian_engine_jalv.plugin_ctrl_info
                names = info["ctrl_screens"]["_default_synth"]
                self._ctrl_screens = [["MIDI Controllers", list(names)]]
                self._ctrls = [[name] + info["ctrls"][name] for name in names]
                self.add_engine_midi_chan_ctrl()

            self.lv2_monitors_dict = {}
            self.lv2_zctrl_dict = self.get_lv2_controllers_dict()
            self.dyn_range_find()
            self.generate_ctrl_screens(self.lv2_zctrl_dict)
            self.midi_ctrl_screens_last()
            # Who reads MPE (--describe's note input: "host", "plugin", None): the MPE flag
            # (zynthian_lv2.is_mpe_engine), also of the engine list entry (eng_info)
            self.clap_notes = zynthian_clap.get_notes(self.nickname, self.plugin_url, self.clap_path)
            clap["mpe"] = zynthian_clap.notes_mpe(self.clap_notes)
            self.setup_native_gui()

            self.dyn_range_command()
            self.start()
            if not self.proc:
                raise RuntimeError(f"Can't start clapjack for plugin '{self.plugin_name}'")
            self.load_preset_info()

        self.reset()

    @staticmethod
    def presets_dir():
        """The host-side presets' directory (clapjack's working directory)"""
        return zynthian_engine.my_data_dir + "/presets/clap"

    def get_pref_key(self):
        """Engine preferences are per plugin, whatever the instance"""
        return self.nickname

    def state_plugin_id(self):
        """A snapshot's plugin state is the CLAP plugin's (its id), wherever its library is"""
        return self.clap_id

    # ---------------------------------------------------------------------------
    # Subprocess output
    # ---------------------------------------------------------------------------

    def proc_poll_parse_line(self, line):
        if line.startswith("#PAR>"):
            self.proc_parse_params(line[6:].strip())
            return
        if line.startswith("#NOTE>"):
            self.proc_parse_note(line[6:].strip())
            return
        if line.startswith("#AUT> stats"):
            # ("automation stats": applied, late, dropped, invalid (a MOD to a parameter that takes none), cycles)
            self.automation_stats = dict(kv.split("=", 1) for kv in line[11:].split() if "=" in kv)
            return
        super().proc_poll_parse_line(line)

    # ---------------------------------------------------------------------------
    # The plugin's own window (CLAPJACK.md "Windows"; docs/clap-engine.md "Plugin GUI")
    # ---------------------------------------------------------------------------

    # clapjack's reason for a plugin without a GUI (the base's proc_parse_no_window): not offered then
    # (--describe's "gui"), so a plugin that said it has one and then hasn't (its editor failed)
    NO_WINDOW_PLUGIN = ("Plugin has no window here",)

    def setup_native_gui(self):
        """Whether the plugin has an editor clapjack can show (--describe's "gui", in the notes entry), and
        clapjack's environment for it"""
        self.native_gui = zynthian_clap.notes_x11_gui(self.clap_notes)
        if self.native_gui_on_demand():
            # Plugin windows on "ui show" (clapjack's X11 host window, XWayland under Wayland): as
            # jalv --x11-ui's, Qt plugins on xcb, DPF's scaled by the session's ZYNTHIAN_NATIVE_GUI_SCALE
            set_plugin_qt_platform(self.command_env, "xcb")
            gui_scale = os.environ.get("ZYNTHIAN_NATIVE_GUI_SCALE")
            if gui_scale:
                self.command_env["DPF_SCALE_FACTOR"] = gui_scale
        else:
            # Qt plugins create their own QApplication (as in jalv)
            set_plugin_qt_platform(self.command_env, "offscreen")

    def native_gui_on_demand(self):
        return self.native_gui_session() and self.native_gui

    # ---------------------------------------------------------------------------
    # Note ends (CLAPJACK.md "Note ends", "Choke"; docs/clap-engine.md "Note ends")
    # ---------------------------------------------------------------------------

    @staticmethod
    def parse_note_line(text):
        """A #NOTE> line's text: ("end", id, key, chan, "plugin" | "timeout") (id -1: a plugin given MIDI), ("lost",
        n), None if it isn't one"""
        parts = text.split()
        try:
            if len(parts) == 5 and parts[0] == "end" and parts[4] in ("plugin", "timeout"):
                nid, key, chan = int(parts[1]), int(parts[2]), int(parts[3])
                if 0 <= key <= 127 and 0 <= chan <= 15 and nid >= -1:
                    return ("end", nid, key, chan, parts[4])
            elif len(parts) == 2 and parts[0] == "lost":
                n = int(parts[1])
                if n >= 0:
                    return ("lost", n)
        except ValueError:
            pass
        return None

    def proc_parse_note(self, text):
        """A #NOTE> line (the output thread): a voice's end goes to the chain's expander (its member channel and
        key), the first "plugin" end makes the expander free voices by the plugin's ends; lost ends are logged and
        end the expander's releasing voices"""
        if text.startswith("ring "):
            self.proc_parse_ring(text)
            return
        note = self.parse_note_line(text)
        if note is None:
            self.note_end_counts["bad"] += 1
            logging.warning(f"clapjack {self.jackname}: unknown note line => #NOTE> {text}")
            return
        target = self.note_end_target
        if note[0] == "lost":
            self.note_end_counts["lost"] += note[1]
            logging.warning(f"clapjack {self.jackname}: {note[1]} note ends lost (clapjack's queue was full)"
                            f" => the expander's releasing voices end")
            kind, chan, key = "lost", 0, 0
        else:
            kind, key, chan = note[4], note[2], note[3]
            self.note_end_counts[kind] += 1
            if kind == "plugin" and not self.reports_note_ends:
                self.reports_note_ends = True
                logging.info(f"clapjack {self.jackname}: the plugin reports its note ends => the expander frees"
                             " voices by them")
                if target is not None:
                    target[0].set_expander_param(target[1], "note_ends", 1)
        if target is not None and not target[0].expander_note_end(target[1], chan, key, kind):
            self.note_end_counts["dropped"] += 1

    def set_note_end_target(self, renderer, slot):
        """The expander (a zynmod Renderer and its expander slot) this plugin's note ends go to; None: none (no
        per-note modulation). Called by the modulation manager. It also writes this plugin's note ring (the CLAP
        output mode: note_ring_attach)"""
        old = self.note_end_target
        self.note_end_target = (renderer, int(slot)) if renderer is not None and slot >= 0 else None
        if self.note_end_target is not None and self.reports_note_ends:
            renderer.set_expander_param(int(slot), "note_ends", 1)
        new = self.note_end_target
        if old is not None and (new is None or new[0] is not old[0] or new[1] != old[1]):
            self.note_ring_detach()
        if new is not None and (old is None or new[0] is not old[0] or new[1] != old[1]):
            self.note_ring_attach()

    # ---------------------------------------------------------------------------
    # The note ring (N3: CLAPJACK.md "The note ring"; docs/clap-engine.md "The note ring")
    # ---------------------------------------------------------------------------

    @classmethod
    def clapjack_has_note_ring(cls):
        """clapjack reads a note ring (--notes-fd, "notes attach"): its --help says so (probed once)"""
        if cls._note_ring_option is None:
            try:
                res = subprocess.run([zynthian_clap.PROGRAM, "--help"], capture_output=True, text=True, timeout=10)
                cls._note_ring_option = "--notes-fd" in (res.stdout + res.stderr)
            except Exception as e:
                logging.warning(f"Can't ask {zynthian_clap.PROGRAM} for its options => {e}")
                cls._note_ring_option = False
        return cls._note_ring_option

    def note_ring_wanted(self):
        """The expander plays this plugin through a note ring: its note input takes CLAP notes (by id, with
        expression and per-note parameter modulation) and clapjack has the note ring"""
        entry = self.clap_notes if isinstance(self.clap_notes, dict) else {}
        notes = entry.get("notes") if isinstance(entry.get("notes"), dict) else {}
        return "clap" in (notes.get("supported") or []) and self.clapjack_has_note_ring()

    def note_ring_attach(self):
        """The note end target's expander gets a new note ring (zynmod makes it: a memfd, mapped there), clapjack
        attaches it through /proc ("notes attach /proc/PID/fd/N"); the fd stays open until clapjack has it (or
        failed)"""
        target = self.note_end_target
        if target is None or not getattr(self, "proc", None) or not self.note_ring_wanted():
            return
        renderer, slot = target
        if not hasattr(renderer, "set_expander_note_ring"):
            return
        fd = renderer.note_ring_create()
        if fd < 0:
            logging.warning(f"clapjack {self.jackname}: can't make a note ring ({fd}) => per-note expression as MPE")
            return
        if renderer.set_expander_note_ring(slot, fd) != 0:
            os.close(fd)
            logging.warning(f"clapjack {self.jackname}: the expander can't write a note ring => MPE")
            return
        self.note_ring = {"fd": fd, "attached": False, "renderer": renderer, "slot": slot}
        self.proc_cmd(f"notes attach /proc/{os.getpid()}/fd/{fd}")

    def note_ring_detach(self):
        """No more expander: clapjack gives its cursor back, NOTE_RING_DETACH_DELAY later (the expander's last note
        offs in the ring first), unless a new ring came meanwhile (its attach replaced this one)"""
        ring = getattr(self, "note_ring", None)
        self.note_ring = None
        if ring is None:
            return
        self._note_ring_close(ring)

        def detach():
            if self.note_ring is None and getattr(self, "proc", None):
                self.proc_cmd("notes detach")
        timer = Timer(self.NOTE_RING_DETACH_DELAY, detach)
        timer.daemon = True
        timer.start()

    @staticmethod
    def _note_ring_close(ring):
        """The ring's memfd closed (clapjack has its own, or refused it; the expander keeps its mapping); once: the
        pop is atomic, the parser thread and a detach may both come"""
        fd = ring.pop("fd", None) if ring else None
        if fd is not None:
            os.close(fd)

    def proc_parse_ring(self, text):
        """clapjack's "#NOTE> ring ..." lines: attached N (the fd goes: clapjack has it open), error WHY (the
        expander plays MPE: its ring has no reader), detached, stats ..."""
        ring = getattr(self, "note_ring", None)
        if text.startswith("ring attached"):
            if ring is not None:
                ring["attached"] = True
                self._note_ring_close(ring)
            logging.info(f"clapjack {self.jackname}: note ring attached ({text[14:].strip()} records)")
        elif text.startswith("ring error"):
            self._note_ring_close(ring)
            logging.warning(f"clapjack {self.jackname}: note ring refused ({text[11:].strip()}) => the expander plays"
                            " MPE")
        elif text.startswith("ring stats"):
            self.note_ring_stats = dict(kv.split("=", 1) for kv in text[11:].split() if "=" in kv)
        else:
            logging.debug(f"clapjack {self.jackname}: #NOTE> {text}")

    def timed_automation_prepare(self):
        """Before clapjack (re)starts: also a note ring (a memfd, --notes-fd) when an expander plays it"""
        fds = super().timed_automation_prepare()
        # (an attach the old clapjack didn't answer: its memfd goes)
        self._note_ring_close(getattr(self, "note_ring", None))
        if "--notes-fd" in self.command:
            i = self.command.index("--notes-fd")
            del self.command[i:i + 2]
        self._notes_starting = None
        target = self.note_end_target
        if target is None or not self.note_ring_wanted() or not hasattr(target[0], "note_ring_create"):
            return fds
        fd = target[0].note_ring_create()
        if fd < 0:
            return fds
        self.command[-1:-1] = ["--notes-fd", str(fd)]
        self._notes_starting = fd
        return tuple(fds) + (fd,)

    def timed_automation_started(self, output):
        # (before the base's: it asks for the controls' indices, whose answer's values are ignored for a moment)
        self.initial_values(output)
        super().timed_automation_started(output)
        fd = self._notes_starting
        self._notes_starting = None
        if "--notes-fd" in self.command:
            i = self.command.index("--notes-fd")
            del self.command[i:i + 2]
        if fd is None:
            return
        target = self.note_end_target
        try:
            attached = output is not None and re.search(r"^#NOTE> ring attached", output, re.MULTILINE)
            if target is not None and attached and target[0].set_expander_note_ring(target[1], fd) == 0:
                self.note_ring = {"fd": None, "attached": True, "renderer": target[0], "slot": target[1]}
                logging.info(f"clapjack {self.jackname}: note ring attached at the start")
        finally:
            os.close(fd)

    def initial_values(self, output):
        """clapjack's #CTR> lines before its prompt: the parameters' values in the plugin become the controllers'. At
        the first start (no state loaded yet) they are the plugin's own initial values: also the controllers'
        defaults, which a processor's reset sends (--describe's defaults may differ: Surge XT reports 0 for each, its
        Global Volume and oscillator volumes among them, so a reset silenced it)"""
        first = not getattr(self, "_initial_values_taken", False)
        for line in (output or "").splitlines():
            if not line.startswith("#CTR> "):
                continue
            self.proc_parse_ctrl_value(line[6:].strip())
            if first:
                zctrl = self.lv2_zctrl_dict.get(line[6:].split("=", 1)[0].split("#", 1)[-1].strip())
                if zctrl is not None and not zctrl.is_trigger:
                    zctrl.value_default = zctrl.value
        if output is not None:
            self._initial_values_taken = True

    def chokes_voices(self):
        """True if a steal may choke the voice: all sound off (CC 120) on its member channel becomes a NOTE_CHOKE of
        that voice only when the plugin's note port takes CLAP notes alone (a port also taking MIDI gets the CC
        itself, which may cut all its voices)"""
        entry = self.clap_notes if isinstance(self.clap_notes, dict) else {}
        notes = entry.get("notes") if isinstance(entry.get("notes"), dict) else {}
        return list(notes.get("supported") or []) == ["clap"]

    @staticmethod
    def end_count(text):
        """N of an end line's text ("end N"), None if it isn't one"""
        parts = text.split()
        if len(parts) == 2 and parts[0] == "end" and parts[1].isdigit():
            return int(parts[1])
        return None

    def proc_parse_params(self, text):
        """A #PAR> line (CLAPJACK.md "For a host"): a rescan's "changed all" (the list: "params"
        gives the new one), "changed info" / "changed text" (the changed parameters' lines follow),
        a parameter's JSON line, "end N" (the end of the lines)"""
        if text.startswith("{"):
            if self.params_rescan is None:
                return
            try:
                self.params_lines.append(json.loads(text))
            except ValueError:
                logging.warning(f"clapjack {self.jackname}: not a parameter line => {text}")
            return
        count = self.end_count(text)
        if count is not None:
            kind, params = self.params_rescan, self.params_lines
            self.params_rescan, self.params_lines = None, []
            if count != len(params):
                logging.warning(f"clapjack {self.jackname}: {len(params)} parameter lines, the end says {count}")
            if kind == "all":
                self.params_list_changed(params)
            elif kind:
                self.params_info_changed(kind, params)
            return
        kind = text[8:].strip() if text.startswith("changed ") else None
        if kind == "all":
            self.params_rescan, self.params_lines = "all", []
            self.proc_cmd("params")
        elif kind in ("info", "text"):
            self.params_rescan, self.params_lines = kind, []
        else:
            logging.warning(f"clapjack {self.jackname}: unknown parameter line => #PAR> {text}")

    def params_list_changed(self, params):
        """The plugin changed its parameter list ("#PAR> changed all", then "params"): the cache
        gets the new one. The controllers stay the loaded ones, as clapjack's controls do until it
        runs again"""
        logging.warning(f"clapjack {self.jackname}: the plugin changed its parameter list ({len(params)}"
                        " parameters) => the controllers change at its next start")
        self.params_changed = True
        zynthian_clap.save_params(self.nickname, params)

    def params_info_changed(self, kind, params):
        """The plugin changed some parameters' description ("info") or value labels ("text"):
        those controllers and their cache entries updated, the pages made anew"""
        logging.info(f"clapjack {self.jackname}: {len(params)} parameters changed their {kind}")
        if not params:
            return
        zynthian_clap.update_params(self.nickname, params)
        for param in params:
            try:
                symbol = str(param["id"])
                if symbol in self.clap_monitors:
                    self.clap_monitors[symbol] = param.get("name")
                    continue
                zctrl = self.lv2_zctrl_dict.get(symbol)
                if zctrl is None or param.get("readonly"):
                    # (a monitor that became a controller or the reverse: at the next start)
                    continue
                self.update_param_zctrl(zctrl, param)
            except Exception as e:
                logging.error(f"CLAP plugin '{self.plugin_name}': bad parameter {param} => {e}")
        self.regenerate_ctrl_screens()
        for processor in list(self.processors):
            try:
                processor.init_ctrl_screens(force_refresh=True)
            except Exception as e:
                logging.error(f"Can't refresh the controller pages of {processor} => {e}")

    def regenerate_ctrl_screens(self):
        """The plugin's pages made anew from its controllers (the MIDI Controllers pages kept, last)"""
        midi = [s for s in self._ctrl_screens or [] if s[0].startswith("MIDI Controllers")]
        self._ctrl_screens = []
        self.generate_ctrl_screens(self.lv2_zctrl_dict)
        self._ctrl_screens += midi

    def proc_parse_preset(self, line):
        """A #PRS> line: one of a "presets" answer (until "end N"), else the reply of "save preset"
        (the preset list is made anew by save_preset, not here: this is the output thread, which
        the "presets" answer needs)"""
        listing = self.presets_listing is not None and not self.presets_done.is_set()
        count = self.end_count(line)
        if count is not None:
            if listing:
                if count != len(self.presets_listing):
                    logging.warning(f"clapjack {self.jackname}: {len(self.presets_listing)} preset lines,"
                                    f" the end says {count}")
                self.presets_done.set()
            return
        if listing:
            self.presets_listing.append(line)
            return
        parts = line.split(" ", maxsplit=1)
        if len(parts) == 2 and parts[1][:1] == "(" and parts[1][-1:] == ")":
            self.save_preset_uri = parts[0]
        else:
            logging.warning(f"Wrong preset format when parsing clapjack output => {line}")

    # ----------------------------------------------------------------------------
    # Controllers
    # ----------------------------------------------------------------------------

    def get_lv2_control_outputs(self):
        # (no <sym>_val / _min / _max outputs: dynamic ranges are an LV2 convention)
        return []

    def get_modulation_ports(self):
        # (no CV ports; read-only parameters aren't modulation sources yet)
        return {'cv_in': [], 'cv_out': [], 'ctl_out': []}

    @staticmethod
    def param_labels(param):
        """The labels of a stepped parameter's values, None if they only print the values (DPF's
        "0.000000")"""
        labels = param.get("labels") or []
        if len(labels) < 2:
            return None
        for item in labels:
            try:
                if abs(float(item["label"]) - float(item["value"])) > 1e-6:
                    break
            except (ValueError, TypeError, KeyError):
                break
        else:
            return None
        return labels

    @staticmethod
    def param_group(param):
        """A parameter's page group: its CLAP module path ("/A Filters/" => "A Filters"), None at the top"""
        module = (param.get("module") or "").strip("/")
        return module or None

    def param_options(self, param):
        """The zynthian controller options of a CLAP parameter (clapjack --describe's line)"""
        symbol = str(param["id"])
        vmin, vmax = float(param["min"]), float(param["max"])
        vdef = float(param["default"])
        if not vmin <= vdef <= vmax:
            vdef = vmin
        group = self.param_group(param)
        options = {
            'name': param.get("name") or symbol,
            'group_symbol': group,
            'group_name': group,
            'is_trigger': False,
            'is_logarithmic': False,
            'is_path': False,
            'path_file_types': None,
            'not_on_gui': bool(param.get("hidden")),
            'display_priority': 0,
        }
        if param.get("bypass"):
            options.update({'is_bypass': True, 'bypass_value': int(vmax)})
        labels = self.param_labels(param) if param.get("stepped") else None
        if param.get("toggle"):
            val = 'on' if vdef else 'off'
            options.update({'value': val, 'value_default': val, 'labels': ['off', 'on'],
                            'ticks': [int(vmin), int(vmax)], 'value_min': int(vmin), 'value_max': int(vmax),
                            'is_toggle': True, 'is_integer': True})
        elif labels:
            ticks = [item["value"] for item in labels]
            options.update({'value': vdef, 'value_default': vdef, 'labels': [item["label"] for item in labels],
                            'ticks': ticks, 'value_min': ticks[0], 'value_max': ticks[-1],
                            'is_toggle': False, 'is_integer': True})
        elif param.get("stepped"):
            options.update({'value': int(vdef), 'value_default': int(vdef), 'value_min': int(vmin),
                            'value_max': int(vmax), 'is_toggle': False, 'is_integer': True})
        else:
            options.update({'value': vdef, 'value_default': vdef, 'value_min': vmin, 'value_max': vmax,
                            'is_toggle': False, 'is_integer': False})
        return options

    def param_zctrl(self, param):
        """The zynthian controller of a CLAP parameter (clapjack --describe's line)"""
        zctrl = zynthian_controller(self, str(param["id"]), self.param_options(param))
        zctrl.not_automatic = not param.get("automatable", True)
        zctrl.clap_param = param
        return zctrl

    def update_param_zctrl(self, zctrl, param):
        """A controller updated from its parameter's new description (a rescan), its value kept"""
        options = self.param_options(param)
        options['value'] = zctrl.value
        options['short_name'] = options['name']
        # (the bypass stays the one chosen at the start)
        options.pop('is_bypass', None)
        options.pop('bypass_value', None)
        zctrl.set_options(options)
        # (set_options keeps a group for None)
        zctrl.group_symbol = options['group_symbol']
        zctrl.group_name = options['group_name']
        zctrl.not_automatic = not param.get("automatable", True)
        zctrl.clap_param = param

    def get_lv2_controllers_dict(self):
        """The plugin's parameters (clapjack --describe, cached) as controllers, by symbol (the CLAP
        id); read-only ones are monitors (clap_monitors)"""
        logging.info(f"Getting the parameters of CLAP plugin '{self.plugin_name}' ...")
        zctrls = {}
        self.bypass_zctrl = None
        self.clap_monitors = {}
        params = zynthian_clap.get_params(self.nickname, self.plugin_url, self.clap_path)
        if params is None:
            logging.error(f"Can't describe CLAP plugin '{self.plugin_name}' => no controllers")
            params = []
        for param in params:
            try:
                if param.get("readonly"):
                    self.clap_monitors[str(param["id"])] = param.get("name")
                    continue
                zctrl = self.param_zctrl(param)
                zctrls[zctrl.symbol] = zctrl
                if zctrl.is_bypass:
                    if self.bypass_zctrl is None:
                        self.bypass_zctrl = zctrl
                    else:
                        zctrl.is_bypass = False
            except Exception as e:
                logging.error(f"CLAP plugin '{self.plugin_name}': bad parameter {param} => {e}")
        self.setup_bypass_zctrl(zctrls)
        return zctrls

    # ----------------------------------------------------------------------------
    # Presets: the plugin's own (CLAP preset discovery) and the host-side ones
    # ----------------------------------------------------------------------------

    def list_presets(self):
        """The running clapjack's presets: its #PRS> lines ("URI (LABEL)"), None without an answer"""
        if not self.proc:
            return None
        self.presets_listing = []
        self.presets_done.clear()
        self.proc_cmd("presets")
        if not self.presets_done.wait(self.PRESETS_TIMEOUT):
            logging.error(f"clapjack {self.jackname}: no end of the preset list in {self.PRESETS_TIMEOUT} s")
            self.presets_done.set()
        lines, self.presets_listing = self.presets_listing, None
        return lines

    @staticmethod
    def host_preset_dir(uri):
        """A host-side preset's directory (file://DIR/), None for another URI"""
        if not uri.startswith("file://"):
            return None
        return unquote(uri[7:]).rstrip("/")

    @classmethod
    def preset_bank(cls, uri):
        """The bank of a preset: a host-side one's preset.txt "bank" (default USER_BANK); a plugin's
        preset file (clap-preset:0:FILE#KEY) its folder's name; else "Factory" """
        dpath = cls.host_preset_dir(uri)
        if dpath is not None:
            try:
                with open(os.path.join(dpath, "preset.txt")) as fh:
                    for line in fh:
                        if line.startswith("bank="):
                            return line[5:].strip() or cls.USER_BANK
            except OSError:
                pass
            return cls.USER_BANK
        m = re.match(r"clap-preset:(\d+):([^#]*)", uri)
        if m and m.group(1) == "0":
            folder = os.path.basename(os.path.dirname(unquote(m.group(2))))
            if folder:
                return folder
        return "Factory"

    @classmethod
    def preset_info_from_lines(cls, lines):
        """preset_info (jalv's form: {bank label: {'bank_url', 'presets': [{'label', 'url'}]}}) from
        #PRS> lines; banks in the order they come (the plugin's, then the host-side ones)"""
        info = {}
        for line in lines:
            parts = line.split(" ", maxsplit=1)
            if len(parts) != 2 or parts[1][:1] != "(" or parts[1][-1:] != ")":
                logging.warning(f"Wrong preset line => {line}")
                continue
            uri, label = parts[0], parts[1][1:-1]
            bank = cls.preset_bank(uri)
            info.setdefault(bank, {'bank_url': bank, 'presets': []})['presets'].append({'label': label, 'url': uri})
        return info

    def load_preset_info(self):
        lines = self.list_presets()
        if lines is not None:
            self.preset_info = self.preset_info_from_lines(lines)

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].startswith("file://")

    def get_user_bank_urid(self, bank_name):
        # A host-side bank is a label (preset.txt "bank="); "save preset BANK,LABEL" ends it at a comma
        return bank_name.replace(",", " ").strip()

    def create_user_bank(self, bank_name):
        # Nothing to make: the bank shows with its first preset
        pass

    def save_preset(self, bank, preset_name):
        """clapjack's "save preset BANK,LABEL": the plugin's state as a host-side preset. Returns its
        URI (None on failure); the preset list is made anew"""
        bank_label = self.get_user_bank_urid(bank[0] if bank and bank[0] else self.USER_BANK) or self.USER_BANK
        self.save_bank = [bank_label, None, bank_label, None]
        self.save_preset_uri = None
        self.save_preset_failed = False
        self.proc_cmd(f"save preset {bank_label},{preset_name.strip()}")
        for i in range(50):
            if self.save_preset_uri is not None or self.save_preset_failed:
                break
            sleep(0.1)
        uri = self.save_preset_uri
        if uri:
            self.load_preset_info()
        return uri

    def delete_preset(self, bank, preset, refresh_cache=True):
        """Remove a host-side preset (its directory). Returns the presets left in its bank"""
        dpath = self.host_preset_dir(preset[0]) if self.is_preset_user(preset) else None
        if dpath and os.path.isfile(os.path.join(dpath, "preset.txt")):
            try:
                shutil.rmtree(dpath)
            except OSError as e:
                logging.error(f"Can't remove preset {dpath} => {e}")
            if refresh_cache:
                self.load_preset_info()
        try:
            return len(self.preset_info[bank[2]]['presets'])
        except Exception:
            return 0

    def rename_preset(self, bank, preset, new_preset_name):
        """Relabel a host-side preset (its preset.txt)"""
        dpath = self.host_preset_dir(preset[0]) if self.is_preset_user(preset) else None
        if not dpath:
            return
        fpath = os.path.join(dpath, "preset.txt")
        try:
            with open(fpath) as fh:
                lines = fh.read().splitlines()
            label = new_preset_name.replace("\n", " ").strip()
            lines = [f"label={label}" if line.startswith("label=") else line for line in lines]
            with open(fpath, "w") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError as e:
            logging.error(f"Can't rename preset {dpath} => {e}")
        self.load_preset_info()

    # ---------------------------------------------------------------------------
    # API methods (webconf): none yet
    # ---------------------------------------------------------------------------
