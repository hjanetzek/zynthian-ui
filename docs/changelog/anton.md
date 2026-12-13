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

## 2026-12-17: placed from dev: value texts, momentary pads, Mini presets (API 11, 12), timestamped lanes (API 13, 14), detail pages and live colours (API 15, 16), API 17 and a newer libanton

- `003ab9d0a` Anton engine: anton-ctrl's package presets (/usr/share/anton/presets) as System banks
- `9d9e63b76` Anton engine: lanes take anton_lanes' declared range, registered after the lane list
- `328e6e28c` Anton engine: a preset change offers only the new preset's lanes
- `f0e16ec50` Qt UI chain pane: an engine's subtitle under the processor's name (Anton: its preset)
- `2220bc486` Anton engine: the presets' formatted value texts ("1.00 Hz", "100%") in every layout
- `8e7a282f8` Anton engine and Qt grid: momentary pads held while pressed (press, then release)
- `350a0be7d` docs: Anton engine value texts and momentary pads
- `81f4bf7ee` tests: Anton value texts and momentary pads (engine, Grid cell, V5 knob push)
- `4cf7f1d34` Qt controller slots (tk look): the engine's value text in tk_plot too
- `d60691353` tests: the tk look's controller slots show the engine's value text
- `36f1460c2` Qt UI: V5 knob pushes without _pushes_taken (test doubles of the UI); the CUIA list knows _zynpot_push
- `2b32886b6` Anton engine: a sent value keeps the previous text until its own comes back
- `aae67913f` Anton runtime: the poller waits on the runtime's stop event, so it ends at once
- `6183c27ab` Grid layout: selecting an empty row stays on its page
- `2351bc383` Grid layout: an empty page keeps zynthian's screen; tests on anton-ctrl's Grid_Test preset
- `fcfb5dcd1` zynlibs/anton: anton-ctrl aa0d8e7's wrapper (API 11, Mini layouts)
- `98eb688a0` Lua Sources: Mini presets (API 11): a layout option, the page grid, context buttons, pushes
- `3446aa2ff` Grid model: Mini pages in their own 4 x 2 grid, context buttons, pushes
- `10eae998c` Grid layouts (Qt): a Mini page's button row, pushes by touch, V5 knob and F1-F4
- `0d46be914` tests: Mini presets on Grid_Test_Mini's recording (layouts, grid, buttons, pushes)
- `695921de3` docs: Mini presets (the layout option, pages, buttons, pushes, F1-F4)
- `42dd12f01` zynlibs/anton: wrapper from anton-ctrl e9a6052 (API 12: switch_control)
- `7c4106771` Anton engine: pushes by control id (anton_switch_control, API 12), on any page
- `5b778867d` Grid layout follows an Anton source's own page switches (ANTON_VIEW_PAGE_SWITCHED, API 12)
- `1fec7f801` docs: Anton API 12 (pushes by control id, the Grid following a source's own page switches)
- `7068e3c26` Grid model: press_button, a context button of any Mini page (button_press's body)
- `d3452fb91` anton wrapper: API 15, from anton-ctrl e9abccf (lane readers, rules, slim samples; detail pages)
- `0f8d757d3` Anton: timestamped lanes (API 14) of the bound lanes into their timed sources
- `565f7b0b0` docs: Anton's timestamped lanes (API 13, 14: the bound lanes' reader)
- `9f63d4aec` Anton engine: detail pages, the overlay and live colours (API 15)
- `5d9fc407b` Grid layout: Anton detail pages, the long press, live pad colours
- `1955a3656` docs: Anton detail pages, the long press, live colours
- `753ab3d8e` Grid layout: colours that come with a detail event reach the cells
- `34225f7af` Grid layout: detail panel bindings without a detail model; canGoBack guarded
- `9e18cb3d8` Anton live colours: a settle read of the other pages after a source's events
- `d9d2a742b` Anton live colours: the settle read at most once a second under a stream
- `857247242` anton wrapper: API 16, from anton-ctrl 7bb24fa (CHANGED for every page)
- `8c48f22ef` zynlibs/anton: anton-ctrl 6d7fe79's wrapper (API 17: view_coalesce_ms)
- `70e1ffb88` Anton engine: API 17's pushed view events re-read unthrottled, view_coalesce_ms 5
- `83d529408` zynlibs/anton: accept a newer libanton (API >= 17; 18 only adds two port constants)

## 2026-12-15: squashed: 19 commits into 2 chunks (the old commits are kept at tag orig/anton-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `4292240ee` Lua Sources engine (Anton): engine, widget renderer, Grid parts
- `ba91fa364` Anton engine: anton-ctrl API 9/10, the port map, Outputs

## 2026-12-13: strand created from dev: the Lua Sources engine (the Electra source engine, renamed Anton), its widget renderer, port map and Outputs, sync tool; the engine's parts of mixed commits (part: Lua Sources engine)

- `4292240ee` engines: the Electra source engine (EL): Electra One presets as MIDI Tools, in-process on electra-one's libzynelectra (API 7)
- `4292240ee` Electra engine: one engine list entry per preset ("EL/<preset>"), the generic one "Lua Sources"
- `4292240ee` tools/sync_electra.sh: build and install the Electra engine and its presets on a device or VM
- `4292240ee` zyngui: the learn UX of modulation as a UI-independent model (part: Lua Sources engine)
- `4292240ee` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders) (part: Lua Sources engine)
- `4292240ee` qt electra: Electra sources in their own placement, colours and groups (part: Lua Sources engine)
- `4292240ee` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob (part: Lua Sources engine)
- `4292240ee` Electra engine: groups from the page view (electra-one 6d0fe2e), live (part: Lua Sources engine)
- `4292240ee` Electra layout: the Electra's dim / highlight of the active set instead of the window frame (part: Lua Sources engine)
- `4292240ee` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates (part: Lua Sources engine)
- `4292240ee` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md (part: Lua Sources engine)
- `4292240ee` Qt UI: the Grid layout and the Anton widget renderer under their own names (part: Lua Sources engine)
- `ba91fa364` zynlibs/anton: anton-ctrl debb70b's wrapper (API 9)
- `ba91fa364` zynlibs/anton: anton-ctrl a88b354's wrapper (API 10, source_ports)
- `ba91fa364` Anton engine: the port map per processor (API 10, anton_source_ports)
- `ba91fa364` Qt UI, Tk: Outputs in a Lua Sources processor's options
- `ba91fa364` tests: the Anton port map
- `ba91fa364` docs: the Anton engine's port map (P3, P4)
- `4292240ee` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set (part: Lua Sources engine)
