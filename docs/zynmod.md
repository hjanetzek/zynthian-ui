# zynmod: LV2 CV and control-output modulation

zynmod is the native modulation renderer (`zynlibs/zynmod`, a JACK client in zynthian's
process). It reads modulation sources (phase 1: LV2 CV outputs; later jalv control outputs, Anton
lanes, LFOs, MIDI CC), applies the bindings of [modulation.md](modulation.md) (depth, curve,
limits, the target's value mapping) and writes the targets (phase 1: LV2 CV inputs; later jalv's
automation ring, MIDI CC). The design and the phases are in zynthian-stuff
`research/2026-12-18-lv2-modulation-renderer-design.md`.

This file describes what exists so far: phase 0 (metadata, autoconnect, the model) and phase 1
(the renderer with CV => CV bindings).

## Phase 0: port metadata, autoconnect, the model

Phase 0 adds no renderer and no UI. It provides the data the later phases build on, and it fixes
how autoconnect treats CV ports.

### Port metadata

`zynthian_lv2.get_plugin_mod_ports(uri)` describes the ports a plugin offers to modulation:

```python
{'cv': [{'symbol': 'freqPort', 'name': 'Frequency Mod', 'index': 1, 'is_input': True,
         'min': -1.0, 'max': 1.0, 'default': 0.0}, ...],
 'ctl_out': [{'symbol': 'level', 'name': 'Level', 'index': 5, 'min': 0.001, 'max': 1.0, 'default': 0.1,
              'is_toggled': False, 'is_integer': False, 'is_enumeration': False,
              'is_logarithmic': True, 'is_latency': False, 'scale_points': []}, ...]}
```

- **`cv`**: the `lv2:CVPort` inputs and outputs, in port index order.
  - `min`/`max`/`default` are `None` where the TTL declares no value. Many CV plugins declare none,
    and later phases then assume −1..1.
  - Bipolarity follows from the range: `min < 0 < max`.
- **`ctl_out`**: the control output ports (`lv2:ControlPort` + `lv2:OutputPort`) with their ranges
  and the port properties that matter for a value mapping.
  - `is_latency` marks the `lv2:reportsLatency` / `lv2:latency` port, which is not a modulation
    source.
- `get_plugin_cv_ports(uri)` and `get_plugin_control_output_ports(uri)` return one list each.
  `get_plugin_control_outputs(uri)` still returns only the symbols, for the dynamic ranges and
  value followers.
- **The cache.** Results are cached in memory per plugin URI (`plugin_mod_ports_cache`), like
  `get_plugin_ports`, and dropped when the LV2 data is reloaded (`init_lilv`, e.g. after a plugin
  update). Callers get their own copy.
  - There is no file: zynthian keeps no port data on disk (`jalv/plugin_info_cache.json` holds only
    the engine list's info). So there is no cache version to bump.
  - A plugin that can't be described (unknown URI) gets empty lists, which aren't cached.

**The jalv engine** (`zynthian_engine_jalv_base`):
- `get_modulation_ports()`: `{'cv_in': [...], 'cv_out': [...], 'ctl_out': [...]}` with the
  descriptions above. Each entry also has `port`, the JACK port name (`<jackname>:<symbol>`). It is
  `None` for control outputs, which have no JACK port, and while jalv's client name isn't known.
- `get_cv_port_names()`: the JACK names of the CV ports. Autoconnect calls it. The symbols are
  read before jalv starts (`lv2_cv_symbols`), so the call never queries lilv.
- `log_modulation_ports()`: at start, an INFO line per plugin with modulation ports (visible with
  `ZYNTHIAN_LOG_LEVEL=20`):

  ```
  jalv AMS_VCF-01: modulation ports: CV in ['freqPort [-1.0..1.0]', 'expFM [-1.0..1.0]', ...], CV out [], control out []
  ```

From the command line: `cd zyngine && python3 zynthian_lv2.py mod_ports URI...` prints the
descriptions as JSON.

### CV ports and autoconnect

- **How jalv registers CV ports.** jalv registers an LV2 CV port as a JACK **audio** port named
  after its symbol, with the JACK metadata `http://jackaudio.org/metadata/signal-type` = `CV`
  (`src/jack.c`, `case TYPE_CV`).
  - It does that only when built with JACK metadata. Without metadata it doesn't register CV ports
    at all.
  - Checked with Arch's `zynthian-jalv 1.12.1_git20261215`, under pipewire-jack (PipeWire 1.6.12)
    and under jackd2 (the test VM's dummy jackd): the CV ports carry `signal-type=CV` and the audio
    ports don't.
- **The bug.** The chain audio routing picked a processor's ports with `get_ports(is_audio=True)`
  and paired them by position:
  - a CV output went to the next processor's first audio input, or into the mixer strip;
  - a CV input got the chain's audio.
  
  For example, an AMS LFO → AMS VCF chain connected `outSine` → the VCF's `in` and `outTriangle`
  → its `freqPort` CV input.
- **The fix.** The chain routes leave out every port that either of these names as CV:
  - the processors' LV2 descriptions (`get_cv_port_names()`), which are known before the ports
    exist;
  - the port's JACK metadata, which covers other hosts and any case where the description is
    missing.
  
  With the fix that chain makes only `AMS_VCF-01:out` → `zynmixer_chan:input_00a/b`.
- **Existing connections.** CV inputs stay in autoconnect's table, without sources. A route zynthian
  made to one before is removed. Connections zynthian didn't make (the user's, a later
  renderer's) stay.
- Tests: `tests/unit/test_autoconnect_cv_ports.py`, `tests/integration/test_lv2_mod_ports.py`.

### Port sources in the model

`zynthian_modulation.PortSource` represents a plugin port as a modulation source:
- **Kinds:** `cv` (an LV2 CV output) or `ctl_out` (a control output).
- **Id:** `proc:<processor id>:<port symbol>`.
- **Fields:** `proc`, `port`, and `range` (the TTL range used for normalisation; `None`: −1..1).
  Bipolar if `min < 0 < max`.
- **Native.** Only the renderer reads it (phase 1, below: CV outputs, offered while the renderer
  runs; control outputs come later).
  - Python computes no value for it, so the tick skips its bindings.
  - Without the renderer the source picker (`zynthian_modulation_ui.list_sources`) doesn't list it.
- **Storage:** stored in the manager's state like LFOs:

  ```json
  "proc:7:lane_1": {"type": "cv", "name": "lane_1", "proc": 7, "port": "lane_1", "range": [-1, 1]}
  ```

- **Processor changes:**
  - `remap_state()` moves the source with its processor, and drops it when the processor isn't
    in the map;
  - `remove_processor()` removes the source and its bindings.

## Phase 1: the renderer, CV => CV

A CV output of any LV2 plugin (jalv) modulates a CV input of any other one, sample by sample,
in the same JACK cycle, with zynthian's binding maths (depth, curve, "set"/"modulate", limits).
Python configures; no modulation value passes through Python.

```
  AMS_LFO-01:outSine ──► zynmod:cv_in_0 ─┐ callback: normalise, curve, × depth,  ┌─► zynmod:cv_out_0 ──► AMS_VCF-01:freqPort
  (a CV source)                          └ Σ per target, + base, limits, map ────┘                      (a CV target)
```

### The library (`zynlibs/zynmod`)

`zynmod.c`/`zynmod.h` (C11, JACK), built by `zynlibs/build.sh` (`zynmod/build.sh`, CMake like
the other zynlibs), installed as `libzynmod.so` by `desktop/install.sh`, built for the native
tests by `tests/native/build_native.sh`. The Python wrapper is `zynlibs/zynmod/zynmod.py`
(ctypes, `load_lib()` returns None without the library).

- **One JACK client** "zynmod" (`zynmod_init(name)`, `zynmod_end()`), opened by the
  ModulationManager at the state manager's start.
- **Slots.** Python asks for slots and keeps their numbers:
  - `zynmod_source_cv(range)`: a CV input port `cv_in_N` (N = the slot) with the source's range
    (its normalisation: bipolar `2(v−min)/(max−min) − 1`, unipolar `(v−min)/(max−min)`, clamped);
  - `zynmod_target_cv(map, base)`: a CV output port `cv_out_N` with the target's value mapping
    (`zynmod_map`: min, max, mid, kind linear/log/toggle/ticks/fixed, integer, ticks) and base;
  - `zynmod_binding(src, tgt, depth, curve, mode, lo, hi, rank)`: rank is the manager's order of
    the bindings (offsets are summed in it, the last "set" binding wins).

  Ports are registered when a slot is made, with the JACK metadata `signal-type` = `CV`, outside
  the callback. Limits: 32 CV inputs, 32 CV outputs, 256 bindings.
- **The table.** `zynmod_commit(wait_ms)` builds an immutable table of the slots (sources,
  targets, each target's bindings: "set" ones, then "modulate" ones, by rank, its limits) and
  stores it with an atomic exchange. The callback takes it at the start of its next cycle and
  pushes the table it ran before onto a lock-free "retired" list, which the configuration side
  frees (`zynmod_gc()`, also in every configuration call). A removed slot stays a zombie until the
  callback runs a table without it; then its port is unregistered and the slot can be reused.
  Nothing is allocated, freed or locked in the callback (tested, below).
- **Fast paths** without a new table: `zynmod_set_base(tgt, value)`, `zynmod_set_depth(binding,
  depth)` (atomic doubles; the base's position is computed per cycle in the callback, so there is no
  pair to keep consistent). From the next cycle on.
- **The maths** (`render_chunk`): per chunk of up to 256 frames, the sources' normalised values;
  per target the "set" bindings (as the tick: curve, a bipolar source mapped to 0..1, a negative depth
  inverts, `lo + (hi − lo) × v`, `pos2value`, the controller's `_set_value`), then the offsets per
  binding (`depth × curve(v)`, the curve switched outside the sample loop), then
  `get_modulated_value` (clamp to 0..1, to the limits, `pos2value`). Double precision with the same
  operations in the same order as Python, written as float to the port. A target without bindings
  outputs its base.
- **The monitor table**: per source the latest normalised value and its min/max since the last
  read with reset, per target the effective value, its position and the base after "set" bindings;
  published every 10 ms (`zynmod_set_monitor_interval`), each entry with a sequence counter
  (the callback writes, readers retry). `zynmod_monitor_sources()` / `zynmod_monitor_targets()`.
- **Stats**: cycles, swaps, the callback's time (a `clock_gettime` pair: sum, max, last and a log2
  histogram), the committed and the running table's generation.
- **For tests**: an offline mode without JACK (`zynmod_init_offline`, the sources' buffers filled
  by the caller, `zynmod_offline_process(n)`), `zynmod_eval()` (the maths alone, the same code),
  `zynmod_value2pos`/`pos2value`/`normalise`, and an RT probe hook the callback calls on entry and
  exit (`zynmod_set_rt_probe`).

### The manager (`zyngine/zynthian_modulation.py`)

- **Start.** `start_renderer()` at the state manager's start, after autoconnect; `stop_renderer()`
  at its stop. Without `libzynmod.so`, without JACK, or with `ZYNTHIAN_MODULATION_RENDERER=0`
  there is no renderer: **CV sources and CV targets aren't offered and nothing else changes**.
- **CV outputs as sources.** While the renderer runs, `refresh_port_sources()` (called by the
  source list) registers a `PortSource` ("cv", `proc:<id>:<symbol>`) for each CV output of the
  processors, with the TTL range (else −1..1) and the processor as owner (the picker groups it by
  chain). These are stored only while bound. A PortSource's value is the renderer's monitor value
  (for the lists and learn), never computed in Python.
- **CV inputs as targets.** `cv_target(proc_id, symbol)` / `cv_targets_of(processor)`: a
  `CVTargetController` per CV input, a pseudo-controller with the symbol `cv:<port symbol>`:
  - range: the TTL's, else −1..1; base: the TTL default, else 0 (in range); not integer;
  - not one of the processor's controllers: not on its pages, not in its saved state, not sent to
    the engine; the manager keeps it (`cv_targets`) and its base (`cv_bases`);
  - setting its value (the detail view's control) sets the renderer's base (fast path);
  - `supports_modulation()` only while the renderer runs.
- **Which bindings** (`binding_refusal(source, zctrl)`, `add_binding` refuses with
  `last_refusal`):
  - CV outputs bind to CV inputs only, CV inputs take CV outputs only (phase 1: jalv control
    targets through the renderer are phase 2; LFOs and MIDI CC into CV inputs are phase 4/5);
  - only while the renderer runs;
  - never into a loop (below).
- **The configuration.** Every change of the bindings or sources (`_set_bindings`,
  `_set_sources`) runs `_sync_renderer()`: the CV sources, targets and bindings the renderer needs
  (slots added, updated, removed), one commit, the routes. A depth change goes through
  `set_binding_depth()` (the renderer's fast path; the UI's depth fader uses it). Removed ports are
  unregistered 0.25 s later (`gc`).
- **The tick never computes a renderer binding** (a native source or a `cv:` target is skipped).
  The tick thread reads the monitor (`poll_renderer()`, at most 50 times a second, also from the
  UI's `SourceTracker`): the sources' values and min/max, each CV target's `mod_offset` (its
  indicator: `get_effective_value()` = the renderer's), and the base a "set" binding made (kept as
  the controller's value and stored, not sent back).
- **Storage**: as other bindings, per ZS3 and snapshot, in the `"modulation"` key; the CV sources
  as PortSources, the CV targets' bases in `"cv_bases"`:

  ```json
  "modulation": {
    "sources": {"proc:1:outSine": {"type": "cv", "name": "Sine", "proc": 1, "port": "outSine", "range": [-1.0, 1.0]}},
    "bindings": [{"source": "proc:1:outSine", "target": [2, "cv:freqPort"], "depth": 0.5, "curve": "exp"}],
    "cv_bases": {"2:freqPort": 0.5}
  }
  ```

  `remap_state()` moves `cv_bases` with the processors (merges); ZS3 recall restores the bases of
  the restored processors; chain export and `purge_zs3()` keep only their processors' bases.
  Bindings to CV inputs are restored without the renderer too (dormant, stored again).

### Graph order and loops

- **Routes.** The manager's `get_renderer_routes()`: the source's port => `zynmod:cv_in_N`,
  `zynmod:cv_out_N` => the target's port. Autoconnect adds them to its required audio routes
  (`_audio_autoconnect`), so they come back after an engine restart and go with the binding. The
  manager asks for an autoconnect run at once (from a thread of its own).
- **Order.** With these connections JACK and PipeWire run the source, then zynmod, then the target
  in each cycle: 0 frames of latency (measured below).
- **Loops are refused.** In a graph loop one link is a period late, and which one depends on the
  connection history (design §3.3), so the renderer must never close one. zynmod is one JACK node:
  a binding is refused (with a message saying which processors) when any of the renderer's targets
  (with the new one) can reach any of its sources through the JACK graph (audio, MIDI and CV
  connections between clients, without zynmod's own), or is one of them. That includes:
  - modulating a processor from one that its audio (or MIDI) reaches, e.g. an earlier plugin of a
    chain from a later one;
  - a processor that is a CV source of one binding and a CV target of another (A => B, then B's CV
    output => C: zynmod => B => zynmod), and a plugin's own CV output into its own CV input.

  The check runs at `add_binding()` and at every configuration: a loop closed later (a route
  changed) takes the binding out of the renderer (logged once) until it is gone.
- **Learn.** While a UI watches the sources (`watch_sources()`, the modulation screen and learn),
  every CV output that no renderer target reaches gets a renderer input, so its value shows and
  moves; the others when bound.

### The UI

- `list_sources(manager, chain_id, tracker, chain_manager, target=None)`: CV outputs while the
  renderer runs; with a target only those it can take (a CV input: the CV outputs, without loops;
  another controller: no CV outputs). The Qt detail view and learn pass their target.
- `target_choices(processors, manager, source)`: the processors' CV inputs too ("bind to..." from a
  CV source lists only CV inputs).
- `SourceTracker`: the renderer's monitor; a CV source's min/max between two reads count for
  "moving" (a fast LFO doesn't alias). `LearnModulation` auto-picks only sources the target can
  take and shows the manager's refusal.
- **Qt**: the controller options get "CV inputs... (n)" while the processor has CV inputs and the
  renderer runs: a list of them, each opening its modulation detail view (its base control, its
  bindings, the CV outputs to add).

### Tests

- `tests/unit/test_modulation_renderer.py` (a stand-in renderer): the fallback, what is offered,
  the configuration, fast paths, loops, the monitor, "set" bases, storage.
  `tests/unit/test_autoconnect_cv_ports.py`: the renderer's routes made and removed.
  `tests/unit/test_qt_modulation.py`: the controller options' "CV inputs...".
- `tests/native/zynmod` (the real library):
  - `test_parity.py`: the C maths against the manager's tick and `get_send_value()` over random
    targets (linear, log, integer, toggle, enum, reversed ticks), bindings (depths, curves, modes,
    limits) and source values (bipolar, unipolar, beyond the range): **exactly equal**; the value
    mappings and the normalisation alone;
  - `test_offline.py`: per-sample processing equals the maths at every sample, the swap at a cycle's
    start, base/depth fast paths, slots and their reuse after the callback left them, the monitor
    (min/max since the last read), a concurrent writer thread;
  - `test_stress.py` (`stress.c`): the swap under ThreadSanitizer and AddressSanitizer;
  - `test_jack.py` (the session's dummy jackd): CV metadata on the ports, ports removed with their
    slots, **0 frames of latency and a bit-exact identity** through a source client => zynmod => a
    recorder, depth/curve per sample, and **no allocation in the callback** (an `LD_PRELOAD`
    counter, `rtcheck.c`, marks the callback's thread through the RT probe) over swaps, fast paths,
    monitor reads and slot changes.

### Measured (zynthian-stuff `results/2026-12-18-zynmod-p1`)

Arch VM (4 vCPUs, Threadripper 3960X host), 48 kHz, jackd2 (dummy) and PipeWire 1.6.12:

- **Latency**: a probe plugin's frame counter (jalv) => zynmod (identity) => a second probe's CV
  input, echoed: 0 frames at every one of ~960000 frames per run, at P = 128 and 256, on both
  servers; zynmod's output bit-exact.
- **Depth and curve**: AMS LFO => zynmod (exp +0.5 with limits, log −0.3) => AMS VCF: the output
  equals the C maths and zynthian's maths (as float) at every frame.
- **CPU** (the callback's time): 64 bindings (8 sources, 32 targets) 22-26 µs at P = 128, 37-50 µs
  at P = 256, under 1 % of the period; 2-3 ns per binding and frame; an empty callback 2-3 µs.
- **In zynthian** (the Qt UI, PipeWire): a chain with AMS LFO + AMS VCF, the binding made through
  the manager, the routes made by autoconnect, the output equal to the maths in the same cycle; the
  LFO's own CV input refused as a loop; the chain removed: binding, routes and ports gone.

### Packaging

The distribution recipes (nura-builds, arch-builds) don't build zynmod yet: they need to build
`zynlibs/zynmod` and install `libzynmod.so` into the zynthian library directory (as
`desktop/install.sh` does). Until then packaged builds run without the renderer (no CV sources or
targets offered). The Arch package of 2026-12-15 doesn't ship `libzyntpi.so` either.

### Not in phase 1

Kept for later phases (the design's §7): jalv control and parameter targets through the TPI ring
(slot 1, phase 2), jalv's output ring and control-output sources (3), Anton lanes and native LFOs
with a hash-based random S&H (4), MIDI CC sources and targets bypassing zmop (5), jalv sub-block
splitting (6). Not built either: the design's "routed" shortcut (a direct JACK connection for an
identity binding), a pool of spare ports for learn, order ports, ring targets with +P in loops.
