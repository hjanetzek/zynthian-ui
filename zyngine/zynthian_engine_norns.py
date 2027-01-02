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
presets, its screen, keys and encoders in ease-mpe's norns surface (the widget, zyngui/zynthian_widget_norns.py,
only with ZYNTHIAN_NORNS_WIDGET=1).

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
import re
import math
import signal
import subprocess
import time
import socket
import struct
import json
import logging
import threading

from zyngine import zynthian_norns_shm
from zyngine.zynthian_engine import zynthian_engine

# ------------------------------------------------------------------------------
# norns Engine Class
# ------------------------------------------------------------------------------


class zynthian_engine_norns(zynthian_engine):

    OSC_PORT = 10111                 # matron's OSC, + 10 * instance
    WS_PORT = 5555                   # matron's REPL (maiden), nng's bus protocol over websocket, + 10 * instance
    REMOTE_PORT = 10204              # norns' controls for its window and plugin (remote_protocol.h), + 10 * instance
    # remote_protocol.h's sn_control_t kinds
    SN_XY, SN_XY_MAP, SN_XY_DEPTH = 16, 17, 19
    SN_PARAMS, SN_CROW_PLUG, SN_CROW_IN = 14, 20, 21
    DEVICES = {"crow": 20}                           # the virtual devices and their SN_*_PLUG (norns' grid and
                                                     # arc: ease-mpe's control surface)
    PLUG_S = 1.0                                     # a plugged device is said again this often (norns: 3 s)
    WS_PROTOCOL = "bus.sp.nanomsg.org"
    PROGRAM = "norns-run"

    home_dir = zynthian_engine.my_data_dir + "/norns"
    auto_audio_input = False        # (norns passes its input to its output: no mic feedback by default)
    picker_type = "norns"           # (Replace: Add chain's norns scripts, not Special)
    has_remote_mode = True          # (a remote surface: norns' screen, E1-E3 / K1-K3, the arc)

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
            return max(1, min(16, int(os.environ.get("ZYNTHIAN_NORNS_MAX", "16"))))
        except ValueError:
            return 16           # (an unused slot of norns' server costs next to nothing: norns-ease 6e1d2bfa)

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
        if self.instance is None:
            # (no free norns: without one the chain would play and show another chain's norns)
            raise RuntimeError(f"all {self.max_instances()} norns instances are in use (ZYNTHIAN_NORNS_MAX)")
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
        # The norns widget (its screen, keys and encoders in chain control) is off: ease-mpe's norns
        # surface shows and plays it (the top bar's ease toggle); ZYNTHIAN_NORNS_WIDGET=1 turns it on again
        if os.environ.get("ZYNTHIAN_NORNS_WIDGET", "") == "1":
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
        # The chain's mods (NORNS_MODS: norns-ease b202f8f9): its own list, the home's shared one to begin
        # with; SYSTEM > MODS in this norns saves to system.mods.<N> (read back: mods_changed), they load at
        # its start (restart_norns)
        self.mods = self.read_mods(self.mods_path())
        self.mods_loaded = list(self.mods)      # the list the running norns started with
        self.mods_seen = None                   # the mtime of system.mods.<N> last read
        self.mods_restart = False               # norns' own list differs from what it started with
        self.command_env["NORNS_MODS"] = ",".join(self.mods)
        self.forget_own_mods()
        self.shm = zynthian_norns_shm.NornsShm(instance=n)
        self.remote = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.script = None                      # the script wanted (its path), or None
        self.script_sent = None                 # (norns' instance_id, path) of the last load sent
        self.script_failed = None               # the script block's frame of a failure logged
        self.clock_set = None                   # norns' instance_id whose clock source was set (host)
        self.restore = None                     # (script, {param id: value}) of a snapshot, sent once it runs
        self.pset = None                        # the PSET number to read once the script runs (None: none)
        self.values_t = 0.0                     # when norns' parameter values last changed (monotonic)
        # The grid as a control surface's pads (a controller's pad mode): from the ease-mpe surface host
        # zynthian keeps of this norns (zynqt/ease_view.py sets it; snapshot() / post_key from any thread)
        self.surface_host = None
        self.surface_snap = None                # the host's last snapshot (snapshot(since=...))
        self.surface_cache = None               # (gen, section dict)
        self.grid_shown = False                 # a controller shows the grid section (its notes routed in)
        self.pset_sent = None                   # (norns' instance_id, script, number) of the PSET read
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

        # norns' virtual devices (the crow), plugged while someone wants them: the widget's tab (renewed on
        # its ticks, lapsing when it stops)
        self.wants_lock = threading.Lock()
        self.wants = {d: {} for d in self.DEVICES}   # device -> {owner: expiry (monotonic) or None}
        self.plugged = set()
        self.plug_t = 0.0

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
        if getattr(self, "_remote_shm", None) is not None:
            self._remote_shm.close()
            self._remote_shm = None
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

    # A remote surface (zynthian_engine's remote mode): norns' screen, its keys and encoders

    def _remote_reader(self):
        """The remote surface's own reader of norns' shared memory (the GUI thread's; the poll thread
        keeps its own), attached and showing (norns publishes its screen only while a reader shows it)"""
        n = self.instance
        if n is None:
            return None
        shm = getattr(self, "_remote_shm", None)
        if shm is None or shm.instance != n:
            if shm is not None:
                shm.close()
            shm = self._remote_shm = zynthian_norns_shm.NornsShm(instance=n)
        shm.attach()
        shm.show()
        return shm

    def remote_screen_generation(self):
        shm = self._remote_reader()
        return shm.dlist_generation() if shm is not None else None

    def remote_screen(self):
        """norns' screen as its display list (generation, bytes); None: none yet"""
        shm = self._remote_reader()
        got = shm.read_dlist() if shm is not None else None
        return (got[0], bytes(got[1])) if got else None

    def remote_enc(self, n, delta):
        self.send_enc(n, delta)

    def remote_key(self, n, z):
        self.send_key(n, z)

    # ---------------------------------------------------------------------------
    # norns' virtual devices: plugged while wanted
    # ---------------------------------------------------------------------------

    def want_device(self, device, owner, on=True, ttl=None):
        """owner wants norns' virtual device (the crow) plugged (on) or no more; ttl: the want
        lapses after that many seconds unless renewed (the widget, which isn't told when it's hidden)"""
        if device not in self.DEVICES:
            return
        with self.wants_lock:
            if on:
                self.wants[device][owner] = time.monotonic() + ttl if ttl else None
            else:
                self.wants[device].pop(owner, None)
        self.plug_devices(force=on)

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
            self.send_control(self.DEVICES[device], 1, 1)

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    # ---------------------------------------------------------------------------
    # The grid as a controller's pad mode (zyngine/ctrldev/dbm_zynthian/host_page.py)
    # ---------------------------------------------------------------------------

    GRID_IN = "grid in"                         # norns' raw grid keys in (note = x + 16 * y, rows 9-16 on channel 2)
    HOST_OUT = r"^dbm_[^:]+:host_out$"          # DrivenByMoss's notes of the pads with a note (HostCellNote)

    @staticmethod
    def grid_note(x, y):
        """A grid key's note on "grid in": channel << 8 | note (x + 16 * y; rows 9-16: channel 2)"""
        return ((y // 8) << 8) | (x + 16 * (y % 8))

    def get_surface_sections(self, processor=None):
        """norns' grid (its ease-mpe surface, as zynthian hosts it) as a "pads" section, usable as a
        controller's pad mode: its levels, each pad's note (played into "grid in" by the controller
        itself), a press (a pad without a note) as the host's post_key. Cheap: rebuilt only when the
        grid's or its labels' seq moved"""
        host = self.surface_host
        if host is None:
            return []
        try:
            snap = host.snapshot(self.surface_snap)
        except Exception as e:
            logging.debug(f"norns {self.instance} surface => {e}")
            return [self.surface_cache[1]] if self.surface_cache else []
        self.surface_snap = snap
        grid = snap.get("grid") or {}
        cols, rows = int(grid.get("cols") or 0), int(grid.get("rows") or 0)
        if cols <= 0 or rows <= 0:
            self.surface_cache = None
            return []
        labels = snap.get("labels") or {}
        gen = (grid.get("seq"), labels.get("seq"), cols, rows)
        if self.surface_cache is None or self.surface_cache[0] != gen:
            levels = [int(grid["levels"][y][x]) for y in range(rows) for x in range(cols)]
            script = labels.get("script") or os.path.splitext(os.path.basename(self.script or ""))[0] or "norns"
            section = {"id": "grid", "name": "GRID", "kind": "pads", "pads": f"norns {script}",
                       "columns": cols, "rows": rows, "levels": levels, "hue": None,
                       "notes": [self.grid_note(x, y) for y in range(rows) for x in range(cols)],
                       "gen": hash(gen) & 0xFFFFFFFF, "press": self.surface_press}
            self.surface_cache = (gen, section)
        return [self.surface_cache[1]]

    def surface_press(self, x, y, on):
        """A pad without a note (the controller's driver thread): the host's key, at once"""
        host = self.surface_host
        if host is not None:
            try:
                host.post_key(x, y, bool(on))
            except Exception as e:
                logging.debug(f"norns {self.instance} key {x},{y} => {e}")

    def surface_shown(self, processor, section_id, on):
        """A controller shows the grid section (its pad mode) or no more: its notes routed to its "grid in" port"""
        if section_id != "grid" or bool(on) == self.grid_shown:
            return
        self.grid_shown = bool(on)
        try:
            import zynautoconnect
            zynautoconnect.request_midi_connect(True)
        except Exception as e:
            logging.debug(f"norns: autoconnect => {e}")

    def get_midi_port_routes(self):
        """For zynautoconnect: the controllers' pad notes (host_out) into this norns' "grid in" while one
        shows the grid section"""
        if not self.grid_shown or self.instance is None:
            return []
        return [(self.HOST_OUT, "port", f"{self.instance_name('matron-midi', self.instance)}:{self.GRID_IN}")]

    def has_audio_inputs(self):
        return True                             # (crone's inputs: scripts process the chain's audio too)

    def add_processor(self, processor):
        super().add_processor(processor)
        processor.jackname = self.crone         # (the audio: crone's ports; the MIDI is the engine's)
        # The script of the chain's entry ("NR/<folder>", zynthian_lv2.add_norns_script_engines), at once
        fpath = (processor.eng_info or {}).get("PRESET")
        if fpath:
            processor.auto_save_bank = True     # (its PSETs: no bank to pick when saving)
            processor.get_bank_list()
            if processor.bank_list:
                processor.set_bank_by_info(processor.bank_list[0])
            processor.load_preset_list()
            if processor.preset_list and not processor.preset_info:
                processor.set_preset(processor.preset_list[0])

    # ---------------------------------------------------------------------------
    # The scripts as engine entries: one chain, one script
    # ---------------------------------------------------------------------------

    @classmethod
    def script_description(cls, fpath, lines=4):
        """A script's leading comment lines ("-- name / -- what it does"), as norns shows them"""
        out = []
        try:
            with open(fpath, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line.startswith("--"):
                        if out or line:
                            break
                        continue
                    text = line.lstrip("-").strip()
                    if text and not text.startswith(("[[", "]]")):
                        out.append(text)
                    if len(out) >= lines:
                        break
        except OSError:
            return ""
        return " / ".join(out)

    # norns-ease's catalog of the community's scripts (linux/community/catalog.json, installed by the norns
    # package, format 1: fields only added): "categories" (curated, in order: the sidebar), projects [{folder,
    # description, author, tags, categories (the tags merged), kind ("script", "mod", "nb voice"), needs
    # {projects (required), optional (used if installed), hardware}}]: the entries' categories and info
    CATALOG_PATHS = ("/usr/share/norns/catalog.json",)
    MOD_KINDS = ("mod", "nb voice")
    _catalog = (None, {}, [])                   # (path and mtime read, {folder: project}, the categories)

    @classmethod
    def _read_catalog(cls):
        for path in cls.CATALOG_PATHS:
            try:
                mtime = os.stat(path).st_mtime_ns
            except OSError:
                continue
            if cls._catalog[0] != (path, mtime):
                try:
                    with open(path, encoding="utf-8") as f:
                        data = json.load(f)
                    projects = {p["folder"]: p for p in data.get("projects") or [] if p.get("folder") and p.get("kind")}
                    cls._catalog = ((path, mtime), projects, [str(c) for c in data.get("categories") or []])
                except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
                    logging.warning(f"norns catalog {path}: {e}")
                    cls._catalog = ((path, mtime), {}, [])
            return cls._catalog
        return (None, {}, [])

    @classmethod
    def catalog(cls):
        """{folder: project} of the catalog ({} without one; the gone repositories, without a kind, left
        out), read again when the file changed"""
        return cls._read_catalog()[1]

    @classmethod
    def catalog_categories(cls):
        """The catalog's categories, in its order (the sidebar's)"""
        return cls._read_catalog()[2]

    @classmethod
    def script_info(cls, name, fallback=""):
        """A script's catalog entry as an engine's info: (description, categories). The description: the
        catalog's text and author, the mods it needs and can use (its needs whose project is a mod or an
        nb voice), the hardware it wants, its tags; without an entry the script's own comment lines
        (fallback) and no categories (only "All")"""
        catalog = cls.catalog()
        p = catalog.get(name)
        if p is None:
            return fallback, []
        needs = p.get("needs") or {}

        def mods(key):
            return [n for n in needs.get(key) or [] if (catalog.get(n) or {}).get("kind") in cls.MOD_KINDS]
        lines = [p.get("description") or fallback]
        if p.get("author"):
            lines[0] += f" (by {p['author']})"
        required, optional = mods("projects"), mods("optional")
        if required:
            lines.append("Requires the mods: " + ", ".join(required))
        if optional:
            lines.append("Can use the mods: " + ", ".join(optional))
        if needs.get("hardware"):
            lines.append("Hardware: " + ", ".join(needs["hardware"]))
        tags = [str(t) for t in p.get("tags") or []]
        if tags:
            lines.append("Tags: " + ", ".join(tags))
        return "\n".join(line for line in lines if line), [str(c) for c in p.get("categories") or []]

    # The scripts and mods packages install (norns-community-scripts / -mods, grid_labels): norns-run links
    # them into dust/code when a norns starts; the engine list needs them before any norns ran
    SHARE_DIRS = ("/usr/share/norns/mods", "/usr/share/norns/scripts")

    @classmethod
    def link_packaged(cls):
        """As norns-run does at its start: the packaged mods and scripts linked into the home's dust/code
        unless something of that name is there; links into them whose package went removed"""
        code = f"{cls.home_dir}/dust/code"
        try:
            for sub in ("code", "data", "audio"):
                os.makedirs(f"{cls.home_dir}/dust/{sub}", exist_ok=True)
            for name in os.listdir(code):
                link = f"{code}/{name}"
                if os.path.islink(link) and not os.path.exists(link) and \
                        any(os.readlink(link).startswith(d + "/") for d in cls.SHARE_DIRS):
                    os.remove(link)
            for share in cls.SHARE_DIRS:
                try:
                    names = os.listdir(share)
                except OSError:
                    continue
                for name in names:
                    target, link = f"{share}/{name}", f"{code}/{name}"
                    if os.path.isdir(target) and not os.path.lexists(link):
                        os.symlink(target, link)
        except OSError as e:
            logging.warning(f"norns: linking the packaged scripts into {code}: {e}")

    @classmethod
    def get_script_entries(cls):
        """One engine list entry per installed script, each folder's main one (<folder>.lua, else
        its only script) in the norns home's dust/code: [(key "NR/<folder>", title, description,
        path, tags)], by name; description and tags from the catalog (script_info). The packaged scripts
        first linked in (link_packaged)"""
        cls.link_packaged()
        code = f"{cls.home_dir}/dust/code"
        out = []
        try:
            names = sorted(os.listdir(code), key=str.lower)
        except OSError:
            return out
        for name in names:
            folder = f"{code}/{name}"
            try:
                scripts = sorted(f for f in os.listdir(folder) if f.endswith(".lua"))
            except OSError:
                continue
            main = f"{name}.lua" if f"{name}.lua" in scripts else (scripts[0] if len(scripts) == 1 else None)
            if main is None:
                continue
            fpath = f"{folder}/{main}"
            if (cls.catalog().get(name) or {}).get("kind") in cls.MOD_KINDS:
                continue                        # (a mod or an nb voice: not a script of its own)
            descr, tags = cls.script_info(name, cls.script_description(fpath))
            out.append((f"NR/{name}", name, descr, fpath, tags))
        return out

    # ---------------------------------------------------------------------------
    # Bank Management: the folders in dust/code
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        fpath = ((processor.eng_info if processor is not None else None) or {}).get("PRESET")
        if fpath:                               # (a script's own chain: only its folder)
            folder = os.path.dirname(fpath)
            name = os.path.basename(folder)
            return [[folder, 0, name, "_", name]]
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
    # Preset Management: a script's chain, its PSETs (norns' parameter sets: dust/data/<script>/
    # <script>-NN.pset, its first line "-- <name>"); the script itself first, with its defaults.
    # Without an entry's script ("NR"): a folder's scripts
    # ---------------------------------------------------------------------------

    PSET = ".pset"

    def pset_dir(self, script):
        """norns' data folder of a script (norns.state.data: dust/data/<script's name>/)"""
        return f"{self.home_dir}/dust/data/{os.path.splitext(os.path.basename(script))[0]}"

    def pset_files(self, script):
        """[(number, name, path)] of a script's PSETs, by number"""
        d = self.pset_dir(script)
        short = os.path.splitext(os.path.basename(script))[0]
        out = []
        try:
            files = os.listdir(d)
        except OSError:
            return out
        for f in files:
            if not (f.startswith(f"{short}-") and f.endswith(self.PSET)):
                continue
            try:
                n = int(f[len(short) + 1:-len(self.PSET)])
            except ValueError:
                continue
            name = ""
            try:
                with open(f"{d}/{f}", encoding="utf-8", errors="replace") as fh:
                    first = fh.readline().strip()
                if first.startswith("--"):
                    name = first[2:].strip()
            except OSError:
                pass
            out.append((n, name or f"pset {n:02d}", f"{d}/{f}"))
        return sorted(out)

    def get_preset_list(self, bank, processor=None):
        fpath = ((processor.eng_info if processor is not None else None) or {}).get("PRESET")
        if fpath:                               # (a script's own chain: the script, then its PSETs)
            f = os.path.basename(fpath)
            presets = [[fpath, 0, f[:-4], f]]
            for i, (n, name, path) in enumerate(self.pset_files(fpath), 1):
                presets.append([path, i, name, n])
            return presets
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

    def script_runs(self, path):
        """norns runs this script now (its SCRP block: any state but none)"""
        running = self.shm.read_script() if self.shm.ready() else None
        return running is not None and (running["path"] == self.norns_path(path) or running["real_path"] == path)

    def set_preset(self, processor, preset, preload=False):
        """The script itself (loaded again: its defaults) or one of its PSETs (params:read once it
        runs), at once when norns is ready, else as soon as it is (poll). In a state restore (a ZS3 or a
        snapshot: processor.set_state_flag) of the script that runs already: nothing loaded nor read, the
        restore's own values follow (set_processor_state, the controllers): a ZS3 switches values, it
        doesn't start the script again"""
        path = preset[0]
        script = (getattr(processor, "eng_info", None) or {}).get("PRESET") or self.script
        target = script if path.endswith(self.PSET) else path
        if getattr(processor, "set_state_flag", False) and target and target == self.script and self.script_runs(target):
            if path.endswith(self.PSET):
                self.pset = preset[3] if isinstance(preset[3], int) else None
                self.pset_sent = (self.shm.instance_id, self.script, self.pset)   # (its values come with the restore)
            return True
        if path.endswith(self.PSET):
            if script != self.script:
                self.script, self.script_sent = script, None
            self.pset = preset[3] if isinstance(preset[3], int) else None
            self.pset_sent = None               # (a pick reads it, also again)
            self.load_script()
            self.apply_pending()
            return True
        self.script = path
        self.pset = None
        self.script_sent = None
        if self.script_runs(path):
            self.lua(f'norns.script.load("{self.lua_str(self.norns_path(path))}")')    # (again: its defaults)
            self.script_sent = (self.shm.instance_id, path)
        self.load_script()
        return True

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].endswith(self.PSET)

    def preset_exists(self, bank_info, preset_name):
        return self.script is not None and any(name == preset_name for _n, name, _p in self.pset_files(self.script))

    def save_preset(self, bank, preset_name):
        """A PSET of the running script (params:write: the file norns' menu lists too), over the one of
        that name, else the next number; its path, None when norns didn't write it"""
        if not self.script or not self.script_running():
            logging.error("norns: no PSET saved, the script doesn't run")
            return None
        psets = self.pset_files(self.script)
        n = next((n for n, name, _p in psets if name == preset_name), max((n for n, _x, _p in psets), default=0) + 1)
        short = os.path.splitext(os.path.basename(self.script))[0]
        path = f"{self.pset_dir(self.script)}/{short}-{n:02d}{self.PSET}"
        before = os.stat(path).st_mtime_ns if os.path.exists(path) else None
        if not self.lua(f'params:write({n}, "{self.lua_str(preset_name)}")'):
            return None
        for _ in range(30):
            if os.path.exists(path) and os.stat(path).st_mtime_ns != before:
                self.pset = n
                self.pset_sent = (self.shm.instance_id, self.script, n)    # (norns has these values)
                return path
            time.sleep(0.1)
        logging.error(f"norns: the PSET {path} wasn't written")
        return None

    def rename_preset(self, bank, preset, new_preset_name):
        """A PSET's name: its first line"""
        if not self.is_preset_user(preset):
            return
        try:
            with open(preset[0], encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
            if lines and lines[0].startswith("--"):
                lines[0] = f"-- {new_preset_name}"
            else:
                lines.insert(0, f"-- {new_preset_name}")
            with open(preset[0], "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except OSError as e:
            logging.error(f"norns: can't rename the PSET {preset[0]}: {e}")

    def delete_preset(self, bank, preset):
        """A PSET's file removed; the presets left (the script's own entry stays)"""
        if self.is_preset_user(preset):
            try:
                os.unlink(preset[0])
            except OSError as e:
                logging.error(f"norns: can't delete the PSET {preset[0]}: {e}")
        return 1 + len(self.pset_files(self.script)) if self.script else 1

    def script_running(self):
        """The wanted script runs (norns' SCRP block)"""
        running = self.shm.read_script() if self.shm.ready() else None
        return (running is not None and running["state"] == zynthian_norns_shm.SCRIPT_RUNNING
                and (running["path"] == self.norns_path(self.script) or running["real_path"] == self.script))

    def load_script(self):
        """Loads the wanted script when norns is ready (a script loaded during norns' startup is cleared
        by it) and runs another one (its own last script, or none): once per norns start, so a script
        that fails isn't loaded again and again"""
        if not self.shm.ready():
            return
        self.set_clock_source()
        if not self.script:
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

    CLOCK_HOST = 5                  # norns' clock_source option "host": JACK transport (1 internal, 2 midi, 3 link, 4 crow)

    def set_clock_source(self):
        """norns' clock follows zynthian's: its clock source "host" (JACK transport, zynseq the timebase
        master: tempo, position, start / stop to the script's clock.transport), set once per norns start
        (a system parameter in norns' system.state, shared by the instances; set again to be sure).
        zynthian sends no MIDI clock to norns' MIDI port (only to the clock outputs chosen)"""
        if self.clock_set == self.shm.instance_id:
            return
        if self.lua(f"params:set(\"clock_source\", {self.CLOCK_HOST})"):
            self.clock_set = self.shm.instance_id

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
            self.clock_set = None
            zynthian_engine.start(self)

    # ---------------------------------------------------------------------------
    # The chain's mods
    # ---------------------------------------------------------------------------

    def mods_path(self, own=False):
        """dust/data/system.mods: the home's shared list, own: this norns' (system.mods.<N>)"""
        path = f"{self.home_dir}/dust/data/system.mods"
        return f"{path}.{self.instance or 0}" if own else path

    @staticmethod
    def read_mods(path):
        """A mods file's names (norns' tabutil.save of a list), [] without one"""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return re.findall(r'"([^"]+)"', f.read())
        except OSError:
            return []

    def forget_own_mods(self):
        """A system.mods.<N> of an earlier chain on this instance isn't this chain's"""
        try:
            os.unlink(self.mods_path(own=True))
        except OSError:
            pass
        self.mods_seen = None

    def current_mods(self):
        """The chain's mods: norns' own list as SYSTEM > MODS saved it, else the list it started with"""
        path = self.mods_path(own=True)
        return self.read_mods(path) if os.path.exists(path) else list(self.mods)

    def mods_changed(self):
        """SYSTEM > MODS saved another list (system.mods.<N> changed): the chain's from now on, loaded at
        norns' next start (mods_restart: the processor's options offer it)"""
        path = self.mods_path(own=True)
        try:
            mtime = os.stat(path).st_mtime_ns
        except OSError:
            return
        if mtime == self.mods_seen:
            return
        self.mods_seen = mtime
        self.mods = self.read_mods(path)
        restart = self.mods != self.mods_loaded
        if restart != self.mods_restart:
            self.mods_restart = restart
            logging.info(f"norns {self.instance}: mods {self.mods} (loaded at its next start)")

    def restart_norns(self, mods=None):
        """norns again with the chain's mods (or these): its process restarts on the same server; the
        chosen script loads again once it is ready"""
        if mods is not None:
            self.mods = list(mods)
        self.command_env["NORNS_MODS"] = ",".join(self.mods)
        if self.proc is None or self.instance is None:
            self.mods_loaded = list(self.mods)
            return
        logging.info(f"norns {self.instance}: restarting with the mods {self.mods}")
        self.ws_close()
        zynthian_engine.stop(self)
        self.forget_own_mods()
        self.script_sent = None
        self.clock_set = None
        self.mods_loaded = list(self.mods)
        self.mods_restart = False
        zynthian_engine.start(self)

    def get_menu_entries(self, processor):
        """Entries of the processor's options (zynqt/screens/processor_options.py): (title, callback, info)"""
        mods = ", ".join(self.mods) or "none"
        out = [(f"Mods: {mods}", None, "The mods of this chain's norns, saved with the chain. Change them in "
                                      "norns' SYSTEM > MODS; they load when norns starts.")]
        if self.mods_restart:
            out.append(("Restart norns (load the mods)", self.restart_norns,
                        "The mods changed in norns' menu: they load when norns starts again. The script loads "
                        "again too."))
        return out

    def poll(self):
        self.check_server()
        self.plug_devices()
        self.mods_changed()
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
        if self.records:
            self.apply_pending()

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
    # norns' own parameters every norns has, shown after the script's (their groups, as norns names them;
    # not the MIDI clock ports, link, crow's clock, monitoring), each page "norns · <group>"
    SYSTEM_GROUPS = ("LEVELS", "REVERB", "COMPRESSOR", "SOFTCUT", "CLOCK")
    SYSTEM_PREFIX = "norns · "

    def sections(self, params, system_groups=()):
        """Each parameter's section name: norns' separators and groups aren't records, so a gap in the
        parameters' index is where one began. A section norns names (its separator's or group's name) keeps
        it (numbered when it comes again); an unnamed one is named after its parameters' common prefix
        ("1vol", "1pan" -> "<script> 1"), else the script's name (numbered from the second such section).
        A group named as one of norns' own (system_groups) is unnamed: a script section right after
        norns' parameters gets the last one's group in the layout (molly_the_poly's first: "crow")"""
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
            if group.strip().lower() not in self.UNNAMED and group not in system_groups:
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
        of their section (four a page); after them norns' own of SYSTEM_GROUPS ("norns · levels", ...)"""
        records = {}
        shown = []
        mine = [p for p in params if p["owner"] == "script"]
        names = self.sections(mine, {p["group"] for p in params if p["owner"] != "script"})
        system = [(i, p) for i, p in enumerate(params) if p["owner"] != "script" and p["group"] in self.SYSTEM_GROUPS]
        for i, p in [(i, p) for i, p in enumerate(params) if p["owner"] == "script"] + system:
            if p["type"] not in self.SHOWN_TYPES or not p["id"]:
                continue
            if p["id"] in records:
                continue
            records[p["id"]] = i
            section = names.get(id(p)) if p["owner"] == "script" else self.SYSTEM_PREFIX + p["group"].lower()
            shown.append(dict(p, section=section))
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
        logging.info(f"norns: {len(shown)} parameters (the script's, then norns' own) as controllers, {len(screens)} pages")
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
        self.values_t = time.monotonic()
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

    # A snapshot's parameter values: the script's parameters exist only once norns runs it (after the
    # snapshot set the processor's controllers: "not restored"), so the engine keeps them itself

    def get_processor_state(self, processor):
        """The script's parameter values (processor.get_state's engine_state): its controllers'; and the
        chain's mods"""
        state = {"mods": self.current_mods()}
        if not self.script or not self.records:
            return state
        params = {}
        for sym in self.records:
            zctrl = processor.controllers_dict.get(sym)
            if zctrl is not None and not zctrl.is_trigger:
                params[sym] = zctrl.value
        return dict(state, script=self.norns_path(self.script), params=params)

    def set_processor_state(self, processor, state):
        """A snapshot's values, sent to norns once its script runs with its parameters (apply_pending);
        its mods: norns restarts with them when they aren't the ones it started with"""
        if not isinstance(state, dict):
            return
        params = state.get("params")
        self.restore = (state.get("script"), dict(params)) if params else None
        mods = state.get("mods")
        if isinstance(mods, list) and [str(m) for m in mods] != self.mods_loaded:
            self.restart_norns([str(m) for m in mods])

    def missing_controllers_hint(self, processor, symbols, state=None):
        """Why a snapshot's controllers aren't there yet (the processor's log line)"""
        if self.restore is not None:
            return "the script's parameters, not published yet: set when the script runs"
        return None

    SETTLE_S = 1.0          # norns' values unchanged this long: the script's init is done

    def apply_pending(self):
        """Once the wanted script runs with its parameters and has settled (its values unchanged for
        SETTLE_S: a script's init may still load things, setting its parameters, from a clock: amenbreak
        its samples, and its parameters' actions set in the middle of it stopped its loading): its PSET
        (params:read), then a snapshot's values that differ from norns' (params:set; a snapshot saved
        with another script: dropped), as one Lua chunk (in that order); the PSET once per norns start"""
        if self.restore is not None and (not self.script or self.restore[0] != self.norns_path(self.script)):
            self.restore = None
        want_pset = self.pset is not None and self.pset_sent != (self.shm.instance_id, self.script, self.pset)
        if not (want_pset or self.restore is not None) or not self.records or not self.script_running():
            return
        if time.monotonic() - self.values_t < self.SETTLE_S:
            return
        lines = []
        if want_pset:
            lines.append(f"params:read({int(self.pset)})")
        n = 0
        if self.restore is not None:
            for sym, value in self.restore[1].items():
                if sym in self.records:
                    step = self.steps.get(sym)
                    value = round(float(value) / step) * step if step else float(value)
                    now = self.texts.get(sym)
                    if not want_pset and now is not None and abs(now[0] - value) < 1e-6:
                        continue            # (norns has it already: not set again)
                    lines.append(f'params:set("{self.lua_str(sym)}", {round(value, 9)!r})')
                    n += 1
        if not lines:
            self.restore = None
            return
        if self.lua("\n".join(lines)):
            if want_pset:
                self.pset_sent = (self.shm.instance_id, self.script, self.pset)
            if self.restore is not None:
                logging.info(f"norns {self.instance}: {n} parameters of the snapshot restored")
            self.restore = None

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
