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

norns-run runs in the foreground until it gets SIGTERM; it needs the running JACK server and doesn't
connect anything itself (NORNS_AUTOCONNECT=0): the chain's audio is its instance's crone
(crone-N:input_1/2, output_1/2), its MIDI matron's virtual device (matron-midi-N:virtual in / out;
NORNS_MIDI=virtual: no other MIDI device, zynthian owns the controllers). So the engine's JACK name
(MIDI) is matron's virtual port, the processor's (audio) crone's.

- Banks: the folders in dust/code; presets: each folder's scripts (its main one, <folder>.lua, first).
  A preset is loaded as maiden does, Lua over matron's websocket (nng's bus over ws, port 5555).
- Keys and encoders: norns' OSC (port 10111): /remote/key n z, /remote/enc n delta.
- The screen and the script's knob list: the shared memory (zynthian_norns_shm).
- norns' home (NORNS_HOME): zynthian-my-data/norns (dust/code: the scripts, dust/data: their data).

Several norns chains, one SuperCollider: each chain is its own engine with a norns instance N (matron,
crone and softcut in one process: `NORNS_INSTANCE=N norns-run --instance`), all sharing one sclang and
scsynth (`NORNS_INSTANCES=<max> norns-run --server`), started with the first chain and stopped after
the last. Instance N has ports + 10 * N (matron's OSC, its websocket, the UDP controls) and JACK
clients crone-N / matron-midi-N, its shared memory N.shm.
The most chains (the server's outputs) is fixed when the server starts: ZYNTHIAN_NORNS_MAX (4).
"""

import os
import math
import signal
import subprocess
import time
import socket
import struct
import logging
import threading

from zyngine import zynthian_norns_shm
from zyngine.zynthian_engine import zynthian_engine

def arc_end(ring):
    """Where an arc ring's lights point, in turns from the top: the clockwise end of the brightest run
    (remote_protocol.h sn_arc_end); None: nowhere in particular (dark, all alike, several runs)"""
    most = max(ring) if ring else 0
    if not most:
        return None
    ends = [i for i in range(64) if ring[i] == most and ring[(i + 1) % 64] != most]
    return ends[0] / 64 if len(ends) == 1 else None


# ------------------------------------------------------------------------------
# norns Engine Class
# ------------------------------------------------------------------------------


class zynthian_engine_norns(zynthian_engine):

    OSC_PORT = 10111                 # matron's OSC, + 10 * instance
    WS_PORT = 5555                   # matron's REPL (maiden), nng's bus protocol over websocket, + 10 * instance
    REMOTE_PORT = 10204              # norns' controls for its window and plugin (remote_protocol.h), + 10 * instance
    # remote_protocol.h's sn_control_t kinds
    SN_GRID_KEY, SN_GRID_PLUG, SN_ARC_ENC, SN_ARC_KEY, SN_ARC_PLUG = 8, 9, 10, 11, 12
    SN_XY, SN_XY_MAP, SN_XY_DEPTH = 16, 17, 19
    SN_PARAMS, SN_CROW_PLUG, SN_CROW_IN = 14, 20, 21
    DEVICES = {"grid": 9, "arc": 12, "crow": 20}     # the virtual devices and their SN_*_PLUG
    PLUG_S = 1.0                                     # a plugged device is said again this often (norns: 3 s)
    GRID_SIZES = {1: (8, 8), 2: (16, 8), 3: (16, 16)}
    WS_PROTOCOL = "bus.sp.nanomsg.org"
    PROGRAM = "norns-run"

    home_dir = zynthian_engine.my_data_dir + "/norns"
    auto_audio_input = False        # (norns passes its input to its output: no mic feedback by default)

    # ---------------------------------------------------------------------------
    # The shared SuperCollider server and the instances
    # ---------------------------------------------------------------------------

    instances = {}                   # instance number -> engine
    server = None                    # the norns-run --server process (subprocess.Popen)
    server_gen = 0                   # counts the server's starts: an instance started before the last one restarts
    server_lock = threading.Lock()
    server_t = 0.0                   # when the server was started last (monotonic)
    SERVER_RETRY_S = 10.0            # a server that ends sooner after its start isn't started again at once

    @classmethod
    def max_instances(cls):
        try:
            return max(1, min(16, int(os.environ.get("ZYNTHIAN_NORNS_MAX", "4"))))
        except ValueError:
            return 4

    @classmethod
    def take_instance(cls, engine):
        """The lowest free instance number, or None: all the server's chains are taken"""
        for n in range(cls.max_instances()):
            if n not in cls.instances:
                cls.instances[n] = engine
                return n
        return None

    @classmethod
    def server_up(cls, env):
        """The shared sclang + scsynth, started with the first instance"""
        with cls.server_lock:
            if cls.server is not None and cls.server.poll() is None:
                return
            if cls.server is None:
                cls.stop_leftover_servers()
            env = dict(env, NORNS_INSTANCES=str(cls.max_instances()), NORNS_MAIDEN="0")   # (no maiden web editor)
            logging.info(f"Starting norns' SuperCollider server for {cls.max_instances()} chains")
            cls.server = subprocess.Popen([cls.PROGRAM, "--server"], env=env, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, start_new_session=True)
            cls.server_gen += 1
            cls.server_t = time.monotonic()

    @classmethod
    def stop_leftover_servers(cls):
        """A server of an earlier zynthian of this user (it runs in a session of its own: it outlives a
        zynthian that ended without stopping it) holds the ports a new one needs: it goes first"""
        try:
            out = subprocess.run(["pgrep", "-u", str(os.getuid()), "-f", f"{cls.PROGRAM} --server"],
                                 capture_output=True, text=True, timeout=5).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return
        pids = [int(p) for p in out if p.isdigit() and int(p) != os.getpid()]
        for pid in pids:
            logging.warning(f"norns: stopping a leftover SuperCollider server (norns-run --server, pid {pid})")
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        for _ in range(50):
            if not any(zynthian_norns_shm.pid_runs(pid) for pid in pids):
                break
            time.sleep(0.1)

    @classmethod
    def server_down(cls):
        """The server goes with the last instance (SIGTERM: norns-run stops what it started)"""
        if cls.server is None or cls.instances:
            return
        logging.info("Stopping norns' SuperCollider server")
        try:
            cls.server.send_signal(signal.SIGTERM)
            cls.server.wait(timeout=10)
        except Exception:
            try:
                cls.server.kill()
            except Exception:
                pass
        cls.server = None

    @staticmethod
    def instance_name(name, n):
        """A JACK client of instance n: crone-0, crone-1 .."""
        return f"{name}-{n}"

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.name = "norns"
        self.nickname = "NR"
        self.type = "Special"
        self.instance = self.take_instance(self)
        self.on_server = None                   # the server_gen this instance's norns runs on
        n = self.instance or 0
        # the chain's MIDI: matron's virtual device ("virtual in" / "virtual out"); its audio: crone's main
        # pair (3-6 are softcut's, SuperCollider's)
        self.jackname = f"{self.instance_name('matron-midi', n)}:virtual"
        self.crone = f"{self.instance_name('crone', n)}:(input|output)_[12]"
        self.audio_jackclient = self.instance_name("crone", n)   # (for tools: the engine's JACK name is the MIDI)
        self.ws_url = f"ws://127.0.0.1:{self.WS_PORT + 10 * n}/"

        self.options['midi_chan'] = False       # (a script takes every channel; norns has no channel setting)
        self.options['replace'] = False
        self.allow_preset_preload = False
        self.show_favs_bank = False

        self.osc_target_port = self.OSC_PORT + 10 * n
        self.custom_gui_fpath = f"{self.ui_dir}/zyngui/zynthian_widget_norns.py"

        self.command = f"{self.PROGRAM} --instance"
        self.command_env.update({
            "NORNS_HEADLESS": "1",
            "NORNS_MIDI": "virtual",
            "NORNS_AUTOCONNECT": "0",
            "NORNS_HOME": self.home_dir,
            "NORNS_INSTANCE": str(n),
            # zynthian's recordings and audio files in norns' dust/audio (its scripts' file pickers start there)
            "NORNS_AUDIO_LINKS": f"capture={self.my_data_dir}/capture:files={self.my_data_dir}/files",
        })
        self.shm = zynthian_norns_shm.NornsShm(instance=n)
        self.remote = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.script = None                      # the script wanted (its path), or None
        self.script_sent = None                 # (norns' instance_id, path) of the last load sent
        self.script_failed = None               # the script block's frame of a failure logged
        self.ws = None

        # the script's parameters (norns' PRMV block) as controllers
        self.params = []                        # the layout's parameters shown (script's), parse_prmv_layout dicts
        self.records = {}                       # symbol -> the record's index
        self.steps = {}                         # symbol -> the parameter's step (norns' quantum), where it has one
        self.texts = {}                         # symbol -> (value, text) as norns gave it last
        self.gens = []                          # each record's gen last taken
        self.layout_frame = None
        self.values_frame = None
        self._ctrls = []
        self._ctrl_screens = []
        self.poll_stop = threading.Event()
        self.poll_thread = None

        # norns' virtual devices (grid, arc, crow), plugged while someone wants them: the widget's tab
        # (renewed on its ticks, lapsing when it stops) or a surface showing the section (until it says off)
        self.wants_lock = threading.Lock()
        self.wants = {d: {} for d in self.DEVICES}   # device -> {owner: expiry (monotonic) or None}
        self.plugged = set()
        self.plug_t = 0.0
        self.grid_size = 2                           # SN_GRID_PLUG n=2: 1 8x8, 2 16x8, 3 16x16
        self.surface_cache = {}                      # section id -> (gen, section dict)

        os.makedirs(f"{self.home_dir}/dust/code", exist_ok=True)
        self.start()

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        if self.instance is None:
            logging.error(f"norns: all {self.max_instances()} chains of the SuperCollider server are taken "
                          "(ZYNTHIAN_NORNS_MAX)")
            return None
        self.server_up(self.command_env)
        self.on_server = self.server_gen
        out = super().start()
        if self.poll_thread is None or not self.poll_thread.is_alive():
            self.poll_stop.clear()
            self.poll_thread = threading.Thread(target=self.poll_loop, name="norns params", daemon=True)
            self.poll_thread.start()
        if self.proc is not None:
            time.sleep(0.5)
            if not self.proc.isalive():          # (exit 1: no JACK server, or the instance runs already)
                logging.error(f"norns-run --instance {self.instance} ended at once: see its output above")
        return out

    def stop(self):
        self.poll_stop.set()
        self.ws_close()
        super().stop()
        if self.instance is not None and self.instances.get(self.instance) is self:
            del self.instances[self.instance]
            self.instance = None
        self.server_down()

    def ready(self):
        """norns runs: its shared memory is alive"""
        return self.shm.attach()[0]

    def get_loading(self, processor=None):
        """norns' startup (SuperCollider takes a while) and the chosen script's load, for the UI's
        loading indicator (the poll thread keeps the shared memory mapped; nothing is mapped here)"""
        if self.proc is None or self.instance is None:
            return None
        try:
            if not self.shm.alive():
                return "starting"
            h = self.shm.header()
            if h["state"] == zynthian_norns_shm.STATE_STARTING:
                return "starting SuperCollider"
            if h["state"] != zynthian_norns_shm.STATE_READY or not self.script:
                return None
            running = self.shm.read_script()
            name = os.path.splitext(os.path.basename(self.script))[0]
            if running is None:
                return None
            mine = running["path"] == self.norns_path(self.script) or running["real_path"] == self.script
            if mine and running["state"] in (zynthian_norns_shm.SCRIPT_RUNNING, zynthian_norns_shm.SCRIPT_ERROR):
                return None
            return f"loading {name}"
        except (ValueError, TypeError, KeyError):   # (the poll thread remapped the file meanwhile)
            return None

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
                    self.ws = websocket.create_connection(self.ws_url, timeout=2, subprotocols=[self.WS_PROTOCOL])
                self.ws.send(code + "\n")
                return True
            except Exception as e:
                logging.debug(f"norns websocket => {e}")
                self.ws_close()
        logging.error(f"Can't send Lua to norns: {code}")
        return False

    def send_control(self, kind, n, value):
        """A control of norns' window (remote_protocol.h sn_control_t: u8 kind, u8 n, i16 value) by UDP"""
        value = max(-32768, min(32767, int(value)))
        try:
            self.remote.sendto(struct.pack("<BBh", kind, n, value), ("127.0.0.1", self.REMOTE_PORT + 10 * self.shm.instance))
        except OSError as e:
            logging.debug(f"norns remote control => {e}")

    def send_key(self, n, z):
        """K1..K3 down (z 1) or up (0)"""
        if self.osc_server:
            self.osc_server.send(self.osc_target, "/remote/key", ("i", int(n)), ("i", int(z)))

    def send_enc(self, n, delta):
        """E1..E3 turned by delta detents"""
        if self.osc_server and delta:
            self.osc_server.send(self.osc_target, "/remote/enc", ("i", int(n)), ("i", int(delta)))

    # ---------------------------------------------------------------------------
    # norns' virtual devices: plugged while wanted
    # ---------------------------------------------------------------------------

    def want_device(self, device, owner, on=True, ttl=None):
        """owner wants norns' virtual device (grid, arc, crow) plugged (on) or no more; ttl: the want
        lapses after that many seconds unless renewed (the widget, which isn't told when it's hidden)"""
        if device not in self.DEVICES:
            return
        with self.wants_lock:
            if on:
                self.wants[device][owner] = time.monotonic() + ttl if ttl else None
            else:
                self.wants[device].pop(owner, None)
        self.plug_devices(force=on)

    def set_grid_size(self, size):
        """The virtual grid's size: 1 8x8, 2 16x8, 3 16x16 (a plugged one is plugged again at it)"""
        if size in self.GRID_SIZES and size != self.grid_size:
            self.grid_size = size
            if "grid" in self.plugged:
                self.send_control(self.DEVICES["grid"], 2, size)

    def plug_devices(self, force=False):
        """The wanted devices plugged (said again every PLUG_S), the others unplugged at once"""
        now = time.monotonic()
        with self.wants_lock:
            wanted = set()
            for device, owners in self.wants.items():
                for owner, expiry in list(owners.items()):
                    if expiry is not None and expiry < now:
                        del owners[owner]
                if owners:
                    wanted.add(device)
        for device in self.plugged - wanted:
            self.send_control(self.DEVICES[device], 1, 0)
        new = wanted - self.plugged
        self.plugged = wanted
        if not wanted or not (force or new or now - self.plug_t >= self.PLUG_S):
            return
        self.plug_t = now
        for device in wanted:
            if device == "grid" and device in new:
                self.send_control(self.DEVICES["grid"], 2, self.grid_size)
            self.send_control(self.DEVICES[device], 1, 1)

    # ---------------------------------------------------------------------------
    # Surface sections (a control surface's pads and encoders: the host pages of DrivenByMoss)
    # ---------------------------------------------------------------------------

    ARC_TICKS = 1024                                 # an arc ring's ticks a turn
    ARC_DETENT = 16                                  # ticks an encoder detent (one of its 64 lights)
    TRAVEL_UNITS = 127                               # a strip's travel units its length: a whole turn

    def get_surface_sections(self, processor=None):
        try:
            return self._surface_sections()
        except (ValueError, TypeError, IndexError):  # (the poll thread remapped the file meanwhile)
            return [c[1] for c in self.surface_cache.values()]

    def _surface_sections(self):
        """norns' virtual grid ("pads": its levels 0-15, momentary keys) and arc ("encoders": four rings,
        their value where the lights point) as sections a surface shows; cheap to call (each section is
        built again only when its gen moved: the shared memory block's frame, the size)"""
        out = []
        grid = self.shm.read_grid() if self.shm.mm is not None and "grid" in self.plugged else None
        cols, rows = (grid["cols"], grid["rows"]) if grid and grid["cols"] > 0 else self.GRID_SIZES[self.grid_size]
        gen = (self.shm.frame(zynthian_norns_shm.GRID) if grid else -1, cols, rows)
        cached = self.surface_cache.get("grid")
        if cached is None or cached[0] != gen:
            levels = [grid["level"][y][x] if grid and grid["cols"] > 0 else 0 for y in range(rows) for x in range(cols)]
            cached = (gen, {"id": "grid", "name": "GRID", "kind": "pads", "columns": cols, "rows": rows,
                            "levels": levels, "hue": None, "gen": hash(gen) & 0xFFFFFFFF,
                            "press": self.surface_press})
            self.surface_cache["grid"] = cached
        out.append(cached[1])
        arc = self.shm.read_arc() if self.shm.mm is not None and "arc" in self.plugged else None
        gen = self.shm.frame(zynthian_norns_shm.ARC) if arc else -1
        cached = self.surface_cache.get("arc")
        if cached is None or cached[0] != gen:
            items = []
            for r in range(4):
                leds = arc["level"][r] if arc else [0] * 64
                end = arc_end(leds)
                if end is None:
                    end = (arc["turn"][r] % 1.0) if arc else 0.0
                items.append({"name": f"RING {r + 1}", "value": end, "leds": list(leds),
                              "turn": lambda delta, unit="detent", r=r: self.surface_turn(r, delta, unit),
                              "push": lambda on, r=r: self.send_control(self.SN_ARC_KEY, r, 1 if on else 0)})
            cached = (gen, {"id": "arc", "name": "ARC", "kind": "encoders", "items": items,
                            "gen": gen & 0xFFFFFFFF})
            self.surface_cache["arc"] = cached
        out.append(cached[1])
        return out

    def surface_shown(self, processor, section, on):
        """A surface shows a section (its virtual device plugged while it does) or no more"""
        if section in ("grid", "arc"):
            self.want_device(section, ("surface", id(processor)), on)

    def surface_press(self, x, y, on):
        """A pad of the grid section pressed / let go (the driver's thread: a UDP send, non-blocking)"""
        self.send_control(self.SN_GRID_KEY, x + 16 * y, 1 if on else 0)

    def surface_turn(self, ring, delta, unit="detent"):
        """An arc ring turned by a surface: a strip's travel (1/127 of its length = a whole turn) or
        encoder detents (one light each), in the ring's ticks"""
        if unit == "travel":
            ticks = round(delta * self.ARC_TICKS / self.TRAVEL_UNITS)
        else:
            ticks = round(delta * self.ARC_DETENT)
        if ticks:
            self.send_control(self.SN_ARC_ENC, ring, ticks)

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def has_audio_inputs(self):
        return True                             # (crone's inputs: scripts process the chain's audio too)

    def add_processor(self, processor):
        super().add_processor(processor)
        processor.jackname = self.crone         # (the audio: crone's ports; the MIDI is the engine's)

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

    def norns_path(self, path):
        """A path in norns' home as norns names it (/home/we/...): matron's virtual home translates it
        back, and the script's data (dust/data/<script>) lands where norns expects it"""
        rel = os.path.relpath(path, self.home_dir)
        return path if rel.startswith("..") else f"/home/we/{rel}"

    def set_preset(self, processor, preset, preload=False):
        """The script to run: loaded at once when norns is ready, else as soon as it is (poll)"""
        self.script = preset[0]
        self.script_sent = None
        self.load_script()
        return True

    def load_script(self):
        """Loads the wanted script when norns is ready (a script loaded during norns' startup is cleared
        by it) and runs another one (its own last script, or none): once per norns start, so a script
        that fails isn't loaded again and again"""
        if not self.script or not self.shm.ready():
            return
        running = self.shm.read_script()
        if running is not None:
            if running["path"] == self.norns_path(self.script) or running["real_path"] == self.script:
                if running["state"] == zynthian_norns_shm.SCRIPT_ERROR and self.script_failed != running["frame"]:
                    self.script_failed = running["frame"]
                    logging.error(f"norns: the script {self.script} failed (see norns.log in {self.home_dir})")
                return
            if running["state"] == zynthian_norns_shm.SCRIPT_LOADING:
                return                          # (norns loads one now: then ours)
        if self.script_sent == (self.shm.instance_id, self.script):
            return
        if self.lua(f'norns.script.load("{self.lua_str(self.norns_path(self.script))}")'):
            self.script_sent = (self.shm.instance_id, self.script)

    def cmp_presets(self, preset1, preset2):
        try:
            return preset1[0] == preset2[0]
        except Exception:
            return False

    @staticmethod
    def lua_str(s):
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    # ---------------------------------------------------------------------------
    # Controllers: the script's parameters (norns' PRMV block in the shared memory)
    # ---------------------------------------------------------------------------

    SHOWN_TYPES = ("number", "option", "control", "taper", "binary", "trigger")
    FINITE = 96.0                               # what -inf / inf (norns' dB controls) become

    def poll_loop(self):
        """10 times a second: a new layout makes new controllers, new values reach them"""
        while not self.poll_stop.wait(0.1):
            try:
                self.poll()
            except Exception as e:
                logging.warning(f"norns parameters => {e}")

    def check_server(self):
        """The shared server exited (scsynth died: norns-run --server ends then): started again, and every
        instance started on the old one restarts its norns (its engine was the old server's), the chosen
        script loaded again once it is ready"""
        server = self.server
        if self.instance is None or self.proc is None:
            return
        if server is None or server.poll() is not None:
            if time.monotonic() - self.server_t < self.SERVER_RETRY_S:
                return                          # (it ended right after its start: not again and again)
            logging.warning("norns' SuperCollider server ended: starting it again with the chains")
            self.server_up(self.command_env)
        if self.on_server != self.server_gen:
            self.on_server = self.server_gen
            logging.info(f"norns {self.instance}: restarting on the new SuperCollider server")
            self.ws_close()
            zynthian_engine.stop(self)          # (only its process: the instance and the server stay)
            self.script_sent = None
            zynthian_engine.start(self)

    def poll(self):
        self.check_server()
        self.plug_devices()
        alive, restarted = self.shm.attach()
        if restarted:
            self.layout_frame = self.values_frame = None
        if alive:
            self.load_script()                  # (a new norns, or one that just got ready)
        frames = self.shm.prmv_frames() if alive else None
        if frames is None:
            return
        if frames[0] != self.layout_frame:
            got = self.shm.read_prmv_layout()
            if got is not None:
                self.layout_frame = got[0]
                self.set_layout(got[1])
                self.values_frame = None
        if frames[1] != self.values_frame:
            got = self.shm.read_prmv_values()
            if got is not None:
                self.values_frame = got[0]
                self.set_values(got[1])

    @classmethod
    def ctrl_options(cls, p):
        """A parameter's zynthian controller options"""
        lo = p["min"] if p["min"] is not None else 0.0
        hi = p["max"] if p["max"] is not None else 1.0
        lo = lo if math.isfinite(lo) else -cls.FINITE
        hi = hi if math.isfinite(hi) else cls.FINITE
        section = p.get("section") or p["group"] or "Params"
        opts = {"name": p["name"], "short_name": p["name"], "group_symbol": section, "group_name": section}
        kind = p["type"]
        if kind == "option" and p["options"]:
            n = len(p["options"])
            opts.update(labels=list(p["options"]), ticks=list(range(1, n + 1)), value_min=1, value_max=n,
                        is_integer=True)
        elif kind == "binary":
            opts.update(value_min=0, value_max=1, is_toggle=True, is_integer=True, labels=["off", "on"])
        elif kind == "trigger":
            opts.update(value_min=0, value_max=1, is_trigger=True, is_integer=True)
        else:
            opts.update(value_min=lo, value_max=hi, is_integer=(kind == "number"))
        if p["default"] is not None and math.isfinite(p["default"]):
            opts["value_default"] = p["default"]
        return opts

    UNNAMED = ("", "separator", "group")        # what norns calls a separator / group given no name

    def sections(self, params):
        """Each parameter's section name: norns' separators and groups aren't records, so a gap in the
        parameters' index is where one began. A section norns names (its separator's or group's name) keeps
        it (numbered when it comes again); an unnamed one is named after its parameters' common prefix
        ("1vol", "1pan" -> "<script> 1"), else the script's name (numbered from the second such section)"""
        script = os.path.splitext(os.path.basename(self.script or ""))[0] or "norns"
        runs, prev = [], None
        for p in params:
            if prev is None or p["group"] != prev["group"] or p["index"] != prev["index"] + 1:
                runs.append([])
            runs[-1].append(p)
            prev = p
        names, used, unnamed = {}, {}, 0
        for run in runs:
            group = run[0]["group"]
            if group.strip().lower() not in self.UNNAMED:
                name = group
            else:
                unnamed += 1
                prefix = os.path.commonprefix([q["name"].lower() for q in run]) if len(run) > 1 else ""
                prefix = prefix.rstrip(" _-:.").strip()
                if len(prefix) >= 3 and any(c.isalpha() for c in prefix):
                    name = prefix
                elif prefix:
                    name = f"{script} {prefix}"
                else:
                    name = script if unnamed == 1 else f"{script} {unnamed}"
            used[name] = used.get(name, 0) + 1
            if used[name] > 1:
                name = f"{name} {used[name]}"
            for q in run:
                names[id(q)] = name
        return names

    def set_layout(self, params):
        """A new layout: the script's parameters of the kinds zynthian can turn, as controllers, in pages
        of their section (four a page)"""
        records = {}
        shown = []
        mine = [p for p in params if p["owner"] == "script"]
        names = self.sections(mine)
        for i, p in enumerate(params):
            if p["owner"] != "script" or p["type"] not in self.SHOWN_TYPES or not p["id"]:
                continue
            if p["id"] in records:
                continue
            records[p["id"]] = i
            shown.append(dict(p, section=names.get(id(p))))
        self.params, self.records, self.texts = shown, records, {}
        self.steps = {p["id"]: p["step"] for p in shown if p["step"] and math.isfinite(p["step"]) and p["step"] > 0}
        self.gens = []
        self._ctrls = [[p["id"], dict(self.ctrl_options(p), value_text_fn=self.value_text)] for p in shown]
        screens, groups = [], {}
        for p in shown:
            groups.setdefault(p["section"] or "Params", []).append(p["id"])
        for gname, syms in groups.items():
            for c in range(0, len(syms), 4):
                screens.append([self.get_ctrl_screen_name(gname, c // 4), syms[c:c + 4]])
        self._ctrl_screens = screens
        logging.info(f"norns: {len(shown)} parameters of the script as controllers, {len(screens)} pages")
        for processor in self.processors:
            processor.refresh_controllers()
            try:
                processor.init_ctrl_screens(force_refresh=True)
            except Exception as e:
                logging.debug(f"Can't signal new controller screens => {e}")

    def set_values(self, values):
        """New values: each record whose gen moved updates its controller (not sent back to norns)"""
        if len(self.gens) != len(values):
            self.gens = [None] * len(values)
        changed = [i for i, v in enumerate(values) if v[0] != self.gens[i]]
        for i in changed:
            self.gens[i] = values[i][0]
        if not changed:
            return
        by_record = {i: sym for sym, i in self.records.items()}
        for i in changed:
            sym = by_record.get(i)
            if sym is None:
                continue
            _gen, value, text = values[i]
            self.texts[sym] = (value, text)
            for processor in self.processors:
                zctrl = processor.controllers_dict.get(sym)
                if zctrl is None:
                    continue
                if zctrl.value != value:
                    zctrl.set_value(value, False)
                else:
                    zctrl.value_text_changed()  # (the same value, maybe another text: a unit)

    def value_text(self, zctrl, value):
        """norns' own text (params:string()) while the value is the one it gave it for"""
        got = self.texts.get(zctrl.symbol)
        if got is not None and abs(got[0] - value) < 1e-9:
            return got[1]
        return None

    def send_controller_value(self, zctrl):
        if zctrl.symbol not in self.records or not self.osc_server:
            return
        value = float(zctrl.value)
        if zctrl.is_trigger:
            value = 1.0
        else:
            step = self.steps.get(zctrl.symbol)
            if step:
                value = round(value / step) * step     # (the parameter's own steps: no float noise in its text)
            value = round(value, 9)
        self.osc_server.send(self.osc_target, f"/param/{zctrl.symbol}", ("d", value))   # (a double: norns' numbers are)

# ******************************************************************************
