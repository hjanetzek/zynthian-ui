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
    press   a callable press(down) for the button going down (True) and up (False), for actions
            that act while the button is held (the launcher's COPY / PASTE: hold it and tap pads);
            such an action needs no tap
    lit     True / False for a state shown on the button (a mode that is on); None: no state
    active  False: shown dimmed, does nothing (nothing to paste)

A screen may also declare view buttons (view_button() -> dict, a list of them, or None): buttons
at the left of the top bar, in front of the title, that switch what the screen shows (chain
control: its chain pane shown / hidden, the processor's widget or its controllers). The same keys
as an action (id, label, glyph, title, tap, lit, active; no hold or press); the glyph or label
shows what a tap switches to, lit a part that is shown. None: no button, the title starts at the
left. Like the actions, only in the daw layout and not under a sheet or a
dialog (the keypad layout keeps the screens' own switches: the kits' keys, Tk's look).

A screen may also give a hint for the frame (bar_hint() -> str: what a tap does now, e.g. "Tap
the pad to copy"); the daw layout shows it as the top bar's title.

BarActions polls the screen shown (only in the daw layout; none under a sheet or a dialog, which
take the input) and gives QML the actions without the callables (items). LayoutDaw shows as many
as fit; the rest go into an overflow list (overflow(), the options list: a side sheet) together
with the bar's own buttons it had to leave out."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot


def normalize(action):
    """A screen's action dict with the defaults, None if it has no id or nothing to do"""
    if not isinstance(action, dict) or not action.get("id") or not (action.get("tap") or action.get("press")):
        return None
    a = dict(action)
    a["id"] = str(a["id"])
    a["label"] = str(a.get("label") or "")
    a["glyph"] = str(a.get("glyph") or "")
    a["title"] = str(a.get("title") or a["label"] or a["id"])
    a.setdefault("tap", None)
    a.setdefault("hold", None)
    a["press"] = a.get("press") if callable(a.get("press")) else None
    a.setdefault("lit", None)
    a["active"] = bool(a.get("active", True))
    return a


def qml_item(a):
    """What QML gets of an action: no callables"""
    return {"id": a["id"], "label": a["label"], "glyph": a["glyph"], "title": a["title"],
            "lit": bool(a["lit"]), "toggle": a["lit"] is not None, "active": a["active"],
            "hold": a["hold"] is not None, "press": a["press"] is not None}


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
        self._hint = ""
        self._views = []        # the view buttons (normalized, with the callables)
        self._view_items = []   # for QML
        self._timer = QTimer(self, interval=interval)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def _screen(self):
        """The screen whose actions the bar shows, None for none (see screen_actions)"""
        ui = self.ui
        if getattr(ui, "_layout_mode", "keypad") != "daw":
            return None
        try:
            if ui.sheet_base() or ui._overlay_shown():
                return None
            # a menu in a host's control pane (chain control's): the host's actions and view
            # buttons stay (it is drawn, its top bar too)
            presented = getattr(ui, "presented", None)
            if callable(presented):
                host, pane, _ = presented()
                if pane is not None:
                    return ui.qml_screen_objects.get(host)
            return ui._screen_obj()
        except Exception:
            return None

    def screen_hint(self):
        func = getattr(self._screen(), "bar_hint", None)
        try:
            return str(func() or "") if callable(func) else ""
        except Exception as e:
            logging.exception(f"bar hint of {getattr(self.ui, 'current_screen', '?')}: {e}")
            return ""

    def screen_actions(self):
        """The actions of the screen shown: only in the daw layout, not under a sheet (the screen
        below takes no input) or a dialog (help, confirm, keyboard, value editor, moving a chain:
        they take the keys, as Tk's screens of their own)"""
        ui = self.ui
        func = getattr(self._screen(), "bar_actions", None)
        if not callable(func):
            return []
        try:
            actions = func() or []
        except Exception as e:
            logging.exception(f"bar actions of {getattr(ui, 'current_screen', '?')}: {e}")
            return []
        return [a for a in (normalize(x) for x in actions) if a is not None]

    def screen_view_buttons(self):
        """The view buttons of the screen shown (normalized), [] for none (same conditions as
        screen_actions)"""
        screen = self._screen()
        if screen is None:
            return []
        func = getattr(screen, "view_button", None)
        views = []
        if callable(func):
            try:
                views = func()
            except Exception as e:
                logging.exception(f"view button of {getattr(self.ui, 'current_screen', '?')}: {e}")
                views = []
        if not isinstance(views, (list, tuple)):
            views = [views]
        # The chain's ease-mpe view toggle (zynqt.ease_view) on every screen about a chain
        ease = getattr(self.ui, "ease_view", None)
        if ease is not None:
            try:
                views = list(views) + list(ease.view_button() or [])
            except Exception as e:
                logging.exception(f"ease-mpe view button: {e}")
        return [v for v in (normalize(x) for x in views) if v is not None]

    def screen_view_button(self):
        """The first view button of the screen shown, None for none"""
        views = self.screen_view_buttons()
        return views[0] if views else None

    @Slot()
    def refresh(self):
        actions = self.screen_actions()
        items = [qml_item(a) for a in actions]
        hint = self.screen_hint()
        views = self.screen_view_buttons()
        view_items = [qml_item(v) for v in views]
        self._actions = actions
        self._views = views
        if items != self._items or hint != self._hint or view_items != self._view_items:
            self._items = items
            self._hint = hint
            self._view_items = view_items
            self.changed.emit()

    @Property("QVariantList", notify=changed)
    def items(self):
        return self._items

    @Property(str, notify=changed)
    def hint(self):
        return self._hint

    @Property("QVariantList", notify=changed)
    def viewButtons(self):
        """The top bar's view buttons of the screen shown, in order: id, label, glyph, title, lit,
        toggle, active"""
        return self._view_items

    @Property("QVariantMap", notify=changed)
    def viewButton(self):
        """The first of them ({}: none)"""
        return self._view_items[0] if self._view_items else {}

    @Slot()
    @Slot(str)
    @Slot(str, bool)
    def triggerView(self, view_id="", held=False):
        """A view button tapped (view_id; "": the first) or held: its tap / hold (a CUIA or callable)"""
        self.refresh()
        view = next((v for v in self._views if not view_id or v["id"] == view_id), None)
        if view is None:
            logging.warning(f"no view button {view_id!r} on {getattr(self.ui, 'current_screen', '?')}")
            return
        self.run(view, held)

    def find(self, action_id):
        return next((a for a in self._actions if a["id"] == action_id), None)

    def run(self, a, held=False):
        """A tap (or long press) of action a: its CUIA or its callable"""
        if not a or not a["active"]:
            return
        what = a["hold"] if held and a["hold"] is not None else a["tap"]
        if what is None and a["press"] and not held:
            # a hold-to-act button run from MORE's list (or a tap without its own action): a
            # quick press and release
            self._press(a, True)
            self._press(a, False)
        elif callable(what):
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

    def _press(self, a, down):
        try:
            a["press"](bool(down))
        except Exception as e:
            logging.exception(f"bar action {a['id']} press failed: {e}")

    @Slot(str, bool)
    def pressed(self, action_id, down):
        """A context button going down / up (actions with press: act while held)"""
        a = self.find(action_id)
        if a is not None and a["press"] and (a["active"] or not down):
            self._press(a, down)
            self.refresh()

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
