# Upstream tomita changes, c615f57d → 1c11b55a (seen 2026-12-15)

What changed in zynthian upstream `tomita` between our previous base (`c615f57d6`, see
`docs/upstream-tomita-changes-2026-12-05.md`) and `origin/tomita` at `1c11b55a4`, the base of the
rebase described in `docs/rebase-onto-tomita-2026-12-15.md`: 18 commits (4 of them merges), of
2026-12-02 to 2026-12-15, 17 files, +574/−35. Several fixes arrived twice (a commit on `vangelis`
merged into tomita and the same change as a "Fixes …" commit): the table lists each change once.
The last column says what a change means for this repository.

| Commit | Change | Impact here |
|---|---|---|
| 69a36279 (#632) | zynconf: config values escaped for bash when saved (`"`, `$`, backticks, backslashes) | our PR. The pick on dev (cherry-picked with -x) dropped at the rebase. Merged cleanly with strand port's zynconf changes |
| a9ab19f2 (#633) | zynconf: the config file replaced atomically (temporary file, fsync, rename; mode kept, through symlinks) | our PR. The dev pick dropped. Conflict in port's directories chunk: `tests/unit/test_zynconf.py`, upstream's tests and our wiring-profile tests appended at the same place: both kept |
| b3a22511, c8d5d32e (issue-tracking 1891) | the default MIDI profile is looked up in the config directory (`zynthian.sh` and `zynconf.get_midi_config_fpath`), an empty `ZYNTHIAN_SCRIPT_MIDI_PROFILE` isn't a path | merged cleanly; the lookup uses `config_dir`, which port takes from `zynthian_paths` (configurable) |
| 4a758c2f, b08024c7 (1890) | `zynthian.sh`: numbers compared as numbers (splash font size), the access point check fixed | merged cleanly with port's `zynthian.sh` change (Qt UI start) |
| 88fc9252, ad0ff652 (1889) | Pianoteq engine: the unused first `get_name` removed | none |
| bd8c9d87, fb439c63 (1892) | logging calls with values as extra arguments now f-strings (7 places: ctrldev drivers, jalv, zynthian_gui, touchscreen calibration, zynaudioplayer); no mutable default in `cuia_tts_announce`; jalv's bank/preset rename lambdas bind the name | merged cleanly (the jalv hunk next to loadopt's jalv changes) |
| 02bcbe83 (1888, merge 993c1263) | `toggle_midi_binding()`: the global binding's `chain_id = 0xff` was a comparison | merged cleanly; a new integration test in `tests/integration/test_cc_feedback.py` |
| 2a4a6d34 (vangelis, merged by 606ecf3b) | Pianoteq (PT) in the engines supporting MPE | none |
| aa947dc9 (vangelis) | zynconf: raw strings for the regular expressions (no warnings) | merged cleanly |
| 1c11b55a | **Aeolus widget** (`zyngui/zynthian_widget_aeolus.py`, 436 lines): the stop jamb on chain control, one tab per division, the stops of the current division per "Stops (n)" screen; `zynthian_engine_aeolus` sets `custom_gui_fpath` and copies the instrument's controller lists (adding the audio controllers no longer changes the shared definition) | merged cleanly with port's Aeolus change (a writable copy of the stops). **Qt:** chain control shows the widget through the widget shim when it runs Tk widgets, else "unsupported" with the controllers (`zynthian_widget_data.engine_widget()` sees `custom_gui_fpath`). Follow-up: a QML view of the stop jamb (tkabs: the widget's model as a shared module first) |

Lost-upstream check (`refactor_report.py --lost-upstream c615f57d6 origin/tomita <code top>` and
`lostcheck.sh`): nothing lost, 28 hunks kept at their place.

New dependencies: none.
