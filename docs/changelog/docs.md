# Changelog: docs, shared docs and plans

What strand docs of `main` changes, newest entry first: the docs shared by all strands (logs, plans,
analyses, rebase notes). File-disjoint from the code strands. Since 2026-12-15 docs is the branch
`docs`, which keeps the full history and is never rewritten (entries are new commits); main
carries it as one snapshot commit at its top (`strand/docs`, "docs: snapshot of the docs
branch"), see [README.md](README.md). Hashes here name commits of main or of this branch.

## 2026-12-22: placed from dev (phase 2 of the 2026-12-22 tomita rebase): upstream-candidates rows of the placed fixes, upstream-relevance.md (a living doc), dev-integrate.sh and zyncoder's branches in the rebasing guide

- `afb5cef34` docs: upstream candidates: chain controllers lost on remove is PR #636
- `2c3ab91f2` docs: upstream relevance of the strand-upstream fixes on a stock ZynthianOS (triage, status)
- `50294071a` docs: upstream-relevance.md is a living doc (docs branch, hashes remapped like upstream-candidates.md)
- `08cd97865` docs: the forks' branch nura is ease now (zyncoder, zynthian-webconf)
- `712dbc5b3` dev-integrate.sh: feature branches onto dev with their name kept (git notes features)
- `c2ffd6e66` dev-integrate.sh: feature markers (feature/NAME branches) instead of git notes
- `3649c8f37` docs: upstream candidates from Pyright's possibly-unbound findings (7 fixes)
- `17ef091cd` docs: upstream candidates: a new ZS3 after clean all; drivers' JACK clients cancelled inside Python
- `7f987a98b` docs: upstream candidates, five zynseq fixes and a stutter bug
- `c71a92410` docs: upstream candidates, zynseq fixes round 2
- `63f420b18` docs: upstream candidates, zynsmf tempo without BBT
- `95b9e7731` docs: rebasing: zyncoder's testing and ease branches move with dev and main
- `09bbbd7aa` docs: upstream-candidates: chain import gives each imported chain its own id
- `d8c7570bb` docs: upstream candidates: the snapshot merge's routing references and orphan ZS3 chains, sidechain outputs to removed processors
- `39d2d7211` docs: upstream candidates: the Midi Through filter under PipeWire and jackd -X seq

## 2026-12-18: notes of the rebase onto tomita 9c0ac559 and the placement of the upstream strand's commits (2026-12-18)

- `24646305b` docs: notes of the rebase onto tomita 9c0ac559 and the placement of the upstream strand's commits (2026-12-18)

## 2026-12-18: upstream candidates: the zynseq fixes placed into strand upstream (JSON getters, playing list lock, phrase children, pipewire-jack nframes); ZynthianOS check of strand upstream in rebasing-onto-upstream.md

- `252a05d3e` docs: upstream candidates: zynseq JSON getters race, on the #619 branch
- `7b5ad32dd` docs: upstream candidates: the zynseq playing list race, waiting phrase children, pipewire-jack nframes
- `6200b489f` docs: upstream candidates: the placed zynseq fixes (JSON getters, playing list lock, phrase children)
- `651bdfeaa` rebasing-onto-upstream.md: strand upstream's suite also in a ZynthianOS overlay, once per placement round

## 2026-12-17: notes of the rebase onto tomita af039ebc and the placement (2026-12-17)

- `666478e54` docs: notes of the rebase onto tomita af039ebc and the placement of dev's commits (2026-12-17)

## 2026-12-17: upstream candidates of the placed commits (bank labels, value followers, Engine channel, PipeWire, JACK names, sidebar CUIAs, audio player seek)

- `ee1d766de` docs: upstream candidate, bank labels without lv2:appliesTo
- `22b416c08` docs: upstream candidate, value followers for LV2 controls
- `3cb5deb29` docs: the Engine channel controller, user note and upstream candidate
- `f6d3af3a2` docs: upstream candidate, zyncoder's zmop_set_midi_chan() doesn't undo a channel translation
- `8d0e9baa6` docs/upstream-candidates: PipeWire L/R swap, late ports after snapshot load
- `5e287b578` docs/upstream-candidates: jalv JACK names under PipeWire (pw- placeholder, allocation)
- `ba1224d27` docs: upstream candidates: the chain control sidebar CUIAs, widgets without the controller column
- `dd42cd3b6` docs: upstream candidates: the audio player's lost seek after load

## 2026-12-15: docs is a branch that keeps its history (never rewritten): entries here, in upstream.md, tkfix.md and upstream-candidates.md and their hash remaps are new commits; main has it as a snapshot commit at its top (regenerated when the branch changes); the qt plans' hunks of the CUIA table and Nura packaging commits moved to strand qt; the code strands squashed into chunks (the old commits at the tags orig/<strand>-2026-12-15 in the backup repository; the hashes here name their chunks); rebased onto tomita 1c11b55a4: rebase-onto-tomita-2026-12-15.md, upstream-tomita-changes-2026-12-15.md

## 2026-12-15: Rebasing onto upstream: upstream picks between rebases

- `facfe97d9` docs: rebasing onto upstream: upstream picks between rebases (cherry-pick -x, bottom of strand upstream, dropped at the next rebase)

## 2026-12-13: strand names without numbers (strand/upstream ... strand/docs), changelog files <name>.md

- `57e8dcb04` docs: strand names without numbers (strand/upstream ... strand/docs), changelog files <name>.md

## 2026-12-13: 10-docs is the last strand again (moved above 11-anton); upstream-candidates: the first-run fixes of zynthian_lv2 and zynthian_gui_config (2a01d3e9b folded in)

- `979118657` docs: rebasing onto upstream: 10-docs is the last strand again (above 11-anton)

## 2026-12-13: docs: strand 11-anton, 09-devtools below 07-qt, strand order from history; a strand's docs stay in that strand; follow-up strands

- `088a3f26d` docs: strand 11-anton, 09-devtools below 07-qt, strand order from history; a strand's docs stay in that strand; follow-up strands

## 2026-12-13: the OSC interface's UI_SCALE_* CUIAs (split by file from screen scaling); docs moved to their strands (a strand's docs stay in it): snapshot-plugin-state.md to 06, ui-reimplementation-plan.md and qt-cuia-plan.md to 07; dev's upstream candidates folded into docs: upstream candidates

- `4e2ed9125` docs: OSC interface: the UI_SCALE_* CUIAs in the CUIA table

## 2026-12-03: notes of the testing rebases onto tomita 1132870f (2026-11-30), 314e5a05 (2026-12-01) and 001ee44d (2026-12-03), with the upstream changes

- `6037f682e` docs: rebase onto tomita 1132870f (2026-11-30, for testing), upstream changes
- `185152e56` docs: rebase onto tomita 314e5a05 (2026-12-01, for testing), upstream changes
- `783bb7ce3` docs: rebase onto tomita 001ee44d (2026-12-03, for testing), upstream changes

## 2026-11-29: strand 01 order rule in rebasing-onto-upstream.md; notes of the rebase onto tomita 93399851

- `b51225d1f` docs: strand 01 order rule; rebase onto tomita 93399851 (notes, upstream changes)

## 2026-11-29: Rebase onto tomita e5403431: notes and upstream changes

- `30780c869` docs: rebase onto tomita e5403431 (2026-11-29): conflicts in 01, 03 (ZS3 cursor taken upstream, a header), copyright of the shared modules, Qt MIDI learn follow-up, checks

## 2026-11-29: LV2 plugin state in snapshots; the strands: 02-tkfix retired (archive/tkfix-2026-11-28, its file kept here), 04-ctrldev and 08-dbm merged into 08-ctrldev

- `4bac00e43` docs: LV2 plugin state in snapshots (format, ZS3 decision, jalv commands)
- `e618b1a88` docs: strands: 02-tkfix retired, 04-ctrldev and 08-dbm merged into 08-ctrldev

## 2026-11-28: docs: strand PRs (rebasing-onto-upstream, changelog README)

- `d01ee69fb` docs: strand PRs (tools/push-strands.sh, the fork's draft PRs per strand, their CI)

## 2026-11-28: docs: placement and rebase onto tomita 046817e4 (2026-11-28)

- `7a3b8724b` docs: placement and rebase onto tomita 046817e4 (2026-11-28): conflicts in 01, 02, 03, 05, 06 (keymap test taken upstream, mixer toggle guard, main-loop lock imports), Qt checks, tests

## 2026-11-28: docs: OSC interface: ZS3_DELETE in the CUIA table

- `1508fdaf0` docs: OSC interface: ZS3_DELETE in the CUIA table

## 2026-11-27: docs: rebase onto tomita 26c42c46 (2026-11-27b)

- `272205f91` docs: rebase onto tomita 26c42c46 (2026-11-27b): conflicts in 01, 03, 04, 05 (two-channel audio to MIDI, router-output fix, RLock), Qt follow-ups, checks

## 2026-11-27: rebase onto tomita 5b0b6966: notes and upstream changes (2026-11-27)

- `90243d445` docs: rebase onto tomita 5b0b6966 (2026-11-27): conflicts in 01, 03, 05, 06 (audio2midi, keymap state, LV2 scan, #1847), fixes, checks

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; the rebase notes and upstream's changes

- `3fca0c6ee` docs: rebase onto tomita e2f423d3 (2026-11-26): one conflict in 05 (keymap screen state), fixes, checks

## 2026-11-26: docs: the DrivenByMoss drivers in architecture, the CUIA table regenerated (PATTERN_EDITOR_WINDOW for both UIs); strand 08-dbm in the strand table

- `f95f6480c` docs: architecture: the DrivenByMoss drivers; the CUIA table regenerated (PATTERN_EDITOR_WINDOW)
- `560a276ab` docs: strand 08-dbm (strand table, changelog README)

## 2026-11-21: rebased onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, notes, architecture.md on the broker

- `af8052b4d` docs: rebase onto tomita 3dbab929 with the 2026-11-21 integration: no conflicts, checks, tests

## 2026-11-21: docs: architecture.md on upstream's CC feedback broker keeping the callbacks (6f18babb)

- `a712bb49c` docs: architecture: controller feedback through the CC feedback broker (upstream 6f18babb)

## 2026-11-20: rebase onto tomita 0c1098a6: notes (rebase-onto-tomita-2026-11-20c.md)

- `5b7ec723f` docs: rebase onto tomita 0c1098a6: two strand-01 fixes obsolete upstream, SysEx identity in the shared MIDI config module, checks, tests

## 2026-11-20: rebased onto tomita 88635347, with the jalv start-failure and Qt websocket branches integrated: notes and the Qt websocket status

- `0fd4f3cde` docs: rebase onto tomita 88635347, with the jalv and Qt websocket integration: no conflicts, checks, tests
- `653247f2b` docs: tomita changes: the Qt UI has the websocket API now

## 2026-11-20: the changelog tools also remap docs/upstream-candidates.md

- `034e15027` docs: changelog tools: the remap also covers docs/upstream-candidates.md

## 2026-11-20: the strand when the changelog started

19 commits on strand 09, written 2026-11-03 to 2026-11-20.

- **Plans:** reimplementing the UI (Qt Quick with PySide6 decided), the CUIAs the Qt UI missed
  (done: all 126 in both UIs) (`dd362511f`, `dd362511f`, `4b9b3096f`, `5ffd25496`). Docs:
  [ui-reimplementation-plan.md](../ui-reimplementation-plan.md),
  [qt-cuia-plan.md](../qt-cuia-plan.md).
- **Analyses:** architecture, multi-zynthian and Ableton Link, the OSC interface, zynthian widgets
  of LV2 plugins (`2b0edacda`, `427ed4871`, `839a244b7`, `01e0fad0a`). Docs:
  [architecture.md](../architecture.md), [multi-zynthian-and-link.md](../multi-zynthian-and-link.md),
  [osc-interface.md](../osc-interface.md).
- **Rebasing onto upstream:** the procedure, the check for upstream changes lost in moved code, the
  feature strands and their scripts, the changelogs; the notes of the rebases onto tomita
  (`0429e052f`, `8d192ce06`, `68bef3b66`, `beca8093a`, `ae77bce76`). Docs:
  [rebasing-onto-upstream.md](../rebasing-onto-upstream.md),
  [rebase-onto-tomita-2026-11-20.md](../rebase-onto-tomita-2026-11-20.md).
- **Upstream candidates:** the living list of what we could offer upstream and its state
  (`2ce5c732b`). Docs: [upstream-candidates.md](../upstream-candidates.md).
