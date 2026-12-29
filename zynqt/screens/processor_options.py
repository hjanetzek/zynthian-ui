"""Processor options (zynthian_gui_processor_options): presets, bypass, plugin GUI, replace, reload,
remove, randomize, clean MIDI learn, insert processors"""

import random

import zynautoconnect
from zynqt.screens.base import SelectorScreen, entry, separator
from zynqt.screens.chain_screens import has_bank_dirs


class ProcessorOptions(SelectorScreen):
    name = "processor_options"
    default_icon = "zynthian_logo.png"   # Tk's selector_info default

    def __init__(self, ui, parent=None):
        super().__init__(ui, parent)
        self.processor = None
        self.last_random = {}
        # The Plugin GUI entry follows the window (also the person's close of it)
        ui.bridge.nativeGuiChanged.connect(self.native_gui_changed)

    def native_gui_changed(self, engine):
        if self.processor is not None and engine is getattr(self.processor, "engine", None) \
                and self.ui.current_screen == self.name:
            self.fill()

    def build(self):
        proc = self.ui.current_processor
        if proc is not self.processor:
            self.processor = proc
            self.last_random = {}
        super().build()

    def fill(self):
        p = self.processor
        if p is None:
            self.set_entries([])
            return
        self.set_title(f"{p.get_basepath()} > Processor Options")   # zynthian_gui_processor_options
        e = [separator("> Manage this processor")]
        if len(p.get_bank_list()) > 1 or p.preset_list or has_bank_dirs(p):
            e.append(entry("Presets", lambda x: self.ui.cuia_bank_preset(), icon="preset.png", level=True,
                           info="Select a bank and preset for this processor."))
        if p.type == "Audio Effect" and p.eng_code not in ("MI", "MR"):
            e.append(entry(("☒ " if p.is_bypassed() else "☐ ") + "Bypass",
                           lambda x: self.toggle_bypass(), info="Bypass this processor.", icon="bypass.png"))
        engine = getattr(p, "engine", None)
        if engine is not None and getattr(engine, "has_native_gui", None) and engine.has_native_gui():
            e.append(entry(("☒ " if engine.native_gui_shown else "☐ ") + "Plugin GUI",
                           lambda x: self.toggle_native_gui(), icon="view_controllers.png",
                           info="Show or hide the plugin's own window (on a workspace of its own; the "
                                "overview switches between zynthian and the plugin windows). "
                                "Closing the window hides it."))
        if engine is not None and hasattr(engine, "get_port_outputs"):
            # A Lua Sources (AT) processor's port map (docs/anton-engine.md "Port map")
            e.append(entry("Outputs", lambda x: self.ui.show_screen("anton_ports"), icon="midi_output.png", level=True,
                           info="Where each of the source's MIDI outputs goes: the chain, off, a MIDI device, "
                                "the USB gadget or another chain."))
        if engine is not None and hasattr(engine, "get_layout_options"):
            # A Lua Sources (AT) processor's layout: an editor project's mk2 or Mini layout
            # (docs/anton-engine.md "Mini presets")
            title = dict((k, t) for k, t, _ in engine.get_layout_options()).get(engine.source_layout, "Auto")
            e.append(entry(f"Layout: {title}", lambda x: self.pick_layout(), icon="view_controllers.png", level=True,
                           info="Which layout of a preset made for both devices is loaded: the mk2's 6x6 grid or "
                                "the Mini's 4x2 grid with its four buttons. Auto: the mk2's when the preset has one, "
                                "the Mini's in the Grid Mini 4x2 layout. "
                                "A change loads the preset again."))
        if engine is not None and callable(getattr(engine, "get_menu_entries", None)):
            # An engine's own entries (title, callback or None: shown only, info), e.g. norns' mods
            for title, cb, info in engine.get_menu_entries(p):
                e.append(entry(title, (lambda x, cb=cb: self.run_engine_entry(cb)) if cb else (lambda x: None),
                               icon="reload.png" if cb else "settings.png", info=info))
        if p.type not in ("MIDI Synth", "Audio Generator") and p.chain is not None \
                and p.chain.get_processor_count(p.type) > 1:
            e.append(entry("Move", lambda x: self.ui.start_move_processor(p), icon="move_up_down.png",
                           info="Move this processor within the chain: arrows (left/right along the chain, "
                                "up/down serial/parallel), SELECT or Done to finish."))
        if p.eng_code not in ("MI", "MR"):
            if (p.type != "MIDI Synth" or p.engine.get_options()["replace"]) and p.eng_code != "CL":
                e.append(entry(f"Replace {p.name}", lambda x: self.replace(), icon="replace_processor.png",
                               info="Replace this processor with another of similar type.\n\nThe engine selection list will show, "
                                    "allowing selection of a new engine type."))
            # Reload an LV2 or CLAP plugin processor (Tk since upstream 6d8ca287, between Replace and
            # Remove since d7d241aa)
            if p.eng_code.startswith(("JV/", "CP/")) and p.chain is not None:
                e.append(entry(f"Reload {p.name}", lambda x: self.reload(), icon="replace_processor.png",
                               info="Reload this processor, keeping its position, preset, parameters and MIDI-learn.\n\n"
                                    "Use it to load an updated plugin or widget, or to recover a plugin that stopped working."))
            if p.type == "Modulator" and p.eng_code != "MM" and p.chain is not None:
                # Moving a modulator between an instrument chain and a modulation chain, keeping
                # its id, state and bindings (docs/modulation.md "Moving a modulator")
                if p.chain.is_modulation():
                    e.append(entry("Move to chain...", lambda x: self.move_modulator(), icon="move_left_right.png",
                                   level=True,
                                   info="Move this modulator into an instrument chain, as its local modulator: "
                                        "it gets that chain's notes, and has no strip (amount 1, never held). "
                                        "Its settings and bindings stay."))
                else:
                    e.append(entry("Move to modulation chain...", lambda x: self.move_modulator(),
                                   icon="move_left_right.png", level=True,
                                   info="Move this local modulator into a modulation chain (or a new one): "
                                        "its strip's amount and hold apply then, and its MIDI is that chain's. "
                                        "Its settings and bindings stay."))
            if p.type in ("MIDI Tool", "Audio Effect") or (p.type == "Modulator" and p.eng_code != "MM"):
                e.append(entry("Remove", lambda x: self.remove(), icon="delete.png",
                               info="Remove this processor from the chain."))
        if p.type == "MIDI Synth":
            e.append(entry("Randomize parameters", lambda x: self.randomize(), icon="dice.png",
                           info="Change all processor parameters to random values.\n\n"
                                "This is truly random so may produce undesirable effect, but can undo randomization."))
            if self.last_random:
                e.append(entry("Undo Randomize", lambda x: self.undo_randomize(), icon="back.png",
                               info="Undo the last parameter randomization."))
        e.append(entry("Clean MIDI-learn", lambda x: self.midi_clean(), icon="delete_presets.png",
                       info="Remove CC bindings from all parameters in this processor."))
        e.append(entry("Restore MIDI-learn Defaults", lambda x: self.midi_restore(), icon="delete_presets.png",
                       info="Clear all CC bindings in this processor and re-apply its engine's default bindings."))
        e += custom_gui_entries(engine, lambda: self.fill())
        e.append(entry("Info", lambda x: self.show_details(), icon="info.png",
                       info="Show information about this processor."))

        add = []
        pos = "series" if p.type in ("MIDI Synth", "MIDI Tool") or p.eng_code in ("MI", "MX") else "parallel"
        if p.type in ("MIDI Synth", "MIDI Tool"):
            add.append(entry("Insert MIDI Processor", lambda x: self.add_processor("MIDI Tool"), level=True,
                             icon="midi_processor.png",
                             info=f"Insert a new MIDI processor in the chain in {pos} with this processor."))
        if p.type in ("MIDI Synth", "Audio Effect", "Audio Generator"):
            add.append(entry("Insert Audio Processor", lambda x: self.add_processor("Audio Effect"), level=True,
                             icon="audio_processor.png",
                             info=f"Insert a new audio processor in the chain in {pos} with this processor."))
        if add:
            e += [separator("> Add to chain")] + add
        self.set_entries(e)

    def pick_layout(self):
        """The layouts of the Lua Sources processor's preset (Auto and those its file has: mk2,
        Mini): a choice loads the preset again with it (on the runtime's worker, in the
        background)"""
        p = self.processor
        engine = getattr(p, "engine", None)
        if engine is None or not hasattr(engine, "get_layout_options"):
            return
        opts = []
        for layout, title, available in engine.get_layout_options():
            mark = "\u2612 " if layout == engine.source_layout else "\u2610 "
            if available:
                opts.append((mark + title, lambda lay=layout: self.set_layout(lay), None, None))
        selected = next((i for i, o in enumerate(opts) if o[0].startswith("\u2612")), 0)
        self.ui.show_options(f"{p.get_basepath()} > Layout", opts, selected)

    def set_layout(self, layout):
        p = self.processor
        engine = p.engine

        def done(error):
            if error:
                self.ui.show_info(f"Refused: {error}", 4000)
            if self.ui.current_screen == self.name and self.processor is p:
                self.fill()
        self.ui.run_background(lambda: engine.set_source_layout(p, layout), done)

    def show_details(self):
        """Info (zynthian_gui_engine.show_details): the engine's name, type, quality, complexity
        and description, in the help viewer"""
        import html as html_mod
        from zyngine import zynthian_lv2
        p = self.processor
        cm = self.ui.chain_manager
        if not cm.engine_info:
            cm.get_engine_info()
        info = (cm.engine_info or {}).get(p.eng_code)
        if not info:
            self.ui.show_info(f"No information about {p.name}.")
            return
        path = zynthian_lv2.engine_type_title.get(info.get("TYPE"), info.get("TYPE", ""))
        if info.get("CAT"):
            path += "/" + info["CAT"]
        descr = html_mod.escape(info.get("DESCR", "")).replace("\n", "</p>\n<p>")
        page = (f"<html><body><h1>{html_mod.escape(info.get('NAME', p.name))}</h1><p>{path}</p>"
                f"<p>Quality: {'★' * int(info.get('QUALITY', 0))}</p>"
                f"<p>Complexity: {'⚙' * int(info.get('COMPLEX', 0))}</p><p>{descr}</p></body></html>")
        self.ui._set_help(page, "")

    def toggle_bypass(self):
        self.processor.toggle_bypass()
        self.fill()

    def run_engine_entry(self, cb):
        """An engine's entry (get_menu_entries) in the background (e.g. norns restarting), then the list again"""
        self.ui.run_background(cb, lambda *a: self.fill())

    def toggle_native_gui(self):
        self.processor.engine.show_native_gui()
        self.fill()

    def replace(self):
        p = self.processor
        # (the engine picker's view for it: an engine's picker_type, e.g. norns' scripts, else its type)
        ptype = getattr(p.engine, "picker_type", None) or p.type
        self.ui.modify_chain({"chain_id": p.chain.chain_id, "processor": p, "type": ptype})

    def reload(self):
        """zynthian_gui_processor_options.reload: chain_manager.reload_processor() (it shows the busy
        state, "Reloading processor") in the background, so the GUI thread draws the busy overlay;
        then the new processor's control"""
        p = self.processor
        chain_id = p.chain.chain_id

        def task():
            return self.chain_manager.reload_processor(p)

        def done(processor):
            if processor:
                zynautoconnect.request_audio_connect(True)
                zynautoconnect.request_midi_connect(True)
                self.processor = processor
                self.ui.purge_history("processor_options")
                self.ui.chain_control(chain_id, processor)
                return
            self.ui.show_info(f"Can't reload {p.name}", 2000)
            if p.chain is None:
                # Removed but not started again: leave the options of the removed processor
                self.processor = None
                self.ui.set_current_processor(None)
                self.ui.purge_history("processor_options")
                self.ui.chain_control(chain_id)

        self.ui.run_background(task, done)

    def move_modulator(self):
        """A modulator's destinations (zynthian_modulation_ui.move_destinations): a local
        modulator's the modulation chains and a new one, a modulation chain's modulator's the
        instrument chains; then the modulator in its new chain"""
        from zyngui import zynthian_modulation_ui as mui
        p = self.processor
        choices = mui.move_destinations(self.chain_manager, p)
        if not choices:
            self.ui.show_info("No chain to move it to: add an instrument chain first.")
            return
        to_mod = not p.chain.is_modulation()
        opts = [(label, lambda c=chain_id: self._move_modulator(p, c),
                 "A new modulation chain for it." if chain_id is None else
                 "Into this modulation chain: its amount and hold apply." if to_mod else
                 "Into this chain, as its local modulator: its notes, no strip (amount 1, never held).", None)
                for label, chain_id in choices]
        self.ui.show_options(f"Move {p.get_name()} to", opts, 0)

    def _move_modulator(self, p, chain_id):
        dst = self.chain_manager.move_modulator(p, chain_id)
        if dst is None:
            self.ui.show_info(f"Can't move {p.get_name()}")
            return
        self.ui.purge_history("processor_options")
        self.ui.chain_control(dst, p)

    def remove(self):
        p = self.processor

        def do_remove():
            sm = self.state_manager
            sm.start_busy("processor_options::do_remove", "Removing processor")
            try:
                self.chain_manager.remove_processor(p.chain.chain_id, p)
                zynautoconnect.request_audio_connect(True)
                zynautoconnect.request_midi_connect(True)
            finally:
                sm.end_busy("processor_options::do_remove")
            self.processor = None
            self.ui.set_current_processor(None)
            self.ui.purge_history("processor_options")
            self.ui.chain_control()

        self.ui.confirm(f"Do you want to remove {p.engine.name} from the chain?", do_remove)

    def add_processor(self, proc_type):
        p = self.processor
        try:
            if p.type == "MIDI Synth":
                slot = -1 if proc_type == "Audio Effect" else None
            else:
                slot = p.get_chain_slot() + 1
        except Exception:
            slot = None
        self.ui.modify_chain({"chain_id": p.chain.chain_id, "type": proc_type,
                              "midi_thru": p.midi_chan is not None,
                              "audio_thru": proc_type == "Audio Effect", "slot": slot})

    def randomize(self):
        for zctrl in self.processor.controllers_dict.values():
            if zctrl.is_integer:
                value = random.randint(zctrl.value_min, zctrl.value_max)
            else:
                value = random.uniform(zctrl.value_min, zctrl.value_max)
            self.last_random[zctrl.symbol] = zctrl.value
            zctrl.set_value(value)
        self.fill()

    def undo_randomize(self):
        for zctrl in self.processor.controllers_dict.values():
            if zctrl.symbol in self.last_random:
                value = self.last_random[zctrl.symbol]
                self.last_random[zctrl.symbol] = zctrl.value
                zctrl.set_value(value)
        self.fill()

    def midi_clean(self):
        p = self.processor
        self.ui.confirm(f"Do you want to clean MIDI-learn for ALL controls in {p.name}?",
                        lambda: self.chain_manager.clean_midi_binding(p))

    def midi_restore(self):
        p = self.processor
        self.ui.confirm(f"Do you want to restore MIDI-learn to defaults for ALL controls in {p.name}?",
                        lambda: self.chain_manager.restore_default_midi_binding(p))


def custom_gui_entries(engine, changed):
    """The custom GUI widget's options, as zynthian_gui_processor_options (upstream 3c35bf307,
    edb6176c2): on / off, then (while on) fullscreen and, with several widgets for the plugin,
    which one (exclusive); changed() after a change (the list again). Global preferences of the
    engine (zynthian_engine_prefs: $ZYNTHIAN_CONFIG_DIR/engine_prefs.json), shared with the Tk
    UI; chain control picks the widget again when it shows the processor (docs/zynthian-widgets.md
    "Widget choice")"""
    if engine is None or not getattr(engine, "custom_gui_fpath", None) or not hasattr(engine, "get_custom_gui_allow"):
        return []

    def do(func, *args):
        func(*args)
        changed()

    allowed = engine.get_custom_gui_allow()
    e = [entry(("\u2612 " if allowed else "\u2610 ") + "Custom GUI widget",
               lambda x: do(engine.toggle_custom_gui_allow), icon="widget.png",
               info="Load a custom GUI widget for this processor's engine.")]
    if not allowed:
        return e
    e.append(entry(("    \u2612 " if engine.get_custom_gui_fullscreen() else "    \u2610 ") + "Fullscreen widget",
                   lambda x: do(engine.toggle_custom_gui_fullscreen), icon="widget.png",
                   info="The widget uses the whole screen, hiding the controllers."))
    widgets = engine.get_custom_gui_widgets()
    if len(widgets) > 1:
        current = engine.get_custom_gui_widget()
        for w in widgets:
            mark = "\u25c9" if w["uri"] == current else "\u25cb"
            e.append(entry(f"    {mark} {w['label']}", lambda x: do(engine.set_custom_gui_widget, x["data"]),
                           icon="widget.png", data=w["uri"],
                           info="Use this custom GUI widget for this processor's engine."))
    return e
