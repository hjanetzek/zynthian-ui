# Upstream tomita changes, e5403431 → 93399851 (seen 2026-11-29, evening)

What changed in zynthian upstream `tomita` between our previous base (`e5403431f`, see
`docs/upstream-tomita-changes-2026-11-29.md`) and `origin/tomita` at `93399851b`, the base of the
rebase described in `docs/rebase-onto-tomita-2026-11-29b.md`: 3 commits, 2026-11-29, 5 files,
+86/−33. The last column says what a change means for this repository.

| Commit | Change | Impact here |
|---|---|---|
| 690698b4 | deadlock fix in the Organelle widget: `perform_update()` (an `after` callback) no longer calls `canvas.update_idletasks()` / `update()` and swaps the batch list before running it; `handle_gFlip()` (OSC server thread) no longer calls them either; `zynthian_mainloop_lock.py`'s comment: other threads must not call `update()`/`update_idletasks()`, main-thread callbacks must not block on a lock a non-main thread may hold | merged cleanly: strand 05 moved only the OLED parser and menu into `zyngui/zynthian_organelle_data.py`, the batching and the canvas refresh stay in the Tk widget (refactor report: kept at its place); 01's two Organelle commits (V4 switches, push of the select mode / AUX switches) touch other lines. Qt: nothing to map: `zynqt/models/organelle.py` hands the OSC messages to the GUI thread by a queued signal, the OSC thread makes no UI calls and takes no lock |
| 533cbae3 | issue 1859 (UI part): `"power_save"` websocket feedback stream, sent on a change of the power save mode (`power_save_feedback()`, called after `power_save_check()` in the control loop) and on subscribe while on; tests in `test_websocket_feedback.py` | conflict in 05's websocket mixin commit (the stream table and the feedback functions moved to `zyngui/zynthian_websocket.py`): ported into the mixin (stream, `power_save_sent`, `power_save_feedback()`), the call in the Tk control loop stays upstream's. Qt: its power save tick now calls `power_save_feedback()` too (07, test in `test_qt_websocket.py`) |
| 93399851 | issue 1859: `wsleds_base.update()` builds the LED state string (`update_wsled_state()`) also in power save mode, so remote views show the LEDs off | merged cleanly (03 changes `zynthian_wsleds_base.py` elsewhere). Qt: `zynqt/keypad_leds.py` has no power save mode (its LED state keeps the normal colours while the screen is blanked): follow-up, in the issues log |

New dependencies: none. The nura-builds recipes need no change (Python only).
