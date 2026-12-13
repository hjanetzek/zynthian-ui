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

## 2026-12-13: strand created from dev: the Lua Sources engine (the Electra source engine, renamed Anton), its widget renderer, port map and Outputs, sync tool; the engine's parts of mixed commits (part: Lua Sources engine)

- `10eb6ca74` engines: the Electra source engine (EL): Electra One presets as MIDI Tools, in-process on electra-one's libzynelectra (API 7)
- `031ef3d69` Electra engine: one engine list entry per preset ("EL/<preset>"), the generic one "Lua Sources"
- `a335906bb` tools/sync_electra.sh: build and install the Electra engine and its presets on a device or VM
- `1645b7ecc` zyngui: the learn UX of modulation as a UI-independent model (part: Lua Sources engine)
- `bd964c2d6` qt: Lua widget cells in the electra layout (ElectraWidget, Python fallback, touch, encoders) (part: Lua Sources engine)
- `f857dc0fb` qt electra: Electra sources in their own placement, colours and groups (part: Lua Sources engine)
- `b787f46da` Electra layout: a drag on a widget cell with knob callbacks as a virtual knob (part: Lua Sources engine)
- `47233ec88` Electra engine: groups from the page view (electra-one 6d0fe2e), live (part: Lua Sources engine)
- `bd485a988` Electra layout: the Electra's dim / highlight of the active set instead of the window frame (part: Lua Sources engine)
- `36ecd3aa6` docs: the Electra source engine (design as built, tests, Nura build); upstream candidates (part: Lua Sources engine)
- `18943c255` Anton: electra-one's rename (libanton, zynlibs/anton, AntonWidget, ZYNTHIAN_ANTON_*, engine code AT, anton-NN, presets/anton), zynthian_engine_anton, GridModel, docs anton-engine.md / qt-grid-layout.md (part: Lua Sources engine)
- `b735e3b45` Qt UI: the Grid layout and the Anton widget renderer under their own names (part: Lua Sources engine)
- `b8b914505` zynlibs/anton: anton-ctrl debb70b's wrapper (API 9)
- `e984245be` zynlibs/anton: anton-ctrl a88b354's wrapper (API 10, source_ports)
- `5fdc04fa5` Anton engine: the port map per processor (API 10, anton_source_ports)
- `8e89c6aef` Qt UI, Tk: Outputs in a Lua Sources processor's options
- `a09ff83c0` tests: the Anton port map
- `166efc891` docs: the Anton engine's port map (P3, P4)
- `f37b66eb7` Grid layout: the whole row of 6 is selected unless a V4 / V5 kit is set (part: Lua Sources engine)
