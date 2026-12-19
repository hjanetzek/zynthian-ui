# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_modulation_strip)
#
# The modulation strip ("MM") of a modulation chain (docs/modulation.md "Modulation chains"):
# a chain whose strip is an MM processor is a modulation chain, as a chain whose strip is an MR
# processor is a mixbus. The strip has two controllers and no JACK ports:
# - amount (0..1, default 1): scales the depth of every binding whose source belongs to a
#   processor of the chain;
# - hold (the strip's mute): the chain's bindings are suspended, their targets back to the base.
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

    _ctrl_screens = [
        ["Modulation strip", ["amount", "hold"]]
    ]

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
                })
            }
        return processor.controllers_dict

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
