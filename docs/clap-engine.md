# CLAP engine

zynthian runs CLAP plugins with **clapjack**: zynthian's jalv (github.com/hjanetzek/clapjack, built
with `-Dclap=enabled`; Arch package `clapjack`)
hosting CLAP plugins through Oscairn's CLAP host. clapjack speaks jalv's line protocol (its
`ZYNTHIAN.md`; the differences in `CLAPJACK.md`), so the CLAP engine mirrors the jalv engine:
one clapjack process per processor. LV2 plugins stay on jalv.

Without `clapjack` in `PATH` there are no CLAP entries (no error). clapjack's host protocol as of
clapjack 53f6a82 (`#PRS> end N`, `#PAR> end N`, the rescan kinds, `--describe`'s `notes`); no
fallback for older builds.

## Code

| File | What |
|---|---|
| `zyngine/zynthian_engine_jalv.py` | `zynthian_engine_jalv_base`: what both engines share — process start/stop/restart, the output thread (`#CTR>`, `#MON>`, `#PRS>`, `#STA>`), controller commands, triggers, modulation and timed automation (TPI area `--automation-fd`, order port), the bypass, banks/presets from `preset_info`, `save preset`, the plugin state in snapshots (`STATE_FILE`, `state_plugin_id()`), the "Engine channel" controller |
| `zyngine/zynthian_engine_clap.py` | `zynthian_engine_clap`: controllers from the plugin's parameters, the preset list from the running clapjack, host-side preset files |
| `zyngine/zynthian_clap.py` | the plugin list and parameter caches, the engine list entries |

## Plugins and engine codes

`zynthian_clap.scan()` runs `clapjack --scan PATH...` on the CLAP libraries (`*.clap` under
`CLAP_PATH`, `~/.clap`, `/usr/lib/clap`, `/usr/local/lib/clap`, `/opt/kick/plugins/clap`) whose
stamp (mtime, size) or clapjack's changed; the results stay in `config_dir/clap/plugin_info_cache.json` (per
library, errors too) and `clap/plugins.json` (per engine code). The engine list (engine config)
gets an entry per plugin (`zynthian_lv2.add_clap_engines`, also kept by
`generate_engines_config_file`):

- engine code `CP/<clap id>` (`CL` is Clippy's); a CLAP id several libraries have (Arch's DPF
  plugins: 3 Band EQ, 3 Band Splitter, MVerb, Ping Pong Pan all say `studio.kx.distrho.MVerb`)
  becomes `CP/<id>@<file stem>`;
- title `NAME (CLAP)` (an LV2 build may be listed too), type and category from the scan
  (clapjack maps the CLAP features to zynthian's; "Other" becomes Audio Effect), enabled by
  default, `URL` = `PATH#ID`, `CLAP` = {id, path, vendor, version, features, presets};
- saved with the engine config, so the user's title, category, enabled flag, rankings and MPE flag
  stay; entries of removed plugins go.

Processors: engine key `CP/<n>`, one clapjack each (`zynthian_chain_manager.start_engine`), started
as `clapjack -n NAME [--automation-fd FD --automation-order] PATH#ID` in `my-data/presets/clap`.

## Controllers

`clapjack --describe PATH#ID` (no JACK), cached per plugin in `clap/params/<id>.json` with the
library's and clapjack's stamps. Per parameter: symbol = its CLAP id (decimal), range and default, `stepped` →
integer, `toggle` → off/on, `labels` → value labels (dropped when they only print the numbers,
as DPF's), `hidden` → not on the GUI, `bypass` → the processor's bypass (else the soft bypass for
effects), `readonly` → monitors. Pages by the parameters' module path (`/A Filters/` → "A Filters
1", "A Filters 2", ...). A synth gets jalv's default MIDI controllers page with the "Engine
channel" controller.

The plugin's rescans (clapjack's `#PAR>` lines, read by `proc_parse_params`):

- `#PAR> changed info` / `changed text`, then the changed parameters' lines and `#PAR> end N`: those
  controllers get the new name, page group, range or value labels (their value kept), the cache
  the new lines, the others stay; the pages are made anew (`regenerate_ctrl_screens`, the
  processors' `init_ctrl_screens(force_refresh=True)`). Surge XT's preset load renames its
  oscillators' parameters (Bass one: 9, e.g. "A Osc 1 Shape" → "A Osc 1 Morph"); the page names
  stay ("A Oscillators 2").
- `#PAR> changed all` (the list itself): the engine sends `params` and puts its answer (up to
  `#PAR> end N`) into the cache; the controllers stay the loaded ones, as clapjack's controls do
  until it runs again (the next start has the new list).
- Value rescans are `#CTR>` lines, as any controller echo.

## Presets

The running clapjack lists them (`presets`): the plugin's own (`clap-preset:KIND:LOCATION#KEY`)
then the host-side ones (`file://DIR/`), up to `#PRS> end N` (a count that differs is logged; no
end line within `PRESETS_TIMEOUT`, 10 s: the list so far). Banks:
a preset file's folder (`clap-preset:0:…/Basses/x.fxp` → "Basses"), "Factory" for other plugin
presets, `preset.txt`'s bank (default "User") for host-side ones.

Saving: `save preset BANK,LABEL` writes the plugin's state into
`my-data/presets/clap/PLUGIN.presets.clap/LABEL/` (state.clap, plugin.id, preset.txt); a bank is
only a label (no bank to create). Host-side presets can be renamed (preset.txt's label) and
deleted. Not `my-data/presets/lv2` (jalv's): it is in `LV2_PATH`, and lilv takes each directory
there for a bundle.

## Snapshots, ZS3, MIDI learn, modulation

- Snapshots: the processor's `lv2_state` as for LV2 (docs/snapshot-plugin-state.md), `plugin` =
  the CLAP id, files `plugin.id` and `state.clap` (base64).
- ZS3s and MIDI learn work on the controllers, as for any engine.
- Modulation and timed automation as jalv's: the modulation renderer writes the parameters
  through clapjack's automation ring (path `renderer-ring`, exact with the order port).
- MPE: clapjack plays the MPE zynthian sends (the per-note expander's member channels) to a
  plugin preferring CLAP notes as note expressions. `--describe`'s plugin line says who reads
  MPE (`"notes": {"inputs", "supported", "preferred", "mpe": "host" | "plugin" | null}`,
  `"per_note_params"`); it is kept in `clap/notes.json` (with the stamps) and becomes the engine
  list entry's `CLAP` `"mpe"` (at list load, and when the engine starts), which
  `zynthian_lv2.is_mpe_engine` takes as the MPE flag ("host" or "plugin"; the user's `MPE` flag
  first). A plugin not described yet (never used since it or clapjack changed) has none until
  its first start. Surge XT says "host" (234 per-note parameters), OneTrick KEYS "host". OB-Xf's
  CLAP build reads MPE as MIDI itself but its note port says only `midi` (`"mpe": null`): it stays
  in `MPE_ENGINES` by hand.

## Not yet

Plugin windows ("PLUGIN GUI"), SysEx, several plugins per process, the zynapi preset functions
(webconf's preset pages). webconf's engine page reads zynthian_lv2's list, which has the CLAP
entries; not checked there yet.

## Tests

`tests/unit/test_clap_engine.py` (a FakeClapjack as `test_jalv_state_replies.py`'s FakeJalv),
`tests/unit/test_clap_list.py` (a fake clapjack program: scan, caches, rescans into the cache,
notes and the MPE flag, engine entries). Live
checks: zynthian-stuff `performances/test-clap-obxf-lfo` (ring modulation) and
`test-clap-surge-mpe` (per-note MPE into Surge XT).
