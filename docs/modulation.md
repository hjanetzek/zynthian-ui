# Modulation bindings on controllers

A modulation source (a built-in LFO, a MIDI CC, the Anton engine's lanes) moves a
controller's value **around its base**, at up to 100 Hz, without changing the base. Learned MIDI
CCs set a controller absolutely; a binding in `modulate` mode adds to it. Plan: electra-one
`docs/zynthian-page-model.md` §5, §9 (milestone M2).

## Base and effective value

- `zctrl.value` stays the **base**: what the user, MIDI learn, zynseq CC automation, presets and
  ZS3 recall set, what the UI shows, what CC feedback to devices sends, what snapshots and ZS3s save.
- `zctrl.mod_offset`: the sum of the target's `modulate` bindings, `depth × curve(source)`, in
  normalised range units (1.0 = the whole range); `None` when not modulated. `zctrl.mod_limits`:
  the normalised range the effective value stays in (the intersection of the bindings' ranges).
- `zctrl.get_send_value()`: what engines send. The base, or modulated
  `pos2value(clamp(value2pos(base) + offset))`:
  - linear controllers move linearly, logarithmic ones in their log scale (the formula `nudge()` uses);
  - discrete ones (labels/ticks, also reversed ticks) by positions in value order;
  - toggles flip past the middle;
  - integers are rounded;
  - paths and triggers are never modulated.
- `zctrl.send_effective()`: sends `get_send_value()` to the engine without touching the base and
  without device feedback. `send_value()` (any base change) also sends `get_send_value()`, so a
  base change while modulated sends base + current modulation.
- `get_ctrl_midi_val()` / `get_ctrl_osc_val()` stay the base (the UI and CC feedback use them);
  engines call `get_ctrl_midi_send_val()` / `get_ctrl_osc_send_val()`.

## Engines

An engine supports modulation when its send path reads `get_send_value()` (or the `*_send_val()`
helpers): `engine.zctrl_supports_modulation(zctrl)`, from the class attribute
`supports_modulation`:

| Engine | Send path | Support |
|---|---|---|
| jalv (LV2) | jalv stdin `set N v` / `sym=v`; MIDI CC controllers by CC | yes; a tick's values in one write |
| generic fallback (engines without their own `send_controller_value`: Pianoteq, Pure Data, SooperLooper...) | the controller's OSC path or MIDI CC | yes, for controllers with an OSC path or a CC (`supports_modulation = None`: automatic) |
| ZynAddSubFX | OSC (and MIDI CC) | yes |
| FluidSynth, setBfree | MIDI CC | yes |
| sfizz, LinuxSampler (sfz) | MIDI CC | the CC controllers (not keyswitches, not sfizz's voices) |
| Aeolus, mixers, audio player, ALSA mixer, MOD-UI, others with their own send path | reads `zctrl.value` | no (not offered) |

`zctrl.supports_modulation()` combines the engine's answer with the controller's kind; the
manager refuses bindings to controllers that don't support it.

## The echo trap

jalv reports control values as `#CTR>` lines (the `controls` command, plugin-initiated changes,
presets; plain `set` commands aren't echoed by zynthian-jalv 1.12.1). The parser wrote them into
`zctrl.value`: an effective value echoed back would become the base. Now
`zctrl.ignore_engine_fb_modulated()` drops engine feedback for a modulated controller, and for
0.5 s (`MODULATION_FB_HOLD`) after the last effective send, for echoes still in flight when a
binding is removed. Chosen over "ignore values equal to the last sent value": with sends every
10 ms the echo of send N arrives after send N+1 and wouldn't match; plugins may also quantise.
While modulated, zynthian owns the base: a plugin GUI change of that parameter isn't taken over.

## Sources

- `ModulationSource`: an id, a name, `bipolar` (-1..1) or unipolar (0..1), `push(value)` (any
  thread, any rate: only the latest value counts), an optional `owner` (the processor providing it).
- `LFOSource` (`add_lfo(rate, shape, phase)`): free running, shapes sine, triangle, saw, ramp,
  square, random (sample and hold per cycle); a new rate continues from the current position.
- `MidiCCSource` (`add_midi_cc_source(cc, chan=None, device=None)`): a CC (any channel / any
  device when None, device by its uid) drives the source, 0..1, from the state manager's MIDI
  thread (`zynmidi_read()`); the CC still does whatever else it did (MIDI learn, chains).
- External sources: `register_source(source)` / `unregister_source(id)`. The manager doesn't
  store them; their bindings stay while the source is away (dormant).
- `SampledSource`: an external source with timestamped samples (the Anton lanes), "Timed
  sources" below.
- `PortSource`: a plugin's LV2 CV output or control output (`proc:<id>:<symbol>`), stored, for
  the native renderer only ([zynmod.md](zynmod.md)): never computed in Python (its value is the
  renderer's monitor value, for the UI). CV outputs are offered while the renderer runs, as sources
  of CV inputs (phase 1) and of the controllers of jalvs with an automation ring (phase 2); control
  outputs later.

## CV inputs as targets (the native renderer)

With the native renderer (`zynlibs/zynmod`, [zynmod.md](zynmod.md) "Phase 1") a plugin's LV2 CV
input is a target: a pseudo-controller (`CVTargetController`, symbol `cv:<port symbol>`, the TTL's
range or −1..1, a base) the manager keeps (`cv_target(proc_id, symbol)`, `cv_targets_of(processor)`).
A binding from a CV output to it is rendered per sample by the renderer, in the same JACK cycle,
with the maths of this file; the tick never computes it. Depth and base changes go to the renderer
at once (`set_binding_depth()`, the controller's value). Bindings that would close a loop in the
JACK graph are refused (`binding_refusal()`, `last_refusal`). Without the renderer nothing of this
is offered and the rest works as before.

## CV sources on jalv controllers (the native renderer)

With the renderer ([zynmod.md](zynmod.md) "Phase 2") a CV output also modulates an ordinary
controller of a jalv that has an automation ring (below, "Timed automation"): a control port or an
LV2 parameter. The renderer writes the values into the jalv's ring itself (its own ring, records
stamped with JACK frames, a SET and a ramp per cycle), with the maths of this file; the tick never
computes such a binding.
- **One writer per controller**: a controller a CV source drives takes no LFO, MIDI CC or lane,
  and one modulated by those takes no CV source (`binding_refusal()`); remove the other binding
  first. (A restored state with both: the renderer drives it, the Python sources' bindings wait.)
- The base (the controller's value) goes to the renderer, not to jalv's stdin; the indicator shows
  the renderer's effective value (`mod_offset`, from its monitor), as for CV inputs.
- Without the ring (an older jalv, `ZYNTHIAN_MODULATION_TIMED=0`) a CV source isn't offered for
  the controller; without the renderer the binding is dormant.

## Timed sources

A source that knows when each of its values was true (`SampledSource`, `timed = True`; the
Anton engine's lanes since anton-ctrl API 13, docs/anton-engine.md "Timestamped lanes") isn't read as its
latest value: the tick asks for its value **at now − `SAMPLE_DELAY`**, interpolated between the
samples around that time. So the target follows the sender's curve, delayed by a constant, instead
of stepping to whatever sample came last.

- `push_samples([(time_us, value), ...])`: oldest first, `time_us` CLOCK_MONOTONIC in µs
  (`time.monotonic_ns() // 1000`, the clock of `monotonic()` and of the tick's `now`). The last
  `SAMPLE_KEEP` (250 ms) are kept, at least the newest. `push(value)` is a sample now.
- `value_at(t_us)`: linear between the two samples around t when they are at most
  `SAMPLE_MAX_GAP` (20 ms) apart; a longer gap holds the earlier one until the later one's time (a
  sender that sends now and then keeps its steps, at their times); before the first sample the
  first, after the newest the newest (a lane that stops holds its last value). `get_value()` stays
  the latest value (the UI's source display).
- `restart()`: samples were lost (an Anton lane's `lost`: that lane only); the next ones replace
  the buffer, no interpolation across the gap; until their time the value holds the first of
  them. A sample older than the newest (another clock) starts over too.
- **Bound, watched**: the manager keeps each source's `bound` (a binding uses its id, also a
  binding made before the source registered) and calls the source's `on_bound(source)` when it
  changes (with its lock held: only flag there). The Anton engine reads only bound lanes' samples
  (API 14 rules). A UI that shows the sources' values calls `watch_sources()` (`SourceTracker`
  does at each sample); `sources_watched()` is true until `WATCH_TIME` (2 s) after the last
  call, and the unbound lanes are read then too.
- **`SAMPLE_DELAY` = 20 ms**: an Anton lane sample reaches the source with the runtime's poll
  (every 10 ms): measured in the QEMU VM (Basic LFO, 1 kHz) 5.3 ms median, 10.5 ms p99, 0.4 % of
  the samples over 12 ms, one stall of 30 ms in 10 s. 20 ms covers the poll period plus that
  jitter; with it the sent curve was the LFO exactly (20 ms late) at 1005 of 1008 ticks, the
  old latest-value read was off at 976 of 981 ticks (RMS 0.014, p99 0.029 of the -1..1 range at
  1 Hz, growing with the rate); zynthian-stuff results/2026-12-14-anton-tslanes. A sample later
  than the delay means the newest value held for that tick (no extrapolation).
- Other sources (LFOs computed in zynthian, MIDI CC, plain `ModulationSource`) are read at now, as
  before.

Engines without a ring get the values at 100 Hz with the per-engine caps: a curve sampled every
10 ms, applied at each engine's next block. jalv with a ring (below, "Timed automation") gets the
lane's curve as 10 ms ramps at a fixed delay. Sample-accurate timing from the frame times the
lanes carry (`jack_frames`) and sample-accurate MIDI CC targets (zmop's scheduled events at the
sample's JACK frame) are later steps.

## Bindings

`add_binding(source_id, target, depth=0.5, mode="modulate", curve="linear", lo=0.0, hi=1.0)`,
target a zctrl or `(processor id, symbol)`; one binding per source and target (adding again
replaces it).

- **`modulate`:** base + depth × curve(source), limited to [lo, hi] of the range. Several bindings
  on one target add up.
- **`set`:** the source sets the base like a learned CC: `lo + (hi - lo) × source` (a bipolar source
  mapped from -1..1; a negative depth inverts it).
- **curve:** `linear`, `exp` (x·|x|), `log` (sign·√|x|), on the source value.

Bindings are resolved by (processor id, symbol) at every tick, so engines that rebuild their
controllers (sfizz on preset load) keep them. Removing a processor removes its bindings (its id
may be reused) and the sources it owns.

## Rates

- One thread ("Modulation") ticks at 100 Hz while bindings exist; without bindings it waits on an
  event (no ticks).
- Each tick:
  - reads every bound source once (a timed source at now − `SAMPLE_DELAY`, the others at now);
  - sums each target's offset;
  - queues the targets whose effective value changed (an unchanged integer, enum or clamped
    value isn't sent).
- Per target that is at most 100 sends/s, however fast a source pushes.
- Per engine at most `modulation_max_sends_per_tick` sends per tick (default 8, jalv 16: one
  stdin, one parser per jalv process; ZynAddSubFX's parts share one OSC socket).
- Targets over the cap stay queued in order and go in the next ticks with their latest value.
- jalv gets each tick's values in one write.

Measured in the Qt QEMU VM (x86-64, 8 vCPUs):
- 10 bindings (6 Nekobi parameters on jalv, 4 ZynAddSubFX parameters), two LFOs: 100 ticks/s,
  880 sends/s.
- The Modulation thread 2.5 % of a core; zynthian 6.6 % → 10.6 %; jalv 0.5 % → 0.8 %;
  ZynAddSubFX 1.7 % → 4.2 %.
- A tick with two bindings takes 0.11 ms.

## Timed automation (jalv)

Through stdin a value takes effect whenever jalv's command line thread parses it (jitter of the
tick, of the pipe, and of commands queued before it: a preset load holds the command lock for
seconds). jalvs with **`--automation-fd`** (our fork, branch `automation`: `src/tpi.h`) read
**timed and ramped values** from a shared memory area instead, in their process callback:

- **The area.** The engine creates a memfd per jalv (`zynlibs/zyntpi`: `libzyntpi.so` and its
  ctypes wrapper; `tpi.h` is a copy of jalv's), passes it with `--automation-fd N`, and uses it
  once jalv printed `#AUT> ready v1 N` before its prompt (`timed_automation_ready()`). A new area
  at each (re)start (`tpi_generation`: the controllers' segments start over). Without the option
  in `jalv -h`, without libzyntpi, without `#AUT> ready`, or with
  `ZYNTHIAN_MODULATION_TIMED=0` the engine uses stdin as before.
- **The modulation renderer** (zynmod, [zynmod.md](zynmod.md) "Phase 2") writes ring 1 itself, for
  the controllers CV sources drive: the engine keeps the memfd open for it, and passes
  `--automation-order` where `jalv -h` lists it (`#AUT> order PORT`: jalv's order port, connected
  from `zynmod:order_out`, so its records are due in the same cycle). Such a controller is the
  renderer's only: the tick leaves it alone (one writer per controller).
- **Records.** One ring per writer and kind: timed records (ring 0), ASAP records (ring 2). The
  target is the control index of `set N` (`zctrl.graph_path`). `SET` (a value at a time),
  `RAMP` (from the value at its start to its value at start + duration; `LOG`: geometric, for
  logarithmic controllers with a positive minimum), `RELEASE`. Times are CLOCK_MONOTONIC µs
  (Python's `monotonic()`); jalv maps them to frames each cycle (also under jackd2, whose JACK
  clock is MONOTONIC_RAW).
- **What jalv does with them.** Control ports per block (ramps evaluated at each block start),
  parameters (`patch:Set`) at their frame (ramps: one per block). No `#CTR>` echo while a
  controller is automated (`ignore_engine_fb_modulated()` stays as the second line).
- **The tick** (`ModulationManager`, for targets on an engine with a ring,
  `engine.timed_target_ok(zctrl)`: not paths, triggers, MIDI CC controllers, dynamic ranges, value
  followers, nor before jalv told the control index):
  - The values take effect `TIMED_LEAD` (15 ms) after the tick. LFOs (`source.computed`) are
    computed for that time: no added latency. Timed sources (`source.timed`, `value_at()`: Anton's
    lanes, `SampledSource`, "Timed sources") are read at now − `SAMPLE_DELAY` (20 ms) as for other
    engines, and play `SAMPLE_DELAY` + `TIMED_LEAD` = 35 ms after their samples' time, without
    jitter: the segments follow the lane's curve, its samples interpolated at the ticks.
  - Each tick sends a target whose value changed a `RAMP` from where its last segment ended (or
    held) to the new value at tick + lead: a continuous piecewise-linear curve with 10 ms corners.
    Unchanged targets get nothing. Integers, toggles and discrete controllers get `SET`s.
  - Targets with an untimed source (MIDI CC, pushed values) go as `SET`s as soon as possible
    (ring 2).
  - Unbinding: `SET` of the base after the last segment, then `RELEASE`.
  - A base change of an automated controller isn't sent on stdin (the queued segments would
    overwrite it): the next segment carries it.
  - Up to `modulation_max_timed_per_tick` (256) targets per engine and tick, one library call per
    ring; records that don't fit (ring full) go again in the next tick. Stats: `timed`, `asap`,
    `released`, `timed_deferred`, `timed_unsent`.
- `engine.timed_automation_stats()`: the rings' counters (written, read, dropped, late, applied).
- **Measured, an Anton lane** (Basic LFO through the lane reader into tpi-probe, QEMU VM, 48 kHz /
  256, zynthian-stuff results/2026-12-15-anton-lane-to-jalv): through the ring the port follows the
  LFO's own samples at 35.00 ms (0.02-0.1 ms jitter), error 0.005 % (1 Hz) / 0.13 % (5 Hz) RMS of
  the range (the 10 ms segments); by stdin a 10 ms staircase, 25 ms mean lag spread over 20-30 ms,
  error 0.64 % / 3.2 %, parameters a block later. No lane samples lost, no ring records dropped.

## Storage

Every ZS3 (and so a snapshot's `zs3-0`) gets a `"modulation"` key, next to its MIDI learn
(`midi_capture`):

```json
"modulation": {
  "sources": {"lfo1": {"type": "lfo", "name": "LFO lfo1", "rate": 1.0, "shape": "sine", "phase": 0.0},
              "cc1": {"type": "midi_cc", "name": "CC1 ch1", "cc": 1, "chan": 0, "device": null}},
  "bindings": [{"source": "lfo1", "target": [1, "cutoff"], "depth": 0.3},
               {"source": "cc1", "target": [3, "panning"], "depth": 0.5, "mode": "set", "curve": "exp", "range": [0.2, 0.8]}]
}
```

- Saved always, also empty, so recalling a ZS3 saved without bindings removes them.
- Bases are the controllers' saved values, as before. CV inputs (renderer targets) aren't
  controllers of their processor: their bases are in `"cv_bases"` (`{"<proc id>:<port symbol>":
  value}`, only when there are any), and their bindings' targets are `[proc id, "cv:<symbol>"]`
  ([zynmod.md](zynmod.md) "Phase 1").
- Only the manager's built-in sources are stored; engine sources are restored by their engine.
- The plan said "in the chain state". MIDI learn actually lives at ZS3 level (`midi_capture`),
  and bindings may target chainless processors, so they are stored at ZS3 level. Recall still
  respects the chain and processor restore flags.
- **ZS3 recall:**
  - replaces the bindings of the processors that are restored (restored chains' processors and
    chainless ones; not those with `"restore": false`) by the ZS3's;
  - updates or adds its sources (a running LFO keeps its phase);
  - a ZS3 without the key (older zynthian) leaves the bindings as they are.
- **Snapshot load:** resets all bindings and built-in sources, then recalls `zs3-0`.
- **Merge:** the bindings' processor ids follow the merge's new ids; sources named
  `proc:<id>:...` too; bindings of processors not in the snapshot are dropped.
- **Export chain:** keeps only the chain's bindings.
- `purge_zs3()` drops bindings of removed processors from the stored ZS3s.
- **Stock zynthian** ignores the key: checked with upstream tomita's Tk UI in the compare VM (the
  snapshot loads with the bases, ZS3s recall), and in `tests/integration/test_modulation_state.py`.

## API for UIs

`state_manager.modulation` (`zyngine/zynthian_modulation.py`, `ModulationManager`):

| Method | Use |
|---|---|
| `get_sources()` | info dicts (id, name, kind, bipolar, parameters) for a source list |
| `add_lfo(...)`, `add_midi_cc_source(...)`, `get_source(id)`, `unregister_source(id, remove_bindings)` | built-in sources (`LFOSource.configure(rate, shape, phase, name)`) |
| `register_source(source)` | an engine's lanes |
| `add_binding(...)`, `remove_binding(b)`, `remove_bindings(target, source_id)`, `get_bindings(target=None, chain_id=None)` | bindings |
| `is_modulated(zctrl)`, `get_effective_value(zctrl)`, `get_info(zctrl)` | a UI indicator: base, effective value, bindings |
| `zctrl.supports_modulation()` | offer modulation only where it works |
| `set_binding_depth(b, depth)` | a binding's depth (the renderer's fast path for its bindings) |
| `binding_refusal(source, zctrl)`, `last_refusal` | why a source can't be bound to a target ("" if it can) |
| `renderer_running()`, `refresh_port_sources()`, `cv_target(proc_id, symbol)`, `cv_targets_of(processor)`, `poll_renderer()`, `renderer_stats()`, `renderer_owns(zctrl)`, `renderer_area_info(proc_id)` | the native renderer: CV sources, CV inputs, jalv controllers through the ring ([zynmod.md](zynmod.md)) |
| `stats` | ticks, sends, deferred sends, tick time |

The Qt UI's learn UX is below ("UX"); scripts can drive the manager through `tools/zyninject.sh`.

## UX (M5, Qt UI)

Plan: electra-one `docs/zynthian-page-model.md` §5 "Learn UX", §7 M5. As built (details, the
exact three-touch path and screenshots' context: docs/qt-grid-layout.md "Modulation"):

- **Indicator** on every chain control layout's cells: a strip at the bottom with the effective
  value's marker while a controller is modulated (polled at 50 ms).
- **Detail view** of one controller (long press in the Grid layout, the controller options'
  "Modulation..." anywhere): its bindings with depth (bipolar fader), mode (modulate / set) and
  remove; the sources to add, the chain's lanes first, then other chains' lanes, the LFOs (and a
  new one), the MIDI CC sources, "Learn source..."; its MIDI learn; why not, for controllers that
  can't be modulated (`zctrl.supports_modulation()`).
- **Learn modulation** (`LEARN_MODULATION`, or the MIDI learn banner's "Modulation"): touch /
  turn the target, then move a source (picked by itself when exactly one moves) or pick it from a
  list, or move a MIDI CC (a CC source is made); depth +0.50, then the detail view.
- **Lanes** of a source processor on its slot's "Lanes" page, with "bind to..." (a list of the
  chains' controllers, or touch one).

The model, UI independent (`zyngui/zynthian_modulation_ui.py`, tests
`tests/unit/test_modulation_ui.py`; the Qt part `tests/unit/test_qt_modulation.py`):

| API | Use |
|---|---|
| `indicator(manager, zctrl)` | `(bound, fraction)`: the effective value's position 0..1 while modulated, else -1 |
| `unsupported_reason(zctrl)` | "" or why a controller can't be modulated |
| `SourceTracker(manager, window=0.6, threshold=0.04)` | `sample(now)`, `latest(id)`, `is_moving(id)`, `moving()`, `ready` |
| `list_sources(manager, chain_id, tracker, chain_manager, target=None)` | picker entries in order: `chain`, `other` (by chain order), `lfo`, `midi_cc`, `external`; each id, name, kind, group, groupName, chainId, bipolar, value, moving. CV outputs while the renderer runs; with a target only the sources it can take |
| `lanes_of(manager, processor)`, `provides_lanes(processor)` | a source processor's lanes (its sources by `owner`) |
| `target_choices(processors, manager=None, source=None)` | `[(processor, [zctrl])]`: the controllers that take modulation, with the manager also the CV inputs (renderer), with a source only those it can be bound to |
| `ControllerModulation(manager, zctrl)` | `supported`, `reason`, `bindings()`, `infos(tracker)`, `add(source_id, depth=0.5, mode)`, `set_depth(i, d)`, `nudge_depth(i, steps)`, `set_mode(i, mode)` / `toggle_mode(i)` (keeps its place), `remove(i)`, `new_lfo(rate, shape)` |
| `LearnModulation(manager, tracker, depth=0.5, on_bound, on_change)` | states `idle` / `target` / `source`: `start(target=None, source_id=None, chain_id=None)`, `set_target(zctrl)`, `pick_source(id)`, `midi_cc(chan, cc, val)`, `poll(now)` (the auto-pick), `candidates()`, `stop()`, `text()` |

Auto-pick: once the tracker's history covers its window in the source stage, the sources moving
then are the baseline; if exactly one moves, it is picked; later the one source that starts moving
(not in the baseline, exactly one) is; baseline sources that stop moving count again when they
start. So with a single running lane it is picked at once, with an LFO running too the list
decides unless the user moves another source.

## For engines providing sources (the Anton engine)

Per lane:

```python
src = SampledSource(f"proc:{processor.id}:{lane}", name=lane, bipolar=False, owner=processor)
state_manager.modulation.register_source(src)
# from one thread (the Anton runtime's poller), each read's samples of the lane:
src.push_samples([(time_us, value), ...])   # 0..1 (bipolar=True: -1..1); push(value): now
src.restart()                               # samples were lost
```

A source without times is a plain `ModulationSource` with `push(value)` (the latest value).

- On processor removal the manager drops the processor's sources (by `owner`) and the bindings
  targeting it; bindings *from* its lanes to other processors stay dormant (an engine restart
  re-registers the same ids). Remove them with `remove_bindings(source_id=...)` if the lane is gone
  for good.
- Use the `proc:<id>:<lane>` id form: snapshot merges remap it.
- The engine stores its lanes in its own state (`get_extended_config`); the bindings are stored
  by the manager.
