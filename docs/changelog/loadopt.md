# Changelog: loadopt, load and start-up time

What strand loadopt of `main` changes, newest entry first: faster snapshot loads, engine stops and UI
start-up. Needs strands port and tkabs. Marker `strand/loadopt`; this file is the strand's last
commit (see [README.md](README.md)).

## 2026-12-22: fixes from dev: sfizz's stop lets sfizz_jack close its JACK client after "quit", a jalv state command ends only with its own #STA> reply (phase 2 of the 2026-12-22 tomita rebase)

- `3d9809f53` test: sfizz's stop lets sfizz_jack close its JACK client after "quit"
- `67ff1bb73` sfizz: let sfizz_jack close its JACK client after "quit", kill only after 3 s
- `60c64f159` jalv: a pending state command ends only with its own #STA> reply

## 2026-12-22: rebased onto tomita 87fb8b091: import conflicts with upstream's engine preferences (zynthian_engine, zynthian_engine_jalv) and its renamed _find_plugin_zyngui_widgets (with the lazy LV2 world), see rebase-onto-tomita-2026-12-22.md

## 2026-12-18: placed from dev: jalv engine: log an unexpected clean exit of jalv too; drop the dead log_proc_exit()

- `ebfdbc6cd` jalv engine: log an unexpected clean exit of jalv too; drop the dead log_proc_exit()

## 2026-12-17: tests: jalv's output thread tests with upstream's crash restart (restart_lock in the bare engine)

- `d3de03283` tests: jalv's output thread tests with upstream's crash restart

## 2026-12-17: placed from dev: the test of the LV2 bank label fix

- `cc5b53530` tests: a bank found only through its presets keeps its rdfs:label

## 2026-12-17: rebased onto tomita af039ebc2: conflicts in the jalv -B chunk (bounded stops inside upstream's restart lock, the crash log before upstream's restart, upstream's lv2_remove_bank) and the LV2 state chunk (imports), see rebase-onto-tomita-2026-12-17.md

## 2026-12-15: squashed: 32 commits into 3 chunks (the old commits are kept at tag orig/loadopt-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `8c19986b2` Engines: jalv with its bundles only (-B), faster and bounded stops
- `d1f46fcd3` Start-up: lazy imports and LV2 world, engine output drained
- `65594f544` Snapshots save the LV2 state of plugins

## 2026-12-13: docs moved here from 10-docs (a strand's docs stay in its strand): LV2 plugin state in snapshots

- `65594f544` docs: LV2 plugin state in snapshots (format, ZS3 decision, jalv commands)

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv -B and crashed-jalv commits (imports, next to upstream b7bf1201's monotonic); the -B check's time commit no longer adds monotonic to the sleep import (upstream imports it), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: LV2: upstream's dynamic preset refresh (2d989da2) with the lazy lilv world

- `65594f544` LV2: upstream's dynamic preset refresh with the lazy lilv world

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): conflicts in the jalv imports (jalv -B, jalv end logging, LV2 state in snapshots) next to upstream's trigger queue (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `8c19986b2` jalv engine: start jalv with the plugin's bundles only (jalv -B)
- `8c19986b2` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv
- `65594f544` Snapshots save the LV2 state of plugins that have one

## 2026-11-29: Snapshots save the LV2 state of plugins that have one (here, not in 01: it builds on this strand's lazy lilv world and on jalv changes of 03/06, and doesn't apply on tomita as it is; its notAutomatic part is in 01). Format: snapshot-plugin-state.md

- `65594f544` Snapshots save the LV2 state of plugins that have one

## 2026-11-28: rebased onto tomita 046817e4: conflicts in the autoconnect polling and engine stop commits (imports next to upstream's main-loop lock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in the lazy lilv world (upstream's LV2 scan speed-ups 5f4a18c4, c391277b: rdflib import, preset workaround removed), see rebase-onto-tomita-2026-11-27.md

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: jalv's output thread after jalv's end: tests for a crash mid-line, a pipe kept open, proc_cmd()'s restart

- `d1f46fcd3` tests: jalv's output thread after jalv's end: crash mid-line, open pipe, restart

## 2026-11-20: rebased onto tomita 0c1098a68: remove_all_chains() refreshes upstream's CC feedback broker (d6d08865) once at its end, like the deferred automation check; see rebase-onto-tomita-2026-11-20c.md

- `8c19986b2` Chain manager: remove_all_chains does the per-chain work once

## 2026-11-20: strand 01's start-failure fixes below: the crashed-jalv logging commit no longer adds the output thread's stop (now in 01), only the exit status log

- `8c19986b2` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv

## 2026-11-20: Tests robust in upstream's CI: geomspace compared with numpy to rounding

- `d1f46fcd3` tests: geomspace compared with numpy to rounding (numpy versions differ in the last bit)

## 2026-11-20: Tests robust in upstream's CI: the TTL info test skips where rdflib is stubbed

- `d1f46fcd3` tests: TTL info test skips where rdflib is stubbed

## 2026-11-20: the strand when the changelog started

26 commits on strand 05, written 2026-11-17 to 2026-11-18.

- **jalv:** started with the plugin's bundles only (`jalv -B`, also jalv.gtk3), with a fallback,
  logged warnings and how crashed or hung jalvs ended (`8c19986b2`, `8c19986b2`, `8c19986b2`,
  `8c19986b2`, `8c19986b2`).
- **Engine stops:** in parallel, processes reaped with bounded timeouts, sfizz and Pure Data
  stopped before a load, sfizz and pexpect timings shortened, slow stops logged (`8c19986b2`,
  `8c19986b2`, `8c19986b2`, `8c19986b2`, `8c19986b2`, `8c19986b2`).
- **Less work per load:** remove_all_chains once, events instead of polling, the LV2 port
  description cached per plugin (`8c19986b2`, `8c19986b2`, `8c19986b2`).
- **Start-up:** the lilv world built on first use, lazy imports (numpy, requests, rdflib), LV2 data
  loaded in the background after start-up, a lighter jackd scan (`d1f46fcd3`, `d1f46fcd3`,
  `d1f46fcd3`, `d1f46fcd3`, `d1f46fcd3`, `d1f46fcd3`).
- **Engine output drained:** engines on a pty read all the time; VLC's output to /dev/null;
  alsa_in/alsa_out drained (`d1f46fcd3`, `d1f46fcd3`, `d1f46fcd3`). Docs:
  [performance-measurement.md](../performance-measurement.md).
