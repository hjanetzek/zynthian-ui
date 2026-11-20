# Changelog: 06-loadopt, load and start-up time

What strand 06 of `main` changes, newest entry first: faster snapshot loads, engine stops and UI
start-up. Needs strands 03 and 05. Marker `strand/06-loadopt`; this file is the strand's last
commit (see [README.md](README.md)).

## 2026-12-03: LV2: upstream's dynamic preset refresh (2d989da2) with the lazy lilv world

- `d9a467d5e` LV2: upstream's dynamic preset refresh with the lazy lilv world

## 2026-12-03: rebased onto tomita 001ee44d (2026-12-03, testing): conflicts in the jalv imports (jalv -B, jalv end logging, LV2 state in snapshots) next to upstream's trigger queue (4a774b18); see rebase-onto-tomita-2026-12-03.md

- `373903e7a` jalv engine: start jalv with the plugin's bundles only (jalv -B)
- `0160304fa` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv
- `1346f7de1` Snapshots save the LV2 state of plugins that have one

## 2026-11-29: Snapshots save the LV2 state of plugins that have one (here, not in 01: it builds on this strand's lazy lilv world and on jalv changes of 03/06, and doesn't apply on tomita as it is; its notAutomatic part is in 01). Format: snapshot-plugin-state.md

- `1346f7de1` Snapshots save the LV2 state of plugins that have one

## 2026-11-28: rebased onto tomita 046817e4: conflicts in the autoconnect polling and engine stop commits (imports next to upstream's main-loop lock); see rebase-onto-tomita-2026-11-28.md

## 2026-11-27: rebased onto tomita 5b0b6966: conflict in the lazy lilv world (upstream's LV2 scan speed-ups 5f4a18c4, c391277b: rdflib import, preset workaround removed), see rebase-onto-tomita-2026-11-27.md

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-21: jalv's output thread after jalv's end: tests for a crash mid-line, a pipe kept open, proc_cmd()'s restart

- `8b4b4af41` tests: jalv's output thread after jalv's end: crash mid-line, open pipe, restart

## 2026-11-20: rebased onto tomita 0c1098a68: remove_all_chains() refreshes upstream's CC feedback broker (d6d08865) once at its end, like the deferred automation check; see rebase-onto-tomita-2026-11-20c.md

- `b5b5e2e05` Chain manager: remove_all_chains does the per-chain work once

## 2026-11-20: strand 01's start-failure fixes below: the crashed-jalv logging commit no longer adds the output thread's stop (now in 01), only the exit status log

- `0160304fa` jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv

## 2026-11-20: Tests robust in upstream's CI: geomspace compared with numpy to rounding

- `21832b687` tests: geomspace compared with numpy to rounding (numpy versions differ in the last bit)

## 2026-11-20: Tests robust in upstream's CI: the TTL info test skips where rdflib is stubbed

- `3aeab001d` tests: TTL info test skips where rdflib is stubbed

## 2026-11-20: the strand when the changelog started

26 commits on strand 05, written 2026-11-17 to 2026-11-18.

- **jalv:** started with the plugin's bundles only (`jalv -B`, also jalv.gtk3), with a fallback,
  logged warnings and how crashed or hung jalvs ended (`85f0f9228`, `373903e7a`, `d59304a16`,
  `573d51567`, `0160304fa`).
- **Engine stops:** in parallel, processes reaped with bounded timeouts, sfizz and Pure Data
  stopped before a load, sfizz and pexpect timings shortened, slow stops logged (`298c0fb91`,
  `9dec863d2`, `d2ed3ab2a`, `25fa6487f`, `7fd81f7f0`, `92ac62a37`).
- **Less work per load:** remove_all_chains once, events instead of polling, the LV2 port
  description cached per plugin (`b5b5e2e05`, `0eaf67804`, `3394eaff1`).
- **Start-up:** the lilv world built on first use, lazy imports (numpy, requests, rdflib), LV2 data
  loaded in the background after start-up, a lighter jackd scan (`5f19bffa1`, `e17f8c661`,
  `2c05fb940`, `1e8bc1f33`, `6cfedd7c6`, `0daa8f983`).
- **Engine output drained:** engines on a pty read all the time; VLC's output to /dev/null;
  alsa_in/alsa_out drained (`4cdaf47b3`, `8a7e43c50`, `fc1bfc045`). Docs:
  [performance-measurement.md](../performance-measurement.md).
