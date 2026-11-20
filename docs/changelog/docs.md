# Changelog: docs, shared docs and plans

What strand docs of `main` changes, newest entry first: the docs shared by all strands (logs, plans,
analyses, rebase notes). File-disjoint from the code strands. Marker `strand/docs`; this file is
the strand's last commit, with upstream's changelog commit below it (see
[README.md](README.md)).

## 2026-12-13: strand names without numbers (strand/upstream ... strand/docs), changelog files <name>.md

- `8c9ad4921` docs: strand names without numbers (strand/upstream ... strand/docs), changelog files <name>.md

## 2026-12-13: 10-docs is the last strand again (moved above 11-anton); upstream-candidates: the first-run fixes of zynthian_lv2 and zynthian_gui_config (2a01d3e9b folded in)

- `9723fe34d` docs: rebasing onto upstream: 10-docs is the last strand again (above 11-anton)

## 2026-12-13: docs: strand 11-anton, 09-devtools below 07-qt, strand order from history; a strand's docs stay in that strand; follow-up strands

- `098e9421c` docs: strand 11-anton, 09-devtools below 07-qt, strand order from history; a strand's docs stay in that strand; follow-up strands

## 2026-12-13: the OSC interface's UI_SCALE_* CUIAs (split by file from screen scaling); docs moved to their strands (a strand's docs stay in it): snapshot-plugin-state.md to 06, ui-reimplementation-plan.md and qt-cuia-plan.md to 07; dev's upstream candidates folded into docs: upstream candidates

- `b496b94bc` docs: OSC interface: the UI_SCALE_* CUIAs in the CUIA table

## 2026-12-03: notes of the testing rebases onto tomita 1132870f (2026-11-30), 314e5a05 (2026-12-01) and 001ee44d (2026-12-03), with the upstream changes

- `a65e40139` docs: rebase onto tomita 1132870f (2026-11-30, for testing), upstream changes
- `5be709ca2` docs: rebase onto tomita 314e5a05 (2026-12-01, for testing), upstream changes
- `cc36d2a32` docs: rebase onto tomita 001ee44d (2026-12-03, for testing), upstream changes

## 2026-11-29: strand 01 order rule in rebasing-onto-upstream.md; notes of the rebase onto tomita 93399851

- `400ed0cdc` docs: strand 01 order rule; rebase onto tomita 93399851 (notes, upstream changes)

## 2026-11-29: Rebase onto tomita e5403431: notes and upstream changes

- `45cebd136` docs: rebase onto tomita e5403431 (2026-11-29): conflicts in 01, 03 (ZS3 cursor taken upstream, a header), copyright of the shared modules, Qt MIDI learn follow-up, checks

## 2026-11-29: LV2 plugin state in snapshots; the strands: 02-tkfix retired (archive/tkfix-2026-11-28, its file kept here), 04-ctrldev and 08-dbm merged into 08-ctrldev

- `88b992e08` docs: LV2 plugin state in snapshots (format, ZS3 decision, jalv commands)
- `6a426eac6` docs: strands: 02-tkfix retired, 04-ctrldev and 08-dbm merged into 08-ctrldev

## 2026-11-28: docs: strand PRs (rebasing-onto-upstream, changelog README)

- `a694a6762` docs: strand PRs (tools/push-strands.sh, the fork's draft PRs per strand, their CI)

## 2026-11-28: docs: placement and rebase onto tomita 046817e4 (2026-11-28)

- `95e5a29e5` docs: placement and rebase onto tomita 046817e4 (2026-11-28): conflicts in 01, 02, 03, 05, 06 (keymap test taken upstream, mixer toggle guard, main-loop lock imports), Qt checks, tests

## 2026-11-28: docs: OSC interface: ZS3_DELETE in the CUIA table

- `52eb17029` docs: OSC interface: ZS3_DELETE in the CUIA table

## 2026-11-27: docs: rebase onto tomita 26c42c46 (2026-11-27b)

- `96d60e91a` docs: rebase onto tomita 26c42c46 (2026-11-27b): conflicts in 01, 03, 04, 05 (two-channel audio to MIDI, router-output fix, RLock), Qt follow-ups, checks

## 2026-11-27: rebase onto tomita 5b0b6966: notes and upstream changes (2026-11-27)

- `90d8a3679` docs: rebase onto tomita 5b0b6966 (2026-11-27): conflicts in 01, 03, 05, 06 (audio2midi, keymap state, LV2 scan, #1847), fixes, checks

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; the rebase notes and upstream's changes

- `1f961ebb7` docs: rebase onto tomita e2f423d3 (2026-11-26): one conflict in 05 (keymap screen state), fixes, checks

## 2026-11-26: docs: the DrivenByMoss drivers in architecture, the CUIA table regenerated (PATTERN_EDITOR_WINDOW for both UIs); strand 08-dbm in the strand table

- `df3779939` docs: architecture: the DrivenByMoss drivers; the CUIA table regenerated (PATTERN_EDITOR_WINDOW)
- `3f8f56089` docs: strand 08-dbm (strand table, changelog README)

## 2026-11-21: rebased onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, notes, architecture.md on the broker

- `f8ab0f124` docs: rebase onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, checks, tests

## 2026-11-21: docs: architecture.md on upstream's CC feedback broker keeping the callbacks (6f18babb)

- `973f099c9` docs: architecture: controller feedback through the CC feedback broker (upstream 6f18babb)

## 2026-11-20: rebase onto tomita 0c1098a6: notes (rebase-onto-tomita-2026-11-20c.md)

- `19f07384f` docs: rebase onto tomita 0c1098a6: two strand-01 fixes obsolete upstream, SysEx identity in the shared MIDI config module, checks, tests

## 2026-11-20: rebased onto tomita 88635347, with the jalv start-failure and Qt websocket branches integrated: notes and the Qt websocket status

- `c2cb2d701` docs: rebase onto tomita 88635347, with the jalv and Qt websocket integration: no conflicts, checks, tests
- `21b2db4f4` docs: tomita changes: the Qt UI has the websocket API now

## 2026-11-20: the changelog tools also remap docs/upstream-candidates.md

- `a71b4a899` docs: changelog tools: the remap also covers docs/upstream-candidates.md

## 2026-11-20: the strand when the changelog started

19 commits on strand 09, written 2026-11-03 to 2026-11-20.

- **Plans:** reimplementing the UI (Qt Quick with PySide6 decided), the CUIAs the Qt UI missed
  (done: all 126 in both UIs) (`f18406fc6`, `c8f5a2573`, `62ba6ff0e`, `13e3e2f5d`). Docs:
  [ui-reimplementation-plan.md](../ui-reimplementation-plan.md),
  [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Analyses:** architecture, multi-zynthian and Ableton Link, the OSC interface, zynthian widgets
  of LV2 plugins (`256ec1b5a`, `6df677929`, `b69ce59a9`, `6e8d81836`). Docs:
  [architecture.md](../architecture.md), [multi-zynthian-and-link.md](../multi-zynthian-and-link.md),
  [osc-interface.md](../osc-interface.md).
- **Rebasing onto upstream:** the procedure, the check for upstream changes lost in moved code, the
  feature strands and their scripts, the changelogs; the notes of the rebases onto tomita
  (`3a51e0d9f`, `94d19281a`, `fe1c7e5b3`, `1f6197370`, `dd29c4cdf`). Docs:
  [rebasing-onto-upstream.md](../rebasing-onto-upstream.md),
  [rebase-onto-tomita-2026-11-20.md](../rebase-onto-tomita-2026-11-20.md).
- **Upstream candidates:** the living list of what we could offer upstream and its state
  (`d2d42802f`). Docs: [upstream-candidates.md](../upstream-candidates.md).
