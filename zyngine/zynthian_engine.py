# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine)
#
# zynthian_engine is the base class for the Zynthian Synth Engine
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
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
import shutil
import subprocess
import re
import json
import glob
import copy
import logging
import signal
import pexpect
import fnmatch
import pyliblo3 as liblo
from threading import Thread
from time import sleep, monotonic

import zynconf
import zynautoconnect
import zyngine.zynthian_controller as zynthian_controller
from zyngine.zynthian_engine_prefs import engine_prefs
from zyngine.zynthian_pty_drain import pty_drain, pty_owner, stop_pty_drain

# --------------------------------------------------------------------------------
# Ending engine processes
# --------------------------------------------------------------------------------

PROC_STOP_TIMEOUT = 5.0  # Seconds an engine's process gets to end before SIGKILL
PROC_KILL_TIMEOUT = 2.0  # Seconds after SIGKILL before the reaping goes to a background thread


def _proc_ended(proc):
    """Whether the process (pexpect.spawn or subprocess.Popen) has ended; reaps it if so (non-blocking)"""
    if isinstance(proc, subprocess.Popen):
        return proc.poll() is not None
    try:
        return not proc.isalive()
    except pexpect.ExceptionPexpect:
        return True  # No child process any more (reaped elsewhere)


def _proc_wait(proc, timeout):
    """Wait up to timeout seconds for the process to end and reap it. A pexpect process's output
    is read meanwhile: a child blocked writing to a full pty would never end."""
    deadline = monotonic() + timeout
    while not _proc_ended(proc):
        remaining = deadline - monotonic()
        if remaining <= 0:
            return False
        if isinstance(proc, subprocess.Popen):
            try:
                proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                return False
        elif not proc.flag_eof:
            try:
                proc.read_nonblocking(4096, timeout=min(remaining, 0.02))
            except (pexpect.TIMEOUT, pexpect.EOF):
                pass
            except Exception:
                sleep(min(remaining, 0.01))
        else:
            sleep(min(remaining, 0.01))
    return True


def _proc_close(proc):
    """Close a pexpect process's pty (the process has been reaped)"""
    if not isinstance(proc, subprocess.Popen):
        try:
            proc.ptyproc.delayafterclose = 0
            proc.close(force=False)
        except Exception as e:
            logging.debug(f"Can't close the pty of process {proc.pid} => {e}")


def end_process(proc, name, grace=0.0, timeout=PROC_STOP_TIMEOUT, signals=True):
    """End an engine's process and reap it, in bounded time: no zombie is left and a stop never
    waits forever.

    proc : pexpect.spawn or subprocess.Popen
    name : engine name, for the log
    grace : seconds to wait for the process to end by itself first (it was asked to quit)
    timeout : seconds to wait after asking it to end with signals (pexpect: SIGHUP, SIGCONT,
        SIGINT as pexpect's terminate(), then SIGTERM; Popen: SIGTERM), before SIGKILL
    signals : False for a process that signals don't end, or that may be killed: SIGKILL right
        after the grace (logged as debug, not as a warning)
    Returns True if it ended without SIGKILL. A process that doesn't go away even after SIGKILL
    (e.g. while the kernel writes its core dump) is reaped by a background thread.
    """
    # Its output reader ends first: from here on the pty is read while waiting (_proc_wait) and
    # closed at the end
    stop_pty_drain(proc)
    if grace > 0 and _proc_wait(proc, grace):
        _proc_close(proc)
        return True
    ended = _proc_ended(proc)
    if signals and not ended:
        try:
            if isinstance(proc, subprocess.Popen):
                if proc.poll() is None:
                    proc.terminate()
            else:
                # pexpect's terminate() sends SIGHUP, SIGCONT, SIGINT and checks after each, waiting
                # delayafterterminate (0.1 s) first: 0.3 s for a process that ignores SIGHUP (Pure
                # Data) even when SIGINT ends it at once
                proc.delayafterterminate = 0.02
                if not proc.terminate(force=False) and not _proc_ended(proc):
                    proc.kill(signal.SIGTERM)
            ended = _proc_wait(proc, timeout)
        except Exception as e:
            logging.warning(f"Can't end engine {name} (pid {proc.pid}) => {e}")
    if not ended:
        if signals:
            logging.warning(f"Engine {name} (pid {proc.pid}) didn't end in {grace + timeout:.1f} s. Killing it!")
        else:
            logging.debug(f"Engine {name} (pid {proc.pid}) still running after {grace:.2f} s: killing it")
        try:
            if isinstance(proc, subprocess.Popen):
                proc.kill()
            else:
                proc.kill(signal.SIGKILL)
        except Exception as e:
            logging.warning(f"Can't kill engine {name} (pid {proc.pid}) => {e}")
        if not _proc_wait(proc, PROC_KILL_TIMEOUT):
            logging.warning(f"Engine {name} (pid {proc.pid}) still not gone after SIGKILL: reaping it in the background")

            def reap():
                while not _proc_ended(proc):
                    sleep(0.2)
                _proc_close(proc)
                logging.info(f"Engine {name} (pid {proc.pid}) reaped")
            Thread(target=reap, name=f"reap {name}", daemon=True).start()
            return False
    _proc_close(proc)
    return ended


# --------------------------------------------------------------------------------
# Basic Engine Class: Spawn a process & manage IPC communication using pexpect
# --------------------------------------------------------------------------------


class zynthian_basic_engine:

    # ---------------------------------------------------------------------------
    # Data dirs
    # ---------------------------------------------------------------------------

    ui_dir = zynthian_paths.ui_dir
    config_dir = zynthian_paths.config_dir
    data_dir = zynthian_paths.data_dir
    my_data_dir = zynthian_paths.my_data_dir
    ex_data_dir = zynthian_paths.ex_data_dir

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, name=None, command=None, prompt=None, cwd=None):
        self.name = name
        self.proc = None
        self.proc_timeout = 30
        self.proc_start_sleep = None
        self.proc_exit = False
        self.command = command
        self.command_env = os.environ.copy()
        # Engines' interactive shells are driven through pexpect. With a terminal type set
        # (from a terminal or a desktop session; ZynthianOS's systemd service has none),
        # readline switches on bracketed paste and prefixes its prompt with "\x1b[?2004h",
        # so the prompt never matches (fluidsynth timed out on postmarketOS).
        self.command_env['TERM'] = "dumb"
        self.command_prompt = prompt
        self.command_cwd = cwd
        self.ignore_not_on_gui = False

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        if not self.proc:
            logging.info("Starting Engine {}".format(self.name))
            try:
                logging.debug("Command: {}".format(self.command))

                self.proc_exit = False

                # Turns out that environment's PWD is not set automatically
                # when cwd is specified for pexpect.spawn(), so do it here.
                if self.command_cwd:
                    self.command_env['PWD'] = self.command_cwd

                # Setting cwd is because we've set PWD above. Some engines doesn't
                # care about the process's cwd, but it is more consistent to set
                # cwd when PWD has been set.
                self.proc = pexpect.spawn(self.command, timeout=self.proc_timeout,
                                          env=self.command_env, cwd=self.command_cwd)
                self.proc.delaybeforesend = 0
                output = self.proc_get_output()
                self.proc_start_drain()

                if self.proc_start_sleep:
                    sleep(self.proc_start_sleep)

                return output

            except Exception as err:
                logging.error(
                    "Can't start engine {} => {}".format(self.name, err))
                # Started but no prompt (timeout): its output must still be read
                self.proc_start_drain()

    def stop(self):
        if self.proc:
            try:
                logging.info("Stopping Engine " + self.name)
                self.proc_exit = True
                end_process(self.proc, self.name)
            except Exception as err:
                logging.error("Can't stop engine {} => {}".format(self.name, err))
            self.proc = None

    def proc_start_drain(self):
        """Read the process's output from now on whenever no command waits for its response: a
        process blocked writing to its full pty can block the JACK server (see zynthian_pty_drain)"""
        if self.proc and not getattr(self.proc, "zyn_drain", None):
            pty_drain(self.proc, self.name, ending=lambda: self.proc_exit)

    def proc_io(self):
        """Context for sending a command and reading its response from the pty: the output
        reader doesn't take the response meanwhile"""
        return pty_owner(self.proc)

    def proc_get_output(self):
        if self.command_prompt:
            self.proc.expect(self.command_prompt)
            return self.proc.before.decode()
        else:
            # logging.info("Command Prompt is not defined.")
            return None

    def proc_cmd(self, cmd):
        if self.proc:
            try:
                # logging.debug("proc command: "+cmd)
                with self.proc_io():
                    self.proc.sendline(cmd)
                    out = self.proc_get_output()
                # logging.debug("proc output:\n{}".format(out))
            except Exception as err:
                out = ""
                logging.error("Can't exec engine command: {} => {}".format(cmd, err))
            return out


# ------------------------------------------------------------------------------
# Synth Engine Base Class
# ------------------------------------------------------------------------------


class zynthian_engine(zynthian_basic_engine):

    # ---------------------------------------------------------------------------
    # Default Controllers & Screens
    # ---------------------------------------------------------------------------

    # Standard MIDI Controllers
    _ctrls = []

    # Controller Screens
    _ctrl_screens = []

    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    preset_fexts = []
    root_bank_dirs = []

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None):
        super().__init__()
        self.state_manager = state_manager
        # state_manager is None for API instances, e.g. the alsa_mixer instance used by webconf
        self.chain_manager = state_manager.chain_manager if state_manager else None

        self.custom_gui_fpath = None
        self.custom_gui_help_fpath = None  # Help page (HTML) for the custom GUI, if any

        self.type = "MIDI Synth"
        self.nickname = ""
        self.jackname = ""

        self.processors = []

        self.options = {
            'midi_chan': True,
            'replace': True,
            'ctrl_fb': False
        }

        self.osc_proto = liblo.UDP
        self.osc_target = None
        self.osc_target_port = None
        self.osc_server = None
        self.osc_server_port = None
        self.osc_server_url = None

        self.allow_preset_preload = True
        self.preset_favs = None
        self.preset_favs_fpath = None
        self.show_favs_bank = True
        self.monitors_dict = {}

    def reset(self):
        pass
        # TODO: OSC, IPC, ...

    def get_jackname(self):
        return self.jackname

    def has_audio_inputs(self):
        """True if the engine's processors take audio (real audio: not CV). A synth slot's processor
        with audio inputs gets its chain's audio input (zynthian_chain.synth_takes_audio, docs/
        architecture.md "Synths with audio inputs"). Engines that know their ports say so (jalv: the
        LV2 description); the others: False"""
        return False

    def config_remote_display(self):
        if 'ZYNTHIAN_X11_SSH' in os.environ and 'SSH_CLIENT' in os.environ and 'DISPLAY' in os.environ:
            return True
        # VNC disabled (webconf's "Enable VNC", off on the desktop), or no systemd (e.g. OpenRC on
        # postmarketOS) and so no zynthian VNC service: no need to ask systemctl
        elif os.environ.get("ZYNTHIAN_VNCSERVER_ENABLED", "0") == "0" or not shutil.which("systemctl"):
            return False
        elif subprocess.run(["systemctl", "-q", "is-active", "vncserver1"]).returncode:
            return False
        else:
            self.command_env['DISPLAY'] = ':1'
            return True

    # ---------------------------------------------------------------------------
    # Custom GUI widgets
    # ---------------------------------------------------------------------------

    # A new chain of this engine (the add-chain flow) starts wired to the physical inputs where its
    # chain type does (an audio thru chain: Special, Audio Effect). False: no audio input until the
    # user picks one in the chain options (an engine that passes its input to its output: on a
    # laptop, the microphones would feed back from the speakers)
    auto_audio_input = True

    # The engine picker's view for replacing a processor of this engine (Add chain's section of its
    # entries, e.g. "norns"); None: the processor's type
    picker_type = None

    # ---- A chain's special mode on a remote surface (docs/remote-surface.md) -----------------------
    # An engine with one (has_remote_mode) shows its own screen there as a display list ("ND" format,
    # zyngui/zynthian_norns_dlist.py) and takes the surface's encoders and keys; its grid surface host
    # (surface_host, ease-mpe's GridHost) gives the arc

    has_remote_mode = False

    def remote_screen_generation(self):
        """The generation of the engine's screen (cheap: to see whether it moved), None: none (yet)"""
        return None

    def remote_screen(self):
        """The engine's screen as a display list: (generation, bytes), None: none (yet)"""
        return None

    def remote_enc(self, n, delta):
        """The remote surface's encoder n (1-3) turned by delta detents"""

    def remote_key(self, n, z):
        """The remote surface's key n (1-3) down (z 1) or up (0)"""

    def get_loading(self, processor=None):
        """What the engine is still loading after it started (a UI shows it without blocking): a short
        text ("starting SuperCollider", "loading cranes"), or None when it is ready. Engines that load
        in their start / add_processor (the busy overlay covers those) return None"""
        return None

    def get_pref_key(self):
        """Key of this engine in the engine preferences (zynthian_engine_prefs), the same for all its instances"""
        return type(self).__name__

    def get_custom_gui_allow(self):
        """True if the custom GUI widget is used: a global preference of the engine, saved in the config directory"""
        return engine_prefs.get(self.get_pref_key(), "custom_gui_allow", engine_prefs.defaults.get("custom_gui_allow", True))

    def set_custom_gui_allow(self, v):
        engine_prefs.set(self.get_pref_key(), "custom_gui_allow", bool(v))

    def toggle_custom_gui_allow(self):
        self.set_custom_gui_allow(not self.get_custom_gui_allow())

    def get_custom_gui_fullscreen(self):
        """True if the custom GUI widget uses the whole screen, hiding the controllers sidebar: a global
        preference of the engine, saved in the config directory"""
        return engine_prefs.get(self.get_pref_key(), "custom_gui_fullscreen", False)

    def set_custom_gui_fullscreen(self, v):
        engine_prefs.set(self.get_pref_key(), "custom_gui_fullscreen", bool(v))

    def toggle_custom_gui_fullscreen(self):
        self.set_custom_gui_fullscreen(not self.get_custom_gui_fullscreen())

    def get_custom_gui_widgets(self):
        """The custom GUI widgets available for this engine: a list of dicts {'uri', 'label', 'fpath', 'help', ...},
        the default one first. Engines with a single widget return an empty list: there is nothing to choose."""
        return []

    def get_custom_gui_widget(self):
        """URI of the widget in use: the one chosen by the user (a global preference of the engine) if it is still
        available, else the first one. None if the engine has no choice of widgets."""
        widgets = self.get_custom_gui_widgets()
        if not widgets:
            return None
        uri = engine_prefs.get(self.get_pref_key(), "custom_gui_widget")
        for widget in widgets:
            if widget['uri'] == uri:
                return uri
        return widgets[0]['uri']

    def set_custom_gui_widget(self, uri):
        """Choose the widget in use. The choice is saved, so a widget installed later doesn't replace it"""
        widgets = self.get_custom_gui_widgets()
        if not any(widget['uri'] == uri for widget in widgets):
            return False
        engine_prefs.set(self.get_pref_key(), "custom_gui_widget", uri)
        return True

    # ---------------------------------------------------------------------------
    # Surface sections (pads and encoders a control surface shows next to the parameter pages)
    # ---------------------------------------------------------------------------

    def get_surface_sections(self, processor=None):
        """The pads and encoders a control surface shows for a processor of this engine, after its
        parameter pages (DrivenByMoss's host pages, zyngine/ctrldev/dbm_zynthian/host_page.py): a
        list of dicts, each with "id", "name", "kind" and "gen" (a section dict stays the same
        object while its gen doesn't move; the consumers poll this at the surface's rate, so it
        must be cheap), and by kind:

        - "pads": "columns", "rows", "press": f(x, y, on) (momentary: both edges), and either
          "levels" (0-15 per pad, row-major) with "hue" (an RGB tuple, "#rrggbb", or None: white)
          or "colors" (an RGB per pad, row-major);
        - "encoders": "items", each {"name", "value" (0..1), "leds" (optional: 64 levels, a ring),
          "turn": f(delta, unit="detent"|"travel"), "push": f(on)}.

        The callbacks are called from the surface driver's thread: they must not block. None by
        default (an empty list)."""
        return []

    def surface_shown(self, processor, section_id, on):
        """A surface shows a section of get_surface_sections (on) or no longer does (off: another
        page, chain or section, the surface hidden or gone); nothing by default"""
        pass

    # ---------------------------------------------------------------------------
    # Refresh Management
    # ---------------------------------------------------------------------------

    def refresh(self):
        pass

    def get_monitors_dict(self):
        return self.monitors_dict

    def reset_monitors(self):
        self.monitors_dict = {}

    # ---------------------------------------------------------------------------
    # OSC Management
    # ---------------------------------------------------------------------------

    def osc_init(self):
        if self.osc_server is None and self.osc_target_port:
            try:
                self.osc_target = liblo.Address('localhost', self.osc_target_port, self.osc_proto)
                logging.info("OSC target in port {}".format(self.osc_target_port))
                self.osc_server = liblo.ServerThread(None, self.osc_proto, reg_methods=False)
                # self.osc_server = liblo.Server(None, self.osc_proto, reg_methods=False)
                self.osc_server_port = self.osc_server.get_port()
                self.osc_server_url = liblo.Address('localhost', self.osc_server_port, self.osc_proto).get_url()
                logging.info("OSC server running in port {}".format(self.osc_server_port))
                self.osc_add_methods()
                self.osc_server.start()
            except liblo.AddressError as err:
                logging.error("OSC Server can't be started ({}). Running without OSC feedback.".format(err))

    def osc_end(self):
        if self.osc_server:
            try:
                self.osc_server.stop()
                self.osc_server.free()
                self.osc_server = None
                logging.info("OSC server stopped")
            except Exception as err:
                logging.error("OSC server can't be stopped => {}".format(err))

    def osc_add_methods(self):
        if self.osc_server:
            self.osc_server.add_method(None, None, self.cb_osc_all)

    def cb_osc_all(self, path, args, types, src):
        logging.info("OSC MESSAGE '{}' from '{}'".format(path, src.url))
        for a, t in zip(args, types):
            logging.debug("argument of type '{}': {}".format(t, a))

    # ---------------------------------------------------------------------------
    # Subproccess Management & IPC
    # ---------------------------------------------------------------------------

    def start(self):
        self.osc_init()
        return super().start()

    def stop(self):
        super().stop()
        self.osc_end()

    # ---------------------------------------------------------------------------
    # Auxiliary functions for bank & preset management
    # ---------------------------------------------------------------------------

    @staticmethod
    def _preset_rule(fexts):
        rules = []
        for ext in fexts:
            rules.append(fnmatch.translate("*." + ext))
        return re.compile("(" + "|".join(rules) + ")", re.IGNORECASE)

    @staticmethod
    def _walk_files(path, depth):
        """The files in path and in its subdirectories down to depth levels (0: path only)"""
        base = path.rstrip(os.sep).count(os.sep)
        for dpath, dnames, fnames in os.walk(path):
            if dpath.rstrip(os.sep).count(os.sep) - base >= depth:
                dnames[:] = []
            for fname in fnames:
                yield os.path.join(dpath, fname)

    @staticmethod
    def find_some_preset_file(path, fexts, recursion=1, depth=None):
        """Whether path holds a file with one of the extensions fexts: in path itself (recursion
        0), in all its subdirectories (recursion), or down to depth levels of subdirectories
        (depth given: external storage, which may be a whole disk)"""
        rerule = zynthian_engine._preset_rule(fexts)
        if depth is not None:
            for item in zynthian_engine._walk_files(path, depth):
                if rerule.match(item):
                    return True
            return False
        # TODO: Support levels of recrsions instead boolean
        if recursion:
            for item in glob.iglob(os.path.join(path, "**"), recursive=True):
                if rerule.match(item):
                    return True
        else:
            for item in glob.iglob(os.path.join(path, "*"), recursive=False):
                if rerule.match(item):
                    return True
        return False

    @staticmethod
    def find_all_preset_files(path, fexts, recursion=1, depth=None):
        """The files in path with one of the extensions fexts, sorted: see find_some_preset_file"""
        rerule = zynthian_engine._preset_rule(fexts)
        res = []
        if depth is not None:
            res = [item for item in zynthian_engine._walk_files(path, depth) if rerule.match(item)]
        # TODO: Support levels of recrsions instead boolean
        elif recursion:
            for item in glob.iglob(os.path.join(path, "**"), recursive=True):
                if rerule.match(item):
                    res.append(item)
        else:
            for item in glob.iglob(os.path.join(path, "*"), recursive=False):
                if rerule.match(item):
                    res.append(item)
        return sorted(res, key=str.casefold)

    @classmethod
    def get_filelist(cls, dpath, fext, include_dirs=False, exclude_empty_dirs=True, info=None):
        files = []
        dirs = []
        if isinstance(dpath, str):
            dpath = [('_', dpath)]
        if isinstance(fext, str):
            fext = [fext]
        i = 0
        for dpd in dpath:
            dp = dpd[1]
            dn = dpd[0]
            try:
                for f in sorted(os.listdir(dp)):
                    if f.startswith('.'):
                        continue
                    path = os.path.join(dp, f)
                    if os.path.isfile(path):
                        parts = os.path.splitext(f)
                        ext = parts[1][1:].lower()
                        if ext in fext:
                            title = str.replace(parts[0], '_', ' ')
                            if dn != '_':
                                title = dn + '/' + title
                            # logging.info("filelist => " + title)
                            row = [os.path.join(dp, f), i, title, dn, f, ext]
                            if info:
                                row.append(info[1])
                            files.append(row)
                            i += 1
                    elif include_dirs and os.path.isdir(path) and (not exclude_empty_dirs or cls.find_some_preset_file(path, fext)):
                        row = [path, i, "> " + f, dn, f]
                        if info:
                            row.append(info[0])
                        dirs.append(row)
                        i += 1
            except Exception as e:
                #logging.warning(f"Can't access directory '{dp}' => {e}")
                pass

        return dirs + files

    @staticmethod
    def get_dirlist(dpath, exclude_empty=True):
        res = []
        if isinstance(dpath, str):
            dpath = [('_', dpath)]
        i = 0
        for dpd in dpath:
            dp = dpd[1]
            dn = dpd[0]
            try:
                for f in sorted(os.listdir(dp)):
                    dpath = os.path.join(dp, f)
                    if not os.path.isdir(dpath) or (exclude_empty and next(os.scandir(dpath), None) is None):
                        continue
                    if not f.startswith('.') and os.path.isdir(dpath):
                        title, ext = os.path.splitext(f)
                        title = str.replace(title, '_', ' ')
                        if dn != '_':
                            title = dn + '/' + title
                        res.append([dpath, i, title, dn, f])
                        i += 1
            except Exception as e:
                # logging.warning("Can't access directory '{}' => {}".format(dp,e))
                pass

        return res

    # Get bank dir list
    @classmethod
    def get_bank_dirlist(cls, fexts=None, root_bank_dirs=None, recursion=1, exclude_empty=True, internal_include_empty=False, info=None):
        if fexts is None:
            fexts = cls.preset_fexts
        if root_bank_dirs is None:
            root_bank_dirs = cls.root_bank_dirs
        return cls.get_dir_file_list(fexts=fexts, root_dirs=root_bank_dirs,
                                     recursion=recursion,
                                     exclude_empty=exclude_empty,
                                     internal_include_empty=internal_include_empty,
                                     dirs_only=True, info=info)

    # Get dir & file list
    @classmethod
    def get_dir_file_list(cls, fexts, root_dirs, recursion=1, exclude_empty=True, internal_include_empty=False, dirs_only=False, info=None):
        if not dirs_only:
            dir_marker = "> "
        else:
            dir_marker = ""

        # Don't overwrite original root_dirs variable!
        root_dirs = copy.copy(root_dirs)
        # Add source marker (SD)
        for i, rd in enumerate(root_dirs):
            root_dirs[i] = ("SD> " + rd[0], rd[1])
        # Add external storage to root_dirs. Searched down to the levels a bank list shows (bank
        # directories and their files, recursion levels below them), not through the whole
        # medium: on a desktop it is any disk mounted in /run/media/$USER (a full walk of a
        # 1 TB disk took 3 s, at every bank list)
        ex_dirs = set()
        for exd in zynconf.get_external_storage_dirs(cls.ex_data_dir):
            if not os.path.isdir(exd):
                continue
            if not exclude_empty or cls.find_some_preset_file(exd, fexts, depth=recursion + 1):
                title = f"USB> {os.path.basename(exd)}"
                root_dirs.insert(0, (title, exd))
                ex_dirs.add(exd)

        # Generate list
        res = []
        for root_dir in root_dirs:
            if not os.path.isdir(root_dir[1]):
                continue
            sres = []
            walk = next(os.walk(root_dir[1]))
            walk[1].sort()
            for dir in walk[1]:
                dpath = walk[0] + "/" + dir
                if root_dir[1] in ex_dirs:
                    found = not exclude_empty or cls.find_some_preset_file(dpath, fexts, depth=recursion)
                else:
                    found = (not exclude_empty or internal_include_empty) or cls.find_some_preset_file(dpath, fexts, recursion)
                if found:
                    title = dir_marker + dir
                    row = [dpath, None, title, None, dir]
                    if info:
                        row.append(info[0])
                    sres.append(row)

            # Add files in root dir
            if not dirs_only:
                sres += cls.get_filelist(root_dir[1], fexts, info=info)

            if len(sres):
                res.append([None, None, root_dir[0], None, None])
                res += sres

        return res

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.processors.append(processor)
        processor.jackname = self.jackname
        zynautoconnect.add_sidechain_ports(self.jackname)
        processor.refresh_controllers()

    def remove_processor(self, processor):
        try:
            self.processors.remove(processor)
            zynautoconnect.remove_sidechain_ports(processor.jackname)
            processor.jackname = None
        except Exception as e:
            logging.error(f"Processor {processor.get_name()} not found in engine's processors list => {e}")

    def get_free_parts(self):
        free_parts = list(range(0, 16))
        for processor in self.processors:
            try:
                free_parts.remove(processor.part_i)
            except:
                pass
        return free_parts

    def get_name(self, processor=None):
        return self.name

    def get_subtitle(self, processor=None):
        """A second line under the processor's name where the name alone says little (a UI's
        chain view: the Qt chain pane): engines whose preset is what the processor does (Anton's
        Lua sources) return it; "" for the others"""
        return ""

    def get_path(self, processor=None):
        return self.name

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        pass

    def get_active_midi_channels(self):
        chans = []
        for processor in self.processors:
            if processor.midi_chan is None:
                return None
            elif 0 <= processor.midi_chan <= 15:
                chans.append(processor.midi_chan)
        return chans

    # ---------------------------------------------------------------------------
    # Bank Management
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        return self.get_bank_dirlist()

    def set_bank(self, processor, bank):
        self.state_manager.zynmidi.set_midi_bank_msb(processor.get_midi_chan(), bank[1])
        return True

    # ---------------------------------------------------------------------------
    # Preset Management
    # ---------------------------------------------------------------------------

    def get_preset_list(self, bank, processor=None):
        logging.info('Getting Preset List for %s: NOT IMPLEMENTED!', self.name)
        return []

    def set_preset(self, processor, preset, preload=False):
        if isinstance(preset[1], int):
            self.state_manager.zynmidi.set_midi_prg(
                processor.get_midi_chan(), preset[1])
        else:
            self.state_manager.zynmidi.set_midi_preset(
                processor.get_midi_chan(), preset[1][0], preset[1][1], preset[1][2])
        return True

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[1][0] == preset2[1][0] and preset1[1][1] == preset2[1][1] and preset1[1][2] == preset2[1][2]:
                return True
            else:
                return False
        except:
            return False

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].startswith(self.my_data_dir)

    def preset_exists(self, bank_info, preset_name):
        logging.error("Not implemented!!!")

    def allow_timer_preload(self, preset_data):
        return True

    # Implement in derived classes to enable features in GUI
    # def save_preset(self, bank_name, preset_name):
    # def delete_preset(self, bank_info, preset_info):
    # def rename_preset(self, bank_info, preset_info, new_name):

    # ---------------------------------------------------------------------------
    # Preset Favorites Management
    # ---------------------------------------------------------------------------

    def toggle_preset_fav(self, processor, preset):
        if self.preset_favs is None:
            self.load_preset_favs()

        try:
            del self.preset_favs[str(preset[0])]
            fav_status = False
        except:
            self.preset_favs[str(preset[0])] = [processor.bank_info, preset]
            fav_status = True

        try:
            with open(self.preset_favs_fpath, 'w') as f:
                json.dump(self.preset_favs, f)
        except Exception as e:
            logging.error("Can't save preset favorites! => {}".format(e))

        return fav_status

    def remove_preset_fav(self, preset):
        if self.preset_favs is None:
            self.load_preset_favs()
        try:
            del self.preset_favs[str(preset[0])]
            with open(self.preset_favs_fpath, 'w') as f:
                json.dump(self.preset_favs, f)
        except:
            pass  # Don't care if preset not in favs

    def get_preset_favs(self, processor):
        if self.preset_favs is None:
            self.load_preset_favs()

        return self.preset_favs

    def is_preset_fav(self, preset):
        if self.preset_favs is None:
            self.load_preset_favs()

        # if str(preset[0]) in [str(item[1][0]) for item in self.preset_favs.values()]:
        if str(preset[0]) in self.preset_favs:
            return True
        else:
            return False

    def load_preset_favs(self):
        if self.nickname:
            fname = self.nickname.replace("/", "_")
            self.preset_favs_fpath = self.my_data_dir + \
                "/preset-favorites/" + fname + ".json"

            try:
                with open(self.preset_favs_fpath) as f:
                    self.preset_favs = json.load(f)
            except:
                self.preset_favs = {}

            # TODO: Remove invalid presets from favourite's list

        else:
            logging.warning(
                "Can't load preset favorites until the engine have a nickname!")

    # ---------------------------------------------------------------------------
    # Controllers Management
    # ---------------------------------------------------------------------------

    def get_ctrl_options(self, ctrl, processor):
        if isinstance(ctrl[1], dict):
            build_from_options = True
            options = copy.copy(ctrl[1])
        else:
            build_from_options = False
            options = {}
            if isinstance(ctrl[1], int) and ctrl[1] > 0:
                options["midi_cc"] = ctrl[1]

        options["processor"] = processor
        options["midi_chan"] = processor.get_midi_chan()
        if build_from_options:
            return options

        # Add extra options depending on array length ...
        #if len(ctrl) > 4 and ctrl[0] no in processor.controllers_dict:
        if len(ctrl) > 4:
            # optional param 4 is graph path
            options['graph_path'] = ctrl[4]
        if len(ctrl) > 3:
            # optional param 3 is called value_max but actually could be a configuration object
            options['value_max'] = ctrl[3]
        if len(ctrl) > 2:
            options['value'] = ctrl[2]
        return options

    # Get zynthian controllers dictionary.
    # Updates existing processor dictionary.
    # + Default implementation uses a static controller definition array
    def get_controllers_dict(self, processor):
        if self._ctrls is not None:
            # Generate list of symbols
            symbols = []
            for ctrl in self._ctrls:
                symbols.append(ctrl[0])
            # Reset existing controllers or remove controllers no longer used
            for symbol in list(processor.controllers_dict):
                zctrl = processor.controllers_dict[symbol]
                if symbol in symbols:
                    zctrl.reset(self, symbol, full=False)
                else:
                    self.state_manager.chain_manager.clear_midi_binding(processor, symbol)
                    del processor.controllers_dict[symbol]
            # Regenerate / update controller dictionary
            for ctrl in self._ctrls:
                options = self.get_ctrl_options(ctrl, processor)
                # Controller already exists so reconfigure with new settings
                if ctrl[0] in processor.controllers_dict:
                    zctrl = processor.controllers_dict[ctrl[0]]
                    zctrl.set_options(options)
                # Create new controller
                else:
                    zctrl = zynthian_controller(self, ctrl[0], options)
                    processor.controllers_dict[zctrl.symbol] = zctrl
                    if processor.midi_autolearn:
                        self.state_manager.chain_manager.add_default_midi_binding(zctrl, processor)

        return processor.controllers_dict

    def get_ctrl_screen_name(self, gname, i):
        if i > 0:
            gname = "{} {}".format(gname, i)
        return gname

    def generate_ctrl_screens(self, zctrl_dict):
        if self._ctrl_screens is None:
            self._ctrl_screens = []

        # Sort controllers by display_priority
        zctrl_dict = dict(sorted(zctrl_dict.items(), key=lambda item: item[1].display_priority, reverse=True))

        # Get zctrls by group
        zctrl_group = {}
        for symbol, zctrl in zctrl_dict.items():
            gsymbol = zctrl.group_symbol
            if gsymbol not in zctrl_group:
                if zctrl.group_name:
                    zctrl_group[gsymbol] = [zctrl.group_name, {}]
                else:
                    zctrl_group[gsymbol] = [gsymbol, {}]
            zctrl_group[gsymbol][1][symbol] = zctrl
        if None in zctrl_group:
            zctrl_group[None][0] = "Params"

        for gsymbol, gdata in zctrl_group.items():
            ctrl_set = []
            gname = gdata[0]
            if len(gdata[1]) <= 4:
                c = 0
            else:
                c = 1
            for symbol, zctrl in gdata[1].items():
                try:
                    if not self.ignore_not_on_gui and zctrl.not_on_gui:
                        continue
                    # logging.debug("CTRL {}".format(symbol))
                    ctrl_set.append(symbol)
                    if len(ctrl_set) >= 4:
                        #logging.debug("ADDING CONTROLLER SCREEN {}".format(self.get_ctrl_screen_name(gname,c)))
                        self._ctrl_screens.append([self.get_ctrl_screen_name(gname, c), ctrl_set])
                        ctrl_set = []
                        c = c + 1
                except Exception as err:
                    logging.error("Generating Controller Screens => {}".format(err))

            if len(ctrl_set) >= 1:
                # logging.debug("ADDING CONTROLLER SCREEN {}",format(self.get_ctrl_screen_name(gname,c)))
                self._ctrl_screens.append([self.get_ctrl_screen_name(gname, c), ctrl_set])

    def send_controller_value(self, zctrl):
        raise Exception("NOT IMPLEMENTED!")

    def missing_controllers_hint(self, processor, symbols, state=None):
        """Why a processor lacks controllers a state (snapshot, ZS3) restores, for the log

        processor : Processor
        symbols : Symbols of the missing controllers
        state : Processor state being restored (None when not known, e.g. on MIDI learn restore)
        Returns : Short cause (e.g. "no audio file loaded") or None if the engine knows none
        """
        return None

    # Modulation (docs/modulation.md): engines whose send_controller_value() sends
    # zctrl.get_send_value() (or get_ctrl_midi_send_val() / get_ctrl_osc_send_val()) set True.
    # None: automatic, True for engines using the controller's generic OSC / MIDI CC send path.
    supports_modulation = None
    # Most effective values sent to this engine per modulation tick (one control channel per
    # engine: jalv's stdin, an OSC socket, the chain's MIDI)
    modulation_max_sends_per_tick = 8

    def zctrl_supports_modulation(self, zctrl):
        """True if zctrl's sends use get_send_value(), so a modulation binding can drive it"""
        if self.supports_modulation is None:
            return type(self).send_controller_value is zynthian_engine.send_controller_value and \
                (bool(zctrl.osc_path) or zctrl.midi_cc is not None)
        return bool(self.supports_modulation)

    def send_modulated_values(self, zctrls):
        """Send the effective values of modulated controllers (one modulation tick's batch)"""
        for zctrl in zctrls:
            zctrl.send_effective()

    # ---------------------------------------------------------------------------
    # Options and Extended Config
    # ---------------------------------------------------------------------------

    def get_options(self):
        return self.options

    def refresh_custom_gui(self):
        """Update custom_gui_fpath if the available widgets changed.
        Called by the GUI before showing the widget. Engines with dynamic widgets override it."""
        pass

    def get_extended_config(self):
        return None

    def set_extended_config(self, xconfig):
        pass

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def get_zynapi_methods(cls):
        return [f for f in dir(cls) if f.startswith('zynapi_')]
        # callable(f) and

    # Remove double spacing
    @classmethod
    def remove_double_spacing(cls, lines):
        double_line = []
        for index, line in enumerate(lines):
            if line.strip() == "" and index > 0 and lines[index - 1].strip() == "":
                double_line.append(index)
        double_line.sort(reverse=True)
        for line in double_line:
            del lines[line]

# ******************************************************************************
