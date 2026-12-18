"""Selector screens of the Qt UI: a list (with an info pane) or a grid of entries.

A screen fills its entries in fill() when it is shown and acts on them in select_action(), as
zynthian_gui_selector's subclasses do; the QML side (SelectorScreen.qml) only shows them. Entries
are dicts:

    title      text in the list or on the tile
    info       text for the info pane (lists)
    icon       file name in zynthian-ui's icons/ or an absolute path ("" for none)
    separator  True for a section title, which can't be selected
    enabled    False shows it greyed out (e.g. not ported to the Qt UI yet)
    data, action: for the screen's own use (action: called with the entry on selection)
"""

import logging
import os

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QObject, QUrl, Qt, Property, Signal,
                            Slot)

from zynconf import zynthian_paths

NOT_PORTED = "Not in the Qt UI yet."


def icon_url(icon):
    if not icon:
        return ""
    path = icon if os.path.isabs(icon) else os.path.join(zynthian_paths.ui_dir, "icons", icon)
    return QUrl.fromLocalFile(path).toString() if os.path.isfile(path) else ""


def entry(title, action=None, info="", icon="", separator=False, enabled=True, data=None, header=False,
          level=False):
    """header: a selectable row drawn as a section title (chain control: a processor without
    controller pages); level: the entry opens a level (a submenu, another list) and changes
    nothing, so ARROW_RIGHT may enter it (SelectorScreen.enters)"""
    return {"title": title, "action": action, "info": info, "icon": icon, "separator": separator,
            "enabled": enabled, "data": data, "header": header, "level": level}


def separator(title):
    return entry(title, separator=True)


def placeholder():
    """An empty cell of a grid (drawn darkened, not selectable: a separator without title)"""
    return entry("", separator=True)


def fill_grid(entries, cells=16, pad=True):
    """entries padded with placeholders to cells (a full 4x4 grid); pad False: as they are (the
    theme shows no placeholders)"""
    if not pad:
        return entries
    return entries + [placeholder() for _ in range(max(0, cells - len(entries)))]


class EntryModel(QAbstractListModel):
    TitleRole, InfoRole, IconRole, SeparatorRole, EnabledRole, HeaderRole = range(Qt.UserRole + 1, Qt.UserRole + 7)
    _ROLES = {TitleRole: b"title", InfoRole: b"info", IconRole: b"icon",
              SeparatorRole: b"separator", EnabledRole: b"entryEnabled", HeaderRole: b"header"}

    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries = []

    @staticmethod
    def _shown_fields(e):
        return (e["title"], e["info"], e["icon"], e["separator"], e["enabled"], e.get("header", False))

    def set_entries(self, entries):
        entries = list(entries)
        if len(entries) == len(self.entries):
            # Same number of entries: update in place, so the views keep their delegates (a reset
            # recreates them all, with their images: ~200 ms for the main menu grid on the Duet)
            changed = [i for i, (a, b) in enumerate(zip(self.entries, entries))
                       if self._shown_fields(a) != self._shown_fields(b)]
            self.entries = entries
            for i in changed:
                self.dataChanged.emit(self.index(i), self.index(i))
            return
        self.beginResetModel()
        self.entries = entries
        self.endResetModel()
        self.countChanged.emit()

    def update_entry(self, row, entry):
        if 0 <= row < len(self.entries):
            self.entries[row] = entry
            i = self.index(row)
            self.dataChanged.emit(i, i)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.entries)

    @Property(int, notify=countChanged)
    def count(self):
        return len(self.entries)

    def roleNames(self):
        return self._ROLES

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.entries):
            return None
        e = self.entries[index.row()]
        if role == self.TitleRole:
            return e["title"]
        if role == self.InfoRole:
            return e["info"]
        if role == self.IconRole:
            return icon_url(e["icon"])
        if role == self.SeparatorRole:
            return e["separator"]
        if role == self.EnabledRole:
            return e["enabled"]
        if role == self.HeaderRole:
            return e.get("header", False)
        return None


class SelectorScreen(QObject):
    """Base of list and grid screens. Subclasses set name, kind, columns and implement fill()."""

    name = ""
    kind = "list"       # "list" (with info pane) or "grid"
    columns = 4         # grid only: the screen's own columns (gridColumns: the theme starts from them)
    grid_columns = 0    # the columns the theme shows (setGridLayout; 0: not reported yet)
    # zynthian_gui_selector's zselector: a counter widget (selcap, position / count of the
    # selectable entries) under the info pane, where Tk shows it (zsel_hidden=False); tiny_ctrls
    # as Tk's (its height). Themes decide whether to draw it (SelectorControls.qml).
    selcap = "Select"
    zsel_hidden = True
    tiny_ctrls = True

    titleChanged = Signal()
    indexChanged = Signal()
    categoriesChanged = Signal()
    statusLineChanged = Signal()
    knobHintsChanged = Signal()
    # A section title to show at the top of the list (a jump to a group: the flat preset list)
    showSection = Signal(int)
    sideChanged = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.state_manager = ui.state_manager
        self.chain_manager = ui.chain_manager
        self.model = EntryModel(self)
        self._title = ""
        self._status_line = ""
        self._index = 0
        self._categories = []
        self._category_index = 0
        self._knob_hints = []
        # The theme's flatPresetList token (SelectorScreen.qml reports it): the preset list
        # shows all banks with their presets under section titles
        self.flat_preset_list = False

    # Building (when shown)

    def build(self):
        """Called by ZynUI when the screen is shown"""
        self.fill()

    def fill(self):
        raise NotImplementedError

    def set_entries(self, entries, index=None):
        self.model.set_entries(entries)
        if index is None:
            index = self._index
        index = self._first_selectable(index)
        if index == self._index:
            self.indexChanged.emit()   # same index, other entry
            self.selection_changed()
        else:
            self.set_index(index)

    @property
    def entries(self):
        return self.model.entries

    def _first_selectable(self, index):
        entries = self.model.entries
        index = max(0, min(index, len(entries) - 1))
        for i in list(range(index, len(entries))) + list(range(index - 1, -1, -1)):
            if not entries[i]["separator"]:
                return i
        return 0

    # Theme options (reported by SelectorScreen.qml)

    @Slot(bool)
    def setFlatPresetList(self, on):
        if on != self.flat_preset_list:
            self.flat_preset_list = on
            self.theme_options_changed()

    def theme_options_changed(self):
        """A theme option changed (override to refill)"""

    # Properties for QML

    def _get_kind(self):
        return self.kind

    def _get_columns(self):
        return self.columns

    viewKind = Property(str, _get_kind, constant=True)
    gridColumns = Property(int, _get_columns, constant=True)

    grid_placeholders = True   # grids padded with placeholder cells (themes without: False)

    @Slot(int, bool)
    def setGridLayout(self, columns, placeholders):
        """The theme's grid: its columns (up / down move by them) and whether it shows
        placeholder cells (fill_grid pads with them; the theme without: no empty rows to
        scroll to)"""
        if columns > 0:
            # (not self.columns: that is the design value the theme starts from; overwritten, a
            # theme switch read back the reduced count and reduced it again, 4 -> 3 for good)
            self.grid_columns = columns
        if placeholders != self.grid_placeholders:
            self.grid_placeholders = placeholders
            self.fill()
    # The screen's name (main_menu, add_chain, ...): themes size some grids by it
    screenName = Property(str, lambda self: self.name, constant=True)

    @Property(QObject, constant=True)
    def entryModel(self):
        return self.model

    @Property(str, notify=titleChanged)
    def title(self):
        return self._title

    def set_title(self, title):
        if title != self._title:
            self._title = title
            self.titleChanged.emit()

    selectorShown = Property(bool, lambda self: not self.zsel_hidden, constant=True)
    selectorCaption = Property(str, lambda self: self.selcap, constant=True)
    selectorTiny = Property(bool, lambda self: self.tiny_ctrls, constant=True)

    def _counter(self, index):
        """zynthian_gui_selector.get_counter_from_index: the index without the separators above"""
        entries = self.model.entries
        index = max(0, min(index, len(entries) - 1))
        return index - sum(1 for e in entries[:index] if e["separator"])

    @Property(int, notify=indexChanged)
    def selectorValue(self):
        return self._counter(self._index) + 1 if self.model.entries else 0

    @Property(int, notify=indexChanged)
    def selectorMax(self):
        return self._counter(len(self.model.entries) - 1) + 1 if self.model.entries else 0

    @Property("QStringList", notify=knobHintsChanged)
    def knobHints(self):
        """What the knobs do here, by knob index (empty: nothing to show): themes that show
        knob hints (v4) draw them beside the list"""
        return self._knob_hints

    def set_knob_hints(self, hints):
        hints = list(hints or [])
        if hints != self._knob_hints:
            self._knob_hints = hints
            self.knobHintsChanged.emit()

    # The list keeps the section title of the selected entry in view where it can (lists whose
    # sections are groups to browse: the flat preset list)
    section_titles_in_view = False

    @Property(int, notify=indexChanged)
    def sectionIndex(self):
        """The section title above the selected entry (-1: none, or the screen doesn't keep its
        section titles in view)"""
        if not self.section_titles_in_view:
            return -1
        entries = self.model.entries
        for i in range(min(self._index, len(entries)) - 1, -1, -1):
            if entries[i]["separator"]:
                return i
        return -1

    @Property(str, notify=statusLineChanged)
    def statusLine(self):
        """A status text under the list (Tk: a label in the list's column, e.g. the ZS3 screen's
        "Waiting for MIDI Program Change...")"""
        return self._status_line

    def set_status_line(self, text):
        if text != self._status_line:
            self._status_line = text
            self.statusLineChanged.emit()

    @Property(int, notify=indexChanged)
    def index(self):
        return self._index

    def set_index(self, index):
        if index != self._index:
            self._index = index
            self.indexChanged.emit()
            self.selection_changed()

    def _current(self):
        entries = self.model.entries
        return entries[self._index] if 0 <= self._index < len(entries) else None

    @Property(str, notify=indexChanged)
    def currentInfo(self):
        e = self._current()
        return e["info"] if e else ""

    # A side list in place of the info pane (the daw layout: the preset list's banks): entries
    # [{"title", "current"}], none by default. SelectorScreen.qml shows it when it has entries
    @Property("QVariantList", notify=sideChanged)
    def sideEntries(self):
        return self.side_entries()

    @Property(str, notify=sideChanged)
    def sideTitle(self):
        return self.side_title()

    @Slot(int)
    def sideSelect(self, i):
        self.side_select(i)

    def side_entries(self):
        return []

    def side_title(self):
        return ""

    def side_select(self, i):
        pass

    @Property(int, notify=indexChanged)
    def currentQuality(self):
        """The selected engine's quality stars (0-5; -1: not an engine entry)"""
        e = self._current()
        return e.get("quality", -1) if e else -1

    @Property(int, notify=indexChanged)
    def currentComplexity(self):
        """The selected engine's complexity gears (0-5; -1: not an engine entry)"""
        e = self._current()
        return e.get("complexity", -1) if e else -1

    @Property(str, notify=indexChanged)
    def currentIcon(self):
        e = self._current()
        if not e:
            return ""
        # The screen's default icon for entries without one (Tk's selector default_icon)
        return icon_url(e["icon"] or getattr(self, "default_icon", ""))

    def selection_changed(self):
        """Selection moved (override to update things that depend on it)"""

    @Property("QStringList", notify=categoriesChanged)
    def categories(self):
        return self._categories

    @Property(int, notify=categoriesChanged)
    def categoryIndex(self):
        return self._category_index

    def set_categories(self, categories, index=0):
        self._categories = list(categories)
        self._category_index = max(0, min(index, len(self._categories) - 1))
        self.categoriesChanged.emit()

    @Slot(int)
    def setCategory(self, index):
        if 0 <= index < len(self._categories) and index != self._category_index:
            self._category_index = index
            self.categoriesChanged.emit()
            self.category_changed()

    def category_changed(self):
        """Category selected (override)"""

    # Actions from QML and navigation

    @Slot(int)
    def setIndex(self, index):
        if 0 <= index < len(self.model.entries) and not self.model.entries[index]["separator"]:
            self.set_index(index)

    @Slot(int, str)
    def activate(self, index, t="S"):
        """Entry tapped (t: "S" short, "B" bold/long press)"""
        if not 0 <= index < len(self.model.entries):
            return
        e = self.model.entries[index]
        if e["separator"]:
            return
        self.set_index(index)
        if not e["enabled"]:
            self.ui.show_info(e["info"] or NOT_PORTED)
            return
        try:
            self.select_action(index, t)
        except Exception as ex:
            logging.exception(f"{self.name}: action on '{e['title']}' failed: {ex}")

    def select_action(self, index, t):
        """Default: call the entry's action with the entry (short press)"""
        e = self.model.entries[index]
        if t == "S" and callable(e["action"]):
            e["action"](e)

    def move(self, step):
        entries = self.model.entries
        i = self._index + step
        while 0 <= i < len(entries) and entries[i]["separator"]:
            i += 1 if step > 0 else -1
        if 0 <= i < len(entries):
            self.set_index(i)

    def navigate(self, what):
        """Keys and encoders: up/down/left/right/select/select_bold.

        Left / right in a list (a Qt experiment, navigation only; Tk's lists ignore them): left
        goes one level back: up_level() (a bank / preset sub-folder), else as switch 1 short, Tk's
        BACK on the kits (the screen's switch(1, "S") first: the preset list -> the bank list,
        else ui.back()); right enters the selected entry as SELECT short only when it opens a
        level (enters()), else nothing: it never loads, toggles or runs anything. For the touch
        keypads without switch 1, docs/qt-navigation.md. Grids move, category lists (the engine
        list) switch the category."""
        step = (self.grid_columns or self.columns) if self.kind == "grid" else 1
        if what == "up":
            self.move(-step)
        elif what == "down":
            self.move(step)
        elif what == "left":
            if self.kind == "grid":
                self.move(-1)
            elif self._categories:
                self.setCategory(self._category_index - 1)
            elif not self.up_level():
                self.ui.zynswitch(1, "S")
        elif what == "right":
            if self.kind == "grid":
                self.move(1)
            elif self._categories:
                self.setCategory(self._category_index + 1)
            elif self.enters(self._index):
                self.activate(self._index, "S")
        elif what == "select":
            self.activate(self._index, "S")
        elif what == "select_bold":
            self.activate(self._index, "B")

    def up_level(self):
        """ARROW_LEFT: up one level inside the screen where BACK leaves it (the bank / preset
        sub-folders, as BANK_PRESET's browse_back); True if done"""
        return False

    def enters(self, index):
        """Entry index opens a level (a submenu, another list, a folder) and changes nothing:
        ARROW_RIGHT enters it. Default: the entry's level flag; screens whose rows are data
        (banks, folders) override it"""
        e = self._entry_at(index)
        return bool(e and e.get("level"))

    def _entry_at(self, index):
        """The selectable, enabled entry index, else None"""
        entries = self.model.entries
        if not 0 <= index < len(entries):
            return None
        e = entries[index]
        return None if e["separator"] or not e["enabled"] else e

    def back(self):
        """BACK pressed: True if handled by the screen (e.g. leaving a sub-folder)"""
        return False
