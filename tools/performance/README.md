# tools/performance: performances (snapshots) from specs

`make_performance.sh` builds a snapshot from a declarative spec **inside a running zynthian**, through
the same code paths as the UI, **verifies** it and saves it. For demo and test snapshots of features:
reproducible (the spec is the source, the `.zss` is generated), and no chain left without its mixer
strip, no binding refused unnoticed, no controller value set on a symbol a plugin update renamed.

```
tools/performance/make_performance.sh --vm NAME SPEC.yaml               # build, verify, save SPEC.zss next to SPEC
tools/performance/make_performance.sh --vm NAME --dry-run SPEC.yaml     # only check SPEC against what's installed
tools/performance/make_performance.sh -H HOST -u USER -o out.zss --install 000 SPEC.yaml
```

- **Target:** as `tools/zyninject.sh`: a VM (`--vm NAME`, `tools/vm_new.sh`), a device (`-H HOST -u USER`,
  default from the pmbootstrap config), the desktop's local zynthian (`-H localhost -u $USER`, needs
  sshd and passwordless sudo for `sys.remote_exec`), or `-L` (`--local`): this machine's zynthian without
  SSH (inside a VM or a CI container; `dev` = `sh -c`, `devcp` = `cp`, tools/common.sh). The build **replaces the target's current state**
  (`clean_all`, unless `clear: false`): use a VM for dev work.
- **Options:** `-o OUT.zss` (default: the spec's path with `.zss`), `--install BANK` (also into the
  target's `my-data/snapshots/BANK/` as `NNN-<name>.zss`: the next free number, or the number a
  snapshot of that name already has), `--enable` (enable needed plugins that are installed but
  disabled), `--keep` (leave the snapshot on the target), `-t TIMEOUT` (default 300 s), `--wait S`
  (each step's wait, default 30 s).
- **Exit code** 0: built, verified, saved; 1: built, but a verification check failed (the list of problems,
  nothing saved); 2: it didn't build or run (the spec, a plugin, a build step, the target, zyninject; the list
  of problems); 3: plugins the spec needs aren't installed (nothing built; `missing: [...]` names them: LV2
  URIs, plugin engine keys like `CP/...`). tests/scenarios counts 1 as a failed check, 2 as a scenario that
  didn't run (an error), 3 as one that didn't run because of its plugins (not a failure).
- `make_performance.py` is the part that runs inside zynthian (`zyninject.sh`, parameters `SPEC`,
  `MODE`, `SAVE`, `INSTALL`, `ENABLE`, `WAIT`); its spec checks are tested in
  `tests/unit/test_make_performance.py`.

## How it builds

| Spec | Code path |
|---|---|
| chains with a synth | `zynqt.chain_edit.ChainEdit` (ADD -> Synth): the chain, the synth, its MI strip |
| modulation chains | `ChainEdit` with `"modulation": True` (ADD -> Modulation) |
| effects | `ChainEdit` as Chain options -> Add audio effect: before the strip (pre-fader), `post_fader: true` after it |
| local modulators, more modulators | `ChainEdit` as Chain options -> Add modulator |
| presets, controls | `processor.set_bank_by_name`/`set_preset_by_name`, `zctrl.set_value` |
| per-note modulation | `chain_manager.set_chain_per_note` |
| MPE input here | `chain_manager.route_mpe_input(chain, "here")` |
| bindings | `ModulationManager.add_binding` (+ `set_binding_reduce`) |
| patterns, clip lanes | libseq through `state_manager.zynseq` (`addNote`, `addControl`, `set_note_lanes`) |
| ZS3s | the controls set, `state_manager.save_zs3`, the values back |
| saving | `state_manager.save_snapshot` |

The build runs in a thread of its own (not on the UI's event loop): it waits for jalv, the modulation
renderer, the expanders and JACK.

## Verification (before saving; any failure: no snapshot)

- the plugins are installed (found by URI or engine key) and enabled;
- the controller symbols the spec sets or binds exist: in `--dry-run` among the LV2 plugins' ports
  (lilv), in a build among the processors' real controllers (zynthian's own included);
- every processor loaded: its engine process still runs (no jalv crash);
- every instrument chain has its MI strip, and the synth's audio reaches zynmixer through its
  pre-fader effects (JACK connections); a post-fader effect has an input and reaches zynmixer or
  the playback;
- per-note modulation runs where the spec asks for it (`per_note_status`: "N voices");
- a clip lanes modulator (`kind: Lanes`) is rendered and reads zynseq's ring of note-on records
  (`lanes_info`: the ring attached);
- every binding exists, runs (`binding_path`: a path with a latency, not refused) and has the path
  and latency of its `expect` if given;
- every ZS3 was saved.

## The spec

YAML (or JSON). Channels are 1..16 as the UI shows them (or `all`). References between processors
are `NAME/SYMBOL`: NAME is a chain's id (its synth) or a processor's id; SYMBOL a controller symbol,
`cv:PORT` (an LV2 CV input), `mpe:pitch|pressure|timbre|cc1|cc2|cc3` (a per-voice target), or for a
source the modulator's output (`out`, `keytrack`, `release_vel`, `pressure` ... of a ZM modulator; a
CV output port of an LV2 modulator).

```yaml
# Every key; most are optional
name: test-feature            # required: the file name (NNN-<name>.zss with --install)
description: what it shows    # free text
clear: true                   # start from an empty state (default true)
tempo: 120
active_chain: modal           # default: the first chain
chains:
  - id: modal                 # references; default chain1, chain2, ...
    title: Modal
    channel: 1                # 1..16 or all; a modulation chain may omit it
    synth: https://github.com/hjanetzek/amyx/dsp/modal_res_synth   # an LV2 URI or an engine key (JV/AMYX Modal Synth)
    controls: {polyphony: 2, note_mode: 1}   # symbol: value (a label for enumerations works too)
    mixer: {level: 0.7}       # the MI strip's controls
    per_note: {voices: null, legato: false, mpe_input: false}   # or per_note: true
    mpe_input_here: false     # route the MPE input devices (keygrids) only to this chain
    effects:
      - id: reverb
        plugin: https://github.com/hjanetzek/amyx/dsp/am_reverb
        controls: {mix: 0.5}
        post_fader: false
    modulators:               # local modulators (no strip)
      - {id: env, kind: Envelope, controls: {attack: 0.3, release: 0.8}}
      - {id: cc, kind: CC, device: ":chain", controls: {cc: 74}}   # device: a ZM CC/Note's MIDI input
    pattern:                  # the chain's launcher pattern (sequence = its channel)
      name: Lanes             # the sequence's name
      beats: 4
      steps_per_beat: 4
      notes:
        - {step: 0, note: C4, velocity: 100, duration: 4, lanes: [swell, rise]}
        - {step: 4, note: 64, duration: 2}
      controls:
        - {step: 0, cc: 74, value: 0}
        - {step: 8, cc: 74, value: [127, 0], duration: 4}
  - id: shared
    title: Shared
    modulation: true          # a modulation chain (strip MM: amount, hold)
    modulators:
      - {id: lfo2, kind: LFO, controls: {rate: 0.2}}
bindings:
  - {source: env/out, target: modal/mpe:pressure, depth: 1.0, expect: {path: renderer-mpe, latency: exact}}
  - {source: lfo2/out, target: reverb/mix, depth: 0.2, mode: modulate, curve: linear, range: [0.1, 0.9]}
  - {source: env/out, target: modal/brightness, depth: 0.3, reduce: mean}
zs3:
  - {title: Dry, controls: {reverb/mix: 0.1}}
```

- **MIDI-out chains** (an external MPE device, docs/zynmod.md "External MPE devices"): `midi_out: [PORT, ...]`
  instead of `synth` (JACK MIDI input port names or aliases; a device that isn't there is a warning, the snapshot
  loads without it); no effects, controls or mixer. `per_note` adds `bend_range` and `master_bend_range`
  (semitones, default 48 and 2); the per-voice targets are the chain's: `<chain id>/mpe:pressure`.
- **MIDI tools, chain-to-chain MIDI:** a MIDI-out chain takes `midi_tools: [{id, plugin, controls}, ...]` (the first
  as Add chain -> MIDI -> the tool, the others as Chain options -> Add MIDI tool), and `midi_out` may name other
  chains of the spec by id (`midi_out: [modal]`: its MIDI goes to that chain, set when all chains are there):
  e.g. an arpeggiator chain playing an instrument chain (tests/scenarios 010). An instrument chain takes
  `midi_tools` too (Chain options -> Add MIDI tool, in front of its synth and its expander: tests/scenarios 101).
- **Transpose:** `transpose: {octave: -11..11, semitone: -11..11}` (the chain's zmop, as the chain's transpose option).
- **Effects:** a string is a plugin (`effects: [JV/AMYX Plate Reverb]`); ids default to `<chain>.fx1`, ...
- **Modulators:** `kind` (a ZM kind: LFO, Random, CC, Note, Envelope, Slew, Lanes) or `plugin` (an LV2
  modulator); a `Lanes` modulator's outputs `lane1`..`lane4` are the pattern's clip lanes per note (bind them as
  `<id>/lane2`);
  ids default to `<chain>.<kind>1`, ...
- **Lanes:** up to 4 per note, each a preset (`rise`, `fall`, `swell`, `vibrato`, `flat`), `null` or
  `{stretch: bool, points: [[pos, value 0..65535, shape 0 step|1 linear|2 curve, curve -127..127], ...]}`;
  notes with the same lanes share one curve set (as a group edit). `lane_defs` sets the pattern's lane
  definitions (`{polyPressure: bool, lanes: [{name, bipolar, rest}, ...]}`).
- **Bindings:** `depth` -1..1 (default 0.5), `mode` modulate|set, `curve` linear|exp|log, `range` [lo, hi]
  within 0..1, `reduce` last|max|sum|mean (a per-voice source to a mono target), `expect`
  {path: renderer-cv|renderer-ring|renderer-param|renderer-mpe|tick, latency: exact|+P|tick}.
