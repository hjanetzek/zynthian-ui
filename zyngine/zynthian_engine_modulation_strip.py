# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_modulation_strip)
#
# The modulation strip ("MM") of a modulation chain (docs/modulation.md "Modulation chains"):
# a chain whose strip is an MM processor is a modulation chain, as a chain whose strip is an MR
# processor is a mixbus. The strip has two controllers and no JACK ports:
# - amount (0..1, default 1): scales the depth of every binding whose source belongs to a
#   processor of the chain;
# - hold (the strip's mute): the chain's bindings are suspended, their targets back to the base.
# The voice mode (docs/zynmod.md "MPE expander"), offered while the modulation renderer can run MPE
# expanders:
# - voice mode: mono (default) or poly;
# - chain: in poly mode, the instrument chain (its synth with the MPE flag) the chain is attached to:
#   the chain becomes an MPE expander in its MIDI path, its ZM modulators (LFO, Random, MIDI note) run
#   per voice; LV2 modulators stay mono (shared by the voices);
# - voices: 1..15, the synth's polyphony; legato: steals and returns legato.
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

from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_signal_manager import zynsigman

# The engine code of the modulation strip (as MI / MR for the mixer strips)
MODULATION_STRIP = "MM"
# The type of the processors in a modulation chain's mod_slots (the strip's too)
MODULATOR_TYPE = "Modulator"


class zynthian_engine_modulation_strip(zynthian_engine):
    """One engine for all modulation strips (as one mixer engine for all MI strips). Its
    processors' controllers live in the processor (ZS3s, snapshots, MIDI learn as any
    processor's); their effective values are kept on the processor (strip_amount, strip_hold) for
    the modulation manager, which is told about each change (strip_changed)."""

    STRIP_SCREEN = ["Modulation strip", ["amount", "hold"]]
    VOICES_SCREEN = ["Voices", ["voice_mode", "poly_chain", "voices", "legato"]]
    NO_CHAINS = "(no MPE synth)"

    @property
    def _ctrl_screens(self):
        """The strip's page; the voices' page while the renderer can run MPE expanders (poly mode isn't
        offered without: no libzynmod, no JACK, an older library)"""
        if self.poly_supported():
            return [self.STRIP_SCREEN, self.VOICES_SCREEN]
        return [self.STRIP_SCREEN]

    def poly_supported(self):
        modulation = getattr(self.state_manager, "modulation", None)
        try:
            return bool(modulation is not None and modulation.poly_supported())
        except Exception:
            return False

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.type = MODULATOR_TYPE
        self.name = "Modulation Strip"
        self.nickname = MODULATION_STRIP
        self.jackname = ""
        self.options['midi_chan'] = False
        self.options['replace'] = False

    def start(self):
        pass

    def stop(self):
        pass

    # Processors

    def add_processor(self, processor):
        self.processors.append(processor)
        processor.jackname = ""      # no JACK client: nothing to route
        processor.name = "Modulation"
        processor.strip_amount = 1.0
        processor.strip_hold = False
        processor.strip_poly = False
        processor.strip_voices = 4
        processor.strip_legato = False
        processor.poly_chain_id = None
        processor.poly_chain_choices = [None]
        processor.refresh_controllers()
        for zctrl in processor.controllers_dict.values():
            zctrl.reset_value()

    def remove_processor(self, processor):
        try:
            self.processors.remove(processor)
        except ValueError:
            pass
        processor.jackname = None

    def get_name(self, processor=None):
        return "Modulation"

    def get_path(self, processor=None):
        return "Modulation"

    # Banks and presets: none

    def get_bank_list(self, processor=None):
        return [("", None, "", None)]

    def set_bank(self, processor, bank):
        return True

    def get_preset_list(self, bank, processor=None):
        return [("", None, "", None)]

    def set_preset(self, processor, preset, preload=False):
        return True

    def cmp_presets(self, preset1, preset2):
        return True

    # Controllers

    # The strip's own state beyond its controllers: the attached chain's id (its list's index isn't
    # stored: chains come and go)

    def get_processor_state(self, processor):
        if getattr(processor, "poly_chain_id", None) is None:
            return None
        return {"poly_chain": processor.poly_chain_id}

    def set_processor_state(self, processor, state):
        if isinstance(state, dict):
            self.set_poly_chain(processor, state.get("poly_chain"))

    def get_controllers_dict(self, processor):
        if not processor.controllers_dict:
            processor.controllers_dict = {
                "amount": zynthian_controller(self, "amount", {
                    "name": "amount",
                    "is_integer": False,
                    "value_min": 0.0,
                    "value_max": 1.0,
                    "value_default": 1.0,
                    "value": 1.0,
                    "processor": processor
                }),
                "hold": zynthian_controller(self, "hold", {
                    "name": "hold",
                    "is_toggle": True,
                    "value_max": 1,
                    "value_default": 0,
                    "value": 0,
                    "labels": ["off", "on"],
                    "processor": processor
                }),
                "voice_mode": zynthian_controller(self, "voice_mode", {
                    "name": "voice mode",
                    "labels": ["mono", "poly"],
                    "ticks": [0, 1],
                    "value_default": 0,
                    "value": 0,
                    "processor": processor
                }),
                "poly_chain": zynthian_controller(self, "poly_chain", {
                    "name": "chain",
                    "labels": ["none", self.NO_CHAINS],
                    "ticks": [0, 1],
                    "value_default": 0,
                    "value": 0,
                    "not_automatic": True,
                    "processor": processor
                }),
                "voices": zynthian_controller(self, "voices", {
                    "name": "voices",
                    "value_min": 1,
                    "value_max": 15,
                    "is_integer": True,
                    "value_default": 4,
                    "value": 4,
                    "processor": processor
                }),
                "legato": zynthian_controller(self, "legato", {
                    "name": "legato",
                    "is_toggle": True,
                    "value_max": 1,
                    "value_default": 0,
                    "value": 0,
                    "labels": ["off", "on"],
                    "processor": processor
                }),
            }
            self.refresh_chains(processor)
        return processor.controllers_dict

    # The chains an expander can be attached to (instrument chains whose synth takes MPE)

    def refresh_chains(self, processor):
        """The chain list: none, the MPE chains, the processor's chain when it isn't one (any more)"""
        zctrl = processor.controllers_dict.get("poly_chain")
        if zctrl is None:
            return
        modulation = getattr(self.state_manager, "modulation", None)
        try:
            chains = modulation.mpe_chains() if modulation is not None else []
        except Exception:
            chains = []
        chains = [(cid, title) for cid, title in chains if cid != getattr(processor, "chain_id", None)]
        cid = getattr(processor, "poly_chain_id", None)
        if cid is not None and all(c != cid for c, _ in chains):
            chains.append((cid, f"Chain {cid} (no MPE)"))
        choices = [None] + [c for c, _ in chains]
        labels = ["none"] + [t for _, t in chains]
        if len(labels) < 2:
            # (a list of one label would be a trigger)
            choices.append(None)
            labels.append(self.NO_CHAINS)
        processor.poly_chain_choices = choices
        index = choices.index(cid) if cid in choices else 0
        zctrl.set_options({"labels": labels, "ticks": list(range(len(labels))), "value_min": 0,
                           "value_max": len(labels) - 1, "value": index, "is_trigger": False,
                           "is_toggle": False})
        zctrl._configure()

    def set_poly_chain(self, processor, chain_id):
        """Attach the strip's chain (in poly mode) to an instrument chain (its id, None: none)"""
        processor.poly_chain_id = chain_id
        self.refresh_chains(processor)
        self._poly_changed(processor)

    def _poly_changed(self, processor):
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None and hasattr(modulation, "poly_changed"):
            try:
                modulation.poly_changed(processor)
            except Exception as e:
                logging.warning(f"Modulation strip {processor.id}: {e}")

    # The amount can be modulated itself (a Python source: its effective value scales the chain);
    # hold can't (a toggle that suspends bindings)
    supports_modulation = True

    def zctrl_supports_modulation(self, zctrl):
        return zctrl.symbol == "amount"

    def send_controller_value(self, zctrl):
        processor = zctrl.processor
        if processor is None:
            return
        if zctrl.symbol == "amount":
            try:
                amount = float(zctrl.get_send_value())
            except (TypeError, ValueError):
                amount = 1.0
            processor.strip_amount = max(0.0, min(1.0, amount))
            value = processor.strip_amount
        elif zctrl.symbol == "hold":
            processor.strip_hold = bool(zctrl.value)
            value = int(processor.strip_hold)
        elif zctrl.symbol in ("voice_mode", "poly_chain", "voices", "legato"):
            if zctrl.symbol == "voice_mode":
                processor.strip_poly = int(zctrl.value or 0) == 1
            elif zctrl.symbol == "poly_chain":
                choices = getattr(processor, "poly_chain_choices", [None])
                i = int(zctrl.value or 0)
                processor.poly_chain_id = choices[i] if 0 <= i < len(choices) else None
            elif zctrl.symbol == "voices":
                processor.strip_voices = max(1, min(15, int(zctrl.value or 4)))
            else:
                processor.strip_legato = bool(zctrl.value)
            self._poly_changed(processor)
            return
        else:
            return
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None:
            try:
                modulation.strip_changed(processor)
            except Exception as e:
                logging.warning(f"Modulation strip {processor.id}: {e}")
        zynsigman.send(zynsigman.S_MIXER, zynsigman.SS_MODULATION_STRIP_VALUE,
                       chain_id=processor.chain_id, symbol=zctrl.symbol, value=value)


def strip_scale(processor):
    """The factor a modulation strip applies to its chain's bindings: its amount, None while it
    holds (the bindings suspended). 1.0 for no strip."""
    if processor is None:
        return 1.0
    if getattr(processor, "strip_hold", False):
        return None
    try:
        return float(getattr(processor, "strip_amount", 1.0))
    except (TypeError, ValueError):
        return 1.0
