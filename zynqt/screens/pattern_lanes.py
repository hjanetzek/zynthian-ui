"""The pattern editor's note lanes (clip lanes, design: zynthian-stuff research/2026-12-20-per-note-modulation-
and-clip-lanes-design.md §3.5): per-note automation curves, drawn in the lane area under the grid
(PatternNoteLanes.qml) while the editor's Lanes mode is on.

The lane area shows the target notes' curves of the active lane (tabs 1..4), aligned at the focused note's
start (the cursor's note, else the first selected): the focused one bright with its breakpoints, the other
selected notes' dim. The targets: the selected notes, else the cursor's note. Every edit (a freehand stroke,
a breakpoint added, moved or removed, a shape preset) makes one new curve set from the focused note's and
points every target at it: a group edit gives all selected notes the same curves (libzynseq shares the set).

Encoders: knob 0 the lane, 1 the selected breakpoint's time (quarter steps), 2 its value, 3 the breakpoint
(past the ends: the previous / next note); SELECT adds a breakpoint after the selected one, bold SELECT
changes its segment's shape (step, linear, curve)."""

from PySide6.QtCore import QObject, Property, Signal, Slot

from zynlibs.zynseq import notelanes
from zynlibs.zynseq import zynseq

SHAPE_NAMES = ("Step", "Linear", "Curve")
VALUE_MAX = notelanes.NOTE_LANE_VALUE_MAX


class PatternLanes(QObject):
    changed = Signal()

    def __init__(self, editor):
        super().__init__(editor)
        self.ed = editor
        self.lane = 0           # the active lane (tab)
        self.point = -1         # the selected breakpoint of the focused note's lane, -1: none
        self._defs = None       # the pattern's lane definitions (cache)
        self._sets = {}         # set id: dict (cache; sets are immutable)
        self._pattern = None    # the pattern loaded last (shown again: the breakpoint kept)
        for sig in (editor.cursorChanged, editor.blockChanged, editor.eventsChanged, editor.patternChanged):
            sig.connect(self._refresh)
        editor.patternChanged.connect(self._pattern_loaded)

    def _pattern_loaded(self):
        self._defs = None
        if self.ed.pattern != self._pattern:
            self.point = -1
        self._pattern = self.ed.pattern

    def _refresh(self):
        # Ids are reused once their sets are freed: the cache lives for one change
        self._sets = {}
        self.changed.emit()

    @property
    def libseq(self):
        return self.ed.libseq

    # The notes

    def _event(self, key):
        for e in self.ed._events:
            if e.get_key() == key:
                return e
        return None

    def _cursor_key(self):
        """The key of the note under the editor's cursor, None without one"""
        ed = self.ed
        note = ed._note(ed.cursor[1])
        if note is None:
            return None
        start = ed.libseq.getNoteStart(ed.cursor[0], note)
        return note * zynseq.MAX_STEPS_PATTERN + start if start >= 0 else None

    def targets(self):
        """The keys the edits apply to: the selected notes, else the cursor's note"""
        if self.ed.selected_events:
            return set(self.ed.selected_events)
        k = self._cursor_key()
        return {k} if k is not None else set()

    def focus(self):
        """The focused note's event: the cursor's if it is a target, else the first target"""
        targets = self.targets()
        if not targets:
            return None
        k = self._cursor_key()
        if k not in targets:
            k = min(targets, key=lambda k: (k % zynseq.MAX_STEPS_PATTERN, k))
        return self._event(k)

    def _set(self, id):
        if not id:
            return None
        if id not in self._sets:
            self._sets[id] = notelanes.get_set(self.libseq, id)
        return self._sets[id]

    def _focus_lane(self):
        e = self.focus()
        if e is None:
            return None, None
        return e, notelanes.copy_set(self._set(e.lanes))["lanes"][self.lane]

    # Lane definitions

    def defs(self):
        if self._defs is None:
            try:
                self._defs = notelanes.get_defs(self.libseq, self.ed.pattern)
            except Exception:
                self._defs = {}
            lanes = self._defs.get("lanes") or []
            while len(lanes) < notelanes.NOTE_LANES:
                lanes.append({"name": f"Lane {len(lanes) + 1}", "bipolar": False, "rest": 0})
            self._defs["lanes"] = lanes
            self._defs.setdefault("polyPressure", True)
        return self._defs

    def _set_defs(self, defs):
        notelanes.set_defs(self.libseq, self.ed.pattern, defs)
        self._defs = None
        self.changed.emit()

    # For QML

    @Property(bool, notify=changed)
    def active(self):
        return self.ed.lanes_mode

    @Property(int, notify=changed)
    def laneIndex(self):
        return self.lane

    @Property("QVariantList", notify=changed)
    def laneNames(self):
        return [d.get("name", "") for d in self.defs()["lanes"]] if self.ed._shown else ["", "", "", ""]

    @Property(str, notify=changed)
    def laneTitle(self):
        names = self.laneNames
        name = names[self.lane] if self.lane < len(names) else ""
        extra = ""
        if self.lane == 0 and self.ed._shown and self.defs().get("polyPressure", True):
            extra = " → poly pressure"
        e, lane = self._focus_lane()
        if lane and lane["stretch"]:
            extra += " (stretched)"
        return f"{self.lane + 1} {name}{extra}"

    @Property(int, notify=changed)
    def targetCount(self):
        return len(self.targets()) if self.ed._shown else 0

    @Property(float, notify=changed)
    def anchor(self):
        """The focused note's start in steps (its offset included): where the curves start"""
        e = self.focus() if self.ed._shown else None
        return e.position + e.offset if e is not None else -1.0

    @Property(float, notify=changed)
    def focusDuration(self):
        e = self.focus() if self.ed._shown else None
        return e.duration if e is not None else 0.0

    @Property("QVariantList", notify=changed)
    def curves(self):
        """The active lane of the target notes: [{focus, duration, points: [[steps from the anchor, value
        0..1], ...]}], the focused note's last (drawn on top)"""
        if not self.ed._shown:
            return []
        f = self.focus()
        out = []
        for k in sorted(self.targets()):
            e = self._event(k)
            if e is None or (f is not None and k == f.get_key()):
                continue
            s = self._set(e.lanes)
            if s:
                pts = notelanes.sample(s["lanes"][self.lane], e.duration)
                if pts:
                    out.append({"focus": False, "duration": e.duration, "points": pts})
        if f is not None:
            s = self._set(f.lanes)
            pts = notelanes.sample(s["lanes"][self.lane], f.duration) if s else []
            out.append({"focus": True, "duration": f.duration, "points": pts})
        return out

    @Property("QVariantList", notify=changed)
    def otherLanes(self):
        """The focused note's other lanes (faint outlines): [[[steps, value], ...], ...]"""
        f = self.focus() if self.ed._shown else None
        s = self._set(f.lanes) if f is not None else None
        if not s:
            return []
        return [p for i, lane in enumerate(s["lanes"]) if i != self.lane
                for p in [notelanes.sample(lane, f.duration, per_step=8)] if p]

    @Property("QVariantList", notify=changed)
    def breakpoints(self):
        """The focused note's breakpoints on the active lane: [[steps from the anchor, value 0..1, shape], ...]"""
        e, lane = self._focus_lane() if self.ed._shown else (None, None)
        if not lane:
            return []
        k = e.duration if lane["stretch"] else 1.0
        return [[p[0] * k, p[1] / VALUE_MAX, p[2] if len(p) > 2 else 1] for p in lane["points"]]

    @Property(int, notify=changed)
    def pointIndex(self):
        return self.point

    @Property(str, notify=changed)
    def pointText(self):
        bp = self.breakpoints
        if not 0 <= self.point < len(bp):
            return ""
        pos, val, shape = bp[self.point]
        return f"{pos:+.2f} st  {round(100 * val)} %  {SHAPE_NAMES[shape] if 0 <= shape < 3 else ''}"

    # Editing: one new set from the focused note's, for every target

    def _apply(self, lane_points=None, stretch=None, lanes=None, snapshot=True):
        """Give the targets the focused note's set with the active lane's points (in the lane's own units)
        and stretch flag replaced (or the whole set: lanes). Returns True on success"""
        e = self.focus()
        targets = self.targets()
        if e is None or not targets:
            self.ed.ui.show_info("No note selected")
            return False
        if lanes is None:
            lanes = notelanes.copy_set(self._set(e.lanes))
            lane = lanes["lanes"][self.lane]
            if lane_points is not None:
                lane["points"] = [list(p) for p in lane_points]
            if stretch is not None:
                lane["stretch"] = bool(stretch)
        if snapshot:
            self.ed._flush_pending()
        id = notelanes.add_set(self.libseq, lanes)
        if id is None:
            self.ed.ui.show_info("Note lanes: the store is full")
            return False
        notelanes.apply_set(self.libseq, targets, id)
        if snapshot:
            self.ed._snapshot()
        else:
            self.ed._pending = True
        self.ed._reload_events()
        return True

    def _to_lane_units(self, lane, pos, duration):
        """A position in steps from the note start in the lane's units (stretch: a fraction of the duration)"""
        return pos / duration if lane["stretch"] and duration > 0 else pos

    @Slot("QVariantList")
    def draw(self, samples):
        """A freehand stroke over the lane: [[steps from the anchor, value 0..1], ...] in drawing order.
        Simplified into breakpoints; they replace the focused note's between the stroke's ends."""
        e, lane = self._focus_lane()
        if e is None:
            self.ed.ui.show_info("No note selected")
            return
        pts = sorted((float(p[0]), float(p[1])) for p in samples)
        # keep one value per position (the stroke may go back): the last drawn
        if not pts:
            return
        stroke = notelanes.simplify(pts)
        if lane["stretch"]:
            stroke = [(self._to_lane_units(lane, p, e.duration), v) for p, v in stroke]
        points = notelanes.merge_stroke(lane["points"], stroke)
        if self._apply(points):
            self.point = -1
            self.changed.emit()

    @Slot(float, float)
    def addPoint(self, pos, value):
        """A breakpoint at pos (steps from the anchor), value 0..1 (a tap on the lane)"""
        e, lane = self._focus_lane()
        if e is None:
            self.ed.ui.show_info("No note selected")
            return
        p = round(self._to_lane_units(lane, max(0.0, pos), e.duration), 4)
        points = [q for q in lane["points"] if abs(q[0] - p) > 1e-3]
        points.append([p, int(round(min(1, max(0, value)) * VALUE_MAX)), notelanes.NOTE_LANE_SHAPE_LINEAR, 0])
        points.sort(key=lambda q: q[0])
        if len(points) > notelanes.NOTE_LANE_MAX_POINTS:
            self.ed.ui.show_info(f"At most {notelanes.NOTE_LANE_MAX_POINTS} breakpoints")
            return
        if self._apply(points):
            self.point = next(i for i, q in enumerate(points) if q[0] == p)
            self.changed.emit()

    @Slot(int)
    def selectPoint(self, index):
        self.point = index if 0 <= index < len(self.breakpoints) else -1
        self.changed.emit()

    @Slot(int, float, float)
    def movePoint(self, index, pos, value):
        """Drag a breakpoint (live: one undo step at pointDone): pos in steps from the anchor (kept between its
        neighbours), value 0..1"""
        e, lane = self._focus_lane()
        if e is None or not 0 <= index < len(lane["points"]):
            return
        pts = lane["points"]
        p = self._to_lane_units(lane, max(0.0, pos), e.duration)
        lo = pts[index - 1][0] + 1e-3 if index > 0 else 0.0
        hi = pts[index + 1][0] - 1e-3 if index + 1 < len(pts) else float("inf")
        pts[index][0] = round(max(lo, min(hi, p)), 4)
        pts[index][1] = int(round(min(1, max(0, value)) * VALUE_MAX))
        self.point = index
        self._apply(pts, snapshot=False)

    @Slot()
    def pointDone(self):
        self.ed._flush_pending()

    @Slot(int)
    def removePoint(self, index):
        e, lane = self._focus_lane()
        if e is None or not 0 <= index < len(lane["points"]):
            return
        pts = lane["points"]
        del pts[index]
        if self._apply(pts):
            self.point = min(index, len(pts) - 1)
            self.changed.emit()

    @Slot(int)
    def setLane(self, lane):
        if 0 <= lane < notelanes.NOTE_LANES and lane != self.lane:
            self.lane = lane
            self.point = -1
            self.changed.emit()

    def preset(self, name):
        e = self.focus()
        if e is None:
            self.ed.ui.show_info("No note selected")
            return
        pts = notelanes.preset_points(name, e.duration)
        if self._apply(pts, stretch=False):
            self.point = -1
            self.changed.emit()

    def clear_lane(self):
        if self._apply([]):
            self.point = -1
            self.changed.emit()

    def clear_all(self):
        if self._apply(lanes=notelanes.empty_note_lanes()):
            self.point = -1
            self.changed.emit()

    def toggle_stretch(self):
        """Stretch to the note length on / off: the positions converted so the focused note's curve stays"""
        e, lane = self._focus_lane()
        if e is None:
            return
        d = e.duration or 1.0
        on = not lane["stretch"]
        pts = [[round(p[0] / d if on else p[0] * d, 4)] + list(p[1:]) for p in lane["points"]]
        self._apply(pts, stretch=on)

    # Encoders and keys (the editor's zynpot / navigate / switch_select in Lanes mode)

    def zynpot(self, knob, d):
        """knob: the controller slot (0 lane, 1 time, 2 value, 3 breakpoint)"""
        if knob == 0:
            self.setLane(max(0, min(notelanes.NOTE_LANES - 1, self.lane + (1 if d > 0 else -1))))
        elif knob == 3:
            self._step_point(1 if d > 0 else -1)
        elif knob in (1, 2):
            bp = self.breakpoints
            if not 0 <= self.point < len(bp):
                return
            pos, val, _ = bp[self.point]
            if knob == 1:
                pos += 0.25 * d
            else:
                val += d / 128
            self.movePoint(self.point, pos, val)

    def _step_point(self, d):
        """The previous / next breakpoint; past the ends the previous / next note (the cursor)"""
        n = len(self.breakpoints)
        p = self.point + d
        if 0 <= p < n:
            self.selectPoint(p)
            return
        ed = self.ed
        e = self.focus()
        evs = sorted(ed._events, key=lambda e: (e.position + e.offset, e.val1_start))
        if e is None or not evs:
            return
        keys = [x.get_key() for x in evs]
        i = keys.index(e.get_key()) if e.get_key() in keys else 0
        i += d
        if not 0 <= i < len(evs):
            return
        nxt = evs[i]
        row = ed._row_of_note(nxt.val1_start)
        if row is None:
            return
        ed.selected_events = set()
        ed.blockChanged.emit()
        ed.setCursor(nxt.position, row)
        n = len(self.breakpoints)
        self.point = (0 if d > 0 else n - 1) if n else -1
        self.changed.emit()

    def select(self, bold=False):
        """SELECT: a breakpoint after the selected one (one step later, at the curve's value there); bold:
        the selected breakpoint's segment shape cycles step -> linear -> curve"""
        e, lane = self._focus_lane()
        if e is None:
            return
        bp = self.breakpoints
        if bold:
            if 0 <= self.point < len(bp):
                pts = lane["points"]
                p = pts[self.point]
                shape = ((p[2] if len(p) > 2 else 1) + 1) % 3
                pts[self.point] = [p[0], p[1], shape, 40 if shape == notelanes.NOTE_LANE_SHAPE_CURVE else 0]
                self._apply(pts)
            return
        pos = bp[self.point][0] + 1.0 if 0 <= self.point < len(bp) else 0.0
        val = notelanes.note_lane_value(lane, pos, e.duration)
        self.addPoint(pos, 0.5 if val is None else val)

    # Menu: shapes and lane settings

    def menu(self, selected=0):
        ed = self.ed
        defs = self.defs()
        d = defs["lanes"][self.lane]
        e, lane = self._focus_lane()
        n = len(self.targets())
        opts = [(f"> SHAPE ({n} note{'s' if n != 1 else ''})", None, None, None)]

        def run(action, index):
            def go():
                action()
                self.menu(index)
            return go

        for key, label in notelanes.PRESETS:
            opts.append((label, run(lambda key=key: self.preset(key), len(opts)), None, None))
        stretched = bool(lane and lane["stretch"])
        opts.append((("\u2612" if stretched else "\u2610") + " Stretch to note length",
                     run(self.toggle_stretch, len(opts)), None, None))
        opts.append((f"Clear lane {self.lane + 1}", run(self.clear_lane, len(opts)), None, None))
        opts.append(("Clear all lanes", run(self.clear_all, len(opts)), None, None))
        opts.append((f"> LANE {self.lane + 1}", None, None, None))

        def rename():
            def named(name):
                defs["lanes"][self.lane]["name"] = name[:16]
                self._set_defs(defs)
            ed.ui.show_keyboard(named, d.get("name", ""), f"Lane {self.lane + 1} name")

        def toggle(key):
            def go():
                d[key] = not d.get(key)
                self._set_defs(defs)
            return go

        def toggle_poly():
            defs["polyPressure"] = not defs.get("polyPressure", True)
            self._set_defs(defs)

        opts.append((f"Name ({d.get('name', '')})", rename, None, None))
        opts.append((("\u2612" if d.get("bipolar") else "\u2610") + " Bipolar (-1..1)",
                     run(toggle("bipolar"), len(opts)), None, None))
        opts.append((("\u2612" if defs.get("polyPressure", True) else "\u2610") + " Send lane 1 as poly pressure",
                     run(toggle_poly, len(opts)), None, None))
        ed.ui.show_options("Note lanes", opts, selected)
