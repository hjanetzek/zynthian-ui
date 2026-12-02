# Rebase of main onto origin/tomita 001ee44d, for testing (2026-12-03)

`main` 7bd7999d3 (tomita 314e5a050 + 8 strands + 29 unplaced commits) rebased onto `origin/tomita`
001ee44dc: 8 upstream commits, 10 files, +218/−64 (docs/upstream-tomita-changes-2026-12-03.md).
Basis: docs/rebase-onto-tomita-2026-12-01.md. Procedure: docs/rebasing-onto-upstream.md, on the
branch `rebase-tomita-2026-12-03` in its own worktree (`zynthian-ui-rebase`). Backup tag:
`backup/main-pre-rebase-2026-12-03` = 7bd7999d3.

A rebase for testing, as those of 2026-11-30 and 2026-12-01: the 29 unplaced commits of main
(among them the second "docs: upstream candidates" commit and its fixup, the enterprise theme, the
Qt follow-ups, the ZynthianOS switch script, the Tk main menu fix) stay on top in their order, the
new follow-ups and these notes after them, unplaced too.

## Steps

1. `main` was still 7bd7999d3. `packaged` (b2b4a3cba) and `archive/tkfix-2026-11-28` are outside
   main's history: not moved; nor are the other sessions' worktree branches (`enterprise-lcars`,
   `electra-ui`, `qt-widget-shim`, the two `fix/*` PR branches).
2. `git -c rerere.enabled=false rebase --update-refs origin/tomita`: 627 commits, none dropped,
   six conflicts (below), the 8 markers moved.
3. The upstream commits' impact (docs/upstream-tomita-changes-2026-12-03.md), the lost-upstream
   check, the follow-ups on top.
4. Changelogs: not updated, as on 2026-11-30 and 2026-12-01 (`strand-changelog.sh` stops at the
   second upstream-candidates commit until it is sorted). Entries to add once the commits are
   placed: 01 (the escape sequence commit reduced to the sfz block and reworded; the notAutomatic
   commit next to upstream's trigger conditions), 06 (the jalv imports next to upstream's trigger
   queue; upstream's preset refresh adapted to the lazy world, if the follow-up goes there).

## Conflicts, by strand

Six, resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 01 | "Fix invalid escape sequences in string literals" | `zynthian_engine_setbfree.py`: upstream 001ee44d made both regexes raw strings, ours doubled the backslashes of the first; `zynthian_config.py` merged identical (066ba51f) | upstream's setbfree; the commit keeps only the sfz block: upstream 001ee44d doubled the backslashes of the comment regex inside the disabled `'''` block, but the block still warned (`\s` in the opcode regex). `r'''` and the comment regex's original text (with `r'''` the doubled backslashes would change it), reworded "zynthian_engine_sfz: no escape warning from the disabled opcode code" (dd0516652) |
| 01 | "jalv engine: a jalv that exits or hangs at start fails the engine start" | `zynthian_engine_jalv.py` imports: upstream 4a774b18 added `Condition` and `deque`, ours `Timer` | both (672873468) |
| 01 | "LV2: controllers of pprops:notAutomatic ports aren't saved or restored" | `zynthian_controller.get_state()` and `zynthian_processor.set_state()`: upstream 4a774b18 skips trigger values in the same places | both conditions: `get_state` skips triggers, then not-automatic controllers; `set_state` restores a value only for a controller that is neither (aa32ad9fa, the 01 top). The jalv engine sets `not_automatic` after making the controller, so the new trigger branch has it too |
| 06 | "jalv engine: start jalv with the plugin's bundles only (jalv -B)" | the imports (`run`, `DEVNULL`) | both (67d8a53e6) |
| 06 | "jalv engine: log how crashed or hung jalvs ended; no spinning on a dead jalv" | the imports (`TimeoutExpired`) | both (80e40e015) |
| 06 | "Snapshots save the LV2 state of plugins that have one" | the imports (`Event`) | both (f48a8acab) |

`zynthian_lv2.py` (upstream 2d989da2, strand 06's lazy world, caches and change detection, the
plugin-state commit's `plugin_has_state`) didn't conflict: upstream added one function at the end
of the preset section. But it doesn't work with strand 06 (below).

## Upstream's dynamic LV2 presets and strand 06

Upstream 2d989da2 adds `zynthian_lv2.refresh_plugin_presets_cache(plugin_url, plugin_name)`,
called by the jalv engine's `load_preset_info()` after jalv started the plugin: when one of the
plugin's data files (`get_plugin_data_signature`) is newer than its presets cache file, reload the
LV2 data (`init_lilv()`) and regenerate the cache. For plugins that rewrite their presets when
instantiated; `check_lv2_changes()` (LV2_PATH folders and the stamp file) doesn't see that.

With strand 06 it failed silently: it starts with `if world is None: init_lilv()`, but strand 06's
lazy world keeps the world in `_world` and serves `zynthian_lv2.world` through a module
`__getattr__`, which only code outside the module reaches. Inside, `world` is a NameError, at every
jalv engine start, caught by `load_preset_info()` and logged as "Can't refresh presets cache"; the
refresh never ran. Follow-up c5dade920 "LV2: upstream's dynamic preset refresh with the lazy lilv
world":

- `get_world()`: the engine start has built the world already (ports, `plugin_has_state`), no
  extra load.
- The presets' data files are checked too (`get_plugin_presets_data_signature`: the
  `rdfs:seeAlso` of each `pset:Preset` that applies to the plugin, from the manifests, no data
  loaded). Bundles declare their presets in the manifest and keep them in their own files (the LV2
  convention), which aren't data files of the plugin: upstream's check missed a rewritten
  presets.ttl there.
- The LV2 data is reloaded only when a file changed after the current data was loaded
  (`lv2_load_time_ns`, set in `_init_lilv`, 2 s margin); a missing cache (a plugin's first use) is
  made from the loaded data. Upstream's code reloaded all LV2 data for every missing cache.
- The caches: `init_lilv()` clears the ports, bundles and widget caches and bumps
  `lv2_generation` as before; the per-plugin presets cache file is rewritten; the plugin info
  cache (engine list) is keyed by the data signature and follows by itself at its next use.
- The UIs: the engine reads the new cache right after; the Tk and Qt bank/preset screens read
  the engine's lists (`processor.get_bank_list()` / `load_preset_list()`) when they are filled.
  No signal needed, as upstream's refresh only runs at the engine start.

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 314e5a050 001ee44dc <top>`: 0 lost, 0 partly lost. To check
(5 hunks), all intended:

- reverted + re-added, 001ee44d `zynthian_engine_sfz.py:352`: the comment regex in the disabled
  block, its original text back with the block's `r'''` (01, above).
- changed, 4a774b18 `zynthian_engine_jalv.py:34-35` (the imports) and
  `zynthian_processor.py:924-925` (the `set_state` condition): "upstream's edit is there".
- changed, 2d989da2 `zynthian_lv2.py` (`refresh_plugin_presets_cache`): the follow-up above.

Arrived 3 lines, kept 26 hunks, 2 format-only. Nothing in code that our strand 05 moved out of Tk
files: none of the 8 commits touches such code (the mixer's `draw_fader_text` stays in Tk).

## Follow-ups (on top, unplaced)

| Commit | Strand (suggested) | What | Test |
|---|---|---|---|
| c814f3b27 "Tk mixer: the strip label when the description has no bank and preset parts" (the unplaced 1cf95df7c of 2026-12-01, amended) | 01 (upstream candidate) | upstream c91ff4ed fixed the one-part case itself (`len(desc_parts) >= 2`), but reads `desc_parts[2]` with two parts (no title, a processor without name); our padding stays, the message says so | `test_mixer_fader_text.py`: a case for the nameless processor added (fails without the padding) |
| c5dade920 "LV2: upstream's dynamic preset refresh with the lazy lilv world" | 06 | see above | `tests/integration/test_lv2_preset_refresh.py` (missing cache, unchanged, the presets' file rewritten: one reload and regeneration) |
| 6ff3a1957 "tests: no SyntaxWarning in any module; pytest no longer hides them" | 01 (with the sfz commit; fails on tomita alone, the sfz block warns) | no module of the tree (zyngui, zynqt, zyngine, zynconf, tools, tests, lv2) compiles with a SyntaxWarning: nothing of ours to fix. The `ignore::SyntaxWarning` filter in `pyproject.toml` dropped, tests/README.md item 10 fixed | `tests/architecture/test_syntax_warnings.py` |
| 3c88a1a80 "Control grid: a press fires LV2 triggers without ticks (upstream 4a774b18)" | 05 | upstream's nudge triggers (−1/0/+1) have no labels, so no ticks; the shared grid fired triggers through their ticks only: pressing did nothing. Fires the maximum, as Tk's controller widget; turning stays `zctrl.nudge()` (fires up or down) | `test_press_fires_triggers_without_ticks` |

Strand 01 order (docs/rebasing-onto-upstream.md, "Order inside 01"), when the commits are placed:
the sfz commit now fixes code upstream changed on 2026-12-02 (001ee44d): it goes right on tomita,
with the SyntaxWarning test after it.

## Checks

- Markers after the rebase: 01 aa32ad9fa, 03 e4736ec40, 05 d6f18e013, 06 940ac5372, 07 094df3916,
  08 569419588, 09 41ec20a49, 10 29cfc226a (unchanged by the follow-ups, which sit above).
- `strand-check.sh origin/tomita strand/10-docs <markers>`: ok (01: 73 commits; 03: 46; 05: 53;
  06: 31; 07: 286; 08: 14; 09: 47; 10: 40). Above 10: the 29 unplaced commits, the 3 new
  follow-ups (the mixer one amended in place), these notes.
- No Claude-Session lines in 01; 01 sits directly on tomita 001ee44d.
- `ruff check --select F` (by file, rule and message) against main 7bd7999d3: 720 → 720, no
  difference.
- The host had OpenGL (render node present).
- Tests in a test VM of its own (`/mnt/ssd860/qemu/rebase-1203-test`, port 2292, a fresh disk
  from the image, deleted afterwards): `run default` at the 01 top: 1152 passed, 5 skipped,
  30 xfailed; at the 06 top: 1342 passed, 6 skipped, 30 xfailed. `run all` at the top (the
  follow-ups; these notes add only docs): default 1668 passed, 42 skipped, 30 xfailed; gui 1672
  passed, 38 skipped, 30 xfailed; native 375 passed, 17 xfailed. With the SyntaxWarning filter
  gone, the remaining two pytest warnings are moderngl_window's `import glm` deprecation and the
  collection warning for `tests/jacktest.py`'s `TestClient` (both older).
- Qt UI in a compare pair of its own (`/mnt/ssd860/qemu/rebase-1203-compare`, SSH 2296/2297,
  webconf 8196/8197, websocket 8444/8445, fresh disks, deleted afterwards), the branch synced
  with `sync_ui.sh -V -R`: restarted, ready after 4.6 s; "900-Test/001-Parity Test" (copied from
  zynthian-stuff `snapshots/parity-test.zss`) loads (Dexed, MiniOPL3, Fabla); Dexed's (a jalv
  engine) bank list (51 banks) and the presets of bank "DX7II_FD-Voice32-B" (BopBass, ...) shown;
  no "Can't refresh presets cache" in the session log.
