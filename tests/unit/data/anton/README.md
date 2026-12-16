# Recorded Anton page views (test data)

Page views as the library's `anton_page_view` returns them, one JSON list per preset in page order,
read by the Anton engine and Grid layout tests (`tests/unit/test_anton_*.py`).

- `grid-test-pages-native.json`, `grid-test-mini-pages-native.json`: anton-ctrl's own test presets
  `Grid_Test` (mk2) and `Grid_Test_Mini` (4×2), copied from anton-ctrl's `tests/fixtures/grid/`
  (commit e9abccf, API 15: page views with "overlay"). **Licence: GPL-3.0-only**, as anton-ctrl; used here only as test input.
  Re-record in anton-ctrl:
  `tools/record_page_views.py tests/fixtures/grid/Grid_Test.eproj tests/fixtures/grid/Grid_Test_Mini.eproj -d tests/fixtures/grid --strict`
  (see its `tests/fixtures/grid/README.md`), then copy them here.
- `step-seq-mk2-pages-native.json`, `step-seq-mini-pages-native.json` (every page, no detail shown) and
  `step-seq-mk2-detail-native.json`, `step-seq-mini-detail-native.json` (the current page's view with its
  `"overlay"` set and the detail page's own view, recorded with step 3's pad held): anton-ctrl's
  `presets/Sequencer/Step_Seq.eproj` with the steppads Steps pages and its "Step" detail page (API 15),
  copied from anton-ctrl's `tests/fixtures/presets-pages/` at commit 7bb24fa (= f02ef7d's recordings) (re-recorded: the Mini role colours). **Licence: GPL-3.0-only**,
  as above. Re-record in anton-ctrl with `tools/record_page_views.py ... --hold-step N` (that folder's README).
- The other recordings (Euclidean, Send LFO, Cartesian) are of presets in anton-ctrl's `data/`.

Recordings of third-party presets that aren't freely licensed (e.g. Acid Machine) are not committed;
record them locally with anton-ctrl's `tools/record_page_views.py PRESET -o OUT.json`.
- `euclid-drums-mini-pages-native.json`: anton-ctrl's `presets/Sequencer/Euclid_Drums.eproj`, its Mini
  layout (every page, as anton-ctrl's `tests/fixtures/presets-pages/euclid-drums-mini-pages-native.json`
  at commit 9e71384, API 17): a voice page's six knobs with switch callbacks (a push mutes the voice),
  its Ring a display widget without input, context buttons Mute / - / Prev / Next (pads with switch
  callbacks). **Licence: GPL-3.0-only**, as above. Re-record in anton-ctrl with
  `tools/record_page_views.py presets/Sequencer/Euclid_Drums.eproj --layout mini -o OUT.json`.
