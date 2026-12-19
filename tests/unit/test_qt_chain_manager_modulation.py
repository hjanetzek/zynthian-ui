"""The chain manager's modulation layer, the Qt screen (zynqt.screens.chain_manager; docs/modulation.md
"The modulation layer"): the layer toggle (slot, knob 1), the edges from the layer model, rebuilt
only on the manager's generation, the chains or the viewport, their values polled (no relayout), a
tap on an edge opens the matrix filtered to its pair (and the matrix's pair filter), a tap on a node
is as in the chains layer, the selected node's edges. QML offscreen: the toggle and the edges drawn,
a tap on an edge reaches the screen."""

import json
import os
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from PySide6.QtCore import QObject, Signal  # noqa: E402

from tests.unit.test_mod_graph import world, graph, manager, renderer, lfo  # noqa: E402,F401
from tests.unit.test_mod_layer import grid, M  # noqa: E402
from tests.unit.test_qt_modulation_matrix import FakeUI as MatrixUI  # noqa: E402
from tests.unit import test_qt_grid_layout as base  # noqa: E402
from zyngui import zynthian_mod_layer as ml  # noqa: E402

app = base.app
REPO = Path(__file__).resolve().parents[2]


class Bridge(QObject):
    chainsChanged = Signal()
    snapshotLoaded = Signal()
    activeChainChanged = Signal()


class FakeUI:
    def __init__(self, world, manager):
        cm = world.chain_manager
        cm.active_chain = world.chains[1]
        cm.get_pinned_pos = lambda: 99
        cm.get_chain_index = lambda cid: list(world.chains).index(cid)
        cm.set_active_chain_by_id = lambda cid: setattr(cm, "active_chain", world.chains[cid])
        for c in world.chains.values():
            c.current_processor = None
        self.chain_manager = cm
        self.state_manager = SimpleNamespace(modulation=manager)
        self.bridge = Bridge()
        self.current_processor = None
        self.shown = []
        self.matrix = []
        self.movingChain = False
        self.movingProcessor = False

    def set_current_processor(self, p):
        self.current_processor = p

    def show_screen(self, name, history=True):
        self.shown.append(name)

    def show_modulation_matrix(self, chain_id=None, by=None, pair=None):
        self.matrix.append((chain_id, by, pair))


@pytest.fixture
def screen(app, world, manager, renderer, lfo, monkeypatch):
    from zynqt.screens import chain_manager as cmod
    nodes = grid(world)
    for c in nodes:
        for r in c:
            for n in r:
                n.setdefault("is_dst", False)
                n.setdefault("is_src", False)
                if not isinstance(n["proc"], str):
                    n["proc"].is_bypassed = lambda: False
                    n["proc"].type = getattr(n["proc"], "type", "MIDI Synth")
    monkeypatch.setattr(cmod, "build_chain_graph", lambda cm: (nodes, 6))
    manager.add_binding(lfo.id, (5, "vol"), depth=0.4)
    manager.add_binding("proc:1:sine", (2, "cutoff"), depth=0.3)
    manager.add_binding("proc:1:sine", (2, "res"), depth=-0.7)
    ui = FakeUI(world, manager)
    s = cmod.ChainManager(ui)
    s.setLayerMetrics(M.block_w, M.block_h, M.h_spacing, M.v_spacing, M.node_x, M.node_y, M.label_h)
    s.build()
    yield s
    s.hide()


def counter(signal):
    seen = []
    signal.connect(lambda: seen.append(1))
    return seen


def test_the_layer_toggle(screen):
    assert screen.layer == "chains" and screen.modEdges == [] and not screen._timer.isActive()
    screen.setLayer("modulation")
    assert screen.layer == "modulation" and len(screen.modEdges) == 2 and screen._timer.isActive()
    assert screen.modNodes == {"2,1,0": True, "2,2,0": True, "0,1,0": True, "0,3,0": True}
    screen.toggleLayer()
    assert screen.layer == "chains" and screen.modEdges == [] and not screen._timer.isActive()
    # knob 1
    assert screen.zynpot(1, 1) and screen.layer == "modulation"
    assert screen.zynpot(1, -1) and screen.layer == "chains"
    screen.setLayer("audio")            # (not a layer yet)
    assert screen.layer == "chains"


def test_the_edges_for_qml(screen):
    screen.setLayer("modulation")
    e = next(e for e in screen.modEdges if e["targetName"] == "JC303")
    assert e["count"] == 2 and e["src"] == [2, 1, 0] and e["dst"] == [0, 1, 0] and e["stub"] == {}
    assert len(e["p0"]) == 2 and len(e["arrow"]) == 3 and e["dash"] == "solid" and e["color"] == "modulation"
    tick = next(e for e in screen.modEdges if e["targetName"] == "Dexed")
    assert tick["dash"] == "dot" and tick["weight"] == pytest.approx(0.4)


def test_rebuilt_only_on_the_generation_values_polled(screen, manager, lfo):
    screen.setLayer("modulation")
    edges, values = counter(screen.edgesChanged), counter(screen.edgeValuesChanged)
    screen.poll()
    assert edges == []                          # nothing changed: no relayout
    lfo.push(0.5) if hasattr(lfo, "push") else None
    screen.poll()
    assert edges == []
    # a depth is a value: no relayout either
    manager.set_binding_depth(manager.bindings[0], 0.9)
    screen.poll()
    assert edges == []
    # a new binding: the generation moved
    manager.add_binding(lfo.id, (4, "mix"))
    screen.poll()
    assert edges and len(screen.modEdges) == 3
    assert len(screen.modEdgeValues) == 3 and all(-1 <= v <= 1 for v in screen.modEdgeValues)
    del values


def test_the_viewport_makes_stubs(screen):
    screen.setLayer("modulation")
    screen.setViewport(0, 0, 110, 400)          # only Bass
    assert {e["stub"]["label"] for e in screen.modEdges} - {""} == {"AMS LFO (Mods)", "LFO 1 (Mods)"}     # (AMS LFO's two: one label)
    edges = counter(screen.edgesChanged)
    screen.setViewport(0, 0, 110, 400)          # the same: nothing
    assert edges == []
    screen.setViewport(0, 0, 1000, 1000)
    assert all(e["stub"] == {} for e in screen.modEdges) and edges


def test_a_tap_on_an_edge_opens_the_matrix_on_its_pair(screen):
    screen.setLayer("modulation")
    e = next(e for e in screen.modEdges if e["targetName"] == "JC303")
    assert screen.tapAt(*e["badge"])
    assert screen.ui.matrix == [(1, "target", (1, 2))]
    # a tap on a node is as in the chains layer (its page)
    nx, ny, w, h = ml.node_rect(screen.nodes, M, (0, 1, 0))
    assert screen.tapAt(nx + w / 2, ny + h / 2)
    assert screen.selected == [0, 1, 0] and screen.ui.shown[-1] == "processor_options"
    # nothing there
    assert not screen.tapAt(5000, 5000)


def test_the_selection_highlights_its_edges(screen):
    screen.setLayer("modulation")
    screen.select_node([2, 1, 0])               # AMS LFO
    assert [screen.modEdges[k]["sourceName"] for k in screen.edges_of_selection()] == ["AMS LFO"]
    # the keys move the selection over the nodes as in the chains layer
    screen.navigate("down")
    assert screen.selected == [2, 2, 0]
    assert [screen.modEdges[k]["targetName"] for k in screen.edges_of_selection()] == ["Dexed"]


def test_the_matrix_pair_filter(app, world, manager, renderer, lfo):
    from zynqt.screens.modulation_matrix import ModulationMatrix
    manager.add_binding(lfo.id, (5, "vol"), depth=0.4)
    manager.add_binding("proc:1:sine", (2, "cutoff"), depth=0.3)
    manager.add_binding("proc:1:sine", (2, "res"), depth=-0.7)
    ui = MatrixUI(world.chain_manager, manager)
    mx = ModulationMatrix(ui)
    mx.open(1, "target", pair=(1, 2))
    mx.build()
    assert mx.pairFilter and mx.chainName == "AMS LFO → JC303" and mx.chainFilter == 1
    assert [r["title"] for r in mx.rows if r["kind"] == "binding"] == ["cutoff", "res"]
    mx.chooseChain()
    assert ui.labels()[:2] == ["☒ AMS LFO → JC303", "☐ All chains"]
    ui.choose("All chains")
    assert not mx.pairFilter and mx.chainFilter == -1
    assert [r["title"] for r in mx.rows if r["kind"] == "binding"] == ["cutoff", "res", "vol"]
    # the pair's bindings gone: back to the chain
    mx.open(1, "target", pair=(1, 2))
    mx.build()
    manager.remove_bindings((2, "cutoff"))
    manager.remove_bindings((2, "res"))
    mx.poll()
    assert not mx.pairFilter
    mx.hide()


# ---------------------------------------------------------------------------
# QML offscreen
# ---------------------------------------------------------------------------

QML_SCRIPT = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QEventLoop, QObject, Property, Signal, Slot, QUrl, QPointF
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
app = QGuiApplication([])
repo = sys.argv[1]
theme = sys.argv[2]


def col(n):
    return {"chainId": n, "pinned": False, "active": n == 1, "modulation": n == 3,
            "rows": [[{"title": f"Chain {n}", "kind": "chain", "bypassed": False, "isDst": False}],
                     [{"title": f"Proc {n}", "kind": "modulation" if n == 3 else "synth", "bypassed": False,
                       "isDst": True}]]}


class CM(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.calls = []
        self._layer = "chains"
        self.metrics = None

    @Property("QVariantList", notify=changed)
    def graph(self): return [col(1), col(2), col(3)]
    @Property("QVariantList", notify=changed)
    def selection(self): return [2, 1, 0]
    @Property(str, notify=changed)
    def layer(self): return self._layer
    @Property("QVariantList", notify=changed)
    def modEdges(self):
        if self._layer != "modulation" or not self.metrics:
            return []
        bw, bh, hs, vs, nx, ny, lh = self.metrics
        x0 = 2 * (bw + hs) + nx            # Proc 3's left side
        x1 = nx + bw                       # Proc 1's right side
        y = ny + bh + vs + bh / 2
        e = {"src": [2, 1, 0], "dst": [0, 1, 0], "p0": [x0, y], "c1": [x0 - 60, y], "c2": [x1 + 60, y],
             "p3": [x1, y], "arrow": [[x1 + 8, y - 4], [x1, y], [x1 + 8, y + 4]], "badge": [(x0 + x1) / 2, y],
             "count": 2, "weight": 0.5, "dash": "dash", "state": "active", "color": "modulation", "stub": {},
             "title": "Proc 3 → Proc 1", "sourceName": "Proc 3", "targetName": "Proc 1", "reason": "",
             "latency": "+P", "index": 0}
        stub = dict(e, dst=[], p3=[x0 - 30, 5], stub={"x": x0 - 30, "y": 5, "side": "top", "label": "Far",
                                                       "end": "target"}, count=1, dash="dot")
        return [e, stub]
    @Property("QVariantList", notify=changed)
    def modEdgeValues(self): return [0.5, -1]
    @Property("QVariantMap", notify=changed)
    def modNodes(self): return {"2,1,0": True, "0,1,0": True}
    @Property(str, notify=changed)
    def modEmptyText(self): return ""

    @Slot(str)
    def setLayer(self, layer):
        self._layer = layer
        self.calls.append(["layer", layer])
        self.changed.emit()
    @Slot(float, float, float, float, float, float, float)
    def setLayerMetrics(self, *a):
        self.metrics = a
        self.changed.emit()
    @Slot(float, float, float, float)
    def setViewport(self, *a): self.calls.append(["viewport"] + list(a))
    @Slot(float, float, result=bool)
    def tapAt(self, x, y):
        self.calls.append(["tapAt", x, y])
        return True
    @Slot(float, float, result=bool)
    def longPressAt(self, x, y): return False
    @Slot(int, int, int)
    def tapNode(self, c, r, i): self.calls.append(["tapNode", c, r, i])
    @Slot(int, int, int)
    def longPressNode(self, c, r, i): pass


class Zyn(QObject):
    def __init__(self):
        super().__init__()
        self._cm = CM()

    @Property(QObject, constant=True)
    def chainManager(self): return self._cm
    @Property(bool, constant=True)
    def movingChain(self): return False
    @Property(bool, constant=True)
    def movingProcessor(self): return False


engine = QQmlEngine()
if theme:
    from PySide6.QtQml import QQmlFileSelector
    sel = QQmlFileSelector(engine)
    sel.setExtraSelectors([theme])
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\n' % repo + '''
Window { width: 800; height: 480; visible: true
  ChainManagerScreen { objectName: "screen"; anchors.fill: parent }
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
out = {"toggle": item("chainManagerLayers") is not None and item("chainManagerLayers").property("visible")}
seg = next(ch for ch in item("chainManagerLayers").childItems() if ch.objectName() == "chainManagerLayer_modulation")
p = seg.mapToScene(QPointF(seg.width() / 2, seg.height() / 2))
QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, p.toPoint())
spin(300)
out["layer"] = zyn._cm._layer
layer = item("modEdgeLayer")
out["layerVisible"] = layer.property("visible")
shapes = [ch for ch in layer.childItems() if ch.objectName() == "" and ch.width() > 0]
out["edgeItems"] = len([ch for ch in layer.childItems() if ch.metaObject().className().startswith("ModEdge")
                        or "ModEdge" in ch.metaObject().className()])
out["metrics"] = zyn._cm.metrics is not None
out["viewport"] = any(cl[0] == "viewport" for cl in zyn._cm.calls)
# a tap in the layer goes to tapAt (content coordinates)
bw, bh, hs, vs, nx, ny, lh = zyn._cm.metrics
x = (2 * (bw + hs) + nx + nx + bw) / 2
y = ny + bh + vs + bh / 2
pt = layer.mapToScene(QPointF(x, y))
QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, pt.toPoint())
spin(300)
out["taps"] = [cl for cl in zyn._cm.calls if cl[0] in ("tapAt", "tapNode")]
img = w.grabWindow() if hasattr(w, "grabWindow") else None
if img is not None and len(sys.argv) > 3:
    img.save(sys.argv[3])
print(json.dumps(out), flush=True)
sys.stderr.flush()
os._exit(0)
"""


@pytest.mark.parametrize("theme", ["", "slate"])
def test_the_qml_draws_the_layer(tmp_path, theme):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "m.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    p = subprocess.run([sys.executable, str(script), str(REPO), theme, str(tmp_path / "shot.png")],
                       capture_output=True, text=True, timeout=90, env=env)
    assert p.returncode == 0, p.stderr[-3000:]
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("{")), None)
    assert line, p.stdout[-2000:] + p.stderr[-3000:]
    out = json.loads(line)
    assert "error" not in out, out
    assert out["toggle"] and out["layer"] == "modulation" and out["layerVisible"]
    assert out["edgeItems"] == 2 and out["metrics"] and out["viewport"]
    assert out["taps"] and out["taps"][-1][0] == "tapAt"
    warnings = [ln for ln in p.stderr.splitlines() if "ChainManagerScreen.qml" in ln]
    assert not warnings, warnings
