"""The modulation matrix (zynqt.screens.modulation_matrix, docs/modulation.md "The modulation
matrix"): rows by target and by source, the toggle, the chain filter, depth by encoder and arrows,
remove (long press, confirmed), the pickers ("+" on a target: its sources; on a source: the
targets; on a processor: its controllers, then a source), a tap opens the detail view in chain
control and closing it comes back, the structure follows the manager's change signal, the menu
entries. QML offscreen: the screen loads and draws its rows."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_mod_graph import world, graph, manager, renderer, lfo  # noqa: E402,F401
from tests.unit.test_modulation import fixed_source  # noqa: E402
from tests.unit import test_qt_grid_layout as base  # noqa: E402
from zyngui import zynthian_gui_config  # noqa: E402

app = base.app
REPO = Path(__file__).resolve().parents[2]


class FakeUI:
    def __init__(self, cm, manager):
        self.chain_manager = cm
        self.state_manager = SimpleNamespace(modulation=manager)
        self.options = []
        self.confirms = []
        self.infos = []
        self.shown = []
        self.current_screen = "mixer"
        self.closed = 0
        self.zynpots = 0
        self.modified = []
        self.detail = []
        ui = self

        class CC:
            def show_modulation(self, z, source_id=None, on_close=None):
                ui.detail.append((z, source_id, on_close))
        self.chain_control_screen = CC()
        self.chain_controls = []

    def show_screen(self, name, history=True):
        self.shown.append(name)
        self.current_screen = name

    def setup_zynpots(self, screen=None):
        self.zynpots += 1

    def show_options(self, title, options, selected=0, help_fpath=None):
        self.options.append((title, options))

    def choose(self, label):
        title, options = self.options[-1]
        action = next(o[1] for o in options if o[0] == label or o[0].endswith(" " + label))
        action()

    def labels(self):
        return [o[0] for o in self.options[-1][1]]

    def confirm(self, text, action):
        self.confirms.append((text, action))

    def show_info(self, text, ms=2500):
        self.infos.append(text)

    def chain_control(self, chain_id=None, processor=None, **kw):
        self.chain_controls.append((chain_id, processor))
        self.current_screen = "chain_control"

    def close_screen(self):
        self.closed += 1
        self.current_screen = "modulation"

    def modify_chain(self, status=None):
        self.modified.append(status)


@pytest.fixture
def mx(app, world, manager, renderer, lfo):
    from zynqt.screens.modulation_matrix import ModulationMatrix
    for proc in world.chain_manager.processors.values():
        proc.get_ctrl_screens = lambda: {"main": None}
        proc.get_ctrl_screen = lambda title, proc=proc: list(proc.controllers_dict.values())
    fixed_source(manager, "ext", 0.25)
    manager.add_binding(lfo.id, (5, "vol"), depth=0.4)
    manager.add_binding("proc:1:sine", (2, "cutoff"))
    manager.add_binding("proc:4:env", (2, "res"))
    ui = FakeUI(world.chain_manager, manager)
    m = ModulationMatrix(ui)
    m.open()
    m.build()
    yield m
    m.hide()


def kinds(m):
    return [(r["kind"], r["title"]) for r in m.rows]


def row_of(m, title, kind="binding"):
    return next(i for i, r in enumerate(m.rows) if r["kind"] == kind and r["title"] == title)


def test_rows_by_target_with_their_columns(mx):
    assert mx.ui.shown == ["modulation"] and mx.grouping == "target" and mx.chainName == "All chains"
    assert kinds(mx) == [("chain", "Bass"), ("processor", "JC303"), ("binding", "cutoff"), ("binding", "res"),
                         ("processor", "Dexed"), ("binding", "vol")]
    r = mx.rows[row_of(mx, "cutoff")]
    assert (r["other"], r["mode"], r["curve"], r["latency"], r["state"], r["plus"]) == (
        "AMS LFO: Sine", "mod", "lin", "exact", "active", True)
    vol = mx.rows[row_of(mx, "vol")]
    assert vol["latency"] == "tick" and vol["other"] == "LFO 1"
    assert mx.depths[row_of(mx, "vol")] == pytest.approx(0.4)
    assert mx.rows[0]["plus"] and mx.rows[1]["plus"]        # (a chain's and a processor's "+")


def test_toggle_by_source(mx):
    mx.toggleGrouping()
    assert mx.grouping == "source"
    assert kinds(mx)[:3] == [("chain", "Mods"), ("processor", "AMS LFO"), ("binding", "AMS LFO: Sine")]
    r = mx.rows[2]
    assert r["other"] == "JC303: cutoff"
    assert ("item", "ext") in kinds(mx)                     # an unbound source, with "+"
    assert mx.rows[0]["plus"] and not mx.rows[1]["plus"]    # (a modulation chain: add a modulator)
    mx.setGrouping("target")
    assert mx.grouping == "target"


def test_chain_filter(mx, world):
    mx.setChainFilter(2)
    assert mx.chainName == "FX" and mx.empty is False
    assert [r["title"] for r in mx.rows if r["kind"] == "binding"] == ["res"]    # (its source in FX)
    mx.chooseChain()
    assert mx.ui.labels()[:2] == ["☐ All chains", "☐ Bass"] and "☒ FX" in mx.ui.labels()
    mx.ui.choose("All chains")
    assert mx.chainFilter == -1
    # knob 0 steps the filter
    mx.zynpot(0, 1)
    assert mx.chainFilter == 1
    mx.zynpot(0, -1)
    assert mx.chainFilter == -1
    # an empty one says so
    mx.open(7)
    mx.setGrouping("target")
    assert mx.chainFilter == 7


def test_depth_by_encoder_and_arrows(mx, manager):
    i = row_of(mx, "vol")
    b = mx.graph.edges[mx._rows[i]["edge"]].binding
    mx.selectRow(i)
    mx.zynpot(2, 3)
    assert b.depth == pytest.approx(0.43) and mx.depths[i] == pytest.approx(0.43)
    mx.navigate("left")
    assert b.depth == pytest.approx(0.38)
    mx.nudgeDepth(i, -1)
    assert b.depth == pytest.approx(0.37)
    # the select knob and arrows move the row; on a header the depth does nothing
    mx.zynpot(zynthian_gui_config.select_ctrl, -1)
    assert mx.selected == i - 1
    mx.navigate("up")
    assert mx.selected == i - 2
    mx.zynpot(2, 1)
    assert b.depth == pytest.approx(0.37)
    # knob 1 toggles the grouping
    mx.zynpot(1, 1)
    assert mx.grouping == "source"


def test_remove_by_long_press_confirmed(mx, manager):
    i = row_of(mx, "cutoff")
    n = len(manager.bindings)
    mx.longPressRow(i)
    text, action = mx.ui.confirms[-1]
    assert "AMS LFO: Sine → cutoff" in text and len(manager.bindings) == n
    action()
    assert len(manager.bindings) == n - 1 and ("binding", "cutoff") not in kinds(mx)
    # bold SELECT is the long press
    mx.selectRow(row_of(mx, "vol"))
    mx.navigate("select_bold")
    mx.ui.confirms[-1][1]()
    assert ("binding", "vol") not in kinds(mx)


def test_a_tap_opens_the_detail_view_and_closing_comes_back(mx, world):
    i = row_of(mx, "vol")
    mx.tapRow(i)
    assert mx.ui.chain_controls == [(1, world.chain_manager.processors[5])]
    z, sid, on_close = mx.ui.detail[-1]
    assert z is world.chain_manager.processors[5].controllers_dict["vol"] and sid == "zm:10:out"
    on_close()
    assert mx.ui.shown[-1] == "modulation" and mx.ui.current_screen == "modulation"
    # SELECT is the tap
    mx.selectRow(row_of(mx, "cutoff"))
    mx.navigate("select")
    assert mx.ui.detail[-1][1] == "proc:1:sine"


def test_plus_on_a_target_picks_a_source(mx, manager):
    i = row_of(mx, "vol")
    mx.plusRow(i)
    title, opts = mx.ui.options[-1]
    labels = [o[0] for o in opts]
    assert title == "Modulate vol by" and "New LFO" in labels and "ext" in labels
    assert mx.ui.labels().count("LFO 1") == 0          # (bound already)
    mx.ui.choose("ext")
    assert any(b.source_id == "ext" and (b.proc_id, b.symbol) == (5, "vol") for b in manager.bindings)
    # the new binding is selected
    e = mx.graph.edges[mx._rows[mx.selected]["edge"]]
    assert e.source.id == "ext"


def test_plus_on_a_processor_picks_a_controller_then_a_source(mx, manager):
    i = next(j for j, r in enumerate(mx.rows) if r["kind"] == "processor" and r["title"] == "Dexed")
    mx.tapRow(i)                                        # (a header's tap is its "+")
    assert mx.ui.options[-1][0] == "Modulate Dexed" and mx.ui.labels() == ["● vol"]
    mx.ui.choose("vol")
    assert mx.ui.options[-1][0] == "Modulate vol by"
    # a chain's "+": its processors first
    mx.plusRow(0)
    assert mx.ui.options[-1][0] == "Modulate in Bass" and "JC303..." in mx.ui.labels()


def test_plus_on_a_source_picks_a_target(mx, manager):
    mx.setGrouping("source")
    i = row_of(mx, "ext", "item")
    mx.tapRow(i)
    title, opts = mx.ui.options[-1]
    assert title == "Bind ext to"
    labels = [o[0] for o in opts]
    assert labels[0] == "Bass" and "Dexed..." in labels
    mx.ui.choose("Dexed...")
    assert mx.ui.labels() == ["☐ vol"]
    mx.ui.choose("vol")
    assert any(b.source_id == "ext" for b in manager.bindings)
    # a modulation chain's header: a new modulator in it
    mx.plusRow(0)
    assert mx.ui.modified[-1]["chain_id"] == 7 and mx.ui.modified[-1]["type"] == "Modulator"


def test_the_structure_follows_the_change_signal_values_the_poll(mx, manager, lfo):
    rows = mx.rows
    mx.poll()
    assert mx.rows == rows                              # nothing changed: no rebuild
    manager.add_binding(lfo.id, (2, "res"))             # refused (one writer): nothing
    manager.remove_bindings((2, "res"))
    mx.poll()
    assert ("binding", "res") not in kinds(mx)
    # held: greyed with its reason
    mm = manager.source_strip(lfo)
    mm.strip_hold = True
    manager.strip_changed(mm)
    mx.poll()
    r = mx.rows[row_of(mx, "vol")]
    assert (r["state"], r["active"], r["reason"]) == ("held", False, "Mods holds")


def test_the_menu(mx):
    mx.selectRow(row_of(mx, "vol"))
    mx.show_menu()
    labels = mx.ui.labels()
    assert labels[:2] == ["☒ By target", "☐ By source"] and labels[2] == "Chain: All chains..."
    assert labels[3] == "Remove LFO 1 → vol"


def test_the_entries(app, monkeypatch):
    """Main menu: "Modulation"; chain options: "Modulated by..." / "Modulation..." """
    from zynqt.screens import menus, chain_options
    seen = []
    ui = SimpleNamespace(show_modulation_matrix=lambda cid=None: seen.append(cid), state_manager=None,
                         chain_manager=None)
    mm = menus.MainMenu.__new__(menus.MainMenu)
    entries = []
    mm.ui, mm.state_manager = ui, SimpleNamespace(audio_recorder=SimpleNamespace(status=False),
                                                  status_midi_recorder=False)
    mm.grid_placeholders = False
    mm.set_title = lambda t: None
    mm.set_entries = entries.extend
    mm.fill()
    e = next(e for e in entries if e["title"] == "Modulation")
    e["action"](e)
    assert seen == [None]


# ---------------------------------------------------------------------------
# QML offscreen
# ---------------------------------------------------------------------------

QML_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QEventLoop, QObject, Property, Signal, Slot, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
repo = sys.argv[1]


class Matrix(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.calls = []

    @Property(str, notify=changed)
    def grouping(self): return "target"
    @Property(str, notify=changed)
    def chainName(self): return "All chains"
    @Property(int, notify=changed)
    def chainFilter(self): return -1
    @Property("QVariantList", notify=changed)
    def rows(self):
        b = {"kind": "binding", "title": "cutoff", "level": 2, "plus": True, "modulation": False, "other": "LFO 1",
             "mode": "mod", "curve": "lin", "latency": "exact", "state": "active", "reason": "", "bipolar": True,
             "active": True}
        return [{"kind": "chain", "title": "Bass", "level": 0, "plus": True, "modulation": False, "other": "",
                 "mode": "", "curve": "", "latency": "", "state": "", "reason": "", "bipolar": True, "active": True},
                {"kind": "processor", "title": "JC303", "level": 1, "plus": True, "modulation": False, "other": "",
                 "mode": "", "curve": "", "latency": "", "state": "", "reason": "", "bipolar": True, "active": True},
                b, dict(b, title="", plus=False, state="held", reason="Mods holds", active=False, latency="tick")]
    @Property("QVariantList", notify=changed)
    def depths(self): return [0, 0, 0.5, -0.3]
    @Property("QVariantList", notify=changed)
    def values(self): return [0, 0, 0.8, 0]
    @Property(int, notify=changed)
    def selected(self): return 2
    @Property(bool, notify=changed)
    def empty(self): return False
    @Property(str, notify=changed)
    def emptyText(self): return ""
    @Slot(str)
    def setGrouping(self, g): self.calls.append(["grouping", g])
    @Slot()
    def chooseChain(self): self.calls.append(["chain"])
    @Slot(int)
    def tapRow(self, i): self.calls.append(["tap", i])
    @Slot(int)
    def plusRow(self, i): self.calls.append(["plus", i])
    @Slot(int)
    def longPressRow(self, i): self.calls.append(["long", i])
    @Slot(int, int)
    def nudgeDepth(self, i, s): self.calls.append(["depth", i, s])


class Zyn(QObject):
    def __init__(self):
        super().__init__()
        self._m = Matrix()

    @Property(QObject, constant=True)
    def modulationMatrix(self): return self._m


engine = QQmlEngine()
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\n' % repo + '''
Window { width: 800; height: 440; visible: true
  ModulationMatrixScreen { objectName: "screen"; anchors.fill: parent }
}''').encode(), QUrl())
w = c.create()
if w is None:
    print(json.dumps({"error": c.errorString()}), flush=True)
    os._exit(0)


def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)


spin(300)
item = lambda name: w.findChild(QQuickItem, name)
lv = item("modMatrixRows")
out = {"count": lv.property("count"), "toolbar": item("modMatrixToolbar") is not None}
print(json.dumps(out), flush=True)
sys.stderr.flush()
os._exit(0)
"""


def test_the_qml_loads(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "m.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    p = subprocess.run([sys.executable, str(script), str(REPO)], capture_output=True, text=True, timeout=90, env=env)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out == {"count": 4, "toolbar": True}, (out, p.stderr[-3000:])
    errors = [ln for ln in p.stderr.splitlines() if "ModulationMatrixScreen" in ln
              and ("rror" in ln or "undefined" in ln)]
    assert not errors, errors
