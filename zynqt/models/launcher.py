"""Launcher pads for the mixer's launcher mode (zynthian_gui_mixer's launcher): one pad per chain
and phrase, what it shows from zyngui.zynthian_launcher_data (shared with the Tk UI).

QML pads call padInfo(chainId, phrase) once and again when padChanged names them (a sequence's
play state changed) or on padsChanged (the whole sequencer state: names, patterns, phrases)."""

import logging

from PySide6.QtCore import QObject, Property, Signal, Slot

from zyngui import zynthian_gui_config
from zyngui.zynthian_launcher_data import (DURATION_LABELS, LOOP_COUNT_CHOICES, duration_to_index,
                                           follow_choices, loops_to_play_options, pad_channel, pad_info,
                                           phrase_menu_options, set_phrase_value, toggle_pad,
                                           toggle_play_flag)
from zynlibs.zynseq import zynseq

# The V5 / touch keypad's F1 / F2 (clipboard) and F3 (add chain) switches (zynthian_gui_mixer
# switch_i_clipboard, switch_i_add_chain; the pattern editor's are the same)
CLIPBOARD_SWITCHES = (11, 15)
ADD_CHAIN_SWITCH = 19
# libseq.getPattern without a pattern (uint32 -1)
NO_PATTERN = 0xFFFFFFFF


class Launcher(QObject):
    padChanged = Signal(int, int)       # chain id, phrase
    padsChanged = Signal()
    phraseChanged = Signal()
    movingPhraseChanged = Signal()
    padModeChanged = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.chain_manager = ui.chain_manager
        self.zynseq = ui.state_manager.zynseq
        ui.bridge.seqPlayStateChanged.connect(self._play_state)
        ui.bridge.seqStateChanged.connect(self.padsChanged)
        ui.bridge.snapshotLoaded.connect(self.padsChanged)
        ui.bridge.chainsChanged.connect(self.padsChanged)
        ui.bridge.seqPhraseSelected.connect(self._phrase_selected)
        self.moving_phrase = False
        # Touch copy / paste (the daw bar's COPY / PASTE, docs/qt-daw-actions.md): the armed mode
        # ("" / "copy" / "paste") and its clipboard slot; while its bar button is held: which,
        # whether a pad was tapped meanwhile (one-shot), whether it was armed before the press
        # and whether the long press fired (slot 2)
        self.pad_mode = ""
        self.pad_slot = 0
        self._held = ""
        self._held_used = False
        self._held_was_armed = False
        self._held_long = False

    # Changes

    def _phrase_selected(self, _phrase):
        self.phraseChanged.emit()

    def _play_state(self, phrase, chan):
        for chain_id, chain in list(self.chain_manager.chains.items()):  # changes while a snapshot loads
            if pad_channel(chain) == chan:
                self.padChanged.emit(chain_id, phrase)

    # For QML

    @Property(int, notify=padsChanged)
    def phrases(self):
        return self.zynseq.phrases

    @Property(int, notify=phraseChanged)
    def phrase(self):
        return self.zynseq.phrase

    @Property(int, notify=padsChanged)
    def visiblePads(self):
        """Pads shown at once (admin: Visible Launchers)"""
        return zynthian_gui_config.visible_launchers if zynthian_gui_config.visible_launchers > 0 else 8

    @Slot(int, int, result="QVariantMap")
    def padInfo(self, chain_id, phrase):
        chain = self.chain_manager.chains.get(chain_id)
        if chain is None:
            return {}
        info = pad_info(self.zynseq, chain, phrase, zynthian_gui_config.color_tx, self.moving_phrase)
        state = info.pop("state", None) or {}
        # The group, when the pad shows its colour (themes have their own: Theme.launcherGroupColors)
        g = state.get("group", 16) if isinstance(state, dict) else 16
        info["group"] = g if g < 16 and info.get("color") == zynthian_gui_config.LAUNCHER_COLOUR[g]["rgb"] else -1
        # The play state by name, for the pads' look (lit while playing)
        sc = info.get("state_color")
        cfg = zynthian_gui_config
        info["play"] = ("playing" if sc == cfg.PAD_COLOUR_PLAYING else "starting" if sc == cfg.PAD_COLOUR_STARTING
                        else "stopping" if sc == cfg.PAD_COLOUR_STOPPING else "")
        info["loops"] = [{"part": part, "top": c1, "bottom": c2, "text": text}
                         for part, c1, c2, text in info["loops"]]
        info["hasSequence"] = pad_channel(chain) is not None
        return info

    def select(self, chain_id, phrase):
        if self.chain_manager.active_chain is None or self.chain_manager.active_chain.chain_id != chain_id:
            self.chain_manager.set_active_chain_by_id(chain_id)
        if 0 <= phrase < self.zynseq.phrases:
            self.zynseq.select_phrase(phrase)

    @Slot(int, int)
    def tapPad(self, chain_id, phrase):
        """As a short press in Tk: select the pad, start/stop its sequence. Armed (COPY / PASTE)
        it copies or pastes the pad instead, never starting or stopping it"""
        self.select(chain_id, phrase)
        if self.pad_mode:
            self._armed_tap()
            return
        chain = self.chain_manager.chains.get(chain_id)
        if chain is not None:
            toggle_pad(self.zynseq, chain, phrase)

    @Slot(int, int)
    def longPressPad(self, chain_id, phrase):
        """As a bold press in Tk: edit the pad. In the daw layout the pad's sheet (edit, copy,
        paste, clear, length, ...), opened at the long press threshold; the phrase launchers:
        their phrase options, as always"""
        self.select(chain_id, phrase)
        if getattr(self.ui, "_layout_mode", "keypad") == "daw":
            self.pad_menu()
        else:
            self.edit_pad()

    def edit_pad(self):
        """zynthian_gui_mixer.edit_pad: pattern editor, audio clip or phrase menu"""
        chain = self.chain_manager.get_active_chain()
        if chain is None:
            return
        if chain.chain_id == 0:
            self.phrase_menu()
        elif isinstance(chain.midi_chan, int) and chain.midi_chan < zynseq.PHRASE_CHANNEL:
            if chain.midi_chan > 15:
                # Audio clip (clippy): its processor's controls, with this phrase's clip
                proc = chain.get_processors()[0]
                chain.set_current_processor(proc)
                proc.engine.set_phrase(proc, self.zynseq.phrase)
                self.ui.chain_control(chain.chain_id, proc)
            else:
                self.ui.show_screen("pattern_editor")

    def pad_menu(self):
        """The selected pad's sheet (a long press in the daw layout): edit it (as the bold press),
        copy, paste, clear, its length and name, and Tk's options of the pad's sequence (the
        phrase menu of its channel: duration, automate, ...). The phrase launchers: their phrase
        options"""
        chain = self.chain_manager.get_active_chain()
        if chain is None:
            return
        if chain.chain_id == 0:
            self.phrase_menu()
            return
        pattern = self.selected_pattern()
        proc = self.selected_clip_processor() if pattern is None else None
        if pattern is None and proc is None:
            return
        zs = self.zynseq
        chan, phrase = chain.midi_chan, zs.phrase
        name = zs.get_sequence_name(zs.scene, phrase, chan) or ""
        opts = [("Edit pattern" if pattern is not None else "Edit clip", self.edit_pad, None, None),
                ("Copy to clipboard 1", lambda: self.copy_pad(0), None, None),
                ("Copy to clipboard 2", lambda: self.copy_pad(1), None, None)]
        for i in (0, 1):
            src = self.clipboard[i]
            if src is not None and self.can_paste(i):
                what = zs.get_sequence_name(zs.scene, src[1], src[2]) or ("clip" if src[0] == "CLP" else "pattern")
                opts.append((f"Paste {what} from clipboard {i + 1}", lambda i=i: self.cuia_paste([i]), None, None))
        if pattern is not None:
            opts.append(("Clear pattern", lambda: self.ui.confirm(f"Clear {name or 'the pattern'}?",
                                                                  lambda: self._clear_pattern(pattern, phrase, chan)),
                         None, None))
            beats = zs.libseq.getBeatsInPattern(pattern)
            opts.append((f"Length ({self._length_text(beats, phrase)})", lambda: self._pick_length(pattern, phrase),
                         None, None))
            opts.append((f"Rename ({name})" if name else "Rename", lambda: self._rename(phrase, chan, name), None, None))
        opts.append(("Sequence options", lambda: self.phrase_menu(chan), None, None))
        if pattern is not None:
            opts.append(("Show in arranger", lambda: self.ui.arranger.show_sequence((zs.scene, phrase, chan)),
                         None, None))
            opts.append(("Show as notes", lambda: self.ui.note_view.show_sequence((zs.scene, phrase, chan)),
                         None, None))
        self.ui.show_options(f"Pad: {name}" if name else "Pad", opts)

    def _bpb(self, phrase):
        zs = self.zynseq
        try:
            return zs.state["scenes"][zs.scene]["phrases"][phrase]["bpb"] or zs.bpb or 4
        except Exception:
            return getattr(zs, "bpb", 4) or 4

    def _length_text(self, beats, phrase):
        bpb = self._bpb(phrase)
        bars, extra = (beats // bpb if bpb > 1 else 0), beats % bpb
        beats_text = "" if extra == 0 else ("1 beat" if extra == 1 else f"{extra} beats")
        bars_text = "" if bars == 0 else ("1 bar" if bars == 1 else f"{bars} bars")
        return f"{bars_text} + {beats_text}" if bars and extra else bars_text + beats_text

    def _pick_length(self, pattern, phrase):
        """The pattern's length (the pattern editor's Length), confirmed when it gets shorter
        than a pattern with notes"""
        libseq = self.zynseq.libseq
        current = libseq.getBeatsInPattern(pattern)

        def apply(beats):
            def do():
                libseq.setBeatsInPattern(pattern, beats)
                self.padsChanged.emit()
            if beats < current and not libseq.isPatternEmpty(pattern):
                self.ui.confirm("Reducing beats in pattern will truncate pattern", do)
            else:
                do()
        choices = [(self._length_text(b, phrase), b) for b in range(1, 65)]
        self.ui.show_options("Length", [(label, lambda v=b: apply(v), None, None) for label, b in choices],
                             max(0, current - 1))

    def _clear_pattern(self, pattern, phrase, chan):
        libseq = self.zynseq.libseq
        libseq.clearPattern(pattern)
        if libseq.getPlayState(self.zynseq.scene, phrase, chan) != zynseq.SEQ_STOPPED:
            libseq.sendMidiCommand(0xB0 | chan, 123, 0)   # all notes off
        self.padsChanged.emit()

    def _rename(self, phrase, chan, name):
        zs = self.zynseq

        def named(text):
            zs.set_sequence_param(zs.scene, phrase, chan, "name", text[:8])
            self.padsChanged.emit()
        self.ui.show_keyboard(named, name, "Rename")

    def toggle_selected(self):
        chain = self.chain_manager.get_active_chain()
        if chain is not None:
            toggle_pad(self.zynseq, chain, self.zynseq.phrase)

    def select_offset(self, step):
        phrase = self.zynseq.phrase + step
        if 0 <= phrase < self.zynseq.phrases:
            self.zynseq.select_phrase(phrase)

    # Screen "launcher" (ZynUI): the mixer view in launcher mode

    def build(self):
        self.padsChanged.emit()

    def hide(self):
        self.disarm()

    def navigate(self, what):
        if self.moving_phrase:
            if what in ("up", "down"):
                self.move_phrase(-1 if what == "up" else 1)
            elif what in ("select", "select_bold"):
                self.end_moving_phrase()
            return
        if what == "up":
            self.select_offset(-1)
        elif what == "down":
            self.select_offset(1)
        elif what == "left":
            self.chain_manager.previous_chain()
        elif what == "right":
            self.chain_manager.next_chain()
        elif what == "select":
            self.toggle_selected()
        elif what == "select_bold":
            self.edit_pad()

    # Knobs and switches: as the Tk mixer in launcher mode (zynthian_gui_mixer); the parts the
    # mixer shares come from the mixer's screen object

    def _mixer(self):
        return self.ui.qml_screen_objects["mixer"]

    def zynpot_steps(self):
        """As the mixer (Tk's launcher is the mixer screen)"""
        return self._mixer().zynpot_steps()

    def zynpot(self, i, d):
        """The layout's ctrl_order[2] the phrase (up / down: knob 2, on V4 kits knob 1), knob 3 the
        chain (moving: the phrase), the others as the mixer: 0 / 1 level and balance, 2 main"""
        if i == zynthian_gui_config.layout["ctrl_order"][2]:
            self.navigate("down" if d > 0 else "up")
            return True
        if i == 3 and self.moving_phrase:
            self.move_phrase(1 if d > 0 else -1)
            return True
        return self._mixer().zynpot(i, d)

    def switch(self, i, t):
        if i == 2 and t == "B":
            self.ui.show_screen("tempo")
            return True
        if i == 3:
            return self.switch_select(t)
        if self._mixer().switch(i, t):
            return True
        # ALT (zynthian_gui_mixer.switch in launcher mode; the V5 / touch keypad wiring, as the
        # pattern editor's): F1 / F2 paste the clipboard slot, bold copy the pad into it; F3 add a
        # chain, bold move it
        if self.ui.alt_mode and t in ("S", "B"):
            if i in CLIPBOARD_SWITCHES:
                n = CLIPBOARD_SWITCHES.index(i)
                self.cuia_paste([n]) if t == "S" else self.cuia_copy([n])
                return True
            if i == ADD_CHAIN_SWITCH:
                return self.cuia_v5_zynpot_switch([2, t])
        return False

    def fkey_labels(self):
        """The keypad's F-key labels for the keys switch() takes (KeypadLeds.functionLabels): with
        ALT F1 / F2 the clipboard slots, F3 add chain"""
        if not self.ui.alt_mode:
            return {}
        return {CLIPBOARD_SWITCHES[0]: "CLIP 1", CLIPBOARD_SWITCHES[1]: "CLIP 2", ADD_CHAIN_SWITCH: "ADD"}

    # The clipboard (zynthian_gui_mixer copy_to_clipboard / paste_from_clipboard): the selected
    # pad's pattern ("PAT", phrase, sequence, pattern) or audio clip ("CLP", phrase, chan,
    # processor), shared with the pattern editor (its COPY / PASTE and menu entries)

    @property
    def clipboard(self):
        return self.ui.pattern_editor.clipboard

    def selected_pattern(self):
        """The selected pad's pattern (get_selected_pattern): a MIDI chain's, not the phrase
        launchers'"""
        chain = self.chain_manager.get_active_chain()
        if (chain is None or chain.chain_id == 0 or not isinstance(chain.midi_chan, int) or chain.midi_chan > 15
                or self.zynseq.phrase >= self.zynseq.phrases):
            return None
        pattern = self.zynseq.libseq.getPattern(self.zynseq.scene, self.zynseq.phrase, chain.midi_chan, 0, 0)
        return pattern if 0 <= pattern < NO_PATTERN else None

    def selected_clip_processor(self):
        """The selected pad's audio clip processor (get_selected_clippy_proc)"""
        chain = self.chain_manager.get_active_chain()
        if chain is not None and isinstance(chain.midi_chan, int) and 15 < chain.midi_chan < zynseq.PHRASE_CHANNEL:
            procs = chain.get_processors()
            return procs[0] if procs else None
        return None

    def cuia_copy(self, params=None):
        """COPY i: the selected pad into clipboard slot i (ALT F1 / F2 bold)"""
        self.copy_pad(int(params[0]) if params else 0)
        return True

    def copy_pad(self, i=0):
        """The selected pad into clipboard slot i; False if it can't be copied"""
        if not 0 <= i < len(self.clipboard):
            return False
        chain = self.chain_manager.get_active_chain()
        pattern = self.selected_pattern()
        if pattern is not None:
            self.clipboard[i] = ("PAT", self.zynseq.phrase, chain.midi_chan, pattern)
        else:
            proc = self.selected_clip_processor()
            if proc is None:
                self.ui.show_info("This pad can't be copied")
                return False
            self.clipboard[i] = ("CLP", self.zynseq.phrase, chain.midi_chan, proc)
        self.ui.show_info(f"Pad copied to clipboard {i + 1}")
        return True

    def can_paste(self, i=0):
        """can_paste_from_clipboard: None the pad doesn't take it (another kind, nothing copied),
        False the pad is the copy's own, True it can"""
        src = self.clipboard[i] if 0 <= i < len(self.clipboard) else None
        if src is None:
            return None
        if src[0] == "PAT":
            pattern = self.selected_pattern()
            if pattern is None:
                return None
            return pattern != src[3]
        proc = self.selected_clip_processor()
        if proc is None:
            return None
        return not (proc == src[3] and self.zynseq.phrase == src[1])

    def cuia_paste(self, params=None):
        """PASTE i: clipboard slot i into the selected pad (ALT F1 / F2); a pattern or clip that
        isn't empty after a confirmation"""
        i = int(params[0]) if params else 0
        can = self.can_paste(i)
        if not can:
            self.ui.show_info("Nothing to paste here" if can is None else "Can't paste a pad over itself")
            return True
        src = self.clipboard[i]
        if src[0] == "PAT":
            chain = self.chain_manager.get_active_chain()
            self.ui.pattern_editor.paste_pattern(src, self.selected_pattern(), self.zynseq.phrase, chain.midi_chan)
        else:
            proc = self.selected_clip_processor()
            phrase = self.zynseq.phrase
            if proc.engine.is_clip_busy(proc, phrase):
                self.ui.confirm("Overwrite this audio clip?", lambda: self._paste_clip(src, proc, phrase))
            else:
                self._paste_clip(src, proc, phrase)
        return True

    def _paste_clip(self, src, proc, phrase):
        try:
            proc.engine.copy_clip(src[3], src[1], proc, phrase)
        except Exception as e:
            logging.error(f"can't paste the clip: {e}")
        self.padsChanged.emit()

    # Touch copy / paste: the bar's COPY / PASTE arm a mode in which pad taps copy / paste the
    # tapped pad instead of starting / stopping it (selecting a pad by touch plays it, so the
    # kit's way, acting on the selected pad, doesn't work there). A quick tap arms (COPY: the next
    # pad, then off; PASTE: every pad tapped until PASTE again, BACK or another screen); held,
    # pads tapped meanwhile with another finger are one-shot (released: off); a long press makes
    # it clipboard 2. One of the two at a time

    @Property(str, notify=padModeChanged)
    def padMode(self):
        return self.pad_mode

    def arm(self, mode, slot=0):
        if mode not in ("copy", "paste"):
            mode = ""
        if (mode, slot) != (self.pad_mode, self.pad_slot):
            self.pad_mode, self.pad_slot = mode, slot
            self.padModeChanged.emit()

    @Slot()
    def disarm(self):
        self._held = ""
        self.arm("")

    def bar_press(self, mode, down):
        """COPY / PASTE in the bar going down / up"""
        if down:
            self._held_was_armed = self.pad_mode == mode
            self._held, self._held_used, self._held_long = mode, False, False
            if not self._held_was_armed:
                self.arm(mode, 0)
            return
        if self._held != mode:
            return
        used, was_armed, long = self._held_used, self._held_was_armed, self._held_long
        self._held = ""
        # pads tapped while held: one-shot; a tap on the armed button: off
        if used or (was_armed and not long):
            self.disarm()

    def bar_hold(self, mode):
        """A long press on COPY / PASTE: clipboard 2 (unless pads were tapped already)"""
        if self._held == mode and not self._held_used:
            self._held_long = True
            self.arm(mode, 1)

    def _armed_tap(self):
        """A pad tapped while armed (the pad is selected)"""
        if self.pad_mode == "copy":
            done = self.copy_pad(self.pad_slot)
            if self._held:
                self._held_used = True
            elif done:
                self.disarm()
        elif self.pad_mode == "paste":
            self.cuia_paste([self.pad_slot])
            if self._held:
                self._held_used = True

    def bar_hint(self):
        """The top bar's title while armed (BarActions.hint)"""
        n = self.pad_slot + 1
        if self.pad_mode == "copy":
            return f"Tap the pad to copy (clipboard {n})"
        if self.pad_mode == "paste":
            return f"Tap pads to paste clipboard {n}"
        return ""

    def bar_actions(self):
        """The daw bar's context buttons (docs/qt-daw-actions.md): COPY / PASTE (armed modes,
        above; the kit's ALT F1 / F2 act on the selected pad), add and move a chain (ALT F3, knob
        3), the chain manager (BACK bold); the pads' taps and long presses are touch already"""
        def label(mode, text):
            return f"{text} 2" if self.pad_mode == mode and self.pad_slot == 1 else text
        return [
            {"id": "copy", "label": label("copy", "COPY"),
             "title": "Copy a pad: tap it (hold COPY: clipboard 2)", "lit": self.pad_mode == "copy",
             "press": lambda down: self.bar_press("copy", down), "hold": lambda: self.bar_hold("copy")},
            {"id": "paste", "label": label("paste", "PASTE"),
             "title": "Paste into pads: tap them (hold PASTE: clipboard 2)", "lit": self.pad_mode == "paste",
             "press": lambda down: self.bar_press("paste", down), "hold": lambda: self.bar_hold("paste"),
             "active": any(c is not None for c in self.clipboard[:2])},
            {"id": "add", "label": "ADD", "title": "Add chain", "tap": "V5_ZYNPOT_SWITCH 2,S"},
            {"id": "move", "label": "MOVE", "title": "Move chain", "tap": "V5_ZYNPOT_SWITCH 2,B",
             "active": self.chain_manager.get_active_chain() is not None},
            {"id": "chains", "label": "CHAINS", "title": "Chain manager", "tap": "BACK B"},
        ]

    def switch_select(self, t="S"):
        if t == "S":
            self.navigate("select")
        elif t == "B":
            self.navigate("select_bold")
        else:
            return False
        return True

    def cuia_v5_zynpot_switch(self, params):
        try:
            i = int(params[0])
        except (TypeError, ValueError, IndexError):
            return False
        if i == 3:
            self.switch_select(str(params[1]).upper())
            return True
        return self._mixer().cuia_v5_zynpot_switch(params)

    def update_wsleds(self, leds):
        return self._mixer().update_wsleds(leds)

    def cuia_back(self, params=None):
        return self._mixer().cuia_back(params)

    def back(self):
        """BACK in the launcher: back to the mixer (Tk toggles the launcher mode); first it ends
        the armed copy / paste"""
        if self.pad_mode:
            self.disarm()
            return True
        if self.moving_phrase:
            self.end_moving_phrase()
            return True
        self.ui.show_screen("mixer", history=False)
        return True

    # Moving the selected phrase (phrase menu: Move / Clone)

    @Property(bool, notify=movingPhraseChanged)
    def movingPhrase(self):
        return self.moving_phrase

    def start_moving_phrase(self):
        self.moving_phrase = True
        self.movingPhraseChanged.emit()
        self.padsChanged.emit()

    @Slot()
    def end_moving_phrase(self):
        self.moving_phrase = False
        self.movingPhraseChanged.emit()
        self.padsChanged.emit()

    @Slot(int)
    def move_phrase(self, step):
        to = self.zynseq.phrase + step
        if 0 <= to < self.zynseq.phrases:
            self.zynseq.nudge_phrase(self.zynseq.scene, self.zynseq.phrase, step > 0)
            self.padsChanged.emit()
            self.phraseChanged.emit()   # nudge_phrase moves the selection without a signal

    # Phrase menu (zynthian_gui_mixer.phrase_menu, shared: zynthian_launcher_data)

    def phrase_menu(self, chan=None):
        """Options of the selected phrase (chan None) or of chan's sequence in it"""
        if chan is None:
            chan = zynseq.PHRASE_CHANNEL
        menu = phrase_menu_options(self.zynseq, chan)
        if not menu:
            return
        title, rows = menu
        options = [(label, (lambda k=key, v=value: self._phrase_option(chan, k, v)) if key else None, None, None)
                   for key, label, value in rows]
        self.ui.show_options(title, options)

    def _pick(self, chan, title, choices, current, apply):
        """Options list of (label, value), current selected; apply(value), then the menu again"""
        selected = next((i for i, (_, v) in enumerate(choices) if v == current), 0)

        def chosen(value):
            apply(value)
            self.phrase_menu(chan)

        self.ui.show_options(title, [(label, lambda v=value: chosen(v), None, None) for label, value in choices],
                             selected)

    def _set(self, chan, symbol):
        sm = self.ui.state_manager
        return lambda value: set_phrase_value(self.zynseq, self.chain_manager, sm, chan, symbol, value)

    def _phrase_option(self, chan, key, value):
        zs = self.zynseq
        match key:
            case "duration":
                self._pick(chan, "Duration", list(zip(DURATION_LABELS, range(len(DURATION_LABELS)))),
                           duration_to_index(value), self._set(chan, "duration"))
            case "automate":
                self._pick(chan, "Automate", [(title, offset) for offset, title in follow_choices(zs)], value,
                           self._set(chan, "automate"))
            case "loop_count":
                self._pick(chan, "Loop count", [(label, v) for v, label in LOOP_COUNT_CHOICES], value,
                           self._set(chan, "loop_count"))
            case "loops_to_play":
                self._loops_to_play(chan, value)
            case "tempo":
                apply = self._set(chan, "tempo")
                self.ui.edit_value("Tempo (BPM)", float(value or zs.get_tempo()), 10.0, 420.0,
                                   lambda v: (apply(v), self.phrase_menu(chan)), step=1, decimals=1)
            case "remove_tempo":
                zs.set_sequence_param(zs.scene, value, zynseq.PHRASE_CHANNEL, "tempo", 0)
                self.phrase_menu(chan)
            case "bpb":
                self._pick(chan, "Beats per bar", [(str(i), i) for i in range(1, 25)], value,
                           self._set(chan, "bpb"))
            case "rename":
                def rename(name):
                    zs.set_sequence_param(zs.scene, zs.phrase, zynseq.PHRASE_CHANNEL, "name", name[:8])
                    self.phrase_menu(chan)
                self.ui.show_keyboard(rename, value, "Phrase name (8 characters)")
            case "insert":
                zs.insert_phrase(zs.scene, value)
                self.padsChanged.emit()
                self.ui.show_screen("launcher", history=False)
            case "clone":
                sm = self.ui.state_manager
                sm.start_busy("clone_phrase", "Cloning phrase...")
                try:
                    zs.duplicate_phrase(zs.scene, value)
                    zs.select_phrase(value + 1)
                finally:
                    sm.end_busy("clone_phrase")
                self.ui.show_screen("launcher", history=False)
                self.start_moving_phrase()
            case "move":
                self.ui.show_screen("launcher", history=False)
                self.start_moving_phrase()
            case "delete":
                def remove():
                    zs.remove_phrase(zs.scene, value)
                    self.padsChanged.emit()
                self.ui.confirm(f"Remove phrase {value + 1}?", remove)

    def _loops_to_play(self, chan, flags):
        def toggle(params):
            self._loops_to_play(chan, toggle_play_flag(self.zynseq, params))

        options = [(label, lambda p=params: toggle(p), None, None)
                   for label, params in loops_to_play_options(self.zynseq, flags)]
        if options:
            self.ui.show_options("Loops to play", options)
