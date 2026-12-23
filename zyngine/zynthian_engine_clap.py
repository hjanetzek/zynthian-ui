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
  symbol, the pages by the parameters' module paths;
- the presets: listed by the running clapjack ("presets": the plugin's own clap-preset: URIs, then
  the host-side presets, file:// URIs), banks by the presets' folders and preset.txt;
- the state: "save state" writes plugin.id and state.clap.
"""

import os
import re
import shutil
import logging
from time import sleep
from threading import Event
from urllib.parse import unquote

from zyngine import zynthian_lv2
from zyngine import zynthian_clap
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_jalv import zynthian_engine_jalv_base, zynthian_engine_jalv, set_plugin_qt_platform
from zyngine.zynthian_controller import zynthian_controller


class zynthian_engine_clap(zynthian_engine_jalv_base):

    automation_programs = ("clapjack",)
    STATE_FILE = "state.clap"
    # The bank of host-side presets saved without one
    USER_BANK = "User"
    # Seconds to wait for the end of the "presets" answer
    PRESETS_TIMEOUT = 10
    # clapjack's "presets" has no end line: a SYMBOL=VALUE of an unknown symbol after it answers
    # "error: unknown control `SYMBOL'" (stderr, after the flushed #PRS> lines) and ends the list
    PRESETS_END = "zynclap_presets_end"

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
        self.native_gui = False
        self.native_gui_shown = False
        self.preset_info = {}
        self.presets_listing = None     # the #PRS> lines of a "presets" answer, while it comes
        self.presets_done = Event()
        self.presets_done.set()
        self.params_changed = False     # the plugin rescanned its parameters ("#PAR> changed")
        self.clap_monitors = {}         # the read-only parameters (#MON>): their names by symbol
        self.has_lv2_state = True       # a CLAP plugin without the state extension saves nothing

        if not dryrun:
            self.jackname = jackname or self.chain_manager.get_next_jackname(self.plugin_name)
            logging.debug(f"CREATING CLAP ENGINE => {self.jackname}")

            self.command = [zynthian_clap.PROGRAM, "-n", self.jackname, self.plugin_url]
            # Qt plugins create their own QApplication (as in jalv)
            set_plugin_qt_platform(self.command_env, "offscreen")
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
            if line[6:].strip() == "changed":
                # The controllers stay the loaded ones until clapjack runs again: a reload (or
                # the next start) describes the plugin anew
                logging.warning(f"clapjack {self.jackname}: the plugin changed its parameters => they"
                                " change at its next start")
                self.params_changed = True
                zynthian_clap.forget_params(self.nickname)
            return
        if line.startswith("error: unknown control `" + self.PRESETS_END):
            self.presets_done.set()
            return
        super().proc_poll_parse_line(line)

    def proc_parse_preset(self, line):
        """A #PRS> line: one of a "presets" answer, else the reply of "save preset" (the preset list
        is made anew by save_preset, not here: this is the output thread, which the "presets"
        answer needs)"""
        if self.presets_listing is not None and not self.presets_done.is_set():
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

    def param_zctrl(self, param):
        """The zynthian controller of a CLAP parameter (clapjack --describe's line)"""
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
        zctrl = zynthian_controller(self, symbol, options)
        zctrl.not_automatic = not param.get("automatable", True)
        zctrl.clap_param = param
        return zctrl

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
        self.proc_cmd(f"presets\n{self.PRESETS_END}=0")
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
