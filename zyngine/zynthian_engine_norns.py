# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_norns)
#
# zynthian_engine implementation for norns (monome's sound computer, its Linux port)
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 3 of
# the License, or any later version. For a full copy of the GNU
# General Public License see the LICENSE.txt file.
#
# ******************************************************************************
"""norns as an engine: norns-run (norns' Linux port, its launcher) started headless, its scripts as
presets, its screen, keys and encoders in the widget (zyngui/zynthian_widget_norns.py).

norns-run starts norns (matron, crone, SuperCollider) in the foreground until it gets SIGTERM; it needs
the running JACK server and doesn't connect anything itself (NORNS_AUTOCONNECT=0): the chain's audio
is crone's (crone:input_1/2, crone:output_1/2), its MIDI matron's virtual device (matron-midi:virtual
in / out; NORNS_MIDI=virtual: no other MIDI device, zynthian owns the controllers). So the engine's
JACK name (MIDI) is matron's virtual port, the processor's (audio) crone's.

- Banks: the folders in dust/code; presets: each folder's scripts (its main one, <folder>.lua, first).
  A preset is loaded as maiden does, Lua over matron's websocket (nng's bus over ws, port 5555).
- Keys and encoders: norns' OSC (port 10111): /remote/key n z, /remote/enc n delta.
- The screen and the script's knob list: the shared memory (zynthian_norns_shm).
- norns' home (NORNS_HOME): zynthian-my-data/norns (dust/code: the scripts, dust/data: their data).

One norns per device: SuperCollider is too heavy for more, and norns-run refuses a second one.
"""

import os
import time
import logging

from zyngine import zynthian_norns_shm
from zyngine.zynthian_engine import zynthian_engine

# ------------------------------------------------------------------------------
# norns Engine Class
# ------------------------------------------------------------------------------


class zynthian_engine_norns(zynthian_engine):

    OSC_PORT = 10111                 # matron's OSC
    WS_URL = "ws://127.0.0.1:5555/"  # matron's REPL (maiden), nng's bus protocol over websocket
    WS_PROTOCOL = "bus.sp.nanomsg.org"
    PROGRAM = "norns-run"
    CRONE = "crone"                  # the chain's audio
    MIDI = "matron-midi:virtual"     # the chain's MIDI: "virtual in" (and "virtual out")

    home_dir = zynthian_engine.my_data_dir + "/norns"

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.name = "norns"
        self.nickname = "NR"
        self.jackname = self.MIDI
        self.type = "MIDI Synth"

        self.options['midi_chan'] = False       # (a script takes every channel; norns has no channel setting)
        self.options['replace'] = False
        self.allow_preset_preload = False
        self.show_favs_bank = False

        self.osc_target_port = self.OSC_PORT
        self.custom_gui_fpath = f"{self.ui_dir}/zyngui/zynthian_widget_norns.py"

        self.command = self.PROGRAM
        self.command_env.update({
            "NORNS_HEADLESS": "1",
            "NORNS_MIDI": "virtual",
            "NORNS_AUTOCONNECT": "0",
            "NORNS_HOME": self.home_dir,
        })
        self.shm = zynthian_norns_shm.NornsShm()
        self.script = None                      # the script loaded (its path), or None
        self.ws = None

        os.makedirs(f"{self.home_dir}/dust/code", exist_ok=True)
        self.start()

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        out = super().start()
        if self.proc is not None:
            time.sleep(0.5)
            if not self.proc.isalive():          # (exit 1: no JACK, no sclang, or a norns runs already)
                logging.error("norns-run ended at once (no JACK server, no sclang, or a norns runs already): see its output above")
        return out

    def stop(self):
        self.ws_close()
        super().stop()

    def ready(self):
        """norns runs: its shared memory is alive"""
        return self.shm.attach()[0]

    def ws_close(self):
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None

    def lua(self, code):
        """Runs Lua in matron, as maiden does. True if sent"""
        import websocket
        for _ in range(2):
            try:
                if self.ws is None:
                    self.ws = websocket.create_connection(self.WS_URL, timeout=2, subprotocols=[self.WS_PROTOCOL])
                self.ws.send(code + "\n")
                return True
            except Exception as e:
                logging.debug(f"norns websocket => {e}")
                self.ws_close()
        logging.error(f"Can't send Lua to norns: {code}")
        return False

    def send_key(self, n, z):
        """K1..K3 down (z 1) or up (0)"""
        if self.osc_server:
            self.osc_server.send(self.osc_target, "/remote/key", ("i", int(n)), ("i", int(z)))

    def send_enc(self, n, delta):
        """E1..E3 turned by delta detents"""
        if self.osc_server and delta:
            self.osc_server.send(self.osc_target, "/remote/enc", ("i", int(n)), ("i", int(delta)))

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def has_audio_inputs(self):
        return True                             # (crone's inputs: scripts process the chain's audio too)

    def add_processor(self, processor):
        super().add_processor(processor)
        processor.jackname = self.CRONE         # (the audio: crone's ports; the MIDI is the engine's)

    # ---------------------------------------------------------------------------
    # Bank Management: the folders in dust/code
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        code = f"{self.home_dir}/dust/code"
        banks = []
        try:
            for i, name in enumerate(sorted(os.listdir(code), key=str.lower)):
                path = f"{code}/{name}"
                if os.path.isdir(path) and any(f.endswith(".lua") for f in os.listdir(path)):
                    banks.append([path, i, name, "_", name])
        except OSError as e:
            logging.warning(f"norns scripts in {code} => {e}")
        return banks

    def set_bank(self, processor, bank):
        return True

    # ---------------------------------------------------------------------------
    # Preset Management: a folder's scripts
    # ---------------------------------------------------------------------------

    def get_preset_list(self, bank, processor=None):
        folder = bank[0]
        name = os.path.basename(folder)
        try:
            scripts = sorted((f for f in os.listdir(folder) if f.endswith(".lua")), key=str.lower)
        except OSError:
            return []
        scripts.sort(key=lambda f: f != f"{name}.lua")      # (the main script first)
        return [[f"{folder}/{f}", i, f[:-4], f] for i, f in enumerate(scripts)]

    def set_preset(self, processor, preset, preload=False):
        path = preset[0]
        if self.lua(f'norns.script.load("{self.lua_str(path)}")'):
            self.script = path
            return True
        return False

    def cmp_presets(self, preset1, preset2):
        try:
            return preset1[0] == preset2[0]
        except Exception:
            return False

    @staticmethod
    def lua_str(s):
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    # ---------------------------------------------------------------------------
    # Controllers: none yet (the script's parameters come with norns' parameter values block)
    # ---------------------------------------------------------------------------

    def get_controllers_dict(self, processor):
        return processor.controllers_dict

    def send_controller_value(self, zctrl):
        pass

# ******************************************************************************
