# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_zm_arp)
#
# ZM Arp, the native arpeggiator (docs/zynmod.md "ZM Arp"): a MIDI tool processor run by zynmod's arpeggiator
# client (zynlibs/zynmod zynmod_arp_*: its own JACK client "zynmod_arp", before the router's return stages and the
# expanders). It knows where each note comes from: every note it plays has a new id whose parent is the held note it
# plays, so the notes downstream can follow their parent's clip lanes (the chain option "Notes from MIDI tools:
# follow the original note's lanes").
#
# Where it goes: a MIDI tool slot, best the first one of
#   - a MIDI-only chain feeding other chains (the router's chain return reads the arp's ring: the notes reach the
#     destination with their ids and parents, through the destination's zmop), or
#   - an instrument chain with per-note modulation (the expander reads the arp's ring in front of it).
# As the first MIDI tool it reads its chain's zmop ring (the input notes' ids); after another tool it reads its
# JACK input (no ids: no parents).
#
# One engine instance per processor (its own JACK ports: "zynmod_arp:arp<slot>_in/_out").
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

ARP_ENG_CODE = "ZA"
ARP_TITLE = "ZM Arp"
ARP_DESCR = ("Arpeggiator (native): plays the held notes one after another, synced to the tempo: up, down, up-down, "
             "random or as played, over 1-4 octaves, with gate and latch. Each note keeps its link to the held note "
             "it plays, so per-note modulation and clip lanes can follow it.")
MODE_LABELS = ["up", "down", "up-down", "random", "as played"]
# The rate: steps per beat
RATE_LABELS = ["1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"]
RATE_STEPS = [1.0, 2.0, 3.0, 4.0, 6.0, 8.0]
DEFAULT_RATE = 3        # 1/16

_CTRLS = {
    "mode": {"name": "mode", "labels": MODE_LABELS, "ticks": list(range(len(MODE_LABELS))), "value_default": 0},
    "rate": {"name": "rate", "labels": RATE_LABELS, "ticks": list(range(len(RATE_LABELS))),
             "value_default": DEFAULT_RATE},
    "octaves": {"name": "octaves", "value_min": 1, "value_max": 4, "value_default": 1, "is_integer": True},
    "gate": {"name": "gate", "value_min": 5, "value_max": 100, "value_default": 50, "is_integer": True},
    "latch": {"name": "latch", "labels": ["off", "on"], "ticks": [0, 1], "value_default": 0, "is_toggle": True},
}


def arp_engine_entry():
    """Its engine list entry (zynthian_chain_manager.get_engine_info): a MIDI tool, built in"""
    return {
        "ID": "zmarp",
        "NAME": ARP_TITLE,
        "TITLE": ARP_TITLE,
        "TYPE": "MIDI Tool",
        "CAT": "Arpeggiator",
        "ENABLED": True,
        "INDEX": 0,
        "URL": "",
        "UI": "",
        "DESCR": ARP_DESCR,
        "QUALITY": 5,
        "COMPLEX": 1,
        "EDIT": 0,
        "BUILTIN": True,
    }


def is_zm_arp(processor):
    return getattr(processor, "eng_code", None) == ARP_ENG_CODE


class zynthian_engine_zm_arp(zynthian_engine):
    """One ZM Arp (zynmod.Arp): its controllers set its parameters"""

    supports_modulation = True

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.type = "MIDI Tool"
        self.name = ARP_TITLE
        self.nickname = ARP_ENG_CODE
        self.options['midi_chan'] = False
        self.options['replace'] = False
        self.arp = None
        self.jackname = ""
        self._ctrl_screens = [["Arpeggiator", ["mode", "rate", "octaves", "gate"]], ["Arpeggiator options", ["latch"]]]

    def start(self):
        if self.arp is not None:
            return
        try:
            from zynlibs.zynmod import zynmod
            self.arp = zynmod.Arp()
            self.jackname = self.arp.jackname
        except Exception as e:
            logging.error(f"Can't start ZM Arp => {e}")
            self.arp = None
            self.jackname = ""

    def stop(self):
        if self.arp is not None:
            self.arp.close()
        self.arp = None
        self.jackname = ""

    def get_jackname(self):
        return self.jackname

    def add_processor(self, processor):
        self.start()
        self.processors.append(processor)
        processor.jackname = self.jackname
        processor.refresh_controllers()
        for zctrl in processor.controllers_dict.values():
            self.send_controller_value(zctrl)

    def remove_processor(self, processor):
        try:
            self.processors.remove(processor)
        except ValueError:
            pass
        if not self.processors:
            self.stop()
        processor.jackname = None

    def get_name(self, processor=None):
        return ARP_TITLE

    def get_path(self, processor=None):
        return ARP_TITLE

    # The rings: its input (its chain's zmop ring as the chain's first MIDI tool), its output's reader (the router's
    # chain return, an expander: zynautoconnect.update_zm_arps)

    def set_input_ring(self, ring):
        if self.arp is not None:
            self.arp.set_input_ring(ring)

    def output_ring(self):
        return self.arp.ring() if self.arp is not None else None

    def info(self):
        return self.arp.info() if self.arp is not None else None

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
        if processor.controllers_dict:
            return processor.controllers_dict
        for symbol, spec in _CTRLS.items():
            options = dict(spec, processor=processor)
            options["value"] = options["value_default"]
            processor.controllers_dict[symbol] = zynthian_controller(self, symbol, options)
        return processor.controllers_dict

    def send_controller_value(self, zctrl):
        if self.arp is None:
            return
        symbol, value = zctrl.symbol, zctrl.get_send_value()
        try:
            if symbol == "rate":
                self.arp.set_param("rate", RATE_STEPS[max(0, min(len(RATE_STEPS) - 1, int(value)))])
            elif symbol == "gate":
                self.arp.set_param("gate", max(5.0, min(100.0, float(value))) / 100.0)
            elif symbol in ("mode", "octaves", "latch"):
                self.arp.set_param(symbol, int(value))
        except Exception as e:
            logging.warning(f"ZM Arp: can't set {symbol} => {e}")
