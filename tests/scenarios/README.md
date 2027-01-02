# Scenario tests: end-to-end checks in a running zynthian

The native tests (`tests/native`) check the libraries alone on a private dummy jackd. A **scenario** checks the
whole thing as a player meets it: real chains in a **running zynthian** (the packaged testing build plus the
branch's Python), built through the UI's own code paths, played by a MIDI device, the output measured. Each
scenario asserts concrete numbers (16 arp notes ±0, two voices on two member channels, CC74 64 at half a note,
a recorded note within a tick).

```
tests/scenarios/run_scenarios.sh --vm NAME                 # all scenarios in a VM, results in /tmp/zyn-scenarios-DATE
tests/scenarios/run_scenarios.sh --vm NAME -r DIR 010 04   # some (names or prefixes), results in DIR
tests/scenarios/run_scenarios.sh -H localhost -u $USER     # the desktop's zynthian (replaces its state!)
tests/scenarios/run_scenarios.sh -l                        # the list
tests/scenarios/run_scenarios.sh --vm NAME --no-xrun-retry 011  # no second run after a failure with xruns
tests/scenarios/run_scenarios.sh --local                   # inside the target itself (a VM, a CI container): no SSH
```

**`--local` (`-L`):** the runner runs on the target itself, as the user zynthian runs as: the target commands go
through `sh -c` instead of ssh, the files are copied instead of scp'd (common.sh `-L`: `dev` = `sh -c`, `devcp` =
`cp`; make_performance.sh and zyninject.sh take `-L` too). No sshd needed (CI's container); zyninject still needs
passwordless sudo (`sys.remote_exec`). The repository's tree must be on the target (the runner's Python, the
player's script and the specs are read from it); results go to the target's `/tmp/zyn-scenarios-DATE` (or `-r`).

Exit code 0: all that ran passed; 1: a check failed; 2: a scenario didn't run (an error).

- **1, a check failed:** a scenario's `expect` entry, or the **verification** of its performance: make_performance
  built it, then one of its checks failed (`per-note modulation running`, `audio reaches zynmixer`, a binding's
  path, ...; its exit code 1). The scenario is FAIL with those checks as `build: ...` entries (their detail, the
  build's warnings); its `build.log` has the whole output.
- **2, didn't run:** no target (SSH, zyninject), the performance didn't build (the spec, a plugin disabled,
  a chain or processor not made: make_performance's exit code 2), the device not connected, the player.
  The scenario is ERROR with the reason.
- **Not run (not counted as a failure):** the plugins its performance needs aren't installed on the target (an LV2
  URI or a plugin engine key such as `CP/...`, a CLAP plugin; make_performance's plugin check, its exit code 3,
  before anything is built). The scenario is NOT RUN with the missing names; report.md and summary.json count
  these apart (`not_run`), and they don't change the exit code (0 when every scenario that ran passed). A newer
  scenario can land before its plugins are in `zynthian-test-plugins` (e.g. 090/091: `surge-xt-clap`).
- **Xruns: run once more.** A scenario that **failed** with JACK xruns while its player ran (the player's
  `xruns`, counted from its client's activation to its end: its captures' window) runs **once more**: in an xrun
  what a client wrote in the overrun cycle can be lost before its readers (011's MOD arpeggiator in jalv lost a
  note-off on its way to the router's return stage, `ZynMidiReturn1`: outside zynthian's code). The first run's
  files move to `RESULTS/<name>-attempt1/` (with its `result.json`).
  - the second run **passes**: PASS, "retried after N xruns";
  - it **fails with xruns** again: **NOT RUN (xruns)**, counted apart with the plugins' not run (`not_run`), the
    two runs' xrun counts listed; not a failure, the exit code unchanged;
  - it **fails without xruns**: FAIL (an error: ERROR).

  A scenario that **passes** with xruns stays PASS ("passed with N xruns" in report.md). An error (didn't capture)
  or a failed build check isn't run again. `--no-xrun-retry`: no second run (local debugging: the first failure
  as it is).

## How a scenario runs

```
 host: run_scenarios.py                         target (VM / device)
 ───────────────────────                        ─────────────────────────────────────────────────────────
 1 make_performance.sh  ──zyninject──▶  the UI builds the performance (ChainEdit, per-note, bindings,
                                        patterns, MIDI tools, chain routes), verifies it, saves the .zss
 2 scenario_inject.py prepare ───────▶  the chains' ports: expander in/out, zmops, synth inputs, pid
 3 scenario_jack.py (ssh, background) ─▶ a JACK client "zyn-scenario": a PHYSICAL MIDI output "keys"
                                        (autoconnect takes it for a hardware keyboard: a zmip, aliases,
                                        "MPE device" option) and recorders connected to the captures;
                                        writes READY once the router has the device
 4 scenario_inject.py start ─────────▶  the device's zmip ("MPE device" on if asked), the active chain, the
                                        "before" ops, the expanders' counters; a thread writes GO and runs
                                        the timed ops (transpose, sequences, snapshot loads, ...)
                                        the player plays its events frame-exactly from GO, records, ends
 5 scenario_inject.py stats ─────────▶  the counters after, the ops' log, the recorded patterns, pid
 6 checks.py: expect (pass/fail) and record (measured only) entries → report.md, result.json
```

- **Input:** the player's MIDI output is registered as a *physical* JACK port, so zynthian treats it exactly
  like a USB keyboard (no test hook in zynthian): it gets a router slot, the input mode (active chain / MULTI),
  the "MPE device" option (`input: {mpe_device: true}`: the router's lower zone, MULTI), the recording offset.
  Events are played from the JACK process callback at their frames (`late` counts any that weren't).
- **Output:** recorders on JACK outputs: the chain's **expander output** (`{expander_out: CHAIN}`: what the synth
  gets, per member channel), what reaches the expander (`{expander_in: CHAIN}`: its sources), the router's
  **zmop output** (`{zmop_out: CHAIN}`: stable across snapshot loads), `zynseq:output`, any port by name, or an
  **own input port** of the player (`{port: NAME}` = `zyn-scenario:NAME`, e.g. an external MPE device a MIDI-out
  chain sends to), or a port of a **device client** (`{client: C, port: NAME}`, the client from `devices:`: its own
  JACK client, so the player's ops can restart it). Frames are relative to GO (negative before it: a device's setup
  on connecting).
- **Audio:** `{audio_out: CHAIN, channels: N}` records the chain's synth's first N audio outputs (default 2, the main
  pair) from GO on, in a JACK client of its own (`zyn-scenario-audio`: the player's client feeds the router, so a
  synth connected to it would look like a feedback loop to the modulation renderer); `audio-NAME-I.f32` (float32),
  the checks get the channels' mean (numpy on the runner's machine).
- **The player's ops** (`player_ops:`, scenario_jack.py, a thread from GO): `reconnect` {port, gap} (a port's
  connections broken and made again after `gap` seconds: a quick replug), `disconnect` {port}, `restart` {client,
  gap} (a device client closed and opened again with the same name and ports: a USB replug, a restarted synth;
  zynthian's autoconnect connects it again, by its prompt pass ~35 ms after the registration). Their log (time, start and end
  frame) is `capture.json`'s `ops`; the windows `from_op` / `from_op_end` / `from_connect` start from it. The player's client
  also logs the **graph notifications** it gets (port connect / disconnect, register / unregister, with frames:
  `graph.txt`): what the server notified, e.g. whether pipewire-jack reported a reconnect.
- **State:** the expanders' counters (`zynmod_expander_info`: notes_in, paired, standins, ring_mode, voices'
  states ..., the note ring's ring_*_out) before and after, with a CLAP synth's clapjack counters (`clapjack_*`: its
  note ring's `notes stats`, `clapjack_aut_*`: its automation ring's `automation stats`; scenario 110); the ops' log; the patterns after recording (`inspect: {patterns: [SEQ]}`);
  zynthian's pid before and after (no crash).

Why not `tools/test_vm.sh run scenarios`: the test VM stops the kiosk session (greetd) for the hermetic suite;
scenarios need the running UI. They run against any running zynthian instead: a testing VM
(`tools/vm_new.sh --testing --test-plugins`), the desktop's, a device.

**norns scripts:** a scenario whose performance uses norns script entries (`synth: NR/<name>`) gets them from the
`norns-test-scripts` package (pulled by zynthian-test-plugins): before the build the runner links each missing
`/usr/share/norns-test-scripts/<name>` into the norns home's `dust/code`, copies `<name>-audio` / `<name>-data` into
`dust/audio/<name>` / `dust/data/<name>` when missing (amenbreak's samples; scripts write there), and has zynthian read
its engine list again (scenario_inject.py `norns_scripts`). Without the package (and the scripts not in the home) the
scenario is NOT RUN (`not installed: NR/<name>`).

## A scenario

`scenarios/NNN-name.yaml` (the number orders them: 01x arp, 02x zynseq, 03x live input, 04x MPE input, 05x clip
lanes, 06x recording, 07x snapshots, 08x MIDI out, 09x CLAP plugins, 10x Anton: they need anton-ctrl API 22 with its
MPE presets, `AT/Echo` and `AT/MPE Arp`; without them they don't run):

```yaml
title: one line
description: |
  What it builds, plays and expects, with the arithmetic (16 sixteenths in 2 s at 120 BPM)
needs: [ease-mpe]     # what it needs besides its plugins (Python modules zynthian imports; "ease-mpe"): without
                      # it the scenario doesn't run (counted apart, as for a plugin that isn't installed)
performance:          # a make_performance spec (tools/performance/README.md), name: scenario-<file>
  tempo: 120
  chains:
    - {id: modal, channel: 1, synth: ..., per_note: {voices: 4}, transpose: {octave: 1}}
    - {id: arp, channel: 2, midi_out: [modal], midi_tools: [{id: arp1, plugin: URI, controls: {...}}]}
input:                # the player's device (default on); mpe_device: mark it "MPE device" (mpe_zone: lower, upper,
  device: true        # both, auto); repeat_key: its "Repeated key" (new_voice, retrigger); the active chain
  mpe_device: false
  active_chain: arp
before:               # ops before GO
  - {op: note_range, chain: modal, low: 48, high: 59}
play:                 # seconds after GO (t) or beats (beat); ch 1..16
  - {t: 0.5, note_on: C4, ch: 2, vel: 100}
  - {t: 2.5, note_off: C4, ch: 2}
  # also: poly_pressure KEY value, cc N value, pressure V, bend -8192..8191, raw [bytes], repeat {count, every}
ops:                  # zynthian ops at seconds after GO (scenario_inject.py run_op)
  - {at: 1.0, op: transpose, chain: modal, octave: 1}
  # also: note_range, seq_play {sequence, repeat}, seq_stop, tempo, save_snapshot / load_snapshot {path},
  # mpe_input_here {chain}, per_note {chain, ...}, record_start / record_stop {sequence}, record_offset {frames},
  # all_notes_off, sleep
devices:              # device clients of the player's own (e.g. an external device a MIDI-out chain sends to)
  zyn-mpe-dev: [mpe_in]
player_ops:           # the player's own ops at seconds after GO (scenario_jack.py)
  - {at: 1.0, op: reconnect, port: "zyn-mpe-dev:mpe_in", gap: 0.002}
  - {at: 2.0, op: restart, client: zyn-mpe-dev, gap: 0.3}
capture:
  synth: {expander_out: modal}
tail: 1.0             # seconds recorded after the last event
expect:               # pass/fail
  - {check: notes, capture: synth, eq: 16}
record:               # measured and reported, never failing (e.g. current behaviour that a design step changes)
  - {check: expander, chain: modal, field: dropped}
```

The checks (`checks.py`, tested in `tests/unit/test_scenario_checks.py`); filters `key`, `keys`, `chan`, `from`/`to`
(seconds), `index`, a window `from_op: N` (the start of the player's N-th op), `from_op_end: N` (its end: a
`restart`'s client opened again) or `from_connect: {port, op: N}` (the
first connect notification of the port from that op on) with `within: S` seconds (notes, `messages`, `contains`,
`graph`); expectations `eq` (`tol`), `min`, `max`, `in`, or `expect:` (a value or the same mapping):

| check | measures |
|---|---|
| `notes` | the number of notes (note-ons) |
| `notes_closed` | every note-on has its note-off on its channel (or an all notes / sounds off), no stray note-off |
| `keys` | the notes' keys in order (`expect: [C4, E4]`) |
| `distinct_channels` | how many channels the notes used (voices on member channels) |
| `durations` | each note's length (`expect: {each: 0.0625, tol: 0.006}`) |
| `values` | a message kind (`cc` + `number`, `pp`, `cp`, `bend`) on a note's channel while it sounds (`note: {key, index}`): `stat` first, last, min, max, count, distinct, or `at` seconds into the note |
| `messages` | the number of messages of a kind (`chan`, `number`, `value`: a cc's value, e.g. the MCM's cc 100 = 6) |
| `contains` | raw messages in this order (an MCM, RPN 0) |
| `expander` | an expander counter of a chain: its change (default) or its value (`delta: false`) |
| `voices_idle` | no voice of the chain's expander held or sustained at the end |
| `recorded` | the played notes against the recorded pattern: positions (mod the pattern) and lengths within a tick, a recording offset |
| `tone` | a tone of an `audio` capture in a `window` [t0, t1] (s) `near` a note (or `{hz}`; searched within `cents`, default 50; Hann window, interpolated peak): `measure: cents` (default) from the note's 12-TET frequency, or with `ref: {window, near}` from the ref's times their notes' ratio (C5 against C4: twice); `measure: db` its level against the ref's. A tone or ref below `floor` (default -80 dB) fails: silence isn't in tune |
| `graph` | the player's graph notifications of an `event` (connect, disconnect, register, unregister) of a `port` |
| `ops_ok`, `player`, `same_process` | the ops ran without an exception (`of: player`: the player's ops); the device connected, no late event; zynthian's pid unchanged |

## Results

`RESULTS/report.md` (per scenario: check, measured, expected, detail; the retried scenarios and every scenario's
xruns), `RESULTS/summary.json` (`passed`, `failed`, `errors`, `not_run` (plugins and xruns), `not_run_xruns`,
`retried`; per scenario `name`, `status`, `ok`, `error`, `missing` (plugins), `not_run: "xruns"`, `retries` (0 or
1), `xruns` (each run's count: `[3, 0]` retried; `null` for a run that didn't capture)), and per scenario
`RESULTS/<name>/`: `scenario.yaml`, `performance.yaml` + the built `.zss` + `build.log` (the performance tool's
verification), `plan.json` (what the player played), `capture.json`, `midi-<capture>.txt` (the MIDI as text: frame,
seconds, channel, message), `graph.txt` (the player's graph notifications), `stats.json`, the inject calls' arguments
and answers, `result.json`.

## Targets

- **A VM:** `tools/vm_new.sh --owner WHO --purpose "scenario tests" --testing --test-plugins NAME`, then
  `tools/sync_ui.sh --vm NAME -R` when the branch's Python differs from the testing build. The scenarios need the
  MOD arpeggiator and AMYX (both in the test plugins); `-e` enables plugins that are installed but disabled.
- **The desktop's zynthian:** `-H localhost -u $USER` (sshd, passwordless sudo for zyninject). Each scenario
  **replaces the state** (`clean_all`): save your work first.
