# Changelog: loadopt, load and start-up time

What strand loadopt of `main` changes, newest entry first: faster snapshot loads, engine stops and UI
start-up. Needs strands port and tkabs. Marker `strand/loadopt`; this file is the strand's last
commit (see [README.md](README.md)).

## 2026-12-13: docs moved here from 10-docs (a strand's docs stay in its strand): LV2 plugin state in snapshots

- `88b992e08` docs: LV2 plugin state in snapshots (format, ZS3 decision, jalv commands)

## 2026-12-05: rebased onto tomita c615f57d6 (for testing): conflicts in the jalv -B and crashed-jalv commits (imports, next to upstream b7bf1201's monotonic); the -B check's time commit no longer adds monotonic to the sleep import (upstream imports it), see rebase-onto-tomita-2026-12-05.md

## 2026-12-03: LV2: upstream's dynamic preset refresh (2d989da2) with the lazy lilv world

- `6c57de1b7` LV2: upstream's dynamic preset refresh with the lazy lilv world

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): conflicts in the jalv imports (jalv -B, jalv end logging, LV2 state in snapshots) next to upstream's trigger queue (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `87d60cfc0` jalv engine: start jalv with the plugin's bundles only (jalv -B)
- `d9694ddaa` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv
- `b2644f386` Snapshots save the LV2 state of plugins that have one

## 2026-11-29: Snapshots save the LV2 state of plugins that have one (here, not in 01: it builds on this strand's lazy lilv world and on jalv changes of 03/06, and doesn't apply on tomita as it is; its notAutomatic part is in 01). Format: snapshot-plugin-state.md

- `b2644f386` Snapshots save the LV2 state of plugins that have one

## 2026-11-28: rebased onto tomita 046817e4: conflicts in the autoconnect polling and engine stop commits (imports next to upstream's main-loop lock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in the lazy lilv world (upstream's LV2 scan speed-ups 5f4a18c4, c391277b: rdflib import, preset workaround removed), see rebase-onto-tomita-2026-11-27.md

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: jalv's output thread after jalv's end: tests for a crash mid-line, a pipe kept open, proc_cmd()'s restart

- `66a16189b` tests: jalv's output thread after jalv's end: crash mid-line, open pipe, restart

## 2026-11-20: rebased onto tomita 0c1098a68: remove_all_chains() refreshes upstream's CC feedback broker (d6d08865) once at its end, like the deferred automation check; see rebase-onto-tomita-2026-11-20c.md

- `6caf13ee3` Chain manager: remove_all_chains does the per-chain work once

## 2026-11-20: strand 01's start-failure fixes below: the crashed-jalv logging commit no longer adds the output thread's stop (now in 01), only the exit status log

- `d9694ddaa` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv

## 2026-11-20: Tests robust in upstream's CI: geomspace compared with numpy to rounding

- `729168911` tests: geomspace compared with numpy to rounding (numpy versions differ in the last bit)

## 2026-11-20: Tests robust in upstream's CI: the TTL info test skips where rdflib is stubbed

- `519062402` tests: TTL info test skips where rdflib is stubbed

## 2026-11-20: the strand when the changelog started

26 commits on strand 05, written 2026-11-17 to 2026-11-18.

- **jalv:** started with the plugin's bundles only (`jalv -B`, also jalv.gtk3), with a fallback,
  logged warnings and how crashed or hung jalvs ended (`a039474df`, `87d60cfc0`, `59333b958`,
  `ddb1b8f78`, `d9694ddaa`).
- **Engine stops:** in parallel, processes reaped with bounded timeouts, sfizz and Pure Data
  stopped before a load, sfizz and pexpect timings shortened, slow stops logged (`89c25af1d`,
  `0dd4948dd`, `9123fae41`, `4bd0eda3d`, `cf3a2b980`, `af757428f`).
- **Less work per load:** remove_all_chains once, events instead of polling, the LV2 port
  description cached per plugin (`6caf13ee3`, `a6395d8f0`, `559ad3384`).
- **Start-up:** the lilv world built on first use, lazy imports (numpy, requests, rdflib), LV2 data
  loaded in the background after start-up, a lighter jackd scan (`2e44acbee`, `9d0bc72bb`,
  `29c5bddf3`, `b50f4bc71`, `6ba00c33a`, `1b6ac09cd`).
- **Engine output drained:** engines on a pty read all the time; VLC's output to /dev/null;
  alsa_in/alsa_out drained (`9764dd3e6`, `4e79acb80`, `21ddbd9c7`). Docs:
  [performance-measurement.md](../performance-measurement.md).
