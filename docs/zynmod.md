# zynmod: LV2 CV and control-output modulation

zynmod is the native modulation renderer (`zynlibs/zynmod`, a JACK client in zynthian's
process). It reads modulation sources (LV2 CV outputs; the ZM modulators it computes itself:
LFO, Random, MIDI CC, MIDI note, Envelope, Slew; later jalv control outputs, Anton lanes), applies the bindings of [modulation.md](modulation.md) (depth, curve, limits, the
target's value mapping) and writes the targets (LV2 CV inputs, phase 1; jalv's control ports and
LV2 parameters through jalv's automation ring, phase 2; later MIDI CC). The design and the phases are in zynthian-stuff
`research/2026-12-18-lv2-modulation-renderer-design.md`.

This file describes what exists so far: phase 0 (metadata, autoconnect, the model), phase 1
(the renderer with CV => CV bindings), phase 2 (CV => jalv controllers through the ring),
M2b (the ZM modulators rendered natively, with MIDI at its frames and the JACK transport) and the
MPE expander (polyphonic modulation: per-voice ZM modulators delivered to LV2 synths as MPE).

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
- **The graph's nodes** (`jack_client_graph()`): clients, with two refinements against false loops
  (2026-12-21, the Duet: "AMYX feeds ZynMidiRouter" refused per-note modulation):
  - **a connection into a physical port ends there:** the driver plays it and captures the next
    period's input, so a driver client with outputs and inputs (jackd's `system`: audio playback
    and MIDI capture; netjack's too) doesn't link a synth's audio to the router's MIDI input;
  - **ZynMidiRouter's ports are nodes of their own** (`ZynMidiRouter:dev0_in`, `…:ch0_out`): an
    input reaches the outputs routed from it (`lib_zyncore.zmop_get_route_from(zmop, zmip)`, the
    port names mapped to zynmidirouter.h's ZMIP/ZMOP indices; the superset of the active-chain mode's
    targets; unknown ports and no library: all). What the renderer reads from the router is the
    chain's zmop port (`chain.midi_in`; an expander also its chain's MIDI tools), so audio → audio2midi
    → a router input not routed to the chain is no loop; one routed to it is. A client-level graph
    (the tests') with the router as one node `ZynMidiRouter` still matches every router port.
- **Learn.** While a UI watches the sources (`watch_sources()`, the modulation screen and learn),
  every CV output that no renderer target reaches gets a renderer input, so its value shows and
  moves; the others when bound. The synths of the per-note chains' expanders (requested ones too)
  count as targets here: their CV outputs (AMYX Modal Synth's `cv_out_1/2`) aren't watched, since
  renderer => synth => renderer would be a JACK loop. A watch input never counts in the loop checks
  (they leave zynmod's own connections out).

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
    another writer still due (the modulation tick's, at most the lead ahead: 15 ms, 31.3 ms at 1024 frames) can't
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
  (`zctrl.mod_renderer.renderer_base_changed()`), and to jalv as `base N V`, never as a `set` (it
  would reach the plugin for a block): jalv keeps it for `save preset` / `save state`, which store
  the base, not the automated value (modulation.md "Timed automation"). The monitor gives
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
S&H, MIDI CC, MIDI note, and the Envelope, [below](#the-zm-envelope)) are computed by the renderer, per sample, while it runs. Their outputs are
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
  operations in the same order, double precision), `zynmod_voices.c` (since 2026-12-23 zynmpe's `mpe_alloc.c`:
  [zynmpe.md](zynmpe.md); the voice allocator, its own
  unit: notes in, voice events out; the mono last-note allocator with legato is the one there is,
  a polyphonic one goes behind the same functions, design §4.2). ABI version 3.
- **Modulators:** `zynmod_zm_add(kind)` (`ZYNMOD_ZM_LFO`, `_RANDOM`, `_CC`, `_NOTE`; up to 32),
  `zynmod_zm_remove()`. Parameters are the controllers' values (zctrl units: phase in degrees,
  list indexes), `zynmod_zm_set_param(slot, ZYNMOD_ZP_*, value)`, an atomic fast path (no table).
  The state is per voice (`ZYNMOD_ZM_MAX_VOICES`, voice 0 used): a position (free: anchored as
  Python's `VoicePosition`, so a new rate goes on without a jump; synced: the transport's beat from
  the voice's offset), a note voice (gate, note, velocity, pressure); the parameters are shared.
- **Sources:** `zynmod_source_zm(zm, output)` (slots 32..95, no port; MIDI note: gate, velocity,
  pitch, aftertouch, key tracking, release velocity, note age, per-note random:
  `ZYNMOD_ZM_OUTPUTS` 8). Bipolar LFO/Random/Envelope/Slew and the note's random output by their
  polarity parameter, key tracking always, the others unipolar. A MIDI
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
  pressure and poly pressure, all notes off (CC 120/123); CCs by number and channel (MIDI CC, with
  its optional smoothing: a one-pole lag from the CC's frame, `ZYNMOD_ZP_SMOOTH_TIME`, ABI 6).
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
  zmop of the modulator's chain (`("chain", id)`, the chain's `midi_in`: a modulation chain's, or
  an instrument chain's for its local modulators, [modulation.md](modulation.md) "Local
  modulators"), a MIDI CC from its device
  (`("device", uid)`), all inputs (`("devices", None)`) or, with the input "chain", the inputs
  routed to its chain on the chain's channel (`("chain_cc", (id, channel))`: a synth chain's zmop
  drops CCs, so not the zmop's output); one renderer MIDI input per spec.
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

## Per-note modulation: the MPE expander in the instrument chain

**Per-note modulation** is an option of an instrument chain whose synth takes MPE (design:
zynthian-stuff `research/2026-12-20-per-note-modulation-and-clip-lanes-design.md` §2 "Design A"; the
expander itself: `research/2026-12-19-modulation-chains-and-graph-design.md` §4 and its "Polyphony
decisions"). On, the chain gets an **MPE expander** in its MIDI path, ahead of the synth: the renderer
gives every note a voice and an MPE member channel, runs the chain's **local ZM modulators per voice**
and sends the notes plus each voice's pitch bend, channel pressure and CC74 (timbre), frame-stamped,
to the synth. The chain keeps its single MIDI channel: a keyboard or the sequencer plays it as before,
and an envelope or a retriggered LFO works per note without MPE hardware. The user's decisions
(2026-12-20): per-note modulation **replaces** the poly mode of modulation chains (no migration of old
snapshots); the chain takes all MIDI channels only with the explicit option **"MPE controller
input"**; the reduction **mean**; chains without it run the same modulators mono.

```
  chain's zmop (or last MIDI tool) ─► zynmod:mpe_in_N ─┐ allocator: a voice (member channel) per note;   ┌─► zynmod:mpe_out_N ─► synth:midi_in
  (ZynMidiRouter:chK_out)                              │ per-voice ZM modulators => per-voice targets;  │   (notes on channels 2..N+1,
                                                       └ incoming expression added ─────────────────────┘    bend / pressure / CC74 per voice)
```

### The input: the router's output ring (note ids g5, ABI 14)

- `zynmod_expander_set_ring(slot, ring, mode)`: the chain zmop's output ring (zyncore `zmop_get_out_ring()`, a
  zynring v2 of `zynring_midi`: the router's events with their note ids and MPE marks). A cursor is claimed on the
  configuration side and published to the callback (as the clip lanes ring's); an evicted one (the router's
  watchdog) is taken up again (`ring_resumed`). The JACK edge `chK_out → mpe_in_N` stays: the router runs first.
  - `ZYNMOD_RING_INPUT`: the ring **is** the input: this cycle's records with their ids and flags (one of an earlier
    cycle at frame 0: `ring_stale`; a later one waits). The port's events are merged by frame (2026-12-23): one with
    the frame and bytes of a ring record is the zmop's own (skipped), any other comes from another source feeding the
    port (a chain source processor such as Anton, a manual JACK connection) and plays as without a ring, a note with a
    stand-in (`port_extra` counts them); SysEx from the port (the ring has none). Before, the port was read for SysEx
    only and such sources were silent. The manager uses ring mode when no MIDI tool sits between the zmop and the
    expander.
  - `ZYNMOD_RING_PAIR` (the design's §5.1): the port is the input (MIDI tools, or other chains' MIDI into the chain);
    the ring's note on / off records wait two periods for their port events: one of the same kind, channel and key
    at the record's frame takes its id (a pass-through tool), else the oldest within two periods (a delaying tool);
    the rest (a tool's own notes, chain-to-chain MIDI) get stand-ins (`standins`), and a note-off without an id
    ends its key's oldest voice, so no voice sticks (the stress test of design R3,
    `tests/native/zynmod/test_note_id_input.py`). `paired` counts the ids taken.
- The voices are keyed by the ids (the allocator: note on / off by id, poly pressure by its id's voice).
- `zynmod_midi_in_set_ring(slot, ring)`: a ZM MIDI input of a chain's notes (the manager's `("chain", id)` input:
  the chain's zmop) reads the ring instead of its port: the mono allocator and a mono Lanes modulator get the ids.
- The manager (`_sync_router_rings`) attaches them after each configuration: an expander's mode by its chain
  (MIDI tools or a chain routing MIDI into it: pair), every "chain" MIDI input.
- **MPE zones** (`ZYNMOD_EP_INPUT`: 0 auto, 1 plain, 2 lower zone, 3 upper zone, 4 both): a channel's role (master,
  member, plain) follows the zones. Auto reads an MCM on channel 1 (the lower zone) and on 16 (the upper; an
  overlapping zone shrinks), and a ring record's marks (`ZYNRING_MIDI_MPE` / `_MASTER`: the router's zones for an MPE
  device). A zone master's messages go to the synth's master channel (the output is a lower zone) and to the master
  part of its zone's voices. `zynmod_expander_stats.input_mpe`: bit 0 lower, bit 1 upper. The zones, the input's
  decoding and the member-channel output are zynmpe's (`mpe_zones`, `mpe_decode`, `mpe_encode`: [zynmpe.md](zynmpe.md));
  an upper zone of 15 has channel 1 as a member (until 2026-12-23 it stayed plain).
- **Master values replayed:** each zone keeps its master's bend, pressure and timbre; a voice starting a note of the
  zone starts with them (its Note modulator's bend, pressure and timbre outputs), not at rest (as omx-clap's
  `mpe_note_start`). The synth gets the master channel itself.

### Phase 3 (note ids, 2026-12-23; ABI 15)

- **Chain-to-chain MIDI** reaches the expander through the chain's zmop (the router's return stages,
  docs/architecture.md "Chain-to-chain MIDI"): the expander stays in ring-input mode with other chains' MIDI coming
  in; pair mode is for MIDI tools in the chain itself, or chains fed past their zmop
  (`zynautoconnect.direct_chain_inputs`).
- **Notes from MIDI tools** (`ZYNMOD_EP_TOOL_NOTES`, the chain's per-note option "Notes from MIDI tools: rest
  values / follow the original note's lanes", saved as `per_note.tool_notes: "follow"`): a note whose ring record has
  a **parent** (`zynring_midi.parent`: only producers that know it exactly give one, ZM Arp below) gets, with
  "follow", the parent's clip lanes **from where the parent's curves are at the derived note's start** (its
  `beat_on` is the parent's note-on beat: an arpeggio of a held note with a sweep sweeps across the arp notes; not
  "from 0"). The renderer keeps copies of zynseq's last 16 note-on records while an expander follows parents
  (`LANE_CACHE`: the parent's record has long left the lanes ring when an arp note starts), with their note-on
  beats (moved by a relocation as the voices'). `zynmod_lanes_stats.followed` counts them. Without "follow", and for
  notes without a parent (an LV2 MIDI tool's: router ids without parent), the lanes' rest values. Mono Lanes
  modulators (no expander) don't follow parents.
- **A per-source "Repeated key"** (`zynmod_set_source_repeat(zmip, mode)`: `ZYNMOD_REPEAT_CHAIN`, `_NEW_VOICE`,
  `_RETRIGGER`): the expander takes a note-on's mode from its ring record's source input (the device's override),
  else the chain's option. Set by autoconnect from the devices' "Repeated key" option (by uid, saved with the MIDI
  capture state as `repeat_key`; Tk and Qt device options).
- **The chain's MPE controller input zone** (`chain.mpe_input_zone`, per-note page: lower / upper / both / auto;
  saved as `per_note.mpe_zone`): the expander's input mode 2 / 3 / 4 / 0. With the device's own zone option
  (docs/modulation.md "MPE devices") an upper-zone device's master bend on channel 16 reaches the voices
  (tests/scenarios 042, 043).

- **A note without a curve leaves a "set" binding at its target's rest** (2026-12-23, scenario 050): for bindings in
  "set" mode a Lanes output counts only while its voice's note has breakpoints in that lane (`zm_state.lane_set_fv`,
  the renderer's `nsvalid` / `pvsvalid`); without (no record, an empty lane) the target keeps its own rest value (MPE
  timbre / CC74 64, pressure 0, pitch the centre, a parameter its base) instead of the lane's rest value (0).
  "Modulate" bindings add the lane's rest value as before (the MPE round trip relies on it). A poly Lanes output
  reduced for a mono target isn't covered.

- **The voices' notes in the stats** (ABI 18): `zynmod_expander_stats.voice_id`, `voice_parent`, `voice_flags` per
  voice (the id the voice's note is keyed by, its record's parent and flags: REPLAY, STANDIN, ...), `parents_in` (note
  ons with a parent) and `replay_in` (of them with `ZYNRING_MIDI_REPLAY`). REPLAY is counted and kept, not acted on
  yet. Anton's note ring is an expander input like ZM Arp's (docs/anton-engine.md "Note ids").

### Note ends: releasing voices and choke (ABI 16)

The design: zynthian-stuff `research/2026-12-22-note-ids-design.md` "Decisions (user, 2026-12-23): derived-note
modulation, NOTE_END". A voice's note off doesn't end its sound: the synth's release goes on. The expander keeps such
a voice **releasing** until its **end**, and only then is it free.

- **Voice states** (`ZM_VS_*`, `zynmod_expander_stats.voice_state`): 0 idle (never used), 1 held, 2 sustained (the
  pedal), 3 **releasing** (its note off came, the synth's voice may still sound), 4 **ended** (free). `zm_alloc_end(a,
  voice)` ends a releasing voice.
- **Stealing order:** a note takes a free voice (idle first, then the one released longest ago), else the oldest
  releasing one (released longest ago; its ON event says `releasing`, `releasing_taken` counts them), else the oldest
  sounding note (a steal). With a fixed release time this is the order of before (oldest released first); with the
  synth's ends a voice whose sound still goes on isn't taken while another is silent.
- **The modulation runs until the end:** a releasing voice is rendered (its ZM Envelope's release, LFOs, clip lanes:
  a voice's lanes past its note's last breakpoint hold their last value), its per-voice targets are sent; an ended
  voice is not (no traffic).
- **The end, with the synth's note ends** (`ZYNMOD_EP_NOTE_ENDS`, the CLAP engine sets it once its plugin reported
  one, [docs/clap-engine.md](clap-engine.md) "Note ends"): `zynmod_expander_note_end(slot, chan, key, kind)` (any
  thread, lock-free: a 256-entry multi-producer queue per expander, a slot claimed by CAS and published by its
  sequence; full: -1 and `ends_dropped`). The callback takes the queue at its next cycle's start, before the cycle's
  input. `chan` is the member channel the expander played the note on (voice + 1), `key` its key. Per voice the
  expander keeps the keys of the notes it sent there without an end yet (8, oldest first): the end goes to the
  oldest of its key, so an older note's end (a choked note, a key repeated fast on the same voice) doesn't end the
  voice's newer note (`ends_unmatched` counts ends of no note). The voice's own note's end ends a releasing voice; one
  while its key is still held (a one-shot the plugin ended) ends the voice at its note off (`ends_held`). Kinds:
  `ZYNMOD_END_PLUGIN` (`ends_in`), `_TIMEOUT` (clapjack sent no end within 2 s of the note off; the voice ends too,
  `end_timeouts`), `_LOST` (clapjack's queue overflowed: every releasing voice ends, `ends_lost`). At the latest a
  releasing voice ends `ZYNMOD_END_CAP_MS` (5 s) after its note off (`ended_by_time`). The ends come at clapjack's
  main-loop rate, so an end is applied one to a few periods after the sound ended.
- **The end without them** (LV2 synths, external MPE devices, a CLAP plugin before its first end): the chain's
  **release time** (`ZYNMOD_EP_RELEASE_MS`, the per-note setting "Release time", default 0.5 s, saved as
  `per_note.release` in seconds): a releasing voice ends that long after its note off, **and not before the ZM
  Envelopes following the expander are idle for it** (an envelope releasing longer keeps it; the release time is the
  minimum). Checked at each cycle's start (`ended_by_time`).
- **Choke on stealing** (`ZYNMOD_EP_CHOKE`): a note taking a voice that still sounds (a steal) or releases gets **all
  sound off (CC 120) on the voice's member channel** after the stolen note's note off and before its note on (legato
  steals excepted). clapjack turns CC 120 on a channel into a NOTE_CHOKE of every key of that channel for a note port
  taking CLAP notes only: on a member channel that's the one voice. The manager sets it only for such a port
  (`--describe`'s `notes.supported` == `["clap"]`); a port also taking MIDI (Surge XT) gets CC 120 as MIDI, which may
  cut all its voices, and an LV2 or external synth reads CC 120 as MIDI too: those keep the note off only. `chokes`
  counts them.
- **Parent lifetime** (derived notes, "during the parent's life"): a note whose parent (its ring record's) plays in
  the same expander (`tool_notes` on) follows the parent's clip lanes until the **parent's voice ends** (not its note
  off; or takes another note), then its lanes hold their values from that cycle on (`zm_lane_voice.hold_beat`). A
  parent that doesn't play there (ZM Arp's held keys: the arp consumes them) is followed as before (its record's
  curves, which hold their last value past their end).
- **The manager** (`zynthian_modulation._sync_renderer`): the chain's `per_note_release` → `release_ms`; a synth
  engine with `set_note_end_target` (the CLAP engine) is told its expander `(renderer, slot)` and posts its ends
  there; `note_ends` from the engine's `reports_note_ends`, `choke` from its `chokes_voices()`. The per-note page
  (Qt) shows the release time for chains without note ends, "Voice ends: the synth's note ends (CLAP)" for a CLAP
  plugin that reports them, and the voices now ("Now: N sounding, M releasing, K free", as the page opens).
- **ABI 16:** `zm_voice_event.releasing`, `ZYNMOD_EP_RELEASE_MS` (was `TAIL_MS`), `ZYNMOD_EP_NOTE_ENDS`,
  `ZYNMOD_EP_CHOKE`, `zynmod_expander_note_end`, `ZYNMOD_END_*`, the stats' end counters, `ZM_VS_ENDED`;
  `zynmod_alloc_run` takes `0xF4 VOICE` as `zm_alloc_end` (the parity tests).
- **Not yet:** frame-accurate ends (clapjack's return ring: the lines are main-loop rate); "during the parent's
  life" with the parent voice's live modulation (MPE expression, its LFOs) rather than its stored curves; ends for
  mono chains (no expander: nothing to free).
- **Tests:** `tests/native/zynmod/test_note_ends.py` (ended before releasing, releasing oldest first, timeout, lost,
  an older note's end, an end while held, choke on steal and on a releasing voice only with the option, the release
  time and a following Envelope, modulation until the end, fast repeated notes with ends, a child following its
  parent until the parent's end, the allocator's parity with ends); `tests/unit/test_clap_engine.py` (the `#NOTE>`
  lines), `tests/unit/test_mpe_expander.py` (the release time, the engine hook); scenario 090.

### The CLAP output mode: the note ring (N3, ABI 19)

The design: zynthian-stuff `research/2026-12-22-note-ids-design.md` "N3" (agreed with anton-zynthian and clapjack).
When the chain's synth is a CLAP plugin (clapjack) whose note input takes CLAP notes, the expander plays it through a
**note ring** besides its MIDI port: a zynring v2 of `zynring_midi` records in shared memory (`zynring.h` "Per-note
expression"), with the notes, their expression and per-note parameter modulation **by note id**.

- **The ring:** `zynmod_note_ring_create()` makes it (`ZYNMOD_NOTE_RING_SIZE` 1024 records, a memfd: clapjack gets
  it with `--notes-fd` at its start or opens `/proc/PID/fd/N` at `notes attach`); `zynmod_expander_set_note_ring(slot, fd)` maps it as the expander's (its
  own mapping: the fd may be closed; < 0 none). The callback takes a new ring at its cycle's start (acked: the old
  mapping goes then) and runs the producer's watchdog on it once per cycle. The ring goes with the expander, at the
  garbage collection after the callback ran the table without it (its note offs are in the ring by then).
- **The mode:** on while a reader is live on the ring (clapjack attached; `note_ring_live`), per cycle. Then:
  - every note on and off the expander sends on a member channel is also a ring record (a copy: the port still
    gets it, clapjack skips its JACK notes while attached), with the voice's note id (a note off: the id of the
    note on its channel), the parent, STANDIN for the expander's own stand-ins, REPLAY from the input's record;
  - the voices' **pitch, pressure and timbre** (the per-voice targets plus the incoming expression) go to the ring
    as UMP records (per-note pitch bend over ±48 semitones from the note's key, poly pressure, registered per-note
    controller 74), not to the port; the extra CCs (cc1–3) stay MIDI CCs on the member channels;
  - the **per-voice parameter targets** (`zynmod_target_mpe_param(expander, param_id, map, base)`, dimension
    `ZYNMOD_MPE_PARAM`, `ZYNMOD_MPE_PARAMS` 8 per expander: a CLAP plugin's per-note modulatable parameters) are
    rendered per sounding voice and go as PARAM records: the offset from the parameter's own value (the base),
    by the voice's note id; without the mode they render nothing;
  - the records are made as the port's expression (every `ZYNMOD_EP_STEP` frames when they changed, at a note on,
    at an incoming change; compared at 16 bits, PARAMs at 1e-5 of the range) and written in the port's order: an
    id's expression and PARAM records **right after its note on** (`x_order`, class 3), never before it; the
    frame is the JACK frame of the cycle's event (due in the same cycle: the expander runs before clapjack);
  - a mode change sends every value again (the other way); a reader evicted by the watchdog: MPE on the port
    until it resumes.
- **The expander's end:** its sounding notes' offs go to the ring too (by their ids) at the table swap.
- **Note ends** keep working: clapjack reports `#NOTE> end ID KEY CHAN` with the ring's ids, the key and the member
  channel of the note record, which the expander maps as before.
- **Ring input** (ZYNMOD_RING_INPUT): a note's expression records (Anton's, later the router's) are read in ring
  order, after their note on: the voice of the record's id (held or sustained) follows them as MPE input's member
  channel expression (its incoming bend, pressure, timbre: the MIDI note modulator's outputs, the per-voice
  targets' deviations); a record for an id no voice plays is skipped (`expr_unknown`); PARAM records are not for
  the expander (`params_in`). A producer's JACK port stays MIDI 1.0 (Anton's: a note's pressure as poly pressure
  there, a UMP record on the ring): a port poly pressure at a UMP pressure record's frame and key (the UMP's note) is
  that record's copy and skipped, as the port's other copies are.
- **Stats (ABI 19):** `note_ring`, `note_ring_live`, `ring_notes_out`, `ring_expr_out`, `ring_params_out`,
  `ring_dropped`, `ring_evicted`, `expr_in`, `expr_unknown`, `params_in`, `expr_clamped`.
- **The manager:** the CLAP engine makes and attaches the ring when it gets its expander
  (`set_note_end_target`, docs/clap-engine.md "The note ring"); a binding from a per-voice source (the chain's
  poly modulator) to a parameter its CLAP synth modulates per note (`"per_note"` of clapjack's parameter line) is a
  per-voice parameter target (`_r_ntargets`), not a ring target with a reduction; mono sources to the same
  parameter stay ring targets.
- **Tests:** `tests/native/zynmod/test_note_ring.py` (notes, expression and PARAM records after their note on, no
  per-voice expression on the port, MPE without a reader and every value anew when one attaches, eviction, the
  expander's end, ring input's expression records, the ring between two processes by memfd and by name).

### TPI_MOD for CLAP parameters (N3, ABI 19)

A ring target with `ZYNMOD_TPI_MOD` (Python's `tpi_flags_of`: a CLAP parameter clapjack marks `"modulatable"`)
gets `TPI_MOD` records instead of SET and RAMP values: the offset of the rendered value from the target's base
(the parameter's own value, `zynmod_set_base`), a MOD at the cycle's first frame and one ramped to its last (as SET
and RAMP; a discrete one MODs at its changes). clapjack makes them CLAP PARAM_MOD: the value stays (presets, the
state, the plugin's window keep it). A removed target gets a RELEASE only (the offset back to 0). LV2 controls and
CLAP parameters without the mark keep SET/RAMP values. Tests: `tests/native/zynmod/test_tpi.py` (the TPI_MOD part).

## ZM Arp: the native arpeggiator (phase 3, 2026-12-23)

**Why native:** an LV2 MIDI tool (jalv: MIDI 1.0 atoms) loses the note ids; its notes can't be traced to the note
they came from, so per-note modulation and clip lanes can't follow them (no heuristics: decided 2026-12-23). ZM Arp
knows the input note of every note it plays: each output note gets a new id (origin `ZYNRING_ID_ZYNMOD` = 5) whose
**parent is the exact held note** (also with the same key held twice, or notes an octave apart over two octaves).
Later: CLAP note effects in the CLAP engine if they keep the relation; stacking LV2 MIDI tools as N instances with a
selector (one per voice) is a separate idea.

- **The core** (`zynmod_arp.{h,c}`, plain C, `zm_arp_process`): modes up, down, up-down (the ends once), random, as
  played; a rate in steps per beat on the transport's beat grid (1/4, 1/8, 1/8T, 1/16, 1/16T, 1/32); 1-4 octaves
  (octave-major: the notes, then an octave up); gate 5-100 % of a step; latch (released keys stay until a new key
  after all were up). The first note plays at once when the first key goes down, the next ones on a grid: the
  transport's beat grid while it rolls (`zm_arp.rolling`, set by the client each cycle); while it doesn't (stopped,
  starting) a step after the first note, the key down's own grid. A grid step less than a quarter step after the last
  note played is that note's own (the key down's: the sequencer's notes come a little early on the transport's
  quantised ticks; a free step just before the transport started or repositioned); a note held two beats at 1/16 and
  120 BPM plays 8 (tests). A transport jump (the sequencer starting at beat 0 while the arp ran free at beat 95)
  moves its grid (`zm_arp_relocate`). The steps are kept as beats (`next_beat`): a rate change goes on at the new
  rate from the next step. Other channel messages pass at their frames.
- **Why the free grid starts at the key (2026-12-23, scenario 013's ninth note):** zynseq starts the transport and
  sends its first note in the same cycle; JACK applies the start a cycle or more later (PipeWire: up to a few
  periods), so the arp sees the note while the transport is stopped. On the free-running beat's grid the next step
  came anywhere up to a step later, and when it came before the transport rolled it was a second note 0.02-0.04 s
  after the first, then the transport's grid (8 % of the runs on PipeWire x86_64). A step after the key down agrees
  with the transport's grid (the key down is the transport's beat 0), and the relocation's step a quarter step after
  the last note is that note's own. ABI 17 (the `zm_arp` fields: `rolling`, `next_beat`, `last_beat`,
  `grid_rolling` for `next_step`; zynmod.py `ArpCore(rolling=)`).
- **The JACK client** `zynmod_arp` (opened with the first arp; `zynmod_arp_add/remove/set_param/set_input_ring/
  get_ring/info`): per arp `arp<slot>_in`, `arp<slot>_out` and an output ring (zynring v2 of `zynring_midi`). Its
  own client so it runs **before** the router's return stages and the expanders in the cycle (`ZynMidiRouter →
  zynmod_arp → ZynMidiReturn<n> → … → zynmod`): no loop with zynmod's main client, no latency. Its transport: the
  JACK transport's BBT (zynseq), else the tempo `zynmod_set_tempo` gave.
- **Where it goes** (autoconnect `update_tool_rings`, shared with Anton's note ring): a MIDI tool slot. As a chain's first MIDI tool it reads the
  chain's zmop ring (the held notes' ids); after another tool its JACK input (no ids: no parents). As the **last
  MIDI tool of a MIDI-only chain feeding other chains** (the user's case) the router's chain return reads its ring
  (`zmip_set_chain_ring`): the notes reach the destination through its zmop with their ids and parents. As the
  **last MIDI tool of an instrument chain with per-note modulation**, the expander reads its ring (ring-input
  mode) in front of it. Both work; the first is the one the per-note page's "follow" is for.
- **The engine** `ZA` (`zyngine/zynthian_engine_zm_arp.py`): a built-in MIDI tool ("ZM Arp", category
  Arpeggiator), one engine per processor; its controllers mode, rate, octaves, gate, latch (snapshots, MIDI learn,
  modulation as any).
- **The per-note page:** "Notes from MIDI tools: rest values / follow the original note's lanes"; with an LV2 MIDI
  tool on the way to the chain the "follow" entry reads "not with LV2 MIDI tools" and explains why
  (`modulation.tool_notes_source`).
- **Tests:** `tests/native/zynmod/test_zm_arp.py` (counts and frames at a fixed tempo, modes, octaves, exact
  parents, same key twice, latch; "follow" plays the parent's curve from its position, rest values without it and
  for parentless notes), `tests/native/test_router_chain_returns.py` (ZM Arp on a MIDI chain into a staged chain:
  parents in the destination's ring), scenario 013.

### The library

- **Expanders:** `zynmod_expander_add()` registers `mpe_in_N` and `mpe_out_N` (up to 4 expanders),
  `zynmod_expander_remove()`. Parameters (`zynmod_expander_set_param`, atomic fast path,
  `ZYNMOD_EP_*`): voices (1..15, the synth's polyphony), legato, the synth's member bend range (48),
  a plain input's bend range (2; an input RPN 0 sets its channel's), an MPE input's member bend range
  (48), the input mode (auto, plain, MPE), the update step (64 frames), the release time (500 ms; until 2026-12-23
  the release tail, 3000 ms: [Note ends](#note-ends-releasing-voices-and-choke-abi-16)),
  the synth's master bend range (2), "send the bend ranges" (off; ABI 12) and a repeated key
  (`ZYNMOD_EP_REPEAT`: 0 a new voice, 1 retrigger; ABI 13).
  `zynmod_expander_info()`: events in and out, expression events, drops, steals, MCMs sent, the
  output's connections, each voice's note and state. ABI version 4.
- **Zone setup:** the expander owns the synth's zone. It sends the MCM (RPN 6 on channel 1: the
  lower zone with one member per voice, then the null RPN) at the start, when the voice count
  changes, when its output gets connected (a restarted synth: JACK's connect notification counts
  it, the next gc requests the setup) and on request (`zynmod_expander_send_mcm`). After
  an MCM every voice's expression is sent again.
  - **With "send the bend ranges"** (`ZYNMOD_EP_SEND_BEND`, an external device: "External MPE
    devices" below) the MCM is followed by the **pitch bend sensitivity** (RPN 0: CC101 0, CC100 0,
    CC6 semitones, CC38 cents, then the null RPN) on the master channel (the master range) and on
    each member channel (the member range, the one the pitch targets are coded with), all at the
    cycle's frame 0. A range change sends the whole setup again (an MCM resets a receiver's ranges
    to 48 and 2). Without it (an internal synth) the MCM alone, as before.
- **The allocator** (zynmpe's `mpe_alloc.c`, until 2026-12-23 `zynmod_voices.c`; `ZM_ALLOC_POLY` behind the
  `zm_alloc_*` functions; the mono
  allocator stays for mono chains). Notes are keyed by their **note id** (below). A note takes the
  **oldest free voice** (idle or ended: never used counts as oldest, lowest index first, then released longest
  ago), else the **oldest releasing voice** (released, its sound not ended yet: [Note
  ends](#note-ends-releasing-voices-and-choke-abi-16)), and with none of those it **steals the voice whose note
  started first** (held or sustained alike): the
  order of synths that allocate "oldest released, then oldest held" (AMYX's note_id-keyed voices),
  so at the same voice count the expander's voices and the synth's stay together. A steal sends the
  old note's note off before the new note on, on the same channel. The **sustain pedal** keeps released keys' voices busy (their note offs go out at the key
  release, their gates stay open, the voice is free again when the pedal lifts), so a sustained
  voice's channel isn't reused. **Legato** (option): a steal doesn't restart the modulators, and a
  voice whose note is released takes the newest stolen note still held (legato), as the mono
  allocator returns to a held note. All notes off (CC 120/123) closes every voice. Python mirrors it
  (`zynmod_modulators.PolyAllocator`, event by event).
- **Note ids** (ABI 13; zynthian-stuff research/2026-12-22-note-ids-design.md §2.3, §4.3): the only note
  entry points are `zm_alloc_note_on_id` / `zm_alloc_note_off_id` (chan, note, velocity or release velocity,
  id); voices are allocated and released by id. An id is `origin << 28 | counter` (bit 31 0, a valid CLAP
  `note_id`; origins 1 zynseq, 2 the router, 3 stand-ins, 4 Anton; 0 none).
  - **Stand-ins:** a note on without an id (live input today, a MIDI tool's notes, a transposed chain's
    sequenced notes) gets one from the allocator: `ZM_ID_STANDIN` (origin 3) | a counter of the allocator's
    (from 1, skipping 0 when it wraps). The voice events carry the voice's id (`zm_voice_event.id`).
  - **A note off** releases the voice of its id (the oldest, if an id sounds twice after a wrap). Without an
    id, or with one no note has (it never reached the note on: a transposition, a MIDI tool), it ends the
    **oldest note of its key** (input channel and note; a stolen note held for the legato return first): a
    note off is never dropped, so no voice sticks. A second note off of an id whose voice is released also
    ends the key's oldest note.
  - **A repeated key** (the Q4 chain option, `ZM_ALLOC_RETRIGGER`, the expander's `ZYNMOD_EP_REPEAT`): a note
    on of a key that sounds gets **a new voice** (the default: two notes of one pitch, e.g. two patterns, or
    two notes on one step; the key's note offs end its notes oldest first, FIFO), or with **retrigger** the
    key's voice restarts and takes the new id (one key one note, MIDI 1.0's reading; for stutter effects),
    and the key's first note off ends it. A change of the option ends the notes (as voices and legato).
  - **Poly pressure** (no id yet) goes to the key's newest note. Expression on a channel follows the voices of
    the channel's notes (the voice keeps its key for that).
  - **The mono allocator** keeps its held notes by id the same way; mono chains' ZM modulators run it with
    retrigger (a key held again replaces its note), the option is the expander's.
  - `zynmod_alloc_run(kind, voices, options, events, ids, n, out, max_out)` takes the notes' ids (NULL: none)
    for the parity tests, which compare the voice events with their ids.
- **Per-voice modulators:** `zynmod_zm_set_expander(zm, x)`: a ZM modulator follows the expander's
  voices (`-1`: mono). LFO and Random keep a position per voice (retrigger restarts the voice at its
  note's frame, at the LFO's phase), Random a seed per voice (`zynmod_voice_seed(seed, voice)`, from
  the chain's stored seed), MIDI note gate, velocity, pitch and aftertouch per voice. Parameters are
  shared. MIDI CC stays mono (a CC is the channel's). Only the voices that sound (held, sustained, in
  their release tail), the newest voice and a voice with an event in the chunk are rendered; the
  others' clocks are kept as Python's (anchored at their first read). The Envelope runs per voice
  too ([below](#the-zm-envelope)).
- **Per-voice targets:** `zynmod_target_mpe(x, dim, cc, map, base)`: pitch (the value in semitones,
  sent as the member channel's bend over the synth's bend range), pressure and CCs (0..1; CC74 is
  timbre), up to 3 more CCs per expander. A binding from the expander's poly source applies **per
  voice** with its depth, curve, mode and limits (the same maths, `render_chunk`, with the voice's
  values); other renderer sources apply the same to every voice.
- **Reductions:** a poly source bound to a mono target (a CV input, a ring target, a ZM parameter;
  the tick reads the monitor) reads the voices by the binding's reduction
  (`zynmod_binding_reduce`): **last** (default: the voice of the newest note, also the source's
  monitor value), **max**, **sum** or **mean** over the voices with an open gate (none: 0; a sum may
  leave the range: the target's limits clamp). Each of max, sum and mean is a reduced row of its own,
  made only when a binding uses it (ABI 8 added mean). On the tick path the reduction is always
  "last".
- **Incoming expression is combined, not lost:** each voice's output is the modulated value plus
  the deviation of its incoming expression from rest (bend: 0, pressure: 0, CC74: 64), clamped:
  `out = modulated + (incoming - rest)`. Without a target a dimension passes the incoming value.
  - **Plain input** (a keyboard on any channels): each channel's bend (its bend range), channel
    pressure and CC74 go to the voices playing that channel's notes, on their member channels (so a
    keyboard's pitch wheel bends every note it plays: no master-channel bend, which AMYX's poly note
    mode sends to its newest voice only, fixed in its 1.3.1); new notes start with their channel's
    values; poly pressure goes to its key's voice.
  - **MPE input** (lower zone; auto: when the input sends an MCM, or set): channel 1 is the master,
    its bend, pressure, CC74 and RPN/NRPN traffic go to the synth's master channel; the members' as
    plain channels (48 semitones). The input's MCM isn't passed on.
  - Other channel messages (program change, CCs, the sustain pedal, all notes off) go to the output's
    master channel (1); system messages unchanged.
- **Frames and order:** notes go out at their input frame (0 frames: the expander runs in the same
  JACK cycle, after the zmop, before the synth). A voice's expression goes before its note on at the
  same frame (MPE's order), then at the update frames (every `step` frames of the JACK frame time)
  when its 14- or 7-bit value changed, and at an incoming change's frame; after the release until the
  voice **ends** ([Note ends](#note-ends-releasing-voices-and-choke-abi-16): the synth's note end, else `release_ms`
  **or longer while a ZM Envelope following the expander hasn't finished that voice's release**, the envelope's
  per-voice busy bits as of the last chunk), then nothing (no traffic from idle voices). A steal still cuts the
  release (the synth restarts the voice anyway; a CLAP synth taking CLAP notes only is choked).
- **Order guarantees** (`x_order`): the output is causal per member channel, so a synth with more
  voices than the expander has no hanging notes.
  - **Note and passed events keep the input's order**, also at one frame: with fewer voices than
    notes in one period the stolen note's note on, then the steal's note off, then the new note on
    (1 voice, 60 and 64 at one frame: `91 3c 64`, `81 3c 40`, 64's expression, `91 40 5a`); a key's
    note on before its note off; CC 64 / all notes off where they came. (Until 2026-12 a frame was
    sorted by kind, note offs first: a steal's off went out before the note on it ended.)
  - **A voice's expression goes right before its channel's last note on at that frame** (after the
    stolen note's off: always its three dimensions, forced), also for a note released at its own
    frame without a tail. Other expression at a frame goes after the frame's note and passed events
    (the update frames, the tail, a sustained voice's, whose note off went out at the key release).
  - **The MCM** at a cycle's frame 0 goes before every note and expression; after a voice count
    change the old notes' note offs come first, then the MCM, then the new zone's events (no
    expression on the channels the zone lost).
  - The offline input (`zynmod_offline_expander_midi`) must be given in frame order, as JACK's.
- **Removing an expander** ends its sounding notes (note offs and centred bends at the table swap).
  Its output port stays registered until the callback left it (a JACK2 port not written in a cycle
  may repeat its last events meanwhile: note offs, harmless).
- **Offline and tests:** `zynmod_offline_expander_midi()`, `zynmod_offline_expander_output()`,
  `zynmod_offline_capture_voices()`/`zynmod_offline_source_voice_values()`, `zynmod_alloc_run()` (the
  allocators alone).

### The manager and the UI

- **The MPE flag** (`zynthian_lv2.is_mpe_engine(key, info)`): the engine config's `"MPE"` (chain
  options "MPE synth" of an instrument chain: `chain_manager.set_engine_mpe()`, saved, kept through
  rescans), else for a CLAP plugin who reads its MPE (`CLAP` `"mpe"` from clapjack --describe:
  docs/clap-engine.md), else the built-in list `MPE_ENGINES` (Surge XT, OB-Xf, TAL U-No-LX-V2,
  Pianoteq, the AMYX Modal Synth's URI; OB-Xf's CLAP build). `chain.init_MPE()` uses it; `chain.takes_per_note()`: a synth chain whose synth
  has it.
- **The chain's settings** (`zynthian_chain`): `per_note` (on/off), `per_note_voices` (1..15; None:
  the synth's polyphony, read from a controller "polyphony" or "voices" by its label, else 4:
  `get_per_note_voices()`), `per_note_legato`, `per_note_retrigger` (a repeated key: False a new voice,
  True its voice restarts; the Qt per-note page's "Repeated key": "New voice" / "Retrigger"), `mpe_input`
  (MPE controller input).
  `chain_manager.set_chain_per_note(chain_id, on=, voices=, legato=, mpe_input=, retrigger=)` sets them (on only
  for `takes_per_note()`; off keeps the settings for the next time) and tells the manager.
- **State:** `"per_note"` (`{"voices": N or null, "legato": true, "retrigger": true, "mpe_input": true}`, the flags only
  when set; absent: off) in the chain state and in every ZS3's chain state: a ZS3 recalls it (one
  without it turns it off), snapshots and export carry it, merge keeps it with the new chain id.
  Export also keeps the per-voice targets' bases (`"mpe_bases"`) of the chain only.
- **The manager** (`_sync_renderer`): one expander per chain with per-note on whose synth takes MPE
  (`poly_configs()`: `{chain id: (chain, voices, legato, input mode)}`), its parameters voices,
  legato and input (`plain`, or `mpe` with MPE controller input). **The chain's local ZM modulators**
  of the kinds LFO, Random, MIDI note and Envelope follow it (`POLY_ZM_KINDS`), a local Slew when its
  input is per voice; **MIDI CC, LV2 modulators, Lua Sources and every modulation chain's modulators
  stay mono** (shared by the voices; modulation chains are mono and shared). Refused when the synth
  feeds one of the renderer's sources (`poly_refusal(chain_id)`: a loop, e.g. a synth sending
  controller feedback to ZynMidiRouter; also "its synth has no MPE flag", "needs the modulation
  renderer"); the synth counts as a renderer target in the CV loop check. Its own CV outputs aren't
  watched while an expander feeds it (above, "Learn"); bound as a source (into a CV input or a ZM
  parameter) the binding is refused, per-note modulation runs: "feedback loop: <synth>'s CV output is
  bound as a source while per-note modulation feeds it (that needs renderer stages)".
  `per_note_status(chain)` ("4 voices", "not running: …"), `processor_voices(proc)` (a per-voice
  modulator's voices, 0: mono), `expander_of(chain_id)`, `expander_info(chain_id)`.
- **MIDI channels:** while the expander runs (`chain.set_mpe_expander(slot)`), `init_MPE` leaves the
  synth's zone to it (the expander's MCM). The chain's zmop **keeps the chain's channel**; with **MPE
  controller input** it passes **all channels** and the expander reads them as MPE (channel 1 the
  master; the input mode is set, not auto-detected: the controller's MCM on channel 1 doesn't pass
  the zmop, measured). A chain on all channels (0xffff) passes them anyway, read as plain channels
  without the option.
- **Routes** (`get_renderer_expander_routes()`, autoconnect's `add_renderer_expander_routes`):
  everything that would feed the synth's MIDI input (its zmop, its last MIDI tool, other chains' MIDI)
  goes into `mpe_in_N`, and the synth gets `mpe_out_N` only. Without the expander the usual routes.
- **Per-voice targets** on the synth: `mpe:pitch` ("MPE pitch", −12..12 semitones, base 0),
  `mpe:pressure` ("MPE pressure", 0..1), `mpe:timbre` ("MPE timbre (CC74)", 0..1, base 64/127),
  `mpe:cc1`..`mpe:cc3` (0..1, base 0; the synth's extra per-channel CCs, their numbers from its
  `mpe_cc<n>_number` ports, the names from its `mpe_*_dest` ports: modulation.md "The synth's MPE
  routing"; `ZYNMOD_MPE_CC` targets, three at most besides CC74):
  `MPETargetController` pseudo-controllers (`mpe_target()`, `mpe_targets_of(processor)` while the
  expander runs; controller options "MPE targets...", the pickers). They take renderer sources only.
  Path `renderer-mpe` (`PATH_MPE`), latency `exact`; without the expander "per-note modulation is off
  on its chain". Bases stored as `"mpe_bases"`. A binding from the chain's per-voice modulators applies
  per voice; **a mono renderer source** (a modulation chain's LFO, a CV output) applies the same value
  to every voice: a global offset (the renderer does it as built, nothing refused).
- **Reductions:** a binding's `reduce` ("last", "max", "sum", "mean"; stored when not "last"), set in
  the detail view's source options for a per-voice source (`set_binding_reduce()`).
- **The UI (Qt):**
  - chain options of an instrument chain: "Per-note modulation (off / 4 voices / 4 voices, MPE
    input / not running: …)..." after "MPE synth", while the renderer can run expanders; a page with
    on/off, voices (the synth's or 1, 2, 3, 4, 6, 8, 12, 15), legato, MPE controller input and why it
    doesn't run; for a synth without the flag "(needs an MPE synth)", whose page offers the flag;
  - the side pane: "Per-note: 4 voices" under the synth (a tap opens the page), a per-voice
    modulator as "LFO 1 ×4"; the chain manager's rows "Envelope 1 ×4";
  - the matrix: the source "LFO 1 ×4 · per voice" for a per-voice binding, "· mean" (its reduction)
    for a mono target; the layer draws them as before (path `renderer-mpe`).
- **Fallback:** without libzynmod (or `ZYNTHIAN_MODULATION_RENDERER=0`) per-note modulation isn't
  offered and the local modulators work mono; stored per-voice bindings stay, dormant.
- **Removed:** the modulation strip's voice mode (MM `voice_mode`, `poly_chain`, `voices`,
  `legato`, its state `"poly_chain"`), `mpe_chains()`, the chain options' "Voices (...)" of a
  modulation chain. Snapshots with a poly modulation chain load it as a mono one (no migration).

### Tests

- `tests/native/zynmod/test_mpe.py` (offline): the poly and mono allocators against Python event by
  event (random streams over voices 1..15, channels, sustain, all notes off, legato), the stealing
  order, legato steals and returns, sustain; per-voice LFO (all shapes), Random (per-voice seeds) and
  MIDI note (with pressure) frame by frame equal to the Python models with N voices
  (`ExpanderInput`); the MCM, notes on member channels with their release velocity, expression before
  the note on, a pitch target's bends equal to the voice's LFO through the maths at the step frames,
  incoming MPE combined (an MPE input's member bend, pressure and CC74; the master's bend passed),
  reductions (last, max, sum, mean), the release tail, a voice count change, a removed expander's note offs;
  the output order: steals with 1 and 2 voices at one frame and at several frames of a period, a
  key's on and off at one frame, legato steals and returns, sustain, all notes off, random streams
  clustered on few frames (voices 1..3, legato, tail 0 and 10 ms), a voice count change mid-note,
  each replayed into a per-channel note tracker (causal, expression right before its note on, no
  hanging notes; `replay`).
- `test_jack.py`: a MIDI source => `mpe_in` => `mpe_out` => a recorder: every note on its member
  channel at its own frame, its bend before it, expression at the step frames; the RT allocation check
  now with an expander, poly modulators, per-voice targets, reductions and notes from a JACK client.
  `stress.c` (TSan, ASan): expanders added, removed, parameters, per-voice targets, reductions, with
  notes into every expander.
- `tests/unit/test_mpe_expander.py`: the flag and `init_MPE`, the zmop on the chain's channel or (MPE
  controller input) all channels, the chain's settings and state, `set_chain_per_note` (MPE synths
  only, off keeps the settings), the configuration in and out of per-note modulation (voices, legato,
  input mode), local modulators per voice, MIDI CC and the modulation chains' modulators mono, a
  chain without the flag mono, per-voice targets and their paths, a mono source as an offset,
  renderer sources only, reductions with mean, the state round trip, the loop refusal, the graph
  model's voices and badges, pickers, the strip without a voice mode, the fallback, autoconnect's
  routes. `tests/integration/test_qt_modulation_chains.py`: the chain options' "Per-note
  modulation" page (on, voices, MPE input, the flag offered, none for modulation chains).

### Measured (zynthian-stuff `results/2026-12-20-per-note-modulation`)

Arch VM (4 vCPUs, KVM), PipeWire, 48 kHz, 1024 frames; zynthian with this branch and its libzynmod
(ABI 8); chain "Modal" on **MIDI channel 1**: AMYX Modal Synth (polyphony 4, poly note mode), per-note
modulation on (voices: the synth's, 4); local ZM Envelope 1 (attack 0.3 s, decay 0.5 s, sustain 0.5,
release 0.8 s) → MPE pressure (depth 1), local ZM LFO 1 (5.5 Hz, retrigger) → MPE pitch (depth 0.04:
±0.96 semitones); notes from a JACK player into `ZynMidiRouter:seq_in` (the chain's zmop, as a
keyboard or the sequencer), recorded at `ZynMidiRouter:ch0_out` (the expander's input) and
`zynmod:mpe_out_0` (what the synth gets):

- **Plain input (channel 1):** all 10 notes (a staggered chord, then six notes 0.25 s apart: 2 steals)
  on member channels 2..5 at exactly their zmop frames, each voice's bend before its note on; per
  channel the pressure equals Python's `EnvModel` fed that channel's note frames (all 1994 events
  exact) and the bend equals 0.96·sin(2π·5.5·(t − its note's frame)) within half a 14-bit step (21856
  events): an envelope and a retriggered LFO per note. A note on channel 2 didn't pass the zmop.
- **MPE controller input:** four notes on channels 2..5 with their own bends (+1, −2, +3, −4
  semitones): each on its own member channel at its frame with its bend added; the master's bend
  passed to channel 1; the controller's MCM on channel 1 didn't pass the zmop (so the input mode is
  set, not detected).
- **State:** the scene saved, chains removed (the expander and its routes gone), loaded: per-note on,
  the expander and its routes back, the bindings `renderer-mpe` exact; ZS3s "two voices" (2, legato),
  "per-note off" and "synth's voices" recalled (the expander follows; off: the bindings dormant);
  the chain exported (`"per_note"` in the chain and zs3-0 states, 3 of its bindings) and merged as a
  second chain with its own expander.

### Clip lanes into the voices: poly pressure (zynthian-stuff `results/2026-12-20-clip-lanes`)

The sequencer's per-note curves (note lanes, docs/qt-daw-actions.md "Note lanes") play their lane 1 as
polyphonic key pressure; the expander gives a key's poly pressure to the voice playing it, so each voice's MPE
pressure follows its own note's curve without modulators or MPE hardware. Measured in an Arch VM (AMYX Modal Synth,
4 voices, per-note modulation on, no modulators; the demo pattern: swell, rise, vibrato, a two-note chord sharing
one "fall" set, a note without curves): every poly pressure value zynseq sent equals round(127 x curve) at its tick
(0 errors over 1256 values), on the 1920/beat tick grid (within half a frame), only on change, from the note-on's
frame to before the note-off; each one reached the note's voice as channel pressure on its member channel in the
same frame (0 missing, 0 frames lag). Multi-lane, full-resolution curves as per-voice sources: "Clip lanes" below
(B4).

### Measured with the poly modulation chain (zynthian-stuff `results/2026-12-20-mpe-expander`)

The expander's measurements before it moved into the instrument chain (its core is unchanged):

Arch VM (4 vCPUs, KVM), PipeWire, 48 kHz, 1024 frames; zynthian with this branch, AMYX Modal Synth
(amyx c9f2a087, polyphony 4, poly note mode), a poly modulation chain with a ZM LFO (5.5 Hz,
retrigger) => MPE pitch (depth 0.04: ±0.96 semitones) and a ZM Random (3 Hz, smoothing 0.6) => MPE
timbre (depth 0.35); notes from a JACK player into `mpe_in_0`, a recorder on `mpe_out_0` and the synth's
audio:

- **Frames:** all 10 notes on their member channels (2..5) at exactly their input frames; every
  voice's bend before its note on; all 27279 bend events at multiples of 64 frames or a note's frame;
  the 5th and 6th notes of a fast run stole the oldest notes (note off, then the new note, on the same
  channel).
- **Independent voices:** a chord with the notes 1.75 LFO cycles apart: the four voices' bends differ
  at 1867 of 1873 common update frames, their vibratos a quarter cycle apart; in the audio (an STFT
  peak per note) each note's pitch swings ±86..96 cents (±96 expected) and the pitch tracks correlate
  0.0 (a quarter cycle apart) or −1.0 (half a cycle).
- **Traffic:** about 2850 events per second for four vibrating voices (bend changes at every update
  frame, CC74 when its 7 bits change); none dropped.
- **CPU** (zynmod's callback, mean per 1024-frame cycle, the scene's LFO + Random + two per-voice
  targets): mono 37 µs, poly idle 50 µs, 1 voice 58, 2 voices 99, 4 voices 177, 8 voices 340,
  15 voices 623 µs: about 40 µs per sounding voice (0.2 % of the period; 15 voices 2.9 %).
- **Snapshot and ZS3 round trip:** the scene saved, the chains removed (the expander and its routes
  gone), the snapshot loaded: the poly chain attached again, the expander running with its routes,
  both bindings `renderer-mpe` exact; ZS3s with 2 and 4 voices recalled.

### External MPE devices (MIDI-out chains)

Per-note modulation also plays an **external MPE device** (a hardware synth over USB or DIN MIDI): the
expander's output goes to a MIDI-out chain's output devices instead of a synth's MIDI input.

- **Which chains:** a MIDI-out chain is a MIDI chain without a synth or mixer strip (MIDI tools or none;
  `chain.is_midi_out()`); its MIDI goes to its MIDI outputs (`chain.midi_out`: devices, other chains).
  It offers per-note modulation as an MPE synth chain does (`takes_per_note()`), while the renderer can
  run expanders.
- **Routes** (autoconnect's `add_midi_out_expander_routes`): for each output that is a device (a port
  name or alias, `get_midi_out_devices()`), the chain's sources of that port (its zmop's
  `ZynMidiRouter:chN_out`, else its last MIDI tool) go into `mpe_in_N` and the device port gets
  `mpe_out_N`. The device's other sources (other chains, the router's `devN_out`, the clock) stay.
  Outputs to other chains keep the chain's plain MIDI. A device that isn't there is skipped (the
  expander runs, its output goes nowhere; nothing fails).
- **Graph order:** zynseq → `ZynMidiRouter:step_in` → the router → `chN_out` → `zynmod:mpe_in_N` →
  `zynmod:mpe_out_N` → the device's port: one JACK cycle, no new edge back (zynmod feeds nothing the
  router reads). Measured in the VM (results/2026-12-22-mpe-midi-out): each sequenced note-on reaches
  the device's port at the frame zynseq sent it, **0 frames** (7 of 7 notes, 1024-frame periods).
- **The device's zone and ranges:** the lower zone, a member channel per voice (channels 2..N+1, voices
  1..15, default **15** for a device). The chain settings `per_note_bend_range` (members, default 48)
  and `per_note_master_bend_range` (default 2), 1..96 semitones, stored in the chain's `per_note`
  state when changed (`set_chain_per_note(bend_range=, master_bend_range=)`). The expander codes its
  pitch with the member range (`ZYNMOD_EP_BEND_RANGE`, also on internal synths), and for a device
  (`ZYNMOD_EP_SEND_BEND`) sends after its MCM the RPN 0 of both ranges on the master and every member
  channel (above, "Zone setup"). Sent when the option is switched on, when a range or the voice count
  changes, on a snapshot load (a new expander) and when the device's port is newly connected (a
  replug: zynmod counts the connect notifications of the output's port (`on_connect`), and the gc
  after one requests the setup while the output has a connection; so a disconnect and a connect
  between two gcs, or a restarted client without a disconnect notification, still count. Comparing
  the connections at gc time couldn't tell them apart: the native test's flake, 2026-12-23. A setup
  still pending isn't sent twice).
- **Per-voice targets:** a device has no processor, so its targets belong to a pseudo processor of the
  chain (`MPEDevice`, `manager.mpe_device(chain)`, `per_note_processor(chain)`), id **−1000 − chain
  id** (negative as the global processors', far below them): `mpe:pitch`, `mpe:pressure`,
  `mpe:timbre` (CC74); no extra CCs (a device has no `mpe_cc<n>_number` ports). Bindings and bases are
  stored with that id: a ZS3 restores them with their chain, a chain import maps the id with the
  chain's new one, removing the chain removes them (`remove_mpe_device`).
- **Mono targets and CCs** (kept simple): a MIDI-out chain has no synth controllers, so there are no
  mono targets on the device side. A mono source (a modulation chain's LFO, a MIDI CC modulator) bound
  to a per-voice target is sent with the same value on **every member channel** (as for a synth: a
  global offset) — for an MPE receiver the same as a channel-wide message. Channel-wide CCs on the
  master channel (a mod wheel, sustain) are the input's: the expander passes the chain's own channel
  messages to the master channel (channel 1) as for a synth. Master-channel CC *targets* aren't
  offered. A MIDI tool in the chain stays a normal processor with mono targets of its own.
- **The UI (Qt):** chain options of a MIDI-out chain: "Per-note modulation (off / 15 voices / …)...";
  its page: on/off, member channels (all 15, or 1..12), legato, MPE controller input, the member
  (2, 12, 24, 48, 96) and master (2, 12, 24, 48) bend ranges, the per-voice targets, the clip lanes.
- **Demo:** zynthian-stuff `performances/test-mpe-midi-out` (a MIDI-out chain to `mpe-device:in`, an
  Envelope → pressure, Clip lanes → timbre and pitch); the performance tool's `midi_out` chain key.

## The ZM Envelope

The first of the native set (zynthian-stuff `research/2026-12-20-per-note-modulation-and-clip-lanes-design.md`
§2.4, §2.5; the user's decisions of 2026-12-20): an AHDSR envelope as a ZM modulator,
`ZYNMOD_ZM_ENV` (engine key `ZM/Envelope`, [modulation.md](modulation.md) "ZM modulators"). Mono in
a modulation chain or as a local modulator (gated by the chain's notes through the mono allocator:
last-note priority), per voice in an MPE expander (each voice its own envelope, gated by its note).

- **Maths** (`zynmod_modulators.EnvModel`, the reference; `zynmod_zm.c` `env_level`): closed form
  per stage from the voice's last event, so Python computes `value(t)` for any t (the tick reads
  ahead) and the C per sample with the same operations in the same order (double precision, libm's
  `exp` and `pow`): **exactly equal frame by frame**.
  - A voice keeps its trigger (`t_on`, `level_on`: the attack's start level), its release (`t_rel`,
    `level_rel`) and its trigger's note and velocity.
  - Stages: attack from `level_on` to the peak, hold at the peak, decay to the sustain level (sustain
    × peak), sustain; the release from the current level to 0 in the release time (fixed time, not
    fixed rate). A stage of time 0 is skipped (instant: an attack of 0 is the peak at the note's
    frame).
  - **Curves** per segment (attack, decay, release; −1..1): `shape(x, c) = x` for 0; for c > 0
    `(1 − e^(−6c·x)) / (1 − e^(−6c))` (fast start, the RC charge's "exponential" look), for c < 0 the
    mirrored form (slow start). One continuous control instead of lin/exp/log lists.
  - **Peak** `1 − v + v·velocity/127` (velocity amount v, default 0.5); **key tracking**: all times
    × `2^(−k·(note − centre)/12)` (k −1..1; 1: an octave up halves them; centre default C4).
  - **Modes:** AHDSR; **AD one-shot** (attack, hold, decay to 0, the note off ignored); **AR**
    (the peak held until the note off).
  - **Retrigger:** **from current** (default: a new note's attack starts at the current level, no
    click, the attack keeps its time), **reset** (from 0), **legato** (a note while the gate is open
    doesn't restart; the mono allocator's return to a held note neither; after the release the next
    note starts from the current level). In the first two modes every note on restarts it, also a
    legato one.
  - Output `out`, unipolar 0..1 (default) or bipolar −1..1; 0 before the first note.
- **Parameters** (`ZYNMOD_ZP_ENV_MODE`, `_ATTACK`, `_HOLD`, `_DECAY`, `_SUSTAIN`, `_RELEASE`,
  `_ATTACK_CURVE`, `_DECAY_CURVE`, `_RELEASE_CURVE`, `_VEL_AMOUNT`, `_KEY_TRACK`, `_KEY_CENTER`; the
  retrigger mode in `_RETRIGGER`, the polarity in `_POLARITY`, unipolar by default for this kind).
  Evaluated once per chunk, per sample while one of them is a target (a cascade: an LFO onto the
  attack). Curve constants (`1 − e^(−k)`) are computed when a curve changes, so a moving stage costs
  one `exp` per sample, a sustained or linear one none.
- **Per voice** (`zm_render_poly`): the expander's voice events at their frames (on: a trigger; off:
  the release; keyup with the pedal: the gate stays open; a steal: the old note's off then the new
  note's on at the same frame, so "from current" restarts at the release's level, as the synth
  restarts its voice). After each chunk the envelope's **busy bits** (the voices not idle at the
  chunk's last sample) tell the expander to keep a released voice releasing (rendered, and taken by a new note only
  when no voice is free) past `release_ms` until its release ends ([Per-note modulation](#per-note-modulation-the-mpe-expander-in-the-instrument-chain) "Frames and order").
- **Release velocity** reaches it in the voice events (`rvel`, [below](#note-outputs-and-slew)); the
  Envelope doesn't use it yet (a "release velocity → release time" control would).
- **Tests** (`tests/native/zynmod/test_zm_envelope.py`, offline): the stage shape equal to Python's;
  mono parity frame by frame for every mode × retrigger mode over random note streams (legato
  overlaps, all notes off), curves 0, ±1 and mixed, bipolar, velocity, key tracking, zero and long
  times, parameter changes and the attack modulated by an LFO per sample; the attack's first value
  at the note's frame through a CV target, in any chunk; zero attack; velocity and sustain levels;
  key tracking; the retrigger modes (no jump from current, 0 on reset, no restart legato); the
  release in fixed time; AD ignoring the note off. Per voice: parity with `ExpanderInput` for each
  retrigger mode, with and without the legato option; each voice its own envelope, a steal
  restarting it from current; a 200 ms release past a 10 ms tail (MPE pressure updated to the end,
  then quiet); a release shorter than the tail. The RT allocation check (`test_jack.py`) and
  `stress.c` (TSan, ASan) include envelopes, mono and per voice, with the attack as a target.

### Measured (zynthian-stuff `results/2026-12-20-zm-envelope`)

Arch VM (4 vCPUs, KVM), PipeWire, 48 kHz, 1024 frames; zynthian with this branch and its libzynmod
(ABI 5):

- **Mono, gated by the chain's notes:** chain "Mono env" (JC303, MIDI channel 1) with a local ZM
  Envelope (reset retrigger) on its cutoff (`renderer-ring`, exact) and on an AMS VCA's CV input
  (`renderer-cv`, recorded on `zynmod:cv_out_0` beside the zmop's MIDI `ZynMidiRouter:ch0_out`), notes
  from a JACK player at random offsets in the cycle (41..1023): all 17 note ons (3 legato, 14 during a
  release) start the attack at their own frame (the value 0 there, rising from the next frame), all
  14 last note offs start the release at their frame.
- **Per voice:** AMYX Modal Synth (4 voices) with a poly modulation chain: ZM Envelope 1 (attack 0.3 s,
  decay 0.5 s, sustain 0.5, release 0.8 s) → MPE pressure, an AD one-shot → MPE timbre; a chord
  staggered by 0.3 s, then six notes 0.25 s apart (steals). On `zynmod:mpe_out_0` (what the synth
  gets) each member channel carries its voice's curve: all 2014 pressure events on the 4 channels
  equal Python's `EnvModel` fed that voice's note frames (`lrint(level × 127)`, no difference); steals
  re-attack from the current level.
- **CPU** (zynmod's callback, mean per 1024-frame cycle): 32 mono envelopes idle 86 µs (2.6 µs each),
  in a curved attack 485 µs (15 µs each: one `exp` per sample), a linear attack 186 µs, at sustain
  179 µs (5.5 µs each). Per voice in the expander: one envelope bound to MPE pressure adds about 18 µs
  per sounding voice (with the target), an unbound one in a curved stage about 13 µs; 15 voices with
  one envelope and one LFO 691 µs (3.2 % of the period).

## Note outputs and Slew

The native set's next blocks (zynthian-stuff `research/2026-12-20-per-note-modulation-and-clip-lanes-design.md`
§2.5; the user's principle: basic building blocks native in zynmod). Python's models
(`zynmod_modulators.NoteModel`, `SlewModel`) are the reference; the C has the same operations in
the same order (double precision): **exactly equal frame by frame**, mono and per voice. ABI
version 7.

### Release velocity in the voice events

- `zm_voice_event` gets **`rvel`** (9 bytes now; `zynmod_alloc_run` writes `sizeof(zm_voice_event)`
  per event): an OFF's and a KEYUP's release velocity. The allocators' note off functions take it
  (`zm_alloc_note_off_id(a, chan, note, rvel, id, out)`; Python `note_off(note, chan, rvel, id)`): a note
  off's velocity, **64** (`ZM_RELEASE_VEL`, MIDI's convention) for a note on with velocity 0, a
  steal, all notes off, a key's restart.
- **Poly:** a KEYUP (the pedal holds the gate) carries the key's release velocity, and the OFF when
  the pedal lifts carries the same (`v_rvel` per voice).
- **The expander's output** takes the note off's velocity from the event now (steals: 64), the same
  as before (its own `relvel` bookkeeping is gone).

### MIDI note: four more outputs

`ZYNMOD_ZO_KEYTRACK` (4), `_RELEASE_VEL` (5), `_AGE` (6), `_RANDOM` (7); parameters
`ZYNMOD_ZP_KEY_CENTER` (shared with the Envelope's key tracking), `_KEY_SPAN`, `_AGE_TIME`, `_SEED`,
`_POLARITY` (the random output's, unipolar by default for this kind).

| output | value | before it has one |
|---|---|---|
| `keytrack` | `(note − centre) / span` (span ≤ 0: 1), clamped to −1..1, bipolar | the first note |
| `release_vel` | `rvel / 127` of the last OFF (not a steal's) or KEYUP, held | the first release |
| `age` | `(t − t_on) / age_time`, capped at 1 (`x >= 1 → 1`); age time 0: 1 | the first note |
| `random` | `hash_unit(voice_seed(seed, voice), count)` (×2 − 1 when bipolar); `count`: the voice's note ons | the first note |

- A note voice keeps `rvel` (−1: none), `t_on` and `count`; every ON (legato too) sets `t_on` and
  counts. `first_valid` per output as the table says (a "set" binding waits for it).
- Per voice (`zm_render_poly`) the same with the expander's voice events; a voice's random sequence
  is its own (`voice_seed`).

### MIDI note: the incoming expression

(2026-12-21, branch mpe-input-sources; ABI version 9.) `ZYNMOD_ZO_BEND` (8), `_TIMBRE` (9),
`_PRESSURE` (10): `ZYNMOD_ZM_OUTPUTS` is 11; `ZYNMOD_MAX_SOURCES` 128 (96 ZM output slots: eight MIDI
notes with all their outputs, as before with eight; about 1 MB more static per-voice buffers). For targets outside the synth (docs/modulation.md "MIDI
note: the incoming expression"); onto the same chain's MPE targets the manager refuses them.

- **A note voice keeps** `xin[6]`: its channel's bend (in bend ranges), pressure, timbre, then an MPE
  master's (`ZM_XD_*`, `+ ZM_XD_MASTER`); rest 0, 0, 64/127. The outputs: `bend = clamp11(ch + master)`,
  `timbre = clamp01(ch + (master − 64/127))`, `pressure = clamp01(ch + master)`; always valid
  (`first_valid` 0).
- **Mono** (`note_input`, the chain's MIDI): 0xE0 `(v − 8192) / 8192` (±1: the channel's range), CC74
  `/127`, 0xD0 `/127` (also aftertouch, as before), CC 121 the rest; every voice (channel-wide). Poly
  pressure stays aftertouch's.
- **Per voice:** the expander sends **`ZM_VEV_EXPR`** voice events (`zm_voice_event` gets `dim` and a
  double `x`: 24 bytes now; `VoiceEventC`): at a note on its channel's three values (after the ON and
  its pressure event), at an incoming channel change to the voices sounding that channel's notes
  (after their pressure event), and an MPE master's bend, pressure, CC74 and CC 121 to every voice (its
  master part, kept for later notes). Bend in semitones over the channel's input bend range (members
  of an MPE input: theirs, an RPN 0 changes it); the master's semitones (its own range) over the
  member range (`ZYNMOD_EP_IN_MPE_BEND_RANGE`). Python's `ExpanderInput` (with `bend_range`,
  `mpe_bend_range`, RPN 0) makes the same events in the same order.
- **Reductions:** no open gate gives 0, the timbre output its rest (`x_reduce`).
- **Tests:** `tests/native/zynmod/test_zm_note_expression.py` (mono and per-voice parity with plain and
  MPE input, random streams with resets and an RPN 0; member + master; the reductions);
  `tests/unit/test_zm_note_expression.py` (the models, the engine's names and MIDI path, the default
  reductions, the refusal and a stored binding left out).

### The ZM Slew

`ZYNMOD_ZM_SLEW` (5), one output. Parameters `ZYNMOD_ZP_SLEW_IN` (the input, −1..1), `_RISE`,
`_FALL` (seconds), `_SLEW_MODE` (0 linear, 1 exponential), `_POLARITY` (0 bipolar, 1 unipolar:
clamped to 0..1).

- **The input model (decided): a parameter target, the cascade model.** The Slew's input is its
  controller `input`; a source drives it through an ordinary binding, which the renderer renders as
  a ZM parameter target (`renderer-param`): the commit's dependency order (Kahn) puts the Slew after
  its sources, so the input is the source's value at the same frame. No new routing, no source
  selection control: any number of sources can sum into it with their depths and curves, the matrix
  and the pickers show it as any binding, a Python source (a lane) drives it through the tick, and
  the replace and the state code need nothing new. A source maps 1:1 at depth 0.5 (the input's
  −1..1 from base 0).
- **Maths** (closed form from the last input change, as the CC's smoothing): a voice keeps the input
  `x` it moves to and `y0` at `t0`. Per sample: the input (clamped to −1..1); a new value re-anchors
  (`y0` = the current value, `t0` = now; the first one is taken at once); the value at t: `d = x −
  y0`, `T` = rise if `d > 0` else fall; `T = 0` or `d = 0`: x; linear `y0 ± (t − t0)/T` stopped at x;
  exponential `x + (y0 − x)·e^(−(t − t0)/T)`. A parameter change applies from the anchor (as Python).
- **Per voice:** a Slew following an expander (`zynmod_zm_set_expander`) with its input a target
  renders the input **per voice**: the target's bindings with each voice's rows (the expander's poly
  sources per voice, the others as they are: `x_voice_rows`, the same as the MPE targets'), into
  `zm_params.pv_in`. The manager makes a Slew of a per-note chain follow the expander only when a binding
  into its input comes from one of the chain's per-voice modulators (`poly_procs`, transitively for a
  Slew of a Slew); otherwise it stays mono. A voice that isn't rendered keeps its state; the closed
  form catches it up when it sounds again.
- **CPU:** linear: a division per sample; exponential: one `exp` per sample while it moves (no
  shortcut once it is there, for the exact parity).

### The manager and the UI

- `ZM_RENDER_KINDS` has Slew; its MIDI spec is None (no MIDI input). `POLY_ZM_KINDS` stays LFO,
  Random, Note, Envelope; Slews join `poly_procs` by their input (above). `is_poly_source` counts a
  per-voice Slew.
- The engine: `ZM/Slew` ("Slew", category **Utility**: ADD → Modulation and Add Modulator list it
  there), pages "Slew" (input, rise, fall, mode) and "Slew options" (polarity). The MIDI note's
  pages "MIDI Note" (pitch low/high, key centre, key span) and "Note age & random" (age time, random
  polarity, seed; a new modulator gets a random seed). Source names "MIDI Note 1: key tracking",
  "…: release velocity", "…: note age", "…: note random"; Add Modulator's output choice and the
  pickers show them with the others. Python's MIDI path passes the release velocity.
- Replacing a modulator moves the new outputs' bindings by name (`keytrack` to `keytrack`).

### Measured (zynthian-stuff `results/2026-12-20-note-slew`)

Arch VM (4 vCPUs, KVM), PipeWire, 48 kHz, 1024 frames; zynthian with this branch and its libzynmod
(ABI 7):

- **Per voice, AMYX Modal Synth** (4 voices) with a poly modulation chain: MIDI Note 1's key tracking
  → MPE timbre (depth 0.5), its release velocity → MPE pressure (depth 1), Slew 2 (exponential 30 ms)
  of the key tracking (per voice) → MPE pitch (depth 0.02); a staggered chord released with
  velocities 20, 50, 90, 127, then four notes released with 10..100. On `zynmod:mpe_out_0` each of the
  8 notes' member channel has CC74 = 64/127 + 0.5·(note − 60)/60 at its note on (all 8 exact), the
  channel pressure after its note off = its release velocity (all 8, the note off itself carrying
  it), and a bend settling at 0.48·key tracking semitones (the per-voice Slew; within the 14-bit
  step).
- **Slew of a Random** (linear, rise 50 ms, fall 120 ms; Random 4 Hz → input, depth 0.5) onto an AMS
  VCO2 CV input: equal to `SlewModel` fed the Random's output per frame (largest difference 6e-8,
  float32); the largest step per frame 1/2400 = 1/(0.05 s × 48000).
- **CPU** (zynmod's callback, mean per 1024-frame cycle): 32 idle Slews 148 µs (4.6 µs each); 32
  Slews whose input an LFO moves every sample: exponential 925 µs (29 µs each: one `exp` per sample),
  linear 336 µs (10 µs each). Seven MIDI Notes with all eight outputs rendered (the monitor), a note
  held: 192 µs (27 µs each; idle 67 µs). Per voice: a Note with key tracking → MPE timbre 58 / 168 /
  313 / 566 µs at 1 / 4 / 8 / 15 voices (about 36 µs per voice), with the per-voice Slew → MPE pitch
  72 / 204 / 384 / 695 µs (the Slew and its target about 9 µs per voice more).

### Tests

- `tests/native/zynmod/test_zm_note_slew.py` (offline): the new note outputs mono with
  non-default parameters (and the age time changed mid-run), release velocity and age at their
  frames; the poly allocator's `rvel` with the pedal, steals, all notes off; the expander's note offs
  with their velocities and the voice's output; per-voice note outputs parity with parameters; the
  Slew's parity for both modes and polarities with input steps and a time changed mid-glide; a
  Random into the Slew as a cascade (parity, no jumps); a CC's step gliding from its frame; a
  per-voice Slew of key tracking parity per voice. `test_mpe.py`'s allocator parity compares `rvel`;
  `test_zm.py` and `test_mpe.py` compare all eight note outputs.
- `test_jack.py`'s RT allocation check and `stress.c` (TSan, ASan) include the Slew (per voice, its
  input a cascade) and the new outputs.
- `tests/unit/test_zm_note_slew.py`: the models, the engine (controllers, names, pages, the MIDI
  path's release velocity, the fallback through the tick), the Slew's cascade path, per voice only
  with a per-voice input, replace by name, Add Modulator's category.

## Clip lanes: the sequencer's per-note curves as sources (B4)

zynthian-stuff `research/2026-12-20-per-note-modulation-and-clip-lanes-design.md` §3.3 ("curve handles over a
same-cycle ring"); results `results/2026-12-21-clip-lanes-b4`. The note lanes of zynseq's patterns (drawn in the
pattern editor's Lanes mode, docs/qt-daw-actions.md "Note lanes") reach zynmod at full resolution, all four lanes,
per voice, as the outputs `lane1`..`lane4` of a ZM modulator **ZM/Lanes** ("Clip lanes").

### The bridge (`zynlibs/zynlanes.h`)

- A lock-free ring of 256 records in libzynseq (`getLaneRing()`): since `ZYNLANES_VERSION` 3 (zynmod ABI 13) a
  **zynring v2** (`zynlibs/zynring.h`: its 128-byte header, up to 4 readers with cursors of their own, the
  stalled-reader watchdog) of `zynlanes_record`, no ring code of its own. Python hands its address to zynmod
  (`zynmod_set_lane_ring`, the manager while a Lanes modulator is rendered), which checks it (`zynlanes_check`:
  zynring version, record size, capacity). Header only, C and C++ (`__atomic` builtins).
- **The reader (zynmod):** `zynmod_set_lane_ring` claims a cursor on the ring (`zynring_claim`; -2 when all
  are taken) and publishes it to the callback (an attachment with a generation); with JACK it waits up to 1 s
  for the callback to take it, then gives the old ring's cursor back (so the old ring may go once it returns).
  The callback releases each cycle's records a cycle later on its cursor. An
  evicted cursor (the callback stalled past the watchdog's limit) is taken up again at the write index
  (`zynring_resume`, counted: `zynmod_lanes_stats.resumed`; the watchdog's evictions: `ring_evicted`).
- **The producer (zynseq's callback):** each note-on it plays (chance and frequency decided; a stutter's
  re-triggers too: they restart the curve) is **staged** when scheduled (`Track::getEvent`: the set's id and
  pointer, the pattern's steps per beat, the note's duration, the pattern's lane definitions; `SEQ_EVENT.lanes`
  carries the handle) and **written when sent** (the output loop: `noteLanesSent`) with its JACK frame
  (`jack_last_frame_time + offset`, 32 bits), channel, note and velocity as sent, and a **copy of its curves**
  (≤ 4 × 64 breakpoints, 2 KiB): the set is read by id inside zynseq's own epoch and taken only if the id still
  names the staged set. Notes without curves get a record without points (a chord pairs by count). Only while
  a cursor is live; a ring full for the slowest live cursor counts `dropped`. Stages never sent (a cleared
  schedule) expire after 16 beats. The callback runs the ring's watchdog once a cycle (`noteLanesCycle`).
- **Note ids (`ZYNLANES_VERSION` 2):** each note has an id (zynseq's, origin 1: `zynring_id_next`); its
  note-on record carries it, and its note-off (`SEQ_EVENT.noteId`) writes a record of kind `ZYNLANES_NOTE_OFF`
  with the same id at the note-off's frame (`noteLanesNoteOff`; no curves). zynseq knows which of two
  overlapping notes of a key ends (it schedules each note-off itself), MIDI 1 on one channel doesn't: the ids
  say it.
- **Lifetime (why a copy):** the curve store's epoch reclaim stays zynseq's alone; zynmod never reads the store,
  so no second epoch counter, no marking of ids held by the ring or by voices, and an edit or collection during
  playback can't touch a sounding voice's curve. The cost is a bounded copy per note-on (a few hundred bytes
  typically) in zynseq's callback and once more into the voice at the match.
- **The consumer (zynmod's callback, `lanes_cycle`):** keeps the records of this cycle and the last one; at a
  cycle's start the last cycle's are released (unmatched ones of a Lanes modulator's channel count as its
  `misses`). A ring attached anew starts at its write index (older records are stale).

### Lookup by note id (`lanes_of_note`, mirrored by `zynmod_modulators.lanes_of_note`; note ids g5, ABI 14)

- The note ids travel **with the events** (zynthian-stuff `research/2026-12-22-note-ids-design.md`): zynseq's
  seq ring → the router (ZMIP_STEP with zynseq's ids) → the chain zmop's output ring → the expander (its ring
  input, or paired with its port: "The input: the router's output ring" below) or a ZM MIDI input of the chain's
  notes (`zynmod_midi_in_set_ring`). A Lanes modulator takes, for each note-on it sees (mono: its MIDI input; per
  voice: the expander's ONs), **the record with the note's id** among this cycle's and the last one's records.
- Only zynseq's ids (origin 1) have records: a found one is `matched`, a missing one `unmatched` (zynseq dropped
  it: the ring was full). Other notes (live input with the router's ids, a MIDI tool's own notes, stand-ins) have
  no curves: the rest values, not counted. Records nobody took are its `misses`.
- The channel parameter (`ZYNMOD_ZP_CHANNEL`, its chain's channel): only records of that channel are taken (any
  note-on channel: the zmop may change it); 0 any. A transposition or a channel change doesn't matter: the id
  does. The frame and note-order matcher (`lanes_match`, `x_lanes_id`, the `late` and `mismatches` counters) is
  gone. zynseq patterns keep overlapping notes of a pitch, also two starting on one step (`addNoteKeep`, the
  pattern's JSON, copy, paste, undo; `addNote` still replaces a note of the pitch on the step: the editors change
  a note's length that way, and can't enter a second one yet). zynseq gives every note-on an id (origin 1:
  `1 << 28 | counter`, `noteIdNext()`), always; its note-off and its lane poly pressure carry it
  (`SEQ_EVENT::noteId`, per track).
- **Order: zynseq → router → zynmod in one cycle** (the JACK edges `zynseq:output → step_in`, `chK_out →
  mpe_in_N`): each reads the cycle's records in that cycle.

### Evaluation (`zm_lane_value`, `LanesModel`)

- At its matched note-on a voice copies the record's curves and takes the renderer's beat at that frame; per
  sample a lane is the curve at `steps = (beat − beat_on) × steps per beat` (a stretched lane: steps / duration),
  so tempo changes during a note are musically exact. The value holds after the last breakpoint, through the
  release, until the voice's next note. A **relocation** of the renderer's beat clock (the transport starting
  after the note-on, a locate) moves `beat_on` along: the note keeps its place in its curve.
- **Lane definitions:** the newest record's: a bipolar lane is −1..1 (2v − 1), and a lane without breakpoints or
  a note without a record gives the lane's **rest** value. Before any record: 0, unipolar.
- **Mono** (no per-note modulation): the newest note's curves. **Per voice** with per-note modulation: each voice
  its own note's (the manager makes Lanes modulators of such a chain follow its expander, as LFOs and Envelopes).
- **Lane 1 and poly pressure (B3):** independent. The pattern's "Send lane 1 as poly pressure" option (default
  on) still sends lane 1 as MIDI poly pressure, which the expander turns into each voice's MPE pressure; a
  Lanes modulator's `lane1` bound to MPE pressure as well adds to it. Bind lane 1 per voice **or** keep the poly
  pressure, not both (switch the option off in the lanes menu when lane 1 is bound).

**Recording** the lanes (poly pressure per key, MPE per member channel, punch-in from a knob or CC, overdub):
docs/qt-daw-actions.md "Recording the lanes" (zynseq only; zynmod and zynlanes.h unchanged).

### API (ABI 14)

`ZYNMOD_ZM_LANES` (outputs 0..3 = lanes 1..4), `zynmod_set_lane_ring(void*)` (0, −1 another ring version),
`zynmod_lanes_info(zm, zynmod_lanes_stats*)`: `matched`, `unmatched`, `misses`, the ring's
`ring_pushed` / `ring_dropped`, the lanes' polarity. Python: `Renderer.set_lane_ring`, `lanes_info`,
`LaneRing` / `LaneRecord` (ctypes mirrors; tests write records as zynseq does). zynseq: `getLaneRing()`,
`getLaneStaged()`; `SEQ_EVENT` grew by 4 bytes (the scheduler's pool 100000 × 48 bytes).

### The manager and the UI

- `ZM/Lanes` (category **Sequencer** in Add Modulator), processors "Clip lanes N", sources "Clip lanes N: lane 1"
  .. "lane 4"; one controller, **channel** ("chain" by default: the chain's MIDI channel). Rendered only: without
  zynmod (Python's fallback) the outputs are the rest values.
- zynseq's ring is attached while at least one Lanes modulator is rendered (`_sync_lane_ring`), detached when
  none is (zynseq then writes no records).
- The **per-note page** (chain options → per-note modulation) lists the chain's clip lanes modulators with their
  matching ("Clip lanes 1: 7 notes with curves"; "⚠ … 3 missed, 2 paired by note: a MIDI tool changing
  notes?"), or offers "Add clip lanes". The matrix, the modulation layer and the pickers show the lane sources as
  any per-voice source ("Clip lanes 1: lane 2 ×4 · per voice").
- `tools/performance`: `kind: Lanes` modulators, bindings from `<id>/lane2`; the build checks the ring is
  attached.

### Measured (zynthian-stuff `results/2026-12-21-clip-lanes-b4`)

Arch VM, PipeWire 48 kHz, 1024 frames, the demo `performances/test-clip-lanes-b4` (AMYX Modal Synth, 4 voices,
per-note modulation, a Lanes modulator: lane 2 → MPE CC1 (AMYX's CC 85 → Structure), lane 3 (bipolar, rest at the
centre) → MPE pitch, 1 semitone at full scale; 7 notes, a three-note chord with three different curves). Played
once and recorded on `zynmod:mpe_out_0` (AMYX's input): 7 of 7 notes matched (all one period late, see above),
0 misses, 0 unmatched, 0 mismatches; each voice's CC values within 0.76 of 127 × its own note's curve at their
frames (the 7-bit rounding: 0.5), each bend within 0.7 of the 14-bit value; every note's first CC and bend at its
note-on's frame; the chord's three voices each their own curve. The same after loading the saved snapshot.

### Tests

- `tests/native/zynmod/test_zm_lanes.py` (offline, records written into a test ring): mono parity frame by frame
  with `LanesModel` (step, linear and curve segments, a stretched lane, a bipolar lane, rest values, a note
  without a record) across a tempo change; a ramp reaching its end after its steps of music whatever the tempo;
  per voice in an expander (a chord transposed: each voice its own note's curve, frame-exact at the note-on);
  misses, late, mismatches and the channel filter; stale records and a full ring; a relocation keeps the curve.
- `tests/native/zynseq/test_lanes_bridge.py` (JACK): zynseq plays a pattern with curves into zynmod's expander;
  every note matched, each voice's CC1 its note's curve, the first value at the note-on.
- RT and sanitizers: `test_jack.py`'s allocation check with a Lanes modulator per voice and a ring fed per note-on
  (0 allocations, matches counted); `stress.c` (TSan, ASan) with a producer thread writing records while the
  ring is attached and detached; `lanes_stress.cpp` (TSan, ASan) stages and sends note-ons (each set copied by
  id after concurrent edits and collections) while a renderer thread reads the ring.
- `tests/unit/test_zm_lanes.py`: the model, the matching rules, the engine, the manager (rendered, the chain's
  channel, the ring attached and detached, per voice), the per-note page.
