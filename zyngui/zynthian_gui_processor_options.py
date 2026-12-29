# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian GUI Porcessor Options Class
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

import logging
import random
from time import sleep

# Zynthian specific modules
import zynautoconnect
from zyngine.zynthian_signal_manager import zynsigman
from zyngui.zynthian_gui_selector_info import zynthian_gui_selector_info


# ------------------------------------------------------------------------------
# Zynthian processor Options GUI Class
# ------------------------------------------------------------------------------


class zynthian_gui_processor_options(zynthian_gui_selector_info):

    def __init__(self, parent=None, topbar=None):
        self.reset()
        super().__init__('Option', parent=parent, topbar=topbar)

    def reset(self):
        self.index = 0
        self.processor = None
        self.last_random = {}

    def fill_list(self):
        self.list_data = []

        self.list_data.append((None, None, "> Manage this processor"))

        # TODO Implement bypass for MIDI processors!!
        if self.processor.type == "Audio Effect" and self.processor.eng_code not in ("MI", "MR"):
            if self.processor.is_bypassed():
                title = "\u2612 Bypass"
            else:
                title = "\u2610 Bypass"
            self.list_data.append((self.processor.toggle_bypass, None, title, ["Bypass this processor.", "bypass.png"]))

        # The plugin's own window (LV2: jalv --x11-ui, CLAP: clapjack), in sessions with ZYNTHIAN_NATIVE_GUI
        engine = self.processor.engine
        if engine is not None and getattr(engine, "has_native_gui", None) and engine.has_native_gui():
            title = ("\u2612" if engine.native_gui_shown else "\u2610") + " Plugin GUI"
            self.list_data.append((self.toggle_native_gui, None, title,
                                   ["Show or hide the plugin's own window.", "view_controllers.png"]))

        # Move processor
        if self.processor.type not in ("MIDI Synth", "Audio Generator") and self.processor.chain is not None:
            if self.processor.chain.get_processor_count(self.processor.type) > 1:
                self.list_data.append((self.start_move, None, "Move",
                                       ["Move processor position within chain.\n\nUse knob 3 to nudge along chain, moving between parallel and serial positioning. Use knob 4 to move to another chain.", "move_up_down.png"]))

        # Reload, replace and Remove processor
        if self.processor.eng_code not in ("MI", "MR"):
            if (self.processor.type != "MIDI Synth" or self.processor.engine.get_options()['replace']) and self.processor.eng_code != "CL":
                self.list_data.append((self.replace, None, f"Replace {self.processor.name}",
                                           ["Replace this processor with another of similar type.\n\nThe engine selection list will show, allowing selection of a new engine type.", "replace_processor.png"]))

            # Reload LV2 plugin processor
            if self.processor.eng_code.startswith(("JV/", "CP/")) and self.processor.chain is not None:
                self.list_data.append((self.reload, None, f"Reload {self.processor.name}",
                                       ["Reload this processor, keeping its position, preset, parameters and MIDI-learn.\n\nUse it to load an updated plugin or widget, or to recover a plugin that stopped working.", "replace_processor.png"]))

            if self.processor.type in ("MIDI Tool", "Audio Effect"):
                self.list_data.append((self.processor_remove, None, "Remove", ["Remove this processor from the chain.", "delete.png"]))

        #if len(self.processor.get_bank_list()) > 1 or len(self.processor.preset_list) > 0 and self.processor.preset_list[0][0] != '':
        #    self.list_data.append((self.preset_list, None, "Presets"))

        if self.processor.type == "MIDI Synth":
            self.list_data.append((self.randomize, None, "Randomize parameters",
                                   ["Change all processor parameters to random values.\n\nThis is truely random so may produce undesirable effect, but can undo randomization.", "dice.png"]))
            if self.last_random:
                self.list_data.append((self.undo_randomize, None, "Undo Randomize", ["Undo the last parameter randomization.", "back.png"]))

        if hasattr(getattr(self.processor, "engine", None), "get_port_outputs"):
            # A Lua Sources (AT) processor's port map (docs/anton-engine.md "Port map")
            self.list_data.append((self.anton_outputs, None, "Outputs",
                                   ["Where each of the source's MIDI outputs goes: the chain, off, a MIDI device, "
                                    "the USB gadget or another chain.", "midi_output.png"]))
        engine = getattr(self.processor, "engine", None)
        if hasattr(engine, "get_layout_options"):
            # A Lua Sources (AT) processor's layout: an editor project's mk2 or Mini layout
            title = dict((k, t) for k, t, _ in engine.get_layout_options()).get(engine.source_layout, "Auto")
            self.list_data.append((self.anton_layout, None, f"Layout: {title}",
                                   ["Which layout of a preset made for both devices is loaded: the mk2's 6x6 grid "
                                    "or the Mini's 4x2 grid with its four buttons. Auto: the mk2's when the preset "
                                    "has one. A change loads the preset again.", "view_controllers.png"]))
        self.list_data.append((self.midi_clean, None, "Clean MIDI-learn",
                               ["Remove CC bindings from all parameters in this processor.", "delete_presets.png"]))
        self.list_data.append((self.midi_restore, None, "Restore MIDI-learn Defaults",
                               ["Clear all CC bindings in this processor and re-apply its engine's default bindings.", "delete_presets.png"]))

        # Allow engine custom GUI (widget)
        engine = self.processor.engine
        if engine.custom_gui_fpath:
            if engine.get_custom_gui_allow():
                self.list_data.append((self.toggle_custom_gui_allow, None, "\u2612 Custom GUI widget",  ["Load a custom GUI widget for this processor's engine.", "widget.png"]))
                # Several widgets available: choose one of them (exclusive)
                if engine.get_custom_gui_fullscreen():
                    self.list_data.append((self.toggle_custom_gui_fullscreen, None, "    \u2612 Fullscreen widget",
                                           ["The widget uses the whole screen, hiding the controllers.", "widget.png"]))
                else:
                    self.list_data.append((self.toggle_custom_gui_fullscreen, None, "    \u2610 Fullscreen widget",
                                           ["The widget uses the whole screen, hiding the controllers.", "widget.png"]))
                widgets = engine.get_custom_gui_widgets()
                if len(widgets) > 1:
                    current = engine.get_custom_gui_widget()
                    for widget in widgets:
                        mark = "\u25c9" if widget['uri'] == current else "\u25cb"
                        self.list_data.append((self.select_custom_gui_widget, widget['uri'], f"    {mark} {widget['label']}",
                                               ["Use this custom GUI widget for this processor's engine.", "widget.png"]))
            else:
                self.list_data.append((self.toggle_custom_gui_allow, None, "\u2610 Custom GUI widget",  ["Load a custom GUI widget for this processor's engine.", "widget.png"]))

        #self.list_data.append((self.control_view, None, "Control View"))
        # Processor info
        self.list_data.append((self.show_details, None, "Info", ["Show information about this processor.", "info.png"]))

        self.list_data.append((None, None, "> Add to chain"))
        len_check = len(self.list_data)
        pos = "series" if self.processor.type in ["MIDI Synth", "MIDI Tool"] or self.processor.eng_code in ["MI", "MX"] else "parallel"
        if self.processor.type in ("MIDI Synth", "MIDI Tool"):
            self.list_data.append((self.add_midi_processor, None, "Insert MIDI Processor",
                                   [f"Insert a new MIDI processor in the chain in {pos} with this processor.", "midi_processor.png"]))
        if self.processor.type in ("MIDI Synth", "Audio Effect", "Audio Generator"):
            self.list_data.append((self.add_audio_processor, None, "Insert Audio Processor",
                                   [f"Insert a new audio processor in the chain in {pos} with this processor.", "audio_processor.png"]))
        if len(self.list_data) == len_check:
            self.list_data.pop() # Remove section title for empty section

        super().fill_list()

    def build_view(self):
        curproc = self.zyngui.get_current_processor()
        if curproc.id < -1:
            return False
        if self.processor != curproc:
            self.processor = curproc
            self.last_random = {}
        super().build_view()
        if self.index >= len(self.list_data):
            self.index = len(self.list_data) - 1
        zynsigman.register_queued(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_BYPASS, self.bypass_cb)
        zynsigman.register_queued(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI, self.native_gui_cb)
        return True

    def hide(self):
        zynsigman.unregister(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_BYPASS, self.bypass_cb)
        zynsigman.unregister(zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI, self.native_gui_cb)
        super().hide()

    def native_gui_cb(self, engine=None):
        # The plugin window shown or hidden (also closed by the person), or found to be missing
        if self.processor and engine is self.processor.engine:
            self.after_idle_shown(self.update_list)

    def bypass_cb(self, zctrl):
        # Called from the signal queue thread: update the list in the Tk thread
        if self.processor and self.processor.type == "Audio Effect" and self.processor.eng_code not in ("MI", "MR"):
            self.after_idle_shown(self.update_list)

    def select_action(self, i, t='S'):
        self.index = i

        if self.list_data[i][0] is None:
            pass
        elif self.list_data[i][1] is None:
            self.list_data[i][0]()
        else:
            self.list_data[i][0](self.list_data[i][1])

    def show_details(self):
        self.zyngui.screens["engine"].show_details(self.processor.eng_code)

    # Outputs of a Lua Sources (AT) processor: its port map (zyngui.zynthian_anton_ports_data)

    def anton_outputs(self):
        from zyngine.zynthian_engine_anton import port_destinations
        from zyngui.zynthian_anton_ports_data import output_rows
        engine = self.processor.engine
        engine.refresh_port_routes()

        def options():
            destinations = port_destinations(self.zyngui.state_manager, self.processor.chain)
            opts = {}
            if engine.port_error:
                opts[f"\u26a0 Refused: {engine.port_error}"] = [None, [engine.port_error, "midi_output.png"]]
            for title, info, row in output_rows(engine, destinations):
                opts[title] = [row, [info, "midi_output.png"]]
            if engine.port_merge_matters():
                opts[("\u2612 " if engine.port_merge else "\u2610 ") + "Merge"] = "merge"
            if engine.get_port_state() is not None:
                opts["Reset to default"] = "reset"
            return opts

        def selected(label, value):
            if value == "merge":
                engine.set_port_merge(not engine.port_merge)
            elif value == "reset":
                engine.reset_ports()
            elif isinstance(value, dict):
                self.anton_output_targets(value)

        self.zyngui.screens['option'].config(f"{self.processor.get_basepath()} > Outputs", options, selected, False)
        self.zyngui.show_screen('option')

    def anton_layout(self):
        """The layouts of the Lua Sources preset (Auto and those its file has): a choice loads the
        preset again with it"""
        processor = self.processor
        engine = processor.engine
        opts = {}
        for layout, title, available in engine.get_layout_options():
            if available:
                opts[("\u2612 " if layout == engine.source_layout else "\u2610 ") + title] = layout

        def selected(label, value):
            error = engine.set_source_layout(processor, value)
            if error:
                self.zyngui.show_info(f"Refused: {error}")

        self.zyngui.screens['option'].config(f"{processor.get_basepath()} > Layout", opts, selected, True)
        self.zyngui.show_screen('option')

    def anton_output_targets(self, row):
        from zyngine.zynthian_engine_anton import port_destinations
        from zyngui.zynthian_anton_ports_data import target_options
        engine = self.processor.engine
        destinations = port_destinations(self.zyngui.state_manager, self.processor.chain)
        opts = {}
        for title, target, info in target_options(engine, row["id"], destinations):
            if target == "":
                opts[f"> {title}"] = None
            else:
                mark = "\u2612 " if target == row["target"] else "\u2610 "
                opts[mark + title] = [("target", target), [info, "midi_output.png"]]

        def selected(label, value):
            if value:
                error = engine.set_port_target(row["id"], value[1])
                if error:
                    self.zyngui.show_info(f"Refused: {error}")
                self.anton_outputs()

        self.zyngui.screens['option'].config(f"{row['name']} \u2192", opts, selected)
        self.zyngui.show_screen('option')

    def add_processor(self, proc_type=None):
        if proc_type is None:
            proc_type = self.processor.type
        try:
            if self.processor.type == "MIDI Synth":
                if proc_type == "Audio Effect":
                    slot = -1
                else:
                    slot = None
            else:
                slot = self.processor.get_chain_slot() + 1
        except:
            slot = None
        self.zyngui.modify_chain({
            "chain_id": self.processor.chain.chain_id,
            "type": proc_type,
            "midi_thru": self.processor.midi_chan is not None,
            "audio_thru": proc_type == "Audio Effect",
            "slot": slot
        })

    def add_midi_processor(self):
        self.add_processor("MIDI Tool")

    def add_audio_processor(self):
        self.add_processor("Audio Effect")

    def processor_remove(self):
        self.zyngui.show_confirm(f"Do you want to remove {self.processor.engine.name} from chain?", self.do_remove, autoclose=False)

    def do_remove(self, unused=None):
        self.state_manager.start_busy("processor_options::do_remove", "Removing processor")
        self.chain_manager.remove_processor(self.processor.chain.chain_id, self.processor)
        zynautoconnect.request_audio_connect(True)
        zynautoconnect.request_midi_connect(True)
        self.processor = None
        self.zyngui.wait_show_loading(0.5)
        self.zyngui.prune_screen_history("processor_options", soft=False)
        self.state_manager.end_busy("processor_options::do_remove")

    def preset_list(self):
        self.zyngui.cuia_bank_preset(self.processor)

    def reload(self):
        chain_id = self.processor.chain.chain_id
        processor = self.chain_manager.reload_processor(self.processor)
        if processor:
            zynautoconnect.request_audio_connect(True)
            zynautoconnect.request_midi_connect(True)
            self.processor = processor
            self.zyngui.chain_control(chain_id, processor, reset=False)
        else:
            self.zyngui.show_info(f"Can't reload {self.processor.name}", 2000)
            if self.processor.chain is None:
                # Removed but not restarted => leave the options of the removed processor
                self.processor = None
                self.zyngui.prune_screen_history("processor_options", soft=False)

    def midi_clean(self):
        if self.processor:
            self.zyngui.show_confirm(f"Do you want to clean MIDI-learn for ALL controls in {self.processor.name}?",
                                     self.chain_manager.clean_midi_binding, self.processor)

    def midi_restore(self):
        if self.processor:
            self.zyngui.show_confirm(f"Do you want to restore MIDI-learn to defaults for ALL controls in {self.processor.name}?",
                                     self.chain_manager.restore_default_midi_binding, self.processor)

    def control_view(self):
        self.zyngui.chain_control(hmode=self.zyngui.SCREEN_HMODE_REPLACE)


    def toggle_native_gui(self):
        self.processor.engine.show_native_gui()
        self.update_list()

    def toggle_custom_gui_allow(self):
        self.processor.engine.toggle_custom_gui_allow()
        self.update_list()

    def toggle_custom_gui_fullscreen(self):
        self.processor.engine.toggle_custom_gui_fullscreen()
        self.update_list()

    def select_custom_gui_widget(self, uri):
        self.processor.engine.set_custom_gui_widget(uri)
        self.update_list()

    # FX-Chain management

    def replace(self):
        self.zyngui.modify_chain({
            "chain_id": self.processor.chain.chain_id,
            "processor": self.processor,
            # (the engine picker's view for it: an engine's picker_type, e.g. norns' scripts, else its type)
            "type": getattr(self.processor.engine, "picker_type", None) or self.processor.type
        })

    def start_move(self, proc=None):
        self.zyngui.screens.get('chain_manager').start_moving_processor()
        self.zyngui.show_screen('chain_manager')

    def randomize(self):
        refresh = not self.last_random
        for zctrl in self.processor.controllers_dict.values():
            if zctrl.is_integer:
                value = random.randint(zctrl.value_min, zctrl.value_max)
            else:
                value = zctrl.value_min + random.random() * (zctrl.value_max - zctrl.value_min)
            self.last_random[zctrl.symbol] = zctrl.value
            zctrl.set_value(value)
        if refresh:
            self.fill_list()

    def undo_randomize(self):
        for zctrl in self.processor.controllers_dict.values():
            try:
                value = self.last_random[zctrl.symbol]
                self.last_random[zctrl.symbol] = zctrl.value
                zctrl.set_value(value)
            except:
                pass

    # Select Path

    def set_select_path(self):
        if self.processor:
            self.select_path.set("{} > Processor Options".format(self.processor.get_basepath()))
        else:
            self.select_path.set("Processor Options")

# ------------------------------------------------------------------------------
