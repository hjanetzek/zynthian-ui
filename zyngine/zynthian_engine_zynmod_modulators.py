# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_zynmod_modulators)
#
# The ZM engine: built-in modulators (docs/modulation.md "ZM modulators"), processors of
# modulation chains or local modulators of instrument chains. Each processor is one modulator, its parameters zctrls (control
# pages, MIDI learn, snapshots and ZS3s as any processor's; modulatable themselves), its
# outputs modulation sources it owns, "zm:<proc id>:<output>":
#
#   ZM/LFO     LFO: shape, rate (Hz or a tempo division), polarity, phase, retrigger    out
#   ZM/Random  Random / S&H: rate, smoothing, polarity, a stored seed, retrigger        out
#   ZM/CC      MIDI CC: CC number, channel, input (any, the chain, a device), smoothing  out
#   ZM/Note    MIDI note: the chain's channel, last-note priority, legato               gate, velocity,
#              (per voice with per-note modulation)                                     pitch, aftertouch,
#                                                                                       keytrack, release_vel,
#                                                                                       age, random
#   ZM/Envelope  AHDSR envelope gated by the chain's notes: times, curves, velocity,    out
#              key tracking, retrigger mode, AD one-shot / AR modes
#   ZM/Slew    Slew / lag: an input any source drives (a binding), rise and fall times, out
#              linear or exponential (per voice when its input is per voice)
#   ZM/Lanes   Clip lanes: the step sequencer's per-note curves of the chain's notes     lane1..lane4
#              (per voice with per-note modulation; the renderer only: zynlibs/zynlanes.h)
#
# The maths and the per-voice state are zynmod_modulators'. While the native renderer runs
# (zynmod, docs/zynmod.md "M2b") it computes them per sample: MIDI at its frames (the
# chain's zmop, the CC's devices), synced to the JACK transport; their outputs drive
# CV inputs, jalv rings and other ZM modulators' controllers in the renderer, and other
# controllers through the tick with the renderer's monitor value. The Python model then stays the
# configuration (send_controller_value passes each controller on) and the fallback: without the
# renderer the values are Python's (M2), the tick reads the sources (LFO and Random computed for
# the tick's time), the MIDI thread feeds the CC and note inputs.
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
import random
from time import monotonic

from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_modulation import ModulationSource
from zyngine import zynmod_modulators as zm

__all__ = ["zynthian_engine_zynmod_modulators", "ZMSource", "ZM_ENGINE", "ZM_KINDS", "ZM_SOURCE_PREFIX",
           "zm_eng_code", "is_zm_eng_code", "zm_source_id"]

# The engine code (engine keys "ZM/<kind>", one engine instance per kind)
ZM_ENGINE = "ZM"
ZM_SOURCE_PREFIX = "zm:"

# kind => title, modulator category (engine_categories["Modulator"]), description
ZM_KINDS = {
    "LFO": ("LFO", "LFO", "Low frequency oscillator: sine, triangle, saw, ramp, square, random; a rate in Hz "
            "or synced to the tempo; unipolar or bipolar; phase; retrigger on notes."),
    "Random": ("Random", "Random", "Random values, sample and hold: a rate in Hz or synced to the tempo, "
               "smoothing, a seed (the same seed, the same sequence)."),
    "CC": ("MIDI CC", "MIDI", "A MIDI CC as a modulation source: CC number, channel, input (any device, "
           "the chain's MIDI, a device), smoothing."),
    "Note": ("MIDI Note", "MIDI", "MIDI notes of the chain's channel as modulation sources: gate, velocity, "
             "pitch, aftertouch, key tracking, release velocity, note age, a random value per note, the "
             "incoming pitch bend, timbre (CC74) and pressure "
             "(last-note priority, legato; per voice with per-note modulation)."),
    "Envelope": ("Envelope", "Envelope", "An AHDSR envelope gated by the chain's notes (per voice with "
                 "per-note modulation): attack, hold, decay, sustain, release with curves, velocity, key tracking, "
                 "retrigger modes, AD one-shot and AR modes."),
    "Slew": ("Slew", "Utility", "A slew limiter (lag): its input follows any source bound to it, the output "
             "moves there at the rise and fall times, linear or exponential. Smooths steps, CCs, random "
             "values (per voice when its input is)."),
    "Lanes": ("Clip lanes", "Sequencer", "The step sequencer's per-note curves (clip lanes 1-4, drawn in the "
              "pattern editor's Lanes mode) of the chain's notes as modulation sources: per voice with per-note "
              "modulation, else the newest note's; a lane's rest value without a curve. Needs the modulation "
              "renderer."),
}
# The clip lanes' output names
LANE_LABELS = {f"lane{i}": f"lane {i}" for i in range(1, 5)}
LANES_CHANNEL_LABELS = ["chain"] + [str(i) for i in range(1, 17)]

POLARITY_LABELS = ["bipolar", "unipolar"]
# The Envelope's controllers drawn by the envelope widget (zctrl.envelope: zynthian_widget_data)
ENV_PHASES = ("attack", "hold", "decay", "sustain", "release")
NO_DEVICES = "(no inputs)"      # the MIDI CC's device list without inputs: any device
CHAIN_DEVICE_LABEL = "chain"    # the MIDI CC's input "its chain's MIDI" (zm.CC_DEVICE_CHAIN)
# Readable names of zynthian's internal MIDI sources in the device list (their uids are port names)
INTERNAL_DEVICE_NAMES = {"zynseq:output": "Step sequencer", "zynsmf:midi_out": "SMF player"}
CHANNEL_LABELS = ["any"] + [str(i) for i in range(1, 17)]


def zm_eng_code(kind):
    return f"{ZM_ENGINE}/{kind}"


def is_zm_eng_code(eng_code):
    return isinstance(eng_code, str) and eng_code.startswith(ZM_ENGINE + "/")


def zm_source_id(proc_id, output):
    return f"{ZM_SOURCE_PREFIX}{proc_id}:{output}"


class ZynseqTempo(zm.Tempo):
    """The tempo synced modulators follow: zynseq's (with its tempo factor), its beats per bar"""

    def __init__(self, state_manager):
        super().__init__()
        self.state_manager = state_manager

    def _libseq(self):
        try:
            return self.state_manager.zynseq.libseq
        except AttributeError:
            return None

    def bpm(self):
        lib = self._libseq()
        if lib is None:
            return self._bpm
        try:
            bpm = float(lib.getTempo())
            try:
                bpm *= float(lib.getTempoFactor())
            except AttributeError:
                pass
            return bpm
        except Exception:
            return self._bpm

    def beats_per_bar(self):
        try:
            return int(self.state_manager.zynseq.bpb) or self._bpb
        except (AttributeError, TypeError, ValueError):
            return self._bpb


class ZMSource(ModulationSource):
    """One output of a ZM modulator as a modulation source. While the renderer computes it
    (rendered, set by the modulation manager) its value is the renderer's monitor value; else the
    model's (voice 0), computed for any time for the clocked ones and the Envelope (LFO, Random,
    Envelope: the tick reads them ahead for timed engines), the latest for the MIDI ones. Its polarity follows the model's (an LFO
    switched to unipolar). Not stored: the processor brings it back."""

    drop_bindings_with_owner = True     # removing the processor removes its bindings (ids may be reused)
    renderable = True                   # the renderer can compute it (docs/zynmod.md "M2b")
    poll = None                         # while rendered: the manager's poll_renderer

    def __init__(self, source_id, model, output="out", name=None, owner=None):
        self.model = model
        self.output = output
        super().__init__(source_id, name, model.is_bipolar(output), owner)
        self.kind = f"zm_{model.kind}"
        self._computed = isinstance(model, (zm.ClockedModulator, zm.EnvModel, zm.SlewModel))

    @property
    def computed(self):
        """Known ahead (the tick reads it for a timed engine's time): Python's LFO, Random and
        Envelope (until its next note); not
        while the renderer computes it (the monitor's value is the latest)"""
        return self._computed and not self.rendered

    @property
    def bipolar(self):
        return self.model.is_bipolar(self.output)

    @bipolar.setter
    def bipolar(self, value):
        pass

    def push(self, value):
        """Not for pushed values: the model has them"""
        pass

    def get_value(self, now):
        if self.rendered:
            # the renderer's monitor (read at most MONITOR_RATE times a second, also without a tick:
            # a meter of an unbound modulator)
            poll = self.poll
            if poll is not None:
                poll()
            return self._value
        try:
            return self.model.value(self.output, now, 0)
        except Exception as e:
            logging.debug(f"ZM source {self.id}: {e}")
            return None

    def get_info(self):
        info = super().get_info()
        info.update(output=self.output, modulator=self.model.kind)
        return info


class zynthian_engine_zynmod_modulators(zynthian_engine):
    """One engine per ZM kind (its controllers and pages), all processors of the kind. The
    processor's model (processor.zm_model) holds the parameters (from the zctrls, by
    send_controller_value: also their modulated values) and the per-voice state; its sources are
    registered with the modulation manager while the processor exists."""

    # The controllers take modulation (an LFO's rate by another LFO: send_controller_value gets
    # the effective value); lists switch in steps
    supports_modulation = True
    modulation_max_sends_per_tick = 32
    # Its outputs are sources: the processor's "Lanes" page and "bind to..." (zynthian_modulation_ui)
    provides_modulation_sources = True

    def __init__(self, state_manager=None, kind="LFO"):
        super().__init__(state_manager)
        if kind not in ZM_KINDS:
            raise ValueError(f"Unknown ZM modulator '{kind}'")
        self.kind = kind
        self.title = ZM_KINDS[kind][0]
        self.type = "Modulator"
        self.name = self.title
        self.nickname = ZM_ENGINE
        self.jackname = ""
        self.options['midi_chan'] = False
        self.options['replace'] = False
        self.tempo = ZynseqTempo(state_manager)
        self._ctrl_screens = self._screens()

    def start(self):
        pass

    def stop(self):
        pass

    def _modulation(self):
        return getattr(self.state_manager, "modulation", None)

    # Processors

    def new_model(self):
        if self.kind == "LFO":
            return zm.LFOModel(tempo=self.tempo)
        if self.kind == "Random":
            return zm.RandomModel(tempo=self.tempo)
        if self.kind == "CC":
            return zm.CCModel()
        if self.kind == "Envelope":
            return zm.EnvModel()
        if self.kind == "Slew":
            return zm.SlewModel()
        if self.kind == "Lanes":
            return zm.LanesModel()
        return zm.NoteModel()

    def _number(self, processor):
        """The lowest number no other processor of the kind has ("LFO 1", "LFO 2", ...)"""
        used = {getattr(p, "zm_number", None) for p in self.processors if p is not processor}
        n = 1
        while n in used:
            n += 1
        return n

    def add_processor(self, processor):
        self.processors.append(processor)
        processor.jackname = ""     # no JACK client: nothing to route
        processor.zm_model = self.new_model()
        processor.zm_device = None  # MIDI CC: the device's uid (None: any)
        processor.zm_number = self._number(processor)
        processor.name = f"{self.title} {processor.zm_number}"
        processor.refresh_controllers()
        for zctrl in processor.controllers_dict.values():
            zctrl.reset_value()
            self.send_controller_value(zctrl)
        if "seed" in processor.controllers_dict:
            # a new modulator, a new sequence (a snapshot restores the stored seed over it)
            processor.controllers_dict["seed"].set_value(random.randint(0, zm.SEED_MAX), True)
        processor.zm_sources = [ZMSource(zm_source_id(processor.id, out), processor.zm_model, out,
                                         self._source_name(processor, out), owner=processor)
                                for out in processor.zm_model.outputs]
        modulation = self._modulation()
        if modulation is not None:
            for source in processor.zm_sources:
                modulation.register_source(source)
            modulation.add_midi_listener(processor, self.midi_event)

    def remove_processor(self, processor):
        try:
            self.processors.remove(processor)
        except ValueError:
            pass
        modulation = self._modulation()
        if modulation is not None:
            modulation.remove_midi_listener(processor)
            for source in getattr(processor, "zm_sources", ()):
                modulation.unregister_source(source.id, remove_bindings=True)
        processor.jackname = None

    def _source_name(self, processor, output):
        if len(processor.zm_model.outputs) == 1:
            return processor.name
        return f"{processor.name}: {zm.NOTE_OUTPUT_LABELS.get(output) or LANE_LABELS.get(output, output)}"

    def get_name(self, processor=None):
        return processor.name if processor is not None else self.title

    def get_path(self, processor=None):
        return self.get_name(processor)

    # Banks and presets: none (snapshots and ZS3s keep the controllers)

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

    # The processor's own state beyond its controllers (zynthian_processor.get_state's
    # "engine_state"): a MIDI CC's device uid

    def get_processor_state(self, processor):
        if self.kind == "CC":
            return {"device": processor.zm_device}
        return None

    def set_processor_state(self, processor, state):
        if self.kind == "CC" and isinstance(state, dict):
            self.set_device(processor, state.get("device"))

    # Controllers

    def _screens(self):
        if self.kind == "LFO":
            return [["LFO", ["shape", "rate", "sync", "division"]],
                    ["LFO options", ["polarity", "phase", "retrigger"]]]
        if self.kind == "Random":
            return [["Random", ["rate", "smoothing", "sync", "division"]],
                    ["Random options", ["polarity", "seed", "retrigger"]]]
        if self.kind == "CC":
            return [["MIDI CC", ["cc", "channel", "device", "smooth_time"]]]
        if self.kind == "Envelope":
            return [["Envelope", ["attack", "decay", "sustain", "release"]],
                    ["Envelope shape", ["hold", "attack_curve", "decay_curve", "release_curve"]],
                    ["Envelope options", ["mode", "retrigger", "vel_amount", "polarity"]],
                    ["Key tracking", ["key_track", "key_center"]]]
        if self.kind == "Slew":
            return [["Slew", ["input", "rise", "fall", "slew_mode"]],
                    ["Slew options", ["polarity"]]]
        if self.kind == "Lanes":
            return [["Clip lanes", ["channel"]]]
        return [["MIDI Note", ["pitch_low", "pitch_high", "key_center", "key_span"]],
                ["Note age & random", ["age_time", "polarity", "seed"]]]

    def _clock_ctrls(self, processor):
        return {
            "rate": {"name": "rate", "value_min": zm.RATE_MIN, "value_max": zm.RATE_MAX, "value_default": 1.0,
                     "is_logarithmic": True, "processor": processor},
            "sync": {"name": "tempo sync", "labels": ["off", "on"], "ticks": [0, 1], "value_default": 0,
                     "processor": processor},
            "division": {"name": "division", "labels": list(zm.DIVISION_LABELS),
                         "ticks": list(range(len(zm.DIVISION_LABELS))), "value_default": zm.DEFAULT_DIVISION,
                         "processor": processor},
            "polarity": {"name": "polarity", "labels": list(POLARITY_LABELS), "ticks": [0, 1], "value_default": 0,
                         "processor": processor},
            "retrigger": {"name": "retrigger", "labels": ["off", "on"], "ticks": [0, 1], "value_default": 0,
                          "processor": processor},
        }

    def _env_ctrls(self, processor):
        def time(name, default):
            # (a list of seconds: not integers)
            return {"name": name, "labels": list(zm.ENV_TIME_LABELS), "ticks": list(zm.ENV_TIMES),
                    "is_integer": False, "value_default": default, "group_symbol": "envelope",
                    "group_name": "Envelope", "processor": processor}

        def curve(name, default):
            return {"name": name, "value_min": -1.0, "value_max": 1.0, "value_default": default,
                    "processor": processor}

        return {
            "attack": time("attack", 0.01),
            "hold": time("hold", 0.0),
            "decay": time("decay", 0.3),
            "sustain": {"name": "sustain", "value_min": 0.0, "value_max": 1.0, "value_default": 0.7,
                        "group_symbol": "envelope", "group_name": "Envelope", "processor": processor},
            "release": time("release", 0.5),
            "attack_curve": curve("attack curve", 0.0),
            "decay_curve": curve("decay curve", 0.5),
            "release_curve": curve("release curve", 0.5),
            "mode": {"name": "mode", "labels": list(zm.ENV_MODE_LABELS), "ticks": list(range(len(zm.ENV_MODES))),
                     "value_default": 0, "processor": processor},
            "retrigger": {"name": "retrigger", "labels": list(zm.ENV_RETRIGGERS),
                          "ticks": list(range(len(zm.ENV_RETRIGGERS))), "value_default": zm.ENV_FROM_CURRENT,
                          "processor": processor},
            "vel_amount": {"name": "velocity", "value_min": 0.0, "value_max": 1.0, "value_default": 0.5,
                           "processor": processor},
            "polarity": {"name": "polarity", "labels": list(POLARITY_LABELS), "ticks": [0, 1], "value_default": 1,
                         "processor": processor},
            "key_track": {"name": "key tracking", "value_min": -1.0, "value_max": 1.0, "value_default": 0.0,
                          "processor": processor},
            "key_center": {"name": "key centre", "value_min": 0, "value_max": 127, "value_default": 60,
                           "processor": processor},
        }

    def get_controllers_dict(self, processor):
        if processor.controllers_dict:
            return processor.controllers_dict
        specs = {}
        if self.kind in ("LFO", "Random"):
            specs.update(self._clock_ctrls(processor))
        if self.kind == "LFO":
            specs["shape"] = {"name": "shape", "labels": list(zm.SHAPES), "ticks": list(range(len(zm.SHAPES))),
                              "value_default": 0, "processor": processor}
            specs["phase"] = {"name": "phase", "value_min": 0, "value_max": 359, "value_default": 0,
                              "processor": processor}
        elif self.kind == "Random":
            specs["smoothing"] = {"name": "smoothing", "value_min": 0.0, "value_max": 1.0, "value_default": 0.0,
                                  "processor": processor}
            specs["seed"] = {"name": "seed", "value_min": 0, "value_max": zm.SEED_MAX, "value_default": 0,
                             "processor": processor}
        elif self.kind == "CC":
            specs["cc"] = {"name": "CC", "value_min": 0, "value_max": 119, "value_default": 1, "processor": processor}
            specs["channel"] = {"name": "channel", "labels": list(CHANNEL_LABELS),
                                "ticks": list(range(len(CHANNEL_LABELS))), "value_default": 0,
                                "processor": processor}
            # the device's uid is the processor's (engine_state): its list shows the inputs present
            specs["device"] = {"name": "device", "labels": ["any", NO_DEVICES], "ticks": [0, 1], "value_default": 0,
                               "not_automatic": True, "processor": processor}
            # (a list of seconds as the Envelope's times: 0 off, 1 ms ... 30 s)
            specs["smooth_time"] = {"name": "smoothing", "labels": list(zm.ENV_TIME_LABELS),
                                    "ticks": list(zm.ENV_TIMES), "is_integer": False, "value_default": 0.0,
                                    "processor": processor}
        elif self.kind == "Envelope":
            specs.update(self._env_ctrls(processor))
        elif self.kind == "Lanes":
            # the records it takes: its chain's channel (the step sequencer plays the chain's sequence there)
            specs["channel"] = {"name": "channel", "labels": list(LANES_CHANNEL_LABELS),
                                "ticks": list(range(len(LANES_CHANNEL_LABELS))), "value_default": 0,
                                "processor": processor}
        elif self.kind == "Slew":
            def time(name):
                return {"name": name, "labels": list(zm.ENV_TIME_LABELS), "ticks": list(zm.ENV_TIMES),
                        "is_integer": False, "value_default": 0.1, "processor": processor}
            specs["input"] = {"name": "input", "value_min": -1.0, "value_max": 1.0, "value_default": 0.0,
                              "processor": processor}
            specs["rise"] = time("rise")
            specs["fall"] = time("fall")
            specs["slew_mode"] = {"name": "mode", "labels": list(zm.SLEW_MODES), "ticks": [0, 1],
                                  "value_default": zm.SLEW_EXP, "processor": processor}
            specs["polarity"] = {"name": "polarity", "labels": list(POLARITY_LABELS), "ticks": [0, 1],
                                 "value_default": 0, "processor": processor}
        else:
            specs["pitch_low"] = {"name": "pitch low", "value_min": 0, "value_max": 127, "value_default": 0,
                                  "processor": processor}
            specs["pitch_high"] = {"name": "pitch high", "value_min": 0, "value_max": 127, "value_default": 127,
                                   "processor": processor}
            specs["key_center"] = {"name": "key centre", "value_min": 0, "value_max": 127, "value_default": 60,
                                   "processor": processor}
            specs["key_span"] = {"name": "key span", "value_min": 1, "value_max": 127, "value_default": 60,
                                 "processor": processor}
            specs["age_time"] = {"name": "age time", "labels": list(zm.ENV_TIME_LABELS), "ticks": list(zm.ENV_TIMES),
                                 "is_integer": False, "value_default": 1.0, "processor": processor}
            # the random output's polarity (key tracking is bipolar, the others unipolar)
            specs["polarity"] = {"name": "random polarity", "labels": list(POLARITY_LABELS), "ticks": [0, 1],
                                 "value_default": 1, "processor": processor}
            specs["seed"] = {"name": "seed", "value_min": 0, "value_max": zm.SEED_MAX, "value_default": 0,
                             "processor": processor}
        for symbol, options in specs.items():
            if "value" not in options:
                options["value"] = options["value_default"]
            processor.controllers_dict[symbol] = zynthian_controller(self, symbol, options)
            if self.kind == "Envelope" and symbol in ENV_PHASES:
                # the page's envelope widget (EnvelopeView, GridEnvelopeCell) draws them
                processor.controllers_dict[symbol].envelope = symbol
        if self.kind == "CC":
            self.refresh_devices(processor)
        return processor.controllers_dict

    def zctrl_supports_modulation(self, zctrl):
        # (not the device list: its labels are the inputs present)
        return zctrl.symbol != "device"

    def send_controller_value(self, zctrl):
        """A controller's (effective) value into the model"""
        processor = zctrl.processor
        model = getattr(processor, "zm_model", None)
        if model is None:
            return
        symbol = zctrl.symbol
        value = zctrl.get_send_value()
        try:
            if symbol == "rate":
                model.clock.rate = max(zm.RATE_MIN, float(value))
            elif symbol == "sync":
                model.clock.sync = bool(value)
            elif symbol == "division":
                model.clock.division = int(value)
            elif symbol == "polarity":
                model.bipolar = int(value) == 0
            elif symbol == "retrigger":
                if isinstance(model, zm.EnvModel):
                    model.retrigger = max(0, min(len(zm.ENV_RETRIGGERS) - 1, int(value)))
                else:
                    model.retrigger = bool(value)
            elif symbol == "shape":
                model.shape = zm.SHAPES[int(value)]
            elif symbol == "phase":
                model.phase = (float(value) % 360.0) / 360.0
            elif symbol == "smoothing":
                model.smoothing = max(0.0, min(1.0, float(value)))
            elif symbol == "seed":
                model.seed = int(value)
            elif symbol == "cc":
                model.cc = int(value)
            elif symbol == "channel":
                model.chan = None if int(value) == 0 else int(value) - 1
            elif symbol == "device":
                choices = getattr(processor, "zm_device_choices", [None])
                i = int(value)
                processor.zm_device = model.device = choices[i] if 0 <= i < len(choices) else None
            elif symbol == "smooth_time":
                model.smooth = max(0.0, float(value))
            elif symbol == "pitch_low":
                model.pitch_low = int(value)
            elif symbol == "pitch_high":
                model.pitch_high = int(value)
            # the Envelope's (the clamps of zynmod_zm.c eset_eval)
            elif symbol == "mode":
                model.mode = max(0, min(len(zm.ENV_MODES) - 1, int(value)))
            elif symbol in ("attack", "hold", "decay", "release"):
                setattr(model, symbol, max(0.0, float(value)))
            elif symbol in ("sustain", "vel_amount"):
                setattr(model, symbol, max(0.0, min(1.0, float(value))))
            elif symbol in ("attack_curve", "decay_curve", "release_curve", "key_track"):
                setattr(model, symbol, max(-1.0, min(1.0, float(value))))
            elif symbol == "key_center":
                model.key_center = max(0, min(127, int(value)))
            # the MIDI note's
            elif symbol == "key_span":
                model.key_span = float(value)
            elif symbol == "age_time":
                model.age_time = max(0.0, float(value))
            # the Slew's (its input: a new value from now on)
            elif symbol == "input":
                model.set_input(float(value), monotonic())
            elif symbol in ("rise", "fall"):
                setattr(model, symbol, max(0.0, float(value)))
            elif symbol == "slew_mode":
                model.mode = max(0, min(len(zm.SLEW_MODES) - 1, int(value)))
        except (TypeError, ValueError, IndexError) as e:
            logging.warning(f"ZM {processor.name}: {symbol} = {value} => {e}")
        modulation = self._modulation()
        if modulation is not None and hasattr(modulation, "zm_param_changed"):
            # the renderer's parameter (and a parameter target's base) when it computes the modulator
            modulation.zm_param_changed(zctrl)

    # MIDI CC devices

    @staticmethod
    def device_name(uid, port=None):
        """A MIDI input's name in the device list: the user's name for it, zynthian's internal sources
        by what they are ("Step sequencer" for zynseq), else the port's friendly alias, else the uid"""
        try:
            import zynautoconnect
            name = zynautoconnect.get_port_friendly_name(uid)
            if name:
                return name
        except Exception:
            pass
        if uid in INTERNAL_DEVICE_NAMES:
            return INTERNAL_DEVICE_NAMES[uid]
        aliases = getattr(port, "aliases", None) or ()
        if len(aliases) > 1 and aliases[1] and aliases[1] != uid:
            return aliases[1]
        return uid

    @classmethod
    def _devices(cls):
        """[(uid, name)] of the MIDI inputs present"""
        out = []
        try:
            import zynautoconnect
            for i, port in enumerate(list(zynautoconnect.devices_in)):
                uid = zynautoconnect.get_midi_in_uid(i)
                if not uid or any(u == uid for u, _ in out):
                    continue
                try:
                    name = cls.device_name(uid, port)
                except Exception:
                    name = uid
                out.append((uid, name))
        except Exception:
            pass
        return out

    def refresh_devices(self, processor):
        """The device list: any, the chain (its own chain's MIDI), the inputs present, and the
        processor's device when it isn't"""
        zctrl = processor.controllers_dict.get("device")
        if zctrl is None:
            return
        devices = self._devices()
        uid = getattr(processor, "zm_device", None)
        if uid is not None and uid != zm.CC_DEVICE_CHAIN and all(u != uid for u, _ in devices):
            devices.append((uid, f"{uid.split('/')[-1]} (away)"))
        choices = [None, zm.CC_DEVICE_CHAIN] + [u for u, _ in devices]
        labels = ["any", CHAIN_DEVICE_LABEL] + [n for _, n in devices]
        processor.zm_device_choices = choices
        index = choices.index(uid) if uid in choices else 0
        zctrl.set_options({"labels": labels, "ticks": list(range(len(labels))), "value_min": 0,
                           "value_max": len(labels) - 1, "value": index, "is_trigger": False,
                           "is_toggle": False})
        zctrl._configure()

    def set_device(self, processor, uid):
        """A MIDI CC's device (a MIDI input's uid, None: any, zm.CC_DEVICE_CHAIN: its chain's MIDI)"""
        processor.zm_device = uid or None
        processor.zm_model.device = processor.zm_device
        self.refresh_devices(processor)
        modulation = self._modulation()
        if modulation is not None and hasattr(modulation, "zm_changed"):
            # the renderer's MIDI input for the device
            modulation.zm_changed(processor)

    # MIDI (the modulation manager's listeners: the MIDI thread)

    def midi_event(self, processor, izmip, evtype, chan, data1, data2, device_uid=None):
        """A channel event: CCs to a MIDI CC modulator (its channel and device); notes, pressure
        and all-notes-off of the chain's MIDI channel to the modulators that take notes (MIDI
        note; LFO and Random with retrigger)"""
        model = getattr(processor, "zm_model", None)
        if model is None:
            return
        chain = getattr(processor, "chain", None)
        chain_chan = getattr(chain, "midi_chan", None)
        in_chain = chain_chan is not None and (chain_chan == 0xffff or chan == chain_chan)
        if isinstance(model, zm.CCModel):
            # (the chain input: the chain's channel, as its zmop passes it)
            if model.device == zm.CC_DEVICE_CHAIN and not in_chain:
                return
            if evtype == 0xB and model.matches(chan, data1, device_uid):
                model.control(data2, monotonic())
            return
        if not model.notes_wanted or not in_chain:
            return
        now = monotonic()
        if evtype == 0x9 and data2 > 0:
            model.note_on(data1, data2, now)
        elif evtype == 0x8 or evtype == 0x9:
            model.note_off(data1, now, rvel=data2 if evtype == 0x8 else zm.RELEASE_VEL)
        elif evtype == 0xD:
            model.pressure(data1, now)
        elif evtype == 0xA:
            model.pressure(data2, now, note=data1)
        elif evtype == 0xE:
            model.bend(data1 | (data2 << 7), now)
        elif evtype == 0xB and data1 in (120, 123):
            model.all_off(now)
        elif evtype == 0xB and data1 == 74:
            model.timbre(data2, now)
        elif evtype == 0xB and data1 == 121:
            model.reset_controllers(now)
