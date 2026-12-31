"""A pattern's options ("Pattern options", zynthian_gui_pated_base / _notes / _cc get_menu_options),
shared by the pattern editor's menu (PATTERN, OPT) and the launcher's pad sheet (a long press on a
pad, OPT on the launcher: docs/qt-daw-actions.md "The pad's sheet").

PatternMenu works on one pattern of a sequence. libseq's pattern functions act on its selected
pattern, so every read and change selects it first (the editor's own pattern while it is shown;
the launcher's pad otherwise). With the editor (editor=PatternEditor) the menu is Tk's, in Tk's
order, with the editor's own entries (CC view, note entry, zoom, clipboard, recording, undo);
without (the pad sheet) only what applies to a pattern that isn't open: pattern_entries().

Changes: with the editor its undo steps (_flush_pending before, _changed after a change to the
notes) and its reload (load() after the length, steps per beat, scale, a file); without, an undo
snapshot of the pattern after a change to its notes and changed() (the launcher: padsChanged)."""

import os

from zyngui.zynthian_pated_data import CHORD_MODES, CHORDS, NOTE_NAMES, STEPS_PER_BEAT, scale_names
from zyngui.zynthian_pated_smf import PATTERNS_DIR, SMF_EXPORT_DIR, analyze_smf, export_smf, import_smf
from zynqt.screens.file_picker import FilePicker


def length_text(beats, bpb=4):
    """zynthian_gui_pated_base.get_pattern_length: bars and beats ("2 bars + 1 beat")"""
    bars = beats // bpb if bpb > 1 else 0
    extra = beats % bpb
    beats_text = "" if extra == 0 else ("1 beat" if extra == 1 else f"{extra} beats")
    bars_text = "" if bars == 0 else ("1 bar" if bars == 1 else f"{bars} bars")
    return f"{bars_text} + {beats_text}" if bars and extra else bars_text + beats_text


class PatternMenu:
    def __init__(self, ui, pattern, phrase, sequence, channel, bpb=4, editor=None, changed=None):
        self.ui = ui
        self.zynseq = ui.state_manager.zynseq
        self.libseq = self.zynseq.libseq
        self.pattern = pattern
        self.phrase = phrase
        self.sequence = sequence
        self.channel = channel
        self.bpb = bpb or 4
        self.ed = editor
        self._changed_cb = changed

    # Selection and change hooks

    def _sel(self):
        self.libseq.selectPattern(self.pattern)
        return self.libseq

    def _before(self):
        if self.ed is not None:
            self.ed._flush_pending()

    def _notes_changed(self):
        """After a change to the notes: one undo step"""
        if self.ed is not None:
            self.ed._changed()
        else:
            self._sel().savePatternSnapshot()
            self._changed()

    def _reload(self):
        """After a change to the pattern's shape (length, steps, scale, a file)"""
        if self.ed is not None:
            self.ed.load()
        else:
            self._changed()

    def _changed(self):
        if self._changed_cb:
            self._changed_cb()

    def _pick(self, title, choices, current, apply):
        selected = next((i for i, (_, v) in enumerate(choices) if v == current), 0)
        self.ui.show_options(title, [(label, lambda v=value: apply(v), None, None) for label, value in choices],
                             selected)

    def _seq_info(self):
        zs = self.zynseq
        try:
            return zs.state["scenes"][zs.scene]["phrases"][self.phrase]["sequences"][self.sequence]
        except Exception:
            return {}

    def sequence_name(self):
        return self.zynseq.get_sequence_name(self.zynseq.scene, self.phrase, self.sequence) or ""

    # The menu

    def title(self):
        name = self._seq_info().get("name")
        return "Pattern options" + (f": {name}" if name else "")

    def show(self):
        self.ui.show_options(self.title(), self.options())

    def options(self):
        """The menu, Tk's entries and order; the editor's own entries with an editor"""
        ls = self._sel()
        ed = self.ed
        cc = ed is not None and ed.cc_mode
        info = self._seq_info()
        opts = []

        def head(t):
            opts.append((f"> {t}", None, None, None))

        def add(label, action):
            opts.append((label, action, None, None))

        # _SEQUENCE (no heading)
        if info:
            name = info.get("name") or ""
            add(f"Rename ({name})" if name else "Rename", self.rename_sequence)
            repeat = info.get("repeat", 0)
            mode = ("LOOP" if repeat == 255 else "ONESHOT" if repeat == 1 else f"PLAY {repeat} TIMES") \
                if repeat > 0 else "DISABLED"
            add(f"Play mode ({mode})", self.pick_playmode)
            opts.append(self.program_change_entry())
        # _PATTERN (no heading)
        if ed is not None:
            add("Edit Notes" if cc else "Edit CC", ed.toggleCcMode)
            if not cc:
                add("Hide note lanes" if ed.lanes_mode else "Note lanes (per-note curves)", ed.toggleLanesMode)
                if ed.lanes_mode:
                    add("Note lane shapes and settings", ed.lanesMenu)
        opts += self.shape_entries()
        if cc:
            interp = bool(ls.getInterpolateCC(ed.cc_num))
            add(("\u2612" if interp else "\u2610") + f" Interpolate CC{ed.cc_num} values",
                lambda: (self._sel().setInterpolateCC(ed.cc_num, not interp), ed.ccChanged.emit()))
            add(f"CC number ({ed.cc_num})", ed.pickCc)
        else:
            opts += self.note_entries()
        # EDIT
        head("EDIT")
        if ed is not None and not cc:
            rest = ls.getInputRest()
            add(f"Rest-step note ({NOTE_NAMES[rest % 12]}{rest // 12 - 1})" if rest < 128 else "Rest note (None)",
                ed._pick_rest)
            add(f"Chord mode ({CHORD_MODES[ed.chord_mode]})", ed._pick_chord_mode)
            if ed.chord_mode == 1:
                add(f"Chord type ({CHORDS[ed.chord_type][0]})", lambda: self._pick(
                    "Chord type", [(c[0], i) for i, c in enumerate(CHORDS)], ed.chord_type, ed._set_chord_type))
            elif ed.chord_mode >= 2:
                add(f"Diatonic key ({NOTE_NAMES[ed.chord_tonic]})", lambda: self._pick(
                    "Diatonic key", list(zip(NOTE_NAMES, range(12))), ed.chord_tonic, ed._set_chord_tonic))
        if not cc:
            opts.append(self.transpose_entry())
        if ed is not None:
            add("Grid zoom", lambda: self.ui.edit_value("Zoom", ed.zoom, ed._zoom_limits[0], ed._zoom_limits[1],
                                                       lambda v: ed.setZoom(int(v))))
            if info:
                name = self.sequence_name()
                add(f"Copy this ({name}) to clipboard #1", lambda: ed.cuia_copy([0]))
                add(f"Copy this ({name}) to clipboard #2", lambda: ed.cuia_copy([1]))
                for i, src in enumerate(ed.clipboard):
                    if src is not None and src[0] == "PAT" and src[3] != self.pattern:
                        sname = self.zynseq.get_sequence_name(self.zynseq.scene, src[1], src[2])
                        add(f"Paste {sname} from clipboard #{i + 1}", lambda i=i: ed.cuia_paste([i]))
            add("Clear pattern ALL", lambda: self.ui.confirm(f"Clear pattern {self.pattern}?", ed._clear))
            if cc:
                add(f"Clear pattern CC{ed.cc_num}", lambda: self.ui.confirm(
                    f"Clear CC{ed.cc_num} in pattern {self.pattern}?", ed._clear_cc))
            else:
                add("Clear pattern notes", lambda: self.ui.confirm(
                    f"Clear notes in pattern {self.pattern}?", self.clear_notes))
        if not cc:
            opts += self.file_entries()
        if ed is not None:
            # Qt only, after Tk's entries (Tk's list positions stay)
            add(("\u2612" if ls.isMidiRecord() else "\u2610") + " Record MIDI", ed.toggleRecording)
            add("New note values", ed.entryOptions)
            add("Undo all", ed._undo_all)
        return opts

    def pattern_entries(self):
        """What applies to a pattern that isn't open (the pad sheet): program change, the
        pattern's shape (length, steps per beat, quantization, swing, humanization, play chance,
        scale, tonic), transpose and the files. Left out: the sequence's rename and play mode (the
        pad sheet has its rename, Sequence options the play mode as Duration) and the editor's own
        entries"""
        self._sel()
        return ([("> PATTERN", None, None, None), self.program_change_entry()] + self.shape_entries()
                + self.note_entries() + [self.transpose_entry(), ("> FILES", None, None, None)]
                + self.file_entries())

    # Entries

    def program_change_entry(self):
        pc = self._sel().getProgramChange(0)
        return (f"Program Change ({pc if pc <= 127 else 'None'})", self.pick_program_change, None, None)

    def shape_entries(self):
        ls = self._sel()
        qn = ls.getQuantizeNotes()
        qval = "DISABLED" if qn <= 0 else ("1 step" if qn == 1 else f"1/{qn} step")
        swing = int(100.0 * ls.getSwingAmount())
        human = int(100.0 * ls.getHumanTime())
        return [
            (f"Length ({length_text(ls.getBeatsInPattern(self.pattern))})", self.pick_length, None, None),
            (f"Steps/Beat ({ls.getStepsPerBeat()})", self.pick_steps_per_beat, None, None),
            self.loop_entry(),
        ] + self.loop_region_entries() + [
            (f"Quantization ({qval})", self.pick_quantization, None, None),
            (f"Swing Amount ({swing}%)", lambda: self.ui.edit_value(
                "Swing Amount", swing, 0, 100, lambda v: self._sel().setSwingAmount(v / 100.0)), None, None),
            (f"Swing Divisor ({ls.getSwingDiv()})", lambda: self.ui.edit_value(
                "Swing Divisor", self._sel().getSwingDiv(), 1, max(1, self._sel().getStepsPerBeat()),
                lambda v: self._sel().setSwingDiv(int(v))), None, None),
            (f"Time Humanization ({human})", lambda: self.ui.edit_value(
                "Time Humanization", human, 0, 100, lambda v: self._sel().setHumanTime(v / 100.0)), None, None),
        ]

    def loop_entry(self):
        """The loop region (non-destructive, docs/qt-pattern-loop.md): on / off, its beats; a tap toggles it
        (without a region: the cursor's bar)"""
        ls = self._sel()
        start, end, on = (ls.getPatternLoopStart(self.pattern), ls.getPatternLoopEnd(self.pattern),
                          ls.getPatternLoopOn(self.pattern))
        spb = max(1, ls.getStepsPerBeat())
        whole = start == 0 and (end == 0 or end >= ls.getSteps())
        span = "whole pattern" if whole else f"beat {start / spb + 1:g} to {end / spb + 1:g}"
        return (("\u2612" if on and not whole else "\u2610") + f" Loop region ({span})",
                self.ed.toggleLoop if self.ed is not None
                else lambda: self._sel().setPatternLoopOn(self.pattern, not on), None, None)

    def loop_region_entries(self):
        """With a region: the view fitted to it (the editor), the whole pattern again"""
        ls = self._sel()
        if ls.getPatternLoopStart(self.pattern) == 0 and ls.getPatternLoopEnd(self.pattern) in (0, ls.getSteps()):
            return []
        out = []
        if self.ed is not None:
            out.append(("Fit view to the loop region", self.ed.fitLoop, None, None))

        def whole():
            self._sel().setPatternLoop(self.pattern, 0, 0)
            if self.ed is not None:
                self.ed._read_loop()
        out.append(("Loop region: the whole pattern", whole, None, None))
        return out

    def note_entries(self):
        ls = self._sel()
        velo = int(ls.getHumanVelo())
        chance = round(100 * ls.getPlayChance())
        scales = scale_names(self.ui.chain_manager, self.channel)
        scale = ls.getScale()
        tonic = ls.getTonic()
        return [
            (f"Velocity Humanization ({velo})", lambda: self.ui.edit_value(
                "Velocity Humanization", velo, 0, 100, lambda v: self._sel().setHumanVelo(float(v))), None, None),
            (f"Note Play Chance ({chance}%)", lambda: self.ui.edit_value(
                "Note Play Chance", chance, 0, 100, lambda v: self._sel().setPlayChance(v / 100)), None, None),
            (f"Scale ({scales[scale] if scale < len(scales) else scale})", lambda: self._pick(
                "Scale", list(zip(scales, range(len(scales)))), scale, self.set_scale), None, None),
            (f"Tonic ({NOTE_NAMES[tonic % 12]})", lambda: self._pick(
                "Tonic", list(zip(NOTE_NAMES, range(12))), tonic, self.set_tonic), None, None),
        ]

    def transpose_entry(self):
        return ("Transpose pattern", lambda: self._pick("Transpose", [("down", -1), ("up", 1)], 0, self.transpose),
                None, None)

    def file_entries(self):
        return [
            ("Load pattern", self.load_pattern_file, None, None),
            ("Save pattern", lambda: self.ask_file_name(PATTERNS_DIR, "zpat", self.save_pattern_file), None, None),
            ("Import from SMF", self.import_smf, None, None),
            ("Export to SMF", lambda: self.ask_file_name(SMF_EXPORT_DIR, "mid", self.export_smf), None, None),
        ]

    # Actions

    def rename_sequence(self):
        zs = self.zynseq

        def named(name):
            zs.set_sequence_param(zs.scene, self.phrase, self.sequence, "name", name[:8])
            if self.ed is not None:
                self.ed.patternChanged.emit()
            else:
                self._changed()
        self.ui.show_keyboard(named, self.sequence_name(), "Rename")

    def pick_playmode(self):
        zs = self.zynseq
        labels = ["DISABLED", "LOOP", "ONESHOT"] + [f"PLAY {i} TIMES" for i in range(2, 25)]
        repeat = self._seq_info().get("repeat", 0)
        value = 0 if repeat == 0 else (1 if repeat == 255 else 1 + repeat)

        def apply(v):
            zs.set_sequence_param(zs.scene, self.phrase, self.sequence, "repeat",
                                  0 if v == 0 else (255 if v == 1 else v - 1))
        self._pick("Playmode", list(zip(labels, range(len(labels)))), value, apply)

    def pick_program_change(self):
        program = self._sel().getProgramChange(0) + 1
        if program > 128:
            program = 0

        def apply(v):
            ls = self._sel()
            v -= 1
            if v < 0 or v > 127:
                ls.removeProgramChange(0)
            else:
                ls.addProgramChange(0, v)
            self._changed()
        self._pick("Program", [("None", 0)] + [(str(i), i + 1) for i in range(128)], program, apply)

    def pick_length(self):
        ls = self._sel()

        def apply(beats):
            def do():
                self._sel().setBeatsInPattern(self.pattern, beats)
                self._sel().resetPatternSnapshots()
                self._reload()
            if self._sel().getLastStep() >= self._sel().getStepsPerBeat() * beats:
                self.ui.confirm("Reducing beats in pattern will truncate pattern", do)
            else:
                do()
        # Tk's param editor 'Length' (menu_cb): the lengths as bars and beats
        self._pick("Length", [(length_text(b, self.bpb), b) for b in range(1, 65)],
                   ls.getBeatsInPattern(self.pattern), apply)

    def pick_steps_per_beat(self):
        def apply(spb):
            def do():
                self._sel().setStepsPerBeat(spb)
                self._sel().resetPatternSnapshots()
                self._reload()
            self.ui.confirm("Changing steps per beat may alter timing and/or lose notes?", do)
        self._pick("Steps per beat", [(str(s), s) for s in STEPS_PER_BEAT], self._sel().getStepsPerBeat(), apply)

    def pick_quantization(self):
        divs = [0, 1, 2, 3, 4, 6, 8]
        labels = ["DISABLED", "1 step", "1/2 step", "1/3 step", "1/4 step", "1/6 step", "1/8 step"]
        self._pick("Quantization Divisor", list(zip(labels, divs)), self._sel().getQuantizeNotes(),
                   lambda v: self._sel().setQuantizeNotes(v))

    def set_scale(self, scale):
        self._sel().setScale(scale)
        self._reload()

    def set_tonic(self, tonic):
        self._sel().setTonic(tonic)
        self._reload()

    def transpose(self, offset):
        self._before()
        if self._sel().getScale():
            # Transposing works on the chromatic scale (as Tk)
            self._sel().setScale(0)
            if self.ed is not None:
                self.ed.load()
        self._sel().transpose(offset)
        self._notes_changed()

    def clear_notes(self):
        self._before()
        self._sel().clearNotes()
        self._notes_changed()

    # Files (zynthian_gui_pated_base): patterns (.zpat) and Standard MIDI Files

    def ask_file_name(self, dirpath, ext, action):
        """Name a file in dirpath; action(path), after asking before overwriting"""
        def named(name):
            name = name.strip()
            if not name:
                return
            path = f"{dirpath}/{name}.{ext}"
            if os.path.exists(path):
                self.ui.confirm(f"Overwrite '{name}'?", lambda: action(path))
            else:
                action(path)
        self.ui.show_keyboard(named, f"pattern_{self.pattern}", "File name")

    def save_pattern_file(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if self.zynseq.save_pattern(self.pattern, path):
            self.ui.show_info(f"Saved {os.path.basename(path)}")
        else:
            self.ui.show_info(f"Can't save {os.path.basename(path)}")

    def load_pattern_file(self):
        def load(path):
            self.zynseq.load_pattern(self.pattern, path)
            # As zynthian_gui_pated_base: needed when the steps/beat changed; no undo past loading
            ls = self._sel()
            ls.setBeatsInPattern(self.pattern, ls.getBeatsInPattern(self.pattern))
            ls.resetPatternSnapshots()
            self._reload()

        def chosen(path):
            if self.zynseq.is_pattern_empty(self.pattern):
                load(path)
            else:
                self.ui.confirm(f"Replace pattern {self.pattern} with {os.path.basename(path)}?", lambda: load(path))
        FilePicker(self.ui).pick("Load pattern", ["zpat"], chosen)

    def _last_imports(self):
        """The MIDI file imported last per pattern (where the picker starts): the editor's"""
        return self.ui.pattern_editor.last_smf_import

    def import_smf(self):
        FilePicker(self.ui).pick("Import MIDI file", ["mid"], self.import_smf_file,
                                 self._last_imports().get(self.pattern))

    def import_smf_file(self, path):
        info = analyze_smf(path, self.bpb)
        if not info or not info[0]:
            self.ui.show_info(f"No notes in {os.path.basename(path)}")
            return
        channels, n_bars = info
        if len(channels) == 1:
            self.do_import_smf(path, channels[0][0], n_bars)
        else:
            self.ui.show_options("MIDI file channel", [
                (label, lambda chan=chan: self.do_import_smf(path, chan, n_bars), None, None)
                for chan, label in channels])

    def do_import_smf(self, path, chan, n_bars):
        """Notes and CCs of a channel of the file; the pattern's length from the file (up to 16
        bars, as Tk)"""
        self._last_imports()[self.pattern] = path
        ls = self._sel()
        beats = min(n_bars, 16) * self.bpb
        if beats != ls.getBeatsInPattern(self.pattern):
            # No undo past a length change (zynthian_gui_pated_base)
            ls.setBeatsInPattern(self.pattern, beats)
            ls.resetPatternSnapshots()
        else:
            self._before()
        n = import_smf(self._sel(), path, chan, self.bpb)
        self._sel().savePatternSnapshot()
        if self.ed is not None:
            self.ed._pending = False
        self._reload()
        self.ui.show_info(f"Imported {n} note{'' if n == 1 else 's'}" if n is not None
                          else f"Can't read {os.path.basename(path)}")

    def export_smf(self, path):
        if export_smf(self._sel(), path, self.channel):
            self.ui.show_info(f"Exported {os.path.basename(path)}")
        else:
            self.ui.show_info(f"Can't write {os.path.basename(path)}")
