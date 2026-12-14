# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Modulation Manager (zynthian_modulation)
#
# Modulation bindings on zynthian controllers (docs/modulation.md): a modulation
# source (a built-in LFO, a MIDI CC, later an engine's lanes) moves a controller's
# value sent to the engine around its base, which stays the controller's value.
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

import math
import random
import logging
from bisect import bisect_right
from threading import Thread, Event, RLock
from time import monotonic, monotonic_ns

# Modulation ticks per second: each target gets at most this many sends per second
TICK_RATE = 100

MODES = ("modulate", "set")
CURVES = ("linear", "exp", "log")
LFO_SHAPES = ("sine", "triangle", "saw", "ramp", "square", "random")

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


# ------------------------------------------------------------------------------
# Sources
# ------------------------------------------------------------------------------

class ModulationSource:
    """A modulation source: a value in -1..1 (bipolar) or 0..1 (unipolar).

    Sources owned by someone else (an engine's lanes) push their latest value with
    push(); the manager reads it at its tick rate. The manager stores only its own
    built-in sources (stored=True) in ZS3s; others are registered by their owner.
    """

    kind = "external"
    stored = False
    timed = False           # True: the tick reads value_at(now - SAMPLE_DELAY) (SampledSource)
    computed = False        # True: get_value(t) is known ahead of t (deterministic, an LFO)
    bound = False           # a binding uses it (kept by the manager, also for a dormant binding's id)
    on_bound = None         # owner's callable(source) when bound changes: called with the manager's
                            # lock held (and the caller's locks): only flag or queue there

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


class LFOSource(ModulationSource):
    """A free running LFO: rate (Hz), shape, phase (0..1 offset), bipolar -1..1"""

    kind = "lfo"
    stored = True
    computed = True

    def __init__(self, source_id, rate=1.0, shape="sine", phase=0.0, name=None):
        super().__init__(source_id, name or f"LFO {source_id}", True)
        self.t0 = monotonic()
        self._rand = {}         # random: cycle number => its value
        self._rand_seed = random.getrandbits(32)
        self.configure(rate=rate, shape=shape, phase=phase)

    def configure(self, rate=None, shape=None, phase=None, name=None):
        if rate is not None:
            rate = max(0.0, float(rate))
            if hasattr(self, "rate"):
                # Keep the current position: a new rate continues from it
                now = monotonic()
                pos = (now - self.t0) * self.rate
                self.t0 = now - (pos / rate if rate else 0.0)
            self.rate = rate
        if shape is not None:
            if shape not in LFO_SHAPES:
                raise ValueError(f"Unknown LFO shape '{shape}'")
            self.shape = shape
        if phase is not None:
            self.phase = float(phase) % 1.0
        if name is not None:
            self.name = name

    def get_value(self, now):
        cycles = (now - self.t0) * self.rate + self.phase
        x = cycles % 1.0
        shape = self.shape
        if shape == "sine":
            return math.sin(2 * math.pi * x)
        if shape == "triangle":
            return 1.0 - 4.0 * abs(x - 0.5)
        if shape == "saw":
            return 1.0 - 2.0 * x
        if shape == "ramp":
            return 2.0 * x - 1.0
        if shape == "square":
            return 1.0 if x < 0.5 else -1.0
        # random: sample and hold, a new value each cycle. The value of a cycle is fixed by its
        # number (seeded): read ahead (timed automation) and now, a cycle has one value
        n = math.floor(cycles)
        val = self._rand.get(n)
        if val is None:
            if len(self._rand) > 8:
                self._rand.clear()
            val = self._rand[n] = random.Random(self._rand_seed * 1000003 + n).uniform(-1.0, 1.0)
        return val

    def get_state(self):
        return {"type": "lfo", "name": self.name, "rate": self.rate, "shape": self.shape, "phase": self.phase}

    def get_info(self):
        info = super().get_info()
        info.update(rate=self.rate, shape=self.shape, phase=self.phase)
        return info


class MidiCCSource(ModulationSource):
    """A MIDI CC as source (0..1): a device (uid, None: any), channel (None: any) and CC number
    drive the source instead of setting a controller absolutely"""

    kind = "midi_cc"
    stored = True

    def __init__(self, source_id, cc, chan=None, device=None, name=None):
        if name is None:
            name = f"CC{cc}" + (f" ch{chan + 1}" if chan is not None else "")
        super().__init__(source_id, name, False)
        self.cc = int(cc)
        self.chan = chan
        self.device = device

    def get_state(self):
        return {"type": "midi_cc", "name": self.name, "cc": self.cc, "chan": self.chan, "device": self.device}

    def get_info(self):
        info = super().get_info()
        info.update(cc=self.cc, chan=self.chan, device=self.device)
        return info


SOURCE_TYPES = {"lfo": LFOSource, "midi_cc": MidiCCSource}


def source_from_state(source_id, state):
    state = dict(state)
    kind = state.pop("type", None)
    if kind == "lfo":
        return LFOSource(source_id, **{k: v for k, v in state.items() if k in ("rate", "shape", "phase", "name")})
    if kind == "midi_cc":
        return MidiCCSource(source_id, **{k: v for k, v in state.items() if k in ("cc", "chan", "device", "name")})
    raise ValueError(f"Unknown modulation source type '{kind}'")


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

    def __init__(self, source_id, proc_id, symbol, depth=0.5, mode="modulate", curve="linear", lo=0.0, hi=1.0):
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
        return state

    @classmethod
    def from_state(cls, state):
        lo, hi = state.get("range", (0.0, 1.0))
        return cls(state["source"], state["target"][0], state["target"][1], state.get("depth", 0.5),
                   state.get("mode", "modulate"), state.get("curve", "linear"), lo, hi)

    def __repr__(self):
        return f"<ModulationBinding {self.source_id} -> {self.proc_id}/{self.symbol} {self.mode} {self.depth:+.3f}>"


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
        self.cc_sources = ()        # MidiCCSource tuple, for the MIDI thread
        self.thread = None
        self.wake = Event()
        self.exit_flag = False
        self.stats = {"ticks": 0, "sends": 0, "deferred": 0, "tick_time": 0.0}
        self.next_lfo = 1
        self.next_cc = 1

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
        self.cc_sources = tuple(s for s in sources.values() if isinstance(s, MidiCCSource))
        for source in gone:
            self._mark_bound(source, False)
        self._update_bound()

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

    def get_sources(self):
        """Info dicts of all sources (for a UI's source list)"""
        return [s.get_info() for s in self.sources.values()]

    def add_lfo(self, rate=1.0, shape="sine", phase=0.0, name=None, source_id=None):
        """Add a built-in LFO source, returns its id"""
        with self.lock:
            if source_id is None:
                while f"lfo{self.next_lfo}" in self.sources:
                    self.next_lfo += 1
                source_id = f"lfo{self.next_lfo}"
            self.register_source(LFOSource(source_id, rate, shape, phase, name))
        return source_id

    def add_midi_cc_source(self, cc, chan=None, device=None, name=None, source_id=None):
        """Add a MIDI CC source (device uid / channel None: any), returns its id"""
        with self.lock:
            if source_id is None:
                for s in self.cc_sources:
                    if (s.cc, s.chan, s.device) == (cc, chan, device):
                        return s.id
                while f"cc{self.next_cc}" in self.sources:
                    self.next_cc += 1
                source_id = f"cc{self.next_cc}"
            self.register_source(MidiCCSource(source_id, cc, chan, device, name))
        return source_id

    def midi_cc(self, izmip, chan, cc, val):
        """A MIDI CC from the MIDI thread: update the CC sources it matches"""
        device = None
        for s in self.cc_sources:
            if s.cc != cc or (s.chan is not None and s.chan != chan):
                continue
            if s.device is not None:
                if device is None:
                    device = self._device_uid(izmip)
                if s.device != device:
                    continue
            s.push(val / 127)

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
            return self.state_manager.chain_manager.processors.get(proc_id)
        except AttributeError:
            return None

    def _resolve(self, proc_id, symbol):
        processor = self._processor(proc_id)
        if processor is None:
            return None
        return processor.controllers_dict.get(symbol)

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
            logging.warning(f"Controller {proc_id}/{symbol} doesn't support modulation")
            return None
        binding = ModulationBinding(source_id, proc_id, symbol, depth, mode, curve, lo, hi)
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
        """A processor was removed: its bindings go (its id may be reused), and its sources"""
        with self.lock:
            self._set_bindings(tuple(b for b in self.bindings if b.proc_id != proc_id))
            for sid, source in list(self.sources.items()):
                owner = getattr(source, "owner", None)
                if owner is not None and getattr(owner, "id", None) == proc_id:
                    self.unregister_source(sid)

    def reset(self):
        """Remove all bindings and built-in sources (a snapshot load)"""
        with self.lock:
            self._set_bindings(())
            self._set_sources({sid: s for sid, s in self.sources.items() if not s.stored})
            self.next_lfo = self.next_cc = 1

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

    def _set_bindings(self, bindings):
        self.bindings = bindings
        self._update_bound()
        if bindings:
            self._start()
        else:
            self.wake.set()

    # --------------------------------------------------------------------------
    # State (ZS3s and snapshots, docs/modulation.md "Storage")
    # --------------------------------------------------------------------------

    def get_state(self, proc_ids=None):
        """{"sources": {id: state} of the built-in sources, "bindings": [state, ...]}, the
        bindings of the processors in proc_ids only, if given"""
        bindings = [b.get_state() for b in self.bindings if proc_ids is None or b.proc_id in proc_ids]
        sources = {sid: s.get_state() for sid, s in self.sources.items() if s.stored}
        return {"sources": sources, "bindings": bindings}

    def set_state(self, state, restored=None):
        """Restore from get_state(): built-in sources are updated (an LFO keeps running) or
        added; the bindings of the targets for which restored(proc_id) is True (default: all)
        are replaced by the state's"""
        if not state:
            return
        with self.lock:
            sources = dict(self.sources)
            for sid, sstate in state.get("sources", {}).items():
                try:
                    source = sources.get(sid)
                    if isinstance(source, LFOSource) and sstate.get("type") == "lfo":
                        source.configure(rate=sstate.get("rate"), shape=sstate.get("shape"),
                                         phase=sstate.get("phase"), name=sstate.get("name"))
                    else:
                        sources[sid] = source_from_state(sid, sstate)
                except Exception as e:
                    logging.warning(f"Can't restore modulation source {sid} => {e}")
            self._set_sources(sources)
            keep = [b for b in self.bindings if restored is not None and not restored(b.proc_id)]
            for bstate in state.get("bindings", []):
                try:
                    binding = ModulationBinding.from_state(bstate)
                except Exception as e:
                    logging.warning(f"Can't restore modulation binding {bstate} => {e}")
                    continue
                if restored is not None and not restored(binding.proc_id):
                    continue
                zctrl = self._resolve(binding.proc_id, binding.symbol)
                if zctrl is not None and not zctrl.supports_modulation():
                    logging.warning(f"Controller {binding.proc_id}/{binding.symbol} doesn't support modulation")
                    continue
                keep.append(binding)
            self._set_bindings(tuple(keep))

    @staticmethod
    def remap_state(state, proc_map):
        """A state's processor references through proc_map (old id => new id, keys as str or
        int): bindings of processors not in the map are dropped; sources named after a
        processor ("proc:<id>:...") follow"""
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
            if len(parts) == 3 and parts[0] == "proc":
                pid = new_id(parts[1])
                if pid is not None:
                    return f"proc:{pid}:{parts[2]}"
            return sid

        bindings = []
        for b in state.get("bindings", []):
            pid = new_id(b["target"][0])
            if pid is None:
                continue
            b = dict(b, target=[pid, b["target"][1]], source=remap_source(b["source"]))
            bindings.append(b)
        return {"sources": dict(state.get("sources", {})), "bindings": bindings}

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

    def _thread_task(self):
        period = 1.0 / self.tick_rate
        next_t = monotonic()
        while not self.exit_flag:
            if not self.bindings and not self.targets and not any(self.pending.values()):
                # Idle: nothing to do until a binding comes
                self.wake.clear()
                if not self.bindings:
                    self.wake.wait()
                next_t = monotonic()
                continue
            t0 = monotonic()
            try:
                self.tick(t0)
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
        t_us = int((now - SAMPLE_DELAY) * 1e6)     # the timed sources' time
        offsets = {}    # key => [zctrl, offset, lo, hi]
        for b in self.bindings:
            source = sources.get(b.source_id)
            if source is None:
                continue
            val = source.value_at(t_us) if source.timed else source.get_value(now)
            if val is None:
                continue
            zctrl = self._resolve(b.proc_id, b.symbol)
            if zctrl is None:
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
            if entry is None or entry[0] is not zctrl:
                offsets[key] = [zctrl, b.depth * val, b.lo, b.hi]
            else:
                entry[1] += b.depth * val
                entry[2] = max(entry[2], b.lo)
                entry[3] = min(entry[3], b.hi)

        # Targets no longer modulated: back to the base
        for key, zctrl in list(self.targets.items()):
            entry = offsets.get(key)
            if entry is None or entry[0] is not zctrl:
                del self.targets[key]
                if zctrl.mod_offset is not None:
                    zctrl.mod_offset = None
                    zctrl.mod_limits = (0.0, 1.0)
                    self._queue(zctrl, key)

        for key, (zctrl, offset, lo, hi) in offsets.items():
            self.targets[key] = zctrl
            limits = (lo, max(lo, hi))
            if zctrl.mod_offset == offset and zctrl.mod_limits == limits:
                continue
            if zctrl.mod_offset is None:
                # Newly modulated: the engine has the base
                zctrl.mod_last_sent = zctrl.value
            zctrl.mod_offset = offset
            zctrl.mod_limits = limits
            if zctrl.get_modulated_value(offset) != zctrl.mod_last_sent:
                self._queue(zctrl, key)

        self._flush()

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
