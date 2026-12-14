# Recorded Anton page views (test data)

Page views as the library's `anton_page_view` returns them, one JSON list per preset in page order,
read by the Anton engine and Grid layout tests (`tests/unit/test_anton_*.py`).

- `grid-test-pages-native.json`, `grid-test-mini-pages-native.json`: anton-ctrl's own test presets
  `Grid_Test` (mk2) and `Grid_Test_Mini` (4×2), copied from anton-ctrl's `tests/fixtures/grid/`
  (commit e9abccf, API 15: page views with "overlay"). **Licence: GPL-3.0-only**, as anton-ctrl; used here only as test input.
  Re-record in anton-ctrl:
  `tools/record_page_views.py tests/fixtures/grid/Grid_Test.eproj tests/fixtures/grid/Grid_Test_Mini.eproj -d tests/fixtures/grid --strict`
  (see its `tests/fixtures/grid/README.md`), then copy them here.
- The other recordings (Euclidean, Send LFO, Cartesian) are of presets in anton-ctrl's `data/`.

Recordings of third-party presets that aren't freely licensed (e.g. Acid Machine) are not committed;
record them locally with anton-ctrl's `tools/record_page_views.py PRESET -o OUT.json`.
