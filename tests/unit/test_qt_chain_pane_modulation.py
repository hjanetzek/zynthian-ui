"""The chain pane's modulations (zynqt.screens.control: chainPaneNodes, docs/modulation.md "The
chain pane"): a modulation chain's modulators and its strip, an instrument chain's per-processor
modulations (one item per binding, collapsed to a count), a tap opens the modulator's page (a ZM
modulator's controller page, a Lua Source's Lanes page), a collapsed one the matrix filtered to the
chain, a long press the binding's detail view. QML offscreen: a sub item is smaller, indented, in
the modulation colour."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit import test_qt_grid_layout as base  # noqa: E402
from zyngui import zynthian_mod_graph as mg  # noqa: E402
from zyngui import zynthian_gui_config  # noqa: E402

app = base.app
REPO = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# The chain pane
# ---------------------------------------------------------------------------

class ModChain(base.Chain):
    """test_qt_grid_layout's chain as a modulation chain: the strip, a ZM LFO"""

    def __init__(self, chain_id, name):
        super().__init__(chain_id, name, 1)
        self.procs[0].type = "Modulator"
        self.procs[0].eng_code = "ZM/LFO"
        self.procs[0].engine.name = "LFO 1"
        self.modulation_proc = base.Proc("Modulation Strip", [("Strip", [base.ctrl("amount")])], self, "MM")
        self.modulation_proc.type = "Modulator"
        self.modulation_proc.strip_amount, self.modulation_proc.strip_hold = 1.0, False
        self.procs = [self.modulation_proc, self.procs[0]]
        self.midi_slots, self.synth_slots, self.audio_slots = [], [], []
        self.mod_slots = [[self.modulation_proc], [self.procs[1]]]
        self.current_processor = self.procs[1]

    def is_modulation(self):
        return True

    def is_midi(self):
        return False


@pytest.fixture
def pane(app, monkeypatch):
    from zyngine.zynthian_modulation import ModulationManager, ModulationSource
    from zyngui import zynthian_control_grid_data as gd
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "grid")
    monkeypatch.setattr(zynthian_gui_config, "kit_version", "V5")
    a, b, m = base.Chain(1, "Lead", 2), base.Chain(2, "Pad", 1), ModChain(9, "Mods")
    for c in (a, b):
        c.midi_slots, c.synth_slots, c.audio_slots = [], [[c.procs[0]]], [[c.procs[1]]]
        c.is_audio = lambda: True
        c.is_modulation = lambda: False
        c.modulation_proc = None
    pid = 1
    for c in (a, b, m):
        for p in c.procs:
            p.id = pid
            p.chain_id = c.chain_id
            pid += 1
            p.engine.supports_modulation = True
            p.engine.zctrl_supports_modulation = lambda z: True
            p.engine.send_controller_value = lambda z: None
            for z in p.controllers_dict.values():
                z.engine = p.engine
    cm = base.ChainManager([a, b, m])
    cm.processors = {p.id: p for c in (a, b, m) for p in c.procs}
    ui = base.UI(cm)
    mgr = ModulationManager(SimpleNamespace(chain_manager=cm))
    mgr._start = lambda: None
    ui.state_manager.modulation = mgr
    ui.state_manager.enable_learn_cc = ui.state_manager.disable_learn_cc = lambda *a: None
    lfo_proc = m.procs[1]
    lfo_proc.name = "LFO 1"
    from tests.unit.zm_helpers import lfo_source
    lfo = lfo_source(mgr, f"zm:{lfo_proc.id}:out", owner=lfo_proc)
    # a Lua Source (AT) in the Pad chain: lanes
    at = b.procs[0]
    at.eng_code = "AT"
    at.engine.provides_modulation_sources = True
    lane = mgr.register_source(ModulationSource(f"proc:{at.id}:1.1.out", "Lane 1", owner=at))
    cc = control.ChainControl(ui)
    shown, matrix = [], []

    def chain_control(chain_id=None, processor=None, **kw):
        cm.set_active_chain_by_id(chain_id)
        ui.set_current_processor(processor)
        shown.append((chain_id, processor))
        cc.build()
    ui.chain_control = chain_control
    ui.show_modulation_matrix = lambda cid=None: matrix.append(cid)
    ui.close_control_pane = lambda: False
    ui.movingProcessor = False
    ui.show_info = lambda *a: None
    cc.build()
    yield SimpleNamespace(cc=cc, a=a, b=b, m=m, cm=cm, mgr=mgr, lfo=lfo, lane=lane, shown=shown, matrix=matrix, ui=ui)
    gd.shared_selection.clear_owner(cc)
    cc._timer.stop()
    mgr.stop()


def titles(cc):
    return [(n["title"], n["kind"], n["sub"]) for n in cc.chainPaneNodes]


def test_a_modulation_chain_lists_its_modulators_and_strip(pane):
    pane.cm.set_active_chain_by_id(9)
    pane.cc.build()
    pane.mgr.add_binding(pane.lfo.id, pane.a.procs[0].controllers_dict["c1_0_0"])
    pane.mgr.add_binding(pane.lfo.id, pane.a.procs[0].controllers_dict["c1_0_1"])
    pane.cc._refresh()
    assert titles(pane.cc) == [("Chain Options", "other", False), ("LFO 1\n→ 2 targets", "modulation", False),
                               ("Modulation Strip", "modulation", False)]
    # (the Tk-like side chain of the keypad layout too, without the counts)
    assert [n["title"] for n in pane.cc.chainNodes] == ["Chain Options", "LFO 1", "Modulation Strip"]


def test_an_instrument_chain_lists_each_processors_modulations(pane):
    cc = pane.cc
    z0, z1 = pane.a.procs[0].controllers_dict["c1_0_0"], pane.a.procs[0].controllers_dict["c1_0_1"]
    pane.mgr.add_binding(pane.lfo.id, z0)
    pane.mgr.add_binding(pane.lane.id, z1)
    assert titles(cc)[:2] == [("Chain Options", "other", False), ("MIDI Input\nCH#02", "midi", False)]
    cc._refresh()                                   # (the tick sees the change)
    t = titles(cc)
    assert t[2:5] == [("Lead", "synth", False), ("LFO 1 → c1_0_0", "modulation", True),
                      ("Lane 1 → c1_0_1", "modulation", True)]
    assert t[5][0] == "Mixer"
    # the selected item is the current processor's, not a modulation
    assert cc.chainPaneNodes[cc.chainPaneNode]["title"] == "Lead"
    # held: greyed (bypassed) with its state
    pane.m.modulation_proc.strip_hold = True
    pane.mgr.strip_changed(pane.m.modulation_proc)
    cc._refresh()
    sub = cc.chainPaneNodes[3]
    assert (sub["state"], sub["bypassed"], sub["reason"]) == ("held", True, "Mods holds")


def test_many_modulations_collapse_to_a_count_and_open_the_matrix(pane):
    cc = pane.cc
    for z in list(pane.a.procs[0].controllers_dict.values())[:4]:
        pane.mgr.add_binding(pane.lfo.id, z)
    cc._refresh()
    t = titles(cc)
    assert ("4 modulations", "modulation", True) in t
    cc.paneNodeTapped([x[0] for x in t].index("4 modulations"))
    assert pane.matrix == [1]


def test_a_tap_opens_the_modulators_page(pane):
    cc = pane.cc
    pane.mgr.add_binding(pane.lfo.id, pane.a.procs[0].controllers_dict["c1_0_0"])
    cc._refresh()
    j = [n["title"] for n in cc.chainPaneNodes].index("LFO 1 → c1_0_0")
    cc.paneNodeTapped(j)
    assert pane.shown == [(9, pane.m.procs[1])] and pane.cm.active is pane.m
    assert pane.ui.current_processor is pane.m.procs[1]
    assert cc.grid_pages.model.current_page.kind != mg.PAGE_LANES
    # a Lua Source's lane: its Lanes page
    pane.cm.set_active_chain_by_id(1)
    cc.build()
    pane.mgr.add_binding(pane.lane.id, pane.a.procs[0].controllers_dict["c1_0_1"])
    cc._refresh()
    j = [n["title"] for n in cc.chainPaneNodes].index("Lane 1 → c1_0_1")
    cc.paneNodeTapped(j)
    assert pane.shown[-1] == (2, pane.b.procs[0])
    assert cc.grid_pages.model.current_page.kind == mg.PAGE_LANES


def test_a_long_press_opens_the_bindings_detail(pane):
    cc = pane.cc
    z = pane.a.procs[0].controllers_dict["c1_0_0"]
    pane.mgr.add_binding(pane.lfo.id, z)
    cc._refresh()
    j = [n["title"] for n in cc.chainPaneNodes].index("LFO 1 → c1_0_0")
    cc.paneNodeLongPressed(j)
    assert cc.modulation.shown and cc.modulation.detail.zctrl is z
    # a node's tap still is the node's
    cc.modulation.close()
    opened = []
    pane.ui.openChainScreen = opened.append
    cc.paneNodeTapped(0)
    assert opened == ["chain_options"]




def test_the_detail_stays_when_its_chain_becomes_active_later(pane):
    """The matrix shows the target's chain, then its detail view; the chain's signal (queued by
    zynsigman) comes after: the detail stays. Another chain: it goes"""
    cc = pane.cc
    z = pane.a.procs[0].controllers_dict["c1_0_0"]
    cc._shown = True
    cc.show_modulation(z)
    cc._active_chain_changed()
    assert cc.modulation.shown
    pane.cm.set_active_chain_by_id(2)
    cc._active_chain_changed()
    assert not cc.modulation.shown


# ---------------------------------------------------------------------------
# QML offscreen
# ---------------------------------------------------------------------------

QML_ITEMS = """
Window { width: 300; height: 300; visible: true
  ChainPaneItem { objectName: "node"; width: 150; title: "JC303" }
  ChainPaneItem { objectName: "sub"; width: 150; title: "LFO 1 -> Cutoff"; sub: true; kind: "modulation" }
}"""

QML_SCRIPT = r"""
import json, os, sys, time
from PySide6.QtCore import QEventLoop, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
repo, items = sys.argv[1], sys.argv[2]
engine = QQmlEngine()
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://%s/zynqt/qml"\n' % repo + items).encode(), QUrl())
w = c.create()
if w is None:
    print(json.dumps({"error": c.errorString()}), flush=True)
    os._exit(0)
end = time.monotonic() + 0.2
while time.monotonic() < end:
    app.processEvents(QEventLoop.AllEvents, 5)
node, sub = w.findChild(QQuickItem, "node"), w.findChild(QQuickItem, "sub")
block = sub.childItems()[0]
print(json.dumps({"subSmaller": sub.property("implicitHeight") < node.property("implicitHeight"),
                  "subIndented": block.x() > 0, "colour": block.property("color").name()}), flush=True)
os._exit(0)
"""


def test_a_sub_item_is_smaller_indented_in_the_modulation_colour(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "item.py"
    script.write_text(QML_SCRIPT)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    p = subprocess.run([sys.executable, str(script), str(REPO), QML_ITEMS], capture_output=True, text=True,
                       timeout=90, env=env)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out == {"subSmaller": True, "subIndented": True, "colour": "#7a4f94"}, (out, p.stderr[-2000:])


def test_an_instrument_chains_local_modulators_after_its_flow(pane):
    """Local modulators (docs/modulation.md "Local modulators"): listed after the chain's nodes, in the
    modulation colour, with their target counts; separate from the processors' modulation sub items"""
    from tests.unit.zm_helpers import lfo_source
    cc, a = pane.cc, pane.a
    local = base.Proc("LFO 2", [("LFO", [base.ctrl("rate2")])], a, "ZM/LFO")
    local.type, local.id, local.chain_id, local.name = "Modulator", 50, 1, "LFO 2"
    a.procs.append(local)
    a.mod_slots = [[local]]
    pane.cm.processors[50] = local
    src = lfo_source(pane.mgr, "zm:50:out", owner=local)
    pane.mgr.add_binding(src.id, a.procs[0].controllers_dict["c1_0_0"])
    cc.build()
    cc._refresh()
    t = titles(cc)
    assert t[2:4] == [("Lead", "synth", False), ("LFO 2 → c1_0_0", "modulation", True)]
    assert t[-1] == ("LFO 2\n→ 1 target", "modulation", False)
    assert t.index(("LFO 2\n→ 1 target", "modulation", False)) > [x[0] for x in t].index("Mixer")
    # the keypad layout's side chain too (without the count)
    assert [n["title"] for n in cc.chainNodes][-1] == "LFO 2"
