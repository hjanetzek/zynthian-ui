"""Chain manager (zynthian_gui_chain_manager): all chains as columns of nodes (chain options, MIDI
input, processors, outputs), from the graph shared with the Tk UI (zyngui.zynthian_chain_graph).
Tap opens the node (chain options, routing, processor options), long press moves the chain or
processor; arrows move the selection, SEL opens, bold SEL moves.

Layers (docs/modulation.md "The modulation layer"): "chains" (the nodes as above) or "modulation":
the modulation graph's edges over the nodes (zyngui.zynthian_mod_layer: bundles per source
processor -> target processor, curves, stubs for ends out of view), rebuilt when the manager's
generation moves, the chains change or the view scrolls; their opacity pulses with the sources'
values (polled at 20 Hz while shown). A tap on an edge opens the matrix filtered to its pair; a
tap on a node is as in the chains layer. Knob 1 (or the toggle) switches the layer."""

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

from zyngui.zynthian_chain_graph import build_chain_graph, node_kind
from zyngui import zynthian_mod_graph as mg
from zyngui import zynthian_mod_layer as ml

LAYER_CHAINS = "chains"
LAYER_MODULATION = "modulation"
LAYERS = (LAYER_CHAINS, LAYER_MODULATION)
POLL_MS = 50        # the edges' pulse: 20 Hz
PULSE_STEP = 0.04   # pulse values rounded to this (fewer updates)


class ChainManager(QObject):
    name = "chain_manager"

    graphChanged = Signal()
    selectionChanged = Signal()
    layerChanged = Signal()
    edgesChanged = Signal()         # the modulation layer's edges (structure, geometry)
    edgeValuesChanged = Signal()    # their live values (the pulse)

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.chain_manager = ui.chain_manager
        self.nodes = []
        self._graph = []
        self._pinned = 0
        self.selected = [0, 0, 0]
        self._last_proc = None      # the current processor when last hidden
        self._shown = False
        # The modulation layer
        self._layer = LAYER_CHAINS
        self.manager = getattr(getattr(ui, "state_manager", None), "modulation", None)
        self.mod_graph = mg.ModGraph()
        self.bundles = []
        self.geoms = []             # zynthian_mod_layer.layout()'s, for QML as edges
        self._edge_values = []
        self._involved = {}
        self._generation = None
        self._metrics = ml.Metrics()
        self._viewport = None
        self._tracker = None
        self._timer = QTimer(self, interval=POLL_MS)
        self._timer.timeout.connect(self.poll)
        ui.bridge.chainsChanged.connect(self._rebuild_if_shown)
        ui.bridge.snapshotLoaded.connect(self._rebuild_if_shown)
        ui.bridge.activeChainChanged.connect(self._active_chain)

    # Shown / hidden (ZynUI)

    def build(self):
        self._shown = True
        self._build()
        self._update_timer()
        # Back from a node's screen: keep that node selected if it is still in the active chain
        # (Tk's build_view: also when the current processor changed since it was last shown)
        node = self._node(self.selected)
        active = self.chain_manager.active_chain
        if node is None or active is None or node["chain_id"] != active.chain_id \
                or getattr(self.ui, "current_processor", None) is not self._last_proc:
            self._select_active()
        else:
            self.selectionChanged.emit()

    def hide(self):
        self._shown = False
        self._last_proc = getattr(self.ui, "current_processor", None)
        self._update_timer()

    def _rebuild_if_shown(self):
        if self._shown:
            self._build()
            self._select_active()

    def _build(self):
        self.nodes, _ = build_chain_graph(self.chain_manager)
        active = self.chain_manager.active_chain
        self._pinned = self.chain_manager.get_pinned_pos()
        graph = []
        for chain_idx, column in enumerate(self.nodes):
            rows = []
            for row_idx, row in enumerate(column):
                below = len(column[row_idx + 1]) if row_idx + 1 < len(column) else 0
                # (a synth's audio input, beside its MIDI input: a line into the synth below)
                rows.append([{"title": n["title"], "kind": node_kind(n),
                              "bypassed": bool(not isinstance(n["proc"], str) and n["proc"].is_bypassed()),
                              "isDst": n["is_dst"],
                              "mergeDown": n["proc"] == "audio_in" and 0 < below <= col}
                             for col, n in enumerate(row)])
            chain_id = column[0][0]["chain_id"]
            chain = self.chain_manager.chains.get(chain_id)
            graph.append({"chainId": chain_id, "rows": rows, "pinned": chain_idx >= self._pinned,
                          "active": bool(active and active.chain_id == chain_id),
                          # a modulation chain's column: in its own colour
                          "modulation": bool(chain is not None and chain.is_modulation())})
        self._graph = graph
        self.graphChanged.emit()
        if self._layer == LAYER_MODULATION:
            self._rebuild_layer()

    def _active_chain(self):
        if not self._shown:
            return
        # Another chain became active (mixer, CUIA): its column highlighted, its header selected
        active = self.chain_manager.active_chain
        for col in self._graph:
            col["active"] = bool(active and active.chain_id == col["chainId"])
        self.graphChanged.emit()
        node = self._node(self.selected)
        if active and (node is None or node["chain_id"] != active.chain_id):
            self._select_active()

    def _select_active(self):
        """Select the active chain's current processor, or its chain options node"""
        chain = self.chain_manager.active_chain
        if chain is None or not self.nodes:
            return
        proc = getattr(self.ui, "current_processor", None)
        # The current processor, else (the audio player, ...: not in the graph) the chain's own
        # current processor, as Tk's select_node
        for p in (proc, chain.current_processor):
            for c, column in enumerate(self.nodes):
                for r, row in enumerate(column):
                    for i, n in enumerate(row):
                        if p is not None and n["proc"] is p and n["chain_id"] == chain.chain_id:
                            self._set_selected([c, r, i])
                            return
        idx = self.chain_manager.get_chain_index(chain.chain_id)
        if idx is not None and 0 <= idx < len(self.nodes):
            self._set_selected([idx, 0, 0])

    # The modulation layer

    def _update_timer(self):
        if self._shown and self._layer == LAYER_MODULATION and self.manager is not None:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _rebuild_layer(self):
        """The bundles from the manager's current state, then their geometry"""
        self.mod_graph = mg.build_mod_graph(self.manager, self.chain_manager) if self.manager is not None \
            else mg.ModGraph()
        self._generation = self.mod_graph.generation
        self.bundles = ml.bundle_edges(self.mod_graph)
        self._involved = {f"{c},{r},{i}": True for c, r, i in ml.involved_nodes(self.bundles, self.nodes)}
        self._relayout()
        self._update_values(force=True)

    def _relayout(self):
        geoms = ml.layout(self.bundles, self.nodes, self._metrics, self._viewport)
        if geoms != self.geoms:
            self.geoms = geoms
            self.edgesChanged.emit()
            self._update_values(force=True)

    def poll(self):
        """At 20 Hz while the modulation layer is shown: the bundles again when the manager's
        generation moved, else only the sources' values (the pulse; no relayout)"""
        if self.manager is None or self._layer != LAYER_MODULATION:
            return
        if getattr(self.manager, "generation", None) != self._generation:
            self._rebuild_layer()
            return
        self._update_values()

    def _update_values(self, force=False):
        values = []
        if self.geoms and self.manager is not None:
            if self._tracker is None:
                from zyngui import zynthian_modulation_ui as mui
                self._tracker = mui.SourceTracker(self.manager)
            self._tracker.sample()
            for g in self.geoms:
                b = self.bundles[g["index"]]
                v = self._tracker.latest(b.pulse_source) if b.pulse_source is not None else None
                values.append(round(ml.pulse(v, b.bipolar) / PULSE_STEP) * PULSE_STEP if v is not None else -1.0)
        if force or values != self._edge_values:
            self._edge_values = values
            self.edgeValuesChanged.emit()

    @Property(str, notify=layerChanged)
    def layer(self):
        return self._layer

    @Slot(str)
    def setLayer(self, layer):
        if layer not in LAYERS or layer == self._layer:
            return
        self._layer = layer
        if layer == LAYER_MODULATION:
            self._rebuild_layer()
        else:
            self.geoms, self.bundles, self._involved = [], [], {}
            self.edgesChanged.emit()
        self._update_timer()
        self.layerChanged.emit()

    @Slot()
    def toggleLayer(self):
        self.setLayer(LAYERS[(LAYERS.index(self._layer) + 1) % len(LAYERS)])

    @Slot(float, float, float, float, float, float, float)
    def setLayerMetrics(self, block_w, block_h, h_spacing, v_spacing, node_x, node_y, label_h):
        """The grid as QML draws it (ChainManagerMetrics), label_h a stub label's height"""
        metrics = ml.Metrics(block_w, block_h, h_spacing, v_spacing, node_x, node_y, label_h=label_h)
        if metrics.as_tuple() != self._metrics.as_tuple():
            self._metrics = metrics
            if self._layer == LAYER_MODULATION:
                self._relayout()

    @Slot(float, float, float, float)
    def setViewport(self, x, y, w, h):
        """The flickable's visible part (content coordinates): ends out of it become stubs"""
        vp = (x, y, w, h) if w > 0 and h > 0 else None     # (not laid out yet: all in view)
        if vp != self._viewport:
            self._viewport = vp
            if self._layer == LAYER_MODULATION:
                self._relayout()

    @Property("QVariantList", notify=edgesChanged)
    def modEdges(self):
        """The edges for QML: zynthian_mod_layer.layout()'s dicts (points as [x, y])"""
        out = []
        for g in self.geoms:
            d = dict(g)
            for k in ("p0", "c1", "c2", "p3", "badge"):
                d[k] = list(g[k])
            d["arrow"] = [list(p) for p in g["arrow"]]
            d["src"] = g["src"] if g["src"] is not None else []
            d["dst"] = g["dst"] if g["dst"] is not None else []
            if d["stub"] is None:
                d["stub"] = {}
            out.append(d)
        return out

    @Property("QVariantList", notify=edgeValuesChanged)
    def modEdgeValues(self):
        """Per edge its source's value 0..1 (the pulse), -1: none (not active)"""
        return self._edge_values

    @Property("QVariantMap", notify=edgesChanged)
    def modNodes(self):
        """"c,r,i" of the nodes that are an end of an edge (the layer dims the others)"""
        return self._involved

    @Property(str, notify=edgesChanged)
    def modEmptyText(self):
        if self._layer != LAYER_MODULATION or self.bundles:
            return ""
        return "No modulation: long press a control and pick a source, or open Modulation in the main menu."

    def edges_of_selection(self):
        return ml.edges_of_node(self.geoms, self.selected)

    @Slot(int)
    def tapEdge(self, k):
        """An edge: the matrix filtered to its source processor -> target processor"""
        if not 0 <= k < len(self.geoms):
            return
        b = self.bundles[self.geoms[k]["index"]]
        open_matrix = getattr(self.ui, "show_modulation_matrix", None)
        if open_matrix is not None:
            open_matrix(b.target_chain_id, mg.BY_TARGET, pair=b.key)

    @Slot(float, float, result=bool)
    def tapAt(self, x, y):
        """The modulation layer's tap (content coordinates): a node that is an edge's end as
        tapNode, else the nearest edge within reach (also over a dimmed node: edges cross other
        chains' nodes), else any node; True if it hit something"""
        pos = ml.node_at(self.nodes, self._metrics, x, y)
        if pos is not None and ",".join(str(v) for v in pos) in self._involved:
            self.tapNode(*pos)
            return True
        k = ml.edge_at(self.geoms, x, y, tolerance=max(10.0, self._metrics.block_h * 0.22))
        if k >= 0:
            self.tapEdge(k)
            return True
        if pos is not None:
            self.tapNode(*pos)
            return True
        return False

    @Slot(float, float, result=bool)
    def longPressAt(self, x, y):
        pos = ml.node_at(self.nodes, self._metrics, x, y)
        if pos is not None:
            self.longPressNode(*pos)
            return True
        return False

    # For QML

    @Property("QVariantList", notify=graphChanged)
    def graph(self):
        return self._graph

    @Property("QVariantList", notify=selectionChanged)
    def selection(self):
        return list(self.selected)

    # Selection

    def _node(self, pos):
        try:
            c, r, i = pos
            return self.nodes[c][r][i]
        except (IndexError, TypeError, ValueError):
            return None

    def _set_selected(self, pos):
        if self._node(pos) is None:
            return
        self.selected = list(pos)
        self.selectionChanged.emit()

    def select_node(self, pos):
        """Select a node: its chain becomes active, a processor the current processor"""
        node = self._node(pos)
        if node is None:
            return
        self._set_selected(pos)
        if self.chain_manager.active_chain is None or self.chain_manager.active_chain.chain_id != node["chain_id"]:
            self.chain_manager.set_active_chain_by_id(node["chain_id"])
        if not isinstance(node["proc"], str):
            self.ui.set_current_processor(node["proc"])

    @Slot(int, int, int)
    def tapNode(self, c, r, i):
        self.select_node([c, r, i])
        self.activate("S")

    @Slot(int, int, int)
    def longPressNode(self, c, r, i):
        self.select_node([c, r, i])
        self.activate("B")

    def activate(self, t):
        node = self._node(self.selected)
        if node is None:
            return
        proc = node["proc"]
        if t == "B":
            if proc == "chain_options":
                if node["chain_id"] != 0:
                    self.ui.start_move_chain(stay=True)
                else:
                    self.ui.show_screen("chain_options")
            elif not isinstance(proc, str):
                if self.chain_manager.can_move_processor(proc):
                    self.ui.start_move_processor(proc, stay=True)
                else:
                    self.ui.show_info("This processor can't be moved.")
            return
        match proc:
            case "chain_options":
                self.ui.show_screen("chain_options")
            case "midi_input":
                self.ui.show_screen("midi_in")
            case "midi_output":
                self.ui.show_screen("midi_out")
            case "audio_out" | "audio_in":
                self.ui.show_screen(proc)
            case str():
                pass
            case _:
                self.ui.show_screen("processor_options")

    def move_selection(self, what):
        if not self.nodes:
            return
        c, r, i = self.selected
        if what in ("up", "down"):
            r += -1 if what == "up" else 1
            if not 0 <= r < len(self.nodes[c]):
                return
            i = min(i, len(self.nodes[c][r]) - 1)
        else:
            step = -1 if what == "left" else 1
            if 0 <= i + step < len(self.nodes[c][r]):
                i += step   # parallel processors first
            else:
                c += step
                if not 0 <= c < len(self.nodes):
                    return
                r = min(r, len(self.nodes[c]) - 1)
                i = 0 if step > 0 else len(self.nodes[c][r]) - 1
        self.select_node([c, r, i])

    def navigate(self, what):
        if what in ("up", "down", "left", "right"):
            self.move_selection(what)
        elif what == "select":
            self.activate("S")
        elif what == "select_bold":
            self.activate("B")

    def back(self):
        return False

    # Knobs and switches (zynthian_gui_chain_manager)

    def _select_offset(self, d):
        """Knob 2: through the nodes of the chain (parallel ones, then the next row)"""
        if not self.nodes:
            return
        c, r, i = self.selected
        i += d
        if i >= len(self.nodes[c][r]):
            r += 1
            if r >= len(self.nodes[c]):
                return
            i = 0
        elif i < 0:
            r -= 1
            if r < 0:
                return
            i = len(self.nodes[c][r]) - 1
        self.select_node([c, r, i])

    def zynpot(self, i, d):
        if self.ui.movingChain or self.ui.movingProcessor:
            return False    # ZynUI's move modes take the select knob
        if i == 1 and d:
            self.setLayer(LAYER_MODULATION if d > 0 else LAYER_CHAINS)
            return True
        if i == 2:
            self._select_offset(1 if d > 0 else -1)
            return True
        if i == 3:
            self.move_selection("right" if d > 0 else "left")
            return True
        return False

    def switch(self, i, t):
        """Switch 1 bold the main menu, 2 short add a chain"""
        if i == 1 and t == "B":
            self.ui.show_screen("main_menu")
            return True
        if i == 2 and t == "S":
            self.ui.cuia_add_chain()
            return True
        return False

    def cuia_v5_zynpot_switch(self, params):
        """Knob 2 bold: the active chain's options; else as the switches"""
        try:
            i, t = int(params[0]), str(params[1]).upper()
        except (TypeError, ValueError, IndexError):
            return False
        if i == 2 and t == "B":
            self.ui.show_screen("chain_options")
            return True
        return self.switch(i, t)

    # After a move (ZynUI's move modes rebuild through this)

    def moved(self):
        self._build()
        self._select_active()
