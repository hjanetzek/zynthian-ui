# Upstream tomita changes, af039ebc → 9c0ac559 (seen 2026-12-18)

What changed in zynthian upstream `tomita` between our previous base (`af039ebc2`, see
`docs/upstream-tomita-changes-2026-12-17.md`) and `origin/tomita` at `9c0ac5597`, the base of the
rebase described in `docs/rebase-onto-tomita-2026-12-18.md`: 18 commits (plus merges; three
changes came twice, through tomita and vangelis), 21 files, +407/−70. None of them is one of our
commits (no strand commit dropped). The last column says what a change means for this repository.

| Commit | Change | Impact here |
|---|---|---|
| 7ba512c4 (pft, PR #615) | `zynthian_chain.set_zmop_options()` returns for chains without a zmop (ctypes turned `None` into zmop 0 and cleared the first chain's CC/PC drop flags: CCs reached e.g. Pianoteq); `set_zmop()` resets the drop flags of a reused zmop | conflict in qt's "jalv synths: an Engine channel controller" (`set_zmop()` calls our `apply_zmop_midi_chan()`): ours, then upstream's `set_zmop_options()` |
| 6c8346a8 (riban) | user ctrldev drivers without the `zyngine/ctrldev_user` symlink: the manager registers the package `zyngine.ctrldev_user` itself (issue 1887); the symlink ignored by git | conflict in ctrldev's user driver folders, which did the same for read-only installs: upstream's `setup_user_package()` kept, our module-level registration dropped, `ctrldev_user_dpath` from `zynthian_paths.my_data_dir`; our `ZYNTHIAN_CTRLDEV_PATH` folders stay |
| 01933ac8, 307ce899 | Aeolus widget: stop jamb for the divisions; tap a row number to select its control page | merged cleanly (Tk widget; the Qt UI has its own Aeolus view) |
| bf8640b9, caefaed8 | LV2 user banks: creating the first one, deleting one (the 2026-12-16 fixes, merged again through vangelis) | merged cleanly |
| 45b69a3e | on-screen keyboard: its state and `KEYBOARD_TEXT` (type text), zynctl / skill | merged cleanly; the Qt keyboard has no `KEYBOARD_TEXT` yet (follow-up for the Qt UI) |
| d62a6805, 8ea44a65 | `CHAIN_CONTROL` with a chain selects it, also from the mixer | merged cleanly; Qt's CHAIN_CONTROL to check |
| b6f32d3b (riban) | default MIDI bindings: predefined bindings are chain-bound on all channels; "Restore default" options per parameter and for all (control options, chain and processor options); `restore_default_midi_binding()` | conflict in tkabs' data modules: the options' texts are info keys `restore_default` / `restore_all_defaults` in zynthian_midi_learn_data.py; the Qt control options don't offer them yet (follow-up) |
| b26f1679 | spectr30 widget: only changed bar coordinates are set | conflict in tkabs (our `spectrum_levels()`): upstream's `set_coords()` cache on our levels |
| 7f6ca360, 7023e070 | chain_control rebuilds on an active chain change in the Tk thread | merged cleanly |
| b95be603, 30c442d8 | signal callbacks update screens in the Tk thread (`after_idle`) | merged cleanly |
| 7cea9ae5, 0988cce0 | signal manager: copy on write for the callback lists (`register_lock`) | conflict in strand upstream's "unregister_all() also covers the last signal and subsignal": upstream's loop with our `+ 1` ranges |
| 26efa5fd | `show_widget()`: a processor's custom widget before the screen type's generic one | conflict in port's paths: upstream's order, our `zynthian_paths.ui_dir` |

Lost-upstream check (`refactor_report.py --lost-upstream af039ebc2 origin/tomita <code top>` and
`lostcheck.sh`): only the resolutions above (the user-driver `dpath` lines, the option texts moved
to info keys, the ranges with `+ 1`, the widget path through `zynthian_paths`).

New dependencies: none.
