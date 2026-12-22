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

## 2026-12-22: rebased onto tomita 87fb8b091 (2026-12-22), no conflicts

## 2026-12-18: tests found after the rebase onto tomita 9c0ac5597: the fake chain manager's add_default_midi_binding() (upstream's default MIDI bindings)

- `d54709a78` tests: the Anton engine's fake chain manager has add_default_midi_binding()

## 2026-12-17: placed from dev: value texts, momentary pads, Mini presets (API 11, 12), timestamped lanes (API 13, 14), detail pages and live colours (API 15, 16), API 17 and a newer libanton

- `f4575bb35` Anton engine: anton-ctrl's package presets (/usr/share/anton/presets) as System banks
- `47dfc472f` Anton engine: lanes take anton_lanes' declared range, registered after the lane list
- `51699ca3d` Anton engine: a preset change offers only the new preset's lanes
- `ac8b916a0` Qt UI chain pane: an engine's subtitle under the processor's name (Anton: its preset)
- `34a80e91d` Anton engine: the presets' formatted value texts ("1.00 Hz", "100%") in every layout
- `da79ba862` Anton engine and Qt grid: momentary pads held while pressed (press, then release)
- `3b2496695` docs: Anton engine value texts and momentary pads
- `11cd7ec9d` tests: Anton value texts and momentary pads (engine, Grid cell, V5 knob push)
- `080971ec9` Qt controller slots (tk look): the engine's value text in tk_plot too
- `87b307a13` tests: the tk look's controller slots show the engine's value text
- `9e49bb43c` Qt UI: V5 knob pushes without _pushes_taken (test doubles of the UI); the CUIA list knows _zynpot_push
- `0d83103f9` Anton engine: a sent value keeps the previous text until its own comes back
- `13154b083` Anton runtime: the poller waits on the runtime's stop event, so it ends at once
- `853b912a4` Grid layout: selecting an empty row stays on its page
- `a08302b4d` Grid layout: an empty page keeps zynthian's screen; tests on anton-ctrl's Grid_Test preset
- `92efedc85` zynlibs/anton: anton-ctrl aa0d8e7's wrapper (API 11, Mini layouts)
- `b5e5d2006` Lua Sources: Mini presets (API 11): a layout option, the page grid, context buttons, pushes
- `2b8e61f46` Grid model: Mini pages in their own 4 x 2 grid, context buttons, pushes
- `ac0048afa` Grid layouts (Qt): a Mini page's button row, pushes by touch, V5 knob and F1-F4
- `5c0dfea60` tests: Mini presets on Grid_Test_Mini's recording (layouts, grid, buttons, pushes)
- `56f8f702b` docs: Mini presets (the layout option, pages, buttons, pushes, F1-F4)
- `dc8130412` zynlibs/anton: wrapper from anton-ctrl e9a6052 (API 12: switch_control)
- `fe7d00627` Anton engine: pushes by control id (anton_switch_control, API 12), on any page
- `98d9bf849` Grid layout follows an Anton source's own page switches (ANTON_VIEW_PAGE_SWITCHED, API 12)
- `946d42eb0` docs: Anton API 12 (pushes by control id, the Grid following a source's own page switches)
- `4e0f51d91` Grid model: press_button, a context button of any Mini page (button_press's body)
- `f3071a571` anton wrapper: API 15, from anton-ctrl e9abccf (lane readers, rules, slim samples; detail pages)
- `de9087d18` Anton: timestamped lanes (API 14) of the bound lanes into their timed sources
- `2204f1eb6` docs: Anton's timestamped lanes (API 13, 14: the bound lanes' reader)
- `acae8aab9` Anton engine: detail pages, the overlay and live colours (API 15)
- `4d678908a` Grid layout: Anton detail pages, the long press, live pad colours
- `5b6a4e0eb` docs: Anton detail pages, the long press, live colours
- `9399345e5` Grid layout: colours that come with a detail event reach the cells
- `57c743dd5` Grid layout: detail panel bindings without a detail model; canGoBack guarded
- `eab08a8fc` Anton live colours: a settle read of the other pages after a source's events
- `1da5673f5` Anton live colours: the settle read at most once a second under a stream
- `3cb3be93c` anton wrapper: API 16, from anton-ctrl 7bb24fa (CHANGED for every page)
- `f46e5b1bf` zynlibs/anton: anton-ctrl 6d7fe79's wrapper (API 17: view_coalesce_ms)
- `5f0075f19` Anton engine: API 17's pushed view events re-read unthrottled, view_coalesce_ms 5
- `b3e4a9e53` zynlibs/anton: accept a newer libanton (API >= 17; 18 only adds two port constants)

## 2026-12-15: squashed: 19 commits into 2 chunks (the old commits are kept at tag orig/anton-2026-12-15 in the backup repository; the hashes in the older entries name the chunk each commit went into); rebased onto tomita 1c11b55a4: no conflicts; see rebase-onto-tomita-2026-12-15.md

- `76afc87f0` Lua Sources engine (Anton): engine, widget renderer, Grid parts
- `8d3bffcab` Anton engine: anton-ctrl API 9/10, the port map, Outputs

## 2026-12-13: strand created from dev: the Lua Sources engine (the Electra source engine, renamed Anton), its widget renderer, port map and Outputs, sync tool; the engine's parts of mixed commits (part: Lua Sources engine)

- `76afc87f0` engines: the Electra source engine (EL): Electra One presets as MIDI Tools, in-process on electra-one's libzynelectra (API 7)
- `76afc87f0` Electra engine: one engine list entry per preset ("EL/<preset>"), the generic one "Lua Sources"
- `76afc87f0` tools/sync_electra.sh: build and install the Electra engine and its presets on a device or VM
- `76afc87f0` zyngui: the learn UX of modulation as a UI-independent model (part: Lua Sources engine)
- `76afc87f0` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders) (part: Lua Sources engine)
- `76afc87f0` qt electra: Electra sources in their own placement, colours and groups (part: Lua Sources engine)
- `76afc87f0` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob (part: Lua Sources engine)
- `76afc87f0` Electra engine: groups from the page view (electra-one 6d0fe2e), live (part: Lua Sources engine)
- `76afc87f0` Electra layout: the Electra's dim / highlight of the active set instead of the window frame (part: Lua Sources engine)
- `76afc87f0` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates (part: Lua Sources engine)
- `76afc87f0` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md (part: Lua Sources engine)
- `76afc87f0` Qt UI: the Grid layout and the Anton widget renderer under their own names (part: Lua Sources engine)
- `8d3bffcab` zynlibs/anton: anton-ctrl debb70b's wrapper (API 9)
- `8d3bffcab` zynlibs/anton: anton-ctrl a88b354's wrapper (API 10, source_ports)
- `8d3bffcab` Anton engine: the port map per processor (API 10, anton_source_ports)
- `8d3bffcab` Qt UI, Tk: Outputs in a Lua Sources processor's options
- `8d3bffcab` tests: the Anton port map
- `8d3bffcab` docs: the Anton engine's port map (P3, P4)
- `76afc87f0` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set (part: Lua Sources engine)
