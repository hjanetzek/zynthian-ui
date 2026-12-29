# Modulation bindings on controllers

A modulation source (a ZM modulator's output: LFO, Random, MIDI CC, MIDI note, Envelope; the Anton
engine's lanes; a plugin's CV output) moves a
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
- `ZMSource`: an output of a **ZM modulator** (LFO, Random, MIDI CC, MIDI note, Envelope), `zm:<proc
  id>:<output>`, owned by its processor in a modulation chain or an instrument chain ("ZM
  modulators", "Local modulators" below). They
  replace the manager's former built-in `LFOSource` and `MidiCCSource` (M2, no migration).
- External sources: `register_source(source)` / `unregister_source(id)`. The manager stores no
  sources (their owners register them again); a binding stays while its source is away (dormant),
  unless the source drops its bindings with its owner (`drop_bindings_with_owner`: the ZM
  sources).
- MIDI for sources: `add_midi_listener(key, fn)` / `remove_midi_listener(key)`; the state
  manager's MIDI thread (`zynmidi_read()`) passes every channel event (`midi_event(izmip, evtype,
  chan, data1, data2)`, not the master channel's, not those a ctrldev driver took) while there
  are listeners. The events still do whatever else they did (MIDI learn, chains).
- `SampledSource`: an external source with timestamped samples (the Anton lanes), "Timed
  sources" below.
- `PortSource`: a plugin's LV2 CV output or control output (`proc:<id>:<symbol>`), registered
  by `refresh_port_sources()` while the renderer runs, for the native renderer only ([zynmod.md](zynmod.md)): never computed in Python (its value is the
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
- Other sources (ZM LFOs and Randoms computed in zynthian, ZM MIDI CC and note, plain
  `ModulationSource`) are read at now, as before.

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
may be reused) and the sources it owns (a ZM modulator's with their bindings).

## Modulation chains

A **modulation chain** holds modulators: processors whose job is to produce modulation signals
(design: zynthian-stuff `research/2026-12-19-modulation-chains-and-graph-design.md` §1; step M1).
It is modelled on a mixbus: a mixbus is a chain whose strip is an MR processor (`is_mixbus()`), a
modulation chain one whose strip is an **MM** processor, the **modulation strip**
(`zyngine/zynthian_engine_modulation_strip.py`).

- **The model** (`zynthian_chain`):
  - `chain.modulation_proc` (the MM processor; not `zynmixer_proc`: no audio, no zynmixer channel),
    `is_modulation()`, `get_type() == "Modulation"`;
  - a fourth slot list, **`mod_slots`**: the strip in the first slot, then one modulator per slot,
    side by side (they don't feed each other; the order is only for display), `get_modulators()`,
    `get_slots_by_type("Modulator")`. Every processor in a modulation chain has the type
    `"Modulator"`, whatever its engine's type (an LFO plugin stays an "Audio Generator" in the
    engine list);
  - no `synth_slots`, no `audio_slots`, no audio routes (`audio_out` is empty); modulators reach
    their targets only through the modulation manager (bindings).
- **The strip (MM)**, one engine for all strips, registered like MI/MR (not user-listed), no JACK
  ports. Its controllers:
  - **amount** (0..1, default 1): the effective depth of every `modulate` binding whose source is
    owned by a processor of the chain is depth × amount (a `set` binding's depth is only its
    direction: the amount leaves it alone). MIDI-learnable, and modulatable itself (by a Python
    source);
  - **hold** (the strip's mute, `set_chain_mute()`): the chain's bindings are suspended (stored,
    shown, not evaluated) and their targets return to their bases.

  A source belongs to a chain through its owner processor (`source.owner`; a CV output's
  `PortSource.proc`): ZM modulators' outputs, plugin CV outputs, Lua Sources' lanes. Sources of
  other chains are unaffected.
- **In the maths** (`ModulationManager`): `source_strip()`, `source_scale()` (the amount, `None`
  while held), `effective_depth()`, `is_held()`. The tick scales each binding (one factor per
  source and tick) and skips held ones, so their targets go back to the base. The renderer
  (zynmod) gets depth × amount; `strip_changed()` (the engine calls it on each change) passes a new
  amount through the depth fast path (no table swap) and a hold change as a table update
  ([zynmod.md](zynmod.md) "Modulation chains").
- **Activity:** `chain_activity(chain)`, the strip's meter as a mixer strip's after its fader: the
  largest |value| of the chain's bound sources (the renderer's monitor for CV outputs, the latest
  value for Python sources) × the amount; 0 while held.
- **MIDI:** an optional channel. With one (`set_modulation_midi_chan(chain_id, chan)`), the chain
  gets a zmop as a MIDI chain and autoconnect feeds it to all its modulators that have a MIDI input
  (`zynautoconnect.chain_zmop_procs()`); `None` frees the zmop. No channel: no MIDI input.
- **Order:** `add_modulation_chain()` puts a new modulation chain after the other modulation chains
  and the instrument chains, before the first mixbus and the pinned chains (main): in the mixer and
  the chain manager they read as "instruments, modulation, buses".
- **State:** no new chain key: the slots hold MM (first, so a snapshot restores the strip before
  its modulators), the strip's amount and hold are its controllers in the ZS3's processor states
  (ZS3 recall, snapshots, MIDI learn as any processor's), the MIDI channel is the chain's. Export
  and merge work as for any chain (bindings follow their targets: a modulation chain exported
  alone keeps no bindings to other chains' targets). Older snapshots load unchanged.

### What is a modulator

- **LV2 plugins** with **no audio ports and at least one CV or control output** (control outputs
  other than the latency port). The port counts come from the LV2 data at a full rescan
  (`generate_engines_config_file()`: `"PORTS"` in the engine config and the plugin info cache); an
  engine config from before has none, so its plugins aren't offered until a rescan. In the AMS set
  the LFOs, the Multiphase LFO and the envelopes qualify, VCO/VCF/VCA don't.
- **Overrides** for misfits both ways: `zynthian_lv2.MODULATOR_OVERRIDES` (built in: MIDI tools
  whose control outputs only report their state, e.g. QMidiArp, x42's MIDI tools) and the user's
  `$ZYNTHIAN_CONFIG_DIR/modulator_overrides.json` (`{"<plugin URI or JV/<name>>": true/false}`).
- **ZM modulators** (`ZM/<kind>`, below): built in, in modulation chains and as local modulators
  of instrument chains ("Local modulators").
- **Lua Sources** (AT): the generic entry and the presets of the Automation bank.
- Categories (`engine_categories["Modulator"]`, by the name): LFO, Envelope, Random, MIDI,
  Sequencer, Utility, Lua Sources (the ZM modulators by their kind). `get_modulator_engines()` is a view (copies with that category), the
  engines' own TYPE and CAT stay.

### UI (Qt)

- **ADD → Modulation:** the modulators by category; the one chosen starts a new modulation chain
  (no MIDI channel).
- **Chain options** of a modulation chain: "Add modulator", "MIDI channel (…)" (the list offers
  "none"), "Modulation..." (the matrix filtered to the chain); of other chains "Modulated
  by..." (the same, below), and of instrument chains "Add modulator" (a local modulator, "Local
  modulators").
- **Chain manager:** a modulation chain is a column in its own colour (theme token
  `nodeModulation`): its header, a row per modulator, the strip ("Modulation Strip") at the bottom.
  An instrument chain's local modulators: rows below its audio output ("Local modulators").
- **Mixer:** its strip without a zynmixer channel: fader = amount, mute = hold, the meter its
  activity (at most 20 Hz), no balance, solo, record or sends; the legend shows a heartbeat icon
  and the MIDI channel. Values follow `SS_MODULATION_STRIP_VALUE` (S_MIXER: chain_id, symbol,
  value).
- **ZM modulators** (M2): in ADD → Modulation's categories (LFO, Random, MIDI) and "Add
  modulator"; their controllers on the chain's control pages; their outputs on the slot's
  "Lanes" page ("bind to...") and in the source picker, grouped by modulation chain. The detail
  view's "Add Modulator" (any modulator) and MIDI CC learn make them ("ZM modulators").
- **Chain pane** (chain control's side column, daw layout): a modulation chain's modulators (each
  with how many targets it has) and its strip; under the processors of other chains their
  modulations, and an instrument chain's local modulators after its nodes ("The chain pane",
  below).
- **The modulation matrix** ("The modulation matrix", below): main menu "Modulation", the chain
  options' "Modulated by..." / "Modulation...".
- **Per note:** modulation chains are mono and shared; per-voice modulation is an instrument chain's
  option ("Per-note modulation", [below](#per-note-modulation)). An instrument chain's options
  toggle its engine's MPE flag ("MPE synth").
- Not yet: presets of ZM modulators, the strip optional in the mixer.

## Local modulators

Modulators can also live **in an instrument chain** (decided 2026-12-20: "add modulators to the
instrument chain by default; one would rather create them in a modulation chain when intending to
use them for several chains, and a modulator can move from the instrument chain to one"). An
instrument chain's own modulators are its **local modulators**; modulation chains stay as they are.

- **Where:** any chain but Main, a mixbus or a modulation chain
  (`chain.takes_local_modulators()`; `takes_modulators()`: a modulation chain or such a chain):
  a synth chain, a MIDI or audio chain, an empty MIDI or audio chain. They sit in the chain's
  `mod_slots` (no strip in the first slot), type `"Modulator"`, one per slot, side by side:
  `chain.get_modulators()`, `get_local_modulators()` ([] for a modulation chain).
- **Which:** ZM modulators, LV2 modulators and Lua Sources, as in a modulation chain.
  `chain_manager.add_processor(chain_id, eng_code, as_modulator=True)` adds any of them as a
  modulator (an LV2 modulator's engine type is its plugin class: without the flag an AMS LFO would
  be the chain's synth); a ZM modulator is one anyway. Refused in Main, mixbuses and without a
  chain. `add_zm_modulator(kind, chain_id)` takes an instrument chain too.
- **No strip:** an instrument chain has no MM strip, so its local modulators have **amount 1 and
  are never held** (`source_strip()` is None); the chain's mute isn't a hold. The UI says so where
  a local modulator is made or moved (chain options' "Add modulator", "Add Modulator"'s choice,
  the move dialogs).
- **MIDI:** exactly as a modulation chain's: the chain's zmop feeds its modulators with a MIDI
  input (`chain_zmop_procs`: the first MIDI tools or synth, and the modulators), the ZM modulators
  take the notes of the chain's channel (MIDI note, retrigger; Python's MIDI thread), the native
  renderer reads the chain's zmop (`zm_midi_spec`: `("chain", id)`, [zynmod.md](zynmod.md) "M2b").
- **Mono or per note:** local modulators run mono (the chain's notes through the mono allocator:
  last-note priority, legato), unless the chain's **per-note modulation** is on
  ([below](#per-note-modulation), [zynmod.md](zynmod.md) "Per-note modulation"): then its ZM LFO,
  Random, MIDI note and Envelope (and a Slew of them) run **per voice**.
- **Display:**
  - chain manager (Chains layer): a row per local modulator **below the chain's audio output**
    (after its MIDI output, for a MIDI chain), in the modulation colour, without lines: the
    synth/audio flow reads as before and the modulators sit apart from it;
  - modulation layer: their edges start at those nodes, in the modulation colour (`modEdge`);
  - side pane (and the keypad layout's side chain): after the chain's nodes, with their target
    counts ("→ 2 targets"), separate from the processors' "→ target" sub items;
  - matrix: grouped under the instrument chain (by source; the chain's "+" adds a local modulator),
    the picker groups them as "This chain" or under the chain's title;
  - their controllers are on the chain's control pages as any processor's.
- **State:** the chain state gets `"modulators"`: the local modulators' processor ids (only when it
  has any; they come back `as_modulator`); their controllers in the ZS3s' processor states, their
  bindings in the ZS3s' `"modulation"` as any. Merge remaps the ids. **Export chain carries them
  and their bindings** (a source of the chain, a target in it), unlike a modulation chain's
  modulators, which stay behind with their chain.

### Per-note modulation

An instrument chain whose synth has the MPE flag ("MPE synth" in its chain options) offers
**"Per-note modulation..."** (decided 2026-12-20, replacing the poly mode of modulation chains;
[zynmod.md](zynmod.md) "Per-note modulation" has the details):

- **On:** an MPE expander in the chain's MIDI path gives every note a voice (an MPE member channel to
  the synth); the chain's local ZM modulators run per voice and drive the synth's per-voice targets
  ("MPE pitch", "MPE pressure", "MPE timbre (CC74)", and "MPE CC1..3" where the synth has them: [The
  synth's MPE routing](#the-synths-mpe-routing)) per note: an envelope per note, an LFO
  retriggered per note, a note's key tracking on its own timbre. **LV2 modulators and Lua Sources
  in the chain stay mono** (shared by the voices); the page says so.
- **Settings** (the page): on/off; **voices** (the synth's polyphony when it tells, else 4; or
  1..15: as many as the synth's voices, so the two stay together); **legato**; **MPE controller
  input** (off: the chain keeps its MIDI channel, a keyboard's or the sequencer's notes; on: the
  chain takes all channels and reads them as MPE, channel 1 the master). Stored in the chain state
  and every ZS3 (`"per_note"`); export carries it with the chain's modulators.
- **Modulation chains are mono and shared:** their modulators can still drive a per-voice target,
  as the same value on every voice (a global offset), or any mono target.
- **Mono targets from a per-voice source** (a per-note Envelope on a filter cutoff) read the voices
  by the binding's **reduction**: last (the newest note, default), max, sum or **mean** (the
  source options of the detail view).
- **The synth's own CV outputs** (AMYX Modal Synth's `cv_out_1/2`): while per-note modulation feeds
  the synth, the modulation screen doesn't show their values (watching them would close a JACK loop
  through the renderer), and a binding from one of them is refused ("…'s CV output is bound as a
  source while per-note modulation feeds it"); per-note modulation keeps running. Its audio reaching
  the driver, or MIDI the router doesn't route to the chain, isn't a loop (zynmod.md "Graph order and
  loops").
- **Without the MPE flag** the entry says "needs an MPE synth" and its page offers the flag; the
  local modulators run mono there (also per note in the musical sense: the last note's envelope).
- **Display:** the chain options "Per-note modulation (4 voices)...", the side pane "Per-note: 4
  voices" under the synth and "LFO 1 ×4" for a per-voice modulator (the chain manager's rows too),
  the matrix "LFO 1 ×4 · per voice" (or "· mean" for a mono target).

### The synth's MPE routing

zynthian only **feeds values per voice** through the MPE dimensions (pitch bend, channel pressure,
CC74) and up to three **extra per-channel CCs**; what they drive is **the synth's** per-voice
routing (decided 2026-12-21: zynthian doesn't remap dimensions itself). A synth says how it routes
them with **ports named by this convention** (any LV2 plugin may adopt it; AMYX's modal synths have
them since amyx f9600b83, modal_res 1.6, groups "MPE", "MPE CC1".."MPE CC3"):

| Port | What zynthian reads |
|---|---|
| `mpe_pressure_dest`, `mpe_timbre_dest` | an enumeration: the **label** of its current value's scale point names the destination ("Damping"); a label "Off" (or "None") means it drives nothing |
| `mpe_cc1_number` .. `mpe_cc3_number` | an extra CC's number (0..119): its presence offers the target "MPE CC1".."MPE CC3" |
| `mpe_cc1_dest` .. `mpe_cc3_dest` | as the other `_dest` ports, for the extra CC |

(`*_amount`, `mpe_bend_range` are the synth's; zynthian doesn't read them. The expander assumes the
MPE bend range of 48.)

- **Per-voice targets "MPE CC1..3"** (`mpe:cc1`..`mpe:cc3`, 0..1, base 0) on a per-note chain's synth
  with the `_number` port: the expander sends them on each voice's member channel with **the
  synth's number** (CC = value × 127): before the note on, with the other expression, then on change,
  frame-stamped (`renderer-mpe`, `exact`). They take the renderer's sources as the other MPE
  targets: per voice from the chain's per-voice modulators, the same on every voice from a mono source
  (a global offset). The synth applies a CC sent before a note on to that note (AMYX: 768702b0).
- **The number follows the port:** the manager polls the ports (`poll_renderer`, with the monitor);
  a changed number makes the expander's target again with it (the bindings follow). Refused with a
  reason in the matrix: 74 ("its CC number is 74: MPE timbre's"), or a number an earlier extra CC
  has ("MPE CC1 has its CC number (85) already"; the earlier one runs).
- **Names:** "MPE pressure → Damping", "MPE timbre → Bright+Pos", "MPE CC1 → Structure", "MPE CC2 →
  Off"; pitch stays "MPE pitch". A destination "Off" is **greyed** (the matrix's target, the detail
  view's title, the side pane's entry), still bindable. A CC target without a `_dest` port: "MPE CC1
  (CC85)". Without the ports: the plain names ("MPE pressure", "MPE timbre (CC74)", no CC targets).
  The names are read when asked (`MPETargetController.name`, `.mpe_off`, `.mpe_cc`); a changed port
  moves the manager's generation, so the views (matrix, detail view, per-note page, side pane, the
  modulation layer's matrix) show the new labels. The modulation layer itself shows processors only.
- **Where:** the per-note page lists the synth's per-voice targets ("Per-voice targets": a tap opens
  the detail view), the controller options' "MPE targets...", the pickers, the matrix, the detail
  view, the side pane ("Envelope 1 ×4 → MPE CC1 → Structure").
- **No generic fallback:** a synth without `mpe_cc<n>_number` ports gets no CC targets (user-set CC
  numbers per chain weren't worth their state and UI for now).
- Helpers (`zyngine/zynthian_modulation.py`): `mpe_routing_port()`, `mpe_dest_label()`,
  `mpe_cc_number()`, `mpe_target_offered()`, `mpe_target_title()`; the manager's `mpe_cc_refusal(z)`.
  Tests: `tests/unit/test_mpe_cc_targets.py`.

### Screens that send MPE

A screen that plays a chain itself (an MPE touch keygrid, a pad grid) sends through the **UI MIDI
input** (`lib_zyncore.ui_send_*`, `ui_send_midi_event`: ZynMidiRouter's `ZMIP_FAKE_UI`) or, like
the ease-mpe keygrid, through a **JACK MIDI output of its own** ("The MPE keygrid device", below),
and asks **`chain_manager.mpe_input_mode(chain)`** (chain, chain id or None: the active chain) how;
channels 0-based:

- `{"mode": "mpe", "master": 0, "members": [1, …, 15], "channel": None, "shared": {…}}` when the
  chain takes MPE: an MPE synth on **all channels** (init_MPE's lower zone, 15 members) or
  **per-note modulation running with "MPE controller input"** (the expander reads channel 1 as the
  master). Send each note on a member channel of its own, its pitch bend, channel pressure and CC74
  there; zone-wide messages on the master.
- `{"mode": "channel", "master": None, "members": [], "channel": ch, "shared": {}}` otherwise: plain
  notes on the chain's channel (also per-note modulation without MPE input: its expander gives the
  notes their voices). `channel` None, as for the UI keyboards (the active chain's channel 0..15,
  else nothing), for a chain on all channels without MPE, without a MIDI channel or on the MIDI
  master channel.

What the router does with the UI input (checked in an Arch VM, 2026-12-20, AMYX Modal Synth):

- **Channels arrive as sent.** The UI input isn't an "active chain" input: nothing is translated to
  the active chain's channel and the active chain doesn't matter. A chain on all channels gets every
  channel unchanged.
- **The MIDI master channel** (webconf, `ZYNTHIAN_MIDI_MASTER_CHANNEL`,
  `zynthian_gui_config.master_midi_channel`) is dropped from every input, the UI's too: it's left out
  of `members`. With the master channel on 1 (0-based 0) the zone's master is dropped: `master` None,
  only the members' per-note messages get through.
- **Every chain hears the UI input:** a chain on a member's channel (or on all channels, or with MPE
  controller input) plays that member's notes too, whatever chain is active. `shared` lists them by
  channel (`{1: [chain_id, …]}`); a screen may leave those members out (MPE senders can use fewer
  members, notes then share a channel's expression).

#### The MPE keygrid device

The ease-mpe keygrid (its library `libeasempe`, loaded by its Qt screen, runs an evdev thread
and a JACK client in zynthian's process) sends through its own JACK MIDI output, a MIDI input
device of zynthian's (`zynautoconnect`: `is_mpe_keygrid_port_name`, `mpe_keygrid_name`; the
state manager's `forget_mpe_keygrid_port` / `restore_mpe_keygrid_port`):

- **Recognised by name:** a JACK client whose name starts with **`ease-mpe`** (`ease-mpe`, further
  instances `ease-mpe-2`, …) with the MIDI output **`mpe_out`**. Matched on the port name, not on
  JACK metadata (`JACK_METADATA_PRETTY_NAME` isn't reliable under PipeWire). The library connects
  nothing: autoconnect does, whenever the client exists (port registration → the next pass, at
  most ~2 s).
- **The device:** uid = the port name (`ease-mpe:mpe_out`), name **"MPE keygrid"**, the client's
  suffix appended for further instances (`ease-mpe-2` → "MPE keygrid 2"). Listed under
  "INTERNAL DEVICES" in the MIDI config (Tk and Qt), with its own zmip (`ZynMidiRouter:devN_in`).
- **MULTI mode by default** (not active chain mode), routed to all chains ("MPE input here", below,
  routes it to one), SysEx off: the member
  channels reach every chain unchanged, nothing is moved onto the active chain's channel, and the
  active chain doesn't matter. The mode stays user-editable in the MIDI config; a MIDI capture
  reset (`reset_midi_in_dev_all`) sets it to MULTI again (other devices: active chain).
- **Lifecycle:** the client may come and go (the screen opened and closed, zynthian restarted).
  When it goes, its mode, SysEx flag and routing are kept by uid (`state_manager.mpe_keygrid_states`,
  also in the snapshot's MIDI capture state while it's away) and its zmip gets the defaults of
  other devices; when it comes back it takes its **last zmip** again (new devices take other free
  slots first; `zynautoconnect.take_free_zmip`, for every device) with those settings. A state in
  the ZS3 wins over the default. No device entry stays behind.
- **The router's usual rules** apply as to a hardware MPE controller (except the MIDI master
  channel: not applied to an MPE device's zone, [MPE devices](#mpe-devices)), and a **synth
  chain drops CCs from devices** unless they are in the chain's **MIDI CC** list (`cc_route`,
  default 64/66/67/69: `FLAG_ZMOP_DROPCC`, the UI input is exempt). CC74 (slide/timbre) needs 74
  in the chain's MIDI CC list, for the synth and for the MPE expander (fed from the zmop): **a chain
  that takes MPE gets it automatically** (below); notes, pitch bend and channel pressure pass as
  they are.
- **CC74 for MPE chains** (decided 2026-12-20): a chain that takes MPE input
  (`mpe_input_mode(chain)["mode"] == "mpe"`: an MPE synth on all channels, or per-note modulation
  running with MPE controller input; `chain.takes_mpe_input()`) gets **74 added to its MIDI CC
  list** (`chain.apply_mpe_cc_route()`, `chain.MPE_CCS`) when it becomes MPE: its channel set to
  all (`apply_zmop_midi_chan`), the MPE flag set (`init_MPE`), the expander started with MPE
  controller input, and after loading a snapshot (`init_MPE`). It's in the chain's state
  (`"cc_route"`) as any entry. **Kept** when the chain stops taking MPE (harmless, and the list
  stays the user's to edit); the other entries are untouched. Existing chains get it the next time
  their MPE state is applied or on load (no migration).

Checked in an Arch VM (2026-12-20, AMYX Modal Synth, a stand-in `ease-mpe` client sending master 0
and members 1-3 with notes, bend, CC74 and pressure): a chain on all channels and a chain with
per-note modulation + "MPE controller input" (its expander) get members 1-3 intact whatever chain
is active; a chain on channel 2 only member 1's; the master channel on member 2 drops member 2
only; CC74 arrives (and the expander applies it per voice) once 74 is in the chains' MIDI CC list
(added by hand then; since CC74 for MPE chains automatically).
The client removed and re-created took the same zmip with its routing; `ease-mpe-2` came up as
"MPE keygrid 2" on its own zmip.

#### MPE input here

The MPE keygrid plays **all chains** by default (MULTI mode, routed to every chain), right for a
fresh setup and wrong for playing: its member channels reach every chain on them. **"MPE input
here"** (decided 2026-12-20) routes the MPE input devices to one chain, from where one plays:

- **The MPE input devices:** `zynautoconnect.get_mpe_input_zmips()` (`is_mpe_input_zmip`): the
  inputs marked **"MPE device"** ([MPE devices](#mpe-devices), below; the ease-mpe keygrids by
  default).
- **The top bar's button** (Qt, `TopBarMpeButton.qml`, `zyn.mpeInput`: `zynqt/mpe_input.py`), right
  of the title, in front of the status area (tk, Slate and the themes built on tk's bar), on the
  **screens about a chain**: chain control, chain options, the chain manager (its selected chain)
  and the mixer (its selected strip). All of them select by the **active chain**, so that's the
  chain. Shown only with an MPE input device and for a chain with MIDI input (not Main, not an
  audio chain).
- **States** (`chain_manager.mpe_input_routing(chain)`): **"MPE" filled**: on (the devices are
  routed only to this chain); **"MPE+" outlined**: shared (here and on other chains, e.g. the
  default); **"MPE" dimmed, struck out**: off (not this chain).
- **A tap** routes them **only to this chain** (`chain_manager.route_mpe_input(chain, "only", zmips)`:
  unrouted from every other zmop; other devices untouched), one tap for the common switch. **When
  already on**, a tap gives a small menu: **back to all chains** (`"all"`) or **off for this
  chain** (`"off"`; the others unchanged).
- **Several MPE devices** (2026-12-22): the button reads **"MPE▾"** and a tap **lists them**
  (`chain_manager.mpe_input_devices(chain)`: each device's routing to this chain, ☒ only this
  chain, ◩ this chain and others, ☐ not this chain), plus "All MPE devices: all chains". The one
  picked plays **only this chain, and no other MPE device plays it** (`route_mpe_input(chain,
  "only", [zmip])`); the one already on: its menu. So each MPE chain has its own device, several at
  the same time. The button's state: "on" if a device plays only this chain, else "shared" if one
  plays it with others, else "off". The CUIA takes the device's zmip as a second parameter.
- **A chain that doesn't take MPE** (`mpe_input_mode(chain)["mode"] == "channel"`) gets an
  **offer** first (`chain_manager.mpe_input_fixes(chain)`, `apply_mpe_input_fix`), nothing changed
  silently: per-note modulation without MPE input: **MPE controller input on**; a synth with the
  MPE flag on one channel takes MPE already ([MPE devices](#mpe-devices): the channel rule); a synth
  without the MPE flag: **the flag** (the engine's, everywhere); always also **"Route it as it is"** (only the members
  on its channel play it). Then routed here. Chains without a synth (MIDI chains) are routed as they
  are.
- **New chains:** a new chain gets an MPE input device only while the device plays all chains
  (`_init_chain_zmop`, `_mpe_input_narrowed`): once narrowed to one chain, adding a chain doesn't
  make it shared again.
- **Persistence:** it's the device's routing, stored as before: the ZS3's / snapshot's MIDI
  capture state (`routed_chains`) and, while the keygrid is away, `state_manager.mpe_keygrid_states`
  (its re-creation takes it again).
- **Also:** chain options' **"MPE input → this chain (shared / this chain only / off)"** (the same
  action, for keypad and encoder users), and the Qt CUIA **`MPE_INPUT_HERE`** (the active chain,
  or a chain id as its parameter).

#### MPE devices

**Any MIDI input can be an MPE controller** (2026-12-22, zynthian-stuff
`results/2026-12-22-mpe-device-option-issues.txt`): the per-device option **"MPE device"** in the
MIDI input options (Tk `zynthian_gui_midi_config`, Qt `zynqt/screens/routing.py`), next to "SysEx
to chains"; the device list shows `≋` for it.

- **Default:** off, on for the ease-mpe keygrids (by name: `mpe_device_default`). The setting is
  kept by uid (`zynautoconnect.mpe_device_uids`, also while the device is away) and stored in the
  MIDI capture state as **`"mpe_device"`** (snapshot and ZS3, as `zmip_sysex`; a state without it:
  the default; a state for a device that is away applies when it comes).
- **Marked:** the router gets its **lower zone** (`zmip_set_mpe_zones(zmip, 15, 0)`: master channel
  1, members 2-16; the step ring's records carry `ZYNRING_MIDI_MPE` / `ZYNRING_MIDI_MASTER`, so the
  B5 recording takes its notes per member channel); it is **MULTI** (no channel folding; the input
  mode isn't offered while marked); "MPE input here" routes it. Switched: applied at once
  (`set_mpe_device`), the routes with the next autoconnect pass (`apply_mpe_device`,
  `route_zynseq_record_inputs`, `apply_mpe_chain_routes`). Unmarked: no zone, active chain mode.
- **Its zone layout** (phase 3, 2026-12-23): "MPE device" offers **lower** (the default: master channel 1, members
  2-16), **upper** (master 16, members 1-15), **both** (7 + 7) or **auto**: the router learns the zones from the
  device's own MPE configuration message (`zmip_set_mpe_auto`: RPN 6 on channel 1 sets the lower zone's members, on
  16 the upper's; an overlapping zone shrinks the other; 0 ends a zone; the lower zone until one comes). Kept by uid
  (`mpe_zone_uids`), stored in the MIDI capture state as **`"mpe_zone"`**; Tk and Qt device options. The chain's
  "MPE controller input" has the same choices for its expander (per-note page; docs/zynmod.md "Phase 3").
- **"Repeated key"** per device (phase 3): as each chain says (default), new voice or retrigger, for chains with
  per-note modulation (the expander by the note's source input); stored as **`"repeat_key"`**.
- **The MIDI master channel** (zyncoder `zynmidirouter.c`): **not applied to an MPE device's zone**.
  zynthian drops its MIDI master channel from every input before routing; on an MPE device that is
  the zone's master or a member channel, which then never reached the chains nor the recording.
  An MPE controller's channels are its notes'; zynthian's master-channel functions (program change
  to ZS3, CUIAs by note) come from other inputs. (Chosen over a warning: a warning leaves the
  device broken; with the rule nothing to configure.) Other channels and inputs as before.
- **The per-input channel rule** (zyncoder `zmop_set_route_chans_all`): a chain that takes MPE
  (`chain.takes_mpe_input()`: per-note modulation with MPE controller input, or a synth with the
  MPE flag) **keeps its own MIDI channel**; only the routes from the MPE devices (and from the UI
  input, for screens that send MPE) pass **all their channels untouched**
  (`chain.apply_mpe_routes`). Every other input reaches it on its channel, active chain /
  multitimbral as any chain: a plain keyboard on another channel doesn't play it. Which MPE device
  plays it is its route (above). Without an MPE device routed to it, it is a plain chain on its
  channel. A chain on **ALL** channels keeps upstream's meaning: every channel from every input
  (ALL is the explicit omni setting, also used for non-MPE multichannel play; set a channel for the
  rule).

### "Add Modulator"'s destinations

`modulator_destinations(chain_manager, zctrl)` (the one place of the rule):

1. **"In this chain"**: the controller's own chain, the default (a local modulator; for a
   modulator's controller in a modulation chain, that chain);
2. then the modulation chains, the current one first (same titles told apart by their modulators);
3. then "New modulation chain...".

Without modulation chains (other than the controller's own) "In this chain" is the only entry:
**no question**, the modulator goes into the chain at once (one SELECT less for the common case);
moving it to a modulation chain later is one entry of its processor options. With modulation
chains the choice shows, "In this chain" first and selected. A controller of Main, a mixbus or a
chainless processor: as before (no modulation chain: a new one; one: that one; several: the
choice). The matrix's "New LFO" (`ControllerModulation.new_lfo`) follows the default; MIDI CC
learn still makes its ZM MIDI CC in the current modulation chain (a CC is usually shared).

### Moving a modulator

`chain_manager.move_modulator(processor, chain_id)` (chain_id None: a new modulation chain):

- **keeps the processor**: the same object, id, engine, state, sources and bindings. Its source ids
  (`zm:<id>:...`, `proc:<id>:<symbol>`) and the bindings to its controllers stay valid; only the
  slots change (the engine's remove/add aren't called: they would drop a ZM modulator's sources);
- its MIDI follows: the new chain's zmop (autoconnect, `chain_zmop_procs`), the renderer's MIDI
  spec (`modulator_moved()`: a new configuration, the strip's amount and hold, the generation);
- chain-scoped MIDI learn of its controllers moves to the new chain;
- an emptied modulation chain stays (the user removes it).

The UI (processor options, Qt): a local modulator's **"Move to modulation chain..."** (the
modulation chains, current first, and "New modulation chain..."), a modulation chain's
modulator's **"Move to chain..."** (the instrument chains); then chain control of its new chain.
`move_destinations(chain_manager, processor)` lists them. Moving a modulator left or right in the
chain manager's move mode goes to the next chain that takes modulators the same way. Modulators
also get "Remove" in their processor options.

### Replacing a modulator

A modulator replaced by another (processor options' "Replace", any modulator: ZM, LV2 modulators,
Lua Sources as modulators; `zyngui/zynthian_modulator_replace.py`, the Qt UI's chain edit) **keeps
its bindings**: they move to the new modulator (the user, 2026-12-20: "when replacing simple
modulators like lfo to random it would be good when the connections are updated and not removed -
and maybe warn when the connections are incompatible").

- **Outputs** (`match_outputs`): by name first (a ZM output's name, a plugin port's symbol, a lane's
  key, case ignored: a MIDI note's gate, velocity, pitch, aftertouch to their namesakes), then the
  rest in their order (the main output to the main output: an LFO's `out` to a note's `gate`, an LV2
  LFO's first CV output to a ZM LFO's `out`, and back). Each binding keeps its depth, mode, curve,
  range and reduction, and its place in the list.
- **The bindings onto its controllers** (a cascade: another LFO on its rate) move to the new
  modulator's controller of the same symbol (an LFO's rate to a Random's rate).
- **The ids:** chain edit adds the new processor before it removes the old one, so the new one has
  its own id; the bindings are remapped (`zm:<new>:out`, `proc:<new>:<port>`). **ZS3s** follow (their
  stored bindings remapped, the dropped ones dropped): a ZS3 recalled later has the new modulator's
  bindings, not the old one's dormant ones.
- **What can't move cleanly** (`plan_replace` → `ReplacePlan`, before the old one goes):
  - no output for a bound output (a note's velocity when the new modulator has one output: several
    → one) or no such controller for a cascade: **dropped**;
  - the new source can't drive the target (`binding_refusal`, checked as if the old modulator's
    bindings were gone, so its own binding isn't a second writer): a Python source (a lane) onto a
    CV input, a rendered source on a controller another Python source still writes (one writer per
    controller), a circle between ZM modulators: **dropped**;
  - the polarity differs: **kept**, with what changes said (a bipolar LFO to a unipolar envelope
    moves one way, 0..+depth instead of ±depth; the other way round both ways).
- **The question** (Qt): a clean replace moves the bindings at once and shows a notice ("LFO 1 →
  Random 1: 2 bindings moved"). Otherwise the YES/NO dialog asks first (chosen over a notice after
  the fact: the user decides before anything is lost), in a few lines that fit 800×480: "Replace
  Random 1 with Envelope 4? / Envelope 4 is unipolar: JC303 Resonance, Envelope 1 attack move one way
  (0..+depth, not ±depth). / Dropped (1 of 3): JC303 Cutoff (no output for 'velocity')." (three
  items per line at most, "+N more"). **YES**
  replaces anyway: the bindings that can move move, the others are dropped, the old modulator goes.
  **NO** (or BACK) cancels: the new modulator is removed again, the old one stays with its bindings
  ("LFO 1 kept"). The confirm dialog has an action for NO for this (`ZynUI.confirm(text, action,
  no_action)`). The Tk UI has no modulator UI (local modulators, Add Modulator): its replace is
  unchanged.
- **Other processors** (synths, effects) are replaced as before (their bindings as targets go with
  them).

## The binding model

Views of the bindings (the matrix, the chain pane, the chain manager's modulation layer) read one
model, UI independent: `zyngui/zynthian_mod_graph.py` (design §2.1, step M3; tests
`tests/unit/test_mod_graph.py`).

- **How a binding is evaluated**, `ModulationManager.binding_path(b)` → `(path, latency, reason)`,
  from the renderer's configuration (the same that decides a ring target's order edge or +P):

  | path | when | latency |
  |---|---|---|
  | `renderer-cv` (`PATH_CV`) | a CV output or a rendered ZM output to a CV input | `exact` |
  | `renderer-ring` (`PATH_RING`) | a CV output or a rendered ZM output to a jalv controller through its automation ring | `exact` with the order edge, `+P` without (no order port, or the jalv feeds one of the renderer's sources: a loop) |
  | `renderer-param` (`PATH_PARAM`) | a rendered ZM output or a CV output to a ZM modulator's controller (a cascade inside the renderer, [zynmod.md](zynmod.md) "M2b") | `exact` |
  | `renderer-mpe` (`PATH_MPE`) | a rendered ZM output or a CV output to a synth's per-voice target (per-note modulation: per voice from the chain's per-voice modulators, the same on every voice from a mono source, [zynmod.md](zynmod.md) "Per-note modulation") | `exact` |
  | `tick` (`PATH_TICK`) | a Python source (lanes; ZM modulators without the renderer), or a rendered ZM output to a controller the renderer can't write (the monitor's value) | `tick` (about 10-25 ms) |
  | `routed` (`PATH_ROUTED`) | reserved: a direct JACK connection (patch chains, design §3) | |

  latency `""`: the binding can't run on its path (refused); `reason` says why (a feedback loop,
  no renderer, a target its source can't drive, a second writer on a controller). For `+P` the
  reason says why there is no edge. A held binding or one whose source is away gets the path it
  would take.
- **The change signal:** `manager.generation` counts the changes of the bindings' structure
  (bindings, sources, a modulation chain's hold, the renderer's paths: a loop or an edge coming or
  going on a resync); `add_listener(fn)` / `remove_listener(fn)`: `fn(manager)` after each, with
  the manager's lock held, from any thread (only flag or queue there). Depths, the amount and the
  sources' values aren't changes: views poll them (≤ 50 Hz). The Qt views compare the generation
  at their tick and rebuild only when it moved.
- **The graph:** `build_mod_graph(manager, chain_manager)` → `ModGraph`:
  - `sources` (`SourceNode`: id, name, label, kind, bipolar, present, proc_id, proc_name,
    chain_id, chain_name, group), in this order: the modulation chains' (`modulation`), the source
    processors of other chains (`instrument`: lanes, CV outputs), then `external` ones (no
    processor, or one that is gone); by chain, processor, output. CV outputs only while the
    renderer runs (as the pickers). A binding's source that isn't registered is a node too
    (`present` False, under the processor its id names);
  - `targets` (`TargetNode`: key (proc id, symbol), name, label, cv, zctrl (None: away), proc,
    chain), the bound controllers and CV inputs by chain, processor, controller order;
  - `edges` (`Edge`), one per binding in the manager's order: source, target, binding, depth,
    effective (depth × its modulation chain's amount; None while held), mode, curve, lo, hi, path,
    latency and `state`: `active`, `dormant` (its source or target away), `held` (its modulation
    chain holds: "<chain> holds"), `refused` (the reason from `binding_path`);
  - `edges_of_source(id)`, `edges_of_target(key)`, `edges_of_processor(proc_id)`,
    `edges_of_chain(chain_id)` (an end in the chain), `source(id)`, `target(key)`, `chains`
    (chain id → (title, is modulation)), `generation` (the manager's when built).
- **On top of it:** `matrix_rows(graph, by, chain_id)` (the matrix's rows), `pane_entries(graph,
  proc_id, limit=3)` (a processor's modulations for the chain pane), `modulator_counts(graph,
  proc_id)`, `modulator_page(manager, chain_manager, source_id)` → (chain id, processor, page): the
  page that shows a source's modulator (`lanes` for a Lua Source's lanes, its slot's "Lanes" page;
  else `controls`, its controller pages: a ZM modulator's, a plugin's). `source_key(source)` (its
  processor's id, or `"src:<id>"` without one) and `matrix_rows(..., pair=(source key, target
  proc id))`: the bindings of one source processor → target processor pair (`pair_title`: "LFO 1 →
  JC303"), the modulation layer's bundles.

## The modulation matrix

The screen "Modulation" (`zynqt/screens/modulation_matrix.py`, `zynqt/qml/ModulationMatrixScreen.qml`;
design §2.2; tests `tests/unit/test_qt_modulation_matrix.py`), the main editor of the bindings:

```
 [By target] [By source]  [Chain: All chains ▾]
 ▌Bass                                                                   [+]
    JC303                                                                [+]
      Cutoff        [+] ◀ LFO 1            ─────┼──█▌──  +0.45  mod  lin  (tick)
      Accent        [+] ◀ AMS LFO: Sine    ─────┼█▌───   +0.25  mod  lin  (exact)
    AMS VCF                                                              [+]
      Frequency Mod [+] ◀ AMS LFO: Sine    ──▌──┼─────   +0.60  mod  lin  (exact)
```

- **Rows:** by target, the bound controllers and CV inputs grouped by chain and processor, a row
  per binding (its source; several sources on one controller: a row each, the controller's name on
  the first); by source, the sources grouped by chain and processor (modulation chains first), a
  row per binding (its target), unbound sources as rows with "+". The **chain filter** keeps the
  bindings with an end in the chain (a target in it, or a source of it): "Modulated by" for an
  instrument chain.
- **A binding row:** the other end, the depth bar (from the middle) with the live value's marker
  (the source's value × depth), the depth, the mode (`mod` / `set`), the curve, the latency badge
  (`exact`, `+P`, `tick`, `—` refused). Refused, dormant and held ones are greyed out with their
  state and reason instead of the bar.
- **Touch:** a tap on a binding opens its controller's detail view (chain control's
  ModulationDetail on the target's chain, the binding selected); Close or BACK returns to the
  matrix. A long press removes it (confirmed). "+" on a target: the source picker (`list_sources`
  with the target, grouped as the detail view's; "New LFO"); on a processor: its controllers
  (`target_choices`), then the source picker; on a chain (by target): its processors first; on a
  source: the target picker (`target_choices` with the source, by chain and processor); on a
  modulation chain (by source): "Add modulator". A tap on a header is its "+". The wheel: depth.
- **Encoders and keys** (kits, the V5 keypad): the select knob / ↑ ↓ the row, knob 2 the selected
  binding's depth (0.01 a detent), ← → the depth (0.05), SELECT a tap, bold SELECT a long press,
  knob 1 the grouping, knob 0 the chain filter; OPT: by target / by source, the chain, remove the
  selected binding.
- **Opened from** the main menu ("Modulation", the cell of Tk's Capture Workflow, which the Qt UI
  doesn't have), the chain options ("Modulated by..." of an instrument chain, "Modulation..." of a
  modulation chain: filtered to the chain), the chain pane (a processor's collapsed
  modulations) and the chain manager's modulation layer (a tap on an edge: filtered to its pair,
  "Pair: LFO 1 → JC303"; the chain filter's choices clear it, as its bindings going away).
  `ui.show_modulation_matrix(chain_id=None, by=None, pair=None)`.
- **Updates:** the rows are rebuilt only when the manager's generation moved (polled at 20 Hz while
  shown); the depths and live values are lists of their own, polled at the same rate, so the rows'
  delegates stay.

## The modulation layer

The chain manager's second layer (design §2.3, step M4; view only, editing in it is M5): the
bindings drawn as edges over the chains' nodes. The model is UI independent,
`zyngui/zynthian_mod_layer.py` (tests `tests/unit/test_mod_layer.py`); the Qt screen
(`zynqt/screens/chain_manager.py`, `ChainManagerScreen.qml`; tests
`tests/unit/test_qt_chain_manager_modulation.py`) only draws what it returns.

```
 Bass        Lead        Keys   ...                   Modulation
 [JC303 ]◀┄┄┄[JC303 ]◀┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄(2)┄┄┄┄┄┄┄┄[LFO 1   ]
     ▲◀┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄[Random 1]
 [AMS VCF]◀━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━[AMS LFO ]
                                              [Chains|Modulation]
```

- **The toggle:** Chains | Modulation at the bottom right (room for Audio and MIDI layers, design
  §3), or knob 1; the grid scrolls its last row above it; hidden while moving a chain or
  processor. The layer stays until switched back (not saved).
- **Bundles** (`bundle_edges(graph)`): one edge per source processor → target processor; a
  badge with the controller count when there are several. A source without a processor (an
  external one) is its own end.
- **Style:**

  | | from |
  |---|---|
  | thickness | the largest \|depth\| of the bundle (`modEdgeWidthMin`..`Max`) |
  | colour | a modulation chain's (or an external) source: `modEdge`; an instrument chain's source processor (a Lua Source, a plugin's CV output): its node colour, lightened (`modEdgeLighter`) |
  | dash | the bundle's worst latency: solid `exact`, dashed `+P` (`modEdgeDash`), dotted `tick` (`modEdgeDot`) and refused |
  | state | refused if any edge is (red, `modEdgeRefused`: a problem shows), else active if any is, else held or dormant (grey, `modEdgeInactive`) |

  The nodes without an edge are dimmed (`modNodeDimOpacity`); the edges are drawn above the
  nodes (they cross other chains' columns, which are only `hSpacing` apart).
- **Geometry** (`layout(bundles, nodes, metrics, viewport)`): a cubic from the side of the source
  node that faces the target to the target's facing side (within one column both on the right, a
  loop); several ends on one side spread as ports, ordered by the other end's height; an arrow into
  the target, the badge at the curve's middle. A target without a node of its own: the chain's
  mixer → its Audio Output node, anything else → the chain's header.
- **Ends out of view:** an end whose node's centre is outside the visible part becomes a **stub**
  at the visible edge, where the line towards it leaves the view: a dot, and a label with the
  other end's name and chain ("→ JC303 (Bass)", "LFO 1 (Modulation) →"; `modStub*`); edges to or
  from one node out of view share its stub (one label); stubs on one side keep a label's height
  apart. An external source: a stub left of its target. Both ends out of view: not drawn.
- **Live:** the curve's opacity follows its strongest active edge's source value (bipolar −1..1
  as 0..1; `modEdgeOpacityMin`..1), polled at 20 Hz while the layer is shown, rounded so small
  moves don't redraw; no relayout. The geometry is rebuilt only when the manager's `generation`
  moves, the chains change (added, moved, removed: the screen's rebuild) or the view scrolls or
  resizes (QML sends the viewport at most every 60 ms while scrolling).
- **Interaction (view only):** a tap on an edge (its curve, badge or stub) opens the matrix
  filtered to its pair; a tap on a node that is an end of an edge is as in the chains layer (its
  page); over a dimmed node an edge within reach wins, else the node. Long press on a node: move
  it, as in the chains layer. Selecting a node (touch, arrows, knobs 2/3 as today) highlights its
  edges (`modEdgeHighlightWidth`) and fades the others (`modEdgeOtherOpacity`).
- **Not yet (M5):** drag from a source to a target to bind, the keypad's source-then-target
  selection (`LearnModulation`), per-voice edges.

## The chain pane

Chain control's side column in the daw layout (`ChainSidePane.qml`, `ChainControl.chainPaneNodes`;
tests `tests/unit/test_qt_chain_pane_modulation.py`):

- **A modulation chain:** Chain Options, its modulators (with "→ N targets": how many bindings
  their outputs have) and the strip ("Modulation Strip"), in the modulation colour
  (`nodeModulation`). The keypad layout's side chain (Tk's, `chainNodes`) lists them too.
- **An instrument chain's local modulators:** after its nodes (after Audio Output), the same way
  (with "→ N targets"), separate from the processors' modulation items.
- **Other chains:** under each processor its modulations, one item per binding ("LFO 1 → Cutoff",
  "AMS LFO: Sine → Frequency Mod"): indented, smaller (two lines at most), in `nodeModulation`
  (tk: the block; Slate: the strip at the left, no caps); held, dormant or refused ones greyed
  like a bypassed node. More than three under a processor collapse to one item, "N modulations".
- **Touch:** a tap on a modulation opens its modulator's page: the source processor in its chain
  (a ZM modulator's controller page, a plugin's pages; a Lua Source's "Lanes" page in the Grid
  layout); a tap on a collapsed item the matrix filtered to the chain; a long press the binding's
  detail view. The nodes keep their taps (`paneNodeTapped`, `paneNodeLongPressed` map the items to
  `nodeTapped` / `nodeLongPressed`).
- The items follow the manager's generation (chain control's 50 ms tick) and the chain's changes.

## ZM modulators

The **ZM engine** (`zyngine/zynthian_engine_zynmod_modulators.py`, design §1.2 and "M2
decisions"): built-in modulators, one processor each, **in modulation chains and instrument
chains** (local modulators; `add_processor` refuses them in Main, mixbuses and without a chain). Engine keys `ZM/LFO`, `ZM/Random`, `ZM/CC`, `ZM/Note`, `ZM/Envelope`, `ZM/Slew`, `ZM/Lanes`
(type `"Modulator"`, built in: `zynthian_lv2.zm_engine_entries()`, never saved to the engine
config), one engine instance per kind for all its processors (`zyngines["ZM/LFO"]`). Processors
are named by kind and number ("LFO 1", "LFO 2"; the lowest free number).

**Source names** (display only: the ids `proc:<id>:<symbol>`, `zm:<id>:<output>` stay, snapshots
and ZS3s store them): a source with a short name of its own (a plugin's CV output "Sine", a Lua
Sources lane) is named `<processor label>: <short name>` by the manager
(`ModulationManager._name_sources`, again on every change of the sources and in
`refresh_source_names()`, which the pickers and the graph call). The label
(`zynthian_modulation.processor_labels`) is the processor's name, or its engine's subtitle where
that says what it does (a Lua Sources processor's preset); processors of one label after the
first (by id) get a number: two AMS LFOs' outputs are "AMS LFO: Sine" and "AMS LFO 2: Sine", two
Basic LFO presets' lanes "Basic LFO: LFO" and "Basic LFO 2: LFO". The graph's nodes (matrix,
side pane, modulation layer) use the same labels. A ZM modulator's outputs keep their engine's
names ("LFO 1", "Note 1: gate"), unique already. A picker under one processor ("Add Modulator"'s
output choice, a slot's Lanes page) shows the short name.

| Kind | Controllers | Outputs (sources) |
|---|---|---|
| LFO | shape (sine, triangle, saw, ramp, square, random), rate (0.01-20 Hz, log), tempo sync, division (8 bars ... 1/32, dotted, triplets), polarity (bipolar -1..1 / unipolar 0..1), phase (0-359°), retrigger | `out` |
| Random (S&H) | rate, smoothing (0..1 of a cycle: smoothstep from the last value), tempo sync, division, polarity, seed (0-65535), retrigger | `out` |
| MIDI CC | CC (0-119), channel (any, 1-16), device (any, chain, the inputs present), smoothing (a list: 0 off, 1 ms ... 30 s) | `out` (0..1) |
| MIDI note | pitch low, pitch high (the range the pitch output spans), key centre, key span (semitones), age time (a list: 0, 1 ms ... 30 s), random polarity, seed | `gate`, `velocity`, `pitch`, `aftertouch`, `release_vel` (0..1), `keytrack` (−1..1), `age` (0..1), `random` (unipolar by default), `bend` (−1..1), `timbre` (0..1), `pressure` (0..1): the incoming expression |
| Envelope (AHDSR) | attack, hold, decay, release (a list: 0, 1 ms ... 30 s), sustain (0..1), attack / decay / release curve (−1..1: 0 linear, + fast start, − slow start), mode (AHDSR, AD one-shot, AR), retrigger (from current, reset, legato), velocity (0..1: its part of the peak), polarity (unipolar by default), key tracking (−1..1 of an octave's halving), key centre | `out` (0..1) |
| Slew (lag) | input (−1..1: a binding target, any source drives it), rise, fall (a list: 0, 1 ms ... 30 s), mode (linear, exponential), polarity (bipolar by default; unipolar clamps to 0..1) | `out` |
| Clip lanes | channel ("chain": the chain's MIDI channel, or 1-16) | `lane1` .. `lane4`: the step sequencer's per-note curves (rest values without a curve; a bipolar lane −1..1) |

- **Sources:** `zm:<proc id>:<output>`, `kind` `zm_lfo`, `zm_random`, `zm_cc`, `zm_note`,
  `zm_envelope`, `zm_slew`, owned by the processor (so the strip's amount and hold apply), named
  after it ("LFO 1", "MIDI Note 1: gate", "MIDI Note 1: key tracking": the note's new outputs by
  their display names, `zm.NOTE_OUTPUT_LABELS`); their polarity follows the polarity controller. Registered when the processor is added,
  unregistered with their bindings when it is removed. No presets: snapshots and ZS3s keep the
  controllers (a MIDI CC's device uid in the processor state's `"engine_state"`, see
  `zynthian_processor.get_state()`; its device list shows the inputs present and "(away)" for a
  stored one that isn't).
- **Values (M2b):** while the native renderer runs, **it computes them** per sample
  ([zynmod.md](zynmod.md) "M2b"): MIDI at its frames from the modulation chain's zmop (notes) or
  the CC's devices, synced ones from the JACK transport. Their outputs drive CV inputs (a note's
  gate into an envelope's gate) and jalv rings exactly, other ZM modulators' controllers as a
  cascade in the same callback, and other controllers through the tick with the renderer's
  monitor value (`source.rendered`). Without the renderer Python computes them (M2): LFO and Random
  `computed` (the tick reads them for its time, ahead for timed engines), MIDI CC and note the
  latest values from the MIDI thread; then useful rates stay about 10 Hz and CV inputs aren't
  offered. The pickers offer what `binding_refusal()` allows.
- **Modulatable controllers:** every controller but the CC's device takes modulation (an LFO's
  rate by another LFO); the engine puts the effective value into the model and the renderer's
  parameter. Rendered, a ZM or CV source on a ZM controller is a cascade inside the renderer;
  circles between modulators (and a modulator onto itself) are refused.
- **Tempo sync:** zynseq's tempo × its tempo factor, a bar = its beats per bar; a tempo change
  continues from the current position (no jump). Rendered (M2b) the position is the JACK
  transport's (zynseq's BBT): aligned to the bar at a start, all synced modulators in phase,
  running on at the tempo while stopped. Python's (the fallback) isn't aligned.
- **The hash:** random values (the LFO's random shape, Random) are `hash_unit(seed, cycle)`, from
  splitmix64 (`splitmix64(splitmix64(seed) ^ cycle) >> 11` × 2⁻⁵³), as zynmod's C will compute it:
  the same seed recalls the same sequence, read now or ahead. A new Random gets a random seed; the
  LFO's random shape uses seed 0 (its sequence then depends only on its timing).
- **MIDI:** the CC modulator matches its CC, channel and device (any thread, the device uid asked
  only when needed). Note-driven ones (MIDI note; LFO and Random with retrigger) take the notes,
  pressure and all-notes-off (CC 120/123) of the **chain's MIDI channel** (0xffff: all; no channel:
  none) from any input the UI's MIDI path sees.
- **MIDI CC inputs and clip CCs** (zynthian-stuff `research/2026-12-20-per-note-modulation-and-clip-lanes-design.md`
  §1: a clip's CC automation from zynseq reaches a CC modulator frame-exactly):
  - **device list:** "any", "chain", then the inputs present by name: the user's name for the port,
    zynthian's internal sources by what they are (**"Step sequencer"** for `zynseq:output`, **"SMF
    player"** for `zynsmf:midi_out`), else the port's friendly alias; a stored device that isn't
    present shows "(away)";
  - **"chain":** the CC from the modulator's own chain's MIDI: the input devices routed to the
    chain (the chain's MIDI input routing, `zmop_get_route_from`) on the chain's channel (a local
    modulator's instrument chain, a modulation chain's channel; "all channels": any). A clip playing
    on that chain drives it without picking a device, and nothing from other channels does. Not the
    zmop's output: a synth chain's zmop drops CCs (`FLAG_ZMOP_DROPCC`, also zynseq's; they reach the
    synth's learned controllers through the UI path). Stored as the device `":chain"`
    (`zm.CC_DEVICE_CHAIN`, engine_state); the renderer's MIDI spec is `("chain_cc", (chain id,
    channel))`, none while the chain has no zmop or channel; while the CC's own channel is "any" the
    renderer's channel parameter is the chain's (`_zm_param_value`), so a chain's channel change
    follows at the next poll. Python's fallback takes the CCs of the chain's channel from any input
    (without the routing).
  - **"any":** every input device, zynseq and the SMF player included **from the first autoconnect
    run** (`add_internal_midi_devices()` puts them into `devices_in` before the renderer's MIDI
    routes are resolved; CV/Gate's stand-in has no JACK port and isn't routed);
  - **smoothing** (`smooth_time`, seconds, 0 off): each new CC is approached exponentially with that
    time constant, `x + (y0 − x)·e^(−(t − t0)/τ)` from the value at the CC's frame (no jump on a new
    CC mid-glide): softens the 7-bit staircase of a slow clip ramp (zynseq sends a CC only when the
    7-bit value changes). Closed form, so Python's fallback reads it for any time and the renderer
    computes the same per sample (`ZYNMOD_ZP_SMOOTH_TIME`, parity tested). A time of about 10-30 ms
    hides the steps of a ramp over a second or more; longer times lag behind fast moves.
  - **Measured** (zynthian-stuff `results/2026-12-20-note-slew`, Arch VM, PipeWire 48 kHz, 1024
    frames): a zynseq clip ramping CC 74 on chain "Synth" (AMS VCO2, channel 1) drives two local ZM
    CCs with the input "chain" (the devices routed to the chain: zynseq, the SMF player, the ALSA
    bridge, BLE). Unsmoothed, onto a CV input: all 761 value changes on `zynmod:cv_out_0` at the frame
    of a clip CC, none elsewhere (767 CCs; the other 6 repeated a value), the value cc/127. With 20 ms
    smoothing: a new value at every frame, equal to the closed form from each CC's frame (largest
    difference 3e-8, float32).
- **Retrigger:** a voice that starts (a note on with the gate closed) restarts the LFO at its
  phase; legato notes don't. Random takes its next value at once (the sequence goes on).
- **MIDI note's per-note outputs** (the native set, design §2.5; [zynmod.md](zynmod.md) "Note outputs
  and Slew"), mono through the mono allocator, per voice with per-note modulation:
  - **key tracking** `keytrack`: `(note − key centre) / key span`, bipolar, clamped to −1..1 (centre
    C4 and a span of 60 semitones by default: C-1 → −1, C9 → +1). Not the `pitch` output, which is
    unipolar over pitch low..high;
  - **release velocity** `release_vel`: the note off's velocity /127 (a note on with velocity 0:
    64), held until the next release; none before the first release. With the sustain pedal (per
    voice) the key's release counts; a steal isn't a release;
  - **note age** `age`: the time since the note on / age time, capped at 1 (age time 0: 1 at once):
    a ramp per note, a slow "bloom" without an envelope;
  - **per-note random** `random`: a new value at each note on, `hash_unit(voice_seed(seed, voice),
    the voice's note count)`: a stored seed recalls the same sequence; unipolar (default) or
    bipolar ("random polarity").
  - Every note on is a new note for age and random, a legato one too (per note, not per gate: the
    Envelope's legato mode is the per-gate tool).
- **MIDI note: the incoming expression** (2026-12-21; [zynmod.md](zynmod.md) "MIDI note: the incoming
  expression"): **`bend`** ("pitch bend", bipolar: ±1 = ± the bend range), **`timbre`** ("timbre
  (CC74)", 0..1, rest 64/127) and **`pressure`** (channel pressure, 0..1; poly pressure stays
  `aftertouch`'s), the incoming MIDI as played:
  - **mono** (per-note modulation off): the chain's MIDI, channel-wide (CC 121 resets them; CC74 only
    where the chain's zmop passes it: MPE chains route CC74);
  - **per voice** (per-note modulation on): each voice its note's channel's, taken at its note on and
    followed while it sounds; with **MPE controller input** its member channel's with the master
    channel's **added** (bend: the master's semitones over the member range; pressure summed; timbre
    the master's deviation from 64); a released voice keeps its values (its tail);
  - always a value (rest before any MIDI: 0, 64/127, 0).
  - **For targets outside the synth only:** a per-voice source onto a mono target reads the voices by
    the binding's reduction; a new binding's default is **last** for bend, **max** for pressure,
    **mean** for timbre (released notes drop out; no note: 0, timbre its rest 64/127). Binding them
    onto the **same chain's MPE targets** (MPE pitch / pressure / timbre of its own synth) is refused:
    the expander passes the incoming expression to the synth already, and how the synth uses it is the
    synth's routing (the user's decision 2026-12-21: not duplicated in zynthian). A stored binding of
    that kind is left out of the renderer with the same reason. The other outputs (key tracking,
    velocity, ...) and a modulation chain's MIDI note still drive the MPE targets.
- **Slew** (lag, category Utility; [zynmod.md](zynmod.md) "Note outputs and Slew"): its **input** is
  a controller (−1..1, base 0) that any source drives through a binding: rendered, a cascade inside
  the renderer (`renderer-param`, exact, the same frame), else the tick. The output moves to the
  input at the **rise** time going up and the **fall** time going down: **linear** (a change of 1
  takes the time: −1..1 takes twice) or **exponential** (the time constant: 63 % there after it); 0
  is at once. A new input continues from the current value (no jump). A source maps 1:1 onto the
  input with **depth 0.5** (the −1..1 range from base 0, as a CV input), unipolar or bipolar.
  - It smooths any source: a Random's steps, a clip CC's 7-bit staircase, a key tracking's jumps
    (per-voice glide, a portamento for modulation), an encoder.
  - **Per voice** when its input is per voice: in a chain whose per-note modulation runs, a
    Slew bound from one of the chain's per-voice modulators (a note's key tracking, an LFO, another
    per-voice Slew) runs per voice, each voice's input the binding with that voice's values;
    otherwise it is mono (one input). A voice not sounding keeps its state and catches up from it
    when it sounds again.
  - Replace keeps its bindings as any modulator's (`out` to the main output: an LFO replaced by a
    Slew keeps its targets; the bindings onto its controllers by symbol).
- **Clip lanes** (category Sequencer; [zynmod.md](zynmod.md) "Clip lanes"): the pattern's note lanes (the pattern
  editor's Lanes mode) of the chain's notes as sources `lane1`..`lane4`, evaluated by the transport's beats from
  each note's start: **per voice** with per-note modulation (each voice its own note's curves: lane 2 → MPE CC1,
  lane 3 → MPE pitch...), the newest note's otherwise (mono targets read the voices by the binding's reduction).
  The pattern's lane definitions decide the polarity (bipolar: −1..1) and the **rest** value (no curve on the
  lane, a note from a keyboard). zynseq sends a record per note-on and zynmod pairs it with the note at its
  frame; a MIDI tool that changes notes (arpeggiator, chord) breaks the pairing: the per-note page shows the
  misses. Rendered only (Python's fallback: the rest values). Lane 1 can also go out as poly pressure (the
  pattern's option, B3): use one or the other for the same pressure.
- **Envelope** ([zynmod.md](zynmod.md) "The ZM Envelope"): gated by the chain's notes (local
  modulator, a modulation chain's MIDI) with last-note priority, per voice with per-note modulation. Its
  page "Envelope" draws the envelope (the controllers' `envelope` phases: the widget of LV2
  envelopes, `EnvelopeView`; a time list by its position, so milliseconds and seconds share the
  width); dragging a phase changes it. Category "Envelope" in Add Modulator and ADD → Modulation.
  Without the renderer Python computes it (`computed`: for any time, until the next note).

### Voice-capable (design §4.3)

The maths live in `zyngine/zynmod_modulators.py`, plain Python without zynthian imports: the
module zynmod's native rendering (M2b, [zynmod.md](zynmod.md) "M2b") mirrors.

- **Parameters shared, state per voice:** `Modulator.voices` holds one state per voice instance
  (`VoicePosition`: an LFO's or Random's anchored position, so a new rate or tempo goes on without
  a jump; `NoteVoice`: gate, note, velocity, pressure). `value(output, t, voice)`; M2 reads
  voice 0. Random voices get their own seeds (`voice_seed(seed, voice)`; voice 0 has the seed).
- **The voice allocator:** `VoiceAllocator` (`note_on(note, vel)`, `note_off(note)`, `all_off()`
  → `VoiceEvent`s: "on" (voice, note, velocity, legato) or "off" (voice); `voice_count`,
  `priority`, `voice_of(note)`). M2 has `MonoAllocator`: one voice, last-note priority, legato
  (a note while another is held keeps the gate open; releasing the sounding note returns to the
  newest one still held; the last release closes the gate). A polyphonic allocator (an MPE
  channel per voice, design §4.2) replaces it later without touching the models.
- **Binding storage unchanged:** polyphony is a property of the source's chain and its delivery,
  not of the binding (a binding from a poly source to a mono target only adds its reduction,
  `"reduce"`).
- **Poly (the MPE expander):** `PolyAllocator` (N voices, an MPE member channel each; oldest free
  voice, else the oldest note stolen; sustain; legato option) and `ExpanderInput` (the expander's
  voice events) mirror the native ones for the parity tests; poly modulators run natively only
  ([zynmod.md](zynmod.md) "Per-note modulation").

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
  - The values take effect `timed_lead()` after the tick: `TIMED_LEAD` (15 ms), or one JACK period plus
    a tick (10 ms) when longer (20.7 ms at 512 frames, 31.3 ms at 1024): an engine reads its ring at a
    cycle's start, so a record must be there before the cycle holding its time starts. LFOs (`source.computed`) are
    computed for that time: no added latency. Timed sources (`source.timed`, `value_at()`: Anton's
    lanes, `SampledSource`, "Timed sources") are read at now − `SAMPLE_DELAY` (20 ms) as for other
    engines, and play `SAMPLE_DELAY` + the lead (35 ms up to 256 frames) after their samples' time, without
    jitter: the segments follow the lane's curve, its samples interpolated at the ticks.
  - Each tick sends a target whose value changed a `RAMP` from where its last segment ended (or
    held) to the new value at tick + lead: a continuous piecewise-linear curve with 10 ms corners.
    Unchanged targets get nothing. Integers, toggles and discrete controllers get `SET`s.
  - Targets with an untimed source (MIDI CC, pushed values) go as `SET`s as soon as possible
    (ring 2).
  - Unbinding: `SET` of the base after the last segment, then `RELEASE`.
  - A base change of an automated controller isn't sent as a `set` (it would reach the plugin
    for a block, until the queued segments overwrite it): the next segment carries it, and jalv
    gets it as **`base N V`** (`send_automation_base()`): jalv keeps it as the port's base, which
    `save preset` / `save state` store instead of the automated value, and leaves the plugin's
    value alone (a control it doesn't drive, e.g. records not applied yet, it sets). So a preset
    saved while modulated holds the controller's value, as zynthian's own state does. Nothing is
    sent when a binding starts: jalv takes the base from the port at its first record (the port
    holds the controller's value), and the unbinding's `SET` of the base ends it. Properties: jalv
    ignores `base` while it drives them (the plugin's own state stores them, with the automated
    value). jalv's `base` command: zynthian's jalv fork, ZYNTHIAN.md "The protocol"; an older jalv
    answers `error: invalid command` (and its preset holds the base from before the binding).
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
  "bindings": [{"source": "zm:12:out", "target": [1, "cutoff"], "depth": 0.3},
               {"source": "zm:13:out", "target": [3, "panning"], "depth": 0.5, "mode": "set", "curve": "exp", "range": [0.2, 0.8]}]
}
```

- Saved always, also empty, so recalling a ZS3 saved without bindings removes them.
- Bases are the controllers' saved values, as before. CV inputs (renderer targets) aren't
  controllers of their processor: their bases are in `"cv_bases"` (`{"<proc id>:<port symbol>":
  value}`, only when there are any), and their bindings' targets are `[proc id, "cv:<symbol>"]`
  ([zynmod.md](zynmod.md) "Phase 1"). Per-voice targets of an MPE expander's synth likewise:
  `[proc id, "mpe:pitch"]` (also `pressure`, `timbre`, `cc1`..`cc3`), their bases in `"mpe_bases"`
  (`{"<proc id>:<name>": value}`). A binding from a poly source to a mono target stores its reduction
  when not the default: `"reduce": "max"` or `"sum"`.
- **No sources** (since M2): their owners bring them back (a ZM modulator is a processor of its
  modulation chain, with its controllers in the ZS3's processor states; plugin CV outputs come
  from the port cache). Older snapshots' `"sources"` key (the former built-in LFOs and MIDI CCs,
  also the port sources) is ignored, and their bindings to `lfo`/`midi_cc` sources are dropped
  quietly (one log line per load; `legacy_source_ids()`), with no migration (design "Decisions" 2).
- The plan said "in the chain state". MIDI learn actually lives at ZS3 level (`midi_capture`),
  and bindings may target chainless processors, so they are stored at ZS3 level. Recall still
  respects the chain and processor restore flags.
- **ZS3 recall:**
  - replaces the bindings of the processors that are restored (restored chains' processors and
    chainless ones; not those with `"restore": false`) by the ZS3's;
  - a ZS3 without the key (older zynthian) leaves the bindings as they are.
- **Snapshot load:** resets all bindings, then recalls `zs3-0`.
- **Merge:** the bindings' processor ids follow the merge's new ids; sources named
  `proc:<id>:...` and `zm:<id>:...` too; bindings of processors not in the snapshot are dropped.
- **Export chain:** keeps the chain's bindings: a target in the chain and a source of it (its local
  modulators, its Lua Sources' lanes) or of no processor; sources of other chains' processors
  would name nothing (or another processor) where the chain is loaded.
- `purge_zs3()` drops bindings of removed processors from the stored ZS3s.
- **Stock zynthian** ignores the key: checked with upstream tomita's Tk UI in the compare VM (the
  snapshot loads with the bases, ZS3s recall), and in `tests/integration/test_modulation_state.py`.

## API for UIs

`state_manager.modulation` (`zyngine/zynthian_modulation.py`, `ModulationManager`):

| Method | Use |
|---|---|
| `get_sources()` | info dicts (id, name, kind, bipolar, parameters) for a source list |
| `add_modulator(kind, chain_id=None, params=None)`, `midi_cc_source(cc, chan, device)` | a new ZM modulator in chain_id (a modulation chain or an instrument chain: a local modulator), else in the current modulation chain (`chain_manager.add_zm_modulator()`: the active modulation chain, the one active last, the first, else a new one); a MIDI CC modulator's source id (an existing one's for the same CC, channel and device) |
| `get_source(id)`, `register_source(source)`, `unregister_source(id, remove_bindings)` | sources: an engine's lanes, a ZM processor's outputs |
| `add_midi_listener(key, fn)`, `remove_midi_listener(key)`, `midi_event(...)` | MIDI to sources (the ZM modulators) |
| `add_binding(...)`, `remove_binding(b)`, `remove_bindings(target, source_id)`, `get_bindings(target=None, chain_id=None)` | bindings |
| `is_modulated(zctrl)`, `get_effective_value(zctrl)`, `get_info(zctrl)` | a UI indicator: base, effective value, bindings |
| `zctrl.supports_modulation()` | offer modulation only where it works |
| `set_binding_depth(b, depth)` | a binding's depth (the renderer's fast path for its bindings) |
| `binding_refusal(source, zctrl)`, `last_refusal` | why a source can't be bound to a target ("" if it can) |
| `renderer_running()`, `refresh_port_sources()`, `cv_target(proc_id, symbol)`, `cv_targets_of(processor)`, `poll_renderer()`, `renderer_stats()`, `renderer_owns(zctrl)`, `renderer_area_info(proc_id)` | the native renderer: CV sources, CV inputs, jalv controllers through the ring ([zynmod.md](zynmod.md)) |
| `source_strip(source)`, `source_scale(source)`, `effective_depth(b)`, `is_held(b)`, `strip_changed(mm)`, `chain_activity(chain)` | modulation chains: a source's strip (None for a local modulator's: amount 1, never held), its amount (None: held), a binding's effective depth, a strip changed, a chain's activity |
| `modulator_moved(processor)` | a modulator moved to another chain (`chain_manager.move_modulator`): the renderer again, the generation |
| `binding_path(b)`, `generation`, `add_listener(fn)`, `remove_listener(fn)` | the binding model: a binding's path, latency and reason; the change signal ("The binding model") |
| `poly_supported()`, `poly_configs()`, `poly_changed()`, `expander_of(chain_id)`, `expander_info(chain_id)`, `poly_refusal(chain_id)`, `per_note_status(chain)`, `processor_voices(proc)`, `is_poly_source(source)`, `mpe_target(proc_id, name)`, `mpe_targets_of(processor)`, `set_binding_reduce(b, reduce)`, `get_renderer_expander_routes()`; `chain_manager.set_chain_per_note(chain_id, on, voices, legato, mpe_input)`, `chain_manager.mpe_input_mode(chain)` ([Screens that send MPE](#screens-that-send-mpe)), `chain_manager.mpe_input_routing(chain)`, `route_mpe_input(chain, how)`, `mpe_input_fixes(chain)`, `apply_mpe_input_fix(chain, fix)` ([MPE input here](#mpe-input-here)) | Per-note modulation: the chains' expanders, per-voice targets, reductions ([zynmod.md](zynmod.md) "Per-note modulation") |
| `stats` | ticks, sends, deferred sends, tick time |

The Qt UI's learn UX is below ("UX"); scripts can drive the manager through `tools/zyninject.sh`.

## UX (M5, Qt UI)

Plan: electra-one `docs/zynthian-page-model.md` §5 "Learn UX", §7 M5. As built (details, the
exact three-touch path and screenshots' context: docs/qt-grid-layout.md "Modulation"):

- **Indicator** on every chain control layout's cells: a strip at the bottom with the effective
  value's marker while a controller is modulated (polled at 50 ms).
- **Detail view** of one controller (long press in the Grid layout, the controller options'
  "Modulation..." anywhere): its bindings with depth (bipolar fader), mode (modulate / set) and
  remove; the sources to add, the chain's lanes first, then the modulation chains' sources (ZM
  modulators, CV outputs; a group per chain), other chains' lanes, "Add Modulator" (below),
  "Learn source..."; a ZM LFO's or Random's binding
  offers its rate (and the LFO's shape); its MIDI learn; why not, for controllers that can't be
  modulated (`zctrl.supports_modulation()`). Keys: SELECT "Add Modulator", ↑ ↓ the binding, ← →
  its depth (0.05); encoders 0 the base, 1 the depth, 2 the binding; BACK closes.
- **"Add Modulator"** (the detail view, Qt): a new modulator bound to the controller.
  1. Where it goes (`modulator_destinations`, the one place of this rule; "Local modulators"):
     the controller's own chain ("In this chain") first and default, alone (no question) without
     modulation chains; else a choice: it, the modulation chains with the current one first
     (chains of the same title with their modulators: "Modulation (LFO 1, AMS LFO)"), then "New
     modulation chain...".
  2. The modulator picker: ADD → Modulation's engine list (its categories: LFO, Random, MIDI,
     Envelope, Sequencer, Utility, Lua Sources; the ZM built-ins and the LV2 modulators; the
     "Disabled (N)" entries), as chain options' "Add modulator" (`ui.modify_chain` with an
     `on_done` callback instead of showing the new processor).
  3. Back to chain control of the controller's chain (the processor shown before) and its detail
     view; the modulator's output (`modulator_outputs`: a ZM modulator's in their order, a
     plugin's CV outputs in port order while the renderer runs) bound at +0.50, modulate, and
     selected. Several
     outputs the controller can take (ZM Note: gate, velocity, pitch, aftertouch; a plugin's CV
     outputs): a choice, the first selected; BACK leaves the modulator unbound.
  4. Refused (`binding_refusal`: a Python source onto a CV input, one writer per controller,
     loops; no output the controller can take): "Can't bind <name>" with the reason, "Keep
     <name>" (selected: it stays, to bind elsewhere: its lanes, the modulation matrix) or "Remove
     <name>" (its modulation chain too when that was made for it and is empty now). A modulator
     without outputs yet (a Lua Source registers its lanes later) stays, with a note.
- **Learn modulation** (`LEARN_MODULATION`, or the MIDI learn banner's "Modulation"): touch /
  turn the target, then move a source (picked by itself when exactly one moves) or pick it from a
  list, or move a MIDI CC (a ZM MIDI CC modulator for that CC and channel, an existing one or a
  new one in the current modulation chain); depth +0.50, then the detail view.
- **Lanes** of a source processor on its slot's "Lanes" page, with "bind to..." (a list of the
  chains' controllers, or touch one).

The model, UI independent (`zyngui/zynthian_modulation_ui.py`, tests
`tests/unit/test_modulation_ui.py`; the Qt part `tests/unit/test_qt_modulation.py`):

| API | Use |
|---|---|
| `indicator(manager, zctrl)` | `(bound, fraction)`: the effective value's position 0..1 while modulated, else -1 |
| `unsupported_reason(zctrl)` | "" or why a controller can't be modulated |
| `SourceTracker(manager, window=0.6, threshold=0.04)` | `sample(now)`, `latest(id)`, `is_moving(id)`, `moving()`, `ready` |
| `list_sources(manager, chain_id, tracker, chain_manager, target=None)` | picker entries in order: `chain`, `modulation` and `other` (each by chain order, the chain's title as group name), `external`; each id, name, kind, group, groupName, chainId, bipolar, value, moving. CV outputs while the renderer runs; with a target only the sources it can take |
| `lanes_of(manager, processor)`, `provides_lanes(processor)` | a source processor's lanes (its sources by `owner`) |
| `modulator_outputs(manager, processor)` | a new modulator's outputs to bind, the main one first (CV outputs registered while the renderer runs) |
| `modulator_destinations(chain_manager, zctrl)` | `[(label, chain_id)]` for "Add Modulator" ("In this chain" first), `None` a new modulation chain; one entry: nothing to ask |
| `move_destinations(chain_manager, processor)` | `[(label, chain_id)]` a modulator can move to ("Moving a modulator"), `None` a new modulation chain |
| `binding_refusal(manager, source, zctrl)` | "" or why the source can't be bound to the controller |
| `target_choices(processors, manager=None, source=None)` | `[(processor, [zctrl])]`: the controllers that take modulation, with the manager also the CV inputs (renderer), with a source only those it can be bound to |
| `ControllerModulation(manager, zctrl)` | `supported`, `reason`, `bindings()`, `infos(tracker)`, `add(source_id, depth=0.5, mode)`, `set_depth(i, d)`, `nudge_depth(i, steps)`, `set_mode(i, mode)` / `toggle_mode(i)` (keeps its place), `remove(i)`, `new_lfo(rate, shape)` (a ZM LFO; the matrix's "New LFO", tests) |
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
