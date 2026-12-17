# Upstream tomita changes, 1c11b55a → af039ebc (seen 2026-12-17)

What changed in zynthian upstream `tomita` between our previous base (`1c11b55a4`, see
`docs/upstream-tomita-changes-2026-12-15.md`) and `origin/tomita` at `af039ebc2`, the base of the
rebase described in `docs/rebase-onto-tomita-2026-12-17.md`: 6 commits (no merges), all of
2026-12-16, 14 files, +2184/−93. The last column says what a change means for this repository.

| Commit | Change | Impact here |
|---|---|---|
| 5bd324c0 | LV2: creating the first user bank of a plugin works (the user presets bundle and its manifest prefixes are created) | merged cleanly |
| d15a4e76 | LV2: deleting a user bank deletes its presets (`delete_user_bank` passed the URL instead of the preset entry) and `lv2_remove_bank` matches the bank by its id (the sanitized name in the URI), in any statement order | merged cleanly into the code; conflict in loadopt's jalv -B chunk, which adds `lv2_remove_empty_user_bundle()` after the removal: upstream's new `lv2_remove_bank` kept, our call added before its `return` |
| d47af74a, 4aa43d1b, 0ebea1b0 | the `zynthian-lv2-plugin` Claude skill (`.claude/skills/`): widget harness (`widget_check.py`), bundle validation (`bundle_check.py`), widget guidance, Markdown package descriptions, CI with liblilv-dev and Node.js 24 actions | none (no file of ours) |
| af039ebc | **jalv restarted after a crash**: the output loops (poll thread, `proc_get_output`, `test_lv2_plugin`) detect EOF, reap jalv and log its exit; after an unexpected exit jalv is restarted (same JACK name, reconnected, preset and controller values restored; at most 3 restarts in 60 s); the broken-pipe path restarts the same way; `stop()` and the restart serialised by `restart_lock` | conflicts in strand upstream (our start-failure fix d94738e9: our `EOFError` in `proc_get_output` kept, so a jalv that ends before its prompt still fails the start; our output-thread and `test_lv2_plugin()` fixes 63f8fee9 / 07368a66 taken by upstream, our commits are tests only now) and loadopt (our bounded `stop()` inside upstream's lock, our crash log with the plugin before upstream's restart). Upstream's `log_proc_exit()` is unused here now (our logs replace its two calls). Follow-up: jalv's timed automation (strand qt) gets a new area at the restart's `start()` (`timed_automation_prepare` releases the old one first) |

Lost-upstream check (`refactor_report.py --lost-upstream 1c11b55a4 origin/tomita <code top>` and
`lostcheck.sh`): 2 hunks "lost" and 1 "changed", all three in `zynthian_engine_jalv.py` from
af039ebc2 and all the resolutions above (the `log_proc_exit()` calls, the old `stop()` body, the
threading import); 36 hunks kept at their place.

New dependencies: none.
