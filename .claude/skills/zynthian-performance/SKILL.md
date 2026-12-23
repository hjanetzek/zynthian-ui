---
name: zynthian-performance
description: Build demo or test snapshots ("performances") for zynthian from a declarative YAML spec with tools/performance/make_performance.sh, which builds them inside a running zynthian through the UI's own code paths (ChainEdit, the modulation manager, zynseq), verifies them (mixer strips and audio path, processors running, bindings and their paths, per-note modulation, plugins installed and enabled) and saves the .zss. Use whenever a feature needs a demo or test snapshot, or an existing demo snapshot must be regenerated or changed.
---

# Performances: demo and test snapshots from specs

A performance is a snapshot (`.zss`) made for showing or testing a feature. **Never hand-script
chains for one** (`chain_manager.add_chain` + `add_processor` in an inject script): that skipped the
"MI" mixer strip and left demos silent (000/011–014, 2026-12), and port renumberings broke saved ones
unnoticed. Write a spec, build it with the tool, keep the spec next to the snapshot.

The spec format, every key and the verification in detail: `tools/performance/README.md`.

## Workflow

1. **Write the spec** in zynthian-stuff: `~/bastel/github/zynthian-stuff/performances/<name>.yaml`
   (private data repo, never published). `name` is the snapshot's file name.
2. **Check it** against what the target has installed (plugins, ZM kinds, enabled engines, the LV2
   controller symbols the spec sets or binds), without building:
   `tools/performance/make_performance.sh --vm NAME --dry-run SPEC.yaml`
3. **Build** (verifies; nothing is saved when a check fails):
   `tools/performance/make_performance.sh --vm NAME [--enable] SPEC.yaml` → `SPEC.zss` next to the spec.
4. **Commit** spec and `.zss` in zynthian-stuff by path (`git add performances/<name>.*`).
5. **Install** into a snapshot bank only when asked: `--install 000` puts it on the *target* as
   `my-data/snapshots/000/NNN-<name>.zss` (the next free number, or the number a snapshot of that name
   has). Don't install into the user's own desktop bank yourself; say where the `.zss` is.

## Targets

- **A VM (dev work):** `tools/vm_new.sh --owner WHO --purpose "WHY" --testing NAME` (Arch with the
  testing packages of dev), then `tools/sync_ui.sh --vm NAME -R` if the feature is only in your
  checkout. Plugins missing: `tools/vm_new.sh ssh NAME sudo pacman -Sy --overwrite "*" PACKAGE`, then
  `sudo systemctl stop greetd`, `tools/rescan_plugins.sh --vm NAME`, `sudo systemctl start greetd`
  (new plugins come disabled: `--enable` enables what the spec needs). Remove the VM when done.
- **The desktop's zynthian:** `-H localhost -u $USER` (sshd, passwordless sudo for `sys.remote_exec`).
- **A device:** `-H HOST -u USER` (default: the pmbootstrap config).

The build replaces the target's state (`clean_all`): never on a device someone is playing.

## The spec, by example

```yaml
# A synth with per-note modulation, a reverb, a shared modulation chain, a pattern with clip lanes
name: test-example
tempo: 120
chains:
  - id: modal
    title: Modal
    channel: 1                                   # 1..16 as the UI shows it, or all
    synth: https://github.com/hjanetzek/amyx/dsp/modal_res_synth   # LV2 URI or engine key
    controls: {polyphony: 2, note_mode: 1}       # by symbol, never by port index
    per_note: {voices: null, mpe_input: false}   # null: the synth's polyphony
    effects:
      - {id: reverb, plugin: https://github.com/hjanetzek/amyx/dsp/am_reverb, controls: {mix: 0.3}}
    modulators:                                  # local modulators of the chain
      - {id: env, kind: Envelope, controls: {attack: 0.3, decay: 0.5, sustain: 0.5, release: 0.8}}
      - {id: note, kind: Note}
    pattern:
      name: Demo
      notes:
        - {step: 0, note: C4, duration: 4, lanes: [swell]}
        - {step: 4, note: E4, duration: 4, lanes: [rise]}
  - id: shared
    title: Shared
    modulation: true
    modulators:
      - {id: lfo2, kind: LFO, controls: {rate: 0.2}}
bindings:                                        # SOURCE NAME/output -> TARGET NAME/symbol
  - {source: env/out, target: modal/mpe:pressure, depth: 1.0, expect: {path: renderer-mpe}}
  - {source: note/pressure, target: reverb/mix, depth: 0.8, reduce: max}
  - {source: lfo2/out, target: modal/mpe:timbre, depth: 0.2}
```

- References are `NAME/SYMBOL`: NAME a chain id (= its synth) or a processor id; SYMBOL a controller,
  `cv:PORT`, `mpe:pitch|pressure|timbre|cc1..3`, or a source's output.
- `expect` makes a binding's evaluation path part of the test (renderer-cv, renderer-ring,
  renderer-param, renderer-mpe, tick; latency exact, +P, tick).
- Also: `mixer` (strip controls), `post_fader: true` effects, `device: ":chain"` for ZM CC/Note,
  pattern `controls` (CC events), `zs3` entries, `mpe_input_here`, `active_chain`, `clear: false`,
  `transpose`, MIDI chains with `midi_tools` and `midi_out: [other chain id]` (chain-to-chain MIDI).
- End-to-end checks that play a performance and measure the output: `tests/scenarios/README.md`.

## Verification

Every build checks, and fails loudly with a list:

- plugins installed and enabled (else: which to install, rescan or enable), controller symbols present;
- processors loaded (engine process alive: no jalv crash);
- each instrument chain has its MI strip; the synth's audio reaches zynmixer through its effects (JACK);
- per-note modulation running where asked;
- each binding exists and runs (`binding_path`: path + latency), with the expected path if given;
- ZS3s saved.

The report lists each check, the warnings (waits, no keygrid for `mpe_input_here`) and the ids of
chains and processors (for inject scripts that use the performance afterwards).

## The demos so far

`zynthian-stuff/performances/`: `test-note-slew`, `test-per-note-modulation`,
`test-per-note-voices-amyx`, `test-clip-lanes`, `test-clip-lanes-b4` (clip lanes per voice: a Lanes modulator),
`test-per-note-mpe-watch`, `test-mpe-pressure-reverb`,
`test-mpe-cc1-structure` (the specs of 000/008–014). Start a new one from the closest.
