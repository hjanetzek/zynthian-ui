# Upstream tomita changes, 314e5a05 → 001ee44d (seen 2026-12-03)

What changed in zynthian upstream `tomita` between our previous base (`314e5a050`, see
`docs/upstream-tomita-changes-2026-12-01.md`) and `origin/tomita` at `001ee44dc`, the base of the
rebase described in `docs/rebase-onto-tomita-2026-12-03.md`: 8 commits (1 of them a merge), of
2026-12-01 and 2026-12-02, 10 files, +218/−64. The last column says what a change means for this
repository.

| Commit | Change | Impact here |
|---|---|---|
| 4a774b18 | LV2 trigger ports (`pprops:trigger`): a trigger rests at its default (`zynthian_controller.get_trigger_rest()`), `set_value()` fires when the value differs from the rest and puts it back; a trigger whose range lies either side of its default (e.g. −1/0/+1) is a nudge (`is_nudge_trigger()`, `nudge()` fires up or down, at most 8 per step); the jalv engine creates triggers first (before scale points), with the label `trig` only for one-shots, sends each firing and its reset two JACK periods apart from a queue thread (`send_trigger_value`, `send_controller_value_now(zctrl, value)`), ignores the engine's echo; `get_state()` / `set_state()` keep no trigger value | conflicts in 01's jalv start commit (the `threading` import, `Timer`), 01's notAutomatic commit (`get_state` and `set_state`, both conditions kept: trigger first, then not automatic), 06's jalv -B, crashed-jalv and plugin-state commits (the imports). The notAutomatic flag is set after the controller is made, so it covers the new trigger branch too. Follow-up: the shared control grid (Qt chain control) fired triggers only through their ticks; nudge triggers have none: a press now fires the maximum, as Tk's controller widget |
| 2d989da2 | dynamic LV2 presets and banks: `zynthian_lv2.refresh_plugin_presets_cache(url, name)` regenerates a plugin's presets cache when one of its data files is newer than the cache (a plugin that rewrites its presets when instantiated), reloading the LV2 data; the jalv engine calls it in `load_preset_info()` | applied without conflict but broken by strand 06: it reads the module global `world`, which the lazy world replaced (`_world`, `get_world()`): a NameError at every jalv start, caught and logged, the refresh never ran. Follow-up (06 candidate): `get_world()`, the presets' own data files (`rdfs:seeAlso` in the manifest, e.g. presets.ttl) checked too, a reload only when a file changed after the data was loaded, a missing cache made from the loaded data. Qt: the bank/preset screens read the engine's lists when filled, no signal needed (as Tk) |
| c91ff4ed | Tk mixer `draw_fader_text()`: no IndexError for a chain without processor (`len(desc_parts) >= 2`) | merged (our unplaced padding commit on top merged with it). The guard still reads `desc_parts[2]` when there are two parts (no title, a processor without name: [bank, preset]); our padding covers it, its commit reworded with a test for that case |
| 066ba51f, 001ee44d | raw strings for regex literals (`SyntaxWarning: invalid escape sequence`): `zynthian_config.py`, `zynthian_engine_setbfree.py`; in `zynthian_engine_sfz.py` the comment regex inside the disabled `'''` block got doubled backslashes | conflict in 01's "Fix invalid escape sequences in string literals" (setbfree): upstream's version; the commit keeps only the sfz block (still warned: its `\s`), now `r'''` with the comment regex's original text, reworded. No module of the tree warns any more: follow-up test, the pytest filter dropped |
| 6fb49a16 | MPE: Pianoteq (`PT`) and `JV/TAL U-No-LX-V2` (the `JV/` prefix was missing) in `zynthian_chain.init_MPE()` | merged cleanly; shared code, both UIs |
| 9f5f2d66 | the zynthian-lv2-plugin skill's `package_pr.py` pushes the fork over SSH when the key works | merged cleanly (skill template, not installed) |
| 6411bac8 | merge | — |

New dependencies: none. The nura-builds recipes: zynthian-ui needs no change (Python only; no new
files installed, no new modules imported).
