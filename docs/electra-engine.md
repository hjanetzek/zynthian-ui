# The Electra source engine (EL)

`zyngine/zynthian_engine_electra.py` runs Electra One presets as a **MIDI Tool** of a chain: the
presets (sequencers, LFOs: Euclidean, Cartesian, Send LFO, other community presets) play the
chain's synth in zynseq's tempo, show their controls as zctrls, offer their data pipes ("lanes")
as modulation sources (docs/modulation.md), and keep their state in snapshots. They run as
*sources* of one Electra runtime inside zynthian's process: electra-one's `libzynelectra.so`
(its `include/zynelectra.h`, README "The library", `docs/zynthian-inprocess-plan.md` §8, §10-§11;
ZE_API_VERSION 4, electra-one 4e29b28), through the ctypes wrapper `zynlibs/zynelectra/zynelectra.py`
(electra-one's file, copied unchanged, with the display list replayer `zynelectra_widget.py`) and `zyngine/zynthian_electra_runtime.py`. Plan: electra-one
`docs/zynthian-page-model.md` §4, §9, §12 (M4) and the in-process plan (L4).

M4 ran one emulator process per processor (electra-one's standalone `electra`, headless) with a
SysEx bridge process for its controllers; it was replaced by the library after L4's comparison
(below) and removed. The standalone stays in electra-one for debugging outside zynthian.

There is no fallback: if the library can't be loaded, speaks another API version or `ze_create`
fails, the error is logged, the UI shows "Electra engine unavailable: <reason>" once, and the
processor isn't made. In desktop mode the engine is listed only when `libzynelectra.so` is found.

## The runtime

- **The library**: `$ZYNTHIAN_ELECTRA_LIB`, else `libzynelectra.so` in `ZYNTHIAN_LIB_DIR`
  (`/usr/lib/zynthian` on Nura), else `zynlibs/zynelectra/build/`, else the dynamic linker's search
  (`/usr/lib`, where electra-one's package puts it). Since electra-one ab7b850 the library stages
  presets and states itself (C++ ports of its load and state tools): no python3, no `tools/`,
  no child processes (`ze_options.tools_dir` is ignored).
- **One runtime per process**, created when the first Electra processor is made (instance
  directory `$ZYNTHIAN_MY_DATA_DIR/electra/runtime`; JACK transport, clock on MIDI IO 1, lanes at
  200/s), kept until zynthian exits (`ze_destroy` from `atexit`).
- **Slots**: processor `electra-NN` gets slot NN-1 (0-71; another free one if taken); at most 16
  sources. The source and its JACK client (`electra-NN`, M3's ports, `midi_out` = MIDI IO 1 as
  `--jack-out din1`, `$ZYNTHIAN_ELECTRA_JACK_OUT`) come with the first preset load
  (`ze_source_load`); later loads keep the client and its connections. Autoconnect is asked to
  connect the new client.
- **Threads**:
  - one **worker** (`electra worker`) runs `ze_create` and every load, unload, state restore and
    state save, and the page views of a regeneration: they may not overlap (ZE_EBUSY), and
    `ze_source_load`/`ze_state_set` stage the files on the calling thread. The engine's
    `set_preset`/`set_plugin_state`/`get_plugin_state`/`stop` wait for their task (their callers
    wait as for any engine), so a snapshot load stays in order;
  - the **poller** (`electra poller`) reads the value, view and lane rings 100 times a second,
    the log ring 10 times a second, and asks `ze_alive` (lock-free) each tick: once it says dead
    the log is read at once (the cause), the rings hand out what is left and then raise ZE_EDEAD;
  - any other thread (the UI's, the modulation scheduler's) only queues: `ze_set_value`,
    `ze_widget_watch`, `ze_touch_control`, `ze_pot_control` with timeout 0.
  The firmware thread (and the JACK clients' threads) are the library's; the firmware thread
  inherits the worker's name.
- **Controllers**: `ze_pages`, then `ze_page_view` of every shown page (and the current one) by
  id, no paging, into the same `params_from_pages` as M4, so the zctrls are identical. A zctrl
  change: `ze_set_value(slot, control, value_id, get_send_value())` (lists: the item's value;
  triggers: max then min). Value events (`ze_read_values`, ZE_ORIGIN_* as 7E 63's origins) set the
  zctrls with M4's feedback rules (own echoes, modulated controllers, a change from zynthian in the
  last 0.3 s, the restore window). `CONTROLS_CHANGED` (after every load, and when Lua renames,
  hides or re-ranges) re-reads the page views on the worker and regenerates the zctrls only when
  their structure changed; a value or view ring overflow re-reads the page views and also takes
  their values. `CHANGED`/`PAGE_SWITCHED` aren't used by the zctrls (values come as value events).
- **Lanes**: `ze_read_lanes` (the latest-value table) → `ModulationSource.push`, ids as M4's
  `proc:<id>:1.1.<name>` (bank 1 slot 1 whatever the runtime slot: one source per engine, so
  bindings don't depend on the runtime slot); ranges from `ze_lanes(slot)` read 1, 4
  and 12 s after a load, as M4's `lanes list`.
- **State**: `ze_state_get(slot)` (on the worker, never timeout 0), saved as M4's plugin state
  (`electra-state` 1) in the one-preset form: the preset in slot 1, foreground, not pinned
  (`portable_state`, electra-one `state_tool.py into_slot`), so the snapshot doesn't depend on
  runtime slots. Restore: `ze_state_set(slot)` into the processor's slot, which keeps its JACK
  client; a slot without a source yet (a state without a preset to load first) gets the state's
  preset loaded from the state (`presets/state-preset.epr`) first, for the client.
- **Transport**: the runtime follows JACK transport once for all sources; a source that runs its
  onReady while the transport rolls (a load, a state restore) gets Song Position and Continue
  for itself alone (M4's transport reposition through zynseq is gone). Since API 4 a source loaded
while rolling joins just before the next bar's downbeat (it waits up to a bar, playing nothing
before its Continue), on the running sources' step; a roll's Start is followed by the bar's
downbeat clock at once.
- **Electra SysEx** (`F0 00 21 45 ...`) on a source's Port 1/2 in is dropped by the library (API
  4; `ze_stats` `midiIn.sysexIgnored`, a log line a second at most): the reboot SysEx there no
  longer stops the runtime.
- **ZE_EDEAD** (the firmware asked for a reset; before API 4 e.g. the reboot SysEx `F0 00 21 45
  7F 78 F7` on a source's input): the runtime is gone for this
  session. Logged, "Electra runtime stopped, restart the UI" shown once (a snapshot reload can't
  bring it back: one runtime per process), the lanes are
  unregistered, calls fail at once; nothing is recreated (one `ze_create` per process: a new
  Electra processor fails until zynthian restarts). The sources' JACK clients stay until
  zynthian's exit, where `ze_destroy` closes them (API 4: also a dead runtime's).
- **Lua watchdog** (API 7): the runtime is created with `lua_watchdog_ms` 250: a preset's Lua running
  longer than that in one main-loop pass gets a Lua error, the other sources go on; the library logs
  it as a warning (slot and function) and counts it in `ze_stats` `luaWatchdog`.
- **Log**: the log ring goes to zynthian's log as `Electra: <line>` at the wrapper's
  `LOG_SEVERITY` as it is: the library (electra-one fd44042) sorts its lines, errors and warnings
  only when they are (a refused preset: error; ignored Electra SysEx: warning), routine
  output, ZE_LOG_LUA (the scripts' print) and ZE_LOG_TRACE at debug; it no longer produces
  ZE_LOG_INFO / ZE_LOG_HOST, so zynthian's INFO stays quiet (the engine logs each load's result).


## Library vs M4's processes (measured before the removal)

Compare Qt VM (Alpine edge x86-64, pipewire-jack 48 kHz/256), electra-one 0437cfd's library and
the older standalone (the 0437cfd standalone doesn't link on musl, issues log), the M5 snapshot
setup: Euclidean 1.2 (CLK SRC MIDI) into Nekobi, Send LFO's lane bound to Nekobi's cutoff (depth
0.5), resonance and env mod.

| | library | process |
| --- | --- | --- |
| 1. Euclidean in zynseq's tempo, E(5,16) at 100 BPM | intervals on the 16th grid (0.15 s), sd 0.05-0.07 ms (after a start: ~0.9 ms, max 2-4 ms), mean 0.4773 s (expected 0.48); Nekobi peak 0.14 | sd 0.04 ms, max 0.15 ms; Nekobi peak 0.14 |
| same at 140 BPM | sd 0.70 ms, max 1.47 ms (E(6,16)) | sd 0.92 ms, max 1.51 ms |
| 2. Send LFO's lane → cutoff 25 | 0..75, 135 changes in 4 s | 0..75, 141 changes in 4 s |
| 3. snapshot save, change, load | PULSES and the bindings back, E(5,16) plays; load 1.47 s | PULSES and the bindings back, E(3,16) plays; load 5.6 s |
| preset load / state restore (rolling) | 0.17 s / 0.27 s | not measured |
| CPU (2 sources, rolling), % of a core | zynthian 26-27 % (firmware thread ~4 %, poller ~1 %) | zynthian 20-21 % + emulators 7.1 + 7.3 % + bridges 0.7 + 0.7 % = ~36 % |
| RSS | zynthian 352-354 MB | zynthian 328 MB + 26 + 24 + 18 + 18 MB = 414 MB |

- Two sources in one runtime (Euclidean and Send LFO), each on its own client, no crosstalk.
- A source loaded while the transport rolls (0.17 s): the other source played on without a gap
  (stats: one join, no Stop or Continue for it; its notes moved by up to 16 ms during the load:
  the firmware thread is busy with the load). At 0437cfd a joined Euclidean played one clock pulse early (-24
  to -26 ms at 100 BPM) and one 16th ahead in its pattern; with API 4 (4e29b28) it joins at the
  next bar's downbeat on the running source's step: E(5,16) in both, steps {0,3,6,9,12}, onsets
  within 0.04 ms of the running source's, nothing before the join (2 runs).
- `electra-m5.zss` (saved with the process backend) loads on the library backend (PULSES 6,
  E(6,16), the lane and its bindings); a snapshot saved with the library loads with the process
  backend too (the one-preset slot-1 form).
- Every transport start: one stall and one relocation in the runtime's stats.

## MIDI and transport

- The processor is a MIDI Tool, so `zynthian_chain._rebuild_midi_routes` connects
  `<jackname>:midi_out` (its first MIDI output) to the synth, and autoconnect feeds the chain's zmop
  into `Port 1 in` (its first input). No autoconnect special case.
- **jackname** `electra-NN` from `get_next_jackname("electra")` (two digits: no name is a prefix of
  another, as autoconnect's `get_ports()` takes a regular expression); the instance directory
  `$ZYNTHIAN_MY_DATA_DIR/electra/<jackname>/` holds `state.json` and a state's staged preset.
- **`midi_out` = MIDI IO port 1** (`din1`): the sequencer presets send there by default
  (Euclidean's and Cartesian's OUT IFACE is "MIDI IO", port 1). `$ZYNTHIAN_ELECTRA_JACK_OUT`
  changes it (`port1` for presets that send on USB Dev port 1, `port2`, `din2`, `ctrl`, `merge`).
  Euclidean's "USB Dev" output actually goes to USB Dev port 2 (a preset bug), so `din1` is what
  works with the community presets as they are.
- **Transport**: zynseq is the JACK timebase master; the runtime turns JACK transport into MIDI
  clock, Start/Stop/Continue and Song Position on MIDI IO port 1 (the clock port) of every
  source. Euclidean follows it with CLK SRC "MIDI Clock" (it comes with "Internal": set it on its
  Config page).
- **zynseq's JACK position** had to be fixed for this (commit "zynseq: the JACK position's tick
  moves within the beat"): its tick never moved and its bar stayed 1, so followers saw the position
  in beat steps, jumping back at each bar. The runtime also interpolates a stalled tick.

## Presets

- Files `*.eproj` and `*.epr`; banks are the subdirectories of `$ZYNTHIAN_MY_DATA_DIR/presets/electra`
  (User) and `<zynthian-data>/presets/electra` (System); USB storage as for other engines.
- electra-one bundles no presets: electra-one's `data/` (untracked, the community presets
  downloaded from electra.one: "Euclidean 1.2.eproj", "CARTESIAN 1.0.eproj", "Send LFO.eproj", ...)
  is where they come from. A package would install some into the system bank.
- Loading: `ze_source_load` of the file itself (an `.epr`'s sibling `.lua` with it), then the
  controllers are read.

## One entry per preset

Each preset of the User and System banks is an engine of its own in the engine list, as jalv's
LV2 plugins are (`JV/<plugin>`): `EL/<preset>`, e.g. "Euclidean 1.2" right in the MIDI Tool list.

- `zynthian_lv2.add_electra_preset_engines()` makes them at each load of the engine list (startup,
  a changed engine config) from `zynthian_engine_electra.get_preset_entries()`: the banks'
  presets (the bank folders of `root_bank_dirs`, the presets' titles as the preset list makes
  them), type MIDI Tool, category the bank folder's when it is a MIDI Tool category, else the generic
  entry's (Sequencer), description "Lua MIDI script", enabled; the file in the entry's `PRESET`. A
  name in both banks: the User bank's. USB storage and presets outside a bank folder get no entry
  (the generic entry plays them). Listed just before the generic entry.
- In memory only: `save_engines` leaves them out of the engine config, so webconf's engine page
  doesn't list or change them (enabled/disabled is not kept). A preset added later shows up at the
  next load of the engine list (a restart).
- All are served by `zynthian_engine_electra` ("EL" in `engine2class`), one engine per processor
  keyed `EL/<n>` as the generic entry's (`start_engine`). The engine's nickname stays "EL" (one
  favourites file).
- A processor made from one loads its preset at once (`zynthian_engine_electra.add_processor`:
  bank and preset selected, so no bank/preset screen follows); its bank and preset lists switch
  to another preset as usual.
- The generic entry "EL" stays for presets without an entry and old snapshots. Its visible title and
  description are `zynthian_lv2.ELECTRA_TITLE` / `ELECTRA_DESCR` ("Lua Sources", "Lua MIDI scripts
  (plays Electra One presets)"), set over the engine config's at each load: renaming is one line.
- Snapshots store the processor's engine code: `EL/<preset>` for a processor from an entry (restored
  from it, the snapshot's preset and state over the one loaded at start), `EL` as before otherwise.
  Old snapshots with `EL` and a preset restore unchanged. A snapshot whose `EL/<preset>` has no
  file any more makes no processor and logs "Engine 'EL/<preset>' not found: no Electra preset
  '<preset>'!" (as a missing LV2 plugin).
- Tests: `tests/integration/test_electra_entries.py`.

## Controllers

- **One zctrl per control value** (`params_from_pages`), symbol `e<controlId>` or
  `e<controlId>_<valueId>`:
  - a value with overlay items: a list, the labels the items' labels, the zctrl's value the item's
    index (page views and value events give the index; `ze_set_value` takes the item's value, converted);
  - a pad: a toggle (on/off at the value's min/max); a momentary pad: a trigger (max, then min);
  - other values: numbers in the value's display range (integers when min/max/value are);
  - text boxes and controls without values: none;
  - invisible controls: `not_on_gui`.
  Names are the control's name (and the value id for multi-value controls: Euclidean's PATTERNS
  quick1..8, en1..7). Group = Electra page; screens of 4 per page in the page's order (control set,
  row, column), named after the page ("Config", "Config 2", ...). Euclidean: 184 zctrls, 49 screens.
- **Setting** with `zctrl.get_send_value()` (`ze_set_value`, queued): modulation works on all but
  triggers (up to 16 sends per tick).
- **Regenerated on every preset load and state restore** and on `CONTROLS_CHANGED` when the
  structure changed (sfizz's pattern: `_ctrls`, `_ctrl_screens`, `processor.refresh_controllers()`,
  a controller screens signal). Bindings and MIDI learn of symbols that stay keep working; the base
  `get_controllers_dict` drops the MIDI learn of symbols that are gone.
- Not yet: relative controls get absolute values.

## Lua widgets (L4 part 2)

Custom controls with a Lua paint callback (page view `"custom": true, "hasPaint": true`: Euclidean's
PATTERNS grid, QUICK MODE, RUN, Cartesian's STEP cells, ...) are drawn by zynthian's electra layout
from the runtime's display lists (docs/qt-electra-layout.md "Widget cells"; electra-one
`docs/electra-display-list.md`, `docs/zynthian-inprocess-plan.md` §12). The engine's side:

- **Descriptions**: `widgets_from_pages` (with the zctrls, on every regeneration; part of the
  structure signature): control id, name, page, bounds, cell, span, `inputs` (potId, valueId), the
  symbols of its values (they stay zctrls: MIDI learn, modulation, the other layouts) and its place
  in the page's order (`before` / `after`: the neighbouring shown zctrls). `get_electra_widgets()`.
- **The visible set**: `widget_watch(control, on)` = `ze_widget_watch(slot, control, on, 0)`
  (queued, any thread); the layout watches the widgets of the page it shows and unwatches them when
  they go (page, slot, layout, chain control hidden). Watched widgets are recorded at once and when
  dirty, at most `widget_rate` (30) times a second.
- **Frames**: the poller collects `ZE_VIEW_FRAME_READY` (slot, page, control) per tick and reads
  each widget once (`ze_widget_frame`: one thread only), keeps the bytes and generation
  (`widget_frame(control)`) and calls `frame_listeners(engine, control)` on its thread (the Qt
  layout queues them to the UI thread).
- **Touch**: `widget_touch(control, event, x, y, id)` = `ze_touch_control(..., 0)` (queued), the
  caller's gestures (CLICK / DOUBLECLICK after the UP); nothing for a widget whose page view says
  `hasTouchCallback` false.
- **Knobs**: `widget_pot(control, pot, event, detents, fine)` = `ze_pot_control(slot, control, pot,
  event, steps, 0)` (queued) for a widget whose page view says `hasPotCallback` (API 4): a turn as
  ZE_POT_TURN, `POT_STEPS_PER_DETENT` (3) knob steps (1/64 turn) a detent, fine ZE_POT_TURN_FINE
  (1/512 turn) with as many; the library scales them as the unit scales its knob for the value,
  banking remainders until ZE_POT_TOUCH_UP (electra-one's recommendation for a 24-detent
  encoder). Without knob callbacks a turn steps the zctrl of its input's value instead, as the
  unit's knob would.
- **Options**: the runtime is created with `widget_op_cap` 4096 and `widget_rate` 30 (API 3).

## The Electra's own placement

`native_pages(pages, params, widgets)` (`get_electra_pages()`, made with the controllers): per
page view its shown controls with their cell and span on the mk2 grid, colour, value symbols and
the symbol their knob turns, and the page view's groups (`page_groups`, electra-one 6d0fe2e: the
shown ones with their name, colour, variant, cell and span; Lua's changes raise CONTROLS_CHANGED
and are part of the controllers' signature, so they are read again). The electra layout places an Electra source's pages with it (docs/qt-electra-layout.md
"Native placement").

## Lanes

- Each lane becomes `ModulationSource("proc:<processor id>:1.1.<name>", name="<preset>: <name>",
  owner=processor)`, registered with `state_manager.modulation`:
  - at its first sample, or from `ze_lanes` (read 1, 4 and 12 s after a load, so a pipe is offered
    before it sends);
  - its range: what the engine has seen merged with `ze_lanes`' min/max: `-1..1` bipolar, `0..1`
    unipolar, `raw` normalised by min/max to 0..1; the source's `bipolar` follows when the range
    grows (an LFO in its first half cycle looks like 0..1);
  - `push()` of each new sample (Send LFO: 50/s; the poller reads at 100/s, the manager ticks at
    100 Hz).
- Unregistered on a preset change, a state restore, removal and ZE_EDEAD; bindings from them stay
  (dormant: the same lane id comes back with the same preset). The id form `proc:<id>:...` follows
  snapshot merges.

## State

- Saved as the processor's **plugin state** in the snapshot, the per-processor hook
  `get_plugin_state()` / `set_plugin_state()` that jalv's LV2 state uses (docs/snapshot-plugin-state.md:
  `zs3` → `zs3-0` → `processors` → `<id>` → `"lv2_state"`): `ze_state_get` into
  `<instance>/state.json`, the file's JSON (format `electra-state` 1: the preset with its epr, Lua,
  data and values, in the one-preset slot-1 form; Euclidean's ~320 KB). On load
  `processor.set_state()` loads the bank/preset first, then `set_plugin_state()` writes the file
  and calls `ze_state_set` (30 s), then the controllers are read again and the lanes listed; the
  zctrl values follow from the ZS3. M4's snapshots (process-saved) have the same form and load.
- Not `get_extended_config()` as planned: the snapshot keys the engines' extended config by engine
  key (`EL/3`) but `chain_manager.set_state()` looks it up by engine code (`EL`), so a per-processor
  engine's config is saved and never restored; and it is per engine, not per processor.
- ZS3s keep the zctrl values (as for any engine), not the runtime's state. Recalling a ZS3 with the
  preset already loaded doesn't load it again (`set_preset` during `processor.set_state()` with the
  same file: a load would restart the sequencer and lose its script's state); the values follow as
  zctrl values. Another preset is loaded.
- The modulation bindings are the manager's (per ZS3, docs/modulation.md); their sources come back
  with the lanes.

Checked in the Qt VM (library): Euclidean (PULSES 5) and Send LFO (lane bound to Nekobi's cutoff,
depth 0.5) saved; PULSES changed and the bindings removed; the snapshot loaded (1.5 s): PULSES 5
back (Euclidean plays E(5,16)), the lane registered and the bindings modulating cutoff 25 → 0..75
again. `electra-m5.zss` (saved by M4's processes) loads the same way.

## Pinned

Each source runs while its processor exists, whichever chain is shown: nothing suspends them.

## Tests

- `tests/unit/test_electra_engine.py`: widget descriptions from L3 page views (ccda557), the
  visible set, one frame read per widget and tick and its listeners, touch, knobs (ZE_POT_TURN /
  _FINE by the page view's flags, a widget without callbacks stepping the zctrl and taking no
  touch), a new preset forgetting them,
  API 3's options; zctrls from recorded page views (`tests/unit/data/electra/`,
  recorded with electra-one ff9bc02: Send LFO's two pages, Euclidean's Patterns and Ch 1-3), lane
  ranges, and the engine and runtime against a fake of the zynelectra wrapper: the library path, a
  library that can't be used (one notice, no processor), the one worker (loads never overlap, never
  on the caller's thread), zctrls, `ze_set_value` (send value, lists, triggers), value events and
  the feedback rules, `CONTROLS_CHANGED`, ring overflow, lanes and their ids, the state round trip
  (portable form, a state into a slot without a source), ZE_EDEAD (from a call, and from `ze_alive` with
  the rings drained first), the log levels, `ze_destroy` at exit.
- `tests/native/zynseq/test_sequence.py::test_jack_position_moves_within_the_beat_and_counts_bars`.
- End to end: the Qt QEMU VM with the library built there (below), `ZYNTHIAN_ELECTRA_LIB` pointing
  at it.

## Testing on a device or VM: tools/sync_electra.sh

Without a package, `tools/sync_electra.sh` builds the engine from a local electra-one checkout on
the device (`-V` the QEMU VM, `NURA_VM_PORT`/`-P` for its port) and installs it where zynthian
finds it: `/usr/lib/zynthian/libzynelectra.so` and `/usr/lib/zynthian/qml/ElectraWidget/`. It also
copies the checkout's `data/*.eproj` into the User bank `presets/electra/Sources` (`-b BANK`;
`-p` presets only). The checkout comes from `$ELECTRA_ONE_SRC` (or `-s SRC`); `-R` restarts
zynthian afterwards, `-n` is a dry run.

```sh
export ELECTRA_ONE_SRC=~/bastel/github/electra-one
NURA_VM_PORT=2242 tools/sync_electra.sh -V -R
```

The target needs the build dependencies below (it configures `build/` once). An
`export ZYNTHIAN_ELECTRA_LIB`/`ZYNTHIAN_ELECTRA_QML` in zynthian_envars.sh overrides the
installed paths (the script warns).

## Building libzynelectra.so and ElectraWidget for Nura (for a nura-builds recipe)

electra-one ccda557 in the compare Qt VM (Alpine edge x86-64, Qt 6.12.0, PySide6 6.12.0), the library
and the QML module:

```
apk add cmake samurai g++ zlib-dev alsa-lib-dev pipewire-jack-dev qt6-qtdeclarative-dev
cmake -S . -B build -G Ninja -DHIRES=OFF -DWIDGET=ON
ninja -C build zynelectra electrawidget
```

- `qt6-qtdeclarative-dev` pulls `qt6-qtbase-dev` and `qt6-qtshadertools-dev` (about 1.3 GB unpacked
  with the static registrar: the VM's 7 GB disk needed `apk cache clean` first). Build-time only:
  the module's NEEDED are libQt6Quick, Gui, Qml, Core (.so.6) and the C++ runtime.
- `build/qml/ElectraWidget/` (qmldir, libelectrawidget.so, qmltypes): a package installs it as
  `/usr/lib/zynthian/qml/ElectraWidget` (or `qml/` beside the library); zynthian finds it there,
  next to `libzynelectra.so` or by `$ZYNTHIAN_ELECTRA_QML`.
- The standalone `build/electra` links on musl since 4e29b28 (`ninja -C build electra`); zynthian
  doesn't need it.

### At 0437cfd (L4 part 1)

electra-one (master 0437cfd) built in the Qt VM (Alpine edge x86-64), headless:

```
apk add cmake samurai g++ zlib-dev alsa-lib-dev pipewire-jack-dev
cmake -S . -B build -G Ninja -DHIRES=OFF && cmake --build build
```

- `build/libzynelectra.so` (no Qt); JACK and ALSA by pkg-config. Sources: the repository with its
  submodule `firmware-mk1`.
- At 0437cfd the standalone `build/electra` fails to link on musl ("hidden symbol `__wrap_malloc'
  ... referenced by DSO"); the library links. Not needed by zynthian.
- Install (electra-one's plan, §8 answer 3): `/usr/lib/libzynelectra.so` (and the ElectraWidget
  QML module). Since ab7b850 neither `tools/` nor `python3` is needed at run time.
