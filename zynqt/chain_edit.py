"""Adding chains and processors: the stages of zynthian_gui.modify_chain, without its screens.

The status dict collects what the screens ask for (type, engine, MIDI channel, ...) as in the Tk
UI; next_step() returns what is still missing ("engine", "midi_chan") or creates the chain or
processor once everything is known, and returns the processor to show (None for none).
"""

import logging

import zynautoconnect
from zyngui import zynthian_gui_config
from zyngui import zynthian_modulator_replace as mrep

ZMOP_MOD_INDEX = 16   # Dedicated zmop for MOD-UI (zynthian_gui)


class ChainEdit:

    def __init__(self, state_manager):
        self.state_manager = state_manager
        self.chain_manager = state_manager.chain_manager
        self.status = {}
        # a modulator's replace waiting for the answer to its question: (chain_id, old, new, plan)
        self.pending = None

    def start(self, status):
        self.status = dict(status)
        self.pending = None

    def next_step(self):
        """Returns ("engine", None) or ("midi_chan", None) if the screens must ask for more,
        ("done", (chain_id, processor)) when done, ("failed", message) on failure"""
        s = self.status
        if "engine" not in s:
            return ("engine", None) if "type" in s else ("failed", "No chain type")
        if "chain_id" in s:
            return self._modify_chain()
        if "midi_chan" not in s:
            # (Admin "Auto MIDI channel": the lowest free one; the screen asks when none is free)
            chan = self.chain_manager.get_auto_midi_chan() if zynthian_gui_config.auto_midi_chan else None
            if chan is None:
                return ("midi_chan", None)
            s["midi_chan"] = chan
        return self._add_chain()

    def _add_chain(self):
        s = self.status
        if s.get("modulation"):
            return self._add_modulation_chain()
        cm = self.chain_manager
        self.state_manager.start_busy("modify_chain", "Creating new chain")
        try:
            zmop_index = ZMOP_MOD_INDEX if s["engine"] == "MD" else None
            chain_id = cm.add_chain(None, s["midi_chan"], s.get("midi_thru", False),
                                    s.get("audio_thru", False), zmop_index,
                                    chain_pos=s.get("pos"), fast_refresh=True)
            if chain_id is None:
                return ("failed", "Failed to create chain")
            chain = cm.get_chain(chain_id)
            # "None" in the engine list: an empty chain
            cm.engine_error = ""
            processor = cm.add_processor(chain_id, s["engine"]) if s["engine"] != "None" else None
            if processor is None and s["engine"] != "None":
                cm.remove_chain(chain_id)       # (not an empty chain left behind)
                return ("failed", f"Can't add {s['engine']}: {cm.engine_error or 'the engine did not start'}")
            if processor is not None and not getattr(processor.engine, "auto_audio_input", True):
                chain.audio_in = []     # (the engine's: no physical inputs until the user picks one)
            if chain.synth_slots or s.get("audio_thru", False):
                if s.get("mixbus", False):
                    am_proc = cm.add_processor(chain_id, "MR")
                    cm.set_chain_title(chain_id, am_proc.name)
                else:
                    cm.add_processor(chain_id, "MI")
            cm.rebuild_optimisation_cache()
            zynautoconnect.request_audio_connect(True)
            zynautoconnect.request_midi_connect(True)
            if processor and processor.type == "MIDI Synth":
                chain.init_MPE()
            cm.set_active_chain_by_id(chain_id)
            return ("done", (chain_id, processor))
        except Exception as e:
            logging.exception(f"creating chain {s}: {e}")
            return ("failed", f"Failed to create chain: {e}")
        finally:
            self.state_manager.end_busy("modify_chain")

    def _add_modulation_chain(self):
        """A new modulation chain (docs/modulation.md "Modulation chains") with the modulator
        chosen: its strip (MM), no audio, a MIDI channel only if the status has one"""
        s = self.status
        cm = self.chain_manager
        self.state_manager.start_busy("modify_chain", "Creating modulation chain")
        try:
            chain_id = cm.add_modulation_chain(s.get("midi_chan"), chain_pos=s.get("pos"))
            if chain_id is None:
                return ("failed", "Failed to create the modulation chain")
            processor = cm.add_processor(chain_id, s["engine"])
            if processor is None:
                cm.remove_chain(chain_id)
                return ("failed", "Failed to create the modulator")
            zynautoconnect.request_midi_connect(True)
            cm.set_active_chain_by_id(chain_id)
            return ("done", (chain_id, processor))
        except Exception as e:
            logging.exception(f"creating modulation chain {s}: {e}")
            return ("failed", f"Failed to create the modulation chain: {e}")
        finally:
            self.state_manager.end_busy("modify_chain")

    def _modify_chain(self):
        s = self.status
        cm = self.chain_manager
        chain_id = s["chain_id"]
        chain = cm.get_chain(chain_id)
        if chain is None:
            return ("failed", f"No chain {chain_id}")
        cm.engine_error = ""
        old_processor = s.get("processor")
        if s["engine"] == "None":
            return ("done", (chain_id, None))
        self.state_manager.start_busy("modify_chain",
                                      "Replacing processor" if old_processor else "Adding processor")
        # a modulator into an instrument chain: a local modulator (docs/modulation.md "Local
        # modulators"); in a modulation chain every processor is one anyway
        as_modulator = s.get("type") == "Modulator"
        try:
            if old_processor:
                processor = cm.add_processor(chain_id, s["engine"], chain.get_slot(old_processor),
                                             as_modulator=as_modulator)
                modulation = getattr(self.state_manager, "modulation", None)
                if processor and modulation is not None and mrep.is_modulator(old_processor):
                    # its bindings move to the new modulator (docs/modulation.md "Replacing a
                    # modulator"); what can't move cleanly asks first
                    plan = mrep.plan_replace(modulation, old_processor, processor)
                    self.pending = (chain_id, old_processor, processor, plan)
                    if not plan.clean:
                        return ("confirm", plan.summary())
                    return self.finish_replace()
                if processor:
                    cm.remove_processor(chain_id, old_processor)
                    chain.rebuild_graph()
            else:
                processor = cm.add_processor(chain_id, s["engine"], s.get("slot"), as_modulator=as_modulator)
            if not processor:
                return ("failed", f"Failed to create processor: {cm.engine_error or 'the engine did not start'}")
            zynautoconnect.autoconnect()
            if processor.type == "MIDI Synth":
                chain.init_MPE()
            return ("done", (chain_id, processor))
        finally:
            self.state_manager.end_busy("modify_chain")

    def finish_replace(self):
        """The pending modulator replace: the bindings moved (the plan's drops dropped), the old
        modulator removed. ("done", (chain_id, the new processor))"""
        if self.pending is None:
            return ("failed", "Nothing to replace")
        chain_id, old, new, plan = self.pending
        self.pending = None
        cm = self.chain_manager
        self.state_manager.start_busy("modify_chain", "Replacing processor")
        try:
            mrep.apply_replace(self.state_manager.modulation, plan, getattr(self.state_manager, "zs3", None))
            cm.remove_processor(chain_id, old)
            chain = cm.get_chain(chain_id)
            if chain is not None:
                chain.rebuild_graph()
            zynautoconnect.autoconnect()
            notice = plan.notice()
            if notice:
                self.status["notice"] = notice
            return ("done", (chain_id, new))
        finally:
            self.state_manager.end_busy("modify_chain")

    def cancel_replace(self):
        """The pending modulator replace cancelled: the new modulator goes again, the old one stays
        with its bindings. ("cancelled", (chain_id, the old processor))"""
        if self.pending is None:
            return ("failed", "Nothing to cancel")
        chain_id, old, new, _ = self.pending
        self.pending = None
        cm = self.chain_manager
        self.state_manager.start_busy("modify_chain", "Removing processor")
        try:
            cm.remove_processor(chain_id, new)
            chain = cm.get_chain(chain_id)
            if chain is not None:
                chain.rebuild_graph()
            zynautoconnect.autoconnect()
            return ("cancelled", (chain_id, old))
        finally:
            self.state_manager.end_busy("modify_chain")
