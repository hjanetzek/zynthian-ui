# zynmod: LV2 CV and control-output modulation

zynmod is the native modulation renderer (`zynlibs/zynmod`, a JACK client in zynthian's
process). It reads modulation sources (LV2 CV outputs; the ZM modulators it computes itself:
LFO, Random, MIDI CC, MIDI note; later jalv control outputs, Anton lanes), applies the bindings of [modulation.md](modulation.md) (depth, curve, limits, the
target's value mapping) and writes the targets (LV2 CV inputs, phase 1; jalv's control ports and
LV2 parameters through jalv's automation ring, phase 2; later MIDI CC). The design and the phases are in zynthian-stuff
`research/2026-12-18-lv2-modulation-renderer-design.md`.

This file describes what exists so far: phase 0 (metadata, autoconnect, the model), phase 1
(the renderer with CV => CV bindings), phase 2 (CV => jalv controllers through the ring) and
M2b (the ZM modulators rendered natively, with MIDI at its frames and the JACK transport).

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
identity binding), a pool of spare ports for learn. (Ring targets, order ports and +P in loops:
phase 2, below.)

## Modulation chains: amount and hold

A modulation chain's strip ([modulation.md](modulation.md) "Modulation chains") scales the bindings
of its sources. The renderer needs nothing new for it:

- **amount:** each binding gets depth × amount (`modulate` bindings; a `set` binding's depth is
  only its sign in `render_chunk`, so it is passed unscaled). A new amount goes through the depth
  fast path, `zynmod_set_depth()` (an atomic store), for each rendered binding of the chain: no
  table swap (`ModulationManager.strip_changed()`).
- **hold:** the chain's bindings are left out of `_sync_renderer()`: the table update removes them
  (and their source and target slots when nothing else uses them), the targets get their bases
  again. Released, the next table has them back with the current amount.

## Phase 2: CV => jalv controllers, through jalv's automation ring

A CV output of any LV2 plugin modulates an ordinary controller of a jalv (a control port or an LV2
parameter, `patch:Set`): the renderer writes the values into the jalv's timed automation ring
([modulation.md](modulation.md) "Timed automation"; jalv's `src/tpi.h`) with JACK frames on them.
Python configures; no value passes through Python.

```
  AMS_LFO-01:outSine ──► zynmod:cv_in_0 ─┐ callback: the maths per sample;         jalv (AMS_VCF-01)
  (a CV source)                          └ per cycle a SET + RAMP per target ──► ring 1 ──► "freq" (control port)
                         zynmod:order_out ───────────────────────────────────────► AMS_VCF-01:automation_in
                                          (no data: runs zynmod before the jalv, records due in the same cycle)
```

### The library

- **Areas.** `zynmod_area_open(fd, order_port)`: the memfd the jalv engine made for the jalv
  (`--automation-fd`); zynmod maps it itself (its own mapping, unmapped only after the callback left
  it, so a jalv restart or the engine freeing its area can't pull it away), checks it (`tpi_check`)
  and claims ring 1 (`TPI_SLOT_RENDERER`) with its pid: a free ring only, so there is one writer
  per ring. `zynmod_area_close(slot)` removes its targets too. 32 areas.
- **Ring targets.** `zynmod_target_tpi(area, control, map, base, flags)`: a control index (jalv's
  `set N`) with the controller's value mapping (`zynmod_map`, as phase 1) and base, flags
  `ZYNMOD_TPI_LOG` (geometric ramps: a logarithmic controller with min > 0) and
  `ZYNMOD_TPI_DISCRETE` (toggles, ticks, labels, integers: no ramps). Target slots 32..127 (the CV
  targets keep 0..31).
- **Records per cycle** (the callback, after computing every target's value per sample with the
  phase 1 maths):
  - a continuous target: `SET` of the value at the cycle's first frame, and a `RAMP` to the value
    at its last frame (`dur_us` = P − 1 frames) when it moves within the cycle; nothing while the
    value holds;
  - a discrete target: a `SET` at each frame the (mapped) value changes, at most 8 per cycle (then
    the latest at its frame);
  - all `TPI_FRAMES`, stamped `f0 + d`: **d = 0 while the order edge exists, else d = P** (below);
  - sorted by frame per area and written with one `tpi_write` per area and cycle.
  
  jalv evaluates the ring at each block start (its phase 1): the plugin sees the value of its
  block's first frame, a staircase of P frames. The ramps are there for jalv's sub-block splitting
  (the design's phase 6) and keep a segment going when the renderer stops.
- **Hand-over and recovery.**
  - A new target sends its records every cycle for `ZYNMOD_TPI_SETTLE_MS` (50 ms): records of
    another writer still due (the modulation tick's, at most `TIMED_LEAD` = 15 ms ahead) can't
    leave a stale value behind.
  - A reader that isn't attached (`n_targets` 0) or whose `reader_alive` doesn't move for
    `ZYNMOD_TPI_STALL_MS` (100 ms: jalv paused, e.g. during a state restore) isn't written to; when
    it counts again everything is sent again. The same after a full ring (records lost are counted).
  - A removed target gets a `SET` of its base and a `RELEASE` at the table swap (from the callback:
    still the ring's only writer). `zynmod_end()` writes the same as ASAP records after the client
    stopped, and unclaims the rings.
- **The order output** `zynmod:order_out` (audio, zeros, `signal-type` = `order`), registered at
  init. **The edge** of an area is the JACK connection `order_out` => its order port: zynmod checks
  it on the configuration side (`zynmod_gc`, after a connection changed: JACK's port-connect
  notification only bumps a counter) and the callback stamps by it. `zynmod_area_set_order(slot,
  mode)`: −1 from the connection (default), 0 no edge, 1 edge (tests, offline). `zynmod_area_info`:
  edge, delay, stalls, records, lost, and the ring's written/read/dropped/late/applied.
- `ZYNMOD_VERSION` 2.

### jalv: the order port

Our jalv fork, branch `ease` (since b899277, packaged as zynthian-jalv 1.12.1_git20261219; the
work was on `automation-order`): with **`--automation-order`** jalv registers an audio input
`automation_in` that carries nothing (never read; JACK metadata `signal-type` = `order` only with
`--jack-metadata`, as for its other ports) and prints `#AUT> order <port>` before its prompt. A connection to it makes
JACK and PipeWire run the writer first in each cycle. Autoconnect never gives it chain audio (by
its name and the metadata; a mono plugin's order port would otherwise get the right channel).

### The manager

- **What is offered** (`binding_refusal()`): a CV output binds to CV inputs (phase 1) and to every
  controller of a jalv with an automation ring that the ring can automate
  (`engine.timed_target_ok()`; `_ring_engine()`). Without the ring (an older jalv,
  `ZYNTHIAN_MODULATION_TIMED=0`, no libzyntpi) a CV source isn't offered for the controller
  ("its engine has no automation ring"). The pickers (`list_sources`, `target_choices`, learn) ask
  the manager for every pair.
- **One writer per controller.** A controller with a CV source's binding takes no Python source
  (LFO, MIDI CC, lane) and the other way round. A state that has both (restored) is rendered: the
  tick leaves the controller alone (`_r_owned`) and the Python sources' bindings wait.
- **The configuration** (`_sync_renderer`): the CV sources, the jalvs' areas (opened from
  `engine.timed_automation_fd()`, with `engine.timed_automation_order_port()`), the ring targets
  (control index `zctrl.graph_path`, `zynmod.map_of`, `zynmod.tpi_flags_of`, the base), the
  bindings; one commit; the routes (the CV ones and `zynmod:order_out` => the jalv's order port).
  Checked again every second while the renderer renders and when a jalv's area changed (a restart:
  the new area is opened, the old one closed).
- **The edge or +1 period.** The renderer is one JACK node: an edge zynmod => jalv T closes a loop
  when T reaches one of the renderer's CV sources through the JACK graph (or is one). Then there's
  no route and the area is set to no edge: its records are stamped one period ahead, a constant
  latency of P instead of 0. A jalv without an order port (an older package) gets the same. Ring
  bindings are never refused for loops, and CV bindings' loop check (phase 1) counts only CV
  targets.
- **Base and echo.** The controller's value is the base: the jalv engine sends it to the renderer
  (`zctrl.mod_renderer.renderer_base_changed()`), never to stdin. The monitor gives
  `zctrl.mod_offset` (the indicator, `get_effective_value()`) and the base a "set" binding made
  (kept and stored, not sent back), as for CV inputs. jalv prints no `#CTR>` for automated
  controls, and `ignore_engine_fb_modulated()` holds while `mod_offset` is set.
- **The jalv engine** keeps the area's memfd open (the renderer maps it from it), passes
  `--automation-order` where `jalv -h` lists it and reads `#AUT> order`. Once the ring is ready it
  asks jalv for its `controls` and learns every control index from the answer (values ignored):
  before, an index was only known after the controller's first echo, and a controller that never
  changed couldn't be written through the ring at all.
- **Hand-over from the tick.** A controller the tick modulated (an LFO) that a CV source takes over
  is dropped from the tick without a release; the renderer's records follow every cycle for 50 ms.
  The other way (the CV binding removed): the renderer's base + `RELEASE`, then the tick starts
  its own segments.
- Without the renderer: dormant bindings (stored), as in phase 1.

### Tests (phase 2)

- `tests/native/zynmod/test_tpi.py` (offline, a memfd area and a fake reader): the records per
  cycle with and without the edge, the values equal to `zynmod_eval` (log mapping, exp curve,
  limits), nothing while a value holds after settling, discrete SETs at their frames, CV and ring
  targets and two areas in one table, one writer per ring, no reader / a stall / a full ring,
  releases (also of a "set" binding), `zynmod_end`'s ASAP releases.
- `tests/native/zynmod/test_jack.py`: `order_out` and its metadata; a JACK client reading the ring
  as jalv does: with the connection each cycle's SET carries its own first frame's value (0 frames),
  without it the value of one period before, nothing late; the RT-safety check (no allocation in
  the callback) with ring targets written and released.
- `tests/unit/test_modulation_renderer_ring.py`: the manager (configuration, routes, one writer,
  hand-over, base, monitor, loops and old jalvs without an edge, restarts, fallbacks, pickers).
  `test_jalv_timed_automation.py`: the engine's fd, `--automation-order`, the base hook.
  `test_autoconnect_cv_ports.py`: order ports get no audio, the order route.
- jalv: `meson test` (`test_tpi_ring`, `test_tpi_time`) and `test/test_automation_e2e.py`, now with
  the order port (a same-cycle writer: 0 frames connected, one period not connected, nothing late).

### Measured (zynthian-stuff `results/2026-12-19-zynmod-p2`)

Arch VM (4 vCPUs, Threadripper 3960X host), 48 kHz, jackd2 (dummy) and PipeWire 1.6.12, P = 128 and
256; a frame-counter probe's CV => zynmod (identity) => tpi-probe's control port and parameter:

| Case | Latency at each block start (frames) |
|---|---|
| order edge (jalv `--automation-order`, connected) | **0** at every block (1874-3748 blocks per run), control port and parameter |
| no edge (not connected), the packaged jalv without an order port, a loop (no edge) | **P** at every block (256 / 128): constant |
| the edge made anyway in a loop | 1 frame, every record late: why it is never made |

- No jitter, no late, lost or dropped records (one VM xrun at P = 128: its cycle's records late).
  jalv's per-block evaluation adds its staircase within each block (0..P−1 frames).
- **Maths**: AMS LFO => exp curve, log mapping 20..20000 => the probe: the value at every block start
  equals `zynmod_eval` of the LFO's sample at that frame (float32), control port and parameter.
- **A real filter**: AMS LFO => AMS VCF's control `freq`: every record applied, none late.
- **CPU** (the callback's mean): 64 ring bindings, each target changing every cycle (a SET and a
  RAMP each): 27-33 µs at P = 128, 56-61 µs at P = 256, 1.0-1.2 % of the period (phase 1's 64 CV
  bindings: 22-50 µs). The reading jalv: +0.06-0.1 % CPU for 32 records per cycle.
- **jalv**: `meson test` and `test_automation_e2e.py` (with the order port) pass under
  pipewire-jack and jackd2.
- **In zynthian** (Qt UI, PipeWire): AMS LFO + AMS VCF, outSine bound to the VCF's `freq` through the
  manager: the routes (CV and order edge) made by autoconnect, the order port has no other source,
  edge on, records applied and none late, the base to the renderer, an LFO refused on `freq`; the
  chain removed: everything gone.

### Packaging (phase 2)

- **jalv**: the order port is in jalv's `ease` branch since b899277, packaged as zynthian-jalv
  1.12.1_git20261219 (Arch; Nura nura-builds 789b590). An older jalv has no order port: every ring
  target then runs at +1 period (measured: constant, correct).
- `libzynmod.so` and `libzyntpi.so` are built by both recipes' zynlibs loops (arch-builds ccbd9f4,
  nura-builds 0306e74): without libzyntpi there's no ring at all, without libzynmod no renderer.

### Not in phase 2

- jalv control outputs as sources (the output ring and `automation_out`, phase 3); Anton lanes in
  the renderer (4); MIDI CC targets (5). (The ZM LFOs, Random, MIDI CC and note sources: M2b, below.)
- The order edge is read from the JACK connections at the configuration side's next check (≤ 20 ms
  after the connection changed): a few cycles around a change may be stamped with the old delay.
- Continuous ring targets are computed per sample though only the first and last frame are written
  (a saving for later); `TPI_DUR_FRAMES` (ramp durations in frames) isn't used: µs, rounded.
- The renderer is still one JACK node: a jalv that is both a CV source and a ring target of the
  renderer gets no edge (+P), and CV cascades stay refused (phase 1).

## M2b: the ZM modulators natively

Modulation chains' ZM modulators ([modulation.md](modulation.md) "ZM modulators": LFO, Random /
S&H, MIDI CC, MIDI note) are computed by the renderer, per sample, while it runs. Their outputs are
renderer sources like CV outputs: a MIDI note's gate drives an envelope's CV gate input in the same
cycle, at the note's frame; synced LFOs follow the JACK transport. Python's model
(`zyngine/zynmod_modulators.py`) stays the configuration, the display and the fallback.

```
  ZynMidiRouter:ch0_out ─► zynmod:midi_in_0 ─┐ ZM modulators (dependency order): their     ┌─► zynmod:cv_out_0 ─► AMS_Envelope-01:gate
  (the modulation chain's zmop)              │ parameter targets, then their outputs       │
  JACK transport (zynseq's BBT) ─────────────┘ => bindings, as CV sources' ────────────────┴─► jalv rings, ZM parameters, the monitor
```

### The library

- **Units:** `zynmod_zm.c` (the modulators' maths, mirroring `zynmod_modulators.py`: the same
  operations in the same order, double precision), `zynmod_voices.c` (the voice allocator, its own
  unit: notes in, voice events out; the mono last-note allocator with legato is the one there is,
  a polyphonic one goes behind the same functions, design §4.2). ABI version 3.
- **Modulators:** `zynmod_zm_add(kind)` (`ZYNMOD_ZM_LFO`, `_RANDOM`, `_CC`, `_NOTE`; up to 32),
  `zynmod_zm_remove()`. Parameters are the controllers' values (zctrl units: phase in degrees,
  list indexes), `zynmod_zm_set_param(slot, ZYNMOD_ZP_*, value)`, an atomic fast path (no table).
  The state is per voice (`ZYNMOD_ZM_MAX_VOICES`, voice 0 used): a position (free: anchored as
  Python's `VoicePosition`, so a new rate goes on without a jump; synced: the transport's beat from
  the voice's offset), a note voice (gate, note, velocity, pressure); the parameters are shared.
- **Sources:** `zynmod_source_zm(zm, output)` (slots 32..63, no port; MIDI note: gate, velocity,
  pitch, aftertouch). Bipolar LFO/Random by their polarity parameter, the others unipolar. A MIDI
  CC before its first CC and velocity/pitch before the first note have no value: a "set" binding
  skips them (as the tick skips a source without a value), a "modulate" one adds nothing.
- **Cascades:** `zynmod_target_zm(zm, param, map, base)` makes a modulator's parameter a target
  (an LFO's rate modulated by another LFO, or by a CV output). The commit orders the modulators by
  their dependencies (Kahn; a modulator after those its parameters' bindings read); per chunk each
  modulator first renders its parameter targets (per sample, the target's value mapping), then its
  outputs; then the other targets. Same callback, same frame, no extra JACK stage. A circle (refused
  by the manager) is left out: the binding against the order is skipped.
- **MIDI:** `zynmod_midi_in()` registers a MIDI input `midi_in_N` (up to 16),
  `zynmod_zm_set_midi(zm, slot)` gives a modulator its input. The callback reads each input's
  channel events once per cycle (up to 256); a modulator applies them at their frame, before that
  frame's value: notes through the allocator (MIDI note; LFO and Random while retrigger is on: a
  starting voice restarts the LFO at its phase, Random takes its next value; legato notes don't),
  pressure and poly pressure, all notes off (CC 120/123); CCs by number and channel (MIDI CC).
- **Transport:** once per cycle `jack_transport_query()` (zynseq is the timebase master, BBT with
  1920 ticks per beat). The renderer keeps its own beat position:
  - rolling with BBT: a start (stopped => rolling) or a difference over 1/8 beat (a locate) jumps
    to the transport's position (a relocation: synced modulators align to the bar); a smaller
    difference changes the rate for a while (time constant 0.1 s), so the position stays continuous.
    zynseq repositions the transport at every tempo change (one cycle in JackTransportStarting),
    which is no start; and its ticks run at a new tempo a cycle before its BBT shows it, which the
    renderer follows afterwards: no jump, a lag of about one period for 0.2 s;
  - stopped or without BBT: it runs on from the last position at zynseq's tempo
    (`zynmod_set_tempo(bpm, factor, beats_per_bar)`, from Python; the BBT's tempo × the factor while
    rolling).

  `zynmod_transport_info()` (rolling, BBT, beats, bpm, relocations, the last difference). All synced
  modulators read the same position: two LFOs at 1/4 are in phase whenever they were made.
- **For tests:** `zynmod_offline_midi()`, `zynmod_offline_transport()` (a fake transport per cycle),
  `zynmod_offline_source_values()` (a source's values of the last cycle), and the maths alone:
  `zynmod_splitmix64` (`splitmix64(0) = 0xE220A8397B1DCDAF`), `zynmod_hash_unit`,
  `zynmod_voice_seed`, `zynmod_shape`.

### The manager

- **What it computes:** while the renderer runs (and has ZM support), every ZM processor is a
  renderer modulator (`_r_zm`), its outputs renderer sources (all of them, bound or not: the
  monitor gives the UI's values), `source.rendered` set. `send_controller_value` of the ZM engine
  passes each controller on (`zm_param_changed()`: the fast path; a parameter target's base).
- **MIDI:** `zm_midi_spec(proc)`: notes (MIDI note; LFO and Random for retrigger) from the
  modulation chain's zmop (`("chain", id)`, the chain's `midi_in`), a MIDI CC from its device
  (`("device", uid)`) or all inputs (`("devices", None)`); one renderer MIDI input per spec.
  `get_renderer_midi_routes()`: autoconnect resolves the specs at every MIDI run
  (`add_renderer_midi_routes`), so they follow zmops and devices. A chain's MIDI channel or a CC's
  device changing: the next poll configures again.
- **Routing** (`binding_refusal`, `binding_path`; the pickers follow):

  | source | target | path | latency |
  |---|---|---|---|
  | ZM output (rendered) | CV input | `renderer-cv` | exact |
  | ZM output (rendered) | jalv controller with a ring | `renderer-ring` | exact / +P |
  | ZM output or CV output | a rendered ZM modulator's controller | `renderer-param` | exact |
  | ZM output (rendered) | any other controller | `tick` (the monitor's value) | tick |
  | Python source (a lane) | a ZM controller | `tick` (into the parameter through the engine) | tick |

  Refused: circles between ZM modulators (or a modulator onto its own controllers); a second
  writer on a renderer target (a lane and a ZM or CV source); a CV loop through ZynMidiRouter (the
  note modulators read it: a CV target feeding it would close a loop). Amount and hold as for CV
  sources (depth fast path; hold takes the bindings out, the modulators stay for the meters).
- **Tempo:** zynseq's tempo, factor and beats per bar to the renderer when they change (at the
  configuration and the ≤ 50 Hz poll).
- **Values for the UI:** a rendered source's value is the monitor's (`poll_renderer`, ≤ 50 Hz;
  `get_value()` polls rate-limited itself, so a meter of an unbound modulator moves without a
  tick). Python's models still get their MIDI from the UI's path (they're the fallback).
- **Fallback:** without libzynmod, without JACK, `ZYNTHIAN_MODULATION_RENDERER=0`, or a library
  without ZM support: Python computes the ZM modulators as in M2 (the tick; no CV inputs).

### Limits

- **Patch cables:** an envelope plugin gated by a ZM note (a CV target of the renderer) can't also
  be a CV source of the renderer (zynmod is one JACK node: refused as a loop). Its output reaches a
  VCA through a direct JACK connection (a patch cable, kept by autoconnect but not stored in
  snapshots: patch chains, design §3).
- **CPU:** LFOs are computed per sample with libm's `sin` for exact parity with Python (about
  21 ns per LFO and sample in the VM, below); evaluating them per grain and interpolating
  (design §3.4d) would cut it at the cost of exact parity.

### Tests

- `tests/native/zynmod/test_zm.py` (offline): the hash pinned and equal to Python's; shapes; LFO
  (all shapes, rates, phases, polarity, a rate change, retrigger at the note's frame), Random
  (seeds, smoothing, retrigger), MIDI CC (channel filter) and MIDI note (random note streams with
  legato, pressure, poly pressure, all notes off) **frame by frame equal to the Python models**;
  synced LFOs at all 16 divisions within 1e-9; two synced LFOs in phase and aligned at the start;
  tempo changes without a jump; a reposition while rolling is no restart; the gate's edge at the
  note's frame through a CV target; a "set" binding waiting for the first CC; a cascade equal to
  Python's model fed with the binding's rate per frame; a circle left out; the monitor.
- `test_jack.py`: a MIDI source => `midi_in` => the gate => `cv_out` => a recorder: the edges at the
  notes' frames, in the same cycle; the RT allocation check with ZM modulators, MIDI inputs and a
  cascade; `stress.c` (TSan, ASan) with modulators, their sources, parameter targets and MIDI inputs.
- `tests/unit/test_modulation_renderer_zm.py`: the configuration, parameters, MIDI specs and
  routes, the paths, refusals, amount and hold, pickers, the graph model, the fallback,
  autoconnect's resolution.

### Measured (zynthian-stuff `results/2026-12-19-modchains-m2b`)

Arch VM (4 vCPUs, KVM), PipeWire, 48 kHz, 1024 frames; zynthian with this branch, a modulation
chain on MIDI channel 1 (ZM MIDI note, AMS Envelope, two ZM LFOs synced to 1/4), AMS VCO2 => AMS
VCA Lin; notes through a virtual ALSA MIDI device:

- **Gate:** 18 notes (legato among them): every gate edge on `zynmod:cv_out_0` at exactly the frame
  of its note event on the zmop's output (offsets 207..973 in the cycle), legato notes without an
  edge; the AMS envelope's output starts in the same frame; the pitch output at the note's frame.
- **Transport:** the two LFOs identical at every frame; at the start relocated to the transport's
  position; phase error against zynseq's BBT median 7 frames (its tick, 1/1920 beat); tempo
  changes 120 => 150 => 90 bpm without a jump (the largest deviation from the slope 4e-5 per
  frame), the lag after a change (up to a period) settled in 0.19 and 0.26 s; stopped: runs on.
- **CPU** (zynmod's callback time, `cpu-result.json`): an empty callback 1.5 µs; per modulator and
  1024-frame cycle (21.3 ms) an LFO 21-23 µs (about 0.1 % of the period; libm's `sin` per sample),
  Random 10 µs, MIDI note 3 µs; a binding to a CV input about 3 µs more. 32 LFOs: 0.67 ms per cycle
  (3 % of a core on this x86 host; a Pi is several times slower: measure there).
