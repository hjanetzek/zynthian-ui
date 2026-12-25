# The Anton engine (AT)

`zyngine/zynthian_engine_anton.py` runs Electra One presets as a **MIDI Tool** of a chain: the
presets (sequencers, LFOs: Euclidean, Cartesian, Send LFO, other community presets) play the
chain's synth in zynseq's tempo, show their controls as zctrls, offer their data pipes ("lanes")
as modulation sources (docs/modulation.md), and keep their state in snapshots. They run as
*sources* of one Anton runtime inside zynthian's process: Anton's `libanton.so.1` (repository
anton-ctrl, checked out as `~/bastel/github/electra-one`; its `include/anton.h`, README "The
library", `docs/zynthian-inprocess-plan.md` §8, §10-§11; ANTON_API_VERSION 8, now 17), through the ctypes
wrapper `zynlibs/anton/anton.py` (Anton's file, copied unchanged, with the display list replayer `anton_widget.py`) and `zyngine/zynthian_anton_runtime.py`. Plan: electra-one
`docs/zynthian-page-model.md` §4, §9, §12 (M4) and the in-process plan (L4).

M4 ran one emulator process per processor (electra-one's standalone `electra`, headless) with a
SysEx bridge process for its controllers; it was replaced by the library after L4's comparison
(below) and removed. The standalone stays in electra-one for debugging outside zynthian.

There is no fallback: if the library can't be loaded, speaks another API version or `anton_create`
fails, the error is logged, the UI shows "Anton engine unavailable: <reason>" once, and the
processor isn't made. In desktop mode the engine is listed only when `libanton.so.1` is found.

Anton was called electra-one until 2026-12-06 (its `docs/rename-plan.md`): `libzynelectra.so`,
the wrapper `zynlibs/zynelectra/`, the QML module `ElectraWidget`, the engine code `EL`, jacknames
`electra-NN`, the directories `<my-data>/electra` and `presets/electra`, the settings
`ZYNTHIAN_ELECTRA_*`. zynthian-ui followed in R4 without migration: snapshots and settings with
the old names aren't read any more (the shared test snapshots were rewritten).

## The runtime

- **The library**: `$ZYNTHIAN_ANTON_LIB`, else `libanton.so.1` in `ZYNTHIAN_LIB_DIR`
  (`/usr/lib/zynthian` on Nura), else `zynlibs/anton/build/`, else the dynamic linker's search
  (`/usr/lib/libanton.so.1`, where nura-builds' `anton-ctrl` package puts it; also `libanton.so`
  in `ZYNTHIAN_LIB_DIR`). Since electra-one ab7b850 the library stages
  presets and states itself (C++ ports of its load and state tools): no python3, no `tools/`,
  no child processes (`anton_options.tools_dir` is ignored).
- **One runtime per process**, created when the first Anton processor is made (instance
  directory `$ZYNTHIAN_MY_DATA_DIR/anton/runtime`; JACK transport, clock on MIDI IO 1;
  `lane_rate` 200/s, which throttles only the latest-value table zynthian no longer reads), kept until zynthian exits (`anton_destroy` from `atexit`).
- **Slots**: processor `anton-NN` gets slot NN-1 (0-71; another free one if taken); at most 16
  sources. The source and its JACK client (`anton-NN`, M3's ports, `midi_out` = MIDI IO 1 as
  `--jack-out din1`, `$ZYNTHIAN_ANTON_JACK_OUT`) come with the first preset load
  (`anton_source_load`); later loads keep the client and its connections. Autoconnect is asked to
  connect the new client.
- **Threads**:
  - one **worker** (`anton worker`) runs `anton_create` and every load, unload, state restore and
    state save, and the page views of a regeneration: they may not overlap (ANTON_EBUSY), and
    `anton_source_load`/`anton_state_set` stage the files on the calling thread. The engine's
    `set_preset`/`set_plugin_state`/`get_plugin_state`/`stop` wait for their task (their callers
    wait as for any engine), so a snapshot load stays in order;
  - the **poller** (`anton poller`) reads the value, view and lane sample rings 100 times a second,
    the log ring 10 times a second, and asks `anton_alive` (lock-free) each tick: once it says dead
    the log is read at once (the cause), the rings hand out what is left and then raise ANTON_EDEAD;
  - any other thread (the UI's, the modulation scheduler's) only queues: `anton_set_value`,
    `anton_widget_watch`, `anton_touch_control`, `anton_pot_control` with timeout 0.
  The firmware thread (and the JACK clients' threads) are the library's; the firmware thread
  inherits the worker's name.
- **Controllers**: `anton_pages`, then `anton_page_view` of every shown page (and the current one) by
  id, no paging, into the same `params_from_pages` as M4, so the zctrls are identical. A zctrl
  change: `anton_set_value(slot, control, value_id, get_send_value())` (lists: the item's value;
  triggers: max then min). Value events (`anton_read_values`, ANTON_ORIGIN_* as 7E 63's origins) set the
  zctrls with M4's feedback rules (own echoes, modulated controllers, a change from zynthian in the
  last 0.3 s, the restore window). `CONTROLS_CHANGED` (after every load, and when Lua renames,
  hides or re-ranges) re-reads the page views on the worker and regenerates the zctrls only when
  their structure changed; a value or view ring overflow re-reads the page views and also takes
  their values. `CHANGED` isn't used (values come as value events). `PAGE_SWITCHED` (API 12: one
  per change of the source's current page, whoever made it) sets `current_page` and goes to the
  module's `page_listeners` (the Qt Grid layout follows it: docs/qt-grid-layout.md "Following the
  source's page"); a resync that finds the source on another page (a lost event after an
  overflow) reports it the same way. `page_screens(page)`: the zynthian screens of a page.
- **Lanes**: the runtime's own lane reader (API 14, `anton_lane_reader_*`: the bound lanes'
  timestamped samples, 200/s each) → by slot to the engines → `SampledSource.push_samples`, ids as M4's
  `proc:<id>:1.1.<name>` (bank 1 slot 1 whatever the runtime slot: one source per engine, so
  bindings don't depend on the runtime slot); ranges from `anton_lanes(slot)` read 1, 4
  and 12 s after a load, as M4's `lanes list`. "Lanes" below.
- **State**: `anton_state_get(slot)` (on the worker, never timeout 0), saved as M4's plugin state
  (`electra-state` 1) in the one-preset form: the preset in slot 1, foreground, not pinned
  (`portable_state`, electra-one `state_tool.py into_slot`), so the snapshot doesn't depend on
  runtime slots. Restore: `anton_state_set(slot)` into the processor's slot, which keeps its JACK
  client; a slot without a source yet (a state without a preset to load first) gets the state's
  preset loaded from the state (`presets/state-preset.epr`) first, for the client.
- **Transport**: the runtime follows JACK transport once for all sources; a source that runs its
  onReady while the transport rolls (a load, a state restore) gets Song Position and Continue
  for itself alone (M4's transport reposition through zynseq is gone). Since API 4 a source loaded
while rolling joins just before the next bar's downbeat (it waits up to a bar, playing nothing
before its Continue), on the running sources' step; a roll's Start is followed by the bar's
downbeat clock at once.
- **Electra SysEx** (`F0 00 21 45 ...`) on a source's Port 1/2 in is dropped by the library (API
  4; `anton_stats` `midiIn.sysexIgnored`, a log line a second at most): the reboot SysEx there no
  longer stops the runtime.
- **ANTON_EDEAD** (the firmware asked for a reset; before API 4 e.g. the reboot SysEx `F0 00 21 45
  7F 78 F7` on a source's input): the runtime is gone for this
  session. Logged, "Anton runtime stopped, restart the UI" shown once (a snapshot reload can't
  bring it back: one runtime per process), the lanes are
  unregistered, calls fail at once; nothing is recreated (one `anton_create` per process: a new
  Anton processor fails until zynthian restarts). The sources' JACK clients stay until
  zynthian's exit, where `anton_destroy` closes them (API 4: also a dead runtime's).
- **Lua watchdog** (API 7): the runtime is created with `lua_watchdog_ms` 250: a preset's Lua running
  longer than that in one main-loop pass gets a Lua error, the other sources go on; the library logs
  it as a warning (slot and function) and counts it in `anton_stats` `luaWatchdog`.
- **Log**: the log ring goes to zynthian's log as `Anton: <line>` at the wrapper's
  `LOG_SEVERITY` as it is: the library (electra-one fd44042) sorts its lines, errors and warnings
  only when they are (a refused preset: error; ignored Electra SysEx: warning), routine
  output, ANTON_LOG_LUA (the scripts' print) and ANTON_LOG_TRACE at debug; it no longer produces
  ANTON_LOG_INFO / ANTON_LOG_HOST, so zynthian's INFO stays quiet (the engine logs each load's result).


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
- **jackname** `anton-NN` from `get_next_jackname("anton")` (two digits: no name is a prefix of
  another, as autoconnect's `get_ports()` takes a regular expression); the instance directory
  `$ZYNTHIAN_MY_DATA_DIR/anton/<jackname>/` holds `state.json` and a state's staged preset.
- **`midi_out` = MIDI IO port 1** (`din1`): the sequencer presets send there by default
  (Euclidean's and Cartesian's OUT IFACE is "MIDI IO", port 1). `$ZYNTHIAN_ANTON_JACK_OUT`
  changes it (`port1` for presets that send on USB Dev port 1, `port2`, `din2`, `ctrl`, `merge`).
  Euclidean's "USB Dev" output actually goes to USB Dev port 2 (a preset bug), so `din1` is what
  works with the community presets as they are.
- **Since API 10** the library picks `midi_out`'s output from the preset's devices when no port map
  is given: the device port in `jack_out`'s family (`din1`: MIDI IO), so Acid Machine (device on
  port 2) plays from MIDI IO 2. The processor's port map ("Port map" below) overrides it.
- **Transport**: zynseq is the JACK timebase master; the runtime turns JACK transport into MIDI
  clock, Start/Stop/Continue and Song Position on MIDI IO port 1 (the clock port) of every
  source. Euclidean follows it with CLK SRC "MIDI Clock" (it comes with "Internal": set it on its
  Config page).
- **zynseq's JACK position** had to be fixed for this (commit "zynseq: the JACK position's tick
  moves within the beat"): its tick never moved and its bar stayed 1, so followers saw the position
  in beat steps, jumping back at each bar. The runtime also interpolates a stalled tick.

## Presets

- Files `*.eproj` and `*.epr`; banks are the subdirectories of `$ZYNTHIAN_MY_DATA_DIR/presets/anton`
  (User), `<zynthian-data>/presets/anton` and anton-ctrl's package presets
  `/usr/share/anton/presets` (`$ZYNTHIAN_ANTON_PRESETS`; both System); USB storage as for other
  engines. The package's own presets (e.g. `Automation/Basic_LFO.eproj`, native modulation: LFO,
  Dual LFO, Envelope, Steps, Random) come with the library, so they always match its API; a bank
  named after a MIDI Tool category (`Automation`) lists them under it.
- electra-one bundles no presets: electra-one's `data/` (untracked, the community presets
  downloaded from electra.one: "Euclidean 1.2.eproj", "CARTESIAN 1.0.eproj", "Send LFO.eproj", ...)
  is where they come from. A package would install some into the system bank.
- Loading: `anton_source_load` of the file itself (an `.epr`'s sibling `.lua` with it), then the
  controllers are read.

## One entry per preset

Each preset of the User and System banks is an engine of its own in the engine list, as jalv's
LV2 plugins are (`JV/<plugin>`): `AT/<preset>`, e.g. "Euclidean 1.2" right in the MIDI Tool list.

- `zynthian_lv2.add_anton_preset_engines()` makes them at each load of the engine list (startup,
  a changed engine config) from `zynthian_engine_anton.get_preset_entries()`: the banks'
  presets (the bank folders of `root_bank_dirs`, the presets' titles as the preset list makes
  them), type MIDI Tool, category the bank folder's when it is a MIDI Tool category, else the generic
  entry's (Sequencer), description "Lua MIDI script", enabled; the file in the entry's `PRESET`. A
  name in both banks: the User bank's. USB storage and presets outside a bank folder get no entry
  (the generic entry plays them). Listed just before the generic entry.
- In memory only: `save_engines` leaves them out of the engine config, so webconf's engine page
  doesn't list or change them (enabled/disabled is not kept). A preset added later shows up at the
  next load of the engine list (a restart).
- All are served by `zynthian_engine_anton` ("AT" in `engine2class`), one engine per processor
  keyed `AT/<n>` as the generic entry's (`start_engine`). The engine's nickname is "AT" (one
  favourites file, `AT.json`).
- A processor made from one loads its preset at once (`zynthian_engine_anton.add_processor`:
  bank and preset selected, so no bank/preset screen follows); its bank and preset lists switch
  to another preset as usual.
- The generic entry "AT" stays for presets without an entry. Its visible title and
  description are `zynthian_lv2.ANTON_TITLE` / `ANTON_DESCR` ("Lua Sources", "Lua MIDI scripts
  (plays Electra One presets)"), set over the engine config's at each load: renaming is one line.
- Snapshots store the processor's engine code: `AT/<preset>` for a processor from an entry (restored
  from it, the snapshot's preset and state over the one loaded at start), `AT` with its preset otherwise. A snapshot whose `AT/<preset>` has no
  file any more makes no processor and logs "Engine 'AT/<preset>' not found: no Anton preset
  '<preset>'!" (as a missing LV2 plugin).
- Tests: `tests/integration/test_anton_entries.py`.

## Controllers

- **One zctrl per control value** (`params_from_pages`), symbol `e<controlId>` or
  `e<controlId>_<valueId>`:
  - a value with overlay items: a list, the labels the items' labels, the zctrl's value the item's
    index (page views and value events give the index; `anton_set_value` takes the item's value, converted);
  - a pad: a toggle (on/off at the value's min/max); a momentary pad: a momentary trigger
    (held: max on press, min on release; see "Momentary pads"; elsewhere a trigger: max, then min);
  - other values: numbers in the value's display range (integers when min/max/value are);
  - text boxes and controls without values: none;
  - invisible controls: `not_on_gui`.
  Names are the control's name (and the value id for multi-value controls: Euclidean's PATTERNS
  quick1..8, en1..7). Group = Electra page; screens of 4 per page in the page's order (control set,
  row, column), named after the page ("Config", "Config 2", ...). Euclidean: 184 zctrls, 49 screens.
- **Setting** with `zctrl.get_send_value()` (`anton_set_value`, queued): modulation works on all but
  triggers (up to 16 sends per tick).
- **Regenerated on every preset load and state restore** and on `CONTROLS_CHANGED` when the
  structure changed (sfizz's pattern: `_ctrls`, `_ctrl_screens`, `processor.refresh_controllers()`,
  a controller screens signal). Bindings and MIDI learn of symbols that stay keep working; the base
  `get_controllers_dict` drops the MIDI learn of symbols that are gone.
- Not yet: relative controls get absolute values.

### Value texts

- The library gives each value's text as the unit shows it (the preset's Lua formatter, an
  overlay label): the page views' `values[].text` and every value event's `text`
  (`anton_value_event.text`). The engine keeps it per number value (`AntonParam.texts`: display
  value => text, from the page views at each regeneration and from value events of every origin,
  the echoes of zynthian's own changes and of modulated values too; at most `TEXTS_MAX`).
- Shown through the general hook `zctrl.value_text_fn` (the engine's `value_text`):
  `get_value2label()` returns it, so every layout that shows a value label has it (the Qt grid and
  native cells, the controller slots, the detail view, control_xy, drivers' displays); Tk's
  controller takes it as well (`get_engine_text`). A text that changes without the value calls
  `zctrl.value_text_changed()` (`text_serial`, `is_dirty`) so the cells redraw.
- No text known for the value (a value not seen yet, a value event without text): the label as
  before (the raw number). Lists keep their items' labels, toggles off/on.
- A value zynthian sends whose text isn't known yet keeps the **previous text** until its echo
  brings the new one (a few ms; at most `TEXT_HOLD`, 0.5 s), so the centred value doesn't flicker
  through the raw number. An echo without a text, or the timeout, ends it (the raw number). Not
  while modulated (the base is shown, the library sees the effective value).
- A list's or toggle's change may change how the numbers are formatted (a rate in Hz or note
  values): the numbers' texts are read again from the page views (a resync); their caches then
  start again from the current value's text.
- Modulated: the base's text, as the UI shows the base (docs/modulation.md); the library only
  sees effective values then, so a base value never sent before shows the raw number until it
  is. (No library call formats an arbitrary value.)

### Momentary pads

- `zctrl.is_momentary` (with `is_trigger`): `zctrl.press(True)` / `press(False)` call
  `send_controller_press(zctrl, on)` once per change; the engine sends the pad's maximum on press
  and its minimum on release (`anton_set_value`, queued), so the gate lasts the press (Envelope's
  Trigger: attack to sustain while held, release when let go). A release of a pad that isn't held
  sends nothing.
- Held pads are let go (`release_pads`: the release sent, the zctrls unpressed) before a preset
  load and a state restore, when the controls are regenerated, when the processor is removed or
  the slot ends, and when the runtime dies.
- Qt Grid cells (`GridCellTouch`): touch and mouse down press, up (or a drag taking the point
  over) releases; the tap fires nothing, a long press opens no options while held; a cell that
  goes while held lets go; the cell is lit while held. V5 knob pushes: the CUIA thread reports a
  knob's push down and up (`_zynpot_push`), chain control holds the knob's momentary controller
  (`zynpot_push`) and that push's S/B/L actions are skipped.
- Other layouts (Tk, the 4-controller slots by touch) still fire the trigger (press and release
  at once). Toggle pads stay toggles.

## Lua widgets (L4 part 2)

Custom controls with a Lua paint callback (page view `"custom": true, "hasPaint": true`: Euclidean's
PATTERNS grid, QUICK MODE, RUN, Cartesian's STEP cells, ...) are drawn by zynthian's Grid layout
from the runtime's display lists (docs/qt-grid-layout.md "Widget cells"; electra-one
`docs/display-list.md`, `docs/zynthian-inprocess-plan.md` §12). The engine's side:

- **Descriptions**: `widgets_from_pages` (with the zctrls, on every regeneration; part of the
  structure signature): control id, name, page, bounds, cell, span, `inputs` (potId, valueId), the
  symbols of its values (they stay zctrls: MIDI learn, modulation, the other layouts) and its place
  in the page's order (`before` / `after`: the neighbouring shown zctrls). `get_anton_widgets()`.
- **The visible set**: `widget_watch(control, on)` = `anton_widget_watch(slot, control, on, 0)`
  (queued, any thread); the layout watches the widgets of the page it shows and unwatches them when
  they go (page, slot, layout, chain control hidden). Watched widgets are recorded at once and when
  dirty, at most `widget_rate` (30) times a second.
- **Frames**: the poller collects `ANTON_VIEW_FRAME_READY` (slot, page, control) per tick and reads
  each widget once (`anton_widget_frame`: one thread only), keeps the bytes and generation
  (`widget_frame(control)`) and calls `frame_listeners(engine, control)` on its thread (the Qt
  layout queues them to the UI thread).
- **Touch**: `widget_touch(control, event, x, y, id)` = `anton_touch_control(..., 0)` (queued), the
  caller's gestures (CLICK / DOUBLECLICK after the UP); nothing for a widget whose page view says
  `hasTouchCallback` false.
- **Knobs**: `widget_pot(control, pot, event, detents, fine)` = `anton_pot_control(slot, control, pot,
  event, steps, 0)` (queued) for a widget whose page view says `hasPotCallback` (API 4): a turn as
  ANTON_POT_TURN, `POT_STEPS_PER_DETENT` (3) knob steps (1/64 turn) a detent, fine ANTON_POT_TURN_FINE
  (1/512 turn) with as many; the library scales them as the unit scales its knob for the value,
  banking remainders until ANTON_POT_TOUCH_UP (electra-one's recommendation for a 24-detent
  encoder). Without knob callbacks a turn steps the zctrl of its input's value instead, as the
  unit's knob would.
- **Options**: the runtime is created with `widget_op_cap` 4096 and `widget_rate` 30 (API 3).

## The Electra's own placement

`native_pages(pages, params, widgets)` (`get_anton_pages()`, made with the controllers): per
page view its shown controls with their cell and span on the mk2 grid, colour, value symbols and
the symbol their knob turns, and the page view's groups (`page_groups`, electra-one 6d0fe2e: the
shown ones with their name, colour, variant, cell and span; Lua's changes raise CONTROLS_CHANGED
and are part of the controllers' signature, so they are read again). The electra layout places an Anton source's pages with it (docs/qt-grid-layout.md
"Native placement").

## Mini presets

Status: 2026-12-14, library API 11 (anton-ctrl aa0d8e7, its `docs/mini-plan.md`); checked in a
Qt VM with anton-ctrl's Grid_Test_Mini and HARP 2.4 (zynthian-stuff `screenshots/anton-mini/`).

An Electra One **Mini** preset (4 x 2 controls a page, 8 push encoders, four context buttons
under the grid) stays a Mini preset in the library: its page views report `"grid":
{"columns":4,"rows":2,"device":"mini"}`, cells in the Mini's grid, the Mini's pots (1-4 the upper
row, 5-8 the lower, 9-12 the context buttons, switches only) and `"buttons"` (the four slots with
their control); `anton_pages` gives the `"device"`.

- **The layout of a project** (the processor's, "Layout: ..." in the processor options next to
  Outputs, Qt and Tk): **Auto** (the default: the mk2 layout when the project has one with
  controls, else the Mini's; with chain control's layout Grid Mini 4x2 the Mini's when the
  project has one, see below), **mk2** or **Mini**; the picker offers Auto and the layouts the
  preset file has (`project_layouts`: an editor project's layouts with controls; an older project
  or an `.epr` has the one it was made for). Set with `anton_source_layout` before **every** load
  (the library keeps it per slot), the state's first load too (an `.epr` ignores it). A choice
  loads the preset again (its script starts again). A layout the project lacks (a snapshot's,
  the preset changed since) loads the project's own instead of nothing (logged).
- **In the snapshot**: beside the plugin state as `zynthian_layout` (left out for Auto), as the
  port map; the library's state file doesn't get it (the state carries the converted preset).
- **Auto follows chain control's layout** (`resolve_layout`, `control_grid_layout`): in Grid
  Mini 4x2 (`AUTO_MINI_GRIDS`) a load passes "mini" when the project has a Mini layout, else
  "auto" (the library's: mk2, packed into 4 x 2 pages by the Grid model as before); in any other
  layout "auto". The layout is chain control's effective one as its screen reports it
  (`shared_selection.grid_layout`), without a screen (Tk, headless) the configured
  `ZYNTHIAN_QT_CONTROL_LAYOUT`. The picker says what Auto gives the loaded preset now: "Auto
  (Mini)", "Auto (mk2)". A chosen mk2 or Mini stays as chosen.
  **A layout switch** (Admin, the theme; `SS_GUI_CONTROL_GRID_LAYOUT`) reloads **at once**, on a
  thread of the engine's own, every source on Auto whose layout it changes (`cb_grid_layout`:
  the resolved layout differs from the one its last load passed), shown or not: the same reload
  as a choice in the picker (its script starts again). Switches that don't change it (Grid <->
  V5, a project without a Mini layout, a chosen layout) reload nothing. A snapshot keeps Auto as
  Auto; its state carries the converted preset in the layout it was saved with, so a restored
  source shows that layout until a switch changes Auto's layout (then the preset file is loaded
  again) or the preset is loaded again.
- **native_pages** gives each page its `grid` and, for a Mini preset, `buttons`: the four context
  buttons (control, name, colour, value symbols, pot 9-12, `switch`), apart from the grid's
  controls (and the label band over them apart from the groups). Every control has its knob
  (`pot`, its first input) and `switch` (the page view's `hasSwitchCallback`).
- **Knob pushes** (API 12): `switch_control(control, pot, down)` sends `anton_switch_control`
  (queued) with the control's id and its pot (one of its inputs; a context button's 9-12): the
  control's switch callback hears it on any page, the source's current page doesn't change. Every
  push goes this way (a V5 knob, a touch, the context buttons, F1-F4). A queued call learns
  nothing of the firmware's refusals (EINVAL: the pot isn't the control's; EREFUSED: no such
  control or switch callback): the Grid offers pushes only on controls whose page view says
  `hasSwitchCallback`, on their input pots. An error raised at once is logged (EINVAL /
  EREFUSED at debug level), never raised.
- **Turns** are as for any Anton control: the zctrl's nudge (values), `anton_pot_control` with
  ANTON_POT_TURN for a widget's knob callbacks (`widget_pot`; a Mini widget's knobs count 4 a row).
- **Context buttons**: a pad is pressed as any pad (`send_controller_press`), a toggle or list as
  its zctrl; a control with a switch callback hears the press and the release
  (`switch_control` on 9-12). The Grid layouts show and press them (docs/qt-grid-layout.md
  "Mini presets").
- MENU and CONTEXT (the Mini's fixed keys) have no counterpart. A script that switches its own
  page (HARP's `< PAGE >`, Euclidean's PAGE) changes the source's current page: the Grid follows
  (API 12, docs/qt-grid-layout.md "Following the source's page").

## Detail pages

Status: 2026-12-15, library API 15 (anton-ctrl S1b, its `docs/native-sequencer-plan.md` §8);
unit tests on anton-ctrl's Step_Seq with its Steps pages (32be8e9, recorded with the detail open).

A preset may mark pages as **detail pages** (the page field `"detail": true`, listed so in
`anton_pages`); a script shows one over its current page (`pages.showDetail`), as a framed panel
over the dimmed page, and closes it (`pages.closeDetail`, a touch outside it, a page switch, a
load). Step Seq: hold a step, the "Step" panel opens (Note, Velocity, Gate, Probability, Ratchet,
Micro, Tie, Step, Multi, Close) with a copy of its step widget for picking steps.

- **They are ordinary pages** of the preset: `read_pages` reads their views with the others
  (found by the flag, never by page or control number), their controls get zctrls as any
  (values in the ring, value texts, modulation, MIDI learn), but they are **no pages of the
  navigation**: no controller screens (`params_from_pages(pages, detail_ids)`), no native page
  (`get_anton_pages`), no page follow (`page_switched` ignores them); their widgets are known
  (touch, frames) but not laid out with the pages (`get_anton_widgets` leaves them out).
- **The overlay**: every page view's `"overlay"` (`null` or `{page, name, bounds, cell, span,
  controlSetId}`) is kept (`overlay`); `ANTON_VIEW_OVERLAY` (once per open / close) reads the
  current page's view (`anton_page_view(slot, 0)`) and the detail page's own view again on the
  worker, then the `view_listeners` hear `"detail"`. `get_anton_detail()`: None, or the panel's
  cells on the page's grid (from 0: row, column, columns, rows), its `control_set` (whose knobs
  its controls take), its native page and widgets.
- **Closing**: `detail_close()` queues `anton_detail_close` and is True when one shows (the kept
  overlay says; a queued call learns nothing of ANTON_EREFUSED); False without one, so BACK then
  does what it does without one. The close comes back as `ANTON_VIEW_OVERLAY`.

## Live colours

A pad's `"color"` in the page view may carry its state (Step Seq's Steps pages: F49500 on, 5A5A5A
off, 262626 past the length, 03A598 picked). The colours are **not** part of the zctrls'
signature: a colour change makes no new zctrls (a held pad stays held, its script timing the
hold); the new colours replace the native pages' (`_take_colors`) and the `view_listeners` hear
`"colors"` (the Grid updates its cells in place). They are read on:

- `ANTON_VIEW_CHANGED` (the page it names): that page's view again, queued once per page
  (`request_view`: the CHANGED events that come while a read waits for the worker are one read); a
  view of another shape (controls added or moved) regenerates as CONTROLS_CHANGED. From API 17
  (`VIEW_PUSH_API`, push-based view events: a hook in the firmware's setters marks the page, CHANGED
  goes out right after the firmware pass, about 1 ms after a pad's `anton_set_value`, 0-0.3 ms after
  a script's setColor) there is no throttle of zynthian's own (`view_reread_min()` 0): the library
  coalesces, at most one CHANGED per page and one CONTROLS_CHANGED per source per
  `view_coalesce_ms` (the runtime passes `VIEW_COALESCE_MS`, 5 ms; trailing edge, so the last state
  is always reported). On screen the current page's CHANGED may come twice for one change (the
  hook's, then the window's 7E 62 up to 50 ms later): one more read that changes nothing (no
  `"colors"`, no new zctrls). The ten-a-second poll stays the library's fallback for changes without
  a hook (a control-set switch: 40-100 ms). Up to API 16 at most every `VIEW_REREAD_MIN` (0.1 s) per
  page (CHANGED came from that poll then);
- a `CONTROLS_CHANGED` whose only change is colours (the signature without them is the same);
- the settle read (`request_settle`): up to API 15 CHANGED covers the source's current page only;
  a script's recolour of another page (a step toggled on Steps 1-8 while the source shows Steps
  9-16, Clear, Multi, a length change; the Mini's Notes and Vel knobs grey with their step) comes
  without an event, and 40-90 ms after the value event that caused it (measured in the VM), so an
  immediate read races. Any value event of the source, and its CHANGED and OVERLAY events, start a
  timer: `VIEW_SETTLE` (0.15 s) after the last of them (`VIEW_SETTLE_MAX`, 1 s, after the
  first at most: a stream of events) the pages are read again (`request_view` each): for a source
  with pads every page of the navigation and its detail pages with pads, for any other the page a
  layout shows; never the current page (its CHANGED comes). Cost: one page view per page, 1-4 ms
  each on the worker in the VM with its native page (Step Seq Mini: 8 pages, 8-35 ms per settle,
  at most once a second under a stream of events: about 3 % of a core there). From API 16 (`VIEW_ALL_PAGES_API`, anton-ctrl's per-page view hashes: CHANGED with the
  id of any page whose colours changed) the settle read is off (`settle_reads_needed`); CHANGED
  reads the page it names, current or not;
- a layout showing a source's page (`page_shown`: the Grid calls it once per page shown).

## Lanes

- Each lane becomes `ModulationSource("proc:<processor id>:1.1.<name>", name="<preset>: <name>",
  owner=processor)`, registered with `state_manager.modulation`:
  - from `anton_lanes` (read right after a load and 1, 4 and 12 s after it, so a pipe is offered
    before it sends; a first sample before that list waits for it, so the source starts with the
    declared range). The list names every pipe of the preset: a sample of a pipe it doesn't name
    asks for the list again (at most once a second) and only the list takes it. Between a
    preset's unload and the next load samples are dropped, and a lane only seen in samples that
    the new list doesn't name goes: the library's lane table still hands out the previous
    preset's last samples after a load, which brought its lanes back as sources of the new one;
  - its range: the one its native modulation declares (`anton_lanes` `declared`, API 10: `0..1`
    or `-1..1`, from the start; anton-ctrl's `presets/Automation`), else what the engine has seen
    merged with `anton_lanes`' min/max: `-1..1` bipolar, `0..1` unipolar, `raw` normalised by
    min/max to 0..1; without a declaration the source's `bipolar` follows when the range grows
    (an LFO in its first half cycle looks like 0..1);
  - its samples with their times (below); the manager reads the source at now − 20 ms,
    interpolated (docs/modulation.md "Timed sources").
- Unregistered on a preset change, a state restore, removal and ANTON_EDEAD; bindings from them stay
  (dormant: the same lane id comes back with the same preset). The id form `proc:<id>:...` follows
  snapshot merges.

### Timestamped lanes (API 13, 14)

anton-ctrl API 13 (electra-one 93e32b2, its `include/anton.h` "Timestamped lanes",
`docs/zynthian-inprocess-plan.md` §20) hands out every sample of every lane from one ring (8192
samples, all lanes of all sources), oldest first: `seq` (consecutive over all lanes), `time_us`
(CLOCK_MONOTONIC µs, the sender's stamp: a native modulation's exact 1 ms grid, a script's
`pipe.send` the call's time), `lane_id`, `slot`, `value`, `jack_frames` (when a JACK client runs).
API 14 (electra-one 2b76284) makes it slim for a host reading it often: readers of their own
(each with its position, rules and overflow), rules choosing the lanes and their rate, per-lane
continuity (`lane_seq`, `lost`) and 48-byte samples without the name (the wrapper names them from
`anton_lanes` by `lane_id`). Before API 13 zynthian read the latest-value table
(`anton_read_lanes`, `lane_rate` 200/s) and the target stepped to whatever value the last poll saw.

- **The reader**: the runtime opens one lane reader of its own (`an.lane_reader()`, not the default
  reader) when the first lane is to be read and closes it when none is: no lane bound, nothing
  read. Its rules (`LaneRule(slot, name, max_rate_hz)`) are the bound lanes, **by slot and name**
  (lane ids change at every reload or state restore, a rule by slot and name matches the new lane
  at once), in slot and name order. A lane is bound when a modulation binding uses its source
  (`ModulationSource.bound`, kept by the manager; `on_bound` tells the engine, which only flags
  the runtime: `lane_rules_changed()`); the poller sets the rules anew at its next pass. More than
  64 rules (the library's limit): one rule per slot instead.
- **Rate**: `LANE_READ_RATE` 200/s per lane: a native modulation's 1000/s decimated in the
  library to the samples nearest a 5 ms grid (their own values and times, no averaging, no added
  latency). The tick interpolates at 10 ms steps (a jalv ring's segments are 10 ms too): 5 ms keeps
  two samples per tick, the interpolation's own error is a quarter of a 10 ms segment's, the gap
  stays far under `SAMPLE_MAX_GAP` (20 ms), and Python converts a fifth of the samples (the slim
  read costs ~0.5 ms per 1000 samples). Measured end to end (Basic LFO at 5 Hz into jalv's ring, zynthian-stuff
  results/2026-12-15-anton-lane-to-jalv): 100/s, 200/s and every sample give the same curve at the
  plugin (0.13 % RMS of the range, the 10 ms segments'), 0 samples lost.
- **A UI watching**: the modulation screen and learn (`SourceTracker`) show unbound lanes' values
  and pick the one moving: `ModulationManager.watch_sources()` (each `SourceTracker.sample()`
  asks), and while `sources_watched()` (`WATCH_TIME` 2 s after the last ask) the rules end with one
  rule per slot at `LANE_WATCH_RATE` 50/s (a bound lane keeps its own, the first rule matching).
  A pipe a script makes after the load's lane lists (1, 4, 12 s) is found by its samples then, or
  at the next list.
- **Data path**: the poller reads the reader every 10 ms (slim), splits the samples by slot and
  gives each engine its own (`on_lib_lane_samples`). The engine groups them by `lane_id`, maps
  the id to its `Lane` (`anton_lanes` `"id"`, kept from each lane list; an unknown id is mapped by
  its name and the list read again, at most once a second, for its range), normalises the values
  by the lane's range and pushes them, with their times, to the lane's `SampledSource` (250 ms
  kept). The fields are read by name (`sample.value`, `sample.lost`): API 14 appended `lane_seq`
  and `lost` to `LaneSample`. The manager's 100 Hz tick reads the source at now − 20 ms.
- **Ids**: never reused within a runtime; a reloaded source (preset load, state restore) gets new
  ones. The engine drops its lanes and id map at every load anyway; an id that changes under a
  name (a list or a sample says so) restarts that lane's curve.
- **Lost samples, per lane**: a sample with `lost` (`ANTON_LANE_LOST`: samples of its lane were
  lost in the ring before it, the reader having fallen more than 8192 samples behind) restarts
  that lane's curve at that sample (no interpolation across the gap); the other lanes go on.
  Stats: `lane_overflows` (reads that overflowed), `lane_lost` (lane restarts). `lane_seq` steps
  without `lost` are the rules' decimation (anton.h: consecutive per lane but where lost or left
  out by a rule), counted in `lane_skipped`, not restarts; a lane read again after a while
  (bound again) holds its old value until its first new sample, as any gap over
  `SAMPLE_MAX_GAP`.
- **Stats** (`AntonRuntime.stats`): `lanes` (samples handed to engines), `lane_rules` (the
  reader's rules now), `lane_rule_sets` (changes), `lane_overflows`, `lane_lost`, `lane_skipped`,
  `lane_lag_us` (the oldest sample's age at the last read), `lane_lag_max_us`. Measured in the QEMU
  VM with API 13: 5.3 ms median, 10.5 ms p99 (docs/modulation.md "Timed sources").
- **Library versions**: the wrapper (anton-ctrl 71ab747's, unchanged) needs a library of API 19 or
  newer (`anton_api_version() >= ANTON_API_VERSION`: a new API only adds) and exactly its ABI
  (`anton_abi_version() == ANTON_ABI_VERSION`, 1; a library without the call is ABI 1: breaking
  changes raise the ABI); anything else is refused ("Anton engine unavailable: ..."), so zynthian
  needs the anton-ctrl package at API 19 or newer. The engine's API-dependent paths compare the
  wrapper's constant (a minimum of the library's API: `settle_reads_needed`, `view_reread_min`;
  from API 16 the settle read is off: CHANGED comes for every page; from API 17 CHANGED is pushed and re-read unthrottled, "Live colours"). API 17's `anton_set_value` (step, reset) runs the value function at the next firmware pass instead of the map pass up to 25 ms later; nothing in the engine relies on that timing (a trigger's two values and a pad's press and release are queued calls as before; `FB_HOLD` is 0.3 s).
- The latest-value table is still filled by the library (`lane_rate`), and the default reader
  keeps its ring position; zynthian reads neither.

## Port map

Each source has the unit's MIDI outputs (`midi1`, `midi2` MIDI IO, `usbdev1`, `usbdev2` USB DEV,
`usbhost1`, `usbhost2` USB HOST, `ctrl`), each with a JACK port of its own (`MIDI 1 out`, `MIDI 2
out`, `Port 1 out`, `Port 2 out`, `usbhost1`, `usbhost2`, `CTRL out`) beside the chain's
`midi_out`. The port map (anton-ctrl API 10, `anton_source_ports`; anton-ctrl `include/anton.h`
"The port map", `docs/port-map-plan.md` §7-§8) says per output where it goes. The engine's side
(P3, P4 of that plan):

- **The model** (per processor, `engine.port_outputs`): per output id one of `"chain"` (the
  chain's `midi_out`, merged with the other outputs there), `"off"` (dropped), `"dev:<uid>"` (a
  MIDI output device of `zynautoconnect.devices_out` by its uid, as a chain's MIDI outputs keep
  them: hardware MIDI outs, USB MIDI devices, the USB gadget `USB:f_midi OUT 1`, network and BLE
  ports) or `"chain:<id>"` (another chain's MIDI input: its first MIDI processors, else its first
  synth, as chain-to-chain routing connects them); an output not in the model follows the
  library's default. Plus `merge` (`engine.port_merge`). One destination per output.
- **Storage**: in the processor's plugin state (the snapshot's `zs3-0` `lv2_state`, beside the
  electra-state) under the key `zynthian_port_map`: `{"outputs": {...}, "merge": false}`, absent
  for the default. `set_plugin_state()` takes it out before writing the library's `state.json`
  (the map is the host's, not the preset's). A snapshot without it brings back the default. ZS3s
  don't touch it (no plugin state in them).
- **The map sent** (`build_port_map`): nothing (`None`, the library's default) while no output is
  set; else every output: Chain -> `"to": "chain"`, label "Chain"; Off -> `null`, "Off"; a
  destination -> `"port"`, label its short name (the device's name, the chain's name; <= 10
  characters); an output the model leaves out -> the library's default route for it, no label. The
  input the chain feeds (`usbdev1`, `Port 1 in`) is labelled "Chain In". When the source's chain takes MPE
  controller input (`zynthian_chain.takes_mpe_input()`: its member channels reach the MIDI tools untouched) the
  chain input also gets the chain's zones (`"mpe"`: lower, upper, both; the chain's "auto" is Anton's `"learn"`;
  API 24), with a map sent even when no output is set (the outputs at the library's defaults): Anton learns zones
  only from an MCM otherwise, which the router doesn't pass, and would take a member's bend as a plain channel's
  (MPE Arp's notes then don't follow their held note). `zynthian_chain.apply_mpe_routes()` tells the chain's MIDI
  tools (`engine.chain_mpe_changed()`), which re-apply the map when the zones change.
- **Applying** (`_apply_ports`, on the runtime's worker, waited for): after every load and state
  restore (first back to the default to read its routes from `anton_stats` `sources[].ports`, then
  the map) and after each change. No source yet (and `ANTON_ENOSOURCE` during a reload): the map
  waits for the next load, which applies it. After each apply the MIDI autoconnect runs.
- **Refusals** (`ANTON_EREFUSED`: two interfaces of one port number to the chain without merge;
  `ANTON_EINVAL`): the library keeps the old map; the engine keeps the reason
  (`engine.port_error`, logged as a warning), the model as wanted and the outputs in effect
  (`engine.port_applied`, what autoconnect connects). A saved map refused at restore leaves the
  source on the library's default (the whole map is refused) until it is fixed (Merge).
- **Connections**: `zynautoconnect.add_processor_port_routes()` asks each processor's engine for
  `get_midi_port_routes()` (`[(JACK port, "dev" | "to-chain", uid | chain id)]`) and adds those
  routes to the MIDI autoconnect's required routes, by the ports' real names (pipewire-jack keeps
  no aliases). An absent device or chain: nothing connected, the picker says "(absent)".
- **Labels in the preset**: a relabelling raises `CONTROLS_CHANGED`, which re-reads the page views
  (`on_lib_view`): Acid Machine's PORT list shows the map's labels.

### The Outputs picker

Processor options -> **Outputs** (Qt `zynqt/screens/anton_ports.py`, Tk in
`zynthian_gui_processor_options`, lists shared in `zyngui/zynthian_anton_ports_data.py`): one row
per output, `MIDI IO 2 · MIDI Out -> Default (Chain)` (the unit's name, the preset's device names
on that port number from its `devices`, the target or the default's route); the info pane has the
label on the unit and the JACK port. Selecting one offers Default, Chain, Off, then the devices and
the other chains. A refused map shows its reason as the first row; **Merge** appears when two
interfaces of one port number go to the chain (or merge is on); **Reset to default** when a map is
set.

Checked in the Qt QEMU VM (anton-ctrl package, API 10; `snd-seq-dummy`'s Midi Through as the
hardware out, no USB gadget there): Acid Machine's PORT list shows "Midi Throu" / "Chain"; MIDI IO
1 -> Midi Through connects `anton-01:MIDI 1 out` to its playback port; USB DEV 2 -> Chain beside
MIDI IO 2 is refused with the library's reason, Merge takes it; the map survives a restart (last
state) and the connections come back; USB DEV 1 -> another MIDI chain connects `anton-01:Port 1 out`
to `anton-02:Port 1 in`. Screenshots in zynthian-stuff `screenshots/anton-ports/`.

### A master instance

A MIDI chain of its own with an AT processor (Add Chain -> MIDI -> a Lua Sources entry; nothing
new: MIDI chains exist for MIDI tools): it gets selection, a Grid tab, snapshots, ZS3s and routing.
Its outputs start at the library's default (the preset's device port to the chain's `midi_out`,
which the chain's MIDI output routing sends on); the Outputs picker maps them to hardware outs, USB
devices, the USB gadget (`ctrl` -> the gadget: the DrivenByMoss / editor case) or other chains.

## Note ids (N1z, API 23; not for integration before anton-ctrl releases API 23)

anton-ctrl `docs/note-ids-plan.md` N1 (Anton writes its notes' ids into a zynring v2 ring per source), N2 (Anton
reads its chain's zmop ring: the input notes' zynthian ids, exact parents) and N1z, zynthian's side (this section). The design: zynthian-stuff `research/2026-12-22-note-ids-design.md` (Q10, "Later:
derived notes for delays"). The wrapper is anton-ctrl 39c29c9's (unreleased master, API 23): **this branch needs a
library of API 23**.

- **The ring:** one per slot, the runtime's (`AntonRuntime.note_ring(slot)`: a `zynmod.MidiRing`, the zynring v2
  header and 512 `zynring_midi` records), made once outside any audio thread and **never freed while the runtime
  lives** (Anton keeps a slot's rings across loads; a reader that hasn't been told of a detach yet never reads freed
  memory; 72 slots at most, 16.5 KB each).
- **Registered with Anton** when the engine takes its slot (`start()`): `anton_source_note_rings(slot, ring,
  in_ring)` on the runtime's worker (it returns once no cycle uses the old rings, up to a second). Only once Anton
  has it does `output_ring()` give its address, and zynautoconnect is asked to hand it to the readers (a reader of a
  ring nobody writes would make the chain return silent). **Detached** in `stop()` before the source is unloaded
  (waited for). Loads keep it (the slot's).
- **Records** (Anton's audio thread, at each message's frame, only while a reader's cursor is live): origin 4 ids
  (`ZYNRING_ID_ANTON`), the parent (`midi.parent`), `ZYNRING_MIDI_REPLAY` for "from the parent's start" (Echo's
  echoes), zmip/zmop `0xFF`, the source channel and key. With a ring the outputs to the chain default to the "ids"
  encoding. A note's pitch, pressure and timbre: N3 below.
- **A MIDI-only chain feeding others** (Anton its last MIDI tool, alone in its slot): the router's chain return
  of the chain's zmop reads the ring instead of its JACK port (`zmip_set_chain_ring`, autoconnect
  `update_tool_rings`, shared with ZM Arp): the destination's zmop ring has Anton's ids, parents and REPLAY (the
  REPLAY flag needs zyncoder branch `anton-note-ids`, 4788b56: the stage kept only STANDIN). **Not while the port
  map sends outputs to other chains by their own ports** (`chain_return_ring()` None): those come into the same
  chain return input by JACK, which the ring would replace; the chain return pairs/stands in as before then.
- **An instrument chain with per-note modulation** (Anton its last MIDI tool, alone in its slot): the expander reads
  Anton's ring as its input (`RING_INPUT`, `ModulationManager._sync_router_rings` through
  `zynautoconnect.chain_tool_ring`), so the voices get Anton's ids and parents; the port's copies of the ring's
  records are skipped (`port_extra` stays 0). The expanders hear of a tool's ring coming or going
  (`ModulationManager.router_rings_changed`, from autoconnect).
- **The input ring (N2, API 23):** as the chain's first MIDI tool the source is given its chain's zmop output ring
  (`set_input_ring` from `update_tool_rings`, sent with the next `anton_source_note_rings`). Anton claims one of its 4
  cursors and takes the records as Port 1's messages with the router's ids (a port event of the same frame and
  bytes is the record's copy, dropped; other port events keep stand-ins: zynmod's ring-input rule). The router runs
  before Anton by the JACK edge `ZynMidiRouter:chN_out -> anton-NN:Port 1 in` (the chain's own connection), else the
  records would come stale at frame 0 (anton_stats "ringIn" "stale"). Its notes' **parents are then zynthian's ids**
  (the arp's held note, a pattern's `parent`): the per-note option "Follow the original note's lanes" is offered
  for an Anton first in its chain (`tool_notes_source`: like ZM Arp). Not as the first tool: no input ring
  (stand-ins inside Anton, parents zynthian doesn't know).
- **The firmware's MIDI thru (API 25):** a note the firmware's router forwards (Port 1 in to MIDI 1 and USB HOST 1)
  keeps the input's id (the router's, from the input ring; else Anton's stand-in), no parent, one note on per id;
  its pressure (a UMP record since API 28) and note off the same id. Presets that play the notes themselves turn the
  thru off (`midi.thru(false)`: Echo, MPE Arp), so the chain gets only their notes (Echo: 4 note ons for one input,
  all made from it). One input note forwarded to two outputs that both go to the chain (e.g. midi1 and usbhost1
  with "merge") comes once since API 27 (one note on per id per stream; API 25/26 wrote it twice and the expander
  gave the id a second voice).
- **A note's expression (N3, API 28; anton-ctrl 444d61f, unreleased; zynring.h "Per-note expression"):** Anton
  writes a note's pitch (+-48 semitones, clamped and counted), pressure and timbre as `ZYNRING_MIDI_UMP` records of
  its id after its note on, frame-ordered, none after its off (Lua's `midi.sendExpression`, patterns, the per-note
  `{expression}` targets, followed parents, the thru's forwarded expression); its JACK port stays MIDI 1.0 (a note's
  pressure as poly pressure, no pitch or timbre). The expander (ring input) applies them to the voice of the id
  (`expr_in`, `expr_unknown`) and takes the port's poly pressure as its pressure record's copy; a chain return
  passes them on as records into the destination's ring only (zyncoder branch `anton-n3`: before it the stage took
  the 8 bytes as a MIDI message). In: UMP records of the router's ring for the notes Anton read reach Lua
  (`midi.onNoteExpression`), the follow table and the thru (zynthian's router writes none yet; an MPE device's
  member channels decode in Anton with the chain's zones, above). Scenarios 103 (into AMYX Modal: the member
  bend), 104 (into Surge XT CLAP: heard an octave up), 105 (MPE Arp's notes following the held note's bend).
- **Not yet:** the expander doesn't implement REPLAY ("from the parent's start") yet; SysEx from Anton doesn't reach
  a chain return that reads the ring (records carry no SysEx).
- **Tests:** `tests/unit/test_anton_note_ids.py` (fakes: the attach on the worker, no ring before Anton has it, the
  input ring, the detach, port-map outputs to other chains, autoconnect's chain return and input rings, the
  expander's ring, the expanders told); `tests/native/test_anton_note_ring.py` (the real libanton, libzyncore and
  libzynmod on the dummy jackd in real time, both rings given: Echo on a MIDI chain into a staged chain, its ids,
  the input note's router id as parent, REPLAY, in the destination's ring; the same without the rings: router
  stand-ins; MPE Arp on a MIDI chain with two keys held: each arp note's parent the router id of its held note;
  MPE Arp in front of an expander: its voices' ids and router parents, no stand-ins, no port copies; Anton's
  "ringIn" figures; a thru-only preset: the forwarded note once with the input's router id, no parent; the same
  note forwarded to two chain outputs in front of an expander: once, one voice; N3: a preset's per-note expression
  on Anton's ring, at the expander's voices and through a chain return; a synthetic router ring's records passed on
  by the thru, followed by a child and by MPE Arp); scenarios `100-anton-echo-midi-chain`, `101-anton-arp-per-note`,
  `102-anton-arp-follow-lanes`, `103-anton-per-note-pitch-lv2`, `104-anton-per-note-pitch-clap`,
  `105-anton-mpe-arp-follows-pitch`.

## State

- Saved as the processor's **plugin state** in the snapshot, the per-processor hook
  `get_plugin_state()` / `set_plugin_state()` that jalv's LV2 state uses (docs/snapshot-plugin-state.md:
  `zs3` → `zs3-0` → `processors` → `<id>` → `"lv2_state"`): `anton_state_get` into
  `<instance>/state.json`, the file's JSON (format `electra-state` 1: the preset with its epr, Lua,
  data and values, in the one-preset slot-1 form; Euclidean's ~320 KB). On load
  `processor.set_state()` loads the bank/preset first, then `set_plugin_state()` writes the file
  and calls `anton_state_set` (30 s), then the controllers are read again and the lanes listed; the
  zctrl values follow from the ZS3. M4's snapshots (process-saved) have the same form and load.
- Not `get_extended_config()` as planned: the snapshot keys the engines' extended config by engine
  key (`AT/3`) but `chain_manager.set_state()` looks it up by engine code (`AT`), so a per-processor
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

- `tests/unit/test_anton_engine.py`: widget descriptions from L3 page views (ccda557), the
  visible set, one frame read per widget and tick and its listeners, touch, knobs (ANTON_POT_TURN /
  _FINE by the page view's flags, a widget without callbacks stepping the zctrl and taking no
  touch), a new preset forgetting them,
  API 3's options; zctrls from recorded page views (`tests/unit/data/anton/`,
  recorded with electra-one ff9bc02: Send LFO's two pages, Euclidean's Patterns and Ch 1-3), lane
  ranges, and the engine and runtime against a fake of the anton wrapper: the library path, a
  library that can't be used (one notice, no processor), the one worker (loads never overlap, never
  on the caller's thread), zctrls, `anton_set_value` (send value, lists, triggers), value events and
  the feedback rules, `CONTROLS_CHANGED`, ring overflow, lanes and their ids, timestamped lane
  samples (API 13: routing by slot and lane id, a curve across reads, an overflow restarting the
  curves, a gap only counted, an unknown id read again, a reloaded source's new ids), the state round trip
  (portable form, a state into a slot without a source), ANTON_EDEAD (from a call, and from `anton_alive` with
  the rings drained first), the log levels, `anton_destroy` at exit.
- `tests/unit/test_anton_text_pads.py`: value texts from page views and value events in the
  value label (grid cells, controller slots, Tk), the fallback, a modulated value's base text, a
  list change re-reading the texts, the bounded cache; momentary pads pressed and released as two
  calls, let go at a preset change and a processor removal; the Grid cell's touch, a V5 knob push,
  the UI skipping that push's switch actions, the CUIA thread's push down/up.
- `tests/unit/test_anton_ports.py`: the port map from the model, applied after load and restore
  (the default's routes first), ENOSOURCE waiting for the load, a refusal and Merge, the snapshot
  round trip, autoconnect of the mapped outputs (fake JACK), the destinations, the Qt and Tk
  pickers.
- `tests/unit/test_anton_mini.py`: Mini presets on Grid_Test_Mini's recording: native pages'
  grid and buttons, the Grid model in both layouts, pushes and context buttons,
  `anton_switch_control` (a control of another page too, refusals logged), PAGE_SWITCHED to the
  engine and its listeners (a resync after an overflow too), the Grid following the shown
  source's page switches (native and packed pages, not another source's, not on Lanes), the Qt
  layout for shown, hidden and other-layout processors, no event from zynthian's own page
  selection (no loop), the layout before every load, its fallback and snapshot round trip,
  the Qt button row, cell and widget pushes, the V5 knob push and F1-F4.
- `tests/unit/test_anton_detail.py`: detail pages and the long press on Step_Seq's recordings
  (mk2 and Mini, the detail open): detail pages out of the navigation, the overlay opening and
  closing, `detail_close`, colours on CHANGED and CONTROLS_CHANGED without new zctrls (a pad held),
  a pad's value event on another page; the Grid's panel, the selection moving into it and back,
  a touch outside and BACK closing it, the Mini's buttons, ANTON_TOUCH_LONG, momentary pads
  without options, colours in place, the page shown read again.
- `tests/native/zynseq/test_sequence.py::test_jack_position_moves_within_the_beat_and_counts_bars`.
- End to end: the Qt QEMU VM with the library built there (below), `ZYNTHIAN_ANTON_LIB` pointing
  at it.

## Testing on a device or VM: tools/sync_anton.sh

Without a package, `tools/sync_anton.sh` builds Anton from a local anton-ctrl checkout on
the device (`-V` the QEMU VM, `NURA_VM_PORT`/`-P` for its port) and installs it where zynthian
finds it: `/usr/lib/zynthian/libanton.so.1` and `/usr/lib/zynthian/qml/AntonWidget/`. It also
copies the checkout's `data/*.eproj` into the User bank `presets/anton/Sources` (`-b BANK`;
`-p` presets only). The checkout comes from `$ANTON_SRC` (or `-s SRC`); `-R` restarts
zynthian afterwards, `-n` is a dry run.

```sh
export ANTON_SRC=~/bastel/github/electra-one
NURA_VM_PORT=2242 tools/sync_anton.sh -V -R
```

The target needs the build dependencies below (it configures `build/` once). An
`export ZYNTHIAN_ANTON_LIB`/`ZYNTHIAN_ANTON_QML` in zynthian_envars.sh overrides the
installed paths (the script warns).

## The package (nura-builds `anton-ctrl`)

nura-builds' main repository has `anton-ctrl` (aarch64, x86_64, armv7; anton-ctrl's
`packaging/alpine/APKBUILD`): `/usr/lib/libanton.so.1` and `/usr/lib/zynthian/qml/AntonWidget/`
(CMake `ANTON_QML_DIR`), both found without a setting. By hand, as the recipe builds it:

```
apk add cmake samurai g++ zlib-dev alsa-lib-dev pipewire-jack-dev qt6-qtdeclarative-dev
cmake -S . -B build -G Ninja -DHIRES=OFF
ninja -C build libanton antonwidget
```

- `build/libanton.so.1` (no Qt; JACK and ALSA by pkg-config) and `build/qml/AntonWidget/`
  (qmldir, libantonwidget.so, qmltypes). Neither `tools/` nor `python3` is needed at run time.
- `qt6-qtdeclarative-dev` pulls `qt6-qtbase-dev` and `qt6-qtshadertools-dev` (about 1.3 GB
  unpacked: a 7 GB VM disk may need `apk cache clean` first). Build-time only: the module's NEEDED
  are libQt6Quick, Gui, Qml, Core (.so.6) and the C++ runtime.
- The standalone emulator `build/anton` (`ninja -C build anton`, with HIRES) isn't needed by
  zynthian.
