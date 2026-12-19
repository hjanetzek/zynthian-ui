"""Chain options (zynthian_gui_chain_options): add or remove effects, clean MIDI learn, the chain
controllers' pages, rename or remove the chain"""

import os

import zynautoconnect
from zynqt.screens.base import SelectorScreen, entry, separator
from zyngui.zynthian_audio_out_data import audio_inputs_label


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
