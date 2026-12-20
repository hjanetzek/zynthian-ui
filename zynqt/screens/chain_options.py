"""Chain options (zynthian_gui_chain_options): add or remove effects, clean MIDI learn, the chain
controllers' pages, rename or remove the chain"""

import os

import zynautoconnect
from zynqt.screens.base import SelectorScreen, entry, separator
from zyngui.zynthian_audio_out_data import audio_inputs_label


POLY_INFO = ("Poly: this modulation chain becomes an MPE expander in the attached chain's MIDI path. Every note "
             "gets a voice (an MPE channel); the chain's ZM modulators (LFO, Random, MIDI note) run per voice and "
             "modulate the synth's MPE pitch, pressure and timbre per voice. LV2 modulators stay mono (shared by the "
             "voices).")


LOCAL_MODULATOR_INFO = ("Add a modulator (LFO, envelope, Lua Source...) to this chain: it gets the chain's notes, "
                        "and has no modulation strip (amount 1, never held). For a modulator shared by several "
                        "chains, move it to a modulation chain (its processor options).")


def poly_label(chain, mod):
    """A modulation chain's voice mode for its options: "mono", "poly: <chain>, N"""
    mm = getattr(chain, "modulation_proc", None)
    if mm is None or not getattr(mm, "strip_poly", False):
        return "mono"
    target = None
    try:
        target = mod.state_manager.chain_manager.get_chain(mm.poly_chain_id)
    except Exception:
        pass
    name = target.get_name() if target is not None else "no chain"
    return f"poly: {name}, {getattr(mm, 'strip_voices', 4)}"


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
            mod = getattr(getattr(self, "state_manager", None), "modulation", None)
            if mod is not None and hasattr(mod, "poly_supported") and mod.poly_supported():
                processors.append(entry(f"Voices ({poly_label(chain, mod)})...", lambda e: self.show_voices(chain),
                                        level=True, icon="modulation.png", info=POLY_INFO))
        elif chain.is_midi():
            processors.append(entry("Add MIDI-FX processor", lambda e: self.add_processor("MIDI Tool"), level=True,
                                    info="Add a MIDI effects processor to the end of this chain.",
                                    icon="midi_processor.png"))
        is_synth = getattr(chain, "is_synth", None)
        if callable(is_synth) and is_synth() and chain.synth_slots and hasattr(self.chain_manager, "engine_takes_mpe"):
            code = chain.synth_slots[0][0].eng_code
            mpe = self.chain_manager.engine_takes_mpe(code)
            processors.append(entry(f"{'☒' if mpe else '☐'} MPE synth", lambda e: self.toggle_mpe(code, not mpe),
                                    info="This synth takes MPE (a channel per note): its MPE zone is set up, and a "
                                         "modulation chain in poly mode can be attached to it. Applies to the engine "
                                         "everywhere.",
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

    def toggle_mpe(self, code, value):
        self.chain_manager.set_engine_mpe(code, value)
        self.fill()

    def show_voices(self, chain):
        """A modulation chain's voice mode (docs/zynmod.md "MPE expander"): mono, or poly attached to an
        instrument chain whose synth takes MPE; the voice count; legato"""
        mm = chain.modulation_proc
        mod = getattr(getattr(self, "state_manager", None), "modulation", None)
        if mm is None or mod is None:
            return
        ctrls = mm.controllers_dict
        mm.engine.refresh_chains(mm)

        def set_mono():
            ctrls["voice_mode"].set_value(0, True)

        def set_poly(cid):
            mm.engine.set_poly_chain(mm, cid)
            ctrls["voice_mode"].set_value(1, True)

        poly = bool(getattr(mm, "strip_poly", False))
        cur = getattr(mm, "poly_chain_id", None)
        opts = [(f"{'☐' if poly else '☒'} Mono", lambda: set_mono(), "One voice: the modulators' values are "
                 "the same for every note.", None),
                ("Poly: attach to", None, None, None)]
        chains = mod.mpe_chains()
        for cid, title in chains:
            if cid == chain.chain_id:
                continue
            opts.append((f"{'☒' if poly and cur == cid else '☐'} {title}", lambda cid=cid: set_poly(cid), POLY_INFO,
                         None))
        if not chains:
            opts.append(("(no chain with an MPE synth)", None, "Set an engine's MPE flag in its chain options "
                         "(\"MPE synth\").", None))
        opts.append(("Voices", None, None, None))
        voices = ctrls["voices"]
        for n in (1, 2, 4, 6, 8, 15):
            opts.append((f"{'☒' if int(voices.value) == n else '☐'} {n} voices", lambda n=n: voices.set_value(n, True),
                         "As many as the synth's polyphony: its voices and the expander's stay together.", None))
        legato = ctrls["legato"]
        opts.append((f"{'☒' if legato.value else '☐'} Legato", lambda: legato.set_value(0 if legato.value else 1, True),
                     "Steals don't restart the modulators; a released voice returns to a stolen note still held.",
                     None))
        reason = mod.poly_refusal(chain.chain_id)
        if reason:
            opts.append((f"Not running: {reason}", None, None, None))
        self.ui.show_options(f"{chain.get_name()}: voices", opts, 0)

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
