# Changelog: 10-docs, shared docs and plans

What strand 10 of `main` changes, newest entry first: the docs shared by all strands (logs, plans,
analyses, rebase notes). File-disjoint from the code strands. Marker `strand/10-docs`; this file is
the strand's last commit, with 01-upstream's changelog commit below it (see
[README.md](README.md)).

## 2026-12-03: notes of the testing rebases onto tomita 1132870f (2026-11-30), 314e5a05 (2026-12-01) and 001ee44d (2026-12-03), with the upstream changes

- `1f44b87a4` docs: rebase onto tomita 1132870f (2026-11-30, for testing), upstream changes
- `8b1d81214` docs: rebase onto tomita 314e5a05 (2026-12-01, for testing), upstream changes
- `298961cf5` docs: rebase onto tomita 001ee44d (2026-12-03, for testing), upstream changes

## 2026-11-29: strand 01 order rule in rebasing-onto-upstream.md; notes of the rebase onto tomita 93399851

- `0f9db194f` docs: strand 01 order rule; rebase onto tomita 93399851 (notes, upstream changes)

## 2026-11-29: Rebase onto tomita e5403431: notes and upstream changes

- `9b9afc1c0` docs: rebase onto tomita e5403431 (2026-11-29): conflicts in 01, 03 (ZS3 cursor taken upstream, a header), copyright of the shared modules, Qt MIDI learn follow-up, checks

## 2026-11-29: LV2 plugin state in snapshots; the strands: 02-tkfix retired (archive/tkfix-2026-11-28, its file kept here), 04-ctrldev and 08-dbm merged into 08-ctrldev

- `4e32d7e4f` docs: LV2 plugin state in snapshots (format, ZS3 decision, jalv commands)
- `7d982ed9c` docs: strands: 02-tkfix retired, 04-ctrldev and 08-dbm merged into 08-ctrldev

## 2026-11-28: docs: strand PRs (rebasing-onto-upstream, changelog README)

- `1934e5542` docs: strand PRs (tools/push-strands.sh, the fork's draft PRs per strand, their CI)

## 2026-11-28: docs: placement and rebase onto tomita 046817e4 (2026-11-28)

- `eac481b4e` docs: placement and rebase onto tomita 046817e4 (2026-11-28): conflicts in 01, 02, 03, 05, 06 (keymap test taken upstream, mixer toggle guard, main-loop lock imports), Qt checks, tests

## 2026-11-28: docs: OSC interface: ZS3_DELETE in the CUIA table

- `1b16c452b` docs: OSC interface: ZS3_DELETE in the CUIA table

## 2026-11-27: docs: rebase onto tomita 26c42c46 (2026-11-27b)

- `904373ab1` docs: rebase onto tomita 26c42c46 (2026-11-27b): conflicts in 01, 03, 04, 05 (two-channel audio to MIDI, router-output fix, RLock), Qt follow-ups, checks

## 2026-11-27: rebase onto tomita 5b0b6966: notes and upstream changes (2026-11-27)

- `e11ef2317` docs: rebase onto tomita 5b0b6966 (2026-11-27): conflicts in 01, 03, 05, 06 (audio2midi, keymap state, LV2 scan, #1847), fixes, checks

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; the rebase notes and upstream's changes

- `d888b3a33` docs: rebase onto tomita e2f423d3 (2026-11-26): one conflict in 05 (keymap screen state), fixes, checks

## 2026-11-26: docs: the DrivenByMoss drivers in architecture, the CUIA table regenerated (PATTERN_EDITOR_WINDOW for both UIs); strand 08-dbm in the strand table

- `10431b687` docs: architecture: the DrivenByMoss drivers; the CUIA table regenerated (PATTERN_EDITOR_WINDOW)
- `653ff72b0` docs: strand 08-dbm (strand table, changelog README)

## 2026-11-21: rebased onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, notes, architecture.md on the broker

- `939ce03bb` docs: rebase onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, checks, tests

## 2026-11-21: docs: architecture.md on upstream's CC feedback broker keeping the callbacks (6f18babb)

- `1c5cc644e` docs: architecture: controller feedback through the CC feedback broker (upstream 6f18babb)

## 2026-11-20: rebase onto tomita 0c1098a6: notes (rebase-onto-tomita-2026-11-20c.md)

- `5959b699e` docs: rebase onto tomita 0c1098a6: two strand-01 fixes obsolete upstream, SysEx identity in the shared MIDI config module, checks, tests

## 2026-11-20: rebased onto tomita 88635347, with the jalv start-failure and Qt websocket branches integrated: notes and the Qt websocket status

- `6729a1661` docs: rebase onto tomita 88635347, with the jalv and Qt websocket integration: no conflicts, checks, tests
- `337fcda6e` docs: tomita changes: the Qt UI has the websocket API now

## 2026-11-20: the changelog tools also remap docs/upstream-candidates.md

- `2fbfd71c0` docs: changelog tools: the remap also covers docs/upstream-candidates.md

## 2026-11-20: the strand when the changelog started

19 commits on strand 09, written 2026-11-03 to 2026-11-20.

- **Plans:** reimplementing the UI (Qt Quick with PySide6 decided), the CUIAs the Qt UI missed
  (done: all 126 in both UIs) (`4cd660cc0`, `9992e5684`, `20c89ac75`, `16244c047`). Docs:
  [ui-reimplementation-plan.md](../ui-reimplementation-plan.md),
  [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Analyses:** architecture, multi-zynthian and Ableton Link, the OSC interface, zynthian widgets
  of LV2 plugins (`3fc45427d`, `71b993b6e`, `ae9f01ab1`, `d12d5323c`). Docs:
  [architecture.md](../architecture.md), [multi-zynthian-and-link.md](../multi-zynthian-and-link.md),
  [osc-interface.md](../osc-interface.md).
- **Rebasing onto upstream:** the procedure, the check for upstream changes lost in moved code, the
  feature strands and their scripts, the changelogs; the notes of the rebases onto tomita
  (`17509dcb9`, `6d4bd8280`, `6b601163b`, `9e21f2790`, `be0e4e710`). Docs:
  [rebasing-onto-upstream.md](../rebasing-onto-upstream.md),
  [rebase-onto-tomita-2026-11-20.md](../rebase-onto-tomita-2026-11-20.md).
- **Upstream candidates:** the living list of what we could offer upstream and its state
  (`b3cbc9342`). Docs: [upstream-candidates.md](../upstream-candidates.md).
