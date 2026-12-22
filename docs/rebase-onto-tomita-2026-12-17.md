# Rebase onto origin/tomita af039ebc and placement of dev's commits (2026-12-17)

`main` 591ae777c (tomita 1c11b55a4) rebased onto `origin/tomita` af039ebc2: 6 upstream commits, 14
files, +2184/−93 (docs/upstream-tomita-changes-2026-12-17.md). Then dev's 93 unsorted commits (dev
390c168f9) and 3 touch keypad LED fixes from the earlier Nura/Arch tomita patch series were placed
into the strands (not squashed: every commit stays a commit). Work in a separate clone; the plan,
the classification table and the issues log are in zynthian-stuff `results/2026-12-17-placement/`.
Rules: rebasing-onto-upstream.md "Strands".

Backups (tags in the backup repository, not here): `backup/main-2026-12-17-pre-rebase` (591ae777c),
`backup/dev-2026-12-17-pre-rebase` (390c168f9), `backup/devtools-2026-12-17-pre-rebase`
(2570902c8), `backup/docs-2026-12-17-pre-rebase` (26f9f619b).

## The rebase

The recipe of rebasing-onto-upstream.md (a devtools snapshot on af039ebc2, the code strands onto it
with `--update-refs`, a docs snapshot). Conflicts, all from upstream's af039ebc2 ("Restart jalv
automatically after a crash, fix busy loop when it dies"), which reworked the jalv output loops:

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| upstream | jalv engine: a jalv that exits or hangs at start fails the engine start | `proc_get_output()`'s EOF handling (upstream: log and break; ours: `EOFError` with jalv's last error), the threading import | ours in `proc_get_output()` (a jalv that ends before its prompt still fails the start, our `proc_start_cleanup()` logs the exit code); `RLock` and `Timer` imported |
| upstream | jalv engine: the output thread stops when jalv ends (63f8fee9a) | the poll thread's EOF | upstream's (log, `restart_proc()`); our commit keeps only its test: now "tests: jalv's output thread ends when jalv ends" |
| upstream | zynthian_lv2: test_lv2_plugin() returns when jalv ends before its prompt (07368a662) | the same fix | upstream's; now "tests: test_lv2_plugin() returns when jalv crashes before its prompt" |
| loadopt | Engines: jalv with its bundles only (-B), faster and bounded stops | `stop()`, the broken-pipe path, the poll thread's EOF, `lv2_remove_bank()` (upstream's d15a4e76) | our bounded `stop()` inside upstream's `restart_lock`; broken pipe: our end log, then upstream's `restart_proc()`; poll thread: our wait and `log_jalv_end()` (with the plugin), then upstream's `restart_proc()`; upstream's `lv2_remove_bank()` with our `lv2_remove_empty_user_bundle()` before its return |
| loadopt | Snapshots save the LV2 state of plugins | the threading import | `Condition, Event, RLock, Thread, Timer` |

On dev (moved before the placement): jalv's timed automation (`a8160cd6e`) added
`timed_automation_release()` to `stop()`: added to the merged `stop()`. The upstream-candidates.md
conflicts of dev's docs commits (context hashes) were resolved hash-insensitively (both sides
remapped, then merged).

The two reworded upstream commits are mapped explicitly in the living docs
(`CHANGELOG_MAP`, zynthian-stuff `results/2026-12-17-placement/rebase-map.txt`). Upstream's
`log_proc_exit()` has no caller here now (our two log calls replace it).

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 1c11b55a4 origin/tomita <code top>`: 2 lost, 1 changed, 36
kept; `lostcheck.sh`: 5 of af039ebc2's lines missing. All in `zynthian_engine_jalv.py` and all the
resolutions above (the `log_proc_exit()` calls, the old `stop()` body, the import line).

## The placement

| Strand | New commits | What |
|---|---:|---|
| devtools | 10 (branch devtools, + its changelog commit) | Arch VM tools: run_qemu.sh --desktop, qemu_setup.sh --desktop, qemu_compare.sh on Arch, vm_new.sh ports, vm_base.sh's Nura refresh, qemu-testing.md. Folded into the new bottom snapshot (no update commit) |
| upstream | 9 | touch keypad LEDs (3), the audio player's lost seek after load, late PipeWire ports, chain control's sidebar CUIAs, LV2 bank labels, widgets without the controller column (Tk); a test fixture fix for upstream's crash restart (below). Ordered by the age of the fixed upstream code |
| port | 1 | autoconnect pairs audio ports in registration order (an upstream candidate; it builds on port's autoconnect changes) |
| loadopt | 2 | the test of the LV2 bank label fix (in loadopt's test_lv2_preset_refresh.py); a test fixture fix for upstream's crash restart (below) |
| qt | 18 | Qt UI fixes (keypad toggle, Slate, SnapAxis), GC in the GUI thread, the Grid's shared row, timed modulation and jalv's timed automation (zyntpi), jalv value followers, Engine channel and JACK names (upstream candidates that build on qt's jalv changes), widgets without the controller column (Qt), qt-theme-development.md |
| ctrldev | 5 | DrivenByMoss host pages in Grid mode, a press selects its cell, the JAM end-to-end test |
| anton | 40 | value texts, momentary pads, Mini presets (API 11, 12), timestamped lanes (13, 14), detail pages and live colours (15, 16), API 17, a newer libanton; their Grid and Qt parts and docs |
| docs | 8 + 3 (branch docs) | upstream candidates rows; a status update of the placed rows and the keypad LED rows; this file and the upstream changes |

Split by file: c9fa3a59f (code: upstream; test: loadopt), 39facb7d0 (modulation.md: qt;
anton-engine.md: anton), 1d081d1a5 (Tk: upstream; Qt: qt). Claude-Session trailers removed.
Left on dev (8): the DrivenByMoss host page commits that need the anton strand's Grid features (Mini
sections, live colours and detail pages, the Grid 4x2 layout, context buttons): a ctrldev
follow-up after anton is a decision still open.

## Follow-ups found by the tests

- The tests' bare jalv engines (built with `__new__`) lacked upstream's new constructor attributes
  `restart_lock` and `restart_times`: the output thread died with an AttributeError at jalv's end
  (thread exception warnings) and test_jalv_poll_thread's restart after a broken pipe failed. Two
  test commits: "tests: the bare jalv engines get the restart lock of upstream's crash restart"
  (upstream, right after the jalv UTF-8 commit whose test files it changes) and "tests: jalv's
  output thread tests with upstream's crash restart" (loadopt).
- "Autoconnect: route ports that appear late" (strand upstream) used `monotonic` without importing
  it (on main loadopt's jalv chunk imports it): the import added to the commit; the loadopt chunk's
  import line conflict resolved as `from threading import Thread, Event` below
  `from time import sleep, monotonic`.

## Tests

Arch test VMs, 4 vCPUs. New main: default 2528 passed (5 skipped, 30 xfailed), gui 2532, native
402: all green. New dev: gui 2533, native 402; default hung once in
`tests/native/zynseq/test_ext_clock.py` (the xrun tests; the main thread waiting for the GIL after
a cffi call, pytest-timeout's thread method didn't end it), the rerun passed: 2529 passed. Strand
tops (default): upstream 1214 passed (after the fixes above; before: the 2 autoconnect tests failed
on the missing import), loadopt 1501, qt 2288, ctrldev 2340. Qt UI of the new dev in an Arch
overlay (sync_ui.sh -R): up on the mixer, no traceback.
