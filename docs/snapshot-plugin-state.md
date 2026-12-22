# LV2 plugin state in snapshots

Plugins that keep more than their port values (sequencer patterns, loaded samples, a whole
project: eDrumSynth keeps its LXR project in one `atom:Chunk` property) lose that state when a
snapshot is loaded, unless the user saved it as a preset. Since branch `plugin-state` zynthian
saves the LV2 state of such plugins with each snapshot and restores it on load. And ports that
hosts shouldn't automate (`pprops:notAutomatic`) are no longer saved or restored as controller
values.

## Controllers marked `pprops:notAutomatic`

`http://lv2plug.in/ns/ext/port-props#notAutomatic` on an input control port sets the zctrl flag
`not_automatic` (`zynthian_lv2.get_plugin_ports()` → `'not_automatic'` in the port info →
`zynthian_controller.not_automatic`). Such a controller:

- has no `"value"` in its controller state (`zynthian_controller.get_state()`): snapshots
  (`zs3-0`), ZS3s and `zynthian_processor.get_state()` keep only its MIDI learn options
  (`midi_cc_mode`, `midi_cc_val1`, ...);
- isn't set from a `"value"` found in a processor state (`zynthian_processor.set_state()`), so
  snapshots and ZS3s saved before the plugin marked the port load without touching it;
- isn't saved in the plugin state either (jalv's `save state` leaves these ports out, see below);
- can still be MIDI learned and changed live; its bindings are saved as before (chain
  `midi_cc`).

eDrumSynth 0.3.1 marks its panel's edit ports (the selected pattern, track, page and step, the
step fields, locks, Euclid, step buttons, actions, ...): restoring their stored values after the
state wrote them into the selected step.

## The plugin state in the snapshot

### Which processors

jalv processors whose plugin provides `http://lv2plug.in/ns/ext/state#interface`
(`lv2:extensionData state:interface`; `zynthian_lv2.plugin_has_state()`), with a jalv that has
the `save state` / `load state` commands (below). For other processors nothing is saved. A
pending state command ends only with its own `#STA>` reply; jalv's `error: ...` lines belong to
other commands and are only logged. A jalv without the commands (or the `#STA> error` replies)
leaves each state command to time out (`STATE_CMD_TIMEOUT`, 10 s) and nothing is saved.

### Where in the JSON

In the snapshot's initial state, the processor's entry of `zs3` → `zs3-0` → `processors`, key
`lv2_state`:

```json
"zs3": {
  "zs3-0": {
    "title": "Last state",
    "processors": {
      "1": {
        "bank_info": [...], "preset_info": [...], "controllers": {...},
        "lv2_state": {
          "plugin": "https://github.com/hjanetzek/mdt-lv2/edrumsynth",
          "files": {
            "manifest.ttl": "@prefix lv2: ... <state.ttl> a pset:Preset ; ...",
            "state.ttl": "@prefix ... <> a pset:Preset ; lv2:appliesTo <...> ; lv2:port [...] ; state:state [...] .",
            "some/sample.wav": {"base64": "UklGRi..."}
          }
        }
      }
    }
  }
}
```

- `plugin` (string, required): the plugin URI. A state of another plugin is ignored on load.
- `files` (object, required): the files of an LV2 preset bundle, keyed by their path relative to
  the bundle directory (`/` separated, no `..`). A value is the file's text (UTF-8) as a JSON
  string, or `{"base64": "<data>"}` for a file that isn't UTF-8. Required: `state.ttl`;
  `manifest.ttl` as lilv writes it (zynthian doesn't need it to load, but the bundle is then a
  normal preset bundle). Further files are what the plugin wrote through `state:makePath` while
  saving. More than 16 MB in all: not saved (logged).
- The state file `state.ttl` is a lilv state: its subject is the file itself (`<>`, or
  `<state.ttl>`), `a pset:Preset`, `lv2:appliesTo <plugin>`, the port values
  (`lv2:port [ lv2:symbol "..." ; pset:value ... ]`, without the `notAutomatic` ports) and the
  plugin's properties (`state:state [ <property> "..."^^xsd:base64Binary ]`, etc.). It is loaded
  with `lilv_state_new_from_file(world, map, NULL, ".../state.ttl")`, so URIs in it resolve
  against the file's location: write relative URIs only.

The state is embedded rather than written beside the snapshot: snapshots are renamed (program
numbers), moved to `.backup/` with a time stamp on each overwrite, uploaded and downloaded with
webconf and exported as chains; one self-contained file follows all of that without zynthian
knowing about extra directories. User ZS3s (`zs3-1`, ...) have no `lv2_state` (see below).

Stock zynthian ignores the key (`zynthian_processor.set_state()` reads only the keys it knows),
so such snapshots load there as before: the bank preset and the controller values.

### Saving

`zynthian_state_manager.get_state()` (snapshots, `last_state.zss`, chain export) saves `zs3-0`,
then asks each processor's engine for its plugin state (`add_plugin_states()` →
`zynthian_engine_jalv.get_plugin_state()`): jalv writes the bundle into a temporary directory
(`save state DIR`), zynthian reads its files into `lv2_state` and removes the directory.

### Loading

`zynthian_processor.set_state()`: bank, preset (`preset_info`, as before), then the plugin state
when there is an `lv2_state` (`zynthian_engine_jalv.set_plugin_state()`: the files are written to
`$TMPDIR/zynthian-lv2state/<jack name>/`, kept until the next restore of that processor because
plugins may refer to their files, then `load state DIR`), then the controller values (without
the `notAutomatic` ones). The preset stays the snapshot's reference (shown as the processor's
preset); the state overrides what it set.

Merge-loading a snapshot ("Load Merge Chains") remaps processor ids; `lv2_state` moves with its
processor entry. Recalling `zs3-0` ("Last state") restores the plugin state again.

## ZS3s: no plugin state (for now)

ZS3s save controller values and the preset only, not the plugin state:

- ZS3s are recalled live (program changes, the ZS3 list while playing): restoring an LV2 state
  pauses the plugin's audio (jalv stops `run()` unless the plugin supports
  `state:threadSafeRestore`) and replaces everything the plugin holds; for a sequencer that's
  its patterns and song position, not a scene change;
- ZS3s are saved often (every snapshot save rewrites `zs3-0`, the UI saves ZS3s with a key
  press): each would mean a jalv round trip per stateful plugin and a copy of its state (an LXR
  project is ~100 KB per ZS3 in the JSON);
- a plugin with its own scenes (eDrumSynth's patterns, kits and songs) switches them through its
  ports, and those values are in the ZS3.

If needed later: an option per ZS3 (like `restore_midi_learn`) that stores `lv2_state` in that
ZS3's processor entries, in the same format; `load_zs3()` restores it already, since it goes
through `zynthian_processor.set_state()`.

## jalv commands (fork hjanetzek/jalv, its ZYNTHIAN.md)

```
save state DIR    Save the plugin state as a preset bundle in DIR (manifest.ttl, state.ttl, the
                  plugin's files; without the values of notAutomatic ports)
                  => "#STA> saved DIR" or "#STA> error save state: REASON"
load state PATH   Load a state saved with `save state' (PATH: the bundle directory or its
                  state file) => "#STA> loaded FILE" or "#STA> error load state: REASON"
save preset [BANK_URI,]LABEL
                  => "#PRS> URI (LABEL)" or "#STA> error save preset: REASON"
```

The reader (`state_cmd_feedback()`) ties a `#STA>` reply to its command by its form (`saved` →
`save state`, `loaded` → `load state`, `error CMD:` → CMD): a reply of another command (a late
one after a timeout) doesn't end the wait. `error: ...` lines on stderr (read with stdout) can
come before a state command's reply: stdout is flushed after each batch of commands.

Paths may contain spaces (the rest of the line). `save state` uses `lilv_state_new_from_instance()`
with the bundle as copy, link and save directory and `lilv_state_save(..., NULL, DIR, "state.ttl")`;
`load state` `lilv_state_new_from_file()` and jalv's `jalv_apply_state()`.

## Producing such a snapshot elsewhere (e.g. lxr2preset.py --snapshot)

1. Write the processor entry as for a preset reference (`bank_info`, `preset_info`,
   `controllers`), the preset being the one installed as a bundle (or none).
2. Add `lv2_state` with `plugin` and `files`: `state.ttl` is the preset file's content with the
   preset subject `<>` (or `<state.ttl>`) instead of its own URI (`pset:bank`, `rdfs:label` may
   stay);
   `manifest.ttl` declares `<state.ttl> a pset:Preset ; lv2:appliesTo <plugin> ; rdfs:seeAlso
   <state.ttl> .`
3. Leave the `notAutomatic` ports out of both the port values and `controllers`.
