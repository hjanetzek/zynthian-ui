"""Chain options (zynthian_gui_chain_options): add or remove effects, clean MIDI learn, the chain
controllers' pages, rename or remove the chain"""

import os

import zynautoconnect
from zynqt.screens.base import SelectorScreen, entry, separator
from zyngui.zynthian_audio_out_data import audio_inputs_label


TOOL_NOTES_REST_INFO = ("Notes a MIDI tool makes (an arpeggiator's, a chord tool's) start at the lanes' rest values: "
                        "only the sequencer's own notes play their clip lanes.")
TOOL_NOTES_FOLLOW_INFO = ("Each note ZM Arp plays follows the clip lanes of the held note it comes from, from where "
                          "that note's curves are when it starts: an arpeggio of a held note with a sweep sweeps.")
TOOL_NOTES_LV2_INFO = ("An LV2 MIDI tool on the way to this chain makes notes without a link to the note they come "
                       "from: they play rest values. Use ZM Arp (the native arpeggiator) to follow the lanes.")
# the per-note release times offered (seconds; zynthian_chain.PER_NOTE_RELEASES), the default
PER_NOTE_RELEASES = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0)
PER_NOTE_RELEASE = 0.5
RELEASE_INFO = ("How long a released note still sounds in the synth: its voice keeps its modulation until "
                "then, and new notes take free voices first. For synths without note ends (LV2, external).")
NOTE_ENDS_INFO = ("The synth (CLAP) reports when each voice's sound ends: a released voice keeps its modulation "
                  "until then, and new notes take free voices first.")
VOICES_NOW_INFO = ("The voices now: sounding (a key held or the pedal), releasing (released, the synth's sound may go "
                   "on), free. Shown when the page opens.")
PER_NOTE_INFO = ("Per-note modulation: an MPE expander in this chain's MIDI path gives every note a voice (an MPE "
                 "channel to the synth). The chain's own ZM modulators (LFO, Random, MIDI note, Envelope, Slew, "
                 "Clip lanes) run "
                 "per voice and modulate the synth's MPE pitch, pressure, timbre (and its extra CCs) per note. LV2 modulators, Lua "
                 "Sources and modulation chains stay mono (shared by the voices). The chain keeps its MIDI channel.")

LOCAL_MODULATOR_INFO = ("Add a modulator (LFO, envelope, Lua Source...) to this chain: it gets the chain's notes, "
                        "and has no modulation strip (amount 1, never held). For a modulator shared by several "
                        "chains, move it to a modulation chain (its processor options).")


CLIP_LANES_INFO = ("Clip lanes: the step sequencer's per-note curves (the pattern editor's Lanes mode) as modulation "
                   "sources \"lane 1..4\", each voice its own note's curve. Notes are matched at their frame; a MIDI "
                   "tool that changes notes (arpeggiator, chord) breaks the matching: the counts here show it.")

PER_NOTE_DEVICE_INFO = ("Per-note modulation for an external MPE device: an MPE expander between this chain and its "
                        "MIDI outputs gives every note a voice (an MPE member channel). The chain's own ZM modulators "
                        "(LFO, Random, MIDI note, Envelope, Slew, Clip lanes) run per voice and modulate the device's "
                        "MPE pitch, pressure and timbre per note. The device is told its MPE zone and bend ranges when "
                        "this is switched on, on a reconnect and on a snapshot load. Outputs to other chains get "
                        "the plain MIDI.")

BEND_RANGE_INFO = ("The member channels' pitch bend range in semitones: the expander codes its MPE pitch with it, and "
                   "tells the device (RPN 0). MPE's default is 48.")

MASTER_BEND_RANGE_INFO = ("The master channel's pitch bend range in semitones (channel 1: the whole zone's bend), told "
                          "to the device (RPN 0). MPE's default is 2.")

PER_VOICE_TARGET_INFO = ("A per-voice target: the expander sends it on each note's own channel. What it drives is the "
                         "synth's choice (its MPE settings, e.g. AMYX's \"MPE\" and \"MPE CC1\" pages); \"Off\" "
                         "drives nothing until the synth routes it.")


PER_VOICE_DEVICE_TARGET_INFO = ("A per-voice target: the expander sends it on each note's own member channel to the "
                                "device (pitch bend over the member bend range, channel pressure, CC74). What it "
                                "drives is the device's MPE setup.")


def per_note_label(chain, mod):
    """An instrument chain's per-note state for its options: "off", "4 voices", "4 voices, MPE input",
    "not running: <why>" """
    if not getattr(chain, "per_note", False):
        return "off"
    status = mod.per_note_status(chain) if hasattr(mod, "per_note_status") else ""
    if status.startswith("not running"):
        return status
    label = f"{chain.get_per_note_voices()} voices"
    if getattr(chain, "mpe_input", False):
        label += ", MPE input"
    return label


def cm_routing(chain_manager, chain):
    """The MPE input devices' routing to the chain (chain_manager.mpe_input_routing), None without"""
    routing = getattr(chain_manager, "mpe_input_routing", None)
    try:
        return routing(chain) if callable(routing) else None
    except Exception:
        return None


class ChainOptions(SelectorScreen):
    name = "chain_options"
    default_icon = "zynthian_logo.png"   # Tk's selector_info default

    def fill(self):
        chain = self.chain_manager.get_active_chain()
        if chain is None:
            self.set_entries([])
            return
        self.set_title(f"{chain.get_name()}/Chain Options")   # zynthian_gui_chain_options
        midi_procs = chain.get_processor_count("MIDI Tool")
        audio_procs = max(0, chain.get_processor_count("Audio Effect") - 1)
        processors = []
        if chain.is_modulation():
            # A modulation chain (docs/modulation.md "Modulation chains"): modulators side by side,
            # an optional MIDI channel; amount and hold are on its strip
            processors.append(entry("Add modulator", lambda e: self.add_processor("Modulator"), level=True,
                                    info="Add a modulator (LFO, envelope, Lua Source...) to this modulation chain.",
                                    icon="modulation.png"))
            chan = chain.midi_chan
            label = "none" if chan is None else "all" if chan == 0xffff else str(chan + 1)
            processors.append(entry(f"MIDI channel ({label})", lambda e: self.ui.set_midi_channel(), level=True,
                                    info="The MIDI channel the modulators get notes and CCs from (envelopes, "
                                         "MIDI-synced LFOs, Lua Sources), or none.",
                                    icon="midi_logo.png"))
        elif chain.is_midi():
            processors.append(entry("Add MIDI-FX processor", lambda e: self.add_processor("MIDI Tool"), level=True,
                                    info="Add a MIDI effects processor to the end of this chain.",
                                    icon="midi_processor.png"))
        is_synth = getattr(chain, "is_synth", None)
        if callable(is_synth) and is_synth() and chain.synth_slots and hasattr(self.chain_manager, "engine_takes_mpe"):
            code = chain.synth_slots[0][0].eng_code
            mpe = self.chain_manager.engine_takes_mpe(code)
            processors.append(entry(f"{'☒' if mpe else '☐'} MPE synth", lambda e: self.toggle_mpe(code, not mpe),
                                    info="This synth takes MPE (a channel per note): its MPE zone is set up, and "
                                         "the chain offers per-note modulation. Applies to the engine everywhere.",
                                    icon="midi_logo.png"))
            mod = getattr(getattr(self, "state_manager", None), "modulation", None)
            if mod is not None and hasattr(mod, "poly_supported") and mod.poly_supported():
                if mpe:
                    label = f"Per-note modulation ({per_note_label(chain, mod)})..."
                else:
                    label = "Per-note modulation (needs an MPE synth)..."
                processors.append(entry(label, lambda e: self.show_per_note(chain), level=True,
                                        icon="modulation.png", info=PER_NOTE_INFO))
        is_out = getattr(chain, "is_midi_out", None)
        if callable(is_out) and is_out():
            # a MIDI-out chain (docs/zynmod.md "External MPE devices"): per-note modulation for an MPE device
            mod = getattr(getattr(self, "state_manager", None), "modulation", None)
            if mod is not None and hasattr(mod, "poly_supported") and mod.poly_supported():
                processors.append(entry(f"Per-note modulation ({per_note_label(chain, mod)})...",
                                        lambda e: self.show_per_note(chain), level=True,
                                        icon="modulation.png", info=PER_NOTE_DEVICE_INFO))
        routing = cm_routing(self.chain_manager, chain)
        if routing is not None:
            # MPE input here (docs/modulation.md): the MPE keygrid to this chain only, as the top bar's button
            label = {"on": "this chain only", "shared": "shared", "off": "off"}[routing]
            processors.append(entry(f"MPE input \u2192 this chain ({label})", lambda e: self.mpe_input_here(chain),
                                    info="Route an MPE device (MPE keygrid, a device marked \"MPE device\") to "
                                         "this chain only: its notes play no other chain. Several: pick one. "
                                         "Already so: back to all chains, or off.",
                                    icon="midi_logo.png"))
        if chain.synth_takes_audio():
            # A synth with audio inputs (docs/architecture.md "Synths with audio inputs"): no input
            # until one is picked
            processors.append(entry(f"Audio input ({audio_inputs_label(chain)})...",
                                    lambda e: self.ui.show_screen("audio_in"), level=True,
                                    info="The audio inputs this chain's synth gets (its exciter, carrier or "
                                         "external input). None by default.",
                                    icon="audio_input.png"))
        if chain.is_audio():
            processors.append(entry("Add Audio-FX processor", lambda e: self.add_processor("Audio Effect"), level=True,
                                    info="Add an audio effects processor to the end of this chain.",
                                    icon="audio_processor.png"))
        takes_local = getattr(chain, "takes_local_modulators", None)
        if callable(takes_local) and takes_local():
            # Local modulators (docs/modulation.md "Local modulators"): the chain's own, mono, no strip
            processors.append(entry("Add modulator", lambda e: self.add_processor("Modulator"), level=True,
                                    info=LOCAL_MODULATOR_INFO, icon="modulation.png"))
        if midi_procs:
            processors.append(entry("Remove all MIDI-FX", lambda e: self.remove_all("MIDI Tool"),
                                    info="Remove all MIDI-FX processors from this chain.",
                                    icon="delete_midi_processors.png"))
        if audio_procs:
            processors.append(entry("Remove all Audio-FX", lambda e: self.remove_all("Audio Effect"),
                                    info="Remove all audio-FX processors from this chain.",
                                    icon="delete_audio_processors.png"))
        if chain.get_processor_count():
            processors.append(entry("Clean MIDI Learn", lambda e: self.clean_midi_learn(),
                                    info="Remove CC bindings from all parameters of all processors in this chain.",
                                    icon="delete_presets.png"))
            processors.append(entry("Restore MIDI Learn Defaults", lambda e: self.restore_midi_learn(),
                                    info="Clear all CC bindings in this chain and re-apply the default bindings of its engines.",
                                    icon="delete_presets.png"))
        if chain.is_modulation():
            processors.append(entry("Modulation...", lambda e: self.ui.show_modulation_matrix(chain.chain_id),
                                    level=True, icon="modulation.png",
                                    info="The modulation matrix of this chain: what its modulators modulate, "
                                         "depths, adding and removing bindings."))
        else:
            processors.append(entry("Modulated by...", lambda e: self.ui.show_modulation_matrix(chain.chain_id),
                                    level=True, icon="modulation.png",
                                    info="The modulation matrix of this chain: which sources modulate its "
                                         "controllers, depths, adding and removing bindings."))
        entries = ([separator("> PROCESSORS")] + processors) if processors else []
        entries.append(separator("> MANAGE"))
        if chain.chain_id:
            entries.append(entry("Move chain", lambda e: self.ui.start_move_chain(), icon="move_left_right.png",
                                 info="Reposition the chain in the mixer: arrows or ◀ ▶, SELECT or Done to finish."))
        if chain.zctrl_pages.pages:
            entries.append(entry("Chain controller pages...", lambda e: self.chain_controller_pages(chain), level=True,
                                 info="Rename, move, clear or delete the pages of the chain controllers.",
                                 icon="rename.png"))
        entries.append(entry("Rename chain", lambda e: self.rename(),
                             info="Change the name of the chain. Clear name to reset to default name.",
                             icon="rename.png"))
        entries.append(entry("Export chain as snapshot...", lambda e: self.export_chain(), icon="snapshot_chains.png",
                             info="Save this chain as a snapshot.\n\nThe saved snapshot may be loaded or imported "
                                  "into another snapshot."))
        if chain.chain_id:
            entries.append(entry("Remove chain", lambda e: self.remove_chain(),
                                 info="Remove this chain and all its processors.", icon="delete_chains.png"))
        self.set_entries(entries)

    def mpe_input_here(self, chain):
        # as the top bar's button: one MPE device routed here (already: its menu), several: the list
        self.ui.mpe_input.tap(chain)
        self.fill()

    def toggle_mpe(self, code, value):
        self.chain_manager.set_engine_mpe(code, value)
        self.fill()

    def show_per_note(self, chain, selected=0):
        """An instrument chain's per-note modulation (docs/zynmod.md "Per-note modulation"): on/off,
        voices, legato, MPE controller input; for a synth without the MPE flag the flag first"""
        cm = self.chain_manager
        mod = getattr(getattr(self, "state_manager", None), "modulation", None)
        if mod is None:
            return
        title = f"{chain.get_name()}: per-note modulation"
        if not chain.takes_per_note():
            code = chain.synth_slots[0][0].eng_code if chain.synth_slots and chain.synth_slots[0] else None
            opts = [("Needs an MPE synth", None, None, None)]
            if code is not None:
                opts.append(("☐ MPE synth: set the flag", lambda: (cm.set_engine_mpe(code, True),
                                                                  self.show_per_note(chain, 0)),
                             "Only if the synth takes MPE (a channel per note): the flag applies to the engine "
                             "everywhere.", None))
            self.ui.show_options(title, opts, 1)
            return

        def again(i, **kw):
            def run():
                cm.set_chain_per_note(chain.chain_id, **kw)
                self.show_per_note(chain, i)
            return run

        on = bool(chain.per_note)
        is_out = getattr(chain, "is_midi_out", None)
        device = bool(callable(is_out) and is_out())
        opts = [(f"{'☒' if on else '☐'} Per-note modulation", again(0, on=not on),
                 PER_NOTE_DEVICE_INFO if device else PER_NOTE_INFO, None)]
        opts.append(("Voices (member channels)" if device else "Voices", None, None, None))
        # the voices now (sounding, releasing, free; as the page opens)
        info = mod.expander_info(chain.chain_id) if on and hasattr(mod, "expander_info") else None
        if info and info.get("voice_state"):
            states = info["voice_state"]
            sounding = sum(1 for st in states if st in (1, 2))
            releasing = sum(1 for st in states if st == 3)
            opts.append((f"Now: {sounding} sounding, {releasing} releasing, {len(states) - sounding - releasing} free",
                         lambda: self.ui.show_info(VOICES_NOW_INFO), VOICES_NOW_INFO, None))
        cur = chain.per_note_voices
        if device:
            opts.append((f"{'☒' if cur is None else '☐'} All 15", again(len(opts), voices=None),
                         "A member channel per voice, all 15 (MPE's lower zone, channels 2..16).", None))
            counts = (1, 2, 3, 4, 6, 8, 12)
        else:
            poly = chain.synth_polyphony()
            opts.append((f"{'☒' if cur is None else '☐'} The synth's ({poly or 4})", again(len(opts), voices=None),
                         "As many as the synth's polyphony (4 when the synth doesn't tell): its voices and the "
                         "expander's stay together.", None))
            counts = (1, 2, 3, 4, 6, 8, 12, 15)
        for n in counts:
            opts.append((f"{'☒' if cur == n else '☐'} {n} voices", again(len(opts), voices=n),
                         "Fewer member channels for a device with fewer voices (channels 2..N+1)." if device else
                         "Set it to the synth's polyphony: its voices and the expander's stay together.", None))
        if device:
            opts.append(("Pitch bend range", None, None, None))
            bend = chain.per_note_bend_range
            for n in (2, 12, 24, 48, 96):
                opts.append((f"{'☒' if bend == n else '☐'} Members: {n} semitones",
                             again(len(opts), bend_range=n), BEND_RANGE_INFO, None))
            mbend = chain.per_note_master_bend_range
            for n in (2, 12, 24, 48):
                opts.append((f"{'☒' if mbend == n else '☐'} Master: {n} semitones",
                             again(len(opts), master_bend_range=n), MASTER_BEND_RANGE_INFO, None))
        opts.append(("Options", None, None, None))
        legato = bool(chain.per_note_legato)
        opts.append((f"{'☒' if legato else '☐'} Legato", again(len(opts), legato=not legato),
                     "Steals don't restart the modulators; a released voice returns to a stolen note still held.",
                     None))
        retrigger = bool(getattr(chain, "per_note_retrigger", False))
        opts.append(("Repeated key", None, None, None))
        opts.append((f"{'☐' if retrigger else '☒'} New voice", again(len(opts), retrigger=False),
                     "A key played again while it sounds (two notes of one pitch, e.g. two patterns or a "
                     "pattern's notes on one step) gets a voice of its own; the key's note-offs end its notes, "
                     "the oldest first.", None))
        opts.append((f"{'☒' if retrigger else '☐'} Retrigger", again(len(opts), retrigger=True),
                     "A key played again while it sounds restarts its voice: one key is one note, its first "
                     "note-off ends it (MIDI 1.0's reading; for stutter effects).", None))
        # notes MIDI tools make (an arpeggiator's): their own lanes' rest values, or their parent's lanes (the Q5
        # option; only ZM Arp's notes know their parent)
        follow = bool(getattr(chain, "per_note_follow_tool_notes", False))
        source = mod.tool_notes_source(chain) if hasattr(mod, "tool_notes_source") else None
        opts.append(("Notes from MIDI tools", None, None, None))
        opts.append((f"{'☐' if follow else '☒'} Rest values", again(len(opts), follow_tool_notes=False),
                     TOOL_NOTES_REST_INFO, None))
        if source == "lv2":
            # (selectable, so its explanation shows; a tap only tells it again)
            opts.append(("☐ Follow the original note's lanes: not with LV2 MIDI tools",
                         lambda: self.ui.show_info(TOOL_NOTES_LV2_INFO), TOOL_NOTES_LV2_INFO, None))
        else:
            opts.append((f"{'☒' if follow else '☐'} Follow the original note's lanes",
                         again(len(opts), follow_tool_notes=True), TOOL_NOTES_FOLLOW_INFO, None))
        # how long a released voice counts as sounding: the synth's note ends (a CLAP plugin that reports them), else
        # the release time (docs/zynmod.md "Note ends")
        slots = getattr(chain, "synth_slots", None)
        synth_eng = getattr(slots[0][0], "engine", None) if slots and slots[0] else None
        if getattr(synth_eng, "reports_note_ends", False):
            opts.append(("Voice ends", None, None, None))
            opts.append(("The synth's note ends (CLAP)", lambda: self.ui.show_info(NOTE_ENDS_INFO), NOTE_ENDS_INFO,
                         None))
        else:
            opts.append(("Release time", None, None, None))
            release = float(getattr(chain, "per_note_release", PER_NOTE_RELEASE))
            for t in PER_NOTE_RELEASES:
                label = f"{t:g} s" if t >= 1 else f"{int(round(t * 1000))} ms"
                opts.append((f"{'☒' if abs(release - t) < 1e-6 else '☐'} {label}", again(len(opts), release=t),
                             RELEASE_INFO, None))
        opts.append(("Input", None, None, None))
        mpe_in = bool(chain.mpe_input)
        opts.append((f"{'☒' if mpe_in else '☐'} MPE controller input", again(len(opts), mpe_input=not mpe_in),
                     "For an MPE controller: the chain takes all MIDI channels and reads them as MPE (channel 1 "
                     "the master, the others a note each). Off: the chain's own channel, as a keyboard or the "
                     "sequencer plays it.", None))
        if mpe_in:
            zone = getattr(chain, "mpe_input_zone", "lower")
            for z, label, info in (("lower", "Lower zone", "Channel 1 the master, 2-16 a note each (most MPE "
                                    "controllers)."),
                                   ("upper", "Upper zone", "Channel 16 the master, 1-15 a note each."),
                                   ("both", "Both zones", "Two zones: channel 1 the lower one's master, 16 the "
                                    "upper one's, 7 note channels each."),
                                   ("auto", "Auto", "As the controller's MPE configuration message says (plain "
                                    "until it sends one).")):
                opts.append((f"  {'☒' if zone == z else '☐'} {label}", again(len(opts), mpe_zone=z), info, None))
        reason = mod.poly_refusal(chain.chain_id)
        if reason:
            opts.append((f"Not running: {reason}", None, None, None))

        # the synth's per-voice targets, named after its MPE routing ("MPE pressure → Damping",
        # docs/modulation.md "The synth's MPE routing"), a MIDI-out chain's device's: the detail view binds them
        if hasattr(mod, "per_note_processor"):
            synth = mod.per_note_processor(chain)
        else:
            synth = chain.synth_slots[0][0] if chain.synth_slots and chain.synth_slots[0] else None
        targets = mod.mpe_targets_of(synth) if synth is not None and hasattr(mod, "mpe_targets_of") else []
        if targets:
            opts.append(("Per-voice targets", None, None, None))
            for z in targets:
                k = len(mod.get_bindings(z))
                opts.append((f"{z.name} ({k})" if k else z.name, lambda z=z: self._show_mpe_target(chain, z),
                             PER_VOICE_DEVICE_TARGET_INFO if device else PER_VOICE_TARGET_INFO, None))
        # clip lanes (docs/zynmod.md "Clip lanes"): the chain's Lanes modulators and their matching, or one to add
        if on:
            opts.append(("Clip lanes", None, None, None))
            lanes = mod.lanes_modulators(chain) if hasattr(mod, "lanes_modulators") else []
            for p in lanes:
                text, warn = mod.lanes_status(p)
                opts.append((f"{'⚠ ' if warn else ''}{p.name}: {text}",
                             lambda p=p: self.ui.chain_control(chain.chain_id, p), CLIP_LANES_INFO, None))
            if not lanes:
                def add_lanes():
                    cm.add_zm_modulator("Lanes", chain_id=chain.chain_id)
                    self.show_per_note(chain, selected)
                opts.append(("Add clip lanes", add_lanes, CLIP_LANES_INFO, None))
        self.ui.show_options(title, opts, selected)

    def _show_mpe_target(self, chain, z):
        cc = self.ui.chain_control_screen
        # (a MIDI-out chain's MPE device isn't a processor to show: the chain's current one behind the view)
        device = getattr(z.processor, "is_mpe_device", False)
        self.ui.chain_control(chain.chain_id, None if device else z.processor)
        cc.show_modulation(z)

    def chain_controller_pages(self, chain):
        """The page manager of the chain controllers (as from the controller options)"""
        from zynqt.screens.controller_options import show_zctrl_pages
        show_zctrl_pages(self.ui.chain_control_screen, chain)

    # Export (zynthian_gui_chain_options.export_chain): folder, name, then the state manager

    def export_chain(self):
        sm = self.state_manager
        chain = self.chain_manager.get_active_chain()
        if chain is None:
            return
        try:
            dirs = sorted(d for d in os.listdir(sm.snapshot_dir)
                          if not d.startswith(".") and os.path.isdir(os.path.join(sm.snapshot_dir, d)))
        except OSError:
            dirs = []
        if not dirs:
            self.ui.show_info("No snapshot folder to export to.")
            return
        self.ui.show_options("Select location for export", [
            (d, lambda d=d: self._name_export(chain, d), "Choose folder to store snapshot.", "folder.png")
            for d in dirs])

    def _name_export(self, chain, folder):
        def named(title):
            title = title.strip()
            if not title:
                return
            path = os.path.join(self.state_manager.snapshot_dir, folder, f"{title}.zss")
            if os.path.isfile(path):
                self.ui.confirm(f"File {folder}/{title}.zss already exists.\n\nOverwrite?",
                                lambda: self._do_export(chain, path))
            else:
                self._do_export(chain, path)
        self.ui.show_keyboard(named, chain.get_title(), "Snapshot name")

    def _do_export(self, chain, path):
        self.state_manager.export_chain(path, chain.chain_id)
        self.ui.show_info(f"Chain exported to {os.path.basename(os.path.dirname(path))}/{os.path.basename(path)}")

    def add_processor(self, proc_type):
        chain = self.chain_manager.get_active_chain()
        if proc_type == "Modulator":
            self.ui.modify_chain({"chain_id": chain.chain_id, "type": "Modulator", "midi_thru": False,
                                  "audio_thru": False, "slot": None})
            return
        slot = None
        if proc_type == "Audio Effect" and chain.zynmixer_proc:
            # Before the mixer processor (pre-fader)
            slot = chain.zynmixer_proc.get_chain_slot()
        self.ui.modify_chain({"chain_id": chain.chain_id, "type": proc_type,
                              "midi_thru": chain.midi_chan is not None,
                              "audio_thru": proc_type == "Audio Effect", "slot": slot})

    def remove_all(self, proc_type):
        chain = self.chain_manager.get_active_chain()

        def remove():
            sm = self.state_manager
            sm.start_busy("remove_all_procs", "Removing processors")
            try:
                for processor in chain.get_processors(proc_type):
                    if processor.eng_code not in ("MI", "MR"):
                        self.chain_manager.remove_processor(chain.chain_id, processor)
                zynautoconnect.request_audio_connect(True)
                zynautoconnect.request_midi_connect(True)
            finally:
                sm.end_busy("remove_all_procs")
            self.fill()

        kind = "MIDI" if proc_type == "MIDI Tool" else "audio"
        self.ui.confirm(f"Do you really want to remove all {kind} effects from this chain?", remove)

    def clean_midi_learn(self):
        chain = self.chain_manager.get_active_chain()
        self.ui.confirm(f"Clean MIDI learn for all controls of all processors in chain {chain.get_name()}?",
                        lambda: self.chain_manager.clean_midi_binding(chain.chain_id))

    def restore_midi_learn(self):
        chain = self.chain_manager.get_active_chain()
        self.ui.confirm(f"Do you want to restore MIDI CC bindings to defaults for ALL controls in ALL processors "
                        f"within chain: {chain.get_name()}?",
                        lambda: self.chain_manager.restore_default_midi_binding(chain.chain_id))

    def rename(self):
        chain = self.chain_manager.get_active_chain()

        def do_rename(title):
            self.chain_manager.set_chain_title(chain.chain_id, title)
            self.fill()

        self.ui.show_keyboard(do_rename, chain.title or "", "Chain name")

    def remove_chain(self):
        chain = self.chain_manager.get_active_chain()

        def remove():
            self.chain_manager.remove_chain(chain.chain_id)
            self.ui.show_screen_reset("mixer")

        self.ui.confirm("Do you really want to remove this chain?", remove)
