# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Modulation Manager (zynthian_modulation)
#
# Modulation bindings on zynthian controllers (docs/modulation.md): a modulation
# source (a ZM modulator's output: LFO, Random, MIDI CC, MIDI note; an engine's lanes;
# a plugin's CV output) moves a controller's value sent to the engine around its base,
# which stays the controller's value.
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

import os
import math
import logging
from bisect import bisect_right
from threading import Thread, Event, RLock, Timer
from time import monotonic, monotonic_ns

from zynlibs.zyntpi.zyntpi import SET as TPI_SET, RAMP as TPI_RAMP, RELEASE as TPI_RELEASE, \
    ASAP as TPI_ASAP, LOG as TPI_LOG, SLOT_HOST as TPI_SLOT_HOST, SLOT_HOST_ASAP as TPI_SLOT_ASAP
from zyngine.zynmod_modulators import CC_DEVICE_CHAIN, NOTE_EXPRESSION_OUTPUTS as EXPRESSION_OUTPUTS

# Modulation ticks per second: each target gets at most this many sends per second
TICK_RATE = 100

# Timed automation (engines with supports_timed_automation, jalv --automation-fd; docs/modulation.md
# "Timed automation"): the values a tick computes take effect TIMED_LEAD later, at a time stamped
# on them, instead of whenever the engine reads them. Sources known ahead (LFOs) are computed for
# that time; timed sources (an Anton lane's samples, SampledSource) are read SAMPLE_DELAY in the
# past as for other engines and played TIMED_LEAD after the tick (SAMPLE_DELAY + TIMED_LEAD after
# their samples' times, whatever the tick's jitter): a segment per tick, ramped by the engine,
# needs to arrive before it starts (one tick plus the delivery jitter). Other sources (MIDI CC) go
# as soon as possible.
TIMED_LEAD = 0.015
# The lead also covers the engine's period: an engine reads its ring at a cycle's start for the whole
# cycle, so a record must be in the ring before the cycle holding its time starts: at least one period
# plus a tick (the tick's own delay and jitter) ahead. 15 ms covers periods up to 256 frames at 48 kHz;
# at 512 frames (the longest tested) the lead is 20.7 ms, at 1024 31.3 ms (docs/oscairn.md "Modulation":
# records late at 512 and 1024 frames with a fixed 15 ms).
TIMED_LEAD_MARGIN = 1.0 / TICK_RATE


_autoconnect = None


def timed_lead():
    """The timed engines' lead now: TIMED_LEAD, or one JACK period plus TIMED_LEAD_MARGIN when longer"""
    global _autoconnect
    try:
        if _autoconnect is None:
            import zynautoconnect
            _autoconnect = zynautoconnect
        period = _autoconnect.get_jackd_blocksize() / _autoconnect.get_jackd_samplerate()
    except Exception:
        return TIMED_LEAD
    return max(TIMED_LEAD, period + TIMED_LEAD_MARGIN)

MODES = ("modulate", "set")
CURVES = ("linear", "exp", "log")
# Source types the ZS3 "sources" key of older snapshots held for the built-in LFOs and MIDI CCs,
# dropped in M2 (docs/modulation.md "ZM modulators"): their bindings are dropped on load
LEGACY_SOURCE_TYPES = ("lfo", "midi_cc")

# Timed sources (SampledSource, docs/modulation.md "Timed sources"): the tick reads them at
# now - SAMPLE_DELAY, so the samples around that time have arrived (an Anton lane's come with the
# runtime's poll, every 10 ms, up to ~12 ms after their time, measured); between two samples at
# most SAMPLE_MAX_GAP apart the value is interpolated linearly, a longer gap holds the earlier
# sample until the later one's time (a sparse sender's steps stay steps). SAMPLE_KEEP: the
# samples kept per source.
SAMPLE_DELAY = 0.02
SAMPLE_MAX_GAP = 0.02
SAMPLE_KEEP = 0.25

# A UI showing the sources' values (SourceTracker: the modulation screen, learn) asks for them with
# watch_sources(): owners that read only their bound sources' samples (Anton's lane reader, API 14)
# read all of them until WATCH_TIME after the last ask
WATCH_TIME = 2.0

# The native modulation renderer (zynmod, docs/zynmod.md): ZYNTHIAN_MODULATION_RENDERER=0 switches
# it off (the Python paths only); its monitor table is read at most MONITOR_RATE times a second, its
# configuration checked again every RESYNC_TIME seconds while it renders (the JACK graph may have
# changed: loops, order edges; a jalv restarted with a new automation area)
RENDERER_ENV = "ZYNTHIAN_MODULATION_RENDERER"
MONITOR_RATE = 50
RESYNC_TIME = 1.0
# A wanted MPE expander zynmod couldn't make (add_expander < 0) is tried again this often: the cause passes
# (-1: the slots of expanders just removed are zombies until the callback ran a table without them; -3: its
# JACK ports not registered, e.g. PipeWire still holding the previous expander's port names until its
# notification thread has seen them go), but no other change may come to configure it again (a performance
# rebuilt after clean_all only waits for it)
EXPANDER_RETRY_TIME = 0.2
EXPANDER_ADD_ERRORS = {-1: "no free slot; removed ones are released once the callback ran without them",
                       -3: "its JACK ports not registered; their names still taken?"}
# A plugin's CV input as a target: a pseudo-controller with the symbol "cv:<port symbol>"
CV_PREFIX = "cv:"

# How a binding is evaluated (binding_path(), docs/modulation.md "The binding model"): its path and
# latency. Paths: the renderer's CV output to a CV input (phase 1), the renderer through a jalv's
# automation ring (phase 2), the renderer into a ZM modulator's controller (a cascade in the same
# callback, M2b), the Python tick; "routed" (a direct JACK connection) is reserved for patch chains
# (design §3). Latencies: sample-exact in the cycle, one JACK period later (+P: a
# ring target without the order edge), the tick's (about 10-25 ms); "" when the binding can't run
# on its path (refused: the reason says why).
PATH_CV = "renderer-cv"
PATH_RING = "renderer-ring"
PATH_PARAM = "renderer-param"   # a ZM modulator's controller inside the renderer (a cascade, M2b)
PATH_TICK = "tick"
PATH_MPE = "renderer-mpe"       # a per-voice target of an MPE expander (docs/zynmod.md "Per-note modulation")
PATH_ROUTED = "routed"
LATENCY_EXACT = "exact"
LATENCY_PERIOD = "+P"
LATENCY_TICK = "tick"


# The MIDI note's incoming expression outputs: a new binding's reduction for a mono target (docs/modulation.md
# "MIDI note")
EXPRESSION_REDUCE = {"bend": "last", "pressure": "max", "timbre": "mean"}


def is_cv_symbol(symbol):
    """True for the symbol of a CV input target (CVTargetController)"""
    return isinstance(symbol, str) and symbol.startswith(CV_PREFIX)


# Per-note modulation (docs/zynmod.md "Per-note modulation"): an instrument chain with the option on runs
# an MPE expander in its MIDI path and gives its synth per-voice targets, pseudo-controllers "mpe:<name>": name => (title, the renderer's
# dimension (zynmod.MPE_PITCH, MPE_PRESSURE, MPE_CC), CC, range, base). Pitch in semitones (the synth's
# member-channel bend range, 48, carries it), pressure and timbre 0..1 (timbre: CC74, resting at 64)
MPE_PREFIX = "mpe:"
MPE_TARGETS = {
    "pitch": ("MPE pitch", 0, 0, (-12.0, 12.0), 0.0),
    "pressure": ("MPE pressure", 1, 0, (0.0, 1.0), 0.0),
    "timbre": ("MPE timbre (CC74)", 2, 74, (0.0, 1.0), 64 / 127),
    # extra per-channel CCs: their numbers are the synth's (its port mpe_cc<n>_number), None here
    "cc1": ("MPE CC1", 2, None, (0.0, 1.0), 0.0),
    "cc2": ("MPE CC2", 2, None, (0.0, 1.0), 0.0),
    "cc3": ("MPE CC3", 2, None, (0.0, 1.0), 0.0),
}
MPE_TIMBRE_CC = 74
MPE_CC_MAX = 119    # (120..127: channel mode messages)

# Per-note modulation on a MIDI-out chain (docs/zynmod.md "External MPE devices"): the expander plays an
# external MPE device through the chain's MIDI outputs. The device's per-voice targets belong to a
# pseudo processor of the chain (MPEDevice), id MPE_DEVICE_ID_BASE - chain id: negative as the global
# processors' (the audio player -3), far below them, stable across a save and a load
MPE_DEVICE_ID_BASE = -1000


# Per-note modulation's release time (seconds, the chain's default): a voice released by its note off counts as
# sounding this long (synths without note ends: LV2, external MPE devices; docs/zynmod.md "Note ends")
PER_NOTE_RELEASE = 0.5


def note_end_engine(proc):
    """The engine of a processor that reports its voices' ends (the CLAP engine: clapjack's "#NOTE> end"), None"""
    engine = getattr(proc, "engine", None)
    return engine if callable(getattr(engine, "set_note_end_target", None)) else None


def mpe_device_id(chain_id):
    return MPE_DEVICE_ID_BASE - int(chain_id)


def mpe_device_chain_id(proc_id):
    """The chain id of an MPE device's pseudo processor id, None for other ids"""
    try:
        proc_id = int(proc_id)
    except (TypeError, ValueError):
        return None
    return MPE_DEVICE_ID_BASE - proc_id if proc_id < MPE_DEVICE_ID_BASE else None


class MPEDevice:
    """The external MPE device a MIDI-out chain's expander plays: the owner of its per-voice targets
    ("MPE pitch", "MPE pressure", "MPE timbre (CC74)"). Not a chain processor: no engine, no JACK
    client, no controllers of its own"""

    eng_code = "MPEDEV"
    type = "MPE device"
    engine = None
    is_mpe_device = True

    def __init__(self, chain):
        self.chain = chain
        self.id = mpe_device_id(chain.chain_id)
        self.controllers_dict = {}

    @property
    def chain_id(self):
        return getattr(self.chain, "chain_id", None)

    def get_name(self):
        return "MPE device"

    def get_jackname(self, *args):
        return None


# The synth's MPE routing (docs/modulation.md "The synth's MPE routing"): a synth that routes the MPE
# dimensions to its own parameters per voice says so with ports named after them: mpe_<name>_dest (an
# enumeration: its scale points' labels name the destinations), and for an extra CC mpe_<name>_number
# (0..119). AMYX's modal synths have them (mpe_pressure_dest, mpe_timbre_dest, mpe_cc1_number, ...).
def mpe_routing_port(processor, name, what):
    """The controller mpe_<name>_<what> ("dest", "number") of a synth, None without it"""
    try:
        return processor.controllers_dict.get(f"mpe_{name}_{what}")
    except AttributeError:
        return None


def mpe_dest_label(processor, name):
    """What a per-voice target drives in the synth: the label of its mpe_<name>_dest port's current
    value ("Damping", "Off"), None without the port (or a label)"""
    z = mpe_routing_port(processor, name, "dest")
    if z is None or not getattr(z, "labels", None):
        return None
    try:
        label = z.get_value2label()
    except Exception:
        return None
    return (str(label).strip() or None) if label is not None else None


def mpe_dest_off(label):
    """A destination label that drives nothing"""
    return isinstance(label, str) and label.strip().lower() in ("off", "none")


def mpe_cc_number(processor, name):
    """An extra CC target's number, the synth's mpe_<name>_number (0..119), None without the port"""
    z = mpe_routing_port(processor, name, "number")
    if z is None:
        return None
    try:
        return max(0, min(MPE_CC_MAX, int(round(float(z.value)))))
    except (TypeError, ValueError):
        return None


def mpe_target_offered(processor, name):
    """The synth has the target: pitch, pressure and timbre always, an extra CC with its number port"""
    if name not in MPE_TARGETS:
        return False
    return MPE_TARGETS[name][2] is not None or mpe_cc_number(processor, name) is not None


def mpe_target_title(processor, name):
    """(name, off): "MPE pressure → Damping" from the synth's routing, the plain name without it
    (pitch stays "MPE pitch"); off: its destination is "Off" (bindable all the same)"""
    title = MPE_TARGETS[name][0]
    if name == "pitch":
        return title, False
    label = mpe_dest_label(processor, name)
    if label is None:
        if MPE_TARGETS[name][2] is None:
            cc = mpe_cc_number(processor, name)
            if cc is not None:
                return f"{title} (CC{cc})", False
        return title, False
    if name == "timbre":
        title = "MPE timbre"
    return f"{title} → {label}", mpe_dest_off(label)


def mpe_routing_signature(processor):
    """The synth's routing ports' values (a change: new labels, CC numbers)"""
    out = []
    for name in MPE_TARGETS:
        for what in ("dest", "number"):
            z = mpe_routing_port(processor, name, what)
            out.append(None if z is None else z.value)
    return tuple(out)
# How a binding from a per-voice source (a per-note chain's modulator) to a mono target reads the voices
REDUCTIONS = ("last", "max", "sum", "mean")
# The ZM kinds that run per voice in a per-note chain (MIDI CC is the channel's: mono)
POLY_ZM_KINDS = ("LFO", "Random", "Note", "Envelope", "Lanes")
# ZM kinds the renderer computes (a Slew follows an expander only when its input is per voice)
ZM_RENDER_KINDS = ("LFO", "Random", "CC", "Note", "Envelope", "Slew", "Lanes")


def is_mpe_symbol(symbol):
    """True for the symbol of an MPE expander's per-voice target (MPETargetController)"""
    return isinstance(symbol, str) and symbol.startswith(MPE_PREFIX)


def is_pseudo_symbol(symbol):
    """A target the renderer alone drives (a CV input, a per-voice target): not a processor's controller"""
    return is_cv_symbol(symbol) or is_mpe_symbol(symbol)


# ------------------------------------------------------------------------------
# Sources
# ------------------------------------------------------------------------------

class ModulationSource:
    """A modulation source: a value in -1..1 (bipolar) or 0..1 (unipolar).

    Sources owned by someone else (an engine's lanes) push their latest value with
    push(); the manager reads it at its tick rate. Sources aren't stored: their owners
    (processors) register them again; the ZS3s store the bindings.
    """

    kind = "external"
    drop_bindings_with_owner = False    # True: removing its owner (processor) removes its bindings too
                                        # (else they wait, dormant, for a source with the same id)
    timed = False           # True: the tick reads value_at(now - SAMPLE_DELAY) (SampledSource)
    computed = False        # True: get_value(t) is known ahead of t (deterministic, an LFO)
    native = False          # True: only the modulation renderer reads it (PortSource, docs/zynmod.md)
    renderable = False      # True: the renderer can compute it (a ZM modulator's output, docs/zynmod.md "M2b")
    rendered = False        # True while the renderer computes it: its value is the renderer's monitor value
                            # (the tick reads that for targets the renderer can't write)
    bound = False           # a binding uses it (kept by the manager, also for a dormant binding's id)
    on_bound = None         # owner's callable(source) when bound changes: called with the manager's
                            # lock held (and the caller's locks): only flag or queue there
    short_name = None       # set: the name without its processor (a plugin's port "Sine", a lane): the
                            # manager names the source "<processor label>: <short_name>" (processor_labels)

    def __init__(self, source_id, name=None, bipolar=True, owner=None):
        self.id = source_id
        self.name = name or source_id
        self.bipolar = bipolar
        self.owner = owner      # e.g. the processor whose engine provides the source
        self._value = None      # latest value, None: no value yet

    def push(self, value):
        """Set the latest value (any thread, any rate: the manager coalesces)"""
        self._value = value

    def get_value(self, now):
        return self._value

    def get_state(self):
        return None

    def get_info(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "bipolar": self.bipolar}


class SampledSource(ModulationSource):
    """An external source whose owner pushes timestamped samples (an Anton lane, API 13/14):
    the tick reads its value at a time in the recent past (value_at), interpolated between the
    samples around it, instead of the latest value: a smooth curve however the samples arrive.

    One thread pushes (push_samples, restart), any thread reads: the samples are one tuple pair,
    replaced as a whole. get_value() stays the latest value (a UI's display).
    """

    timed = True

    def __init__(self, source_id, name=None, bipolar=True, owner=None):
        super().__init__(source_id, name, bipolar, owner)
        self._samples = ((), ())    # (times in us, CLOCK_MONOTONIC), values, oldest first
        self._restart = False
        self.restarts = 0

    def push_samples(self, samples):
        """[(time_us, value)] oldest first: appended; those older than SAMPLE_KEEP before the
        newest go. A sample older than the last one (another clock) starts over."""
        if not samples:
            return
        times, values = self._samples
        if self._restart:
            self._restart = False
            times, values = (), ()
        times, values = list(times), list(values)
        for t, v in samples:
            if times and t < times[-1]:
                times, values = [], []
                self.restarts += 1
            times.append(t)
            values.append(v)
        cut = bisect_right(times, times[-1] - int(SAMPLE_KEEP * 1e6))
        if cut >= len(times):
            cut = len(times) - 1
        self._samples = (tuple(times[cut:]), tuple(values[cut:]))
        self._value = values[-1]

    def push(self, value):
        """An untimed value: a sample now"""
        self.push_samples([(monotonic_us(), value)])

    def restart(self):
        """Samples were lost (a ring overflowed): the next ones start anew, no interpolation
        across the gap; until their time the value holds the first of them"""
        self._restart = True
        self.restarts += 1

    def value_at(self, t_us):
        """The value at time t_us (CLOCK_MONOTONIC us): interpolated between the samples
        around it (at most SAMPLE_MAX_GAP apart, else the earlier one); before the first sample
        the first, after the last the last (held); None without samples"""
        times, values = self._samples
        if not times:
            return self._value
        i = bisect_right(times, t_us)
        if i == 0:
            return values[0]
        if i == len(times):
            return values[-1]
        t0, t1 = times[i - 1], times[i]
        v0 = values[i - 1]
        if t1 - t0 > SAMPLE_MAX_GAP * 1e6:
            return v0
        return v0 + (values[i] - v0) * (t_us - t0) / (t1 - t0)


def monotonic_us():
    """CLOCK_MONOTONIC in microseconds (monotonic()'s clock), as the Anton lanes' time_us"""
    return monotonic_ns() // 1000


class PortSource(ModulationSource):
    """A plugin port as source (docs/zynmod.md): an LV2 CV output ("cv") or control output
    ("ctl_out") of a processor (proc id, port symbol), id "proc:<id>:<symbol>". Its values never
    pass through Python: only the modulation renderer (zynmod) reads them, and the tick skips
    their bindings. get_value() is the renderer's monitor value (normalised, for a UI's display
    and learn; None without one), mon_range its min/max since the last read.
    range: the port's (min, max) for the normalisation (the TTL's; None: -1..1), bipolar if
    min < 0 < max. CV outputs are offered while the renderer runs (phase 1: to CV inputs only);
    control outputs come later. auto: registered by refresh_port_sources() (always, since M2:
    the sources aren't stored)."""

    native = True           # needs the modulation renderer

    def __init__(self, source_id, kind, proc, port, range=None, name=None, owner=None, auto=False):
        if kind not in PORT_SOURCE_KINDS:
            raise ValueError(f"Unknown port source kind '{kind}'")
        self.kind = kind
        self.proc = int(proc)
        self.port = str(port)
        self.range = tuple(range) if range else None
        self.auto = auto
        self.mon_range = None   # (min, max) of the monitor values since the last read
        vmin, vmax = self.range or (-1.0, 1.0)
        super().__init__(source_id, name or self.port, vmin < 0 < vmax, owner)
        # the port's name alone ("Sine") is ambiguous: the manager prefixes its processor's label
        self.short_name = name or self.port

    @staticmethod
    def make_id(proc, port):
        return f"proc:{proc}:{port}"

    def normalise(self, value):
        """A port value as the source's value: -1..1 (bipolar) or 0..1 from the range (the renderer's
        zynmod_normalise does the same)"""
        vmin, vmax = self.range or (-1.0, 1.0)
        span = vmax - vmin
        if not span > 0:
            return 0.0
        if self.bipolar:
            return min(1.0, max(-1.0, 2.0 * (value - vmin) / span - 1.0))
        return min(1.0, max(0.0, (value - vmin) / span))

    def push(self, value):
        """Not for Python values: the renderer's monitor sets the value (ModulationManager.poll_renderer)"""
        pass

    def get_value(self, now):
        return self._value

    def get_state(self):
        return {"type": self.kind, "name": self.name, "proc": self.proc, "port": self.port,
                "range": list(self.range) if self.range else None}

    def get_info(self):
        info = super().get_info()
        info.update(proc=self.proc, port=self.port, range=self.range, native=True)
        return info


PORT_SOURCE_KINDS = ("cv", "ctl_out")


def processor_label(proc):
    """A processor's name as the modulation views show it: what it does where its name alone
    says little (the engine's subtitle: a Lua Sources processor's preset), else its name"""
    try:
        subtitle = proc.engine.get_subtitle(proc) if proc.engine is not None else ""
    except Exception:
        subtitle = ""
    if subtitle:
        return subtitle
    try:
        name = proc.get_name()
    except Exception:
        name = None
    return name or getattr(proc, "name", "") or f"Processor {getattr(proc, 'id', '?')}"


def processor_labels(processors):
    """processor id => label (processor_label), unambiguous: processors of the same label after
    the first (by id) get a number ("AMS LFO", "AMS LFO 2"). processors: a dict id => processor or
    an iterable of processors. Display only: the ids (sources, snapshots) don't change."""
    procs = processors.values() if isinstance(processors, dict) else processors
    by_id = {}
    for p in procs:
        pid = getattr(p, "id", None)
        if pid is not None:
            by_id[pid] = p

    def order(pid):
        try:
            return (0, int(pid))
        except (TypeError, ValueError):
            return (1, str(pid))

    labels, seen = {}, {}
    for pid in sorted(by_id, key=order):
        label = processor_label(by_id[pid])
        n = seen.get(label, 0) + 1
        seen[label] = n
        labels[pid] = label if n == 1 else f"{label} {n}"
    return labels


_cv_target_class = None


def cv_target_class():
    """CVTargetController (a zynthian_controller subclass, made on first use: the controller module
    loads zyncore)"""
    global _cv_target_class
    if _cv_target_class is not None:
        return _cv_target_class
    from zyngine.zynthian_controller import zynthian_controller

    class CVTargetController(zynthian_controller):
        """A plugin's LV2 CV input as a modulation target (docs/zynmod.md "CV inputs as targets"): a
        pseudo-controller with the symbol "cv:<port symbol>", the port's range (the TTL's, else
        -1..1) and a base (the TTL default, else 0), which the renderer outputs on the port, moved by
        the bindings. It isn't one of the processor's controllers (not on its pages, not in its
        state): the manager keeps it, and its base in the modulation state ("cv_bases").
        Setting its value sets the renderer's base."""

        is_cv_target = True

        def __init__(self, manager, processor, info):
            vmin, vmax = info.get("min"), info.get("max")
            if vmin is None or vmax is None or not vmax > vmin:
                vmin, vmax = -1.0, 1.0
            default = info.get("default")
            if default is None:
                default = 0.0 if vmin <= 0.0 <= vmax else vmin
            default = min(float(vmax), max(float(vmin), float(default)))
            super().__init__(None, CV_PREFIX + info["symbol"], {
                "name": info.get("name") or info["symbol"], "value_min": float(vmin), "value_max": float(vmax),
                "value_default": default, "value": default, "is_integer": False})
            self.processor = processor
            self.manager = manager
            self.port_symbol = info["symbol"]
            self.port = info.get("port")       # the plugin's JACK port, None while unknown
            self.group_symbol = "cv_in"
            self.group_name = "CV inputs"

        def supports_modulation(self):
            return self.manager.renderer_running()

        def send_value(self, send=True):
            # the base goes to the renderer, not to an engine
            self.manager._cv_base_changed(self)
            self.send_feedback()

    _cv_target_class = CVTargetController
    return _cv_target_class


_mpe_target_class = None


def mpe_target_class():
    """MPETargetController (made on first use, as CVTargetController)"""
    global _mpe_target_class
    if _mpe_target_class is not None:
        return _mpe_target_class
    from zyngine.zynthian_controller import zynthian_controller

    class MPETargetController(zynthian_controller):
        """A per-voice target of an MPE expander on its synth (docs/zynmod.md "Per-note modulation"): a
        pseudo-controller "mpe:<name>" ("MPE pitch", "MPE pressure", "MPE timbre (CC74)"), its range
        and a base the voices share. Bindings from the expander's poly sources apply per voice (each
        voice's member channel), others the same to every voice. Not one of the processor's
        controllers: the manager keeps it, its base in the modulation state ("mpe_bases")."""

        is_mpe_target = True

        def __init__(self, manager, processor, name):
            title, dim, cc, (vmin, vmax), base = MPE_TARGETS[name]
            self.mpe_name = name     # (the name's getter reads it while the base class sets up)
            super().__init__(None, MPE_PREFIX + name, {
                "name": title, "value_min": float(vmin), "value_max": float(vmax),
                "value_default": float(base), "value": float(base), "is_integer": False})
            self.processor = processor
            self.manager = manager
            self.mpe_dim = dim
            self._mpe_cc = cc
            self.group_symbol = "mpe"
            self.group_name = "MPE (per voice)"

        # The name from the synth's MPE routing (docs/modulation.md "The synth's MPE routing"), read
        # when asked: "MPE pressure → Damping", "MPE CC1 → Off"; the plain name without it
        @property
        def name(self):
            return mpe_target_title(self.processor, self.mpe_name)[0]

        @name.setter
        def name(self, value):
            pass

        @property
        def mpe_off(self):
            """Its destination in the synth is "Off": it drives nothing (still bindable)"""
            return mpe_target_title(self.processor, self.mpe_name)[1]

        @property
        def mpe_cc(self):
            """Its CC: 0 (pitch, pressure), 74 (timbre), an extra CC's the synth's mpe_cc<n>_number"""
            return self._mpe_cc if self._mpe_cc is not None else mpe_cc_number(self.processor, self.mpe_name)

        def supports_modulation(self):
            return self.manager.renderer_running()

        def send_value(self, send=True):
            # the base goes to the renderer, not to an engine
            self.manager._mpe_base_changed(self)
            self.send_feedback()

    _mpe_target_class = MPETargetController
    return _mpe_target_class


# ------------------------------------------------------------------------------
# Bindings
# ------------------------------------------------------------------------------

class ModulationBinding:
    """A source driving a target controller (processor id, symbol).

    mode "modulate": effective = base + depth x curve(source) x range (normalised, log scale
    for logarithmic controllers, positions for discrete ones), limited to [lo, hi] of the range.
    mode "set": the source sets the base like a learned CC: lo + (hi - lo) x source (0..1;
    a bipolar source is mapped from -1..1; a negative depth inverts it).
    """

    def __init__(self, source_id, proc_id, symbol, depth=0.5, mode="modulate", curve="linear", lo=0.0, hi=1.0,
                 reduce="last"):
        if mode not in MODES:
            raise ValueError(f"Unknown modulation mode '{mode}'")
        if curve not in CURVES:
            raise ValueError(f"Unknown modulation curve '{curve}'")
        self.source_id = source_id
        self.proc_id = int(proc_id)
        self.symbol = symbol
        self.depth = max(-1.0, min(1.0, float(depth)))
        self.mode = mode
        self.curve = curve
        self.lo = max(0.0, min(1.0, float(lo)))
        self.hi = max(self.lo, min(1.0, float(hi)))
        # a per-voice source (a per-note chain's modulator) to a mono target: the newest voice's value,
        # the largest of the voices with an open gate, their sum or their mean (docs/zynmod.md
        # "Per-note modulation")
        self.reduce = reduce if reduce in REDUCTIONS else "last"
        self.last_set = None    # "set" mode: the last value set

    def apply_curve(self, val):
        if self.curve == "exp":
            return math.copysign(val * val, val)
        if self.curve == "log":
            return math.copysign(math.sqrt(abs(val)), val)
        return val

    def get_state(self):
        state = {"source": self.source_id, "target": [self.proc_id, self.symbol], "depth": self.depth}
        if self.mode != "modulate":
            state["mode"] = self.mode
        if self.curve != "linear":
            state["curve"] = self.curve
        if self.lo != 0.0 or self.hi != 1.0:
            state["range"] = [self.lo, self.hi]
        if self.reduce != "last":
            state["reduce"] = self.reduce
        return state

    @classmethod
    def from_state(cls, state):
        lo, hi = state.get("range", (0.0, 1.0))
        return cls(state["source"], state["target"][0], state["target"][1], state.get("depth", 0.5),
                   state.get("mode", "modulate"), state.get("curve", "linear"), lo, hi, state.get("reduce", "last"))

    def __repr__(self):
        return f"<ModulationBinding {self.source_id} -> {self.proc_id}/{self.symbol} {self.mode} {self.depth:+.3f}>"


ROUTER = "ZynMidiRouter"
# A chain's MPE controller input zones -> the expander's input mode (zynmod.EXP_INPUT)
MPE_INPUT_MODES = {"lower": "mpe", "upper": "mpe_upper", "both": "mpe_both", "auto": "auto"}


def router_node(port_name):
    """The loop check's node of a port: ZynMidiRouter's ports are nodes of their own
    ("ZynMidiRouter:ch0_out"), any other port's node is its client"""
    client, _, short = port_name.partition(":")
    return port_name if client == ROUTER and short else client


def router_zmip_index(short):
    """ZynMidiRouter's input index of a port (zynmidirouter.h ZMIP_*), None if unknown"""
    if short.startswith("dev") and short.endswith("_in"):
        try:
            return int(short[3:-3])
        except ValueError:
            return None
    return {"seq_in": 24, "step_in": 25, "ctrl_in": 27}.get(short)


def router_zmop_index(short):
    """ZynMidiRouter's output index of a port (zynmidirouter.h ZMOP_*), None if unknown"""
    try:
        if short.startswith("ch") and short.endswith("_out"):
            return int(short[2:-4])
        if short.startswith("dev") and short.endswith("_out"):
            return 19 + int(short[3:-4])
    except ValueError:
        return None
    return {"mod_out": 16, "step_out": 17, "ctrl_out": 18}.get(short)


def router_routes(in_ports, out_ports, route_from=None):
    """{input node: {output nodes}} inside ZynMidiRouter: an input reaches the outputs routed from it
    (lib_zyncore.zmop_get_route_from(zmop, zmip), the superset of the active-chain mode's targets);
    an input or output whose index is unknown, or without the library, reaches / is reached by all"""
    if route_from is None:
        try:
            from zyncoder.zyncore import lib_zyncore
            route_from = lib_zyncore.zmop_get_route_from
        except Exception:
            route_from = None
    routes = {}
    for ip in in_ports:
        zmip = router_zmip_index(ip.split(":", 1)[1])
        outs = set()
        for op in out_ports:
            zmop = router_zmop_index(op.split(":", 1)[1])
            hit = True
            if route_from is not None and zmip is not None and zmop is not None:
                try:
                    hit = route_from(zmop, zmip) > 0
                except Exception:
                    hit = True
            if hit:
                outs.add(op)
        routes[ip] = outs
    return routes


def jack_client_graph(exclude=(), route_from=None, jclient=None):
    """{node: {nodes its outputs connect to}} of the JACK graph (autoconnect's client), for the
    renderer's loop check; {} without JACK. A node is a client, except ZynMidiRouter's ports (one
    node each, its inputs connected to the outputs routed from them: router_routes()). Connections
    into physical ports end there: the driver plays them and captures the next period's input, so
    "system" (audio out, MIDI in) doesn't close a loop in a cycle"""
    if jclient is None:
        try:
            import zynautoconnect
            jclient = zynautoconnect.zynthian_autoconnect.jclient
        except Exception:
            return {}
    if jclient is None:
        return {}
    graph = {}
    rin, rout = set(), set()
    try:
        for port in jclient.get_ports(is_output=True):
            a = port.name.split(":", 1)[0]
            if a in exclude:
                continue
            na = router_node(port.name)
            if na != a:
                rout.add(na)
            for dst in jclient.get_all_connections(port):
                b = dst.name.split(":", 1)[0]
                if b in exclude or getattr(dst, "is_physical", False):
                    continue
                nb = router_node(dst.name)
                if nb != b:
                    rin.add(nb)
                if nb != na:
                    graph.setdefault(na, set()).add(nb)
        if rin:
            rout |= {router_node(p.name) for p in jclient.get_ports(ROUTER + ":", is_output=True)}
            for ip, outs in router_routes(sorted(rin), sorted(rout), route_from).items():
                if outs:
                    graph.setdefault(ip, set()).update(outs)
    except Exception as e:
        logging.warning(f"Can't read the JACK graph => {e}")
    return graph


# ------------------------------------------------------------------------------
# Manager
# ------------------------------------------------------------------------------

class ModulationManager:
    """Modulation sources and bindings, and the scheduler thread applying them.

    One thread ticks at TICK_RATE while there are bindings: it reads each bound source's
    value (a timed source's at now - SAMPLE_DELAY, others' latest or computed for now), sums each target's offset and sends the targets whose effective value
    changed, at most modulation_max_sends_per_tick per engine (the rest stay pending, in
    order, for the next ticks: the latest value goes when their turn comes).
    """

    def __init__(self, state_manager=None, tick_rate=TICK_RATE):
        self.state_manager = state_manager
        self.tick_rate = tick_rate
        self.lock = RLock()
        self.sources = {}           # id => ModulationSource (copied on write: the tick reads it without the lock)
        self.bindings = ()          # tuple of ModulationBinding (copied on write)
        self.watched_until = 0.0    # watch_sources(): a UI shows the sources' values until then
        self.targets = {}           # (proc_id, symbol) => zctrl, the modulated targets (tick thread only)
        self.pending = {}           # engine => {(proc_id, symbol): zctrl} waiting to be sent (tick thread only)
        self.ring_pending = {}      # engine => {(proc_id, symbol): (zctrl, t_us, value, mode)}, timed engines (tick thread only)
        self.midi_listeners = ()    # ((key, callable), ...): MIDI for the ZM modulators (the MIDI thread)
        self.thread = None
        self.wake = Event()
        self.exit_flag = False
        self.stats = {"ticks": 0, "sends": 0, "deferred": 0, "tick_time": 0.0,
                      "timed": 0, "asap": 0, "released": 0, "timed_deferred": 0, "timed_unsent": 0}
        # The native renderer (zynmod, docs/zynmod.md): CV sources and CV input targets
        self.renderer = None        # zynmod.Renderer while it runs
        self.cv_targets = {}        # (proc_id, port symbol) => CVTargetController
        self.cv_bases = {}          # (proc_id, port symbol) => a CV target's base (stored)
        self.graph_fn = None        # callable() => {client: {clients it feeds}} for the loop check (None: JACK's)
        self.last_refusal = ""      # why the last add_binding() was refused
        self.renderer_routes = ()   # (source port, destination port) pairs for autoconnect
        self._r_sources = {}        # source id => (slot, range key, source port)
        self._r_targets = {}        # (proc_id, port symbol) => (slot, map key)
        self._r_bindings = {}       # (source id, proc_id, symbol) => (slot, config)
        self._r_loops = {}          # bindings left out of the renderer (loops) => why, logged once
        self._r_watching = False
        self._mon_t = 0.0
        self._resync_t = 0.0
        # Ring targets (phase 2): jalv controllers the renderer writes through the automation ring
        self._r_areas = {}          # id(engine) => (area slot, engine, tpi generation, fd)
        self._r_rtargets = {}       # (proc_id, symbol) => (slot, config, zctrl)
        self._r_owned = frozenset() # their keys: the tick leaves them alone (one writer per target)
        self._r_edges = {}          # id(engine) => True with the order edge, False: +1 period (loop, no port)
        self._r_edge_reasons = {}   # id(engine) => why it has no order edge
        # ZM modulators (M2b): computed by the renderer while it runs
        self._r_zm = {}             # proc id => (zm slot, (MIDI spec, MIDI slot), processor)
        self._r_ptargets = {}       # (proc_id, symbol) => (slot, (zm slot, map key), zctrl): ZM parameters it drives
        self._r_midi = {}           # MIDI spec (zm_midi_spec) => its MIDI input slot
        self._r_extra_clients = frozenset()   # JACK clients it reads besides the bindings' CV sources
        self._r_tempo = None        # the tempo last passed (bpm, factor, beats per bar)
        self._r_lane_ring = None    # zynseq's clip lanes ring the renderer reads (its address), None
        self.renderer_midi_routes = ()  # (MIDI spec, renderer MIDI input port) pairs for autoconnect
        # The change signal (docs/modulation.md "The binding model"): generation counts the changes
        # of the bindings' structure (bindings, sources, holds, the renderer's configuration: paths,
        # loops, edges); listeners are called after each, with the manager's lock held (any thread:
        # only flag or queue there). Values (depths, source values) aren't changes: views poll them.
        self.generation = 0
        self.listeners = ()
        # Modulation chains (docs/modulation.md "Modulation chains"): their strips' hold, as the
        # renderer's table was made with (a change needs a new table; amount goes by the depth)
        self._strip_holds = set()   # ids of the strip processors that hold
        # Per-note modulation (docs/zynmod.md "Per-note modulation"): the instrument chains' expanders,
        # their synths' per-voice targets
        self.mpe_targets = {}       # (proc_id, name) => MPETargetController
        self.mpe_bases = {}         # (proc_id, name) => a per-voice target's base (stored)
        self._mpe_sig = ()          # the per-voice targets' synths' MPE routing (poll_renderer follows it)
        self._r_exp = {}            # chain id => (expander slot, chain id, (voices, legato, input, bend range,
                                    #   master bend range, send the ranges))
        self._mpe_devices = {}      # chain id => MPEDevice: a MIDI-out chain's per-voice targets' owner
        self._r_zm_exp = {}         # ZM proc id => the expander slot its voices follow
        self._r_note_ends = {}      # chain id => (engine, expander slot): an engine posting its note ends there
        self._r_rings = {}          # ("x" | "m", slot) => (ring address, mode): the router output rings attached
        self._r_mtargets = {}       # (proc_id, symbol) => (slot, config, zctrl): per-voice targets
        self._r_ntargets = {}       # (proc_id, symbol) => (slot, config, zctrl): per-voice parameter targets (N3: a
                                    #   CLAP synth's per-note modulatable parameters, PARAM records in its note ring)
        self._r_xrefused = {}       # chain id => why its expander isn't made (a loop)
        self._r_x_missing = {}      # chain id => (add_expander's error, attempts): wanted, not made (retried)
        self._r_extra_targets = frozenset()  # JACK clients the renderer feeds besides its CV targets (synths)
        self.renderer_expander_routes = ()   # (instrument chain id, expander input, output) for autoconnect

    # --------------------------------------------------------------------------
    # Sources
    # --------------------------------------------------------------------------

    def register_source(self, source):
        """Register a source (an engine's lane: ModulationSource with push()); replaces one with the same id"""
        with self.lock:
            sources = dict(self.sources)
            sources[source.id] = source
            self._set_sources(sources)
        return source

    def unregister_source(self, source_id, remove_bindings=False):
        """Remove a source. Its bindings stay (dormant until a source with the same id comes
        back, e.g. an engine restarting), unless remove_bindings"""
        with self.lock:
            if source_id in self.sources:
                sources = dict(self.sources)
                del sources[source_id]
                self._set_sources(sources)
            if remove_bindings:
                self._set_bindings(tuple(b for b in self.bindings if b.source_id != source_id))

    def _set_sources(self, sources):
        gone = [s for sid, s in self.sources.items() if sources.get(sid) is not s]
        self.sources = sources
        self._name_sources(sources)
        for source in gone:
            self._mark_bound(source, False)
        self._update_bound()
        self._sync_renderer()
        self._changed()

    def _update_bound(self):
        """Each source's bound flag after a change of the sources or the bindings (lock held)"""
        ids = {b.source_id for b in self.bindings}
        for source in self.sources.values():
            self._mark_bound(source, source.id in ids)

    @staticmethod
    def _mark_bound(source, bound):
        if source.bound == bound:
            return
        source.bound = bound
        if source.on_bound is not None:
            try:
                source.on_bound(source)
            except Exception as e:
                logging.warning(f"Modulation source {source.id}: on_bound => {e}")

    def watch_sources(self, seconds=WATCH_TIME):
        """A UI shows the sources' values (any thread): sources read only while bound are read
        for the next seconds too (sources_watched)"""
        self.watched_until = max(self.watched_until, monotonic() + seconds)

    def sources_watched(self, now=None):
        return (monotonic() if now is None else now) < self.watched_until

    def get_source(self, source_id):
        return self.sources.get(source_id)

    def processor_labels(self):
        """processor id => its unambiguous label (processor_labels): the chain manager's
        processors, else the sources' owners"""
        try:
            procs = dict(self.state_manager.chain_manager.processors)
        except AttributeError:
            procs = {}
        for s in list(self.sources.values()):
            owner = getattr(s, "owner", None)
            pid = getattr(owner, "id", None)
            if pid is not None and pid not in procs:
                procs[pid] = owner
        return processor_labels(procs)

    def refresh_source_names(self):
        """Name the sources with a short name after their processor again (processors added,
        removed, a preset loaded): a UI calls it before it lists them"""
        with self.lock:
            self._name_sources(self.sources)

    def _name_sources(self, sources):
        """A source with a short name (a plugin's port, a lane) is named "<processor label>:
        <short name>": two AMS LFOs' "Sine" outputs are "AMS LFO: Sine" and "AMS LFO 2: Sine".
        Its id stays (stored in snapshots and ZS3s)"""
        named = [s for s in sources.values() if getattr(s, "short_name", None) and getattr(s, "owner", None) is not None]
        if not named:
            return
        try:
            labels = self.processor_labels()
        except Exception as e:
            logging.debug(f"Modulation: no processor labels => {e}")
            return
        for s in named:
            label = labels.get(getattr(s.owner, "id", None))
            s.name = f"{label}: {s.short_name}" if label else s.short_name

    def get_sources(self):
        """Info dicts of all sources (for a UI's source list)"""
        return [s.get_info() for s in self.sources.values()]

    # MIDI to the ZM modulators (zynthian_engine_zynmod_modulators): the state manager's MIDI thread
    # passes the channel events it reads (zynmidi) while there are listeners

    def add_midi_listener(self, key, fn):
        """fn(key, izmip, evtype, chan, data1, data2, device_uid) for each channel event; device_uid:
        a callable giving the event's MIDI input uid. Replaces key's listener"""
        with self.lock:
            self.midi_listeners = tuple(l for l in self.midi_listeners if l[0] is not key) + ((key, fn),)

    def remove_midi_listener(self, key):
        with self.lock:
            self.midi_listeners = tuple(l for l in self.midi_listeners if l[0] is not key)

    def midi_event(self, izmip, evtype, chan, data1, data2):
        """A channel event (status high nibble evtype 0x8..0xE, chan 0..15) from the MIDI thread"""
        uid = []

        def device_uid():
            if not uid:
                uid.append(self._device_uid(izmip))
            return uid[0]
        for key, fn in self.midi_listeners:
            try:
                fn(key, izmip, evtype, chan, data1, data2, device_uid)
            except Exception as e:
                logging.warning(f"Modulation MIDI listener {key}: {e}")

    # New ZM modulators from the modulation UI (docs/modulation.md "ZM modulators"): in the current
    # modulation chain, or in a new one

    def add_modulator(self, kind, chain_id=None, params=None):
        """A new ZM modulator (kind: LFO, Random, CC, Note) with controller values params, in chain_id
        or the current modulation chain (a new one without). Its processor, None"""
        try:
            cm = self.state_manager.chain_manager
        except AttributeError:
            return None
        return cm.add_zm_modulator(kind, chain_id=chain_id, params=params)

    def midi_cc_source(self, cc, chan=None, device=None):
        """The source id of a ZM MIDI CC modulator for (cc, chan, device): an existing one's, or a new
        one's in the current modulation chain (MIDI CC learn). None if it can't be made"""
        for source in list(self.sources.values()):
            model = getattr(source, "model", None)
            if getattr(source, "kind", "") == "zm_cc" and model is not None and \
                    (model.cc, model.chan, model.device) == (cc, chan, device):
                return source.id
        params = {"cc": cc, "channel": 0 if chan is None else chan + 1}
        proc = self.add_modulator("CC", params=params)
        if proc is None:
            return None
        if device is not None:
            try:
                proc.engine.set_device(proc, device)
            except Exception as e:
                logging.warning(f"MIDI CC modulator: can't set the device => {e}")
        sources = getattr(proc, "zm_sources", None)
        return sources[0].id if sources else None

    @staticmethod
    def _device_uid(izmip):
        try:
            import zynautoconnect
            return zynautoconnect.get_midi_in_uid(izmip)
        except Exception:
            return ""

    # --------------------------------------------------------------------------
    # Bindings
    # --------------------------------------------------------------------------

    def _processor(self, proc_id):
        try:
            proc = self.state_manager.chain_manager.processors.get(proc_id)
        except AttributeError:
            return None
        if proc is None:
            cid = mpe_device_chain_id(proc_id)
            if cid is not None:
                return self.mpe_device(self._chains().get(cid))
        return proc

    def mpe_device(self, chain):
        """A MIDI-out chain's MPE device (its per-voice targets' owner), None for other chains"""
        is_out = getattr(chain, "is_midi_out", None)
        try:
            if chain is None or not callable(is_out) or not is_out():
                return None
        except Exception:
            return None
        dev = self._mpe_devices.get(chain.chain_id)
        if dev is None or dev.chain is not chain:
            dev = self._mpe_devices[chain.chain_id] = MPEDevice(chain)
        return dev

    def remove_mpe_device(self, chain_id):
        """A chain was removed: its MPE device's per-voice targets, bases and bindings go"""
        self._mpe_devices.pop(chain_id, None)
        self.remove_processor(mpe_device_id(chain_id))

    def per_note_processor(self, chain):
        """What a chain's expander plays: its synth, a MIDI-out chain's MPE device, None"""
        if chain is None:
            return None
        if getattr(chain, "synth_slots", None) and chain.synth_slots[0]:
            return chain.synth_slots[0][0]
        return self.mpe_device(chain)

    def _resolve(self, proc_id, symbol):
        if is_cv_symbol(symbol):
            return self.cv_target(proc_id, symbol[len(CV_PREFIX):])
        if is_mpe_symbol(symbol):
            return self.mpe_target(proc_id, symbol[len(MPE_PREFIX):])
        processor = self._processor(proc_id)
        if processor is None:
            return None
        return processor.controllers_dict.get(symbol)

    # Modulation chains (docs/modulation.md "Modulation chains"): a source owned by a processor of
    # a modulation chain is scaled by the chain's strip (MM): the binding's effective depth is its
    # depth x the strip's amount; while the strip holds, the binding is left out (the target back
    # at its base). Sources of other chains, and those without a processor, are unaffected.

    def source_strip(self, source):
        """The modulation strip (MM processor) of the chain that owns a source, or None"""
        proc = getattr(source, "owner", None)
        if proc is None and isinstance(source, PortSource):
            proc = self._processor(source.proc)
        chain = getattr(proc, "chain", None)
        return getattr(chain, "modulation_proc", None)

    def source_scale(self, source):
        """A source's factor on its bindings' depth: its modulation chain's amount (1.0 outside
        one), None while that chain holds"""
        from zyngine.zynthian_engine_modulation_strip import strip_scale
        return strip_scale(self.source_strip(source))

    def effective_depth(self, binding):
        """A binding's depth x the amount of its source's modulation chain (a "modulate" one: a
        "set" binding's depth is only its direction, the amount leaves it alone); None while held"""
        scale = self.source_scale(self.sources.get(binding.source_id))
        return None if scale is None else self._scaled_depth(binding, scale)

    @staticmethod
    def _scaled_depth(binding, scale):
        if scale is None:
            return 0.0
        return binding.depth if binding.mode == "set" else binding.depth * scale

    def is_held(self, binding):
        """True while the modulation chain of the binding's source holds (the binding suspended)"""
        return self.source_scale(self.sources.get(binding.source_id)) is None

    def strip_changed(self, strip):
        """A modulation strip's amount or hold changed (or a strip came or went: strip None).
        Hold: the renderer gets a new table (the held bindings out or back in), the tick drops or
        takes them on its next run. Amount: the renderer's depths through its fast path (atomic, no
        new table), the tick reads it on its next run."""
        with self.lock:
            # the strips that hold (those of the sources' chains, and this one)
            strips = [self.source_strip(source) for source in self.sources.values()] + [strip]
            holds = {mm.id for mm in strips if mm is not None and getattr(mm, "strip_hold", False)}
            if holds != self._strip_holds or strip is None:
                self._strip_holds = holds
                self._sync_renderer()
                self._changed()     # (bindings held or back: their state)
            else:
                r = self.renderer
                if r is not None:
                    for key, (slot, _) in list(self._r_bindings.items()):
                        source = self.sources.get(key[0])
                        if self.source_strip(source) is not strip:
                            continue
                        b = next((x for x in self.bindings if (x.source_id, x.proc_id, x.symbol) == key), None)
                        depth = self.effective_depth(b) if b is not None else None
                        if depth is not None:
                            r.set_depth(slot, depth)
        if self.bindings:
            self.wake.set()

    def modulator_moved(self, processor):
        """A modulator moved to another chain (chain_manager.move_modulator; docs/modulation.md
        "Moving a modulator"): its sources and bindings stay (the same processor and ids), their
        strip may have changed (a modulation chain's amount and hold, none in an instrument chain)
        and so may the MIDI its ZM modulators read (the new chain's zmop): the renderer's
        configuration again, the views rebuild (the generation)"""
        with self.lock:
            strips = [self.source_strip(source) for source in self.sources.values()]
            self._strip_holds = {mm.id for mm in strips if mm is not None and getattr(mm, "strip_hold", False)}
            self._sync_renderer()
            self._changed()
        if self.bindings:
            self.wake.set()

    def chain_activity(self, chain):
        """A modulation chain's activity for its strip's meter, as a mixer strip's after its fader:
        the largest |value| of the bound sources its processors own (those that modulate something;
        the renderer's monitor for CV outputs, the latest value for Python ones) x the strip's
        amount; 0.0 while it holds or without values"""
        procs = set(id(p) for p in chain.get_processors()) if chain is not None else set()
        scale = 1.0
        mm = getattr(chain, "modulation_proc", None)
        if mm is not None:
            from zyngine.zynthian_engine_modulation_strip import strip_scale
            scale = strip_scale(mm)
            if scale is None:
                return 0.0
        level = 0.0
        for source in list(self.sources.values()):
            if not source.bound:
                continue
            proc = getattr(source, "owner", None)
            if proc is None and isinstance(source, PortSource):
                proc = self._processor(source.proc)
            if id(proc) not in procs:
                continue
            try:
                value = source.get_value(monotonic())
            except Exception:
                value = None
            if value is None:
                continue
            try:
                level = max(level, min(1.0, abs(float(value))))
            except (TypeError, ValueError):
                pass
        return level * scale

    def add_binding(self, source_id, target, depth=0.5, mode="modulate", curve="linear", lo=0.0, hi=1.0):
        """Bind a source to a target controller: a zctrl, or (processor id, symbol).
        Replaces a binding of the same source to the same target. Returns the binding, or None
        when the target doesn't support modulation (its engine doesn't send get_send_value())."""
        if isinstance(target, (tuple, list)):
            proc_id, symbol = target
            zctrl = self._resolve(proc_id, symbol)
        else:
            zctrl = target
            proc_id, symbol = zctrl.processor.id, zctrl.symbol
        if zctrl is not None and not zctrl.supports_modulation():
            self.last_refusal = "needs the modulation renderer (zynmod)" if is_cv_symbol(symbol) else \
                "doesn't support modulation"
            logging.warning(f"Controller {proc_id}/{symbol} {self.last_refusal}")
            return None
        source = self.sources.get(source_id)
        if source is not None and zctrl is not None:
            reason = self.binding_refusal(source, zctrl)
            if reason:
                self.last_refusal = reason
                logging.warning(f"Modulation {source_id} => {proc_id}/{symbol} refused: {reason}")
                return None
        self.last_refusal = ""
        binding = ModulationBinding(source_id, proc_id, symbol, depth, mode, curve, lo, hi,
                                    EXPRESSION_REDUCE.get(getattr(source, "output", None), "last")
                                    if self._zm_proc(source) is not None else "last")
        with self.lock:
            bindings = [b for b in self.bindings
                        if not (b.source_id == source_id and b.proc_id == binding.proc_id and b.symbol == symbol)]
            bindings.append(binding)
            self._set_bindings(tuple(bindings))
        return binding

    def remove_binding(self, binding):
        with self.lock:
            self._set_bindings(tuple(b for b in self.bindings if b is not binding))

    def remove_bindings(self, target=None, source_id=None):
        """Remove the bindings of a target (zctrl or (processor id, symbol)) and/or of a source"""
        key = self._key(target) if target is not None else None
        with self.lock:
            self._set_bindings(tuple(b for b in self.bindings
                                     if not ((key is None or (b.proc_id, b.symbol) == key)
                                             and (source_id is None or b.source_id == source_id))))

    def remove_processor(self, proc_id):
        """A processor was removed: its bindings go (its id may be reused), its sources (a port
        source with its bindings) and its CV targets"""
        with self.lock:
            for key in [k for k in self.cv_targets if k[0] == proc_id]:
                del self.cv_targets[key]
            for key in [k for k in self.cv_bases if k[0] == proc_id]:
                del self.cv_bases[key]
            for d in (self.mpe_targets, self.mpe_bases):
                for key in [k for k in d if k[0] == proc_id]:
                    del d[key]
            self._set_bindings(tuple(b for b in self.bindings if b.proc_id != proc_id))
            for sid, source in list(self.sources.items()):
                owner = getattr(source, "owner", None)
                if isinstance(source, PortSource) and source.proc == proc_id:
                    self.unregister_source(sid, remove_bindings=True)
                elif owner is not None and getattr(owner, "id", None) == proc_id:
                    self.unregister_source(sid, remove_bindings=source.drop_bindings_with_owner)

    def reset(self):
        """Remove all bindings (a snapshot load); the sources stay with their owners"""
        with self.lock:
            self._set_bindings(())
            self.cv_targets.clear()
            self.cv_bases.clear()
            self.mpe_targets.clear()
            self.mpe_bases.clear()

    @staticmethod
    def _key(target):
        if isinstance(target, (tuple, list)):
            return int(target[0]), target[1]
        return target.processor.id, target.symbol

    def get_bindings(self, target=None, chain_id=None):
        """The bindings, of a target (zctrl or (processor id, symbol)) or of a chain's processors"""
        bindings = self.bindings
        if target is not None:
            key = self._key(target)
            return [b for b in bindings if (b.proc_id, b.symbol) == key]
        if chain_id is not None:
            return [b for b in bindings if getattr(self._processor(b.proc_id), "chain_id", None) == chain_id]
        return list(bindings)

    # The binding model for views (docs/modulation.md "The binding model", the matrix, the chain
    # pane; zyngui/zynthian_mod_graph.py): how each binding is evaluated, and a change signal

    def add_listener(self, fn):
        """fn(manager) after each change of the bindings' structure (generation): bindings,
        sources, a modulation chain's hold, the renderer's paths. Called with the manager's lock
        held, from any thread: only flag or queue there"""
        with self.lock:
            if fn not in self.listeners:
                self.listeners = self.listeners + (fn,)

    def remove_listener(self, fn):
        with self.lock:
            self.listeners = tuple(f for f in self.listeners if f != fn)

    def _changed(self):
        """A structural change (lock held): the generation moves on, the listeners hear it"""
        self.generation += 1
        for fn in self.listeners:
            try:
                fn(self)
            except Exception as e:
                logging.warning(f"Modulation listener {fn}: {e}")

    def binding_path(self, binding):
        """How a binding is evaluated: (path, latency, reason), from the renderer's configuration
        (the same that decides a ring target's order edge or +P):

        - path: PATH_CV (a CV output to a CV input, the renderer), PATH_RING (to a jalv controller
          through its automation ring, the renderer), PATH_PARAM (to a ZM modulator's controller,
          a cascade in the renderer), PATH_TICK (the tick: a Python source, or a ZM modulator the
          renderer computes driving a controller it can't write: the monitor's value);
        - latency: LATENCY_EXACT, LATENCY_PERIOD (+P: a ring target without the order edge),
          LATENCY_TICK; "" when the binding can't run (refused: a loop, no renderer, a target that
          can't take its source, a second writer);
        - reason: why it is refused, or why it is one period late; "" otherwise.

        The renderer's sources: CV outputs (native) and, while it runs, the ZM modulators' outputs
        (rendered). A held or dormant binding (its source away) gets the path it would take: its
        state is the view's (zynthian_mod_graph)."""
        source = self.sources.get(binding.source_id)
        native = bool(getattr(source, "native", False))
        rendered = self._is_rendered(source)
        key = (binding.source_id, binding.proc_id, binding.symbol)
        running = self.renderer_running()
        if is_mpe_symbol(binding.symbol):
            if key in self._r_bindings:
                return PATH_MPE, LATENCY_EXACT, ""
            if source is not None and not native and not rendered:
                if not running and self._zm_proc(source) is not None:
                    return PATH_MPE, "", "needs the modulation renderer (zynmod)"
                return PATH_MPE, "", "a per-voice (MPE) target takes the renderer's sources only"
            if not running:
                return PATH_MPE, "", "needs the modulation renderer (zynmod)"
            chain = getattr(self._processor(binding.proc_id), "chain", None)
            if self.expander_of(getattr(chain, "chain_id", None)) is None:
                return PATH_MPE, "", "per-note modulation is off on its chain"
            if key in self._r_loops:
                return PATH_MPE, "", self._r_loops[key]
            return PATH_MPE, LATENCY_EXACT, ""
        entry = self._r_bindings.get(key)
        if entry is not None and any(entry[1][7] == t[0] for t in self._r_ntargets.values()):
            # (a CLAP synth's per-note parameter, per voice through the expander's note ring: N3)
            return PATH_MPE, LATENCY_EXACT, ""
        if is_cv_symbol(binding.symbol):
            if key in self._r_bindings:
                return PATH_CV, LATENCY_EXACT, ""
            if key in self._r_loops:
                return PATH_CV, "", self._r_loops[key]
            if source is not None and not native and not rendered:
                if not running and self._zm_proc(source) is not None:
                    return PATH_CV, "", "needs the modulation renderer (zynmod)"
                return PATH_CV, "", "a CV input can be modulated by CV outputs and ZM modulators only"
            if not running:
                return PATH_CV, "", "needs the modulation renderer (zynmod)"
            return PATH_CV, LATENCY_EXACT, ""
        zctrl = self._resolve(binding.proc_id, binding.symbol)
        if (binding.proc_id, binding.symbol) in self._r_ptargets or (zctrl is not None and self._zm_param_target(zctrl)):
            # a ZM modulator's controller the renderer computes
            if key in self._r_loops:
                return PATH_PARAM, "", self._r_loops[key]
            if native or rendered:
                if key not in self._r_bindings and self._target_sources(key[1:], False):
                    return PATH_PARAM, "", ("a Lua Source lane modulates this controller too "
                                            "(one writer per controller)")
                return PATH_PARAM, LATENCY_EXACT, ""
            if self._target_sources(key[1:], True):
                return PATH_TICK, "", "the renderer drives this controller (one writer per controller)"
            return PATH_TICK, LATENCY_TICK, ""
        if native or rendered:
            if native and not running:
                return PATH_RING, "", "needs the modulation renderer (zynmod)"
            if native and getattr(source, "kind", "") != "cv":
                return PATH_RING, "", "control outputs as sources come in a later version"
            engine = self._ring_engine(zctrl)
            if engine is None:
                if rendered:
                    # the tick drives it with the renderer's monitor value
                    return PATH_TICK, LATENCY_TICK, ""
                if zctrl is not None:
                    return PATH_RING, "", "this controller can't take a CV source (its engine has no automation ring)"
            if key not in self._r_bindings and self._target_sources(key[1:], False):
                return PATH_RING, "", "a Lua Source lane or another Python source modulates this controller too (one writer per controller)"
            edge = self._r_edges.get(id(engine)) if engine is not None else None
            if edge is None and engine is not None:
                # (not configured: held, or before the next configuration) as it would be
                port = engine.timed_automation_order_port() if hasattr(engine, "timed_automation_order_port") else None
                if not port:
                    return PATH_RING, LATENCY_PERIOD, "its jalv has no order port: one period later"
            if edge is False:
                return PATH_RING, LATENCY_PERIOD, self._r_edge_reasons.get(id(engine), "no order edge: one period later")
            return PATH_RING, LATENCY_EXACT, ""
        if (binding.proc_id, binding.symbol) in self._r_owned:
            return PATH_TICK, "", "the renderer drives this controller (one writer per controller)"
        return PATH_TICK, LATENCY_TICK, ""

    def is_modulated(self, zctrl):
        """True if zctrl has a "modulate" binding (for a UI indicator)"""
        key = self._key(zctrl)
        return any((b.proc_id, b.symbol) == key and b.mode == "modulate" for b in self.bindings)

    def get_effective_value(self, zctrl):
        """The value the engine gets now: base + modulation (for a UI indicator)"""
        if zctrl.mod_offset is None:
            return zctrl.value
        return zctrl.get_modulated_value(zctrl.mod_offset)

    def get_info(self, zctrl):
        """A controller's modulation for a UI: base, effective value, its bindings"""
        return {
            "modulated": zctrl.mod_offset is not None,
            "supported": zctrl.supports_modulation(),
            "base": zctrl.value,
            "effective": self.get_effective_value(zctrl),
            "bindings": [b.get_state() for b in self.get_bindings(zctrl)]
        }

    def set_binding_depth(self, binding, depth):
        """A binding's depth (-1..1): the renderer's at once (its fast path). Returns it"""
        with self.lock:
            binding.depth = max(-1.0, min(1.0, float(depth)))
            entry = self._r_bindings.get((binding.source_id, binding.proc_id, binding.symbol))
            depth = self.effective_depth(binding)
            if entry is not None and self.renderer is not None and depth is not None:
                self.renderer.set_depth(entry[0], depth)
        return binding.depth

    def set_binding_reduce(self, binding, reduce):
        """A binding's reduction of a poly source for a mono target ("last", "max", "sum"; docs/zynmod.md
        "MPE expander"): the renderer's at its next table. Returns it"""
        with self.lock:
            binding.reduce = reduce if reduce in REDUCTIONS else "last"
            self._sync_renderer()
            self._changed()
        return binding.reduce

    def _set_bindings(self, bindings):
        self.bindings = bindings
        self._update_bound()
        self._sync_renderer()
        self._changed()
        if bindings:
            self._start()
        else:
            self.wake.set()

    # --------------------------------------------------------------------------
    # State (ZS3s and snapshots, docs/modulation.md "Storage")
    # --------------------------------------------------------------------------

    def get_state(self, proc_ids=None):
        """{"bindings": [state, ...]} (and "cv_bases": the CV inputs' bases), of the processors in
        proc_ids only, if given. No sources: their owners (processors) bring them back"""
        bindings = [b.get_state() for b in self.bindings if proc_ids is None or b.proc_id in proc_ids]
        state = {"bindings": bindings}
        cv_bases = {f"{pid}:{port}": value for (pid, port), value in self.cv_bases.items()
                    if proc_ids is None or pid in proc_ids}
        if cv_bases:
            state["cv_bases"] = cv_bases
        mpe_bases = {f"{pid}:{name}": value for (pid, name), value in self.mpe_bases.items()
                     if proc_ids is None or pid in proc_ids}
        if mpe_bases:
            state["mpe_bases"] = mpe_bases
        return state

    @staticmethod
    def legacy_source_ids(state):
        """The ids of the built-in LFO and MIDI CC sources an older state's "sources" key holds
        (dropped in M2, no migration: their bindings go)"""
        sources = state.get("sources") if isinstance(state, dict) else None
        if not isinstance(sources, dict):
            return set()
        return {sid for sid, s in sources.items() if isinstance(s, dict) and s.get("type") in LEGACY_SOURCE_TYPES}

    def set_state(self, state, restored=None):
        """Restore from get_state(): the bindings of the targets for which restored(proc_id) is True
        (default: all) are replaced by the state's. An older state's "sources" key is ignored; its
        bindings to the built-in LFOs and MIDI CCs are dropped (one log line)"""
        if not state:
            return
        legacy = self.legacy_source_ids(state)
        dropped = 0
        with self.lock:
            keep = [b for b in self.bindings if restored is not None and not restored(b.proc_id)]
            for bstate in state.get("bindings", []):
                try:
                    binding = ModulationBinding.from_state(bstate)
                except Exception as e:
                    logging.warning(f"Can't restore modulation binding {bstate} => {e}")
                    continue
                if restored is not None and not restored(binding.proc_id):
                    continue
                if binding.source_id in legacy:
                    dropped += 1
                    continue
                # (CV and per-voice targets are kept without the renderer too: dormant, stored again)
                zctrl = self._resolve(binding.proc_id, binding.symbol)
                if zctrl is not None and not is_pseudo_symbol(binding.symbol) and not zctrl.supports_modulation():
                    logging.warning(f"Controller {binding.proc_id}/{binding.symbol} doesn't support modulation")
                    continue
                keep.append(binding)
            for key, value in state.get("cv_bases", {}).items():
                try:
                    pid, port = str(key).split(":", 1)
                    pid = int(pid)
                    if restored is not None and not restored(pid):
                        continue
                    self.set_cv_base(pid, port, float(value))
                except Exception as e:
                    logging.warning(f"Can't restore the base of CV input {key} => {e}")
            for key, value in state.get("mpe_bases", {}).items():
                try:
                    pid, name = str(key).split(":", 1)
                    pid = int(pid)
                    if (restored is None or restored(pid)) and name in MPE_TARGETS:
                        self.set_mpe_base(pid, name, float(value))
                except Exception as e:
                    logging.warning(f"Can't restore the base of MPE target {key} => {e}")
            self._set_bindings(tuple(keep))
        if dropped:
            logging.info(f"Modulation: {dropped} binding(s) to the former built-in LFO / MIDI CC sources dropped "
                         "(use ZM modulators in a modulation chain)")
        self.refresh_port_sources()

    @staticmethod
    def remap_state(state, proc_map):
        """A state's processor references through proc_map (old id => new id, keys as str or
        int): bindings of processors not in the map are dropped; sources named after a
        processor ("proc:<id>:...", "zm:<id>:...") follow; bindings to the former built-in
        sources go"""
        def new_id(pid):
            for key in (pid, str(pid)):
                if key in proc_map:
                    return proc_map[key]
            try:
                return proc_map.get(int(pid))
            except (TypeError, ValueError):
                return None

        def remap_source(sid):
            parts = str(sid).split(":", 2)
            if len(parts) == 3 and parts[0] in ("proc", "zm"):
                pid = new_id(parts[1])
                if pid is not None:
                    return f"{parts[0]}:{pid}:{parts[2]}"
            return sid

        legacy = ModulationManager.legacy_source_ids(state)
        bindings = []
        for b in state.get("bindings", []):
            pid = new_id(b["target"][0])
            if pid is None or b.get("source") in legacy:
                continue
            b = dict(b, target=[pid, b["target"][1]], source=remap_source(b["source"]))
            bindings.append(b)
        res = {"bindings": bindings}
        cv_bases = {}
        for key, value in state.get("cv_bases", {}).items():
            pid, _, port = str(key).partition(":")
            pid = new_id(pid)
            if pid is not None:
                cv_bases[f"{pid}:{port}"] = value
        if cv_bases:
            res["cv_bases"] = cv_bases
        mpe_bases = {}
        for key, value in state.get("mpe_bases", {}).items():
            pid, _, name = str(key).partition(":")
            pid = new_id(pid)
            if pid is not None:
                mpe_bases[f"{pid}:{name}"] = value
        if mpe_bases:
            res["mpe_bases"] = mpe_bases
        return res

    # --------------------------------------------------------------------------
    # The native renderer (zynmod, docs/zynmod.md)
    # --------------------------------------------------------------------------

    def start_renderer(self, lib=None, name="zynmod"):
        """Start the renderer's JACK client (state manager start). False without it (no libzynmod,
        no JACK, ZYNTHIAN_MODULATION_RENDERER=0): CV sources and targets aren't offered then"""
        if os.environ.get(RENDERER_ENV, "1") == "0":
            logging.info(f"Modulation renderer off ({RENDERER_ENV}=0)")
            return False
        if self.renderer is not None:
            return True
        try:
            from zynlibs.zynmod import zynmod
            renderer = zynmod.Renderer(lib)
        except Exception as e:
            logging.info(f"No modulation renderer => {e}")
            return False
        if not renderer.start(name):
            return False
        logging.info(f"Modulation renderer running (JACK client {renderer.client_name()})")
        return self.set_renderer(renderer)

    def set_renderer(self, renderer):
        """Use a started renderer (zynmod.Renderer or a test's stand-in)"""
        with self.lock:
            self.renderer = renderer
            self._r_sources, self._r_targets, self._r_bindings = {}, {}, {}
            self._r_loops = {}
            self._r_areas, self._r_rtargets, self._r_edges = {}, {}, {}
            self._r_edge_reasons = {}
            self._r_owned = frozenset()
            self._r_zm, self._r_ptargets, self._r_midi = {}, {}, {}
            self._r_extra_clients = frozenset()
            self._r_tempo = None
            self._r_lane_ring = None
            for engine, slot in getattr(self, "_r_note_ends", {}).values():
                engine.set_note_end_target(None, -1)
            self._r_note_ends = {}
            self._r_exp, self._r_zm_exp, self._r_mtargets, self._r_xrefused = {}, {}, {}, {}
            self._r_ntargets = {}
            self._r_x_missing = {}
            self._r_rings = {}
            self._r_extra_targets = frozenset()
            self._changed()
        self.refresh_port_sources()
        with self.lock:
            self._sync_renderer()
        return True

    def stop_renderer(self):
        with self.lock:
            renderer = self.renderer
            self.renderer = None
            # (zynmod_end gives the ring targets their base and releases them)
            for slot, config, z in list(self._r_rtargets.values()) + list(self._r_ptargets.values()):
                self._disown(z)
            self._r_sources, self._r_targets, self._r_bindings = {}, {}, {}
            self._r_areas, self._r_rtargets, self._r_edges = {}, {}, {}
            self._r_edge_reasons = {}
            self._r_loops = {}
            self._r_owned = frozenset()
            self._r_zm, self._r_ptargets, self._r_midi = {}, {}, {}
            self._r_extra_clients = frozenset()
            self._r_tempo = None
            self._r_lane_ring = None
            for slot, config, z in list(self._r_mtargets.values()):
                z.mod_offset = None
            for engine, slot in self._r_note_ends.values():
                engine.set_note_end_target(None, -1)
            self._r_note_ends = {}
            self._r_exp, self._r_zm_exp, self._r_mtargets, self._r_xrefused = {}, {}, {}, {}
            self._r_ntargets = {}
            self._r_x_missing = {}
            self._r_rings = {}
            self._r_extra_targets = frozenset()
            expander_routes = bool(self.renderer_expander_routes)
            self.renderer_expander_routes = ()
            self._set_chain_expanders({})
            self.renderer_routes = ()
            midi_routes = bool(self.renderer_midi_routes)
            self.renderer_midi_routes = ()
            for s in self.sources.values():
                if getattr(s, "native", False) or getattr(s, "rendered", False):
                    s._value = None
                if getattr(s, "rendered", False):
                    # back to Python's values (M2)
                    s.rendered = False
                    s.poll = None
            self._changed()
            for z in self.cv_targets.values():
                z.mod_offset = None
            if midi_routes or expander_routes:
                self._request_routes(midi=True)
        if renderer is not None:
            try:
                renderer.stop()
            except Exception as e:
                logging.warning(f"Can't stop the modulation renderer => {e}")

    def renderer_running(self):
        r = self.renderer
        try:
            return r is not None and bool(r.running())
        except Exception:
            return False

    def get_renderer_routes(self):
        """(source port, destination port) pairs the renderer needs (autoconnect keeps them): a CV
        source's port => the renderer's cv_in_N, its cv_out_N => a CV target's port, its order_out =>
        the order port of a jalv it writes through the ring (where that closes no loop). No lock: a
        tuple"""
        return self.renderer_routes

    def get_renderer_midi_routes(self):
        """(MIDI spec, the renderer's MIDI input port) pairs (autoconnect resolves the spec to ports:
        ("chain", id): the chain's zmop output (chain.midi_in), ("device", uid): that MIDI input
        device, ("devices", None): all of them). No lock: a tuple"""
        return self.renderer_midi_routes

    def renderer_area_info(self, proc_id):
        """The renderer's view of the automation area of a processor's jalv (zynmod_area_info: edge,
        delay, records, late...), None if it writes none there"""
        proc = self._processor(proc_id)
        entry = self._r_areas.get(id(getattr(proc, "engine", None)))
        r = self.renderer
        if entry is None or r is None:
            return None
        return r.area_info(entry[0])

    def renderer_stats(self):
        r = self.renderer
        return r.stats() if r is not None else None

    # CV inputs as targets

    def _mod_ports(self, proc_id):
        """A processor's modulation ports (engine.get_modulation_ports(), docs/zynmod.md), or None"""
        proc = self._processor(proc_id)
        get = getattr(getattr(proc, "engine", None), "get_modulation_ports", None)
        if not callable(get):
            return None
        try:
            return get()
        except Exception as e:
            logging.warning(f"Can't get the modulation ports of processor {proc_id} => {e}")
            return None

    def _port_info(self, proc_id, kind, symbol):
        for info in (self._mod_ports(proc_id) or {}).get(kind, ()):
            if info.get("symbol") == symbol:
                return info
        return None

    def cv_target(self, proc_id, port):
        """The CV input `port` (symbol) of a processor as a target (a CVTargetController), None if it
        has none"""
        key = (int(proc_id), port)
        z = self.cv_targets.get(key)
        if z is not None:
            return z
        info = self._port_info(key[0], "cv_in", port)
        if info is None:
            return None
        z = cv_target_class()(self, self._processor(key[0]), info)
        if key in self.cv_bases:
            z._set_value(self.cv_bases[key])
        self.cv_targets[key] = z
        return z

    def cv_targets_of(self, processor):
        """A processor's CV inputs as targets, in port order (while the renderer runs)"""
        if processor is None or not self.renderer_running():
            return []
        out = []
        for info in (self._mod_ports(processor.id) or {}).get("cv_in", ()):
            z = self.cv_target(processor.id, info["symbol"])
            if z is not None:
                z.port = info.get("port") or z.port
                out.append(z)
        return out

    def set_cv_base(self, proc_id, port, value):
        """A CV target's base (a ZS3 recall): kept for its controller, the renderer's at once"""
        key = (int(proc_id), port)
        self.cv_bases[key] = value
        z = self.cv_targets.get(key)
        if z is not None:
            z.set_value(value)

    def _cv_base_changed(self, z):
        key = (z.processor.id if z.processor is not None else None, z.port_symbol)
        self.cv_bases[key] = z.value
        entry = self._r_targets.get(key)
        r = self.renderer
        if entry is not None and r is not None:
            r.set_base(entry[0], z.value)

    # Per-note modulation (docs/zynmod.md "Per-note modulation"): an instrument chain whose synth takes MPE,
    # with the option on, gets an MPE expander in its MIDI path: the renderer gives every note a voice and
    # its member channel, runs the chain's local ZM modulators (LFO, Random, MIDI note, Envelope; a Slew
    # of them) per voice and sends each voice's pitch bend, pressure and CC74 to the synth. LV2 modulators
    # and Lua Sources stay mono; modulation chains are mono and shared.

    def poly_supported(self):
        """True while the renderer can run MPE expanders (else per-note modulation isn't offered)"""
        r = self.renderer
        return r is not None and hasattr(r, "add_expander") and self.renderer_running()

    @staticmethod
    def chain_takes_mpe(chain):
        """An instrument chain whose synth has the MPE flag (zynthian_lv2.is_mpe_engine), or a MIDI-out
        chain (an external MPE device)"""
        is_mpe = getattr(chain, "is_mpe", None)
        try:
            if bool(callable(is_mpe) and chain.is_synth() and is_mpe()):
                return True
            is_out = getattr(chain, "is_midi_out", None)
            return bool(callable(is_out) and is_out())
        except Exception:
            return False

    def _chains(self):
        try:
            return dict(self.state_manager.chain_manager.chains)
        except AttributeError:
            return {}

    def poly_configs(self):
        """{chain id: (chain, voices, legato, input mode, bend range, master bend range, send the bend
        ranges, retrigger a repeated key, notes from MIDI tools follow their parent's lanes)} of the chains with per-note modulation on whose synth takes MPE, and of the MIDI-out
        chains with it (an external device: the bend ranges are sent to it); empty without expander
        support"""
        if not self.poly_supported():
            return {}
        out = {}
        for cid, chain in self._chains().items():
            if not getattr(chain, "per_note", False) or not self.chain_takes_mpe(chain):
                continue
            voices = chain.get_per_note_voices() if hasattr(chain, "get_per_note_voices") else 4
            device = self.mpe_device(chain) is not None
            out[cid] = (chain, int(voices), bool(getattr(chain, "per_note_legato", False)),
                        MPE_INPUT_MODES.get(getattr(chain, "mpe_input_zone", "lower"), "mpe")
                        if getattr(chain, "mpe_input", False) else "plain",
                        float(getattr(chain, "per_note_bend_range", 48)),
                        float(getattr(chain, "per_note_master_bend_range", 2)), device,
                        bool(getattr(chain, "per_note_retrigger", False)),
                        bool(getattr(chain, "per_note_follow_tool_notes", False)),
                        float(getattr(chain, "per_note_release", PER_NOTE_RELEASE)))
        return out

    def tool_notes_source(self, chain):
        """What makes the notes MIDI tools add on the way to a chain (its own MIDI tools, the chains feeding it and
        theirs): "zm_arp" when only tools that know their notes' parents do (ZM Arp; Anton as its chain's first MIDI
        tool with its note ring: it reads the chain's zmop ring, N2, so its parents are zynthian's ids): "follow the
        original note's lanes" works; "lv2" when another MIDI tool does (an LV2 tool's notes have no parent: rest
        values), None without MIDI tools on the way"""
        kinds = set()
        seen = set()

        def exact(proc, first):
            code = getattr(proc, "eng_code", None) or ""
            if code == "ZA":
                return True
            if code[:2] == "AT" and first:
                get = getattr(getattr(proc, "engine", None), "output_ring", None)
                return bool(callable(get) and get())
            return False

        def walk(c):
            if c is None or id(c) in seen:
                return
            seen.add(id(c))
            for i, slot in enumerate(getattr(c, "midi_slots", None) or ()):
                for proc in slot:
                    kinds.add("zm_arp" if exact(proc, i == 0) else "lv2")
            cid = getattr(c, "chain_id", None)
            for other in self._chains().values():
                if other is not c and cid in (getattr(other, "midi_out", None) or ()):
                    walk(other)

        walk(chain)
        if "lv2" in kinds:
            return "lv2"
        return "zm_arp" if kinds else None

    def expander_of(self, chain_id):
        """The chain id when its expander runs (per-note modulation), else None"""
        return chain_id if chain_id is not None and chain_id in self._r_exp else None

    def expander_info(self, chain_id):
        """The renderer's view of a chain's expander (zynmod_expander_info), None"""
        entry = self._r_exp.get(chain_id)
        r = self.renderer
        if entry is None or r is None or not hasattr(r, "expander_info"):
            return None
        return r.expander_info(entry[0])

    def poly_refusal(self, chain_id):
        """Why a chain's per-note modulation isn't running ("" when it is or isn't asked for)"""
        chain = self._chains().get(chain_id)
        if chain is None or not getattr(chain, "per_note", False):
            return ""
        if chain_id in self._r_xrefused:
            return self._r_xrefused[chain_id]
        if not self.poly_supported():
            return "needs the modulation renderer (zynmod)"
        if not self.chain_takes_mpe(chain):
            return "its synth has no MPE flag" if getattr(chain, "synth_slots", None) else \
                "needs an MPE synth or a MIDI-out chain"
        return ""

    def per_note_status(self, chain):
        """A chain's per-note state for the UI: "" (not offered or off), "N voices" (running), "not running: why" """
        if chain is None or not getattr(chain, "per_note", False):
            return ""
        cid = getattr(chain, "chain_id", None)
        entry = self._r_exp.get(cid)
        if entry is not None:
            return f"{entry[2][0] if entry[2] else chain.get_per_note_voices()} voices"
        reason = self.poly_refusal(cid)
        return f"not running: {reason}" if reason else "starting"

    def is_poly_source(self, source):
        """True for an output of a ZM modulator (LFO, Random, MIDI note, Envelope; a Slew whose input is
        per voice) of a chain whose expander runs: per-voice values"""
        proc = self._zm_proc(source)
        if proc is None or getattr(getattr(proc, "engine", None), "kind", None) not in POLY_ZM_KINDS + ("Slew",):
            return False
        return proc.id in self._r_zm_exp

    def processor_voices(self, processor):
        """The voices a modulator runs (its chain's expander's), 0: mono"""
        pid = getattr(processor, "id", None)
        if pid not in self._r_zm_exp:
            return 0
        chain = getattr(processor, "chain", None)
        entry = self._r_exp.get(getattr(chain, "chain_id", None))
        return int(entry[2][0]) if entry is not None and entry[2] else 0

    def poly_changed(self, *args):
        """A chain's per-note settings or an instrument chain's MPE flag changed: the renderer's
        configuration again"""
        with self.lock:
            self._sync_renderer()
            self._changed()
            if self._r_exp:
                # (the tick's renderer polls run its gc: an expander's output newly connected, a device
                # replugged, gets its setup again; also without bindings)
                self._start()

    def mpe_target(self, proc_id, name):
        """A per-voice target ("pitch", "pressure", "timbre") of a processor (MPETargetController),
        None for an unknown name or processor"""
        if name not in MPE_TARGETS:
            return None
        key = (int(proc_id), name)
        z = self.mpe_targets.get(key)
        if z is not None:
            return z if MPE_TARGETS[name][2] is not None or mpe_target_offered(z.processor, name) else None
        proc = self._processor(key[0])
        if proc is None or not mpe_target_offered(proc, name):
            return None
        z = mpe_target_class()(self, proc, name)
        if key in self.mpe_bases:
            z._set_value(self.mpe_bases[key])
        self.mpe_targets[key] = z
        return z

    def mpe_targets_of(self, processor):
        """A synth's per-voice targets while an expander runs in its chain's MIDI path"""
        chain = getattr(processor, "chain", None)
        if processor is None or chain is None or self.expander_of(getattr(chain, "chain_id", None)) is None:
            return []
        if self.per_note_processor(chain) is not processor:
            return []
        return [z for z in (self.mpe_target(processor.id, name) for name in MPE_TARGETS) if z is not None]

    def mpe_cc_refusal(self, z):
        """Why an extra CC target can't run ("" if it can): its number is timbre's (74), or an
        earlier extra CC of the synth has it already (that one runs)"""
        if MPE_TARGETS.get(getattr(z, "mpe_name", None), (None,) * 3)[2] is not None:
            return ""
        cc = z.mpe_cc
        if cc is None:
            return f"the synth has no port mpe_{z.mpe_name}_number"
        if cc == MPE_TIMBRE_CC:
            return f"its CC number is {cc}: MPE timbre's"
        for name in MPE_TARGETS:
            if name == z.mpe_name:
                break
            if MPE_TARGETS[name][2] is None and mpe_cc_number(z.processor, name) == cc:
                return f"{MPE_TARGETS[name][0]} has its CC number ({cc}) already"
        return ""

    def _mpe_routing_changed(self):
        """A synth's MPE routing ports changed (docs/modulation.md "The synth's MPE routing"): an
        extra CC's number (its expander target again) or a destination (the targets' names)"""
        procs = {z.processor.id: z.processor for z in list(self.mpe_targets.values()) if z.processor is not None}
        sig = tuple((pid, mpe_routing_signature(p)) for pid, p in sorted(procs.items()))
        if sig == self._mpe_sig:
            return False
        self._mpe_sig = sig
        return True

    def set_mpe_base(self, proc_id, name, value):
        key = (int(proc_id), name)
        self.mpe_bases[key] = value
        z = self.mpe_targets.get(key)
        if z is not None:
            z.set_value(value)

    def _mpe_base_changed(self, z):
        key = (z.processor.id if z.processor is not None else None, z.mpe_name)
        self.mpe_bases[key] = z.value
        entry = self._r_mtargets.get((key[0], z.symbol))
        r = self.renderer
        if entry is not None and r is not None:
            r.set_base(entry[0], z.value)

    def _forget_target_bindings(self, tkey, tslot):
        """The renderer's bindings to target slot tslot (zynmod removed them with it): forgotten. By the slot, as a
        controller may have a ring target and a per-voice parameter target at once (mono and per-voice sources)"""
        for key in [k for k, (slot, config) in self._r_bindings.items() if (k[1], k[2]) == tkey and config[7] == tslot]:
            del self._r_bindings[key]

    def _set_chain_expanders(self, active):
        """The instrument chains' expander (chain.set_mpe_expander): init_MPE leaves the zone to it while
        it runs, the zmop passes all channels with MPE controller input. active: {chain id: slot}"""
        for cid, chain in self._chains().items():
            setter = getattr(chain, "set_mpe_expander", None)
            want = active.get(cid)
            if callable(setter) and getattr(chain, "mpe_expander", None) != want:
                try:
                    setter(want)
                except Exception as e:
                    logging.warning(f"Can't set the MPE expander of chain {cid} => {e}")

    def get_renderer_expander_routes(self):
        """(instrument chain id, the expander's MIDI input, its output) for autoconnect: the chain's MIDI
        that fed its synth goes into the input, the output feeds the synth. No lock: a tuple"""
        return self.renderer_expander_routes

    # CV outputs as sources

    def refresh_port_sources(self):
        """While the renderer runs: a PortSource ("cv") for each CV output of the processors; the CV
        sources already there get their owner and range"""
        if not self.renderer_running():
            return
        try:
            procs = list(self.state_manager.chain_manager.processors.items())
        except AttributeError:
            return
        with self.lock:
            sources = dict(self.sources)
            changed = False
            for pid, proc in procs:
                for info in (self._mod_ports(pid) or {}).get("cv_out", ()):
                    sid = PortSource.make_id(pid, info["symbol"])
                    vmin, vmax = info.get("min"), info.get("max")
                    rng = (vmin, vmax) if vmin is not None and vmax is not None and vmax > vmin else None
                    s = sources.get(sid)
                    if isinstance(s, PortSource) and s.kind == "cv":
                        s.owner = proc
                        s.auto = True
                        if s.range is None and rng is not None and not s.bound:
                            s.range = tuple(rng)
                            s.bipolar = rng[0] < 0 < rng[1]
                        continue
                    if s is not None:
                        continue
                    sources[sid] = PortSource(sid, "cv", pid, info["symbol"], rng, name=info.get("name"),
                                              owner=proc, auto=True)
                    changed = True
            if changed:
                self._set_sources(sources)
            else:
                self._name_sources(self.sources)

    @staticmethod
    def _is_cv_source(source):
        return isinstance(source, PortSource) and source.kind == "cv"

    # Ring targets (docs/zynmod.md "Phase 2"): a jalv controller with an automation ring, written
    # by the renderer (its own ring, frame-stamped) when a CV source modulates it. One writer per
    # target: a controller the renderer drives takes no Python source (LFO, MIDI CC, lane) and the
    # tick leaves it alone; its base goes to the renderer (renderer_base_changed).

    def _ring_engine(self, zctrl):
        """zctrl's engine if the renderer can write zctrl through the engine's automation ring (a
        jalv with an area, a plain value with a control index), else None"""
        if zctrl is None or getattr(zctrl, "is_cv_target", False):
            return None
        engine = getattr(zctrl, "engine", None)
        if not self._timed_engine(engine):
            return None
        try:
            if engine.timed_automation_fd() < 0 or not engine.timed_target_ok(zctrl) \
                    or not zctrl.supports_modulation():
                return None
        except Exception:
            return None
        return engine

    def _target_sources(self, key, renderer, exclude=None):
        """The ids of the present sources bound to the target key that the renderer reads (CV
        outputs, the ZM modulators it computes: renderer True) or that Python reads (False)"""
        out = []
        for b in self.bindings:
            if (b.proc_id, b.symbol) != key or b.source_id == exclude:
                continue
            source = self.sources.get(b.source_id)
            if source is not None and self._renderer_source(source) == renderer:
                out.append(b.source_id)
        return out

    def _renderer_source(self, source):
        """True if the renderer reads source: a CV output (native) or a ZM output it computes"""
        return bool(getattr(source, "native", False)) or self._is_rendered(source)

    @staticmethod
    def _is_rendered(source):
        return bool(getattr(source, "rendered", False))

    def renderer_owns(self, zctrl):
        """True while the renderer writes zctrl through its engine's ring"""
        try:
            return (zctrl.processor.id, zctrl.symbol) in self._r_owned
        except AttributeError:
            return False

    def renderer_base_changed(self, zctrl):
        """A ring target's or a ZM parameter target's base changed (its engine's
        send_controller_value): the renderer's from the next cycle on, nothing to the engine. False if
        the renderer doesn't drive zctrl"""
        try:
            key = (zctrl.processor.id, zctrl.symbol)
        except AttributeError:
            return False
        entry = self._r_rtargets.get(key) or self._r_ptargets.get(key)
        r = self.renderer
        if entry is None or r is None or entry[2] is not zctrl:
            return False
        r.set_base(entry[0], zctrl.value)
        return True

    def _disown(self, z):
        if getattr(z, "mod_renderer", None) is self:
            z.mod_renderer = None
            z.mod_offset = None
            z.mod_limits = (0.0, 1.0)

    def binding_refusal(self, source, zctrl):
        """Why a source can't be bound to a target ("" when it can):

        - the renderer's sources: CV outputs (native: the renderer only) and, while it runs, the ZM
          modulators' outputs (rendered); its targets: CV inputs, controllers of jalvs with an
          automation ring, the controllers of the ZM modulators it computes (a cascade);
        - CV inputs take the renderer's sources only, and only while it runs; CV outputs drive the
          renderer's targets only; a rendered ZM output drives other controllers through the tick
          (the monitor's value);
        - one writer per controller: a renderer target takes the renderer's sources or Python's
          (lanes), not both;
        - no loops: a CV binding mustn't close one in the JACK graph (a ring target without the
          order edge is one period later instead), ZM modulators mustn't modulate each other in a
          circle (or themselves)."""
        cv_target = getattr(zctrl, "is_cv_target", False)
        native = getattr(source, "native", False)
        rendered = self._is_rendered(source)
        try:
            key = (zctrl.processor.id, zctrl.symbol)
        except AttributeError:
            key = None
        if getattr(zctrl, "is_mpe_target", False):
            if not (native or rendered):
                return "a per-voice (MPE) target takes the renderer's sources only (ZM modulators, CV outputs)"
            if not self.renderer_running():
                return "needs the modulation renderer (zynmod)"
            if native and source.kind != "cv":
                return "control outputs as sources come in a later version"
            chain = getattr(zctrl.processor, "chain", None)
            if self.expander_of(getattr(chain, "chain_id", None)) is None:
                return "per-note modulation is off on this chain (chain options)"
            sp = self._zm_proc(source)
            if (sp is not None and getattr(source, "output", None) in EXPRESSION_OUTPUTS
                    and getattr(sp, "chain", None) is chain):
                return ("the incoming bend, pressure and timbre reach this synth already (its own MPE routing): "
                        "use them for targets outside the synth")
            return ""
        zm_target = self._zm_param_target(zctrl) if not cv_target else None
        if not (cv_target or native or rendered):
            # a Python source (a lane, a ZM modulator without the renderer)
            if key is not None and self._target_sources(key, True, exclude=source.id):
                if zm_target is not None or self._ring_engine(zctrl) is not None:
                    return ("the renderer drives this controller (a CV source or a ZM modulator: one writer per "
                            "controller, remove that binding first)")
            return ""
        if not self.renderer_running():
            return "needs the modulation renderer (zynmod)"
        if native and source.kind != "cv":
            return "control outputs as sources come in a later version"
        if cv_target and not (native or rendered):
            return "a CV input can be modulated by CV outputs and ZM modulators only"
        if zm_target is not None:
            if key is not None and self._target_sources(key, False, exclude=source.id):
                return ("a Lua Source lane modulates this controller (one writer per controller: remove that "
                        "binding first)")
            if native and self._source_client(source) in self._r_extra_targets:
                return (f"feedback loop: {self._source_client(source)}'s CV output is bound as a source while "
                        f"per-note modulation feeds it (that needs renderer stages)")
            return self._zm_cycle_reason(source, zctrl)
        if not cv_target:
            if self._ring_engine(zctrl) is None:
                if rendered:
                    return ""   # the tick, with the monitor's value
                return "this controller can't take a CV source (its engine has no automation ring)"
            if key is not None and self._target_sources(key, False, exclude=source.id):
                return ("a Lua Source lane or another Python source modulates this controller (one writer per "
                        "controller: remove that binding first)")
            return ""
        key = (source.id, zctrl.processor.id, zctrl.symbol)
        pairs = [p for k, p in self._renderer_pairs() if k != key]
        return self._loop_reason(self._source_client(source), self._target_client(zctrl), pairs, self._graph(),
                                 self._extra_source_clients())

    # ZM modulators in the renderer (docs/zynmod.md "M2b"): while it runs, it computes the ZM
    # modulators (one modulator slot per processor, its outputs as sources, its parameters as
    # targets of a cascade), with the MIDI of the modulation chain's zmop (notes: MIDI note,
    # retrigger) or of the devices (MIDI CC) at its frames, synced to the JACK transport. Python's
    # model stays the configuration and, without the renderer, computes the values (M2).

    @staticmethod
    def _zm_proc(source):
        """The ZM processor whose output source is (the ZM engine's), else None"""
        if not getattr(source, "renderable", False):
            return None
        proc = getattr(source, "owner", None)
        if getattr(proc, "zm_model", None) is None:
            return None
        if getattr(getattr(proc, "engine", None), "kind", None) not in ZM_RENDER_KINDS:
            return None
        return proc

    def _zm_param_target(self, zctrl):
        """zctrl's ZM processor if zctrl is a parameter of a ZM modulator the renderer computes, else None"""
        proc = getattr(zctrl, "processor", None)
        pid = getattr(proc, "id", None)
        if pid is None or pid not in self._r_zm or self._r_zm[pid][2] is not proc:
            return None
        from zynlibs.zynmod.zynmod import ZM_PARAMS
        if zctrl.symbol not in ZM_PARAMS:
            return None
        try:
            if not zctrl.supports_modulation():
                return None
        except Exception:
            return None
        return proc

    @staticmethod
    def zm_midi_spec(proc):
        """Where a ZM modulator's MIDI comes from (the renderer's MIDI input routes): ("chain", chain
        id) for notes (MIDI note, retrigger) from its chain's zmop; ("device", uid) or ("devices",
        None) for a MIDI CC's device or any; ("chain_cc", (chain id, MIDI channel)) for a MIDI CC whose
        input is "chain": the devices routed to the chain, its channel; None without (a chain without
        a channel)"""
        kind = getattr(getattr(proc, "engine", None), "kind", None)
        if kind == "Slew":
            return None     # (no MIDI: its input is a binding)
        chain = getattr(proc, "chain", None)
        if kind == "CC":
            uid = getattr(proc, "zm_device", None)
            if uid != CC_DEVICE_CHAIN:
                return ("device", uid) if uid else ("devices", None)
            # its chain's MIDI: the input devices routed to the chain's zmop, on the chain's channel (not
            # the zmop's output: a synth chain's zmop drops CCs, FLAG_ZMOP_DROPCC)
            chan = getattr(chain, "midi_chan", None)
            if chain is None or getattr(chain, "zmop_index", None) is None or chan is None:
                return None
            return ("chain_cc", (chain.chain_id, chan))
        if chain is not None and getattr(chain, "zmop_index", None) is not None and getattr(chain, "midi_in", None):
            return ("chain", chain.chain_id)
        return None

    def _zm_edges(self, exclude=None):
        """{target proc id: {source proc ids}} of the bindings from ZM outputs to ZM parameters"""
        edges = {}
        for b in self.bindings:
            if (b.source_id, b.proc_id, b.symbol) == exclude:
                continue
            sp = self._zm_proc(self.sources.get(b.source_id))
            if sp is None or b.proc_id not in self._r_zm or is_cv_symbol(b.symbol):
                continue
            edges.setdefault(b.proc_id, set()).add(sp.id)
        return edges

    def _zm_cycle_reason(self, source, zctrl):
        """Why binding a ZM output to a ZM parameter would close a circle ("" if it doesn't)"""
        sp = self._zm_proc(source)
        tp = getattr(zctrl, "processor", None)
        if sp is None or tp is None:
            return ""
        if sp is tp:
            return f"feedback loop: {sp.name} can't modulate its own controllers"
        edges = self._zm_edges(exclude=(source.id, tp.id, zctrl.symbol))
        # the source's modulator depends on the target's already?
        seen, todo = {sp.id}, [sp.id]
        while todo:
            for nxt in edges.get(todo.pop(), ()):
                if nxt == tp.id:
                    return (f"feedback loop: {tp.name} modulates {sp.name} already (directly or through others), "
                            "so modulating it from there would close a circle")
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        return ""

    def _zm_param_value(self, proc, symbol, zctrl):
        """A ZM parameter's value for the renderer: the controller's send value; a MIDI CC whose input
        is its chain listens to the chain's channel while its own channel is any"""
        value = float(zctrl.get_send_value())
        if symbol == "channel" and value == 0:
            spec = self.zm_midi_spec(proc)
            if spec and spec[0] == "chain_cc" and 0 <= spec[1][1] < 16:
                return float(spec[1][1] + 1)
            if getattr(getattr(proc, "engine", None), "kind", None) == "Lanes":
                # clip lanes: its chain's channel (the sequence's records)
                chan = getattr(getattr(proc, "chain", None), "midi_chan", None)
                if chan is not None and 0 <= chan < 16:
                    return float(chan + 1)
        return value

    def _zm_push_params(self, r, slot, proc):
        """A ZM modulator's parameters: its controllers' send values (zm_param_changed keeps them)"""
        from zynlibs.zynmod.zynmod import ZM_PARAMS
        for symbol in ZM_PARAMS:
            z = proc.controllers_dict.get(symbol)
            if z is None:
                continue
            try:
                r.set_zm_param(slot, symbol, self._zm_param_value(proc, symbol, z))
            except (TypeError, ValueError) as e:
                logging.warning(f"ZM {proc.name}: {symbol} => {e}")

    def zm_param_changed(self, zctrl):
        """A ZM modulator's controller changed (the ZM engine's send_controller_value): the renderer's
        parameter at once (fast path), a parameter target's base. False if the renderer doesn't
        compute the modulator"""
        r = self.renderer
        proc = getattr(zctrl, "processor", None)
        entry = self._r_zm.get(getattr(proc, "id", None))
        if r is None or entry is None or entry[2] is not proc:
            return False
        from zynlibs.zynmod.zynmod import ZM_PARAMS
        if zctrl.symbol in ZM_PARAMS:
            try:
                r.set_zm_param(entry[0], zctrl.symbol, self._zm_param_value(proc, zctrl.symbol, zctrl))
            except (TypeError, ValueError):
                pass
        elif zctrl.symbol == "device" and self.zm_midi_spec(proc) != entry[1][0]:
            self.zm_changed(proc)
        self.renderer_base_changed(zctrl)
        return True

    def zm_changed(self, proc=None):
        """A ZM modulator's MIDI may have changed (a MIDI CC's device, a chain's MIDI channel): the
        renderer's configuration again"""
        if self.renderer is None:
            return
        with self.lock:
            self._sync_renderer()

    def _renderer_tempo(self):
        """(bpm, factor, beats per bar) of zynseq, None without"""
        try:
            zynseq = self.state_manager.zynseq
            lib = zynseq.libseq
            bpm = float(lib.getTempo())
        except Exception:
            return None
        try:
            factor = float(lib.getTempoFactor())
        except Exception:
            factor = 1.0
        try:
            bpb = int(zynseq.bpb) or 4
        except Exception:
            bpb = 4
        return bpm, factor, bpb

    def _push_tempo(self, r):
        """The tempo the renderer's synced modulators run with while the transport is stopped (or has
        no BBT position): zynseq's, when it changed"""
        if not hasattr(r, "set_tempo"):
            return
        tempo = self._renderer_tempo()
        if tempo is not None and tempo != self._r_tempo:
            self._r_tempo = tempo
            r.set_tempo(*tempo)

    def _zm_resync_needed(self):
        """A ZM modulator's MIDI spec moved (a chain got or lost its channel, a CC its device)"""
        for pid, (slot, midi, proc) in list(self._r_zm.items()):
            if self.zm_midi_spec(proc) != midi[0]:
                return True
        return False

    def _extra_source_clients(self):
        """JACK clients the renderer reads besides its bindings' CV sources: zmop MIDI
        (ZynMidiRouter) for ZM modulators taking notes, CV outputs modulating ZM parameters"""
        return frozenset(self._r_extra_clients)

    # The loop check (docs/zynmod.md "Graph order and loops"): the renderer is one JACK node that
    # must run after all its sources and before all its targets in each cycle. A target that feeds
    # one of the sources (through any JACK connections, or being one) would close a loop, and in a
    # loop one link is a period late, which one depends on the connection history: refused.

    def _source_client(self, source):
        proc = self._zm_proc(source)
        if proc is not None:
            spec = self.zm_midi_spec(proc)
            if spec and spec[0] == "chain":
                nodes = self._chain_midi_nodes(getattr(proc, "chain", None), tools=False)
                return sorted(nodes)[0] if nodes else ROUTER
            return f"zm:{proc.id}"
        info = self._port_info(source.proc, "cv_out", source.port)
        port = info.get("port") if info else None
        return port.split(":", 1)[0] if port else f"proc:{source.proc}"

    @staticmethod
    def _chain_midi_nodes(chain, tools=True):
        """The loop check's nodes of what a chain's MIDI comes from: its zmop's port
        ("ZynMidiRouter:ch0_out", chain.midi_in), with tools its MIDI tools' clients (an expander
        reads the last one); ZynMidiRouter as a whole if unknown"""
        nodes = {router_node(p) for p in (getattr(chain, "midi_in", None) or ()) if isinstance(p, str)}
        if tools:
            for slot in getattr(chain, "midi_slots", None) or ():
                for proc in slot:
                    try:
                        name = proc.get_jackname(True)
                    except Exception:
                        name = None
                    if name:
                        nodes.add(name.split(":", 1)[0])
        return nodes or {ROUTER}

    @staticmethod
    def _hits(reach, nodes):
        """The nodes reach contains; a ZynMidiRouter port also when reach has the router as a whole (a
        client-level graph, the tests')"""
        return {n for n in nodes
                if n in reach or (ROUTER in reach and isinstance(n, str) and n.startswith(ROUTER + ":"))}

    def _target_client(self, zctrl):
        port = getattr(zctrl, "port", None)
        if port:
            return port.split(":", 1)[0]
        proc = getattr(zctrl, "processor", None)
        return f"proc:{getattr(proc, 'id', None)}"

    def _renderer_pairs(self):
        """[(binding key, (source client, target client))] of the bindings the renderer renders"""
        out = []
        for key in self._r_bindings:
            source = self.sources.get(key[0])
            z = self.cv_targets.get((key[1], key[2][len(CV_PREFIX):]))
            if source is not None and z is not None:
                out.append((key, (self._source_client(source), self._target_client(z))))
        return out

    def _graph(self):
        """{client: {clients its outputs connect to}}, without the renderer's own client"""
        if self.graph_fn is not None:
            return self.graph_fn()
        own = ""
        try:
            own = self.renderer.client_name() if self.renderer is not None else ""
        except Exception:
            pass
        return jack_client_graph(exclude=(own,) if own else ())

    @staticmethod
    def _reachable(graph, start):
        seen = {start}
        todo = [start]
        while todo:
            for nxt in graph.get(todo.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        return seen

    def _loop_reason(self, src_client, tgt_client, pairs, graph, extra_sources=()):
        sources = {s for s, _ in pairs} | {src_client} | set(extra_sources)
        # (the synths the MPE expanders feed are the renderer's targets too)
        targets = {t for _, t in pairs} | {tgt_client} | set(self._r_extra_targets)
        for t in sorted(targets):
            hit = self._hits(self._reachable(graph, t), sources)
            if hit:
                s = sorted(hit)[0]
                if s == t and t in self._r_extra_targets:
                    return (f"feedback loop: {t}'s CV output is bound as a source while per-note modulation feeds "
                            f"it (that needs renderer stages)")
                if s == t:
                    return (f"feedback loop: {t} would be a CV source and a CV target of the renderer at once "
                            f"(one of the links would be a period late)")
                return (f"feedback loop: {t} feeds {s}, so modulating {t} from {s} would close a loop "
                        f"(one of the links would be a period late)")
        return ""

    def _sync_renderer(self):
        """Configure the renderer from the bindings (lock held; at every change of the bindings or
        sources): its CV sources, CV targets and bindings, committed in one table swap; the routes
        autoconnect makes. The tick never computes these bindings."""
        r = self.renderer
        if r is None:
            return
        before = self._paths_signature()
        try:
            self._sync_renderer_locked(r)
        except Exception as e:
            logging.exception(f"Can't configure the modulation renderer => {e}")
        if self._paths_signature() != before:
            self._changed()

    def _sync_lane_ring(self, r, want_z):
        """Clip lanes: zynseq's ring of note-on records (zynlibs/zynlanes.h) to the renderer while it computes a
        Lanes modulator (zynseq writes records only while a reader's cursor is live: zynring v2)"""
        if not hasattr(r, "set_lane_ring"):
            return
        ptr = None
        if any(getattr(getattr(p, "engine", None), "kind", None) == "Lanes" for p in want_z.values()):
            try:
                ptr = self.state_manager.zynseq.libseq.getLaneRing() or None
            except Exception as e:
                logging.debug(f"No clip lanes ring => {e}")
        if ptr != self._r_lane_ring:
            res = r.set_lane_ring(ptr)
            if res == 0:
                self._r_lane_ring = ptr
            elif res == -2:
                logging.warning("zynseq's clip lanes ring has no free reader cursor")
            else:
                logging.warning("zynseq's clip lanes ring has another version than the renderer's")

    def _router_ring(self, chain):
        """The router's output ring of a chain's zmop (zyncore zmop_get_out_ring: an address), None"""
        iz = getattr(chain, "zmop_index", None)
        if iz is None or iz < 0:
            return None
        try:
            from zyncoder.zyncore import lib_zyncore
            return lib_zyncore.zmop_get_out_ring(iz) or None
        except Exception as e:
            logging.debug(f"No router output ring for zmop {iz} => {e}")
            return None

    def _expander_ring_mode(self, chain):
        """How a chain's expander reads its zmop's ring (the note-ids design §4.3): its input when nothing sits between
        the zmop and the expander; paired with its port's notes when MIDI tools do. Other chains' MIDI comes through
        the zmop (its return stage, docs/architecture.md "Chain-to-chain MIDI"), so it is in the ring too; only where it
        can't (zynautoconnect.direct_chain_inputs: a chain of chains too deep, a source without a zmop) it reaches
        the expander's port alone, paired then"""
        from zynlibs.zynmod import zynmod
        if getattr(chain, "midi_slots", None):
            return zynmod.RING_PAIR
        try:
            from zynautoconnect import zynthian_autoconnect as zac
            direct = zac.direct_chain_inputs
        except Exception:
            direct = ()
        if getattr(chain, "chain_id", None) in direct:
            return zynmod.RING_PAIR
        return zynmod.RING_INPUT

    def _sync_router_rings(self, r):
        """The note ids (the note-ids design, g5): each expander reads its chain's zmop output ring (its input, or
        paired with its port), each ZM MIDI input of a chain's notes ("chain") that zmop's ring; changes only"""
        if not hasattr(r, "set_expander_ring"):
            return
        from zynlibs.zynmod import zynmod
        try:
            get_chain = self.state_manager.chain_manager.get_chain
        except AttributeError:
            return
        want = {}
        for slot, icid, _ in self._r_exp.values():
            chain = get_chain(icid)
            # a ring tool as the chain's last MIDI tool (ZM Arp, Anton): its ring is the expander's input (its notes'
            # ids and parents; the port's copies of its records skipped)
            try:
                from zynautoconnect import zynthian_autoconnect as zac
                tool_ring = zac.chain_tool_ring(chain) if chain is not None else None
            except Exception:
                tool_ring = None
            if tool_ring:
                want[("x", slot)] = (tool_ring, zynmod.RING_INPUT)
                continue
            ring = self._router_ring(chain) if chain is not None else None
            if ring:
                want[("x", slot)] = (ring, self._expander_ring_mode(chain))
        for spec, slot in self._r_midi.items():
            if spec and spec[0] == "chain":
                chain = get_chain(spec[1])
                ring = self._router_ring(chain) if chain is not None else None
                if ring:
                    want[("m", slot)] = (ring, zynmod.RING_INPUT)
        for key in [k for k in self._r_rings if k not in want]:
            del self._r_rings[key]
            if key[0] == "x":
                r.set_expander_ring(key[1], None)
            else:
                r.set_midi_in_ring(key[1], None)
        for key, (ring, mode) in want.items():
            if self._r_rings.get(key) == (ring, mode):
                continue
            res = r.set_expander_ring(key[1], ring, mode) if key[0] == "x" else r.set_midi_in_ring(key[1], ring)
            if res == 0:
                self._r_rings[key] = (ring, mode)
            else:
                logging.warning(f"The router's output ring for {key} refused ({res}): no note ids there")

    def router_rings_changed(self):
        """A chain's last MIDI tool's ring came or went (zynautoconnect.update_tool_rings: Anton's note ring once
        Anton has it, a ring tool added, moved or removed): the expanders' inputs again"""
        with self.lock:
            r = self.renderer
            if r is None:
                return
            try:
                self._sync_router_rings(r)
            except Exception as e:
                logging.warning(f"Can't give the expanders their rings => {e}")

    def lanes_info(self, proc):
        """A Lanes modulator's matching counters in the renderer (zynmod_lanes_stats), None"""
        r = self.renderer
        entry = self._r_zm.get(getattr(proc, "id", None))
        if r is None or entry is None or entry[2] is not proc or not hasattr(r, "lanes_info"):
            return None
        return r.lanes_info(entry[0])

    @staticmethod
    def lanes_modulators(chain):
        """The chain's clip lanes modulators (ZM/Lanes local modulators)"""
        try:
            mods = chain.get_modulators()
        except AttributeError:
            return []
        return [p for p in mods if getattr(getattr(p, "engine", None), "kind", None) == "Lanes"]

    def lanes_status(self, proc):
        """A clip lanes modulator's state for the UI: (text, warning). The warning when notes lost their curves:
        records no note-on took (a MIDI tool or note filter changed or dropped notes), sequenced notes whose record
        zynseq dropped (its ring was full)"""
        info = self.lanes_info(proc)
        if info is None:
            return ("not running (needs the modulation renderer)", True)
        matched, misses, lost = info["matched"], info["misses"], info["unmatched"]
        text = f"{matched} note{'s' if matched != 1 else ''} with curves"
        warn = bool(misses or lost)
        if misses:
            text += f", {misses} missed"
        if lost:
            text += f", {lost} without their curves"
        if misses:
            text += ": a MIDI tool changing notes?"
        return (text, warn)

    def _paths_signature(self):
        """What binding_path() reads from the renderer's configuration (a change: the paths changed)"""
        return (frozenset(self._r_bindings), tuple(sorted(self._r_loops.items())),
                tuple(sorted(self._r_edges.items())), tuple(sorted((k, v[1]) for k, v in self._r_exp.items())),
                tuple(sorted(self._r_xrefused.items())))

    def _sync_renderer_locked(self, r):
        from zynlibs.zynmod import zynmod
        want_b = {}     # binding key => (binding, rank, source, zctrl)
        want_s = {}     # source id => (source, port: None for a ZM output)
        want_t = {}     # (proc_id, port symbol) => zctrl
        pairs = []
        graph = None
        loops = {}

        # The ZM modulators it computes (M2b): every ZM processor with registered outputs (up to its
        # limit; the others stay Python's), each output a renderer source (for the bindings and the
        # monitor: the UI's values)
        want_z = {}     # proc id => processor
        if hasattr(r, "add_zm"):
            for source in self.sources.values():
                proc = self._zm_proc(source)
                if proc is not None and proc.id not in want_z and len(want_z) < zynmod.MAX_ZM:
                    want_z[proc.id] = proc
        for source in self.sources.values():
            proc = self._zm_proc(source)
            if proc is not None and proc.id in want_z:
                want_s[source.id] = (source, None)
        self._sync_lane_ring(r, want_z)

        def src_port(source):
            """(ok, port): the renderer reads source: a CV output (its port), a ZM output it computes (None)"""
            if self._is_cv_source(source):
                sinfo = self._port_info(source.proc, "cv_out", source.port)
                if sinfo and sinfo.get("port"):
                    return True, sinfo["port"]
                return False, None
            proc = self._zm_proc(source)
            return (proc is not None and proc.id in want_z), None

        def zm_param(b):
            return not is_cv_symbol(b.symbol) and b.proc_id in want_z and b.symbol in zynmod.ZM_PARAMS

        # JACK clients the renderer reads besides the CV bindings' sources: ZynMidiRouter (a modulation
        # chain's zmop) for modulators taking notes, the CV outputs modulating ZM parameters
        # Per-note modulation (docs/zynmod.md "Per-note modulation"): the chains' expanders; each reads its
        # chain's MIDI (its zmop's router port, its MIDI tools) and feeds its synth, which is then a target of
        # the renderer
        want_x = {}     # chain id => (chain, synth processor, (voices, legato, input mode))
        if hasattr(r, "add_expander"):
            for cid, (ichain, voices, legato, mode, bend, mbend, device, retrigger,
                      follow, release) in self.poly_configs().items():
                target = self.per_note_processor(ichain)
                if target is None:
                    continue
                # (a synth reporting its voices' ends, a CLAP plugin's NOTE_END: the expander frees voices by them,
                # else after the release time; choke on a steal only for a port taking CLAP notes alone)
                ends = note_end_engine(target)
                want_x[cid] = (ichain, target,
                               (max(1, min(zynmod.MPE_MAX_VOICES, voices)), legato, mode, bend, mbend, device,
                                retrigger, follow, release,
                                bool(ends is not None and ends.reports_note_ends),
                                bool(ends is not None and ends.chokes_voices())))

        def synth_client(proc):
            try:
                name = proc.get_jackname(True) or getattr(proc.engine, "jackname", None) or f"proc:{proc.id}"
            except Exception:
                return f"proc:{getattr(proc, 'id', None)}"
            return name.split(":", 1)[0]
        # (the synths of all requested expanders: a refused one's too, so that the watch doesn't flap)
        x_synths = frozenset(synth_client(x[1]) for x in want_x.values())
        self._r_extra_targets = x_synths

        extra = set()
        for proc in want_z.values():
            spec = self.zm_midi_spec(proc)
            if spec and spec[0] == "chain":
                extra |= self._chain_midi_nodes(getattr(proc, "chain", None), tools=False)
        for rank, b in enumerate(self.bindings):
            source = self.sources.get(b.source_id)
            if zm_param(b) and self._is_cv_source(source) and src_port(source)[0]:
                client = self._source_client(source)
                if client in x_synths:
                    # its synth's CV output into the renderer while an expander feeds the synth: a loop
                    key = (b.source_id, b.proc_id, b.symbol)
                    loops[key] = (f"feedback loop: {client}'s CV output is bound as a source while per-note "
                                  f"modulation feeds it (that needs renderer stages)")
                    if key not in self._r_loops:
                        logging.warning(f"Modulation {b.source_id} => {b.proc_id}/{b.symbol} not rendered: "
                                        f"{loops[key]}")
                    continue
                extra.add(client)
        for ichain, synth, cfg in want_x.values():
            extra |= self._chain_midi_nodes(ichain)
        self._r_extra_clients = frozenset(extra)

        for rank, b in enumerate(self.bindings):
            if not is_cv_symbol(b.symbol):
                continue
            source = self.sources.get(b.source_id)
            ok, sport = src_port(source)
            if not ok or self.source_scale(source) is None:
                # (held: its modulation chain's strip holds, the target back at its base)
                continue
            z = self._resolve(b.proc_id, b.symbol)
            if z is None:
                continue
            z.port = (self._port_info(b.proc_id, "cv_in", z.port_symbol) or {}).get("port") or z.port
            if not z.port:
                continue
            key = (b.source_id, b.proc_id, b.symbol)
            if graph is None:
                graph = self._graph()
            pair = (self._source_client(source), self._target_client(z))
            reason = self._loop_reason(pair[0], pair[1], pairs, graph, extra)
            if reason:
                loops[key] = reason
                if key not in self._r_loops:
                    logging.warning(f"Modulation {b.source_id} => {b.proc_id}/{b.symbol} not rendered: {reason}")
                continue
            pairs.append(pair)
            want_s[source.id] = (source, sport)
            want_t[(b.proc_id, z.port_symbol)] = z
            want_b[key] = (b, rank, source, z)

        # The expanders' synths mustn't feed one of the renderer's sources (a loop: refused)
        xrefused = {}
        if want_x:
            if graph is None:
                graph = self._graph()
            src_clients = {self._source_client(source) for source, _ in want_s.values()} | extra
            for mcid, (ichain, synth, cfg) in list(want_x.items()):
                client = synth_client(synth)
                # (the synth's own CV outputs aren't among them: bound ones are refused above, watched ones
                # are left out of the watch)
                hit = self._hits(self._reachable(graph, client) - {client}, src_clients)
                if hit:
                    xrefused[mcid] = (f"feedback loop: {client} feeds {sorted(hit)[0]}, which the modulation renderer "
                                      f"reads, so the MPE expander can't feed it")
                    if mcid not in self._r_xrefused:
                        logging.warning(f"Per-note modulation of chain {mcid} not made: {xrefused[mcid]}")
                    del want_x[mcid]
            self._r_extra_targets = frozenset(synth_client(x[1]) for x in want_x.values())
        self._r_xrefused = xrefused
        x_chain = {x[0].chain_id: mcid for mcid, x in want_x.items()}
        poly_procs = {pid for pid, proc in want_z.items()
                      if getattr(getattr(proc, "chain", None), "chain_id", None) in want_x
                      and getattr(proc.engine, "kind", None) in POLY_ZM_KINDS}
        # a Slew of such a chain runs per voice when its input is: a binding into it from a per-voice
        # modulator (another per-voice Slew too)
        slews = {pid for pid, proc in want_z.items()
                 if getattr(getattr(proc, "chain", None), "chain_id", None) in want_x
                 and getattr(proc.engine, "kind", None) == "Slew"}
        grown = True
        while grown:
            grown = False
            for pid in sorted(slews - poly_procs):
                for b in self.bindings:
                    if b.proc_id != pid or b.symbol != "input":
                        continue
                    sp = self._zm_proc(self.sources.get(b.source_id))
                    if sp is not None and sp.id in poly_procs and sp.chain is want_z[pid].chain:
                        poly_procs.add(pid)
                        grown = True
                        break

        # Per-voice targets: the renderer's sources => an expander's synth's "mpe:" targets
        want_mb = {}    # binding key => (binding, rank, source, zctrl)
        want_mt = {}    # (proc_id, symbol) => (zctrl, modulation chain id)
        for rank, b in enumerate(self.bindings):
            if not is_mpe_symbol(b.symbol):
                continue
            source = self.sources.get(b.source_id)
            ok, sport = src_port(source)
            if not ok or self.source_scale(source) is None:
                continue
            z = self._resolve(b.proc_id, b.symbol)
            mcid = x_chain.get(getattr(getattr(z, "processor", None), "chain_id", None))
            if z is None or mcid is None or z.processor is not want_x[mcid][1]:
                continue
            sp = self._zm_proc(source)
            if (sp is not None and getattr(source, "output", None) in EXPRESSION_OUTPUTS
                    and getattr(sp, "chain", None) is want_x[mcid][0]):
                # (stored before: the synth's own routing, not rendered)
                loops[(b.source_id, b.proc_id, b.symbol)] = ("the incoming bend, pressure and timbre reach this "
                                                            "synth already (its own MPE routing)")
                continue
            cc_refusal = self.mpe_cc_refusal(z)
            if cc_refusal:
                loops[(b.source_id, b.proc_id, b.symbol)] = cc_refusal
                continue
            want_s[source.id] = (source, sport)
            want_mt[(b.proc_id, b.symbol)] = (z, mcid)
            want_mb[(b.source_id, b.proc_id, b.symbol)] = (b, rank, source, z)

        # Per-voice parameter targets (N3): a per-voice source (the chain's poly modulator) => a parameter its CLAP synth
        # modulates per note ("per_note" in clapjack's #PAR> line), while the expander plays it through its note ring
        # (the CLAP output mode): PARAM records per voice instead of the reduced mono value
        want_nb = {}    # binding key => (binding, rank, source, zctrl)
        want_nt = {}    # (proc_id, symbol) => (zctrl, modulation chain id)

        def per_note_param(b, source, z):
            """The expander chain id if b is a per-voice parameter binding, else None"""
            mcid = x_chain.get(getattr(getattr(z, "processor", None), "chain_id", None))
            if mcid is None or z.processor is not want_x[mcid][1]:
                return None
            param = getattr(z, "clap_param", None) or {}
            if not param.get("per_note") or param.get("id") is None:
                return None
            engine = note_end_engine(z.processor)
            if engine is None or not getattr(engine, "note_ring_wanted", lambda: False)():
                return None
            sp = self._zm_proc(source)
            if sp is None or sp.id not in poly_procs or getattr(sp, "chain", None) is not want_x[mcid][0]:
                return None
            return mcid

        # Ring targets: the renderer's sources => controllers of jalvs with an automation ring
        want_rb = {}    # binding key => (binding, rank, source, zctrl)
        want_rt = {}    # (proc_id, symbol) => (zctrl, engine)
        for rank, b in enumerate(self.bindings):
            if is_pseudo_symbol(b.symbol) or zm_param(b):
                continue
            source = self.sources.get(b.source_id)
            ok, sport = src_port(source)
            if not ok or self.source_scale(source) is None:
                continue
            z = self._resolve(b.proc_id, b.symbol)
            mcid = per_note_param(b, source, z) if z is not None else None
            if mcid is not None:
                want_s[source.id] = (source, sport)
                want_nt[(b.proc_id, b.symbol)] = (z, mcid)
                want_nb[(b.source_id, b.proc_id, b.symbol)] = (b, rank, source, z)
                continue
            engine = self._ring_engine(z)
            if engine is None:
                continue
            want_s[source.id] = (source, sport)
            want_rt[(b.proc_id, b.symbol)] = (z, engine)
            want_rb[(b.source_id, b.proc_id, b.symbol)] = (b, rank, source, z)

        # ZM parameters: a cascade inside the renderer (the modulators in dependency order); a binding
        # closing a circle between ZM modulators (or onto its own modulator) is left out
        want_pb = {}    # binding key => (binding, rank, source, zctrl)
        want_pt = {}    # (proc_id, symbol) => zctrl
        zedges = {}     # proc id => {proc ids whose outputs its parameters read}
        for rank, b in enumerate(self.bindings):
            if not zm_param(b) or (b.source_id, b.proc_id, b.symbol) in loops:
                continue
            source = self.sources.get(b.source_id)
            ok, sport = src_port(source)
            if not ok or self.source_scale(source) is None:
                continue
            z = want_z[b.proc_id].controllers_dict.get(b.symbol)
            try:
                if z is None or not z.supports_modulation():
                    continue
            except Exception:
                continue
            key = (b.source_id, b.proc_id, b.symbol)
            sp = self._zm_proc(source)
            if sp is not None:
                reason = ""
                if sp.id == b.proc_id:
                    reason = f"feedback loop: {sp.name} can't modulate its own controllers"
                else:
                    seen, todo = {sp.id}, [sp.id]
                    while todo and not reason:
                        for nxt in zedges.get(todo.pop(), ()):
                            if nxt == b.proc_id:
                                reason = (f"feedback loop: {want_z[b.proc_id].name} modulates {sp.name} already "
                                          f"(directly or through others), so modulating it from there would close "
                                          f"a circle")
                                break
                            if nxt not in seen:
                                seen.add(nxt)
                                todo.append(nxt)
                if reason:
                    loops[key] = reason
                    if key not in self._r_loops:
                        logging.warning(f"Modulation {b.source_id} => {b.proc_id}/{b.symbol} not rendered: {reason}")
                    continue
                zedges.setdefault(b.proc_id, set()).add(sp.id)
            want_s[source.id] = (source, sport)
            want_pt[(b.proc_id, b.symbol)] = z
            want_pb[key] = (b, rank, source, z)
        self._r_loops = loops

        # MIDI inputs: one per MIDI spec the modulators need (a modulation chain's zmop, a device, any)
        want_m = set()
        for proc in want_z.values():
            spec = self.zm_midi_spec(proc)
            if spec is not None:
                want_m.add(spec)

        # Their jalvs' areas, and the order edges: renderer => jalv, unless the jalv feeds one of
        # the renderer's sources (the edge would close a loop): then its records are stamped one
        # period ahead, as for a jalv without an order port (constant either way)
        want_a = {}     # id(engine) => (engine, fd, generation, order port, edge)
        reasons = {}    # id(engine) => why no edge
        if want_rt:
            if graph is None:
                graph = self._graph()
            src_clients = {self._source_client(source) for source, _ in want_s.values()} | extra
            for z, engine in want_rt.values():
                if id(engine) in want_a:
                    continue
                order_port = engine.timed_automation_order_port() \
                    if hasattr(engine, "timed_automation_order_port") else None
                client = order_port.split(":", 1)[0] if order_port else getattr(engine, "jackname", None)
                fed = self._hits(self._reachable(graph, client), src_clients) if order_port else set()
                edge = bool(order_port) and not fed
                want_a[id(engine)] = (engine, engine.timed_automation_fd(), getattr(engine, "tpi_generation", 0),
                                      order_port, edge)
                if not order_port:
                    reasons[id(engine)] = "its jalv has no order port: one period later"
                elif fed:
                    reasons[id(engine)] = (f"{client} feeds {sorted(fed)[0]}, a CV source of the renderer: no order "
                                           f"edge (it would close a loop), one period later")
                if order_port and not edge and self._r_edges.get(id(engine)) is not False:
                    logging.info(f"Modulation renderer => {client}: no order edge (it feeds a CV source of the "
                                 f"renderer: a loop), its records one period ahead")
        self._r_edges = {aid: a[4] for aid, a in want_a.items()}
        self._r_edge_reasons = reasons

        # Learn: while a UI watches the sources, every CV output that no target feeds
        self._r_watching = self.sources_watched()
        if self._r_watching:
            if graph is None:
                graph = self._graph()
            fed = set()
            for _, t in pairs:
                fed |= self._reachable(graph, t)
            for engine, fd, gen, order_port, edge in want_a.values():
                if edge:
                    fed |= self._reachable(graph, order_port.split(":", 1)[0])
            # the synths the expanders feed (requested ones too): their CV outputs into the renderer would
            # close a loop (renderer => synth => renderer)
            for client in x_synths:
                fed |= self._reachable(graph, client)
            n_cv = sum(1 for _, port in want_s.values() if port is not None)
            for source in self.sources.values():
                if n_cv >= zynmod.MAX_CV_IN:
                    break
                if not self._is_cv_source(source) or source.id in want_s:
                    continue
                sinfo = self._port_info(source.proc, "cv_out", source.port)
                if sinfo and sinfo.get("port") and self._source_client(source) not in fed:
                    want_s[source.id] = (source, sinfo["port"])
                    n_cv += 1

        removed = False
        for key in [k for k in self._r_bindings
                    if k not in want_b and k not in want_rb and k not in want_pb and k not in want_mb
                    and k not in want_nb]:
            r.remove_binding(self._r_bindings.pop(key)[0])
            removed = True
        # expanders gone or moved to another chain (their per-voice targets and bindings go with them)
        for mcid, (slot, icid, cfg) in list(self._r_exp.items()):
            want = want_x.get(mcid)
            if want is not None and want[0].chain_id == icid:
                continue
            r.remove_expander(slot)
            self._r_rings.pop(("x", slot), None)     # (zynmod gave its ring cursor back)
            del self._r_exp[mcid]
            hooked = self._r_note_ends.pop(mcid, None)
            if hooked is not None:
                hooked[0].set_note_end_target(None, -1)
            for tkey, (tslot, config, z) in list(self._r_mtargets.items()):
                if config[0] == slot:
                    del self._r_mtargets[tkey]
                    for key in [k for k in self._r_bindings if (k[1], k[2]) == tkey]:
                        del self._r_bindings[key]
                    z.mod_offset = None
            for tkey, (tslot, config, z) in list(self._r_ntargets.items()):
                if config[0] == slot:
                    del self._r_ntargets[tkey]
                    self._forget_target_bindings(tkey, tslot)
            removed = True
        # per-voice targets gone
        for tkey, (tslot, config, z) in list(self._r_mtargets.items()):
            want = want_mt.get(tkey)
            xentry = self._r_exp.get(want[1]) if want is not None else None
            if want is None or want[0] is not z or xentry is None or xentry[0] != config[0] \
                    or config[2] != z.mpe_cc:
                # (an extra CC's number changed: the expander's target is made again with it)
                r.remove_target(tslot)
                del self._r_mtargets[tkey]
                for key in [k for k in self._r_bindings if (k[1], k[2]) == tkey]:
                    del self._r_bindings[key]
                z.mod_offset = None
                removed = True
        # per-voice parameter targets gone (or their expander)
        for tkey, (tslot, config, z) in list(self._r_ntargets.items()):
            want = want_nt.get(tkey)
            xentry = self._r_exp.get(want[1]) if want is not None else None
            if want is None or want[0] is not z or xentry is None or xentry[0] != config[0]:
                r.remove_target(tslot)
                del self._r_ntargets[tkey]
                self._forget_target_bindings(tkey, tslot)
                removed = True
        # ZM parameter targets gone (or their modulator replaced)
        for tkey, (slot, config, z) in list(self._r_ptargets.items()):
            zentry = self._r_zm.get(tkey[0])
            if want_pt.get(tkey) is not z or zentry is None or zentry[0] != config[0] \
                    or want_z.get(tkey[0]) is not zentry[2]:
                r.remove_target(slot)
                del self._r_ptargets[tkey]
                for key in [k for k in self._r_bindings if (k[1], k[2]) == tkey]:
                    del self._r_bindings[key]
                self._disown(z)
                removed = True
        # ZM modulators gone (their sources, parameter targets and bindings go with them)
        for pid, (slot, midi, proc) in list(self._r_zm.items()):
            if want_z.get(pid) is proc:
                continue
            r.remove_zm(slot)
            del self._r_zm[pid]
            for sid in [k for k, v in self._r_sources.items() if v[1][:2] == ("zm", slot)]:
                del self._r_sources[sid]
                for key in [k for k in self._r_bindings if k[0] == sid]:
                    del self._r_bindings[key]
            for tkey in [k for k in self._r_ptargets if k[0] == pid]:
                z = self._r_ptargets.pop(tkey)[2]
                for key in [k for k in self._r_bindings if (k[1], k[2]) == tkey]:
                    del self._r_bindings[key]
                self._disown(z)
            removed = True
        for spec in [k for k in self._r_midi if k not in want_m]:
            slot = self._r_midi.pop(spec)
            r.remove_midi_in(slot)
            self._r_rings.pop(("m", slot), None)
            removed = True
        # ring targets gone, or moved to another area (a restarted jalv) or control index
        for tkey, (slot, config, z) in list(self._r_rtargets.items()):
            want = want_rt.get(tkey)
            area = self._r_areas.get(config[0])
            if want is None or want[0] is not z or area is None or want_a.get(config[0]) is None \
                    or want_a[config[0]][1:3] != (area[3], area[2]) or config[1] != z.graph_path:
                r.remove_target(slot)
                del self._r_rtargets[tkey]
                # (by the slot: a per-voice parameter target of the same controller keeps its bindings)
                self._forget_target_bindings(tkey, slot)
                self._disown(z)
                removed = True
        # areas no longer needed or replaced (a restarted jalv: a new area)
        for aid, (slot, engine, gen, fd) in list(self._r_areas.items()):
            want = want_a.get(aid)
            if want is None or want[1:3] != (fd, gen):
                r.close_area(slot)
                del self._r_areas[aid]
                removed = True
        for sid in [k for k in self._r_sources if k not in want_s]:
            removed = True
            r.remove_source(self._r_sources.pop(sid)[0])
            source = self.sources.get(sid)
            if source is not None:
                source._value = None

        # New MIDI inputs and ZM modulators (their parameters, their MIDI)
        for spec in sorted(want_m - set(self._r_midi), key=repr):
            slot = r.add_midi_in()
            if slot < 0:
                logging.warning(f"The modulation renderer has no MIDI input left for {spec}")
                continue
            self._r_midi[spec] = slot
        for pid, proc in want_z.items():
            entry = self._r_zm.get(pid)
            if entry is None:
                slot = r.add_zm(proc.engine.kind)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no ZM modulator left for {proc.name}")
                    continue
                entry = self._r_zm[pid] = (slot, (None, -1), proc)
                self._zm_push_params(r, slot, proc)
            spec = self.zm_midi_spec(proc)
            midi = (spec, self._r_midi.get(spec, -1) if spec is not None else -1)
            if midi != entry[1]:
                r.set_zm_midi(entry[0], midi[1])
                self._r_zm[pid] = (entry[0], midi, proc)
                z = proc.controllers_dict.get("channel")
                if z is not None:
                    # (a CC with the chain input follows the chain's channel)
                    r.set_zm_param(entry[0], "channel", self._zm_param_value(proc, "channel", z))
        # New expanders, their parameters; the poly modulators follow them. One zynmod can't make now is tried
        # again (EXPANDER_RETRY_TIME: poll_renderer, the Modulation thread stays awake for it)
        missing = {}
        for mcid, (ichain, synth, cfg) in want_x.items():
            entry = self._r_exp.get(mcid)
            if entry is None:
                slot = r.add_expander()
                if slot < 0:
                    code, attempts = self._r_x_missing.get(mcid, (None, 0))
                    if code != slot:
                        logging.warning(f"The modulation renderer can't make the MPE expander of chain {mcid} "
                                        f"({EXPANDER_ADD_ERRORS.get(slot, f'error {slot}')}): tried again")
                    missing[mcid] = (slot, attempts + 1)
                    continue
                if mcid in self._r_x_missing:
                    logging.info(f"The MPE expander of chain {mcid} made after "
                                 f"{self._r_x_missing[mcid][1] + 1} attempts")
                entry = self._r_exp[mcid] = (slot, ichain.chain_id, None)
            if entry[2] != cfg:
                r.set_expander_param(entry[0], "voices", cfg[0])
                r.set_expander_param(entry[0], "legato", 1 if cfg[1] else 0)
                r.set_expander_param(entry[0], "input", cfg[2])
                r.set_expander_param(entry[0], "bend_range", cfg[3])
                r.set_expander_param(entry[0], "master_bend_range", cfg[4])
                # (an external device is told the ranges: RPN 0 after the MCM, again on a change)
                r.set_expander_param(entry[0], "send_bend", 1 if cfg[5] else 0)
                # (a repeated key: a new voice, or its voice restarts; the Q4 chain option)
                r.set_expander_param(entry[0], "repeat", 1 if cfg[6] else 0)
                # (notes from MIDI tools: their parent's lanes, or the rest values; the Q5 chain option)
                r.set_expander_param(entry[0], "tool_notes", 1 if cfg[7] else 0)
                # (note ends: a releasing voice ends after the release time, or at the synth's note end)
                r.set_expander_param(entry[0], "release_ms", 1000.0 * cfg[8])
                r.set_expander_param(entry[0], "note_ends", 1 if cfg[9] else 0)
                r.set_expander_param(entry[0], "choke", 1 if cfg[10] else 0)
                self._r_exp[mcid] = (entry[0], entry[1], cfg)
            # (the synth's engine posts its note ends to the expander: clapjack's "#NOTE> end")
            engine = note_end_engine(synth)
            hooked = self._r_note_ends.get(mcid)
            if hooked is not None and (hooked[0] is not engine or hooked[1] != entry[0]):
                hooked[0].set_note_end_target(None, -1)
                hooked = None
            if engine is not None and hooked is None:
                engine.set_note_end_target(r, entry[0])
                self._r_note_ends[mcid] = (engine, entry[0])
            elif engine is None:
                self._r_note_ends.pop(mcid, None)
        for pid, (zslot, xslot) in list(self._r_zm_exp.items()):
            if pid not in self._r_zm or self._r_zm[pid][0] != zslot or pid not in poly_procs:
                del self._r_zm_exp[pid]
                if pid in self._r_zm and self._r_zm[pid][0] == zslot:
                    r.set_zm_expander(zslot, -1)
        for pid in poly_procs:
            zentry = self._r_zm.get(pid)
            xentry = self._r_exp.get(want_z[pid].chain.chain_id)
            if zentry is None or xentry is None:
                continue
            if self._r_zm_exp.get(pid) != (zentry[0], xentry[0]):
                r.set_zm_expander(zentry[0], xentry[0])
                self._r_zm_exp[pid] = (zentry[0], xentry[0])
        self._sync_router_rings(r)
        for source in self.sources.values():
            if getattr(source, "renderable", False):
                proc = self._zm_proc(source)
                source.rendered = proc is not None and proc.id in self._r_zm and self._r_zm[proc.id][2] is proc
                source.poll = self.poll_renderer if source.rendered else None
        for tkey in [k for k in self._r_targets if k not in want_t]:
            removed = True
            r.remove_target(self._r_targets.pop(tkey)[0])
            z = self.cv_targets.get(tkey)
            if z is not None:
                z.mod_offset = None

        for sid, (source, port) in want_s.items():
            if port is None:
                # a ZM modulator's output
                proc = self._zm_proc(source)
                zentry = self._r_zm.get(getattr(proc, "id", None))
                if zentry is None:
                    continue
                rkey = ("zm", zentry[0], source.output)
                entry = self._r_sources.get(sid)
                if entry is not None and entry[1] == rkey:
                    continue
                if entry is not None:
                    r.remove_source(entry[0])
                    for key in [k for k in self._r_bindings if k[0] == sid]:
                        r.remove_binding(self._r_bindings.pop(key)[0])
                slot = r.add_zm_source(zentry[0], source.output)
                if slot < 0:
                    self._r_sources.pop(sid, None)
                    logging.warning(f"The modulation renderer has no source left for {sid}")
                    continue
                self._r_sources[sid] = (slot, rkey, None)
                continue
            vmin, vmax = source.range or (None, None)
            rng = zynmod.make_range(vmin, vmax, source.bipolar)
            rkey = (rng.vmin, rng.vmax, rng.bipolar)
            entry = self._r_sources.get(sid)
            if entry is None:
                slot = r.add_cv_source(rng)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no CV input left for {sid}")
                    continue
                self._r_sources[sid] = (slot, rkey, port)
            elif entry[1] != rkey or entry[2] != port:
                r.set_source_range(entry[0], rng)
                self._r_sources[sid] = (entry[0], rkey, port)
        for tkey, z in want_t.items():
            zmap = zynmod.map_of(z)
            mkey = zmap.key()
            entry = self._r_targets.get(tkey)
            if entry is None:
                slot = r.add_cv_target(zmap, z.value)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no CV output left for {tkey}")
                    continue
                self._r_targets[tkey] = (slot, mkey)
            else:
                if entry[1] != mkey:
                    r.set_target_map(entry[0], zmap)
                    self._r_targets[tkey] = (entry[0], mkey)
                r.set_base(entry[0], z.value)
        for aid, (engine, fd, gen, order_port, edge) in want_a.items():
            if aid in self._r_areas:
                continue
            slot = r.open_area(fd, order_port)
            if slot < 0:
                logging.warning(f"The modulation renderer can't write the automation ring of "
                                f"{getattr(engine, 'jackname', engine)} ({slot})")
                continue
            self._r_areas[aid] = (slot, engine, gen, fd)
        for aid, (slot, engine, gen, fd) in self._r_areas.items():
            # the edge decides the stamping only through the JACK connection (made or removed by
            # autoconnect from the routes below); a loop: the order port isn't watched either
            r.set_area_order(slot, -1 if want_a[aid][4] else 0)
        for tkey, (z, engine) in want_rt.items():
            area = self._r_areas.get(id(engine))
            if area is None:
                continue
            zmap = zynmod.map_of(z)
            flags = zynmod.tpi_flags_of(z)
            config = (id(engine), z.graph_path, zmap.key(), flags)
            entry = self._r_rtargets.get(tkey)
            if entry is not None and entry[1][3] != flags:
                r.remove_target(entry[0])
                self._forget_target_bindings(tkey, entry[0])
                del self._r_rtargets[tkey]
                entry = None
                removed = True
            if entry is None:
                slot = r.add_tpi_target(area[0], z.graph_path, zmap, z.value, flags)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no ring target left for {tkey}")
                    continue
                self._r_rtargets[tkey] = (slot, config, z)
            else:
                if entry[1] != config:
                    r.set_target_map(entry[0], zmap)
                    self._r_rtargets[tkey] = (entry[0], config, z)
                r.set_base(entry[0], z.value)
            z.mod_renderer = self
        for tkey, z in want_pt.items():
            zentry = self._r_zm.get(tkey[0])
            if zentry is None:
                continue
            zmap = zynmod.map_of(z)
            config = (zentry[0], zmap.key())
            entry = self._r_ptargets.get(tkey)
            if entry is None:
                slot = r.add_zm_target(zentry[0], tkey[1], zmap, z.value)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no target left for {tkey}")
                    continue
                self._r_ptargets[tkey] = (slot, config, z)
            else:
                if entry[1] != config:
                    r.set_target_map(entry[0], zmap)
                    self._r_ptargets[tkey] = (entry[0], config, z)
                r.set_base(entry[0], z.value)
            z.mod_renderer = self
        for tkey, (z, mcid) in want_mt.items():
            xentry = self._r_exp.get(mcid)
            if xentry is None:
                continue
            zmap = zynmod.map_of(z)
            cc = z.mpe_cc
            config = (xentry[0], zmap.key(), cc)
            entry = self._r_mtargets.get(tkey)
            if entry is None:
                slot = r.add_mpe_target(xentry[0], z.mpe_dim, cc, zmap, z.value)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no per-voice target left for {tkey}")
                    continue
                self._r_mtargets[tkey] = (slot, config, z)
            else:
                if entry[1] != config:
                    r.set_target_map(entry[0], zmap)
                    self._r_mtargets[tkey] = (entry[0], config, z)
                r.set_base(entry[0], z.value)
        for tkey, (z, mcid) in want_nt.items():
            xentry = self._r_exp.get(mcid)
            if xentry is None:
                continue
            zmap = zynmod.map_of(z)
            config = (xentry[0], zmap.key(), int(z.clap_param["id"]))
            entry = self._r_ntargets.get(tkey)
            if entry is not None and entry[1][2] != config[2]:
                r.remove_target(entry[0])
                entry = None
                removed = True
            if entry is None:
                slot = r.add_mpe_param_target(xentry[0], config[2], zmap, z.value)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no per-voice parameter target left for {tkey}")
                    continue
                self._r_ntargets[tkey] = (slot, config, z)
            else:
                if entry[1] != config:
                    r.set_target_map(entry[0], zmap)
                    self._r_ntargets[tkey] = (entry[0], config, z)
                r.set_base(entry[0], z.value)
            z.mod_renderer = self
        for key, (b, rank, source, z) in (list(want_b.items()) + list(want_rb.items()) + list(want_pb.items())
                                          + list(want_mb.items()) + list(want_nb.items())):
            s_entry = self._r_sources.get(source.id)
            if is_cv_symbol(b.symbol):
                t_entry = self._r_targets.get((b.proc_id, z.port_symbol))
            elif key in want_mb:
                t_entry = self._r_mtargets.get((b.proc_id, b.symbol))
            elif key in want_nb:
                t_entry = self._r_ntargets.get((b.proc_id, b.symbol))
            elif key in want_pb:
                t_entry = self._r_ptargets.get((b.proc_id, b.symbol))
            else:
                t_entry = self._r_rtargets.get((b.proc_id, b.symbol))
            if s_entry is None or t_entry is None:
                continue
            config = (b.curve, b.mode, b.lo, b.hi, rank, b.reduce, s_entry[0], t_entry[0])
            entry = self._r_bindings.get(key)
            if entry is not None and entry[1][6:] != config[6:]:
                r.remove_binding(entry[0])
                entry = None
            depth = self._scaled_depth(b, self.source_scale(source))
            if entry is None:
                slot = r.add_binding(s_entry[0], t_entry[0], depth, b.curve, b.mode, b.lo, b.hi, rank)
                if slot < 0:
                    logging.warning(f"The modulation renderer has no binding left for {key}")
                    continue
                self._r_bindings[key] = (slot, config)
                if b.reduce != "last" and hasattr(r, "set_binding_reduce"):
                    r.set_binding_reduce(slot, b.reduce)
            else:
                if entry[1] != config:
                    r.update_binding(entry[0], b.curve, b.mode, b.lo, b.hi, rank)
                    if entry[1][5] != b.reduce and hasattr(r, "set_binding_reduce"):
                        r.set_binding_reduce(entry[0], b.reduce)
                    self._r_bindings[key] = (entry[0], config)
                r.set_depth(entry[0], depth)
        r.commit(0)
        if removed:
            # the removed ports are unregistered once the callback ran the new table: soon, not here
            timer = Timer(0.25, self._renderer_gc, (r,))
            timer.daemon = True
            timer.start()

        # (and the per-voice parameter targets: the tick must not also send their reduced value to the controller)
        self._r_owned = frozenset(self._r_rtargets) | frozenset(self._r_ptargets) | frozenset(self._r_ntargets)
        self._resync_t = monotonic()
        self._r_x_missing = missing
        if missing:
            self._start()
        self._push_tempo(r)
        self._set_chain_expanders({entry[1]: entry[0] for entry in self._r_exp.values()})
        xroutes = tuple(sorted((entry[1],) + tuple(r.expander_ports(entry[0])) for entry in self._r_exp.values()))
        if xroutes != self.renderer_expander_routes:
            self.renderer_expander_routes = xroutes
            self._request_routes(midi=True)
        midi_routes = tuple(sorted(((spec, r.midi_in_port(slot)) for spec, slot in self._r_midi.items()), key=repr))
        if midi_routes != self.renderer_midi_routes:
            self.renderer_midi_routes = midi_routes
            self._request_routes(midi=True)
        routes = tuple(sorted((port, r.source_port(slot)) for slot, _, port in self._r_sources.values()
                              if port is not None))
        routes += tuple(sorted((r.target_port(slot), self.cv_targets[tkey].port)
                               for tkey, (slot, _) in self._r_targets.items() if tkey in self.cv_targets))
        order_out = r.order_port() if hasattr(r, "order_port") else None
        if order_out:
            routes += tuple(sorted((order_out, want_a[aid][3]) for aid in self._r_areas
                                   if want_a[aid][4] and want_a[aid][3]))
        if routes != self.renderer_routes:
            self.renderer_routes = routes
            self._request_routes()

    @staticmethod
    def _ring_fd(engine):
        try:
            return engine.timed_automation_fd()
        except Exception:
            return -1

    def _renderer_gc(self, renderer):
        if renderer is self.renderer:
            try:
                renderer.gc()
            except Exception as e:
                logging.warning(f"Modulation renderer gc => {e}")

    def _request_routes(self, midi=False):
        """Autoconnect makes the renderer's routes (get_renderer_routes, get_renderer_midi_routes) at
        once, from a thread of its own (never with the manager's lock held)"""
        try:
            import zynautoconnect
            if getattr(zynautoconnect.zynthian_autoconnect, "jclient", None) is None:
                return
            fn = zynautoconnect.request_midi_connect if midi else zynautoconnect.request_audio_connect
            Thread(target=self._connect_routes, args=(fn,), name="Modulation routes", daemon=True).start()
        except Exception as e:
            logging.warning(f"Can't request the modulation renderer's routes => {e}")

    @staticmethod
    def _connect_routes(request):
        """The "Modulation routes" thread: an autoconnect pass now (request: request_midi_connect or
        request_audio_connect). If it raises (e.g. a JACK port gone while listed), a warning and the
        deferred request: the autoconnect thread makes the routes on its next cycle"""
        try:
            request(True)
        except Exception as e:
            logging.warning(f"Modulation routes => {e}: deferred to the next autoconnect cycle")
            try:
                request(False)
            except Exception:
                pass

    def poll_renderer(self, now=None, force=False):
        """Read the renderer's monitor table (at most MONITOR_RATE times a second; the tick thread
        and a UI's SourceTracker call it): the CV sources' values for the UI and learn, the CV
        targets' effective values (the indicators) and the bases "set" bindings made. True if read"""
        r = self.renderer
        if r is None:
            return False
        if now is None:
            now = monotonic()
        if not force and 0 <= now - self._mon_t < 1.0 / MONITOR_RATE:
            return False
        self._mon_t = now
        resync = self.sources_watched(now) != self._r_watching
        if (self._r_bindings or self._r_exp) and now - self._resync_t >= RESYNC_TIME:
            # the graph may have changed (loops, order edges), a jalv restarted (a new area)
            resync = True
        if self._r_x_missing and now - self._resync_t >= EXPANDER_RETRY_TIME:
            # a wanted expander zynmod couldn't make: again
            resync = True
        for slot, engine, gen, fd in list(self._r_areas.values()):
            if getattr(engine, "tpi_generation", None) != gen or self._ring_fd(engine) != fd:
                resync = True
        if self._r_zm:
            if self._zm_resync_needed():
                resync = True
            self._push_tempo(r)
        routing = self._mpe_routing_changed()
        if resync or routing:
            self._resync_t = now
            with self.lock:
                self._sync_renderer()
                if routing:
                    # (the per-voice targets' names follow the synth's routing: the views again)
                    self._changed()
        try:
            r.gc()
            mon_s = r.monitor_sources(reset=True)
            mon_t = r.monitor_targets()
        except Exception as e:
            logging.warning(f"Can't read the modulation renderer's monitor => {e}")
            return False
        for sid, (slot, _, _) in list(self._r_sources.items()):
            source = self.sources.get(sid)
            m = mon_s.get(slot)
            if source is None:
                continue
            if m is not None and m.active:
                source._value = m.value
                source.mon_range = (m.vmin, m.vmax)
            else:
                source._value = None
                source.mon_range = None
        modes = {}
        for (sid, pid, symbol), _ in list(self._r_bindings.items()):
            b = next((x for x in self.bindings if (x.source_id, x.proc_id, x.symbol) == (sid, pid, symbol)), None)
            if b is not None:
                tkey = (pid, symbol[len(CV_PREFIX):]) if is_cv_symbol(symbol) else ("ring", pid, symbol)
                modes.setdefault(tkey, set()).add(b.mode)
        targets = [(tkey, slot, self.cv_targets.get(tkey)) for tkey, (slot, _) in list(self._r_targets.items())]
        targets += [(("ring",) + tkey, slot, z) for tkey, (slot, _, z) in list(self._r_rtargets.items())]
        targets += [(("ring",) + tkey, slot, z) for tkey, (slot, _, z) in list(self._r_ptargets.items())]
        targets += [(("ring",) + tkey, slot, z) for tkey, (slot, _, z) in list(self._r_mtargets.items())]
        for tkey, slot, z in targets:
            m = mon_t.get(slot)
            if z is None or m is None or not m.active:
                continue
            tmodes = modes.get(tkey, set())
            if "set" in tmodes and m.base != z.value:
                # the base a "set" binding made: kept (stored, shown), not sent back
                z._set_value(m.base)
                if tkey[0] != "ring":
                    self.cv_bases[tkey] = z.value
                z.is_dirty = True
            if "modulate" in tmodes:
                z.mod_offset = m.pos - z.value2pos(z.value)
                z.mod_limits = (0.0, 1.0)
            else:
                z.mod_offset = None
        return True

    # --------------------------------------------------------------------------
    # Scheduler
    # --------------------------------------------------------------------------

    def _start(self):
        with self.lock:
            if self.thread is None or not self.thread.is_alive():
                self.exit_flag = False
                self.thread = Thread(target=self._thread_task, name="Modulation", daemon=True)
                self.thread.start()
            self.wake.set()

    def stop(self):
        self.exit_flag = True
        self.wake.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
        self.thread = None

    def _renderer_wants_work(self):
        """True while the thread's renderer polls have work besides the tick: bindings, expanders (their gc), an
        expander to make again"""
        return bool(self.bindings or self._r_exp or self._r_x_missing)

    def _thread_task(self):
        period = 1.0 / self.tick_rate
        next_t = monotonic()
        while not self.exit_flag:
            if not self._renderer_wants_work() and not self.targets and not any(self.pending.values()) \
                    and not any(self.ring_pending.values()):
                # Idle: nothing to do until a binding (or an MPE expander) comes
                self.wake.clear()
                if not self._renderer_wants_work():
                    self.wake.wait()
                next_t = monotonic()
                continue
            t0 = monotonic()
            try:
                self.tick(t0)
                if self.renderer is not None:
                    self.poll_renderer(t0)
            except Exception as e:
                logging.exception(f"Modulation tick failed => {e}")
            self.stats["tick_time"] += monotonic() - t0
            next_t += period
            delay = next_t - monotonic()
            if delay < 0:
                # Overrun: don't try to catch up
                next_t = monotonic()
                delay = 0
            self.wake.wait(delay)
            self.wake.clear()

    def tick(self, now=None):
        """One modulation step: compute the targets' offsets, send what changed (rate capped per engine)"""
        if now is None:
            now = monotonic()
        self.stats["ticks"] += 1
        sources = self.sources
        owned = self._r_owned      # the renderer writes these through their rings: one writer
        ahead = now + timed_lead()  # timed engines: when this tick's values take effect
        offsets = {}    # key => [zctrl, offset, lo, hi, timed (all its sources known for ahead)]
        scales = {}     # source id => its modulation chain's amount, None: held (once per tick)
        for b in self.bindings:
            source = sources.get(b.source_id)
            if source is None or getattr(source, "native", False) or is_pseudo_symbol(b.symbol) \
                    or (b.proc_id, b.symbol) in owned:
                # the renderer's (or nobody's): never computed here
                continue
            scale = scales.get(b.source_id, scales)
            if scale is scales:
                scale = scales[b.source_id] = self.source_scale(source)
            if scale is None:
                # its modulation chain holds: left out, the target goes back to its base
                continue
            zctrl = self._resolve(b.proc_id, b.symbol)
            if zctrl is None:
                continue
            timed_engine = b.mode != "set" and self._timed_engine(zctrl.engine)
            val, timed = self._source_value(source, now, ahead if timed_engine else None)
            if val is None:
                continue
            val = b.apply_curve(val)
            if b.mode == "set":
                if source.bipolar:
                    val = (val + 1) / 2
                if b.depth < 0:
                    val = 1 - val
                value = zctrl.pos2value(b.lo + (b.hi - b.lo) * min(1.0, max(0.0, val)))
                if value != b.last_set:
                    b.last_set = value
                    zctrl.set_value(value, True)
                continue
            key = (b.proc_id, b.symbol)
            entry = offsets.get(key)
            depth = b.depth * scale     # x its modulation chain's amount
            if entry is None or entry[0] is not zctrl:
                offsets[key] = [zctrl, depth * val, b.lo, b.hi, timed]
            else:
                entry[1] += depth * val
                entry[2] = max(entry[2], b.lo)
                entry[3] = min(entry[3], b.hi)
                entry[4] = entry[4] and timed

        t_us = int(ahead * 1e6)     # monotonic() is CLOCK_MONOTONIC: the engines' clock

        # Targets no longer modulated: back to the base
        for key, zctrl in list(self.targets.items()):
            entry = offsets.get(key)
            if entry is None or entry[0] is not zctrl:
                del self.targets[key]
                if key in owned:
                    # Handed over to the renderer: nothing more from here (no release: the
                    # renderer's records follow, every cycle while Python's may still be due)
                    zctrl.tpi_slot = zctrl.tpi_t = zctrl.tpi_v = None
                    for queue in list(self.ring_pending.values()) + list(self.pending.values()):
                        queue.pop(key, None)
                    continue
                if zctrl.mod_offset is not None:
                    zctrl.mod_offset = None
                    zctrl.mod_limits = (0.0, 1.0)
                    if self._ring_state(zctrl) is not None:
                        # Automated through the engine's ring: the base after its last segment
                        self._queue_ring(zctrl, key, t_us, zctrl.value, "release")
                    else:
                        self._queue(zctrl, key)

        for key, (zctrl, offset, lo, hi, timed) in offsets.items():
            self.targets[key] = zctrl
            limits = (lo, max(lo, hi))
            ring = self._ring_target(zctrl)
            if zctrl.mod_offset == offset and zctrl.mod_limits == limits:
                if ring:
                    # The ring's segments go on: hold the value, or follow a base change
                    self._ring_update(zctrl, key, t_us, timed)
                continue
            if zctrl.mod_offset is None:
                # Newly modulated: the engine has the base
                zctrl.mod_last_sent = zctrl.value
            zctrl.mod_offset = offset
            zctrl.mod_limits = limits
            if ring:
                self._ring_update(zctrl, key, t_us, timed)
                continue
            if getattr(zctrl, "tpi_slot", None) is not None:
                # Its engine lost the ring (stopped, restarted without): forget the automation
                self._ring_state(zctrl)
            if zctrl.get_modulated_value(offset) != zctrl.mod_last_sent:
                self._queue(zctrl, key)

        self._flush()
        self._flush_ring()

    # --------------------------------------------------------------------------
    # Timed automation (docs/modulation.md "Timed automation")
    # --------------------------------------------------------------------------

    @staticmethod
    def _timed_engine(engine):
        """True if engine takes timed values now (its jalv has an automation ring)"""
        try:
            return engine is not None and engine.supports_timed_automation and engine.timed_automation_ready()
        except AttributeError:
            return False

    @staticmethod
    def _source_value(source, now, ahead=None):
        """A source's value for this tick and whether it is timed: a timed source's (value_at(),
        SampledSource) at now - SAMPLE_DELAY, for every engine (a timed engine plays it at ahead);
        with ahead (a timed engine), a computed source's (an LFO) at ahead; else the latest
        (get_value(now))"""
        if source.timed:
            return source.value_at(int((now - SAMPLE_DELAY) * 1e6)), True
        if ahead is not None and source.computed:
            return source.get_value(ahead), True
        return source.get_value(now), False

    def _ring_target(self, zctrl):
        """True if zctrl's modulation goes through its engine's ring"""
        engine = zctrl.engine
        if not self._timed_engine(engine):
            return False
        try:
            return engine.timed_target_ok(zctrl)
        except Exception:
            return False

    @staticmethod
    def _ring_state(zctrl):
        """The ring zctrl is automated through (its slot), or None. A restarted engine (a new
        area) forgets the automation"""
        slot = getattr(zctrl, "tpi_slot", None)
        if slot is None:
            return None
        engine = zctrl.engine
        if getattr(engine, "tpi_generation", None) != getattr(zctrl, "tpi_gen", None) or \
                not ModulationManager._timed_engine(engine):
            zctrl.tpi_slot = zctrl.tpi_t = zctrl.tpi_v = None
            return None
        return slot

    def _ring_update(self, zctrl, key, t_us, timed):
        """A ring target's value for t_us: queued when it changed, else the hold goes on"""
        value = zctrl.get_modulated_value(zctrl.mod_offset)
        mode = "timed" if timed else "asap"
        slot = self._ring_state(zctrl)
        queue = self.ring_pending.get(zctrl.engine)
        if slot is not None and value == zctrl.tpi_v and (slot == TPI_SLOT_HOST) == timed:
            if queue is None or key not in queue:
                # Unchanged up to t_us: the next segment starts here
                zctrl.tpi_t = t_us
            return
        self._queue_ring(zctrl, key, t_us, value, mode)

    def _queue_ring(self, zctrl, key, t_us, value, mode):
        engine = zctrl.engine
        queue = self.ring_pending.get(engine)
        if queue is None:
            self.ring_pending[engine] = queue = {}
        queue[key] = (zctrl, t_us, value, mode)

    def _ring_records(self, zctrl, t_us, value, mode):
        """The records for a queued ring target: (slot, kind, t_us, dur_us, value, flags) tuples,
        and the state the target has once they are written (slot or None, t_us, value)"""
        period = int(1e6 / self.tick_rate)
        slot = self._ring_state(zctrl)
        if mode == "release":
            if slot == TPI_SLOT_HOST:
                # After the segments already queued: the base at t_us, then released
                return [(TPI_SLOT_HOST, TPI_SET, t_us, 0, value, 0),
                        (TPI_SLOT_HOST, TPI_RELEASE, t_us, 0, 0.0, 0)], (None, None, None)
            return [(TPI_SLOT_ASAP, TPI_SET, 0, 0, value, TPI_ASAP),
                    (TPI_SLOT_ASAP, TPI_RELEASE, 0, 0, 0.0, TPI_ASAP)], (None, None, None)
        if mode == "asap":
            return [(TPI_SLOT_ASAP, TPI_SET, 0, 0, value, TPI_ASAP)], (TPI_SLOT_ASAP, t_us, value)
        if zctrl.is_toggle or zctrl.ticks or zctrl.labels or zctrl.is_integer:
            # Discrete or integer (a ramp would pass values between): a step at its time
            return [(TPI_SLOT_HOST, TPI_SET, t_us, 0, value, 0)], (TPI_SLOT_HOST, t_us, value)
        start = zctrl.tpi_t if slot == TPI_SLOT_HOST else None
        if start is None or start >= t_us or t_us - start > 3 * period:
            # The first segment (or one after a gap): from the value it has, one tick long
            start = t_us - period
        flags = TPI_LOG if zctrl.is_logarithmic and zctrl.value_min > 0 else 0
        return [(TPI_SLOT_HOST, TPI_RAMP, start, t_us - start, value, flags)], (TPI_SLOT_HOST, t_us, value)

    def _flush_ring(self):
        """Send the ring targets' records, one call per engine (at most
        modulation_max_timed_per_tick targets: the rest stay queued with their latest value)"""
        for engine, queue in list(self.ring_pending.items()):
            if not queue:
                del self.ring_pending[engine]
                continue
            if not self._timed_engine(engine):
                # The engine lost its ring (stopped, restarted without): the values go its usual way
                for key, (zctrl, t_us, value, mode) in queue.items():
                    zctrl.tpi_slot = None
                    self._queue(zctrl, key)
                queue.clear()
                continue
            cap = getattr(engine, "modulation_max_timed_per_tick", 256)
            batch = []
            for key in list(queue)[:cap]:
                zctrl, t_us, value, mode = queue.pop(key)
                records, state = self._ring_records(zctrl, t_us, value, mode)
                batch.append((key, zctrl, records, state, (zctrl, t_us, value, mode)))
            self.stats["timed_deferred"] += len(queue)
            entries = [(zctrl, *rec) for key, zctrl, records, state, item in batch for rec in records]
            try:
                unsent = engine.send_timed_values(entries)
            except Exception as e:
                logging.error(f"Can't send timed values to {getattr(engine, 'name', engine)} => {e}")
                unsent = [zctrl for key, zctrl, records, state, item in batch]
            unsent = set(id(z) for z in unsent)
            for key, zctrl, records, state, item in batch:
                mode = item[3]
                if id(zctrl) in unsent:
                    # Not written (ring full, no ring any more): again next tick
                    self.stats["timed_unsent"] += 1
                    if key not in queue:
                        queue[key] = item
                    continue
                zctrl.tpi_slot, zctrl.tpi_t, zctrl.tpi_v = state
                zctrl.tpi_gen = getattr(engine, "tpi_generation", None)
                zctrl.mod_last_sent = None if mode == "release" else state[2]
                self.stats["released" if mode == "release" else mode] += 1

    def _queue(self, zctrl, key):
        engine = zctrl.engine
        if engine is None:
            return
        queue = self.pending.get(engine)
        if queue is None:
            self.pending[engine] = queue = {}
        queue[key] = zctrl

    def _flush(self):
        for engine, queue in list(self.pending.items()):
            if not queue:
                del self.pending[engine]
                continue
            cap = getattr(engine, "modulation_max_sends_per_tick", 8)
            batch = []
            for key in list(queue)[:cap]:
                batch.append(queue.pop(key))
            self.stats["deferred"] += len(queue)
            self.stats["sends"] += len(batch)
            try:
                send = getattr(engine, "send_modulated_values", None)
                if send:
                    send(batch)
                else:
                    for zctrl in batch:
                        zctrl.send_effective()
            except Exception as e:
                logging.error(f"Can't send modulated values to {getattr(engine, 'name', engine)} => {e}")
            for zctrl in batch:
                if zctrl.mod_offset is None:
                    zctrl.mod_last_sent = None
