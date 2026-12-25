# CLAP engine

zynthian runs CLAP plugins with **clapjack**: zynthian's jalv (github.com/hjanetzek/clapjack, built
with `-Dclap=enabled`; Arch package `clapjack`)
hosting CLAP plugins through Oscairn's CLAP host. clapjack speaks jalv's line protocol (its
`ZYNTHIAN.md`; the differences in `CLAPJACK.md`), so the CLAP engine mirrors the jalv engine:
one clapjack process per processor. LV2 plugins stay on jalv.

Without `clapjack` in `PATH` there are no CLAP entries (no error). clapjack's host protocol as of
clapjack 53f6a82 (`#PRS> end N`, `#PAR> end N`, the rescan kinds, `--describe`'s `notes`); no
fallback for older builds. Note ends (`#NOTE>`) need clapjack 8bc766a; without them the expander uses the
chain's release time.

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
effects), `readonly` → monitors. At each start the controllers take the plugin's values from clapjack's `#CTR>`
lines before its prompt (`initial_values()`): its own initial values or the state it loaded. At the first start
they are also the controllers' defaults (what a processor's reset sends): `--describe`'s defaults can differ
(Surge XT's are 0 for every parameter, its Global Volume and oscillator volumes among them: a reset silenced it). Pages by the parameters' module path (`/A Filters/` → "A Filters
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
  through clapjack's automation ring (path `renderer-ring`, exact with the order port). A parameter the plugin
  marks modulatable (`"modulatable":true`) gets TPI_MOD records there (CLAP PARAM_MOD: an offset around its
  value, which stays; docs/zynmod.md "TPI_MOD for CLAP parameters"); the others values, as LV2 controls.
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

## Note ends

clapjack (from 8bc766a, CLAPJACK.md "Note ends", "Choke") prints `#NOTE> end ID KEY CHAN plugin|timeout` when the
plugin ends a voice (CLAP's NOTE_END; `timeout`: none came within 2 s of the note off, the voice may still sound;
ID -1 for a plugin given MIDI) and `#NOTE> lost N` when its queue overflowed, at its main loop's rate. The engine
(`proc_parse_note`, `parse_note_line`) reads them on its output thread:

- an end goes to the chain's MPE expander (`set_note_end_target(renderer, slot)`, set by the modulation manager while
  the chain has per-note modulation): `zynmod_expander_note_end(slot, CHAN, KEY, kind)`, lock-free; CHAN is the
  member channel the expander played the note on, so the expander maps it back to its voice by member channel and
  key (docs/zynmod.md "Note ends");
- the first `plugin` end sets `reports_note_ends` and the expander's `note_ends`: from then on its releasing voices
  end at the plugin's ends, not after the chain's release time (`--describe` doesn't say whether a plugin sends
  NOTE_END, so until the first end the release time applies);
- `lost N` is logged (a warning) and posted as "lost": the expander's releasing voices end;
- counts in `note_end_counts` (plugin, timeout, lost, dropped: the expander's queue full, bad: an unknown line).

**Choke on steals:** `chokes_voices()` is true when the note port takes CLAP notes only (`notes.supported` ==
`["clap"]`): then the expander sends all sound off (CC 120) on a stolen or releasing voice's member channel before
the new note, which clapjack makes a NOTE_CHOKE of that voice. A port that also takes MIDI (Surge XT, OneTrick
KEYS: `["clap", "midi"]`) gets CC 120 as MIDI, which may cut all its voices: no choke there, the note off only.
None of the CLAP synths packaged for Arch (Surge XT, OneTrick KEYS, Dexed, JC303, Odin 2) takes CLAP notes alone.

Scenarios `tests/scenarios/scenarios/090-clap-note-ends.yaml` and `091-clap-note-ends-fast.yaml` (Surge XT).

## The note ring

N3 (zynthian-stuff `research/2026-12-22-note-ids-design.md` "N3"; CLAPJACK.md "The note ring"): while the chain has
per-note modulation, its MPE expander plays the plugin through a note ring (docs/zynmod.md "The CLAP output mode"):
notes, per-note expression (tuning, pressure, brightness) and per-note parameter modulation by note id, past MIDI's
MPE.

- `set_note_end_target(renderer, slot)` (the modulation manager's) also attaches the ring
  (`note_ring_attach`) when `note_ring_wanted()`: the note input takes CLAP notes (`notes.supported` has `clap`) and
  clapjack has the option (`--help` names `--notes-fd`, probed once). zynmod makes the ring as a memfd and maps it as
  the expander's; the engine sends `notes attach /proc/PID/fd/N` (zynthian's pid and the memfd: clapjack opens it as
  a file) and closes the fd at `#NOTE> ring attached N` (or `ring error WHY`: the expander has no reader and plays
  MPE), at a detach or before a restart. Every ring is a memfd: no named shared memory.
- No more expander (`set_note_end_target(None)`): `notes detach` `NOTE_RING_DETACH_DELAY` (0.5 s) later, so the
  expander's last note offs (written at zynmod's table swap) are read first; a new ring meanwhile replaces it
  instead. zynmod unmaps its ring with the expander.
- A clapjack (re)start while an expander plays it: a memfd ring passed with `--notes-fd` (Popen `pass_fds`, as the
  automation area); clapjack prints `#NOTE> ring attached` before its prompt and zynmod maps the new ring.
- `#NOTE> ring stats ...` (`notes stats`) goes to `note_ring_stats`: `notes`, `ignored` (JACK notes skipped),
  `exprs` and `mods` (expression and PARAM records applied), `unknown` (records for an id clapjack doesn't know, or
  a parameter not modulatable per note: skipped), `other` (other record kinds), `behind` (cycles the write index
  was behind clapjack's: a torn write; zynring_commit's one 32-bit store never makes one), `late`, `far`, `full`
  (CLAPJACK.md).
- While attached, clapjack takes the notes from the ring (by id) and skips the JACK note ons and offs (the
  expander's port keeps them, for the graph's order); the expander sends no per-voice pitch, pressure or CC74 on
  its port then. clapjack turns the ring's expression records into CLAP NOTE_EXPRESSION by the note's id (pitch
  -> tuning, pressure, timbre -> brightness) and its PARAM records into PARAM_MOD with the note's id (parameters
  with `CLAP_PARAM_IS_MODULATABLE_PER_NOTE_ID`).
- Per-note parameter modulation: a binding from the chain's per-voice modulator to a parameter with `"per_note":true`
  is a per-voice parameter target in zynmod (PARAM records, the offset from the parameter's value per note).

## Plugin GUI

Processor options > **Plugin GUI** (Tk and Qt, the same entry as LV2's): the plugin's own editor in clapjack's
window (CLAPJACK.md "Windows": `ui show|hide`, its X11 host window, XWayland under Wayland). Offered as for LV2 in a
session that shows plugin windows: `ZYNTHIAN_NATIVE_GUI` set (desktop/zynthian_desktop_env.sh: a desktop with
`DISPLAY`, not fullscreen; zynthian's niri session) and `DISPLAY`. Then the engine starts clapjack with Qt
plugins on xcb (not offscreen) and `DPF_SCALE_FACTOR` from `ZYNTHIAN_NATIVE_GUI_SCALE`, as the jalv engine its `jalv --x11-ui`.

The UI side is the jalv engines' base's (`zynthian_engine_jalv_base`: `native_gui_session()`, `has_native_gui()`,
`show_native_gui()`, `set_native_gui_shown()`); each engine says when its host offers the window
(`native_gui_on_demand()`: LV2 a plugin with an X11 UI, in `jalv --x11-ui` (docs/desktop.md "Plugin GUIs"), CLAP a
plugin whose `--describe` has an X11 editor). The entry's mark follows clapjack's (and jalv's) `#GUI> shown|hidden`, also when the person closes the window (clapjack hides
it and keeps the editor: the next show is quick): `SS_PROCESSOR_NATIVE_GUI` (engine=) refreshes the processor
options (Tk: zynsigman, Qt: the bridge's `nativeGuiChanged`). A new host process (start, a crash's restart) has
no window shown.

Whether a plugin has an editor comes from `--describe`'s `gui` (CLAPJACK.md: null without one, else
`{x11, x11_floating, wayland, wayland_floating}` as the plugin answers them, also without a display), cached with
its note input in `notes.json` (zynthian_clap `notes_x11_gui()`; refreshed with the library's or clapjack's stamp).
The entry is offered where `x11` or `x11_floating` is true: Surge XT, OB-Xf, DPF plugins; not Kars (null) or a
Wayland-only editor. A plugin not described yet has none (the engine describes it before clapjack starts). Should
clapjack still answer a show with `error: no plugin window: Plugin has no window here` (the editor failed), the
entry is removed for that processor (logged); other window errors (e.g. no X display) are logged and keep it (the
base's `proc_parse_no_window()`, each engine's `NO_WINDOW_PLUGIN` reasons).

Snapshots don't keep whether the window is shown (as for LV2).

## Not yet

Frame-accurate note ends (clapjack's lines come at its main loop's rate; a return ring later), SysEx, several plugins per process, the zynapi preset functions
(webconf's preset pages). webconf's engine page reads zynthian_lv2's list, which has the CLAP
entries; not checked there yet.

## Tests

`tests/unit/test_clap_engine.py` (a FakeClapjack as `test_jalv_state_replies.py`'s FakeJalv),
the `#NOTE>` lines, the choke rule and the Plugin GUI entry (offered or not by `gui` and the session, show/hide, the person's close, a
plugin without a window) are in `test_clap_engine.py` too;
`tests/unit/test_clap_list.py` (a fake clapjack program: scan, caches, rescans into the cache,
notes and the MPE flag, the editor (`gui`), engine entries). Live
checks: zynthian-stuff `performances/test-clap-obxf-lfo` (ring modulation) and
`test-clap-surge-mpe` (per-note MPE into Surge XT).
