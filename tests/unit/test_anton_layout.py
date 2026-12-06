"""zyngine.anton_layout: the copy of electra-one's layout rules gives the pages electra-one's tool
gives (tests/unit/data/anton_layout_fixture.json, tools/anton_layout_fixture.py), and the row
packing (electra-one docs/zynthian-page-model.md §10) on any grid size."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from zyngine import anton_layout as el

_spec = importlib.util.spec_from_file_location(
    "anton_layout_fixture", Path(__file__).resolve().parents[2] / "tools" / "anton_layout_fixture.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

DATA = Path(__file__).parent / "data" / "anton_layout_fixture.json"
FIXTURE = json.loads(DATA.read_text())
LAYOUT_FILE = Path(el.__file__)


def test_copy_is_the_source_the_fixture_came_from():
    """The shared part of the copy (without the origin note and the row packing) is the file the
    fixture was generated from: change both together (regenerate the fixture)"""
    text = LAYOUT_FILE.read_text()
    assert hashlib.sha256(fx.shared_part(text).encode()).hexdigest() == FIXTURE["source_sha256"]


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_pages_as_electra_one(case):
    got = fx.expected(el, case, el)
    assert got["blocks"] == case["expected"]["blocks"]
    for size, pages in case["expected"]["rows"].items():
        assert got["rows"][size] == pages, size


def C(name, kind="float", group=None, **kw):
    return el.Control(name, name.lower().replace(" ", "_"), kind, group_name=group, **kw)


def screen(name, controls, group=None):
    group = group or name
    for c in controls:
        c.group_name = c.group_name or group
    return (name, group, group, controls)


def adsr(group="Amp Env"):
    return screen(group, [C("Attack"), C("Decay"), C("Sustain"), C("Release")])


def cells(page):
    return [[(c.column, c.span, c.kind, c.name) for c in row] for row in page.rows]


def test_rows_fill_in_order_and_sections_start_rows():
    screens = [screen("Osc 1", [C("Wave", "list", points=[(0, "a"), (1, "b"), (2, "c")]), C("Tune"), C("Level")]),
               screen("Osc 2", [C("Wave2"), C("Tune2"), C("Level2"), C("Width")]),
               screen("Filter", [C("Cutoff"), C("Reso")])]
    pages = el.pack_rows(screens, 6, 6)
    assert len(pages) == 1
    rows = pages[0].rows
    # Osc 1 and Osc 2 are one section ("Osc", the first word): 7 controls fill a row of 6, then 1;
    # Filter, a short section (2 controls), goes on the rest of that row
    assert [len(r) for r in rows] == [6, 3]
    assert [c.name for c in rows[0]] == ["Wave", "Tune", "Level", "Wave2", "Tune2", "Level2"]
    assert rows[1][1].name == "Cutoff" and rows[1][1].column == 1
    # a section that isn't short (4 controls) starts a new row
    screens.append(screen("Amp", [C("Gain"), C("Pan"), C("Drive"), C("Width")]))
    rows = el.pack_rows(screens, 6, 6)[0].rows
    assert [len(r) for r in rows] == [6, 3, 4] and rows[2][0].name == "Gain" and rows[2][0].column == 0
    assert pages[0].sections == ["Osc", "Filter"]
    assert pages[0].name == "Osc/Filter"
    # labels: runs of one group in a row
    assert (0, 0, 2, "Osc 1", "Osc 1") in pages[0].labels and (0, 3, 5, "Osc 2", "Osc 2") in pages[0].labels


@pytest.mark.parametrize("columns,rows", [(6, 6), (4, 2), (8, 1), (3, 5), (1, 1)])
def test_any_grid_size(columns, rows):
    screens = [screen(f"Group{g} - P{p}", [C(f"G{g}P{p}C{i}") for i in range(4)]) for g in range(3) for p in range(3)]
    pages = el.pack_rows(screens, columns, rows)
    placed = [c for p in pages for row in p.rows for c in row]
    assert [c.controls[0].name for c in placed] == [c.name for s in screens for c in s[3]]
    for p in pages:
        assert 1 <= len(p.rows) <= rows
        for row in p.rows:
            assert sum(c.span for c in row) <= columns
            assert all(c.column + c.span <= columns for c in row)


def test_section_not_split_when_it_fits_a_page():
    # 6x2: section A takes 1 row, B 2 rows: B doesn't fit what is left of page 1, so page 2
    screens = [screen("A", [C("a1"), C("a2")]), screen("B", [C(f"b{i}") for i in range(12)])]
    pages = el.pack_rows(screens, 6, 2)
    assert [p.name for p in pages] == ["A", "B"]
    assert [len(p.rows) for p in pages] == [1, 2]


def test_big_section_fills_pages_and_goes_on():
    screens = [screen("Seq - Steps", [C(f"Step {i}") for i in range(40)])]
    pages = el.pack_rows(screens, 6, 6)
    assert [p.name for p in pages] == ["Seq", "Seq 2"]
    assert sum(len(r) for r in pages[0].rows) == 36 and sum(len(r) for r in pages[1].rows) == 4


def test_envelope_is_one_cell_with_a_column_per_stage():
    screens = [screen("Osc", [C("Wave"), C("Tune"), C("Level")]), adsr("Osc Env")]
    page = el.pack_rows(screens, 6, 6)[0]
    # one section ("osc"): 3 controls, then the envelope doesn't fit in the 3 columns left
    assert cells(page) == [[(0, 1, "float", "Wave"), (1, 1, "float", "Tune"), (2, 1, "float", "Level")],
                           [(0, 4, "adsr", "Osc Env")]]
    env = page.rows[1][0]
    assert [c.name for c in env.controls] == ["Attack", "Decay", "Sustain", "Release"]


def test_envelope_stages_in_order_and_adr():
    screens = [screen("Filter EG", [C("Release"), C("Attack"), C("Decay")])]
    env = el.pack_rows(screens, 6, 6)[0].rows[0][0]
    assert env.kind == "adr" and env.span == 3
    assert [c.name for c in env.controls] == ["Attack", "Decay", "Release"]


def test_envelope_on_a_narrow_row_stays_controls():
    page = el.pack_rows([adsr()], 3, 4)[0]
    assert [len(r) for r in page.rows] == [3, 1]
    assert all(c.span == 1 and c.kind == "float" for r in page.rows for c in r)
    # 4 columns (the Mini): the envelope fits exactly
    assert cells(el.pack_rows([adsr()], 4, 2)[0]) == [[(0, 4, "adsr", "Amp Env")]]


def test_paths_left_out_unless_kept():
    screens = [screen("File", [C("file", "path"), C("Gain")])]
    assert [c.name for c in el.pack_rows(screens)[0].rows[0]] == ["Gain"]
    assert [c.kind for c in el.pack_rows(screens, keep_paths=True)[0].rows[0]] == ["path", "float"]


def test_same_page_names_numbered():
    screens = [screen("A", [C(f"a{i}") for i in range(6)]), screen("B x", [C("b")], group="B x"),
               screen("A", [C(f"c{i}") for i in range(6)])]
    names = [p.name for p in el.pack_rows(screens, 6, 1)]
    assert names == ["A", "B x", "A 2"]


def test_bad_size():
    with pytest.raises(ValueError):
        el.pack_rows([], 0, 6)


def test_zynthians_layout_keeps_the_names():
    """The Electra's controls show 14 characters ("Pitc Range"); zynthian's cells fit the text,
    so its layout (zynthian_grid_model.pack_rows_full_names) keeps the names, and the limit is
    back afterwards"""
    from zyngui import zynthian_grid_model as em
    screens = [screen("Control", [C("Pitchbend Range"), C("Breathctrl Assign")])]
    assert [c.name for c in el.pack_rows(screens)[0].rows[0]] == ["Pitc Range", "Brea Assign"]
    assert [c.name for c in em.pack_rows_full_names(screens, 6, 6)[0].rows[0]] == \
        ["Pitchbend Range", "Breathctrl Assign"]
    assert el.CONTROL_NAME == 14
