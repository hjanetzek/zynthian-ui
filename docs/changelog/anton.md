# Changelog: anton, the Lua Sources engine

What strand anton of `main` changes, newest entry first: the Lua Sources engine (engine code AT,
`zyngine/zynthian_engine_anton.py`, its runtime `zynthian_anton_runtime.py`, one engine list entry
per preset, the libanton wrapper `zynlibs/anton/`, presets `anton-NN`; it runs presets made for the
Electra One), the renderer of its Lua widgets in the Grid layout's widget cells
(`zynqt/anton_widget.py`, `AntonWidgetNative.qml` / `AntonWidgetPython.qml`), its port map and the
processor's Outputs, `tools/sync_anton.sh` and its docs (anton-engine.md). The Grid layout, its
layout rules (`zyngine/anton_layout.py`, with their fixture tool and test), the widget cells and
modulation are general chain control features in strand qt; this strand plugs the engine into
them. Needs strands upstream, tkabs and qt. Marker `strand/anton`; this file is the strand's last commit
(see [README.md](README.md)).

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: the fake chain manager's add_default_midi_binding() (upstream's default MIDI bindings)

- `1c934bec6` tests: the Anton engine's fake chain manager has add_default_midi_binding()

## 2026-12-17: placed from dev: value texts, momentary pads, Mini presets (API 11, 12), timestamped lanes (API 13, 14), detail pages and live colours (API 15, 16), API 17 and a newer libanton

- `972a7e419` Anton engine: anton-ctrl's package presets (/usr/share/anton/presets) as System banks
- `70b642b23` Anton engine: lanes take anton_lanes' declared range, registered after the lane list
- `6ea5061f5` Anton engine: a preset change offers only the new preset's lanes
- `5f06713a3` Qt UI chain pane: an engine's subtitle under the processor's name (Anton: its preset)
- `1dccdbe08` Anton engine: the presets' formatted value texts ("1.00 Hz", "100%") in every layout
- `bda62f38e` Anton engine and Qt grid: momentary pads held while pressed (press, then release)
- `898e623da` docs: Anton engine value texts and momentary pads
- `049355429` tests: Anton value texts and momentary pads (engine, Grid cell, V5 knob push)
- `93559566f` Qt controller slots (tk look): the engine's value text in tk_plot too
- `4687e3780` tests: the tk look's controller slots show the engine's value text
- `b08a09e9b` Qt UI: V5 knob pushes without _pushes_taken (test doubles of the UI); the CUIA list knows _zynpot_push
- `6068a2416` Anton engine: a sent value keeps the previous text until its own comes back
- `259f5c322` Anton runtime: the poller waits on the runtime's stop event, so it ends at once
- `4bfe5b7ed` Grid layout: selecting an empty row stays on its page
- `07aca2249` Grid layout: an empty page keeps zynthian's screen; tests on anton-ctrl's Grid_Test preset
- `30cca5dc5` zynlibs/anton: anton-ctrl aa0d8e7's wrapper (API 11, Mini layouts)
- `76a4086f6` Lua Sources: Mini presets (API 11): a layout option, the page grid, context buttons, pushes
- `71923d1da` Grid model: Mini pages in their own 4 x 2 grid, context buttons, pushes
- `915bafa53` Grid layouts (Qt): a Mini page's button row, pushes by touch, V5 knob and F1-F4
- `4d2c659f7` tests: Mini presets on Grid_Test_Mini's recording (layouts, grid, buttons, pushes)
- `66f3c34de` docs: Mini presets (the layout option, pages, buttons, pushes, F1-F4)
- `b50d8bb97` zynlibs/anton: wrapper from anton-ctrl e9a6052 (API 12: switch_control)
- `730aa99ce` Anton engine: pushes by control id (anton_switch_control, API 12), on any page
- `252c95e4d` Grid layout follows an Anton source's own page switches (ANTON_VIEW_PAGE_SWITCHED, API 12)
- `c41f88cc7` docs: Anton API 12 (pushes by control id, the Grid following a source's own page switches)
- `52d3c3cb3` Grid model: press_button, a context button of any Mini page (button_press's body)
- `79a04cde3` anton wrapper: API 15, from anton-ctrl e9abccf (lane readers, rules, slim samples; detail pages)
- `3ab53cc16` Anton: timestamped lanes (API 14) of the bound lanes into their timed sources
- `173ed3793` docs: Anton's timestamped lanes (API 13, 14: the bound lanes' reader)
- `ad8a73429` Anton engine: detail pages, the overlay and live colours (API 15)
- `9eaee1019` Grid layout: Anton detail pages, the long press, live pad colours
- `15453f5b2` docs: Anton detail pages, the long press, live colours
- `dfe83d3ff` Grid layout: colours that come with a detail event reach the cells
- `de647ba8f` Grid layout: detail panel bindings without a detail model; canGoBack guarded
- `fb02d184b` Anton live colours: a settle read of the other pages after a source's events
- `06adc61dd` Anton live colours: the settle read at most once a second under a stream
- `3d30c3603` anton wrapper: API 16, from anton-ctrl 7bb24fa (CHANGED for every page)
- `928d2551e` zynlibs/anton: anton-ctrl 6d7fe79's wrapper (API 17: view_coalesce_ms)
- `a33bbc541` Anton engine: API 17's pushed view events re-read unthrottled, view_coalesce_ms 5
- `a41f79ae1` zynlibs/anton: accept a newer libanton (API >= 17; 18 only adds two port constants)

## 2026-12-15: squashed: 19 commits into 2 chunks (the old commits are kept at tag orig/anton-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `0ab950e47` Lua Sources engine (Anton): engine, widget renderer, Grid parts
- `9c9bb2137` Anton engine: anton-ctrl API 9/10, the port map, Outputs

## 2026-12-13: strand created from dev: the Lua Sources engine (the Electra source engine, renamed Anton), its widget renderer, port map and Outputs, sync tool; the engine's parts of mixed commits (part: Lua Sources engine)

- `0ab950e47` engines: the Electra source engine (EL): Electra One presets as MIDI Tools, in-process on electra-one's libzynelectra (API 7)
- `0ab950e47` Electra engine: one engine list entry per preset ("EL/<preset>"), the generic one "Lua Sources"
- `0ab950e47` tools/sync_electra.sh: build and install the Electra engine and its presets on a device or VM
- `0ab950e47` zyngui: the learn UX of modulation as a UI-independent model (part: Lua Sources engine)
- `0ab950e47` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders) (part: Lua Sources engine)
- `0ab950e47` qt electra: Electra sources in their own placement, colours and groups (part: Lua Sources engine)
- `0ab950e47` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob (part: Lua Sources engine)
- `0ab950e47` Electra engine: groups from the page view (electra-one 6d0fe2e), live (part: Lua Sources engine)
- `0ab950e47` Electra layout: the Electra's dim / highlight of the active set instead of the window frame (part: Lua Sources engine)
- `0ab950e47` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates (part: Lua Sources engine)
- `0ab950e47` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md (part: Lua Sources engine)
- `0ab950e47` Qt UI: the Grid layout and the Anton widget renderer under their own names (part: Lua Sources engine)
- `9c9bb2137` zynlibs/anton: anton-ctrl debb70b's wrapper (API 9)
- `9c9bb2137` zynlibs/anton: anton-ctrl a88b354's wrapper (API 10, source_ports)
- `9c9bb2137` Anton engine: the port map per processor (API 10, anton_source_ports)
- `9c9bb2137` Qt UI, Tk: Outputs in a Lua Sources processor's options
- `9c9bb2137` tests: the Anton port map
- `9c9bb2137` docs: the Anton engine's port map (P3, P4)
- `0ab950e47` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set (part: Lua Sources engine)
