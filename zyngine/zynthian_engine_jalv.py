# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_jalv)
#
# zynthian_engine implementation for Jalv Plugin Host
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
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

from zynconf import zynthian_paths
import os
import re
import sys
import copy
import base64
import shutil
import tempfile
import signal
import logging
import traceback
from time import sleep
#from datetime import datetime
from threading import Condition, Event, RLock, Thread, Timer
from collections import deque
from time import monotonic
from subprocess import Popen, check_output, run, STDOUT, PIPE, DEVNULL, TimeoutExpired

import zynautoconnect
from zyncoder.zyncore import lib_zyncore
import zyngine.zynthian_lv2 as zynthian_lv2
from zyngine.zynthian_engine import zynthian_engine, PROC_KILL_TIMEOUT
from zyngine.zynthian_engine_prefs import engine_prefs
from zyngine.zynthian_controller import zynthian_controller, MODULATION_FB_HOLD
from zyngine.zynthian_signal_manager import zynsigman
from zyngine.zynthian_processor import ENGINE_MIDI_CHAN_SYMBOL
from zyngine.ctrlinfo import *
from zynlibs.zyntpi import zyntpi
from itertools import count

_tpi_generations = count(1)     # timed automation areas (zynthian_engine_jalv_base.tpi_generation)


# ------------------------------------------------------------------------------
# Jalv Engine Base Class => Base Class Engine with basic LV2 functionality
# ------------------------------------------------------------------------------

def set_plugin_qt_platform(env, platform):
    """The Qt platform of a jalv process (env: its environment, changed in place). Plugins with a
    Qt UI create their own QApplication in jalv (rncbc's synthv1 & co., even without a GUI shown):
    with zynthian's own QT_QPA_PLATFORM (eglfs, linuxfb, wayland) one opened the display device
    and started a touchscreen reader thread, and aborted at exit. The session's Qt platform
    settings for zynthian (QT_QPA_*, its EGLFS/EVDEV options, QT_SCALE_*) are dropped.
    platform : "offscreen" for console jalv, "xcb" for a host with plugin windows (jalv --x11-ui,
    clapjack, jalv.gtk3 on a remote display)
    """

    for name in [name for name in env if name.startswith(("QT_QPA_", "QT_SCALE_"))]:
        del env[name]
    env["QT_QPA_PLATFORM"] = platform


def jack_name_from_output(output, requested, program="jalv"):
    """The JACK client name a jalv got, from its start output ("JACK Name:" in zynthian's jalv,
    "JACK name:" in jalv >= 1.10). requested : the name it was started with (-n), returned when
    the output has none.
    pipewire-jack names a client "pw-<name>" until its own node shows up in its registry; the
    node is registered asynchronously, after a round trip to the client, so jack_client_open can
    return first and jalv print "pw-<name>". Its ports are "<name>:..." to everyone: the
    requested name is the real one then. Other names differing from the requested one are
    renames (jackd: "<name>-01"; PipeWire, for a duplicate: "<name>-<node id>") and are kept."""

    reported = None
    for line in (output or "").split("\n"):
        line = line.strip()
        if line[0:10].lower() == "jack name:":
            reported = line[10:].strip()
            break
    if not reported:
        return requested
    if requested and reported == "pw-" + requested:
        logging.info(f"{program} {requested}: JACK reported its name as '{reported}' (pipewire-jack, its"
                     " node not registered yet) => using the requested name")
        return requested
    if requested and reported != requested:
        logging.warning(f"{program} {requested}: JACK client renamed to '{reported}' (the name was in use)")
    return reported


class zynthian_engine_jalv_base(zynthian_engine):

    dyn_range_ctrls = {}  # Controllers with a dynamic range: their <sym>_set trigger controllers (None: a value follower), indexed by symbol (see dyn_range_find)
    dyn_range_labels = {}  # Labels of a trigger's values (its scale points), indexed by its symbol (see dyn_range_monitor)
    RESTART_MAX = 3  # Automatic restarts allowed in RESTART_WINDOW seconds. More means the plugin crashes every time: give up
    RESTART_WINDOW = 60

    # Seconds jalv gets to load the plugin and show its prompt (generous: some plugins take
    # several seconds to load on a Raspberry Pi)
    proc_start_timeout = 60
    # The plugin's own window (Processor options > Plugin GUI) shown, as the host last said
    # ("#GUI> shown|hidden"); per instance from the first change
    native_gui_shown = False

    # ----------------------------------------------------------------------------
    # Initialization
    # ----------------------------------------------------------------------------

    def __init__(self, eng_code, state_manager, jackname=None):
        super().__init__(state_manager)

        self.proc_poll_thread = None
        self.restart_lock = RLock()  # Serializes restarting (crash recovery) and stopping jalv
        self.restart_times = deque()  # monotonic() of the recent automatic restarts

        if state_manager:
            self.eng_info = self.chain_manager.engine_info[eng_code]
        else:
            self.eng_info = zynthian_lv2.get_engines()[eng_code]

        self.type = self.eng_info["TYPE"]
        self.name = self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_name = self.eng_info["NAME"]
        self.plugin_url = self.eng_info['URL']

        self.bypass_zctrl = None

        self.native_gui = False
        if 'UI' in self.eng_info:
            self.native_gui = self.eng_info['UI']

        if jackname:
            self.jackname = jackname
        else:
            self.jackname = self.chain_manager.get_next_jackname(self.plugin_name)

        logging.debug("CREATING JALV ENGINE => {}".format(self.jackname))

        if self.config_remote_display() and self.native_gui:
            if self.native_gui == "UI":
                self.command = ["jalv", "-s", "-n", self.jackname, self.plugin_url]
            else:
                if self.native_gui == "Qt5UI":
                    jalv_bin = "jalv.qt5"
                elif self.native_gui == "Qt4UI":
                    # jalv_bin = "jalv.qt4"
                    jalv_bin = "jalv.gtk3"
                else:  # elif self.native_gui=="X11UI":
                    jalv_bin = "jalv.gtk3"
                self.command = [jalv_bin, "--jack-name", self.jackname, self.plugin_url]
            set_plugin_qt_platform(self.command_env, "xcb")
        else:
            self.command = ["jalv", "-n", self.jackname, self.plugin_url]
            set_plugin_qt_platform(self.command_env, "offscreen")

        # Use jalv's development version =>
        #self.command[0] = "/zynthian/zynthian-sw/jalv_asyncli/build/" + self.command[0]
        self.command_prompt = ">"
        # Jalv which uses PWD as the root for presets
        self.command_cwd = zynthian_engine.my_data_dir + "/presets/lv2"

        # Setup MIDI Controllers
        self._ctrls = []
        self._ctrl_screens = []

        #logging.debug(f"CTRLS => {self._ctrls}")
        #logging.debug(f"CTRL_SCREENS => {self._ctrl_screens}")

        # Generate LV2-Plugin Controllers
        self.lv2_monitors_dict = {}
        self.dyn_range_ctrls = {}
        self.lv2_zctrl_dict = self.get_lv2_controllers_dict()
        self.dyn_range_find()
        self.generate_ctrl_screens(self.lv2_zctrl_dict)

        # Instance jalv host with the plugin URI
        self.dyn_range_command()
        output = self.start()
        if not self.proc:
            raise RuntimeError(f"Can't start jalv for plugin '{self.plugin_name}'")

        self.reset()

    def init_host_state(self):
        """The host process's state, before it starts (the engines' __init__)"""
        self.proc_poll_thread = None
        self.restart_lock = RLock()  # Serializes restarting (crash recovery) and stopping jalv
        self.restart_times = deque()  # monotonic() of the recent automatic restarts

        self.save_bank = None
        self.save_preset_uri = None

        # Plugin state (snapshots): see get_plugin_state()
        self.has_lv2_state = False
        self.state_cmd_done = Event()
        self.state_cmd_done.set()
        self.state_cmd_result = None
        self.state_cmd_pending = None  # "save state" / "load state" while state_cmd() waits
        self.save_preset_failed = False

    @property
    def program(self):
        """The host program's name (jalv, jalv.gtk3, jalv.qt5, clapjack), for its messages"""
        command = getattr(self, "command", None)
        return os.path.basename(command[0]) if command else "jalv"

    # ---------------------------------------------------------------------------
    # Plugin GUI on demand (Processor options > Plugin GUI; docs/clap-engine.md "Plugin GUI")
    # ---------------------------------------------------------------------------

    @staticmethod
    def native_gui_session():
        """A session that can show plugin windows: ZYNTHIAN_NATIVE_GUI set (desktop/zynthian_desktop_env.sh,
        zynthian's niri session) and an X display (the plugin windows are X11's, XWayland under Wayland)"""
        return os.environ.get("ZYNTHIAN_NATIVE_GUI", "") not in ("", "0") and bool(os.environ.get("DISPLAY"))

    def native_gui_on_demand(self):
        """The host runs with the plugin's window available on "ui show" (the engines say for their hosts)"""
        return False

    def has_native_gui(self):
        return self.native_gui_on_demand() and self.proc is not None

    def show_native_gui(self, show=None):
        """Show (True), hide (False) or toggle (None) the plugin's GUI window"""
        if not self.has_native_gui():
            return
        if show is None:
            show = not self.native_gui_shown
        self.proc_cmd("ui show" if show else "ui hide")
        # assumed until the host reports it ("#GUI>")
        self.set_native_gui_shown(bool(show))

    def set_native_gui_shown(self, shown):
        """The window's state as the host says it (also the person's close of the window): the processor
        options follow it (SS_PROCESSOR_NATIVE_GUI)"""
        if shown == self.native_gui_shown:
            return
        self.native_gui_shown = shown
        zynsigman.send_queued(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI, engine=self)

    # The host's answer to a "ui show" it can't show (then "#GUI> hidden"), and its reasons that say the
    # plugin has no window after all (each engine's host's): not offered any more then; other reasons
    # (e.g. no X display) keep the entry
    NO_WINDOW = "error: no plugin window:"
    NO_WINDOW_PLUGIN = ()

    def proc_parse_no_window(self, reason):
        if reason.startswith(self.NO_WINDOW_PLUGIN):
            # Not offered any more (the processor options follow the signal)
            logging.warning(f"{self.program} {self.jackname}: plugin {self.plugin_name} has no window ({reason})"
                            " => no Plugin GUI")
            self.native_gui = False
            zynsigman.send_queued(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI, engine=self)
        else:
            logging.warning(f"{self.program} {self.jackname}: can't show the plugin window => {reason}")
        self.set_native_gui_shown(False)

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
                # errors="replace": jalv's output (plugin messages, preset names) isn't always valid
                # UTF-8, and a decoding error would end the output thread (nothing reads jalv's
                # output any more: once the pipe is full, jalv blocks)
                # Timed automation: a new area for this jalv (--automation-fd), if it has the option
                pass_fds = self.timed_automation_prepare()
                self.proc = Popen(self.command, env=self.command_env, cwd=self.command_cwd, shell=False,
                                  text=True, errors="replace", bufsize=1, stdout=PIPE, stderr=STDOUT, stdin=PIPE,
                                  pass_fds=pass_fds)
                # Kill a jalv that doesn't show its prompt in time: its output ends and the start fails
                watchdog = Timer(self.proc_start_timeout, self.proc_start_timed_out, args=(self.proc,))
                watchdog.daemon = True
                watchdog.start()
                try:
                    output = self.proc_get_output()
                finally:
                    watchdog.cancel()
                self.set_jackname_from_output(output)
                self.timed_automation_started(output)
                # A new host: no plugin window (also after a crash's restart)
                self.set_native_gui_shown(False)
                self.start_proc_poll_thread()
                return output

            except Exception as err:
                self.timed_automation_started(None)
                exit_code = self.proc_start_cleanup()
                logging.error(f"Can't start engine {self.name} => {err}, exit code {exit_code}")

    def requested_jackname(self):
        """The JACK client name jalv is started with (its -n / --jack-name argument)"""
        for opt in ("-n", "--jack-name"):
            if opt in self.command[:-1]:
                return self.command[self.command.index(opt) + 1]
        return self.jackname

    def set_jackname_from_output(self, output):
        """Take the JACK name jalv got from its start output (see jack_name_from_output), also
        after a restart: the processors' jacknames (port name patterns) follow"""
        jackname = jack_name_from_output(output, self.requested_jackname(), self.program)
        if jackname and jackname != self.jackname:
            for processor in getattr(self, "processors", []):
                if processor.jackname == self.jackname:
                    processor.jackname = jackname
            self.jackname = jackname
        logging.debug(f"Jack Name => {self.jackname}")

    def proc_start_timed_out(self, proc):
        logging.error(f"Jalv engine '{self.name}' didn't start in {self.proc_start_timeout} s. Killing it!")
        proc.kill()

    def proc_start_cleanup(self):
        """Reap a jalv that failed to start, so no process or JACK client is left behind.
        Returns jalv's exit code"""
        exit_code = None
        if self.proc:
            self.proc_exit = True
            try:
                self.proc.kill()
                self.proc.communicate(timeout=5)
                exit_code = self.proc.returncode
            except Exception as e:
                logging.error(f"Can't reap jalv engine '{self.name}' => {e}")
            self.proc = None
        return exit_code

    # Seconds a jalv gets to end after SIGTERM before SIGKILL. zynthian's jalv ends in a few
    # ms (its quick exit; a Pi: ~0.1 s) and gives up by itself after 2 s if the plugin is stuck
    # (status 3), so this is only for older jalvs and hangs.
    JALV_STOP_TIMEOUT = 3.0
    JALV_EXIT_TIMED_OUT = 3  # jalv's exit status when its exit timed out (plugin stuck)

    @classmethod
    def jalv_status_text(cls, rc):
        if rc is None:
            return "still running"
        if rc < 0:
            try:
                return f"signal {signal.Signals(-rc).name}"
            except ValueError:
                return f"signal {-rc}"
        if rc == cls.JALV_EXIT_TIMED_OUT:
            return f"exit status {rc} (its exit timed out: plugin stuck)"
        return f"exit status {rc}"

    def log_jalv_end(self, proc, how, unexpected=False):
        """Log how a jalv ended, once per process: the plugin, the JACK name and the exit status or
        signal (which plugin crashed or hung isn't in jalv's own output). A clean exit (status 0)
        only if it was unexpected (not stopped by zynthian: e.g. a SIGTERM from outside)"""
        rc = proc.returncode
        if rc == 0 and not unexpected:
            return
        # The output thread and proc_cmd's broken pipe can see the same end
        with self.restart_lock:
            if getattr(proc, "zyn_end_logged", False):
                return
            proc.zyn_end_logged = True
        logging.warning(f"{self.program} {self.jackname} (plugin {self.plugin_url}, pid {proc.pid}) {how}:"
                        f" {self.jalv_status_text(rc)}")

    def stop(self):
        with self.restart_lock:
            if self.proc:
                proc = self.proc
                try:
                    logging.info("Stopping Engine " + self.name)
                    self.proc_exit = True
                    already_ended = proc.poll() is not None
                    if not already_ended:
                        try:
                            proc.stdin.writelines(["\n"])
                        except OSError:
                            # Broken pipe: it has just ended
                            pass
                        proc.terminate()
                    # communicate() closes stdin (jalv's exit waits for its command thread's read on
                    # it) and reaps the process
                    try:
                        proc.communicate(timeout=self.JALV_STOP_TIMEOUT)
                    except TimeoutExpired:
                        logging.warning(f"{self.program} {self.jackname} (plugin {self.plugin_url}, pid {proc.pid}) didn't end"
                                        f" in {self.JALV_STOP_TIMEOUT:.0f} s. Killing it!")
                        proc.kill()
                        try:
                            proc.communicate(timeout=PROC_KILL_TIMEOUT)
                        except TimeoutExpired:
                            # Still not gone (e.g. its core dump is being written): reap it in the background
                            logging.warning(f"{self.program} {self.jackname} still not gone after SIGKILL: reaping it in the background")
                            Thread(target=proc.wait, name=f"reap {self.jackname}", daemon=True).start()
                            proc = None
                    if proc is not None and proc.returncode != -signal.SIGKILL:
                        self.log_jalv_end(proc, "had already ended when stopped" if already_ended else "ended when stopped with")
                except Exception as e:
                    logging.error(f"Can't stop engine {self.name} => {e}")
                self.proc = None
                self.timed_automation_release()

    def proc_cmd(self, cmd):
        #a = datetime.now()
        try:
            self.proc.stdin.writelines([cmd + "\n"])
            #logging.debug(f"Executed jalv command '{cmd}'")
        except BrokenPipeError:
            logging.error(f"Broken pipe when executing {self.program} command '{cmd}'")
            if self.proc.poll() is not None:
                self.log_jalv_end(self.proc, "had ended before the command, with", unexpected=not self.proc_exit)
            self.restart_proc(self.proc)
        except Exception as e:
            logging.error(f"Can't execute {self.program} command '{cmd}' => {e}")
        #tdus = (datetime.now() - a).microseconds
        #logging.debug(f"COMMAND ({tdus}): {cmd}")

    def proc_get_output(self):
        res = ""
        last_error = ""
        while not self.proc_exit:
            line = self.proc.stdout.readline()
            if not line:
                # End of output before the prompt: jalv has ended (e.g. the plugin can't be loaded)
                raise EOFError(f"{self.program} ended before its prompt" + (f" ({last_error})" if last_error else ""))
            line = line.strip()
            if line.startswith("error:"):
                last_error = line
            if line == self.command_prompt:
                break
            elif line:
                res += line + "\n"
        return res

    def restart_proc(self, dead_proc):
        """Restart jalv after an unexpected exit (sporadic crash) and restore the processor's state

        dead_proc : The jalv process that ended. Nothing is done if it isn't the current one anymore
        (already restarted) or if the engine is being stopped.
        """
        with self.restart_lock:
            if self.proc_exit or self.proc is not dead_proc:
                return
            now = monotonic()
            while self.restart_times and now - self.restart_times[0] > self.RESTART_WINDOW:
                self.restart_times.popleft()
            if len(self.restart_times) >= self.RESTART_MAX:
                logging.error(f"{self.program} process for '{self.jackname}' crashed {len(self.restart_times) + 1} times"
                              f" in {self.RESTART_WINDOW}s. Not restarting it again!")
                self.proc_exit = True
                return
            self.restart_times.append(now)
            logging.warning(f"Restarting jalv process for '{self.jackname}' ...")
            try:
                dead_proc.kill()
            except Exception:
                pass
            self.proc = None
            self.start()
            if not self.proc:
                return
            zynautoconnect.request_audio_connect()
            zynautoconnect.request_midi_connect()
            self.restore_proc_state()

    def restore_proc_state(self):
        """Send the processor's preset and current controller values to a restarted jalv"""
        for processor in self.processors:
            try:
                if processor.preset_info:
                    self.set_preset(processor, processor.preset_info)
                for zctrl in processor.controllers_dict.values():
                    # Not triggers (that would fire them), nor unset values or empty paths
                    if zctrl.is_trigger or zctrl.value is None or (zctrl.is_path and not zctrl.value):
                        continue
                    self.send_controller_value(zctrl)
            except Exception as e:
                logging.error(f"Can't restore the state of '{self.jackname}' => {e}")

    def proc_poll_line(self):
        return self.proc.stdout.readline()

    def proc_poll_thread_task(self):
        #self.minimize_autogenerated_gui()
        proc = self.proc
        while proc and not self.proc_exit:
            line = proc.stdout.readline()
            if not line:
                # End of its output: jalv has ended (crashed) without being stopped. Leave, or
                # readline() would return "" forever (busy loop)
                if not self.proc_exit:
                    try:
                        proc.wait(timeout=PROC_KILL_TIMEOUT)
                    except TimeoutExpired:
                        pass
                    self.log_jalv_end(proc, "ended unexpectedly with", unexpected=True)
                # A new poll thread is started for the new process
                self.restart_proc(proc)
                break
            line = line.strip()
            if line:
                self.proc_poll_parse_line(line)

    def proc_poll_parse_line(self, line):
        #logging.debug(f"{self.jackname} PARSE => " + line)
        if line.startswith(self.NO_WINDOW):
            self.proc_parse_no_window(line[len(self.NO_WINDOW):].strip())
            return
        match line[0:5]:
            case "#CTR>":
                self.proc_parse_ctrl_value(line[6:])
            case "#MON>":
                self.proc_parse_mon_value(line[6:])
            case "#PRS>":
                self.proc_parse_preset(line[6:])
            case "#STA>":
                # Reply of a state command: "saved DIR", "loaded FILE", "error CMD: REASON"
                self.state_cmd_feedback(line[6:])
            case "#GUI>":
                # jalv --x11-ui, clapjack: the plugin GUI window was shown or hidden
                self.set_native_gui_shown(line[6:].strip() == "shown")
            case _:
                # "error: ..." lines (stderr) are logged here: they never answer a state command
                if line.startswith("bypass=") and self.ctr_index_only_until:
                    # (the end of the "controls" answer)
                    self.ctr_index_only_until = 0.0
                elif line == self.command_prompt:
                    logging.debug(f"PROMPT {self.jackname} >")
                elif line:
                    logging.debug(f"LOG {self.jackname} > " + line)

    @staticmethod
    def state_reply_command(reply):
        """The state command a "#STA>" reply answers: "save state", "load state", "save preset" or
        None (unknown reply)"""
        if reply.startswith("saved "):
            return "save state"
        if reply.startswith("loaded "):
            return "load state"
        if reply.startswith("error ") and ":" in reply:
            return reply[6:].split(":", 1)[0]
        return None

    def state_cmd_feedback(self, reply):
        """A "#STA>" reply: resolves the pending state command it answers (state_cmd()), notes a
        failed "save preset" (save_preset()); others are logged"""
        cmd = self.state_reply_command(reply)
        if cmd == "save preset":
            logging.error(f"{self.program} {self.jackname}: can't save the preset => {reply}")
            self.save_preset_failed = True
            return
        done = getattr(self, "state_cmd_done", None)
        if cmd and done and not done.is_set() and cmd == getattr(self, "state_cmd_pending", None):
            self.state_cmd_result = reply
            done.set()
        else:
            logging.warning(f"{self.program} {self.jackname}: state reply without its command => {reply}")

    def proc_parse_ctrl_value(self, line):
        parts = line.split("=")
        if len(parts) == 2:
            symparts = parts[0].split("#", maxsplit=1)
            try:
                zctrl = self.lv2_zctrl_dict[symparts[1]]
                if zctrl.is_path:
                    val = parts[1]
                else:
                    try:
                        val = float(parts[1])
                    except Exception as e:
                        logging.warning(f"Wrong controller value when parsing jalv output => {line}")
                        return
                #logging.debug(f"#CTR> {symparts[1]} ({symparts[0]}) = {val}")
                if monotonic() < self.ctr_index_only_until:
                    # The answer to learn_control_indices(): the indices only (its values may be
                    # older than the bases zynthian has meanwhile sent)
                    pass
                elif zctrl.ignore_engine_fb_modulated():
                    # Modulated (or just was): the echo of an effective value must not become the base
                    pass
                elif zctrl.get_ignore_engine_fb():
                    #logging.debug(f"Ignoring feedback value for {zctrl.symbol} from {self.name} => {val}")
                    pass
                elif zctrl.is_trigger:
                    # The echo of a firing or of its reset: nothing to show (it rests at its default)
                    pass
                elif self.dyn_range_ctrls and self.dyn_range_ctrls.get(symparts[1], False) is None:
                    # A value follower: its value is the plugin's <sym>_val, not what was written to <sym>
                    pass
                else:
                    zctrl.set_value(val, False)
                if zctrl.graph_path is None:
                    try:
                        zctrl.graph_path = int(symparts[0])
                        #logging.debug(f"UPDATING JALV ZCTRL INDEX FOR '{symparts[1]}' => {zctrl.graph_path}")
                    except:
                        logging.warning(f"Cant't parse controller index from jalv output: {line}")
            except Exception as e:
                # TODO This shouldn't happen when property parameters are fully implemented
                logging.warning(f"Unknown controller symbol when parsing jalv output => {symparts[1]} ({symparts[0]})")
        else:
            logging.warning(f"Wrong controller format when parsing jalv output => {line}")

    def proc_parse_mon_value(self, line):
        parts = line.split("=")
        if len(parts) == 2:
            try:
                val = float(parts[1])
            except Exception as e:
                logging.warning(f"Wrong monitor value when parsing jalv output => {line}")
                return
            symparts = parts[0].split("#", maxsplit=1)
            #logging.debug(f"#MON> {symparts[1]} ({symparts[0]}) = {val}")
            try:
                self.lv2_monitors_dict[symparts[1]] = val
                if self.dyn_range_ctrls:
                    self.dyn_range_monitor(symparts[1])
            except Exception as e:
                # TODO This shouldn't happen when property parameters are fully implemented
                logging.warning(f"Unknown monitor when parsing jalv output => {line}")
        else:
            logging.warning(f"Wrong monitor format when parsing jalv output => {line}")

    def proc_parse_preset(self, line):
        parts = line.split(" ", maxsplit=1)
        if len(parts) == 2 and parts[1][0] == "(" and parts[1][-1] == ")":
            #self.add_preset(parts[0], parts[1][1:-1])
            self.chain_manager.reload_engine_preset_info(self.nickname)
            self.save_preset_uri = parts[0]
        else:
            logging.warning(f"Wrong preset format when parsing jalv output => {line}")

    def start_proc_poll_thread(self):
        self.proc_poll_thread = Thread(target=self.proc_poll_thread_task, args=())
        self.proc_poll_thread.name = f"proc_poll_{self.jackname}"
        self.proc_poll_thread.daemon = True  # thread dies with the program
        self.proc_poll_thread.start()

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.set_midi_chan(processor)
        super().add_processor(processor)
        # The controllers exist now: apply the "Engine channel" controller's (default) value
        self.apply_engine_midi_chan(processor)

    def get_name(self, processor=None):
        return self.plugin_name

    def get_path(self, processor=None):
        return self.plugin_name

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        self.apply_engine_midi_chan(processor)

    def apply_engine_midi_chan(self, processor):
        """Set the channel the engine gets the chain's events and CCs on (midi_chan_engine): the "Engine channel"
        controller's channel or, with "Chain" or on a chain on ALL channels, the chain's channel; and the zmop's
        channel translation to it."""
        engine_chan = processor.get_engine_midi_chan()
        if engine_chan is not None and isinstance(processor.midi_chan, int) and 0 <= processor.midi_chan < 16:
            processor.midi_chan_engine = engine_chan
        else:
            processor.midi_chan_engine = processor.midi_chan
        if processor.chain is not None:
            processor.chain.apply_zmop_midi_chan()

    # ----------------------------------------------------------------------------
    # Controllers Managament
    # ----------------------------------------------------------------------------

    # Customize the data for a LV2 controller
    # Returns False if controller must be ignored
    def customize_lv2_controller(self, info):
        return True


    def get_lv2_controllers_dict(self):
        logging.info("Getting Controller List from LV2 Plugin ...")
        zctrls = {}
        self.dyn_range_labels = {}
        self.bypass_zctrl = None
        ports = list(zynthian_lv2.get_plugin_ports(self.plugin_url))
        # A port designated lv2:enabled is the plugin's own bypass and takes precedence
        # over any port that merely looks like a bypass by its symbol.
        has_designated_bypass = any(info['is_bypass'] for info in ports)
        for info in ports:
            symbol = info['symbol']

            if not self.customize_lv2_controller(info):
                continue

            #logging.debug("Controller {} info =>\n{}!".format(symbol, info))
            #logging.debug(f"Controller {symbol} group => {info['group_symbol']}")

            try:
                if not info['is_bypass'] and self.type == "Audio Effect" and symbol.lower() in ("bypass", "enable"):
                    if has_designated_bypass:
                        # Redundant undesignated bypass/enable toggle => hide it so the
                        # designated one is the only bypass presented
                        info['not_on_gui'] = True
                    else:
                        # Detect a native bypass/enable toggle that is not designated as it should
                        info['is_bypass'] = True
                        # Deduce bypass logic => Assume default (initial) state is NOT bypassed
                        info['bypass_value'] = int(not info['value'])

                display_priority = info['display_priority']
                if info['group_display_priority'] > 0:
                    display_priority += 1000000 * info['group_display_priority']
                # Trigger (pprops:trigger) => fires a value, then the port is reset to its default (rest) value.
                # A trigger whose range lies either side of its default (e.g. -1/0/+1) is a nudge: turning the
                # knob up fires the maximum, down the minimum. Otherwise it is a one-shot that fires the maximum.
                if info['is_trigger']:
                    vmin = info['range']['min']
                    vmax = info['range']['max']
                    vdef = info['range']['default']
                    if vdef is None or vdef < vmin or vdef > vmax:
                        vdef = vmin
                    if info['is_integer']:
                        vmin, vmax, vdef = int(vmin), int(vmax), int(vdef)
                    options = {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': vdef,
                        'value_default': vdef,
                        'value_min': vmin,
                        'value_max': vmax,
                        'is_toggle': False,
                        'is_trigger': True,
                        'is_integer': info['is_integer'],
                        'is_logarithmic': False,
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    }
                    if not vmin < vdef < vmax:
                        options['labels'] = ['trig']
                    zctrls[symbol] = zynthian_controller(self, symbol, options)
                    # A trigger's scale points label its values: a <sym>_set's are the labels of <sym>'s dynamic range
                    if len(info['scale_points']) > 1:
                        self.dyn_range_labels[symbol] = {int(p['value']): p['label'] for p in info['scale_points']}

                # If there is points info ...
                elif len(info['scale_points']) > 1:
                    labels = []
                    values = []
                    for p in info['scale_points']:
                        label = p['label']
                        # Add separation spaces to CamelCase long labels
                        if len(label) > 9:
                            label = camel_split_re.sub(' ', label)
                        labels.append(label)
                        values.append(p['value'])
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': info['value'],
                        'labels': labels,
                        'ticks': values,
                        'value_default': info['value'],
                        'value_min': values[0],
                        'value_max': values[-1],
                        'is_toggle': info['is_toggled'],
                        'is_trigger': info['is_trigger'],
                        'is_integer': info['is_integer'],
                        'is_logarithmic': False,
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })

                # If it's a numeric controller ...
                elif info['is_integer']:
                    if info['is_toggled']:
                        if info['value'] == 0:
                            val = 'off'
                        else:
                            val = 'on'
                        zctrls[symbol] = zynthian_controller(self, symbol, {
                            'name': info['name'],
                            'group_symbol': info['group_symbol'],
                            'group_name': info['group_name'],
                            'value': val,
                            'labels': ['off', 'on'],
                            'ticks': [int(info['range']['min']), int(info['range']['max'])],
                            'value_default': val,
                            'value_min': int(info['range']['min']),
                            'value_max': int(info['range']['max']),
                            'is_toggle': True,
                            'is_trigger': False,
                            'is_integer': True,
                            'is_logarithmic': False,
                            'is_bypass': info['is_bypass'],
                            'bypass_value': info['bypass_value'],
                            'is_path': False,
                            'path_file_types': None,
                            'not_on_gui': info['not_on_gui'],
                            'display_priority': display_priority
                        })
                    else:
                        zctrls[symbol] = zynthian_controller(self, symbol, {
                            'name': info['name'],
                            'group_symbol': info['group_symbol'],
                            'group_name': info['group_name'],
                            'value': int(info['value']),
                            'value_default': int(info['value']),
                            'value_min': int(info['range']['min']),
                            'value_max': int(info['range']['max']),
                            'is_toggle': False,
                            'is_trigger': False,
                            'is_integer': True,
                            'is_logarithmic': info['is_logarithmic'],
                            'is_bypass': info['is_bypass'],
                            'bypass_value': info['bypass_value'],
                            'is_path': False,
                            'path_file_types': None,
                            'not_on_gui': info['not_on_gui'],
                            'display_priority': display_priority
                        })
                elif info['is_toggled']:
                    if info['value'] == 0:
                        val = 'off'
                    else:
                        val = 'on'
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': val,
                        'labels': ['off', 'on'],
                        'ticks': [info['range']['min'], info['range']['max']],
                        'value_default': val,
                        'value_min': info['range']['min'],
                        'value_max': info['range']['max'],
                        'is_toggle': True,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': False,
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })
                elif info['is_path']:
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': None,
                        'value_default': None,
                        'value_min': None,
                        'value_max': None,
                        'is_toggle': False,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': False,
                        'is_path': True,
                        'path_file_types': info['path_file_types'],
                        'path_preload': info['path_preload'],
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority
                    })
                else:
                    zctrls[symbol] = zynthian_controller(self, symbol, {
                        'name': info['name'],
                        'group_symbol': info['group_symbol'],
                        'group_name': info['group_name'],
                        'value': float(info['value']),
                        'value_default': float(info['value']),
                        'value_min': float(info['range']['min']),
                        'value_max': float(info['range']['max']),
                        'is_toggle': False,
                        'is_trigger': False,
                        'is_integer': False,
                        'is_logarithmic': info['is_logarithmic'],
                        'is_bypass': info['is_bypass'],
                        'bypass_value': info['bypass_value'],
                        'is_path': False,
                        'path_file_types': None,
                        'not_on_gui': info['not_on_gui'],
                        'display_priority': display_priority,
                        'envelope': info['envelope'],
                        'filter': info['filter'],
                        'drawbar': info['drawbar']
                    })

                zctrls[symbol].not_automatic = info.get('not_automatic', False)

                if info['is_bypass']:
                    if self.bypass_zctrl is None:
                        self.bypass_zctrl = zctrls[symbol]
                    else:
                        # Only one bypass per processor => demote any extra one
                        zctrls[symbol].is_bypass = False

            # If control info is not OK
            except Exception as e:
                #logging.error(e)
                logging.exception(traceback.format_exc())

        self.setup_bypass_zctrl(zctrls)
        return zctrls

    def setup_bypass_zctrl(self, zctrls):
        """The processor's bypass toggle: the plugin's own bypass (bypass_zctrl, its options
        unified), else for an audio effect the host's soft bypass ("bypass", jalv's "bypass 0|1"),
        added to zctrls"""
        if self.bypass_zctrl:
            # Reconfigure bypass zctrl to unify behaviour
            self.bypass_zctrl.set_options({"short_name": "bypass",
                                      "labels": ["inline", "bypass"],
                                      "ticks": [int(not self.bypass_zctrl.bypass_value), self.bypass_zctrl.bypass_value],
                                      "display_priority": 0})
        elif self.type == "Audio Effect":
            # Add jack-routing bypass zctrl
            self.bypass_zctrl = zctrls["bypass"] = zynthian_controller(self, 'bypass', {
                'name': "bypass",
                'is_toggle': True,
                'is_bypass': True,
                'bypass_value': 1,
                'value_max': 1,
                'value_default': 0,
                'value': 0,
                'processor': self,
                'labels': ['inline', 'bypass'],
                'ticks': [0, 1],
                "display_priority": 0
            })

    def get_monitors_dict(self):
        self.proc_cmd("monitors")
        # Return current monitor values => No wait for the asynchronous response!
        return self.lv2_monitors_dict

    def get_controllers_dict(self, processor):
        # Get plugin static controllers
        zctrls = super().get_controllers_dict(processor)
        # Add plugin native controllers
        for zctrl in self.lv2_zctrl_dict.values():
            zctrl.set_options({"processor": processor})
        zctrls.update(self.lv2_zctrl_dict)
        return zctrls

    # ---------------------------------------------------------------------------
    # Trigger ports
    # ---------------------------------------------------------------------------

    # Most firings waiting to be sent. More are dropped (a fast spin of a nudge knob must not lag behind)
    TRIGGER_QUEUE_MAX = 32

    def get_trigger_hold(self):
        """Seconds to hold a fired trigger value, and then its rest value, before the next send.

        jalv applies every control change received during a period at the start of the next one, so a value and
        its reset sent in the same period would cancel out: the plugin would never see the trigger. Hold each
        for two jack periods (plus a margin), so the plugin runs at least once with each of them.
        """
        try:
            period = self.state_manager.jack_period
        except:
            period = None
        if not period:
            period = 1024 / 44100
        return 2 * period + 0.005

    def send_trigger_value(self, zctrl, value=None, coalesce=False, rest=None):
        """Queue a trigger firing: the value is sent, held, then the port is reset to its rest value (LV2
        pprops:trigger => the host resets the port to its default after the run that saw it)

        zctrl : Trigger controller
        value : Value to fire (default: the controller's value)
        coalesce : True to replace a firing of the same controller still waiting (only the last value matters)
        rest : (with value None) a value follower's value: written by follow_write instead of a firing
        """
        if rest is None:
            rest = zctrl.get_trigger_rest()
            if value is None:
                value = zctrl.value
        if value == rest:
            # Not a firing (e.g. restoring state) => just set the rest value
            self.send_controller_value_now(zctrl, rest)
            return
        if getattr(self, "trigger_cond", None) is None:
            # (created here: the engine classes do not share one __init__)
            self.trigger_queue = deque()
            self.trigger_cond = Condition()
            self.trigger_thread = None
        with self.trigger_cond:
            if coalesce:
                for i, item in enumerate(self.trigger_queue):
                    if item[0] is zctrl:
                        self.trigger_queue[i] = (zctrl, value, rest)
                        return
            if len(self.trigger_queue) >= self.TRIGGER_QUEUE_MAX:
                logging.debug(f"Trigger queue full, dropping '{zctrl.symbol}' => {value}")
                return
            self.trigger_queue.append((zctrl, value, rest))
            if self.trigger_thread is None:
                self.trigger_thread = Thread(target=self.trigger_thread_task, args=())
                self.trigger_thread.name = f"jalv_trigger_{self.nickname}"
                self.trigger_thread.daemon = True
                self.trigger_thread.start()
            self.trigger_cond.notify()

    def trigger_thread_task(self):
        while True:
            with self.trigger_cond:
                while not self.trigger_queue:
                    # Exit when idle for a while (started again by the next firing)
                    if not self.trigger_cond.wait(timeout=5.0) and not self.trigger_queue:
                        self.trigger_thread = None
                        return
                zctrl, value, rest = self.trigger_queue.popleft()
            try:
                if value is None:
                    self.follow_write(zctrl, rest)
                    continue
                hold = self.get_trigger_hold()
                self.send_controller_value_now(zctrl, value)
                sleep(hold)
                self.send_controller_value_now(zctrl, rest)
                sleep(hold)
            except Exception as e:
                logging.error(f"Can't send trigger '{zctrl.symbol}' => {e}")

    # ---------------------------------------------------------------------------
    # Dynamic range: a plugin that tells the host what a control port does now
    # ---------------------------------------------------------------------------
    #
    # LV2 control ports have a fixed range. A plugin whose control changes meaning (FM1Player: an endless knob of a
    # firmware, turning a parameter of the screen showing now, or a menu) can say what it does now with ports named
    # after it, for a control input <sym>:
    #   <sym>_val, <sym>_min, <sym>_max   control outputs: its value and range now (min == max: none, see below)
    #   <sym>_set                         a trigger input (pprops:trigger, resting below any range): sets the value
    #                                     (its scale points, if any, label the values of a range they cover)
    # While there is a range, the controller of <sym> has it (absolute: the GUI encoders, MIDI CC and its feedback
    # follow the real value), and its changes are sent through <sym>_set. Without one, <sym> is what the plugin
    # declares (FM1Player: a nudge, -1 / 0 / +1). jalv -p prints the outputs (#MON>) when they change: no polling.
    #
    # Value followers: a control input <sym> with a <sym>_val output and no <sym>_set trigger. The plugin may change
    # the value itself (its own panel, a preset, another control: FM1Player's firmware parameters) and reports it in
    # <sym>_val; <sym>_min and <sym>_max are optional (without them, or while min == max, the range is the port's).
    # The controller of <sym> shows <sym>_val, and its changes are written to <sym> itself, which stays an ordinary
    # absolute control (snapshots keep its value, MIDI learn uses its range). The plugin acts when <sym> changes; so
    # when <sym> already holds the value to send (the plugin moved away from it meanwhile), it is first set to
    # another value for a hold, then to the value: the plugin sees the change.

    DYN_RANGE_HOLD = 0.5  # Seconds a value sent is kept, before the plugin's own value is shown again

    def get_lv2_control_outputs(self):
        """The symbols of the plugin's control outputs"""
        return zynthian_lv2.get_plugin_control_outputs(self.plugin_url)

    # Modulation ports (docs/zynmod.md "Port metadata"): the plugin's CV ports and control outputs, for
    # the modulation renderer's sources and targets. jalv registers a CV port as a JACK audio port named
    # after its symbol (with JACK metadata signal-type=CV): autoconnect keeps them out of audio routes.

    def get_modulation_ports(self):
        """{'cv_in': [...], 'cv_out': [...], 'ctl_out': [...]}: the descriptions of
        zynthian_lv2.get_plugin_mod_ports, each with 'port', its JACK port name (None for control
        ports, and while jalv's client name isn't known)"""
        ports = zynthian_lv2.get_plugin_mod_ports(self.plugin_url)
        jackname = getattr(self, "jackname", None)
        res = {'cv_in': [], 'cv_out': [], 'ctl_out': []}
        for info in ports['cv']:
            info['port'] = f"{jackname}:{info['symbol']}" if jackname else None
            res['cv_in' if info['is_input'] else 'cv_out'].append(info)
        for info in ports['ctl_out']:
            info['port'] = None
            res['ctl_out'].append(info)
        return res

    lv2_cv_symbols = ()     # the plugin's CV port symbols, set before jalv starts
    lv2_audio_in_symbols = ()   # the plugin's audio input port symbols (not CV), set before jalv starts

    def has_audio_inputs(self):
        """The plugin has audio inputs (lv2:AudioPort; CV ports aren't): a synth with an exciter or
        carrier input gets its chain's audio input (zynthian_engine.has_audio_inputs)"""
        return bool(self.lv2_audio_in_symbols)

    def get_cv_port_names(self):
        """The JACK names of the plugin's CV ports. Autoconnect calls it: it never queries LV2 data"""
        jackname = getattr(self, "jackname", None)
        if not jackname:
            return []
        return [f"{jackname}:{symbol}" for symbol in self.lv2_cv_symbols]

    def log_modulation_ports(self):
        """Log the plugin's CV ports and control outputs (a read-only view for debugging)"""
        ports = self.get_modulation_ports()
        if not any(ports.values()):
            return

        def fmt(p):
            if p['min'] is None and p['max'] is None:
                return p['symbol']
            return f"{p['symbol']} [{p['min']}..{p['max']}]"
        logging.info(f"{self.program} {self.jackname}: modulation ports: CV in {[fmt(p) for p in ports['cv_in']]},"
                     f" CV out {[fmt(p) for p in ports['cv_out']]},"
                     f" control out {[fmt(p) for p in ports['ctl_out'] if not p['is_latency']]}")

    def dyn_range_find(self):
        """Find the controllers with a dynamic range or a value to follow (before the controller screens are made:
        their <sym>_set triggers are not shown, the controller of <sym> stands for them)"""
        self.dyn_range_ctrls = {}
        outputs = None
        for symbol, zctrl in self.lv2_zctrl_dict.items():
            set_zctrl = self.lv2_zctrl_dict.get(symbol + "_set")
            if set_zctrl is not None and set_zctrl.is_trigger and not zctrl.is_path:
                self.dyn_range_ctrls[symbol] = set_zctrl
                set_zctrl.not_on_gui = True
                zctrl.dyn_range_hold = 0
            elif not zctrl.is_path and not zctrl.is_trigger:
                if outputs is None:
                    outputs = set(self.get_lv2_control_outputs())
                if symbol + "_val" in outputs:
                    # A value follower: the port's value until the plugin reports its own
                    self.dyn_range_ctrls[symbol] = None
                    zctrl.dyn_range_hold = 0
                    zctrl.follow_port = zctrl.value if isinstance(zctrl.value, (int, float)) else None
                    zctrl.follow_value = None
                    zctrl.follow_sent = None

    def dyn_range_command(self):
        """Have jalv print the outputs when they change (-p), if there are controllers with a dynamic range"""
        if self.dyn_range_ctrls:
            logging.info(f"Dynamic range controllers in {self.jackname}: {list(self.dyn_range_ctrls)}")
            if "-p" not in self.command:
                self.command.insert(1, "-p")
        elif "-p" in self.command:
            self.command.remove("-p")

    def dyn_range_monitor(self, msymbol):
        """A monitor value has been received: update the controller it describes"""
        symbol, _, suffix = msymbol.rpartition("_")
        if suffix not in ("val", "min", "max") or symbol not in self.dyn_range_ctrls:
            return
        if self.dyn_range_ctrls[symbol] is None:
            self.follow_monitor(self.lv2_zctrl_dict[symbol])
            return
        try:
            vmin = self.lv2_monitors_dict[symbol + "_min"]
            vmax = self.lv2_monitors_dict[symbol + "_max"]
            val = self.lv2_monitors_dict[symbol + "_val"]
        except KeyError:
            return
        zctrl = self.lv2_zctrl_dict[symbol]
        if vmax > vmin:
            if not zctrl.engine_range or zctrl.value_min != vmin or zctrl.value_max != vmax:
                logging.debug(f"Dynamic range '{symbol}' => {vmin}..{vmax} = {val}")
                zctrl.set_engine_range(vmin, vmax, val, self.dyn_range_labels.get(symbol + "_set"))
                zctrl.dyn_range_hold = 0
            elif val != zctrl.value and monotonic() > zctrl.dyn_range_hold:
                # The plugin's own change (its panel, a preset ...): show it, and send it to the devices bound to it
                zctrl.set_value(val, False)
        elif zctrl.engine_range:
            logging.debug(f"Dynamic range '{symbol}' => none")
            zctrl.set_engine_range(None, None, None)

    def follow_monitor(self, zctrl):
        """A value follower's <sym>_val (or _min / _max) has been received: show it"""
        mon = self.lv2_monitors_dict
        val = mon.get(zctrl.symbol + "_val")
        if val is None:
            return
        zctrl.follow_value = val
        vmin = mon.get(zctrl.symbol + "_min")
        vmax = mon.get(zctrl.symbol + "_max")
        if vmin is not None and vmax is not None and vmax > vmin and \
                (not zctrl.engine_range or zctrl.value_min != vmin or zctrl.value_max != vmax):
            logging.debug(f"Value follower '{zctrl.symbol}' range => {vmin}..{vmax} = {val}")
            zctrl.set_engine_range(vmin, vmax, val)
            zctrl.dyn_range_hold = 0
            return
        if zctrl.follow_sent is not None and val == zctrl.follow_sent:
            # The plugin took the value sent: its own changes show at once from now on
            zctrl.follow_sent = None
            zctrl.dyn_range_hold = 0
        if val != zctrl.value and monotonic() > zctrl.dyn_range_hold:
            # The plugin's own change: show it, and send it to the devices bound to it (MIDI feedback)
            zctrl.set_value(val, False)

    def follow_send(self, zctrl):
        """Write a value follower's value to its port, through the trigger thread (in order, only the last of a
        fast turn matters): see follow_write"""
        value = zctrl.get_send_value()
        zctrl.dyn_range_hold = monotonic() + self.DYN_RANGE_HOLD
        zctrl.follow_sent = value
        self.send_trigger_value(zctrl, None, coalesce=True, rest=value)

    def follow_write(self, zctrl, value):
        """(The trigger thread) Write value to a follower's port and hold it; if the port holds it already, the
        plugin would not see a change: another value first, for a hold"""
        port = getattr(zctrl, "follow_port", None)
        if port is not None and abs(port - value) < 1e-6:
            other = zctrl.follow_value
            if other is None or abs(other - value) < 1e-6:
                other = zctrl.value_max if value != zctrl.value_max else zctrl.value_min
            self.send_controller_value_now(zctrl, other)
            sleep(self.get_trigger_hold())
        self.send_controller_value_now(zctrl, value)
        zctrl.follow_port = value
        # (held too: a next value in the same period would hide this one, e.g. a turn back to the port's value)
        sleep(self.get_trigger_hold())

    # Modulation: values go as jalv commands (get_send_value()), batched per tick
    supports_modulation = True
    modulation_max_sends_per_tick = 16

    def send_controller_value(self, zctrl):
        renderer = getattr(zctrl, "mod_renderer", None)
        if renderer is not None and renderer.renderer_base_changed(zctrl):
            # Driven by the modulation renderer (zynmod, through the ring): the base goes to the
            # renderer, which writes the values (a value set on stdin would fight it), and to
            # jalv's automation base (what its presets and states store)
            self.send_automation_base(zctrl)
            return
        if zctrl.mod_offset is not None and getattr(zctrl, "tpi_slot", None) is not None and self.tpi is not None \
                and getattr(zctrl, "tpi_gen", None) == self.tpi_generation:
            # Automated through the ring: the modulation's next segment carries the new base (a
            # value set on stdin now would reach the plugin until the next segment); jalv's
            # automation base takes it
            self.send_automation_base(zctrl)
            return
        if zctrl.symbol == ENGINE_MIDI_CHAN_SYMBOL:
            # Not a plugin port: the chain's MIDI channel translation
            if zctrl.processor is not None:
                self.set_midi_chan(zctrl.processor)
            return
        if self.dyn_range_ctrls and self.dyn_range_ctrls.get(zctrl.symbol, False) is None:
            self.follow_send(zctrl)
            return
        if zctrl.engine_range and zctrl.symbol in self.dyn_range_ctrls:
            # An absolute value, through the plugin's <sym>_set trigger (only the last of a fast turn matters)
            zctrl.dyn_range_hold = monotonic() + self.DYN_RANGE_HOLD
            self.send_trigger_value(self.dyn_range_ctrls[zctrl.symbol], round(zctrl.value), coalesce=True)
            return
        if zctrl.is_trigger and not zctrl.midi_cc and not zctrl.is_path:
            self.send_trigger_value(zctrl)
        else:
            self.send_controller_value_now(zctrl)

    def send_automation_base(self, zctrl):
        """The base of a controller jalv's automation ring drives: "base N V" (jalv keeps it for
        "save preset" / "save state" and leaves the plugin's value alone; a control it doesn't
        drive any more, e.g. the segments not applied yet or released, it sets). jalv takes the
        base from the port when the automation starts, so a binding sends nothing then"""
        if zctrl.graph_path is None:
            return
        self.proc_cmd("base %d %.6f" % (zctrl.graph_path, zctrl.value))

    def send_controller_value_now(self, zctrl, value=None):
        if zctrl.midi_cc:
            self.send_controller_midi_cc(zctrl)
        else:
            self.proc_cmd(self.controller_cmd(zctrl, value))

    def send_controller_midi_cc(self, zctrl):
        try:
            lib_zyncore.zmop_send_ccontrol_change(zctrl.processor.chain.zmop_index,
                                                  zctrl.processor.midi_chan_engine,
                                                  zctrl.midi_cc,
                                                  zctrl.get_ctrl_midi_send_val())
        except Exception as e:
            logging.error(f"Can't send controller '{zctrl.symbol}' with CC{zctrl.midi_cc} to zmop {zctrl.processor.chain.zmop_index} => {e}")

    def controller_cmd(self, zctrl, value=None):
        """The jalv command setting zctrl's value: value (a trigger's firing or rest value), else
        get_send_value() (the base, or modulated the effective value)"""
        if zctrl.is_path:
            if zctrl.value:
                val = zctrl.value
            else:
                # Some engines (Ratatouille, Neuralrack) doesn't reset the path property when sending the null string
                val = '_'
            if zctrl.graph_path is not None:
                return f"set {zctrl.graph_path} {val}"
            return f"{zctrl.symbol}={val}"
        if value is None:
            value = zctrl.get_send_value()
        if zctrl.graph_path is not None:
            return "set %d %.6f" % (zctrl.graph_path, value)
        return "%s=%.6f" % (zctrl.symbol, value)

    def zctrl_supports_modulation(self, zctrl):
        # The engine channel isn't a value to modulate
        return zctrl.symbol != ENGINE_MIDI_CHAN_SYMBOL and super().zctrl_supports_modulation(zctrl)

    def send_modulated_values(self, zctrls):
        """One write to jalv's stdin for a modulation tick's values"""
        cmds = []
        for zctrl in zctrls:
            zctrl.mod_fb_hold_ts = monotonic() + MODULATION_FB_HOLD
            if hasattr(zctrl, "follow_port"):
                zctrl.follow_port = zctrl.get_send_value()
            if zctrl.midi_cc:
                self.send_controller_midi_cc(zctrl)
            else:
                cmds.append(self.controller_cmd(zctrl))
        if cmds:
            self.proc_cmd("\n".join(cmds))

    # ---------------------------------------------------------------------------
    # Shared by the jalv and CLAP engines (a host process per processor, jalv's line
    # protocol): the "Engine channel" controller, banks and presets from preset_info,
    # the preset commands, the plugin state in snapshots
    # ---------------------------------------------------------------------------

    # Labels of the "Engine channel" controller: value 0 = the chain's channel, N = MIDI channel N
    engine_midi_chan_labels = ["Chain"] + [str(i) for i in range(1, 17)]

    def add_engine_midi_chan_ctrl(self):
        """Add the "Engine channel" controller to the MIDI Controllers page (a page of its own if there is none or
        it's full; the MIDI Controllers pages go after the plugin's own, midi_ctrl_screens_last): the chain's MIDI channel is translated to it, e.g. to play a multitimbral plugin's part.
        Its default: engine_midi_chan_default()."""
        value = self.engine_midi_chan_default()
        # Copies: the lists may be a ctrlinfo module's, shared by all its engines
        self._ctrls = list(self._ctrls or []) + [[ENGINE_MIDI_CHAN_SYMBOL, {
            'name': "Engine channel",
            'short_name': "Engine chan",
            'value_max': self.engine_midi_chan_labels,
            'value': value,
            'value_default': value,
            'midi_autolearn': False
        }]]
        self._ctrl_screens = [[name, list(symbols)] for name, symbols in (self._ctrl_screens or [])]
        for screen in reversed(self._ctrl_screens):
            if screen[0].startswith('MIDI Controllers'):
                if len(screen[1]) < 4:
                    screen[1].append(ENGINE_MIDI_CHAN_SYMBOL)
                    return
                break
        n = sum(1 for screen in self._ctrl_screens if screen[0].startswith('MIDI Controllers'))
        name = 'MIDI Controllers' if n == 0 else f'MIDI Controllers {n + 1}'
        self._ctrl_screens.append([name, [ENGINE_MIDI_CHAN_SYMBOL]])

    def midi_ctrl_screens_last(self):
        """The MIDI Controllers pages (the standard MIDI controllers, the "Engine channel") after the
        plugin's own pages: its pages come first, and with controller paging 8 the windows of two
        screens pair the plugin's own pages (zynthian_ctrl_paging), not a leading MIDI page with them"""
        screens = self._ctrl_screens or []
        midi = [s for s in screens if s[0].startswith('MIDI Controllers')]
        if midi:
            self._ctrl_screens = [s for s in screens if not s[0].startswith('MIDI Controllers')] + midi

    def engine_midi_chan_default(self):
        """The "Engine channel" controller's default: 0, the chain's channel"""
        return 0

    def get_bank_list(self, processor=None):
        bank_list = []
        for bank_label, info in self.preset_info.items():
            if info['bank_url'] is None:
                bank_uri = ""
            else:
                bank_uri = str(info['bank_url'])
            bank_list.append((bank_uri, None, bank_label, None))
        if len(bank_list) == 0:
            bank_list.append(("", None, "None", None))
        return bank_list

    def set_bank(self, processor, bank):
        return True

    def get_preset_list(self, bank, processor=None):
        preset_list = []
        try:
            for info in self.preset_info[bank[2]]['presets']:
                title = info['label'].replace("_", " ").strip()
                preset_list.append([info['url'], None, title, bank[0]])
        except:
            preset_list.append(("", None, "", None))

        return preset_list

    def set_preset(self, processor, preset, preload=False):
        if not preset[0]:
            return
        self.proc_cmd(f"preset {preset[0]}")
        return True

    def cmp_presets(self, preset1, preset2):
        try:
            if preset1[0] == preset2[0]:
                return True
            else:
                return False
        except:
            return False

    def preset_exists(self, bank, preset_name):
        # TODO: This would be more robust using URI but that is created dynamically by save_preset()
        if not bank or bank[2] not in self.preset_info:
            return False
        try:
            for preset in self.preset_info[bank[2]]['presets']:
                if preset['label'] == preset_name:
                    return True
        except Exception as e:
            logging.error(e)
        return False

    def save_preset(self, bank, preset_name):
        if not bank:
            self.save_bank = ["", None, "None", None]
        else:
            self.save_bank = bank

        # Reset save_uri
        self.save_preset_uri = None
        self.save_preset_failed = False
        # Send "save preset" command to jalv
        if self.save_bank[0]:
            cmd = f"save preset {self.save_bank[0]},{preset_name}"
        else:
            cmd = f"save preset {preset_name}"
        #logging.debug(f"SAVE PRESET COMMAND => {cmd}")
        self.proc_cmd(cmd)
        # Wait for save preset feedback
        i = 0
        while i < 20 and self.save_preset_uri is None and not self.save_preset_failed:
            sleep(0.1)
            i += 1
        return self.save_preset_uri

    # ---------------------------------------------------------------------------
    # Plugin state in snapshots (docs/snapshot-plugin-state.md)
    # ---------------------------------------------------------------------------

    STATE_CMD_TIMEOUT = 10
    STATE_FILE = "state.ttl"  # what "save state" writes the plugin's state into (jalv: an LV2 state bundle's)
    STATE_FILES_MAX_SIZE = 16 * 1024 * 1024  # Larger states (e.g. samples) aren't saved

    def state_cmd(self, cmd):
        """Run jalv's "save state" / "load state" and wait for its reply: a "#STA>" line for this
        command ("saved DIR", "loaded FILE", "error save state: REASON", ...). Other output
        ("error: ..." lines of other commands) doesn't end the wait.

        Returns : the reply, or None (no jalv, or no reply in STATE_CMD_TIMEOUT)
        """
        if not self.proc:
            return None
        self.state_cmd_pending = " ".join(cmd.split(" ", 2)[:2])
        self.state_cmd_result = None
        self.state_cmd_done.clear()
        self.proc_cmd(cmd)
        if not self.state_cmd_done.wait(self.STATE_CMD_TIMEOUT):
            self.state_cmd_done.set()
            logging.error(f"{self.program} {self.jackname}: no reply to '{cmd}'")
        self.state_cmd_pending = None
        return self.state_cmd_result

    def state_plugin_id(self):
        """The plugin a state of get_plugin_state() is of (its "plugin")"""
        return self.plugin_url

    def get_plugin_state(self, processor):
        """The plugin's LV2 state (state:interface) for a snapshot: the bundle jalv's "save state"
        writes (manifest.ttl, state.ttl, files the plugin adds), its files' contents embedded.

        Returns : {"plugin": URI, "files": {name: text or {"base64": data}}} or None (no state)
        """
        if not self.has_lv2_state:
            return None
        tmp = tempfile.mkdtemp(prefix="zynthian-lv2state-")
        try:
            res = self.state_cmd(f"save state {tmp}")
            if not res or not res.startswith("saved "):
                if res:
                    logging.error(f"{self.program} {self.jackname}: can't save the plugin state => {res}")
                return None
            files = {}
            size = 0
            for root, dirs, fnames in os.walk(tmp):
                for fname in sorted(fnames):
                    fpath = os.path.join(root, fname)
                    rpath = os.path.relpath(fpath, tmp)
                    size += os.path.getsize(fpath)
                    if size > self.STATE_FILES_MAX_SIZE:
                        logging.error(f"{processor.get_basepath()}: plugin state larger than"
                                      f" {self.STATE_FILES_MAX_SIZE} bytes => not saved")
                        return None
                    with open(fpath, "rb") as fh:
                        data = fh.read()
                    try:
                        files[rpath] = data.decode("utf-8")
                    except UnicodeDecodeError:
                        files[rpath] = {"base64": base64.b64encode(data).decode("ascii")}
            if self.STATE_FILE not in files:
                return None
            return {"plugin": self.state_plugin_id(), "files": files}
        except Exception as e:
            logging.error(f"{processor.get_basepath()}: can't get the plugin state => {e}")
            return None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def set_plugin_state(self, processor, lv2_state):
        """Restore a plugin state saved by get_plugin_state()

        Returns : True if restored
        """
        try:
            if lv2_state.get("plugin") != self.state_plugin_id():
                logging.warning(f"{processor.get_basepath()}: plugin state of another plugin"
                                f" ({lv2_state.get('plugin')}) => ignored")
                return False
            files = lv2_state["files"]
            if self.STATE_FILE not in files:
                return False
            # One directory per jalv instance, kept until the next restore: plugins may refer to
            # their files in it
            dpath = os.path.join(tempfile.gettempdir(), "zynthian-lv2state", self.jackname)
            shutil.rmtree(dpath, ignore_errors=True)
            for rpath, data in files.items():
                fpath = os.path.normpath(os.path.join(dpath, rpath))
                if not fpath.startswith(dpath + os.sep):
                    logging.warning(f"{processor.get_basepath()}: plugin state file '{rpath}' outside its bundle => ignored")
                    continue
                os.makedirs(os.path.dirname(fpath), exist_ok=True)
                if isinstance(data, dict):
                    data = base64.b64decode(data["base64"])
                else:
                    data = data.encode("utf-8")
                with open(fpath, "wb") as fh:
                    fh.write(data)
            res = self.state_cmd(f"load state {dpath}")
            if res and res.startswith("loaded "):
                return True
            if res:
                logging.error(f"{self.program} {self.jackname}: can't load the plugin state => {res}")
        except Exception as e:
            logging.error(f"{processor.get_basepath()}: can't restore the plugin state => {e}")
        return False

    # Timed automation (docs/modulation.md "Timed automation"): a shared memory area per jalv
    # (zynlibs/zyntpi, jalv's tpi.h) for timed and ramped values, written by the modulation tick
    # and the modulation renderer (zynmod, docs/zynmod.md: its own ring). jalv gets it as an
    # inherited memfd (--automation-fd) and says "#AUT> ready v1 N" before its prompt; without the
    # option (an older jalv), libzyntpi or that line, the values go to stdin. The area's fd stays
    # open here: the renderer maps it when it has a target in this jalv. With --automation-order
    # (newer jalvs) jalv registers its order port automation_in ("#AUT> order PORT"): the
    # renderer's order_out connected to it runs the renderer first in each cycle.
    supports_timed_automation = True
    modulation_max_timed_per_tick = 256
    tpi = None                  # zyntpi.TpiArea, while jalv reads it
    tpi_generation = 0          # counts the areas: a restarted jalv has a new one
    tpi_order_port = None       # jalv's order port (automation_in), while it has one
    jalv_automation_support = {}  # The automation options a jalv binary has (a set), indexed by binary
    automation_programs = ("jalv", "jalv.gtk3")  # the host programs with timed automation (not jalv.qt5)

    def jalv_automation_options(self):
        """The automation options of this jalv binary: a set of "--automation-fd", "--automation-order" """
        jalv_bin = self.command[0]
        try:
            return self.jalv_automation_support[jalv_bin]
        except KeyError:
            pass
        try:
            res = run([jalv_bin, "-h"], env=self.command_env, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT,
                      text=True, timeout=5)
            options = {o for o in ("--automation-fd", "--automation-order") if o in res.stdout}
        except Exception as e:
            logging.warning(f"Can't run '{jalv_bin} -h' => {e}")
            options = set()
        logging.info(f"'{jalv_bin}' {'has' if '--automation-fd' in options else 'has no'} timed automation"
                     f" (--automation-fd){', with the order port' if '--automation-order' in options else ''}")
        self.jalv_automation_support[jalv_bin] = options
        return options

    def jalv_has_automation_option(self):
        return "--automation-fd" in self.jalv_automation_options()

    def timed_automation_wanted(self):
        """Timed automation for this jalv: not switched off (ZYNTHIAN_MODULATION_TIMED=0), jalv has
        the option, libzyntpi loads"""
        if os.environ.get("ZYNTHIAN_MODULATION_TIMED", "1") == "0":
            return False
        if os.path.basename(self.command[0]) not in self.automation_programs:
            return False
        return self.jalv_has_automation_option() and zyntpi.load_lib() is not None

    def _strip_automation_args(self):
        if "--automation-fd" in self.command:
            i = self.command.index("--automation-fd")
            del self.command[i:i + 2]
        if "--automation-order" in self.command:
            self.command.remove("--automation-order")

    def timed_automation_prepare(self):
        """Before jalv starts: a new area and its --automation-fd argument. Returns the fds to
        pass (Popen pass_fds)"""
        self.timed_automation_release()
        self._strip_automation_args()
        self._tpi_starting = None
        if not self.timed_automation_wanted():
            return ()
        try:
            area = zyntpi.TpiArea()
        except Exception as e:
            logging.warning(f"{self.program} {self.jackname}: no timed automation => {e}")
            return ()
        self.command[-1:-1] = ["--automation-fd", str(area.fd())]
        if "--automation-order" in self.jalv_automation_options():
            self.command[-1:-1] = ["--automation-order"]
        self._tpi_starting = area
        return (area.fd(),)

    def timed_automation_started(self, output):
        """jalv started (output: what it printed before its prompt; None: it failed): use the area
        if it said "#AUT> ready v1 N" """
        area = getattr(self, "_tpi_starting", None)
        self._tpi_starting = None
        self._strip_automation_args()
        if area is None:
            return
        # (the fd stays open: the modulation renderer maps the area from it)
        ready = re.search(r"^#AUT> ready v(\d+) (\d+)", output or "", re.MULTILINE)
        order = re.search(r"^#AUT> order (\S+)", output or "", re.MULTILINE)
        if ready and int(ready.group(1)) == zyntpi.TPI_VERSION and area.claim(zyntpi.SLOT_HOST) \
                and area.claim(zyntpi.SLOT_HOST_ASAP):
            with self.tpi_lock():
                self.tpi = area
                self.tpi_generation = next(_tpi_generations)
                self.tpi_order_port = order.group(1) if order else None
            logging.info(f"{self.program} {self.jackname}: timed automation ({ready.group(2)} controls"
                         f"{', order port ' + self.tpi_order_port if self.tpi_order_port else ''})")
            self.learn_control_indices()
        else:
            if output is not None:
                error = re.search(r"^#AUT> error (.*)$", output, re.MULTILINE)
                logging.warning(f"{self.program} {self.jackname}: no timed automation"
                                f" ({error.group(1) if error else 'no #AUT> ready'}) => stdin")
            area.free()

    def timed_automation_release(self):
        """The area goes (jalv stopped or restarting)"""
        with self.tpi_lock():
            area = self.tpi
            self.tpi = None
            self.tpi_order_port = None
        if area is not None:
            area.free()

    def tpi_lock(self):
        lock = self.__dict__.get("_tpi_lock")
        if lock is None:
            from threading import Lock
            lock = self.__dict__.setdefault("_tpi_lock", Lock())
        return lock

    def timed_automation_ready(self):
        return self.tpi is not None

    ctr_index_only_until = 0.0  # until then (or the end of the answer) #CTR> lines give indices only

    def learn_control_indices(self):
        """Ask jalv for its controls ("controls"), to learn every control index (zctrl.graph_path)
        at once: otherwise only an echo tells it, and a controller that never changed can't be
        written through the ring (the modulation renderer's targets, the tick's timed records).
        The answer's values are ignored"""
        self.ctr_index_only_until = monotonic() + 2.0
        try:
            self.proc_cmd("controls")
        except Exception as e:
            self.ctr_index_only_until = 0.0
            logging.warning(f"{self.program} {self.jackname}: can't ask for the control indices => {e}")

    def timed_automation_fd(self):
        """The area's memfd for the modulation renderer (it maps it itself), -1 without an area"""
        area = self.tpi
        return area.fd() if area is not None else -1

    def timed_automation_order_port(self):
        """jalv's order port (automation_in), None without (an older jalv)"""
        return self.tpi_order_port if self.tpi is not None else None

    def timed_target_ok(self, zctrl):
        """True if zctrl can be automated through the ring: a plain value with its control index
        known (the paths, triggers, value followers, dynamic ranges, MIDI CC controllers and the
        engine channel keep their own send paths, as in send_controller_value)"""
        return (zctrl.graph_path is not None and not zctrl.is_path and not zctrl.is_trigger
                and not zctrl.midi_cc and zctrl.symbol != ENGINE_MIDI_CHAN_SYMBOL
                and not (self.dyn_range_ctrls and zctrl.symbol in self.dyn_range_ctrls)
                and not zctrl.engine_range)

    def send_timed_values(self, entries):
        """Write a tick's records: entries of (zctrl, slot, kind, t_us, dur_us, value, flags), one
        write per ring. Returns the zctrls whose records weren't written (no ring, ring full)"""
        by_slot = {}
        now = monotonic()
        for zctrl, slot, kind, t_us, dur_us, value, flags in entries:
            by_slot.setdefault(slot, []).append((zctrl, zyntpi.pack(kind, zctrl.graph_path, value, t_us, dur_us, flags)))
            zctrl.mod_fb_hold_ts = now + MODULATION_FB_HOLD
            if hasattr(zctrl, "follow_port"):
                zctrl.follow_port = value
        unsent = []
        with self.tpi_lock():
            area = self.tpi
            for slot, recs in by_slot.items():
                n = area.write(slot, b"".join(r for z, r in recs)) if area is not None else 0
                # Records of one zctrl are adjacent: those from the first unwritten one on are lost
                for zctrl, rec in recs[n:]:
                    if not unsent or unsent[-1] is not zctrl:
                        unsent.append(zctrl)
        return unsent

    def timed_automation_stats(self):
        """The rings' counters (for checks and measurements), or None"""
        with self.tpi_lock():
            area = self.tpi
            if area is None:
                return None
            return {slot: area.ring_stats(slot) for slot in (zyntpi.SLOT_HOST, zyntpi.SLOT_HOST_ASAP)}


# ------------------------------------------------------------------------------
# Jalv Engine Class => Engine for LV2 plugins
# ------------------------------------------------------------------------------

camel_split_re = re.compile(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])')


class zynthian_engine_jalv(zynthian_engine_jalv_base):

    # ------------------------------------------------------------------------------
    # Custom plugin info
    # ------------------------------------------------------------------------------

    rbpi_version = os.environ.get('RBPI_VERSION', "")
    if not rbpi_version or "Raspberry Pi 4" in rbpi_version:
        # Not a Raspberry Pi (desktop) => as capable as a Pi 4
        rpi = "RPi4"
    elif "Raspberry Pi 3" in rbpi_version:
        rpi = "RPi3"
    else:
        rpi = "RPi2"

    # Plugins that required different GUI toolkit to that advertised or cannot run native GUI on Zynthian
    broken_ui = {
        # 'http://calf.sourceforge.net/plugins/Monosynth': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://calf.sourceforge.net/plugins/Organ': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://nickbailey.co.nr/triceratops': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # 'http://code.google.com/p/amsynth/amsynth': {"RPi4:":True, "RPi3": False, "RPi2": False },
        # Disable because CPU usage and widget implemented in main UI
        'http://gareus.org/oss/lv2/tuna#one': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False},
        # Disable because CPU usage and widget implemented in main UI
        'http://gareus.org/oss/lv2/tuna#mod': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False},
        # "http://tytel.org/helm": {"RPi5": False, "RPi4": False, "RPi3": True, "RPi2": False},				 # Better CPU with gtk but only qt4 works on RPi4
        'https://git.code.sf.net/p/qmidiarp/arp': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'https://git.code.sf.net/p/qmidiarp/lfo': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'https://git.code.sf.net/p/qmidiarp/seq': {"RPi5": "X11UI", "RPi4": "X11UI", "RPi3": "X11UI", "RPi2": "X11UI"},
        'http://distrho.sf.net/plugins/3BandEQ': {"RPi5": False, "RPi4": False, "RPi3": False, "RPi2": False}
    }

    # For certain plugins its beneficial to set parameters not set
    # in preset files to their default values, for consistent loading
    # of preset files in the event of the parameter list being
    # extended from one plugin version to the next. For these we add
    # -D to the jalv argument list.

    plugins_custom_jalv_args = {
        'https://butoba.net/homepage/mimid.html': [ "-D" ]
    }

    dsp56300_plugins = ["Osirus", "OsTIrus", "Vavra", "Xenia", "JE8086", "NodalRed2x"]

    # ------------------------------------------------------------------------------
    # Native formats configuration (used by zynapi_install, preset converter, etc.)
    # ------------------------------------------------------------------------------

    plugin2native_ext = {
        "Dexed": "syx",
        "synthv1": "synthv1",
        "padthv1": "padthv1",
        "Obxd": "fxb"
        # "Helm": "helm"
    }

    plugin2preset2lv2_format = {
        "Dexed": "dx7syx",
        "synthv1": "synthv1",
        "padthv1": "padthv1",
        "Obxd": "obxdfxb"
        # "Helm": "helm"
    }

    plugin2native_presets_dir = {
        "TAL U-No-LX-V2": f"{zynthian_paths.my_data_dir}/presets/TAL-U-No-LX",
        "Vavra": f"{zynthian_paths.my_data_dir}/presets/Vavra",
        "Xenia": f"{zynthian_paths.my_data_dir}/presets/Xenia"
    }

    # ---------------------------------------------------------------------------
    # Custom controller pages
    # ---------------------------------------------------------------------------

    plugin_ctrl_info = {
        "ctrls": {
            'breath': [2, 64],
            'volume': [7, 98],
            'panning': [10, 64],
            'modulation wheel': [1, 0],
            'expression': [11, 64],
            'filter cutoff': [74, 64],
            'filter resonance': [71, 64],
            'reverb': [91, 127],
            'chorus': [93, 127]
        },
        "ctrl_screens": {
            '_default_synth': ['modulation wheel'],
            'Calf Monosynth': ['modulation wheel'],
            'Calf Organ': [],
            'Dexed': [],
            'Fabla': [],
            'Foo YC20 Organ': [],
            'Helm': [],
            'MDA DX10': ['volume', 'modulation wheel'],
            'MDA JX10': ['volume', 'modulation wheel'],
            'MDA ePiano': ['volume', 'modulation wheel'],
            'MDA Piano': ['volume', 'modulation wheel'],
            'Nekobi': [],
            'Noize Mak3r': [],
            'Obxd': ['modulation wheel'],
            'Pianoteq 7 Stage': [],
            'Pianoteq 8 Stage': [],
            'Pianoteq 9 Stage': [],
            'Pianoteq 7': [],
            'Pianoteq 8': [],
            'Pianoteq 9': [],
            'Raffo Synth': [],
            'Red Zeppelin 5': [],
            'reMID': ['volume'],
            'String machine': [],
            'synthv1': [],
            'Surge': ['modulation wheel'],
            'padthv1': [],
            'VirtualJV': ['modulation wheel', 'expression', 'reverb', 'chorus'],
            'Vex': [],
            'amsynth': ['modulation wheel'],
            'JC303': [],
            'Novachord': []
        }
    }

    def engine_midi_chan_default(self):
        """The dsp56300 plugins (Osirus, ...) default to channel 1, the channel they play on"""
        return 1 if self.plugin_name in self.dsp56300_plugins else 0

    # ----------------------------------------------------------------------------
    # ZynAPI variables
    # ----------------------------------------------------------------------------

    zynapi_instance = None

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

        self.type = self.eng_info["TYPE"]
        self.name = "Jalv/" + self.eng_info["NAME"]
        self.nickname = eng_code
        self.plugin_name = self.eng_info["NAME"]
        self.plugin_url = self.eng_info['URL']

        self.bypass_zctrl = None

        # WARNING Show all controllers for Gareus Meters, as they seem to be wrongly marked with property "not_on_gui"
        if self.plugin_url.startswith("http://gareus.org/oss/lv2/meters"):
            self.ignore_not_on_gui = True
        else:
            self.ignore_not_on_gui = False

        self.custom_gui_generation = None

        self.native_gui = False
        self.native_gui_classes = frozenset()  # all its UI classes, in a session with plugin windows (set_host_command)
        self.minimize_native_gui = False
        if 'UI' in self.eng_info:
            if self.plugin_url in self.broken_ui:
                self.native_gui = self.broken_ui[self.plugin_url][self.rpi]
            else:
                self.native_gui = self.eng_info['UI']

        if not dryrun:
            if jackname:
                self.jackname = jackname
            else:
                self.jackname = self.chain_manager.get_next_jackname(self.plugin_name)

            logging.debug("CREATING JALV ENGINE => {}".format(self.jackname))

            self.set_host_command()

            # Add custom (per-plugin) jalv arguments:
            if self.plugin_url in self.plugins_custom_jalv_args:
                self.command = self.command[:1] + self.plugins_custom_jalv_args[self.plugin_url] + self.command[1:]

            # Use jalv's development version =>
            #self.command[0] = "/zynthian/zynthian-sw/jalv_asyncli/build/" + self.command[0]
            self.command_prompt = ">"
            # Jalv which uses PWD as the root for presets
            self.command_cwd = zynthian_engine.my_data_dir + "/presets/lv2"

            # Setup MIDI Controllers
            self._ctrls = []
            self._ctrl_screens = []

            # Search for a custom controller config for this plugin
            module_name = f"zyngine.ctrlinfo.ctrlinfo_{self.plugin_name}"
            if module_name in sys.modules:
                try:
                    self._ctrls = getattr(sys.modules[module_name], "ctrls", None)
                    self._ctrl_screens = getattr(sys.modules[module_name], "ctrl_screens", None)
                    logging.info("Using custom MIDI controllers file for '{}'.".format(self.plugin_name))
                except Exception as e:
                    logging.error(f"Wrong ctrlinfo module => {e}")

            # If not available or wrong, take from hardcoded controller configs
            if not self._ctrls or not self._ctrl_screens:
                self._ctrls = []
                self._ctrl_screens = []
                try:
                    if self.plugin_name in self.plugin_ctrl_info['ctrl_screens']:
                        logging.info("Using custom MIDI controllers for '{}'.".format(self.plugin_name))
                        ctrl_screens = self.plugin_ctrl_info['ctrl_screens'][self.plugin_name]
                    elif self.type == 'MIDI Synth':
                        logging.info("Using default MIDI controllers for '{}'.".format(self.plugin_name))
                        ctrl_screens = self.plugin_ctrl_info['ctrl_screens']['_default_synth']
                    else:
                        ctrl_screens = None
                    if ctrl_screens:
                        self._ctrl_screens = [['MIDI Controllers', copy.copy(ctrl_screens)]]
                        for ctrl_name in ctrl_screens:
                            self._ctrls.append([ctrl_name] + self.plugin_ctrl_info['ctrls'][ctrl_name])
                except Exception as e:
                    logging.error(f"Error setting MIDI controllers for '{self.plugin_name}' => {e}")

            if self.type == 'MIDI Synth':
                self.add_engine_midi_chan_ctrl()

            #logging.debug(f"CTRLS => {self._ctrls}")
            #logging.debug(f"CTRL_SCREENS => {self._ctrl_screens}")

            # Reload LV2 data if bundles were added or updated
            zynthian_lv2.check_lv2_changes()

            # Generate LV2-Plugin Controllers
            self.lv2_monitors_dict = {}
            self.lv2_zctrl_dict = self.get_lv2_controllers_dict()
            self.dyn_range_find()
            self.generate_ctrl_screens(self.lv2_zctrl_dict)
            self.midi_ctrl_screens_last()
            self.has_lv2_state = zynthian_lv2.plugin_has_state(self.plugin_url)

            # Look for a custom GUI
            self.custom_gui_fpath = self.get_custom_gui_fpath()

            # The CV ports, known before jalv registers them (autoconnect: get_cv_port_names)
            self.lv2_cv_symbols = [p['symbol'] for p in zynthian_lv2.get_plugin_cv_ports(self.plugin_url)]
            # The audio inputs (a synth with audio inputs gets its chain's audio input)
            self.lv2_audio_in_symbols = zynthian_lv2.get_plugin_audio_inputs(self.plugin_url)

            # Instance jalv host with the plugin URI
            self.dyn_range_command()
            output = self.start()
            if not self.proc:
                raise RuntimeError(f"Can't start jalv for plugin '{self.plugin_name}'")
            self.log_modulation_ports()

        # Get bank & presets info
        self.load_preset_info()

        self.reset()

    def set_host_command(self):
        """The host's command line and environment: console jalv with the plugin's X11 UI on demand
        (--x11-ui) in a session that shows plugin windows, a GUI frontend on a remote display, else
        the plain console jalv"""
        # The classes of the plugin's UIs, all of them (the preferred one, native_gui, may be a Qt one
        # where the plugin has an X11 UI too: rncbc's)
        self.native_gui_classes = zynthian_lv2.get_plugin_ui_classes(self.plugin_url) \
            if self.native_gui_session() else frozenset()
        if self.native_gui_on_demand():
            # A session that can show plugin windows (ZYNTHIAN_NATIVE_GUI, zynthian's niri
            # session), a plugin with an X11 UI: the console jalv shows it in an X11 window of its
            # own on "ui show" (--x11-ui, zynthian-jalv; no GTK: 17-56 MB and 4-5 threads less than a
            # jalv.gtk3 -H, docs/desktop.md "Plugin GUIs"). X11 windows show at native pixels (xwayland-satellite): DPF plugins
            # scale themselves by DPF_SCALE_FACTOR (ZYNTHIAN_NATIVE_GUI_SCALE, the session's
            # output scale). Qt plugins (rncbc's X11 UIs are Qt ones) on xcb.
            self.command = ["jalv", "--x11-ui", "-n", self.jackname, self.plugin_url]
            set_plugin_qt_platform(self.command_env, "xcb")
            gui_scale = os.environ.get("ZYNTHIAN_NATIVE_GUI_SCALE")
            if gui_scale:
                self.command_env["DPF_SCALE_FACTOR"] = gui_scale
        elif self.config_remote_display() and self.native_gui:
            if self.native_gui == "UI":
                self.command = ["jalv", "-s", "-n", self.jackname, self.plugin_url]
            else:
                if self.native_gui == "Qt5UI":
                    jalv_bin = "jalv.qt5"
                elif self.native_gui == "Qt4UI":
                    # jalv_bin = "jalv.qt4"
                    jalv_bin = "jalv.gtk3"
                else:  # elif self.native_gui=="X11UI":
                    jalv_bin = "jalv.gtk3"
                    if not self.native_gui:
                        self.minimize_native_gui = True
                self.command = [jalv_bin, "--jack-name", self.jackname, self.plugin_url]
            # a remote X11 display (DISPLAY, config_remote_display)
            set_plugin_qt_platform(self.command_env, "xcb")
        else:
            self.command = ["jalv", "-n", self.jackname, self.plugin_url]
            set_plugin_qt_platform(self.command_env, "offscreen")
            # Some plugins need a X11 display for running headless (QT5, QT6),
            # but some others can't run headless if there is a valid DISPLAY defined
            if not self.plugin_name.endswith("v1"):
                self.command_env['DISPLAY'] = "X"

    def load_preset_info(self):
        # The plugin may have rewritten its presets when jalv instantiated it => regenerate the cache if so
        try:
            zynthian_lv2.refresh_plugin_presets_cache(self.plugin_url, self.plugin_name)
        except Exception as e:
            logging.error(f"Can't refresh presets cache for '{self.plugin_name}' => {e}")
        self.preset_info = zynthian_lv2.get_plugin_presets_cache(self.plugin_name)

    def get_pref_key(self):
        """Engine preferences are per plugin, whatever the instance"""
        return self.plugin_url

    def get_custom_gui_widgets(self):
        """The zynthian widgets declared in the LV2 data for this plugin (plugin bundle or extension bundles,
        built-in or user), the default one first"""
        try:
            return zynthian_lv2.get_plugin_zyngui_widgets(self.plugin_url)
        except Exception as e:
            # A widget problem must never prevent the plugin from loading
            logging.error(f"Can't get zynthian widgets for '{self.plugin_name}' => {e}")
            return []

    def get_custom_gui_fpath(self):
        """Find the zynthian widget for this plugin: the one the user chose, or else the default one of
        the zyngui:widget UIs declared in the LV2 data."""
        self.custom_gui_generation = (zynthian_lv2.lv2_generation, engine_prefs.generation)
        self.custom_gui_help_fpath = None
        uri = self.get_custom_gui_widget()
        for widget in self.get_custom_gui_widgets():
            if widget['uri'] == uri:
                logging.info(f"Using {'user' if widget['user'] else 'built-in'} zynthian widget <{widget['uri']}> from '{widget['fpath']}'")
                self.custom_gui_help_fpath = widget['help']
                return widget['fpath']
        return None

    def set_custom_gui_widget(self, uri):
        if super().set_custom_gui_widget(uri):
            self.refresh_custom_gui()
            return True
        return False

    def refresh_custom_gui(self):
        """Look for the widget again if LV2 data changed (widget bundle added, removed or updated) or if the
        user chose another widget"""
        zynthian_lv2.check_lv2_changes()
        if self.custom_gui_generation != (zynthian_lv2.lv2_generation, engine_prefs.generation):
            fpath = self.get_custom_gui_fpath()
            if fpath != self.custom_gui_fpath:
                logging.info(f"Widget for '{self.plugin_name}' changed: {self.custom_gui_fpath} => {fpath}")
                self.custom_gui_fpath = fpath

    # ---------------------------------------------------------------------------
    # Subprocess Management & IPC
    # ---------------------------------------------------------------------------

    # Small LV2 world (jalv -B): jalv loads only the plugin's bundles instead of all of LV2_PATH,
    # which takes most of a jalv start on a Pi with ~500 bundles. jalv falls back to all bundles
    # if the plugin isn't among them.
    # Both frontends: the console jalv and jalv.gtk3 (a remote display; zynthian-jalv-gtk r4).
    jalv_bundles_support = {}  # Whether a jalv binary has -B, indexed by binary

    def jalv_has_bundles_option(self):
        jalv_bin = self.command[0]
        try:
            return self.jalv_bundles_support[jalv_bin]
        except KeyError:
            pass
        start = monotonic()
        try:
            res = run([jalv_bin, "-h"], env=self.command_env, stdin=DEVNULL, stdout=PIPE, stderr=STDOUT,
                      text=True, timeout=5)
            # console jalv: "  -B DIRS ...", jalv.gtk3 (GOption): "  -B, --bundles=DIRS ..."
            supported = re.search(r"^\s+-B[ ,]", res.stdout, re.MULTILINE) is not None
        except Exception as e:
            logging.warning(f"Can't run '{jalv_bin} -h' => {e}")
            supported = False
        logging.info(f"'{jalv_bin}' {'loads plugin bundles only (-B)' if supported else 'has no -B option'}"
                     f" ({monotonic() - start:.2f} s)")
        self.jalv_bundles_support[jalv_bin] = supported
        return supported

    def set_command_bundles(self):
        """Pass the plugin's LV2 bundles to jalv (-B), computed at each start: user presets may
        have been saved since the last one"""
        if "-B" in self.command:
            i = self.command.index("-B")
            del self.command[i:i + 2]
        if self.command[0] not in ("jalv", "jalv.gtk3") or not self.jalv_has_bundles_option():
            return
        try:
            bundles = zynthian_lv2.get_plugin_bundles(self.plugin_url)
        except Exception as e:
            logging.error(f"Can't get the LV2 bundles of '{self.plugin_name}' => {e}")
            bundles = None
        if bundles and not any(":" in b for b in bundles):
            self.command[1:1] = ["-B", ":".join(bundles)]
        else:
            logging.warning(f"jalv {self.plugin_name}: no -B bundle list => it loads all of LV2_PATH")

    def start(self):
        if not self.proc:
            self.set_command_bundles()
        output = super().start()
        if output:
            for line in output.split("\n"):
                # jalv's own warnings and errors at start (on stderr, read with stdout)
                if "Plugin not in -B bundles" in line:
                    logging.warning(f"jalv {self.jackname}: plugin {self.plugin_url} not in its -B bundles"
                                    " => it loaded all of LV2_PATH (slower start)")
                elif line.startswith(("error:", "warning:")):
                    logging.warning(f"jalv {self.jackname}: {line}")
        return output

    # Plugin GUI on demand (console jalv --x11-ui, zynthian-jalv): in sessions that set
    # ZYNTHIAN_NATIVE_GUI and have an X11 display (zynthian's niri session), for plugins with an X11
    # UI (also beside a Qt or GTK one); a plugin with GTK or Qt UIs only has none there. Not for a
    # plugin whose UI is off (broken_ui: False)
    def native_gui_on_demand(self):
        return (self.native_gui_session()
                and bool(self.native_gui)
                and "X11UI" in self.native_gui_classes)

    # jalv --x11-ui's reasons for a plugin without a window it can show
    NO_WINDOW_PLUGIN = ("the plugin has no X11 UI", "the UI didn't instantiate")

    # Resize and minimize window for auto-generated native GUIs
    def minimize_autogenerated_gui(self):
        if self.minimize_native_gui:
            count = 0
            while count < 5:
                try:
                    window_id = check_output(["xdotool", "getactivewindow"], env=self.command_env, stderr=STDOUT)
                    if int(window_id) > 0:
                        check_output(["xdotool", "windowsize", window_id, "500", "500"], env=self.command_env, stderr=STDOUT)
                        check_output(["xdotool", "windowminimize", window_id], env=self.command_env, stderr=STDOUT)
                        return True
                except Exception as e:
                    pass
                sleep(0.1)
                count += 1
            return False
        return None

    # ---------------------------------------------------------------------------
    # MIDI Channel Management
    # ---------------------------------------------------------------------------

    def set_midi_chan(self, processor):
        super().set_midi_chan(processor)
        # The dsp56300 plugins (engine channel 1) get it from the "Engine channel" controller's default
        if self.plugin_name == "Triceratops":
            self.lv2_zctrl_dict["midi_channel"].set_value(processor.midi_chan_engine + 1.5)
        elif self.plugin_name.startswith("SO-"):
            self.lv2_zctrl_dict["channel"].set_value(processor.midi_chan_engine)

    # ----------------------------------------------------------------------------
    # Bank Managament
    # ----------------------------------------------------------------------------

    def get_user_bank_urid(self, bank_name):
        return "file://{}/presets/lv2/{}.presets.lv2/{}".format(self.my_data_dir,
                                                                zynthian_engine_jalv.sanitize_text(self.plugin_name),
                                                                zynthian_engine_jalv.sanitize_text(bank_name))

    def create_user_bank(self, bank_name):
        bundle_path = "{}/presets/lv2/{}.presets.lv2".format(
            self.my_data_dir, zynthian_engine_jalv.sanitize_text(self.plugin_name))
        fpath = bundle_path + "/manifest.ttl"

        bank_id = zynthian_engine_jalv.sanitize_text(bank_name)
        bank_ttl = "\n<{}>\n".format(bank_id)
        bank_ttl += "\ta pset:Bank ;\n"
        bank_ttl += "\tlv2:appliesTo <{}> ;\n".format(self.plugin_url)
        bank_ttl += "\trdfs:label \"{}\" .\n".format(bank_name)

        # The bundle doesn't exist until the first user preset of this plugin is saved
        if not os.path.isfile(fpath):
            os.makedirs(bundle_path, exist_ok=True)
            bank_ttl = ("@prefix lv2: <http://lv2plug.in/ns/lv2core#> .\n"
                        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
                        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n") + bank_ttl

        with open(fpath, 'a+') as f:
            f.write(bank_ttl)

        # Cache is updated when saving the preset

    def rename_user_bank(self, bank, new_bank_name):
        if self.is_preset_user(bank):
            try:
                # TODO: This changes position of bank in list - Suggest using bank URI as key in preset_info
                zynthian_engine_jalv.lv2_rename_bank(bank[0], new_bank_name)
            except Exception as e:
                logging.error(e)

            # Update cache
            self.chain_manager.reload_engine_preset_info(self.nickname)
            #try:
            #    self.preset_info[new_bank_name] = self.preset_info.pop(bank[2])
            #    zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
            #except Exception as e:
            #    logging.error(e)

    def remove_user_bank(self, bank):
        if self.is_preset_user(bank):
            try:
                zynthian_engine_jalv.lv2_remove_bank(bank)
            except Exception as e:
                logging.error(e)

            # Update cache
            self.chain_manager.reload_engine_preset_info(self.nickname)
            #if bank[2] in self.preset_info:
            #    try:
            #        self.preset_info.pop(bank[2])
            #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
            #    except Exception as e:
            #        logging.error(e)

    def delete_user_bank(self, bank):
        if self.is_preset_user(bank):
            try:
                for preset in list(self.preset_info[bank[2]]['presets']):
                    # delete_preset takes a preset list entry (url, None, label, bank url), not the url alone
                    self.delete_preset(bank, (preset['url'], None, preset['label'], bank[0]), refresh_cache=False)
                self.remove_user_bank(bank)
                # TODO: self.processors[0].load_preset_list()
            except Exception as e:
                logging.error(e)

    # ----------------------------------------------------------------------------
    # Preset Management
    # ----------------------------------------------------------------------------

    def is_preset_user(self, preset):
        return isinstance(preset[0], str) and preset[0].startswith(f"file://{self.my_data_dir}/presets/lv2/")

    # Currently not used
    def add_preset(self, preset_uri, preset_name):
        logging.info(f"Add preset '{preset_name}' => {preset_uri}")
        # TODO: Re-order cache after adding!
        # Add to cache
        try:
            # Add bank if needed
            if self.save_bank[2] not in self.preset_info:
                self.preset_info[self.save_bank[2]] = {
                    'bank_url': self.save_bank[0],
                    'presets': []
                }
            # Add preset
            if not self.preset_exists(self.save_bank, preset_name):
                self.preset_info[self.save_bank[2]]['presets'].append(
                    {'label': preset_name,
                     "url": preset_uri})
                # Save presets cache
                zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                # If added, return true
                return True
        except Exception as e:
            logging.error(e)
        return False

    def delete_preset(self, bank, preset, refresh_cache=True):
        if self.is_preset_user(preset):
            try:
                # Remove from LV2 ttl
                zynthian_engine_jalv.lv2_remove_preset(preset[0])
                # Remove from  cache
                if refresh_cache:
                    self.chain_manager.reload_engine_preset_info(self.nickname)
                    #for i, p in enumerate(self.preset_info[bank[2]]['presets']):
                    #    if p['url'] == preset[0]:
                    #        del self.preset_info[bank[2]]['presets'][i]
                    #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                    #        break
            except Exception as e:
                logging.error(e)

        # Return number of remaining presets in bank
        try:
            n = len(self.preset_info[bank[2]]['presets'])
            if n > 0:
                return n
        except Exception as e:
            pass
        # If user bank is empty, delete it!
        zynthian_engine_jalv.lv2_remove_bank(bank)
        return 0

    def rename_preset(self, bank, preset, new_preset_name):
        if self.is_preset_user(preset):
            try:
                # Update LV2 ttl
                zynthian_engine_jalv.lv2_rename_preset(preset[0], new_preset_name)
                # Update cache
                self.chain_manager.reload_engine_preset_info(self.nickname)
                #for i, p in enumerate(self.preset_info[bank[2]]['presets']):
                #    if p['url'] == preset[0]:
                #        self.preset_info[bank[2]]['presets'][i]['label'] = new_preset_name
                #        zynthian_lv2.save_plugin_presets_cache(self.plugin_name, self.preset_info)
                #        break
            except Exception as e:
                logging.error(e)

    # ----------------------------------------------------------------------------
    # Controllers Managament
    # ----------------------------------------------------------------------------

    # Customize the data for a LV2 controller
    # Returns False if controller must be ignored
    def customize_lv2_controller(self, info):
        # Restrict to Channel 1 for DSP56300 plugins
        # TODO => Implement multi-timbral jalv engines
        if self.plugin_name in self.dsp56300_plugins:
            parts = info['name'].split(" ")
            if parts[0] == "Ch":
                if parts[1] == "1":
                    info['name'] = info['name'][5:]
                else:
                    return False
        return True

    # ---------------------------------------------------------------------------
    # API methods
    # ---------------------------------------------------------------------------

    @classmethod
    def init_zynapi_instance(cls, eng_code):
        if cls.zynapi_instance and cls.zynapi_instance.nickname != eng_code:
            cls.zynapi_instance.stop()
            cls.zynapi_instance = None

        if not cls.zynapi_instance:
            cls.zynapi_instance = cls(eng_code, None, True)
        else:
            logging.debug(
                "\n\n********** REUSING INSTANCE for '{}'***********".format(eng_code))

    @classmethod
    def refresh_zynapi_instance(cls):
        if cls.zynapi_instance:
            zynthian_lv2.generate_presets_cache_workaround()
            zynthian_lv2.generate_plugin_presets_cache(cls.zynapi_instance.plugin_url)
            eng_code = cls.zynapi_instance.nickname
            cls.zynapi_instance.stop()
            cls.zynapi_instance = cls(eng_code, None, True)

    @classmethod
    def zynapi_get_banks(cls):
        banks = []
        for b in cls.zynapi_instance.get_bank_list():
            if b[2]:
                banks.append({
                    'text': b[2],
                    'name': b[2],
                    'fullpath': b[0],
                    'raw': b,
                    'readonly': False if not b[0] or b[0].startswith("file:///") else True
                })
        return banks

    @classmethod
    def zynapi_get_presets(cls, bank):
        presets = []
        for p in cls.zynapi_instance.get_preset_list(bank['raw']):
            if p[2]:
                presets.append({
                    'text': p[2],
                    'name': p[2],
                    'fullpath': p[0],
                    'raw': p,
                    'readonly': False if not p[0] or p[0].startswith("file:///") else True
                })
        return presets

    @classmethod
    def zynapi_rename_bank(cls, bank_path, new_bank_name):
        if bank_path.startswith("file:///"):
            cls.lv2_rename_bank(bank_path, new_bank_name)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Bank is read-only!")

    @classmethod
    def zynapi_remove_bank(cls, bank_path):
        if bank_path.startswith("file:///"):
            bundle_path, bank_name = os.path.split(bank_path)
            bundle_path = bundle_path[7:]
            shutil.rmtree(bundle_path)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Bank is read-only")

    @classmethod
    def zynapi_rename_preset(cls, preset_path, new_preset_name):
        if preset_path.startswith("file:///"):
            cls.lv2_rename_preset(preset_path, new_preset_name)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Preset is read-only!")

    @classmethod
    def zynapi_remove_preset(cls, preset_path):
        if preset_path.startswith("file:///"):
            cls.lv2_remove_preset(preset_path)
            cls.refresh_zynapi_instance()
        else:
            raise Exception("Preset is read-only")

    @classmethod
    def zynapi_download(cls, fullpath):
        if fullpath.startswith("file:///"):
            bundle_path, bank_name = os.path.split(fullpath)
            bundle_path = bundle_path[7:]
            return bundle_path
        else:
            raise Exception("Bank is not downloadable!")

    @classmethod
    def zynapi_install(cls, dpath, bank_path):
        fname, ext = os.path.splitext(dpath)
        native_ext = cls.zynapi_get_native_ext()

        # Try to copy LV2 bundles ...
        if os.path.isdir(dpath):
            # Find manifest.ttl
            manifest_files = check_output(["find", dpath, "-type", "f", "-iname", "manifest.ttl"]).decode("utf-8").split("\n")
            # Copy LV2 bundle directories to destiny ...
            count = 0
            for f in manifest_files:
                bpath, fname = os.path.split(f)
                head, bname = os.path.split(bpath)
                if bname:
                    shutil.rmtree(zynthian_engine.my_data_dir +"/presets/lv2/" + bname, ignore_errors=True)
                    shutil.move(bpath, zynthian_engine.my_data_dir + "/presets/lv2/")
                    count += 1
            if count > 0:
                cls.refresh_zynapi_instance()
                return

        # Else, try to convert from native format ...
        if native_ext and (os.path.isdir(dpath) or ext[1:].lower() == native_ext):
            preset2lv2_cmd = ["preset2lv2", cls.zynapi_get_preset2lv2_format(), dpath]
            try:
                res = check_output(preset2lv2_cmd, stderr=STDOUT, cwd="/tmp").decode("utf-8")
                for bname in re.compile("Bundle '(.*)' generated").findall(res):
                    bpath = "/tmp/" + bname
                    logging.debug("Copying LV2-Bundle '{}' ...".format(bpath))
                    shutil.rmtree(zynthian_engine.my_data_dir + "/presets/lv2/" + bname, ignore_errors=True)
                    shutil.move(bpath, zynthian_engine.my_data_dir + "/presets/lv2/")
                cls.refresh_zynapi_instance()
            except Exception as e:
                raise Exception("Conversion from {} to LV2 failed! => {}".format(native_ext, e))

        # Else, try to copy to the native preset directory and run the preset regeneration script ...
        else:
            try:
                native_presets_dir = cls.plugin2native_presets_dir[cls.zynapi_instance.plugin_name]
                parts = os.path.split(dpath)
                shutil.rmtree(native_presets_dir + "/" + parts[1], ignore_errors=True)
                shutil.move(dpath, native_presets_dir)
                check_output(["regenerate_lv2_presets.sh", cls.zynapi_instance.plugin_url, "NO_LV2_CACHE_REGENERATION"])
                cls.refresh_zynapi_instance()
            except:
                raise Exception("Unknown preset format: {}".format(native_ext))

    @classmethod
    def zynapi_get_formats(cls):
        formats = "zip,tgz,tar.gz,tar.bz2,tar.xz"
        fmt = cls.zynapi_get_native_ext()
        if fmt:
            formats = fmt + "," + formats
        return formats

    @classmethod
    def zynapi_martifact_formats(cls):
        fmt = cls.zynapi_get_native_ext()
        if fmt:
            return fmt
        else:
            return "lv2"

    @classmethod
    def zynapi_get_native_ext(cls):
        try:
            return cls.plugin2native_ext[cls.zynapi_instance.plugin_name]
        except:
            return None

    @classmethod
    def zynapi_get_preset2lv2_format(cls):
        try:
            return cls.plugin2preset2lv2_format[cls.zynapi_instance.plugin_name]
        except:
            return None

    # --------------------------------------------------------------------------
    # LV2 Bundle TTL file manipulations
    # --------------------------------------------------------------------------

    @staticmethod
    def ttl_read_parts(fpath):
        with open(fpath, 'r') as f:
            data = f.read()
            parts = data.split(".\n")
        return parts

    @staticmethod
    def ttl_write_parts(fpath, parts):
        with open(fpath, 'w') as f:
            data = ".\n".join(parts)
            f.write(data)
            # logging.debug(data)

    @staticmethod
    def lv2_rename_bank(bank_path, new_bank_name):
        bank_path = bank_path[7:]
        bundle_path, bank_dname = os.path.split(bank_path)

        man_fpath = bundle_path + "/manifest.ttl"
        parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)

        bmre1 = re.compile(r"<{}>".format(bank_dname))
        bmre2 = re.compile(r"(.*)a pset:Bank ;")
        brre = re.compile(r"([\s]+rdfs:label[\s]+\").*(\" )")
        for i, p in enumerate(parts):
            if bmre1.search(p) and bmre2.search(p):
                new_bank_name = zynthian_engine_jalv.sanitize_text(new_bank_name)
                parts[i] = brre.sub(lambda m, name=new_bank_name: m.group(1) + name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                return

        raise Exception("Format doesn't match!")

    @staticmethod
    def lv2_rename_preset(preset_path, new_preset_name):
        preset_path = preset_path[7:]
        bundle_path, preset_fname = os.path.split(preset_path)

        man_fpath = bundle_path + "/manifest.ttl"
        man_parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)
        prs_parts = zynthian_engine_jalv.ttl_read_parts(preset_path)

        bmre1 = re.compile(r"<{}>".format(preset_fname))
        bmre2 = re.compile(r"(.*)a pset:Preset ;")
        brre = re.compile(r"([\s]+rdfs:label[\s]+\").*(\" )")

        renamed = False
        for i, p in enumerate(man_parts):
            if bmre1.search(p) and bmre2.search(p):
                new_preset_name = zynthian_engine_jalv.sanitize_text(new_preset_name)
                man_parts[i] = brre.sub(lambda m, name=new_preset_name: m.group(1) + name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(man_fpath, man_parts)
                renamed = True  # TODO: This overrides subsequent assertion in prs_parts
                break

        for i, p in enumerate(prs_parts):
            if bmre2.search(p):
                # new_preset_name = zynthian_engine_jalv.sanitize_text(new_preset_name)
                prs_parts[i] = brre.sub(lambda m: m.group(1) + new_preset_name + m.group(2), p)
                zynthian_engine_jalv.ttl_write_parts(preset_path, prs_parts)
                renamed = True
                break

        if not renamed:
            raise Exception("Format doesn't match!")

    @staticmethod
    def lv2_remove_preset(preset_path):
        logging.debug(f"Removing LV2 preset '{preset_path}'")
        preset_path = preset_path[7:]
        bundle_path, preset_fname = os.path.split(preset_path)

        man_fpath = bundle_path + "/manifest.ttl"
        parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)

        bmre1 = re.compile(r"<{}>".format(preset_fname))
        bmre2 = re.compile(r"(.*)a pset:Preset ;")
        for i, p in enumerate(parts):
            if bmre1.search(p) and bmre2.search(p):
                del parts[i]
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                os.remove(preset_path)
                zynthian_engine_jalv.lv2_remove_empty_user_bundle(bundle_path)
                return True
        return False

    @staticmethod
    def lv2_remove_empty_user_bundle(bundle_path):
        """Remove a user preset bundle (in my-data/presets/lv2) that has no presets or banks left:
        only prefixes in its manifest and no other .ttl file. Its other files go too (files jalv
        saved with the presets' state, e.g. sample links). Returns True if removed."""
        try:
            user_dir = os.path.realpath(zynthian_paths.my_data_dir + "/presets/lv2")
            if (os.path.islink(bundle_path) or not bundle_path.endswith(".lv2")
                    or os.path.dirname(os.path.realpath(bundle_path)) != user_dir):
                return False
            names = os.listdir(bundle_path)
            if any(name.endswith(".ttl") and name != "manifest.ttl" for name in names):
                return False
            if "manifest.ttl" in names:
                with open(bundle_path + "/manifest.ttl") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith(("@prefix", "#")):
                            return False
            shutil.rmtree(bundle_path)
            logging.info(f"Removed the empty user preset bundle '{bundle_path}'")
            return True
        except Exception as e:
            logging.error(f"Can't remove the empty user preset bundle '{bundle_path}' => {e}")
            return False

    @staticmethod
    #   Remove a preset bank
    #   bank: Bank object to remove
    #   Returns: True on success
    def lv2_remove_bank(bank):
        logging.debug(f"Removing LV2 bank '{bank[0]}'")
        # The bank URI is file://<bundle>/<bank id>: the id is the sanitized bank name, not its label (bank[2])
        if not bank[0] or not bank[0].startswith("file://"):
            return False
        bundle_path, bank_id = os.path.split(bank[0][7:])
        man_fpath = bundle_path + "/manifest.ttl"
        try:
            parts = zynthian_engine_jalv.ttl_read_parts(man_fpath)
        except Exception as e:
            logging.error(f"Can't read {man_fpath} => {e}")
            return False

        # The bank's subject may be relative to the bundle (as written by create_user_bank) or absolute
        bank_ref = r"<(?:{}|{})>".format(re.escape(bank_id), re.escape(bank[0]))
        # lilv rewrites the manifest when saving presets, so the statements may come in any order
        bsre = re.compile(r"^\s*{}\s".format(bank_ref), re.MULTILINE)
        btre = re.compile(r"\sa\s+pset:Bank\s*[;,]?\s")
        removed = False
        for i, p in enumerate(parts):
            if bsre.search(p) and btre.search(p + "\n"):
                del parts[i]
                zynthian_engine_jalv.ttl_write_parts(man_fpath, parts)
                removed = True
                break

        # Remove the bank reference from the presets that still link to it
        brre = re.compile(r"^\s*pset:bank\s+{}\s*([;.])\s*$".format(bank_ref))
        for fname in os.listdir(bundle_path):
            if not fname.endswith(".ttl") or fname == "manifest.ttl":
                continue
            fpath = os.path.join(bundle_path, fname)
            with open(fpath) as ttl:
                lines = ttl.readlines()
            changed = False
            for index in range(len(lines) - 1, -1, -1):
                m = brre.match(lines[index])
                if not m:
                    continue
                del lines[index]
                changed = True
                if m.group(1) == ".":
                    # It was the last statement of the subject: the previous one ends it now
                    prev = index - 1
                    while prev >= 0 and not lines[prev].strip():
                        prev -= 1
                    if prev >= 0 and lines[prev].rstrip().endswith(";"):
                        lines[prev] = lines[prev].rstrip()[:-1].rstrip() + " .\n"
            if changed:
                zynthian_engine.remove_double_spacing(lines)
                with open(fpath, "w") as ttl:
                    ttl.writelines(lines)
        zynthian_engine_jalv.lv2_remove_empty_user_bundle(bundle_path)
        return removed

    @staticmethod
    def sanitize_text(text):
        # Remove bad chars
        bad_chars = ['.', ',', ';', ':', '!', '*', '+', '?', '@', '&', '$', '%', '=',
                     '"', '\'', '`', '/', '\\', '^', '<', '>', '[', ']', '(', ')', '{', '}']
        for i in bad_chars:
            text = text.replace(i, ' ')

        # Strip and replace (multi)spaces by single underscore
        text = '_'.join(text.split())
        text = '_'.join(filter(None, text.split('_')))

        return text

# ******************************************************************************
