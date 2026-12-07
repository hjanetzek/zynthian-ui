"""The daw bar's context area (LayoutDaw.qml, docs/qt-daw-actions.md): the actions of the screen
shown, for what the kit reaches with its knob pushes, F keys under ALT, bold presses and knob
turns, and touch doesn't reach otherwise.

A screen declares them with bar_actions() -> [dict], as it names its F keys with fkey_labels():

    id      unique within the screen
    label   the button's text (short: the bar's buttons are ~60-80 px wide)
    glyph   a ForkAwesome glyph instead of the label (optional)
    title   the text in the overflow list (default: label)
    tap     what a tap does: a CUIA as the wiring configuration writes it ("V5_ZYNPOT_SWITCH 2,S",
            "BACK B", "COPY 0"), preferably the one the kit's key sends, so the behaviour is the
            kit's; or a callable where no CUIA does it (undo, the select toggle)
    hold    what a long press does (optional; same forms)
    lit     True / False for a state shown on the button (a mode that is on); None: no state
    active  False: shown dimmed, does nothing (nothing to paste)

BarActions polls the screen shown (only in the daw layout; none under a sheet or a dialog, which
take the input) and gives QML the actions without the callables (items). LayoutDaw shows as many
as fit; the rest go into an overflow list (overflow(), the options list: a side sheet) together
with the bar's own buttons it had to leave out."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot


def normalize(action):
    """A screen's action dict with the defaults, None if it has no id or nothing to do"""
    if not isinstance(action, dict) or not action.get("id") or not action.get("tap"):
        return None
    a = dict(action)
    a["id"] = str(a["id"])
    a["label"] = str(a.get("label") or "")
    a["glyph"] = str(a.get("glyph") or "")
    a["title"] = str(a.get("title") or a["label"] or a["id"])
    a.setdefault("hold", None)
    a.setdefault("lit", None)
    a["active"] = bool(a.get("active", True))
    return a


def qml_item(a):
    """What QML gets of an action: no callables"""
    return {"id": a["id"], "label": a["label"], "glyph": a["glyph"], "title": a["title"],
            "lit": bool(a["lit"]), "toggle": a["lit"] is not None, "active": a["active"],
            "hold": a["hold"] is not None}


def list_title(a):
    """The overflow list's text: toggles with their state (as Admin's ☒ / ☐)"""
    if a.get("lit") is None:
        return a["title"]
    return ("☒ " if a["lit"] else "☐ ") + a["title"]


class BarActions(QObject):
    changed = Signal()

    def __init__(self, ui, parent=None, interval=150):
        super().__init__(parent)
        self.ui = ui
        self._actions = []      # the normalized dicts (with the callables)
        self._items = []        # for QML
        self._timer = QTimer(self, interval=interval)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def screen_actions(self):
        """The actions of the screen shown: only in the daw layout, not under a sheet (the screen
        below takes no input) or a dialog (help, confirm, keyboard, value editor, moving a chain:
        they take the keys, as Tk's screens of their own)"""
        ui = self.ui
        if getattr(ui, "_layout_mode", "keypad") != "daw":
            return []
        try:
            if ui.sheet_base() or ui._overlay_shown():
                return []
            screen = ui._screen_obj()
        except Exception:
            return []
        func = getattr(screen, "bar_actions", None)
        if not callable(func):
            return []
        try:
            actions = func() or []
        except Exception as e:
            logging.exception(f"bar actions of {getattr(ui, 'current_screen', '?')}: {e}")
            return []
        return [a for a in (normalize(x) for x in actions) if a is not None]

    @Slot()
    def refresh(self):
        actions = self.screen_actions()
        items = [qml_item(a) for a in actions]
        self._actions = actions
        if items != self._items:
            self._items = items
            self.changed.emit()

    @Property("QVariantList", notify=changed)
    def items(self):
        return self._items

    def find(self, action_id):
        return next((a for a in self._actions if a["id"] == action_id), None)

    def run(self, a, held=False):
        """A tap (or long press) of action a: its CUIA or its callable"""
        if not a or not a["active"]:
            return
        what = a["hold"] if held and a["hold"] is not None else a["tap"]
        if callable(what):
            try:
                what()
            except Exception as e:
                logging.exception(f"bar action {a['id']} failed: {e}")
        elif what:
            self.ui.run_cuia_text(str(what))
        self.refresh()

    @Slot(str, bool)
    def trigger(self, action_id, held=False):
        """A context button: the action of the screen shown"""
        self.refresh()
        a = self.find(action_id)
        if a is None:
            logging.warning(f"no bar action '{action_id}' on {getattr(self.ui, 'current_screen', '?')}")
            return
        self.run(a, held)

    @Slot("QVariantList")
    def overflow(self, entries):
        """The context area's MORE button: what didn't fit, as an options list (a side sheet in
        the daw layout). entries: [{"id", "bar": False}] for the screen's actions,
        [{"id", "bar": True, "title"}] for the bar's own buttons it left out (zyn.barPress). The
        list closes before an entry runs (Options), so the screen gets it as from the bar"""
        self.refresh()
        options = []
        for e in entries or []:
            e = dict(e)
            if e.get("bar"):
                bid = str(e.get("id"))
                options.append((str(e.get("title") or bid), lambda b=bid: self.ui.barPress(b, False), None, None))
                continue
            a = self.find(str(e.get("id")))
            if a is None or not a["active"]:
                continue
            options.append((list_title(a), lambda a=a: self.run(a), None, None))
        if options:
            self.ui.show_options("More", options)
