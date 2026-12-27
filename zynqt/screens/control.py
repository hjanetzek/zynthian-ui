"""Chain control (zynthian_gui_chain_control + zynthian_gui_control): the chain's processors, the
controller pages of the chain and its processors, and the four controllers of the selected page.

Controller values change through the controllers (set_value/nudge), so MIDI learn, feedback and
snapshots work as in the Tk UI. Changes from MIDI or the engine set zctrl.is_dirty, which a timer
checks while the screen is shown (as zynthian_gui's plot_zctrls).
"""

import functools
import logging
import os

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_signal_manager import zynsigman
from zyngui import zynthian_gui_config
from zyngine import zynthian_ctrl_paging
from zyngui import zynthian_audio_file_data as afd
from zyngui import zynthian_widget_data as wd
from zyngui import zynthian_control_grid_data as gd
from zyngui import zynthian_sooperlooper_data as sld
from zyngui.zynthian_organelle_data import OrganelleKeys, kit_switches
from zyngui.zynthian_midi_learn_data import (MIDI_LEARNING_CHAIN, MIDI_LEARNING_DISABLED, MIDI_LEARNING_GLOBAL,
                                             binding, note_range_learn)
from zynqt.hw_input import STEP_FIXED, list_step, zctrl_step
from zynqt.models.audio_file import AudioFileView
from zynqt.models.organelle import OrganelleView
from zynqt.models.widgets import DrawbarView, EnvelopeView, FilterView, PluginView, EuclidSeqView, SooperLooperView
from zynqt import widget_shim
from zynqt.screens.base import EntryModel, entry, separator
from zynqt.screens.controller_options import show_controller_options


LAYOUT_VAR = "ZYNTHIAN_QT_CONTROL_LAYOUT"
LAYOUT_V5 = "v5"


def tk_plot(z):
    """The value as zynthian_gui_controller draws it (calculate_plot_values, plot_value_arc):
    (value text, arc start, arc sweep, sample text for the font size). Angles in QML's sense
    (degrees clockwise from 3 o'clock); the arc spans 300 degrees from the bottom left."""
    import math
    import os
    import re
    fmt = None
    if z.is_path:
        fmt = "{}"
    elif not isinstance(z.ticks, list) and not z.is_integer and not z.is_logarithmic:
        nf = getattr(z, "nudge_factor_fine", 0.1)
        fmt = "{:.3f}" if nf < 0.01 else "{:.2f}" if nf < 0.1 else "{:.1f}"
    labels = z.labels if isinstance(z.labels, list) else None
    plot = 0.0
    if z.ticks:
        n = len(z.ticks)
        try:
            i = z.get_value2index()
            text = str(z.labels[i])
            plot = (i + 1) / n if n > 2 else i
        except Exception:
            text = "ERR"
    elif z.is_path:
        text = os.path.split(z.value)[1] if z.value else "None"
    else:
        rng = z.value_range
        val = z.value
        try:
            if rng == 0:
                plot = 0.0
            elif z.is_logarithmic:
                if z.value_min < 0:
                    plot = math.log10((9 * val - (10 * z.value_min)) / rng)
                else:
                    plot = math.log10((9 * val - (10 * z.value_min - z.value_max)) / rng)
            elif z.value_min < 0:
                plot = val / rng
            else:
                plot = (val - z.value_min) / rng
        except (ValueError, TypeError, ZeroDivisionError):
            plot = 0.0
        if z.is_logarithmic:
            a = abs(val)
            fmt = "{:.3f}" if a < 10 else "{:.2f}" if a < 100 else "{:.1f}" if a < 1000 else "{:.0f}"
            text = fmt.format(val)
        elif fmt and -1000 < val < 1000:
            text = fmt.format(val)
        else:
            text = str(int(val))
    # The engine's own text (a script's formatter), as zynthian_gui_controller
    engine_text = z.get_engine_text() if hasattr(z, "get_engine_text") else None
    if engine_text is not None:
        text = engine_text
    # Arc (Tk: counter-clockwise degrees)
    degmax = 300
    degd = -degmax * plot
    deg0 = 90 + degmax / 2
    if labels:
        n = len(labels)
        if n > 2:
            arc_len = max(5, degmax // n)
            deg0 += degd + arc_len
            degd = -arc_len
    elif z.value_range and z.value_min <= 0 <= z.value_max:
        deg0 += degmax * z.value_min / z.value_range
    # Sample text (calculate_value_font_size)
    if z.is_path or labels:
        # plot_value: labels and paths fit their own text (long labels: the longest word)
        sample = text
        words = text.split()
        if labels and len(text) > 10 and len(words) > 1:
            sample = max(words, key=len) + "..."
    elif fmt:
        sample = max([fmt.format(z.value_min), fmt.format(z.value_max)], key=len)
        sample = re.sub(r"[1-9]", "0", sample)
    elif z.is_logarithmic:
        sample = "00000" if z.value_max > 1000 else "000.0"
    else:
        sample = "0" * max(len(str(z.value_min)), len(str(z.value_max)))
    if engine_text is not None:
        sample = max(text, sample, key=len)
    return text, -deg0, -degd, sample


def _is_modulation(chain):
    """A modulation chain (docs/modulation.md "Modulation chains"); False for None"""
    try:
        return bool(chain.is_modulation())
    except AttributeError:
        return False


def em_page_lanes():
    from zyngui.zynthian_grid_model import PAGE_LANES
    return PAGE_LANES


class _NoModulation:
    """Chain control's modulation view where there is none (test doubles of chain control)"""
    learn = type("NoLearn", (), {"active": False})()
    shown = False

    def zynpot(self, i, d):
        return False

    def navigate(self, what):
        return False

    def target(self, zctrl):
        return False

    def stopLearn(self):
        pass

    def close(self):
        pass

    def dismiss(self):
        pass

    def midi_cc(self, *args):
        pass

    def poll(self, proxies):
        pass


_NO_MODULATION = _NoModulation()


def _mod(cc):
    """cc's ModulationView (zynqt/screens/modulation.py), a do-nothing one without"""
    return getattr(cc, "mod", None) or _NO_MODULATION


class ControllerProxy(QObject):
    """One of the four controller slots"""

    changed = Signal()
    modChanged = Signal()       # the modulation indicator (poll_modulation)

    def __init__(self, index, control):
        super().__init__(control)
        self.index = index
        self.control = control      # the ChainControl (MIDI learn state)
        self.zctrl = None
        self._mod = (False, -1.0)   # (bound, effective fraction or -1): zynthian_modulation_ui.indicator

    def poll_modulation(self, manager):
        """The modulation indicator, at chain control's tick: modChanged when it changed"""
        from zyngui.zynthian_modulation_ui import indicator
        mod = indicator(manager, self.zctrl)
        if mod != self._mod:
            self._mod = mod
            self.modChanged.emit()

    @Property(bool, notify=modChanged)
    def modBound(self):
        """It has modulation bindings"""
        return self._mod[0]

    @Property(float, notify=modChanged)
    def modFraction(self):
        """The effective value's position (0..1) while it is modulated, else -1"""
        return self._mod[1]

    def set_zctrl(self, zctrl):
        self.zctrl = zctrl
        self.changed.emit()

    def refresh(self, force=False):
        if self.zctrl is not None and (self.zctrl.is_dirty or force):
            self.zctrl.is_dirty = False
            self.changed.emit()

    @Property(bool, notify=changed)
    def active(self):
        return self.zctrl is not None

    @Property(bool, notify=changed)
    def momentary(self):
        """A momentary controller: held while pressed (zctrl.press)"""
        return self.zctrl is not None and getattr(self.zctrl, "is_momentary", False)

    @Property(bool, notify=changed)
    def held(self):
        """A momentary controller held down"""
        return self.zctrl is not None and getattr(self.zctrl, "pressed", False)

    @Property(str, notify=changed)
    def name(self):
        return (self.zctrl.short_name or self.zctrl.name) if self.zctrl else ""

    @Property(str, notify=changed)
    def valueText(self):
        if self.zctrl is None:
            return ""
        try:
            label = self.zctrl.get_value2label()
        except Exception:
            label = self.zctrl.value
        if isinstance(label, float):
            return f"{label:.3g}" if abs(label) < 1000 else f"{label:.0f}"
        return str(label)

    @Property(float, notify=changed)
    def fraction(self):
        """Position 0..1 for the display (log scale as MIDI mapping)"""
        z = self.zctrl
        if z is None:
            return 0.0
        if isinstance(z.value, str):
            # Text values (paths, names): the position of the value in the labels, if any
            labels = getattr(z, "labels", None) or []
            if z.value in labels and len(labels) > 1:
                return labels.index(z.value) / (len(labels) - 1)
            return 0.0
        if z.ticks and len(z.ticks) > 2 and z.labels:
            # a list: its position (uneven values, the ZM Envelope's times, step evenly)
            return max(0.0, min(1.0, z.value2pos(z.value)))
        try:
            return max(0.0, min(1.0, z.get_ctrl_midi_val() / 127))
        except Exception:
            rng = z.value_range or 1
            return max(0.0, min(1.0, (z.value - z.value_min) / rng))

    @Property(bool, notify=changed)
    def isToggle(self):
        return bool(self.zctrl and self.zctrl.is_toggle)

    # Tk's look (the tk theme's Controller): value text, arc and font sample as
    # zynthian_gui_controller

    def _tk(self):
        try:
            return tk_plot(self.zctrl)
        except Exception as e:
            logging.debug(f"tk_plot: {e}")
            return "", 0.0, 0.0, "0"

    @Property(str, notify=changed)
    def tkValueText(self):
        return self._tk()[0] if self.zctrl is not None else ""

    @Property(float, notify=changed)
    def tkArcStart(self):
        return self._tk()[1] if self.zctrl is not None else 0.0

    @Property(float, notify=changed)
    def tkArcSweep(self):
        return self._tk()[2] if self.zctrl is not None else 0.0

    @Property(str, notify=changed)
    def tkValueSample(self):
        return self._tk()[3] if self.zctrl is not None else ""

    @Property(bool, notify=changed)
    def isPath(self):
        return bool(self.zctrl is not None and self.zctrl.is_path)

    @Property(bool, notify=changed)
    def readonly(self):
        return bool(self.zctrl is not None and getattr(self.zctrl, "readonly", False))

    def _binding(self):
        """(text, kind) shown for the MIDI binding (zynthian_gui_controller.set_midi_bind): kind
        "learn" / "learnGlobal" (learning it, or any while learning without one chosen), "xy"
        (an X-Y touchpad axis), "abs" (global), "chain", "automate" or "" (none)"""
        z = self.zctrl
        if z is None or z.is_path:
            return "", ""
        c = self.control
        sm = c.ui.state_manager
        if c.midi_learning and (c.learn_preselect or z == sm.get_midi_learn_zctrl()):
            return "??#??", "learnGlobal" if c.midi_learning == MIDI_LEARNING_GLOBAL else "learn"
        if z == sm.zctrl_x:
            return "X", "xy"
        if z == sm.zctrl_y:
            return "Y", "xy"
        return binding(c.chain_manager, z) or ("", "")

    @Property(str, notify=changed)
    def bindText(self):
        return self._binding()[0]

    @Property(str, notify=changed)
    def bindKind(self):
        return self._binding()[1]

    @Slot()
    def options(self):
        """Long press: the controller's options (MIDI learn, ...)"""
        if self.zctrl is not None:
            show_controller_options(self.control, self.index)

    def _note_cell(self):
        """Touched or turned: this slot is the selected cell (of the selected page)"""
        if self.zctrl is not None:
            self.control.set_cell(self.index)

    @Slot()
    def touched(self):
        """Touched while MIDI learning: learn this one (zynthian_gui_control.zctrl_touch); on a
        widget's knob (Grid layouts): the knob touched"""
        self._note_cell()
        c = self.control
        if self.zctrl is None and getattr(c, "_is_grid_pages", lambda: False)() and self.index < 4:
            c.grid_pages.encoder_touch(self.index)
            return
        if _mod(c).learn.active and self.zctrl is not None:
            _mod(c).target(self.zctrl)
            return
        if c.midi_learning and self.zctrl is not None and self.zctrl != c.ui.state_manager.get_midi_learn_zctrl():
            c.midi_learn(self.index, c.midi_learning)

    @Slot(int)
    def nudge(self, steps):
        self.nudge_fine(steps, False)

    def nudge_fine(self, steps, fine):
        if self.zctrl is not None and steps:
            self._note_cell()
            self.zctrl.nudge(steps, fine=fine)
            self.zctrl.is_dirty = False
            self.control.zctrl_changed(self.zctrl)

    def set_abs(self, val):
        """Set to a part of the range (val 0..1): ZYNPOT_ABS, as zynthian_gui_controller.zynpot_abs
        without pick-up"""
        z = self.zctrl
        if z is not None:
            self._note_cell()
            z.set_value(z.value_min + val * z.value_range)
            z.is_dirty = False
            self.control.zctrl_changed(z)

    @Slot()
    def toggle(self):
        if self.zctrl is not None:
            self._note_cell()
            self.zctrl.toggle()
            self.zctrl.is_dirty = False
            self.control.zctrl_changed(self.zctrl)


def organelle_kit_switches():
    """The Organelle's switches and LEDs on this kit (kit_switches): the wiring layout's, the
    touch keypad's (V5 numbers) when it is on"""
    return kit_switches(zynthian_gui_config.check_wiring_layout, zynthian_gui_config.touch_navigation)


# The V5's (and the touch keypad's) F1-F4: an Electra One Mini preset's context buttons on its
# pages in the Grid layouts (ChainControl._context_buttons; keypad_leds.FN_KEYS + 4)
MINI_BUTTON_SWITCHES = (11, 15, 19, 23)


def context_buttons(cc):
    """The F keys taking a Mini page's context buttons now: {switch: button 0-3} (the V5's or the
    touch keypad's F1-F4, switches 11, 15, 19, 23), {} elsewhere: another layout or page, ALT
    (F1-F4 stay the wiring's, PROGRAM_CHANGE), select mode, a kit without F keys. Only the slots
    with a control: an empty one keeps its F key's own action. (Functions of the module: the
    tests' chain control stand-ins bind ChainControl's switch and fkey_labels alone.)"""
    grid = getattr(cc, "grid_pages", None)
    if grid is None or not getattr(cc, "_shown", False) or not cc._is_grid_pages() or \
            cc._mode != "control" or getattr(cc.ui, "alt_mode", False):
        return {}
    if not (zynthian_gui_config.touch_navigation or zynthian_gui_config.check_wiring_layout(["V5"])):
        return {}
    return {sw: n for n, (sw, b) in enumerate(zip(MINI_BUTTON_SWITCHES, grid.model.buttons)) if b is not None}


def context_button_switch(cc, i, t):
    """F1-F4 on a Mini page: its context buttons (context_buttons): pressed with the switch's
    push (P), let go with its release (S, B, L; no long press while held)"""
    grid = getattr(cc, "grid_pages", None)
    if grid is None or i not in MINI_BUTTON_SWITCHES:
        return False
    n = MINI_BUTTON_SWITCHES.index(i)
    held = grid._buttons_held
    if t in ("S", "B", "L") and n in held:
        grid.button_press(n, False)
        if not held:
            cc._autolong(True)
        return True
    if t != "P" or i not in context_buttons(cc):
        return False
    cc._autolong(False)
    grid.button_press(n, True)
    return True


# The daw layout's chain pane shown (docs/qt-layout-modes.md "The chain pane")
CHAIN_PANE_VAR = "ZYNTHIAN_QT_CHAIN_PANE"


class ChainControl(QObject):
    name = "chain_control"

    processorsChanged = Signal()
    pageChanged = Signal()
    learnChanged = Signal()
    sidebarChanged = Signal()
    modeChanged = Signal()
    selectPathChanged = Signal()
    controlLayoutChanged = Signal()
    chainPaneChanged = Signal()
    # The chain pane's items (chainPaneNodes: the chain's nodes and its processors' modulations)
    # and the selected one
    paneNodesChanged = Signal()
    paneSelectionChanged = Signal()
    ctrlWindowChanged = Signal()
    # The Grid layouts: show the selected page's widget over its cells (name and value text of
    # the controller that changed; "": the page was selected; Theme.gridPagesWidgetOverlay)
    gridWidgetPoke = Signal(str, str)

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.chain_manager = ui.chain_manager
        self.pages = EntryModel(self)
        self._page = 0
        # The shared selection (docs/qt-control-grid.md): the page list rows of the pages (page
        # index -> row), the selected cell (the slot of the selected page's last touched or
        # turned controller, else its first; -1: none) and the chain the pages were built for
        self._page_rows = []
        self._cell = -1
        self._built_chain = None
        self._processors = []
        self.controllers = [ControllerProxy(i, self) for i in range(4)]
        self._shown = False
        self._sidebar_shown = True   # the controller column (zynthian_gui_control's sidebar)
        # A widget that asks for no controller column (the shim's view: sidebar false, from a
        # Tk widget's SIDEBAR or a declaration's sidebar): the processor whose widget hid it, and
        # the column's state before (_apply_widget_sidebar)
        self._sidebar_widget = None
        self._sidebar_restore = True
        self._tk_proc = None
        # The processor whose own (custom GUI) widget is shown, None for a page widget or none:
        # only that one can be fullscreen (zynthian_gui_control.show_widget, upstream edb6176c2)
        self._custom_proc = None
        self._setting_widget = False
        # Tk's modes (zynthian_gui_control / chain_control): "control" (the knobs turn the
        # controllers) or "select" (the chain is shown: knob 3 the page, knob 2 the processor)
        self._mode = "control"
        self._pushed = {}           # V5 knob -> the momentary controller its push holds (zynpot_push)
        # The daw layout's chain pane (ChainSidePane.qml): shown or hidden by its toggle (the top
        # bar's view button), independent of select mode; ZYNTHIAN_QT_CHAIN_PANE "on" / "off"
        # (default on), saved when toggled
        self._chain_pane = os.environ.get(CHAIN_PANE_VAR, "on").strip().lower() != "off"
        # A processor without chain (tempo, ALSA mixer), shown instead of the active chain
        self.special_processor = None
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._refresh)
        ui.bridge.processorControllersChanged.connect(self._rebuild_if_shown)
        # Waveform of an audio file processor (audio player, clippy, samplv1), as Tk's widget
        self.audio_view = AudioFileView(ui, self)
        self.envelope_view = EnvelopeView(self)
        self.filter_view = FilterView(self)
        self.drawbar_view = DrawbarView(self)
        self.plugin_view = PluginView(self)
        self.euclid_view = EuclidSeqView(self)
        self.organelle_view = OrganelleView(self)
        # The Organelle's encoder and AUX on the kit's knobs and switches, or the touch keypad's
        # F3 / F4 (as the Tk widget; kit_switches has the mapping per layout)
        self.organelle_keys = OrganelleKeys(self.organelle_view.pulse, self.organelle_view.send,
                                            self._organelle_select_mode, self._autolong,
                                            organelle_kit_switches())
        # The on-screen SEL button in select mode: select and end the mode, as switch 3
        self.organelle_view.select_hook = self.organelle_keys.select
        self._organelle_selector = None   # the select mode's "Select" controller (slot 4)
        self._page_zctrls = []
        # Controller paging (zyngine.zynthian_ctrl_paging): the page list rows of the current
        # processor's window while 8 are paged, and what they were computed from
        self._window_rows = []
        self._window_key = None
        self.sl_view = SooperLooperView(ui, self)
        self._widget_type = ""      # "audio_file", "envelope", "filter" or "" (none)
        self._unsupported_widget = ""
        # Widgets without a Qt view (Tk code) on the external widget shim (widgetType "tk"), if
        # ZYNTHIAN_QT_WIDGET_SHIM is set (zynqt/widget_shim.py); None without it
        self.tk_view = widget_shim.create_view(self)
        if self.tk_view is not None and hasattr(self.tk_view, "stateChanged"):
            # (collapsed / expanded, another widget: the column follows)
            self.tk_view.stateChanged.connect(self._apply_widget_sidebar)
        ui.bridge.chainsChanged.connect(self._rebuild_if_shown)
        # Another chain selected while shown (arrows, switch 0): show it (Tk's cb_set_active_chain)
        ui.bridge.activeChainChanged.connect(self._active_chain_changed)
        # MIDI learn (zynthian_gui_control): MIDI_LEARNING_*; learn_preselect: learning without a
        # controller chosen (all show "??#??", touching one chooses it); note_learn: the key range
        # page learning its notes (zynthian_gui_midi_key_range: -1, then the first note)
        self.midi_learning = MIDI_LEARNING_DISABLED
        self.learn_preselect = False
        self.note_learn = 0
        ui.bridge.midiCc.connect(self._midi_cc)
        ui.bridge.midiNoteOn.connect(self._midi_note_on)
        # Modulation bindings (zynqt/screens/modulation.py): indicators, the detail view, the
        # learn modulation mode, the lanes of source processors
        from zynqt.screens.modulation import ModulationView
        self.mod = ModulationView(self)
        # The modulation graph the chain pane shows (zyngui.zynthian_mod_graph), rebuilt when the
        # manager's generation moved (polled at the tick) or the chain changed
        self._mod_graph = None
        self._pane_nodes = []
        self.processorsChanged.connect(self._drop_mod_graph)
        self.processorsChanged.connect(self.paneNodesChanged)
        self.paneNodesChanged.connect(self.paneSelectionChanged)
        self.pageChanged.connect(self.paneSelectionChanged)
        self.pageChanged.connect(self.selectPathChanged)
        self.learnChanged.connect(self.selectPathChanged)
        self.modeChanged.connect(self.selectPathChanged)
        self.modeChanged.connect(self._apply_widget_sidebar)
        # The layout: "v5" (the page list and the four controllers in a column) or the Grid
        # pages modelled on the Electra One (grid: docs/qt-grid-layout.md). The user's
        # choice is ZYNTHIAN_QT_CONTROL_LAYOUT ("" or unset: the theme's default,
        # Theme.controlLayout); themes without the grid (v4: Theme.controlGrid false) keep their
        # own layout
        from zynqt.screens.control_grid_pages import GridPagesModel, LAYOUTS as GRID_PAGES_LAYOUTS
        self._grid_pages_layouts = tuple(GRID_PAGES_LAYOUTS)
        self._layouts = (LAYOUT_V5,) + self._grid_pages_layouts
        self.grid_pages = GridPagesModel(self)
        setting = os.environ.get(LAYOUT_VAR, "").strip()
        self._layout_setting = setting if setting in self._layouts else ""
        self._theme_layout = LAYOUT_V5
        self._theme_grid = True
        self._layout = self._effective_layout()
        if self._is_grid_pages():
            self.grid_pages.set_layout(self._layout)
        # The owner of the shared selection: drivers' requests come here (any thread)
        gd.shared_selection.set_owner(self)
        gd.shared_selection.report_grid_layout(self.reported_layout())

    # The layout: the page list and four controllers (v5) or the Grid pages

    def _effective_layout(self):
        if not self._theme_grid:
            return LAYOUT_V5
        return self._layout_setting or self._theme_layout

    def _apply_layout(self):
        layout = self._effective_layout()
        if layout == self._layout:
            return
        self._layout = layout
        if self._is_grid_pages():
            self.grid_pages.set_layout(layout)
            if self._shown:
                self._build()
        self.grid_pages.sync_watch()
        if not self._is_grid_pages() and 0 <= self._page < len(self.pages.entries):
            # the four controllers are the page's again
            for i, c in enumerate(self.controllers):
                c.set_zctrl(self._page_zctrls[i] if i < len(self._page_zctrls) else None)
            if self._shown:
                self.ui.setup_zynpots(self)
        self.controlLayoutChanged.emit()
        self.pageChanged.emit()
        self.report_window()
        self.report_grid_row()
        gd.shared_selection.report_grid_layout(self.reported_layout())

    @Slot(str, bool)
    def setThemeLayout(self, default, grid):
        """The theme's default layout and whether it has the grid (Main.qml, at every QML load)"""
        self._theme_layout = default if default in self._layouts else LAYOUT_V5
        self._theme_grid = bool(grid)
        self._apply_layout()

    @Slot("QVariantList")
    def setThemeGridColors(self, colors):
        """The theme's section colours (Theme.controlGridColors, Main.qml at every QML load) for
        the consumers of the grid without Qt (zynthian_control_grid_data.section_color)"""
        gd.set_section_colors([c.name() if hasattr(c, "name") else str(c) for c in (colors or [])])

    @Slot("QVariantList")
    def setThemeChainColors(self, colors):
        """The theme's colours of the chains by MIDI channel (Theme.launcherGroupColors, Main.qml
        at every QML load; empty: zynthian's launcher colours) for the chain's own controllers
        (zynthian_control_grid_data.chain_rgb: the Grid and the controller drivers' host pages)"""
        gd.set_chain_colors([c.name() if hasattr(c, "name") else str(c) for c in (colors or [])])

    @Slot("QVariant")
    def setThemeChainColor(self, color):
        """The theme's colour of the chain controllers' section (Theme.controlGridChainColor,
        Main.qml at every QML load) for the consumers without Qt (zynthian_control_grid_data.
        page_color)"""
        gd.set_chain_color(color.name() if hasattr(color, "name") else str(color) if color else None)

    @property
    def layout_setting(self):
        return self._layout_setting

    @property
    def theme_layout(self):
        return self._theme_layout if self._theme_grid else None

    def set_layout_setting(self, value):
        """The user's choice (Admin > Chain Control Layout): saved in zynthian's config, applied
        at once ("": the theme's default)"""
        value = value if value in self._layouts else ""
        self._layout_setting = value
        os.environ[LAYOUT_VAR] = value
        try:
            import zynconf
            zynconf.save_config({LAYOUT_VAR: value})
        except Exception as e:
            logging.warning(f"Can't save the chain control layout: {e}")
        self._apply_layout()

    @Property(str, notify=controlLayoutChanged)
    def controlLayout(self):
        return self._layout

    def reported_layout(self):
        """The layout's name for the shared selection's consumers (the Anton engine, drivers): the
        Grid layout's carries the Anton Pages option (zynthian_control_grid_data.reported_layout)"""
        return gd.reported_layout(self._layout)

    @property
    def anton_pages(self):
        """The Anton Pages option: which layout an Anton project with both an mk2 and a Mini one
        loads on Auto in the Grid layout ("mk2", "mini"; ZYNTHIAN_QT_GRID_ANTON)"""
        return gd.anton_pages()

    def set_anton_pages(self, value):
        """Admin > Anton Pages: saved in zynthian's config, applied at once (the Anton sources on
        Auto whose layout that changes load again: SS_GUI_CONTROL_GRID_LAYOUT)"""
        value = gd.anton_pages(value)
        os.environ[gd.ANTON_PAGES_VAR] = value
        try:
            import zynconf
            zynconf.save_config({gd.ANTON_PAGES_VAR: value})
        except Exception as e:
            logging.warning(f"Can't save the Anton pages option: {e}")
        self.report_grid_row()
        gd.shared_selection.report_grid_layout(self.reported_layout())

    def _is_grid_pages(self):
        """The Grid layout modelled on the Electra One (grid)"""
        return self._layout in self._grid_pages_layouts

    @Property(bool, notify=controlLayoutChanged)
    def gridPagesLayout(self):
        return self._is_grid_pages()

    @Property(QObject, constant=True)
    def gridPagesModel(self):
        return self.grid_pages

    def _grid_shown(self):
        """A Grid layout is shown instead of the page list and the controller column (a page's
        widget shows over its cells for a while after a change: gridWidgetPoke)"""
        return self._layout != LAYOUT_V5

    def _poke_grid_widget(self, zctrl=None):
        """The selected page has a widget: show it over the page's cells in the grid, with the
        changed controller's name and value (none: the page was selected)"""
        if self._layout == LAYOUT_V5 or not self._widget_type or not self._shown:
            return
        if zctrl is None:
            self.gridWidgetPoke.emit("", "")
        else:
            self.gridWidgetPoke.emit(gd.cell_name(zctrl), gd.cell_value_text(zctrl))

    @Property(bool, notify=pageChanged)
    def gridShown(self):
        return self._grid_shown()

    def zctrl_changed(self, zctrl):
        """A controller's value changed through one of the slots: every slot showing it"""
        for c in self.controllers:
            if c.zctrl is zctrl:
                c.changed.emit()
        if self._layout != LAYOUT_V5:
            if self._widget_type and zctrl in self._page_zctrls:
                self._poke_grid_widget(zctrl)
            for p in self.grid_pages.proxies_of(zctrl):
                p.changed.emit()

    # The processor list on the left (zynthian_gui_chain_control's sidebar): SHOW_SIDEBAR,
    # HIDE_SIDEBAR, TOGGLE_SIDEBAR

    @Property(bool, notify=sidebarChanged)
    def sidebarShown(self):
        return self._sidebar_shown

    def _set_sidebar(self, show):
        if show != self._sidebar_shown:
            self._sidebar_shown = show
            self.sidebarChanged.emit()

    def show_sidebar(self, show):
        self._set_sidebar(show)
        zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_SIDEBAR, shown=show)

    def _widget_without_sidebar(self):
        """The processor of the shown widget if it asks for no controller column (the shim's
        view: sidebar false) or is the processor's own widget set to fullscreen (widgetFullscreen),
        else None: not while collapsed, hidden by select mode, or off screen"""
        if not self._shown:
            return None
        if self._widget_type and self._widget_type != "tk" and self._custom_gui_fullscreen():
            return self._custom_proc     # a Qt widget view of the processor's own widget, fullscreen
        v = self.tk_view
        if v is None or self._widget_type != "tk" or self._tk_proc is None:
            return None
        if not getattr(v, "active", False) or getattr(v, "collapsed", False):
            return None
        if getattr(v, "sidebar", True) and not self._custom_gui_fullscreen():
            return None
        if self.selectMode and getattr(v, "hideOnSelect", False):
            return None
        return self._tk_proc

    def _apply_widget_sidebar(self):
        """As zynthian_gui_control.apply_widget_sidebar: a widget without controller column hides
        it while shown; the previous state comes back when it goes (another page or processor,
        collapsed, select mode, the screen left). A TOGGLE_SIDEBAR meanwhile stays until then.
        The knobs keep their controllers."""
        if self._setting_widget:
            return
        proc = self._widget_without_sidebar()
        if proc is not None:
            if proc is self._sidebar_widget:
                return
            if self._sidebar_widget is None:
                self._sidebar_restore = self._sidebar_shown
            self._sidebar_widget = proc
            self._set_sidebar(False)
        elif self._sidebar_widget is not None:
            self._sidebar_widget = None
            self._set_sidebar(self._sidebar_restore)

    def cuia_show_sidebar(self, params=None):
        self.show_sidebar(True)
        return True

    def cuia_hide_sidebar(self, params=None):
        self.show_sidebar(False)
        return True

    def cuia_toggle_sidebar(self, params=None):
        self.show_sidebar(not self._sidebar_shown)
        return True

    # Shown / hidden (ZynUI)

    @property
    def shown(self):
        """On screen (shared_selection.owner_shown: drivers follow it only then)"""
        return self._shown

    def build(self):
        self._build()
        self._shown = True
        self._timer.start()
        self.grid_pages.sync_watch()
        if self._widget_type == "audio_file":
            self.audio_view.start()
        if self.tk_view is not None:
            self.tk_view.screen_shown(True)
        self._apply_widget_sidebar()

    def hide(self):
        self._shown = False
        self._timer.stop()
        self.grid_pages.sync_watch()
        if self.tk_view is not None:
            self.tk_view.screen_shown(False)
        self._apply_widget_sidebar()
        self.audio_view.stop()
        self.organelle_keys.reset()
        if self.grid_pages._buttons_held:
            # (F1-F4 held on a Mini page's context buttons: let go, the long press back)
            self.grid_pages.release_buttons()
            self._autolong(True)
        self.exit_midi_learn()
        _mod(self).stopLearn()

    def rebuild(self):
        self._build()

    def _active_chain_changed(self):
        if not self._shown or self.special_processor is not None:
            return
        chain = self.chain_manager.get_active_chain()
        # the detail view goes, unless it shows a controller of the chain now active (opened with
        # it: the modulation matrix shows the chain, then the detail; the chain's signal may come
        # after, from zynsigman's queue)
        detail = getattr(getattr(_mod(self), "detail", None), "zctrl", None)
        if detail is None or getattr(getattr(detail, "processor", None), "chain_id", None) != \
                getattr(chain, "chain_id", None):
            _mod(self).dismiss()
        procs = chain.get_processors() if chain else []
        if chain and self.ui.current_processor not in procs:
            self.ui.set_current_processor(chain.current_processor)
            self._build()

    def _rebuild_if_shown(self):
        if self._shown:
            self._build()

    def _refresh(self):
        self._update_ctrl_window()
        if self._is_grid_pages():
            # The grid's cells, by comparing values (the slots below keep zctrl.is_dirty)
            self.grid_pages.poll()
            proxies = self.grid_pages.cells_shown()
        else:
            proxies = []
        _mod(self).poll(self.controllers + proxies)
        self._poll_mod_graph()
        for c in self.controllers:
            c.refresh()
        if self._widget_type == "envelope":
            self.envelope_view.refresh()
        elif self._widget_type == "filter":
            self.filter_view.refresh()
        elif self._widget_type == "drawbar":
            self.drawbar_view.refresh()
        elif self._widget_type == "plugin":
            self.plugin_view.refresh()
        elif self._widget_type == "sooperlooper":
            self.sl_view.refresh()
        elif self._widget_type == "tk":
            self.tk_view.refresh()

    # Controller paging (zyngine.zynthian_ctrl_paging): the window of a control surface that
    # pages 8 (two screens of 4); the page list marks its rows, the plugin
    # widgets its controllers (uniwidgets API 0.10: ctrl_page_window)

    def _window_processor(self):
        return self.special_processor or self.ui.current_processor

    def ctrl_page_window(self, processor=None):
        """(size, zctrls): the paging size and the controllers of the processor's window"""
        return zynthian_ctrl_paging.window(processor or self._window_processor())

    def ctrl_page_show(self, processor, zctrl):
        """A widget's control was touched: the window moves to its screen (paging 8)"""
        if processor is None or zctrl is None:
            return False
        return zynthian_ctrl_paging.show_zctrl(processor, zctrl)

    def _update_ctrl_window(self, force=False):
        proc = self._window_processor()
        size = zynthian_ctrl_paging.page_size()
        try:
            current = proc.get_current_screen_index() if proc is not None else None
        except Exception:
            current = None
        key = (id(proc), current, size, zynthian_ctrl_paging.generation(), len(self.pages.entries))
        if not force and key == self._window_key:
            return
        self._window_key = key
        self._follow_screen(proc, current)
        screens = set(zynthian_ctrl_paging.processor_window(proc, size)) if proc is not None and size > 4 else set()
        rows = [i for i, e in enumerate(self.pages.entries)
                if screens and not e["separator"] and e["data"] and e["data"][0] == "proc"
                and e["data"][1] is proc and e["data"][2] in screens]
        if rows != self._window_rows:
            self._window_rows = rows
            self.ctrlWindowChanged.emit()

    def _follow_screen(self, proc, current):
        """The processor's current screen changed elsewhere (a control surface's page buttons, the
        CUIA CTRL_PAGE: zynthian_ctrl_paging.move_window) while chain control shows another
        screen of it: chain control shows that screen (the Grid layout moves its rows with it)"""
        if not self._shown or proc is None or current is None or not 0 <= self._page < len(self.pages.entries):
            return
        kind, shown_proc, arg = self.pages.entries[self._page]["data"]
        if kind != "proc" or shown_proc is not proc or arg == current:
            return
        for row, e in enumerate(self.pages.entries):
            if not e["separator"] and e["data"][0] == "proc" and e["data"][1] is proc and e["data"][2] == current:
                self.setPage(row)
                return

    @Property("QVariantList", notify=ctrlWindowChanged)
    def windowRows(self):
        """The page list rows of the paging window (8 paged: the current processor's two screens),
        [] while 4 are paged"""
        return list(self._window_rows)

    def window_rows(self):
        return self._window_rows

    # Contents

    def _build(self):
        if self.special_processor:
            chain = None
            processors = [self.special_processor]
            curproc = self.special_processor
        else:
            chain = self.chain_manager.get_active_chain()
            processors = chain.get_processors() if chain else []
            curproc = self.ui.current_processor
            if curproc not in processors:
                curproc = chain.current_processor if chain else None
                self.ui.set_current_processor(curproc)
        self._processors = processors
        self.processorsChanged.emit()

        # Opening another chain (shown, or the active chain changed) with chain controllers:
        # their first page
        zpages = gd.chain_zctrl_pages(chain)
        if zpages is not None and zpages.pages and chain is not self._built_chain:
            zpages.set_shown(0)
        # Pages as zynthian_gui_control.fill_list: chain controllers, then each processor's
        # (zynthian_control_grid_data.chain_page_items, shared with the grid's other consumers).
        # A processor without pages (no soundfont / preset loaded yet, the audio player without a
        # file, a plugin without controllers) is a selectable header, so the processor can be
        # chosen and its banks / presets opened from here (Tk: the side chain node)
        items, page = gd.chain_page_items(chain, processors, curproc)
        entries = [separator(item.title) if item.separator else entry(item.title, header=item.header, data=item.data)
                   for item in items]
        self.pages.set_entries(entries)
        self._page_rows = [i for i, e in enumerate(entries) if not e["separator"]]
        self._built_chain = chain
        self._page = -1
        self._cell = -1
        if self._is_grid_pages():
            self.grid_pages.build(chain, processors, self.special_processor)
        if page is None:
            # No controller page (e.g. no audio levels on this device): empty slots
            self._page_zctrls = []
            for c in self.controllers:
                c.set_zctrl(None)
            self._set_widget(None)
            self.pageChanged.emit()
            self._report_page()
        else:
            self.setPage(page)

    @Property(bool, notify=processorsChanged)
    def isChain(self):
        return self.special_processor is None

    @Property(bool, notify=processorsChanged)
    def isMidi(self):
        chain = self.chain_manager.get_active_chain()
        return bool(self.special_processor is None and chain and chain.is_midi())

    @Property(bool, notify=processorsChanged)
    def hasAudioIn(self):
        """Audio input routing (as the Tk sidebar: chains with audio thru, not the main chain, and
        chains whose synth has audio inputs)"""
        chain = self.chain_manager.get_active_chain()
        return bool(self.special_processor is None and chain
                    and (chain.audio_thru and chain.zynmixer_proc and chain.zynmixer_proc.eng_code != "MR"
                         or chain.synth_takes_audio()))

    @Property(bool, notify=processorsChanged)
    def isAudio(self):
        chain = self.chain_manager.get_active_chain()
        return bool(self.special_processor is None and chain and chain.is_audio())

    @Property("QVariantList", notify=processorsChanged)
    def processors(self):
        current = self.ui.current_processor
        return [{"name": p.get_name() if hasattr(p, "get_name") else p.name,
                 "type": p.type or "", "current": p == current} for p in self._processors]

    # The chain as Tk's side chain draws it (zynthian_side_chain.build_graph): chain options, MIDI
    # input, chain controllers, the MIDI tools, the synth (or MIDI output), audio input, the audio
    # effects, audio output; kind sets the colour, link the line to the next node

    _NODE_SCREENS = {"chain_options": "chain_options", "midi_input": "midi_in", "midi_output": "midi_out",
                     "audio_in": "audio_in", "audio_out": "audio_out"}

    def _chain_nodes(self):
        chain = None if self.special_processor else self.chain_manager.get_active_chain()
        nodes = []
        if chain is None:
            return nodes

        def add(title, proc, slot=None):
            if not isinstance(proc, str):
                # the engine's second line (zynthian_engine.get_subtitle: Anton's preset)
                try:
                    subtitle = proc.engine.get_subtitle(proc) if proc.engine else ""
                except Exception:
                    subtitle = ""
                if subtitle:
                    title = f"{title}\n{subtitle}"
            ptype = proc if isinstance(proc, str) else proc.type
            nodes.append({"title": title, "proc": proc, "slot": slot,
                          "dst": ptype in ("chain_controllers", "MIDI Synth", "Audio Effect", "MIDI Tool", "Special",
                                           "midi_output", "audio_out"),
                          "src": ptype in ("chain_controllers", "MIDI Synth", "Audio Effect", "MIDI Tool", "Special",
                                           "Audio Generator", "midi_input", "audio_in")})

        add("Chain Options" + (f"\n{chain.title}" if chain.title else ""), "chain_options")
        if chain.is_midi():
            ch = f"CH#{chain.midi_chan + 1:02}" if chain.midi_chan is not None and chain.midi_chan < 16 else "CH#ALL"
            add(f"MIDI Input\n{ch}", "midi_input")
        zpages = gd.chain_zctrl_pages(chain)
        if zpages is not None and zpages.pages:
            # The chain controllers' pages (docs/chain-controller-pages.md)
            add("Chain\nControllers", "chain_controllers")
        for i, slot in enumerate(chain.midi_slots):
            for proc in slot:
                add(proc.get_name(), proc, ("midi", i))
        if _is_modulation(chain):
            # A modulation chain (docs/modulation.md "Modulation chains"): its modulators side by
            # side, then its strip (amount, hold), as the chain manager's column
            for i, slot in enumerate(chain.mod_slots):
                for proc in slot:
                    if proc is not chain.modulation_proc:
                        add(proc.get_name(), proc, ("mod", i))
            if chain.modulation_proc is not None:
                # (named as in the chain manager: the processor's own name is the chain's kind)
                add("Modulation Strip", chain.modulation_proc, ("mod", 0))
            return nodes
        if chain.synth_slots:
            if chain.audio_in and chain.synth_takes_audio():
                # A synth with audio inputs, once one is set: its audio input just before it
                # (docs/architecture.md "Synths with audio inputs")
                add("Audio Input", "audio_in")
            for i, slot in enumerate(chain.synth_slots):
                for proc in slot:
                    add(proc.get_name(), proc, ("synth", i))
        elif chain.is_midi():
            add("MIDI Output", "midi_output")
        if chain.audio_thru and chain.zynmixer_proc and chain.zynmixer_proc.eng_code != "MR":
            add("Audio Input", "audio_in")
        for i, slot in enumerate(chain.audio_slots):
            for proc in slot:
                add(proc.get_name(), proc, ("audio", i))
        if chain.is_audio():
            add("Audio Output", "audio_out")
        # Local modulators (docs/modulation.md "Local modulators"): after the chain's flow, as the
        # chain manager's column
        for i, slot in enumerate(getattr(chain, "mod_slots", None) or ()):
            for proc in slot:
                add(proc.get_name(), proc, ("mod", i))
        return nodes

    @Property("QVariantList", notify=processorsChanged)
    def chainNodes(self):
        nodes = self._chain_nodes()
        self._nodes = nodes
        out = []
        for i, n in enumerate(nodes):
            proc = n["proc"]
            nxt = nodes[i + 1] if i + 1 < len(nodes) else None
            if isinstance(proc, str):
                kind = {"midi_input": "midi", "midi_output": "midi", "chain_controllers": "midi",
                        "audio_in": "audio", "audio_out": "audio"}.get(proc, "other")
                bypassed = False
            else:
                kind = {"MIDI Input": "midi", "MIDI Output": "midi", "MIDI Tool": "midi", "MIDI Synth": "synth",
                        "Audio Generator": "synth", "Audio Input": "audio", "Audio Output": "audio",
                        "Audio Effect": "audio", "Special": "special",
                        "Modulator": "modulation"}.get(proc.type, "other")
                try:
                    bypassed = bool(proc.is_bypassed())
                except Exception:
                    bypassed = False
            # Line to the next node: two lines between parallel processors, one into a
            # destination, half of one out of a source
            if (nxt and not isinstance(proc, str) and not isinstance(nxt["proc"], str)
                    and proc.type == nxt["proc"].type and n["slot"] == nxt["slot"]):
                link = "parallel"
            elif n["src"]:
                link = "full" if nxt and nxt["dst"] else "half"
            else:
                link = ""
            out.append({"title": n["title"], "kind": kind, "link": link, "bypassed": bypassed,
                        "isProcessor": not isinstance(proc, str),
                        "screen": self._NODE_SCREENS.get(proc, "") if isinstance(proc, str) else ""})
        return out

    @Property(int, notify=pageChanged)
    def chainNode(self):
        """The selected side chain node: the chain controllers on a chain controller page, else
        the current processor"""
        nodes = getattr(self, "_nodes", None) or self._chain_nodes()
        entries = self.pages.entries
        kind = entries[self._page]["data"][0] if 0 <= self._page < len(entries) and entries[self._page]["data"] else None
        node = "chain_controllers" if kind == "chain" else None
        for i, n in enumerate(nodes):
            if node is not None and n["proc"] == node:
                return i
            if node is None and n["proc"] is self.ui.current_processor:
                return i
        return -1

    # The chain pane's items (ChainSidePane.qml; docs/modulation.md "The chain pane"): the chain's
    # nodes as chainNodes, and under each processor of an instrument chain its modulations (one
    # item per binding, "LFO 1 → Cutoff", collapsed to a count when there are many: the model's
    # pane_entries); a modulation chain's modulators with how many bindings they have

    def _graph(self):
        """The modulation graph (zyngui.zynthian_mod_graph), current with the manager's generation"""
        from zyngui import zynthian_mod_graph as mg
        manager = getattr(self.ui.state_manager, "modulation", None)
        gen = getattr(manager, "generation", None)
        if self._mod_graph is None or self._mod_graph.generation != gen or manager is None:
            self._mod_graph = mg.build_mod_graph(manager, self.chain_manager)
        return self._mod_graph

    def _drop_mod_graph(self):
        self._mod_graph = None

    def _poll_mod_graph(self):
        """At the tick: the pane's items again when the bindings changed"""
        manager = getattr(self.ui.state_manager, "modulation", None)
        if manager is None or self._mod_graph is None:
            return
        if self._mod_graph.generation != getattr(manager, "generation", None):
            self._mod_graph = None
            self.paneNodesChanged.emit()

    def _pane_items(self):
        """[(node index, None) or (node index, pane entry)]: each chain node, the modulations of a
        processor after it"""
        from zyngui import zynthian_mod_graph as mg
        nodes = getattr(self, "_nodes", None) or self._chain_nodes()
        self._nodes = nodes
        chain = None if self.special_processor else self.chain_manager.get_active_chain()
        modulation = _is_modulation(chain)
        graph = self._graph() if chain is not None else None
        items = []
        manager = getattr(self.ui.state_manager, "modulation", None)
        synth = chain.synth_slots[0][0] if chain is not None and getattr(chain, "synth_slots", None) \
            and chain.synth_slots[0] else None
        for i, n in enumerate(nodes):
            items.append((i, None))
            proc = n["proc"]
            if proc is synth and getattr(chain, "per_note", False) and hasattr(manager, "per_note_status"):
                # per-note modulation (docs/zynmod.md "Per-note modulation"): its state under the synth
                status = manager.per_note_status(chain)
                running = not status.startswith("not running")
                items.append((i, {"title": f"Per-note: {status}", "state": mg.STATE_ACTIVE if running
                                  else mg.STATE_REFUSED, "reason": "" if running else status, "sourceId": None,
                                  "edge": -1, "perNote": True}))
            if graph is None or modulation or isinstance(proc, str):
                continue
            for sub in mg.pane_entries(graph, proc.id):
                items.append((i, sub))
        return items

    @Property("QVariantList", notify=paneNodesChanged)
    def chainPaneNodes(self):
        """chainNodes with the processors' modulations: sub (an item of a processor's
        modulations), state (active, dormant, held, refused), reason"""
        from zyngui import zynthian_mod_graph as mg
        base = self.chainNodes
        items = self._pane_items()
        self._pane_nodes = items
        chain = None if self.special_processor else self.chain_manager.get_active_chain()
        # (the modulators' target counts: a modulation chain's, an instrument chain's local ones)
        graph = self._graph() if chain is not None and (_is_modulation(chain) or getattr(chain, "mod_slots", None)) \
            else None
        out = []
        for i, sub in items:
            if sub is None:
                node = dict(base[i], sub=False, state="", reason="")
                proc = self._nodes[i]["proc"]
                if graph is not None and not isinstance(proc, str) and getattr(proc, "type", None) == "Modulator" \
                        and proc is not chain.modulation_proc and "\n" not in node["title"]:
                    n = mg.modulator_counts(graph, proc.id)
                    voices = self._modulator_voices(proc)
                    if voices:
                        # (a per-voice modulator of a per-note chain)
                        node["title"] += f" \u00d7{voices}"
                    if n:
                        node["title"] += f"\n\u2192 {n} target{'s' if n > 1 else ''}"
                out.append(node)
                continue
            out.append({"title": sub["title"], "kind": "modulation", "link": "",
                        # (greyed: not active, or a per-voice target whose destination is "Off")
                        "bypassed": sub["state"] != mg.STATE_ACTIVE or bool(sub.get("off")),
                        "isProcessor": False, "screen": "",
                        "sub": True, "state": sub["state"], "reason": sub["reason"]})
        return out

    def _modulator_voices(self, proc):
        """A modulator's voices (a per-note chain's per-voice ZM modulator), 0: mono"""
        manager = getattr(self.ui.state_manager, "modulation", None)
        try:
            return int(manager.processor_voices(proc)) if manager is not None else 0
        except (AttributeError, TypeError):
            return 0

    @Property(int, notify=paneSelectionChanged)
    def chainPaneNode(self):
        """The selected item of chainPaneNodes (the chainNode)"""
        node = self.chainNode
        for j, (i, sub) in enumerate(self._pane_nodes or self._pane_items()):
            if sub is None and i == node:
                return j
        return -1

    def _pane_item(self, j):
        items = self._pane_nodes or self._pane_items()
        return items[j] if 0 <= j < len(items) else (None, None)

    @Slot(int)
    def paneNodeTapped(self, j):
        """A tap on an item of the chain pane: a node as nodeTapped; a modulation its modulator's
        page (the source processor's controller page in its modulation chain, a Lua Source's
        Lanes page), a collapsed one the matrix filtered to this chain"""
        i, sub = self._pane_item(j)
        if i is None:
            return
        if sub is None:
            self.nodeTapped(i)
            return
        if sub.get("perNote"):
            chain = self.chain_manager.get_active_chain()
            self._leave_control_pane()
            self.ui.show_screen("chain_options")
            self.ui.list_screens["chain_options"].show_per_note(chain)
            return
        if sub["sourceId"] is None:
            chain = self.chain_manager.get_active_chain()
            self._leave_control_pane()
            self.ui.show_modulation_matrix(chain.chain_id if chain is not None else None)
            return
        self.open_modulator(sub["sourceId"])

    @Slot(int)
    def paneNodeLongPressed(self, j):
        """A long press: a node as nodeLongPressed; a modulation its controller's detail view"""
        i, sub = self._pane_item(j)
        if i is None:
            return
        if sub is None:
            self.nodeLongPressed(i)
            return
        graph = self._graph()
        e = graph.edges[sub["edge"]] if 0 <= sub["edge"] < len(graph.edges) else None
        if e is not None and e.target.zctrl is not None:
            self._leave_control_pane()
            self.show_modulation(e.target.zctrl, source_id=e.source.id)

    def open_modulator(self, source_id):
        """The page of a source's modulator (zynthian_mod_graph.modulator_page): its processor's
        controller page, in its chain (a modulation chain), or its Lanes page (a Lua Source, in
        the Grid layout)"""
        from zyngui import zynthian_mod_graph as mg
        manager = getattr(self.ui.state_manager, "modulation", None)
        target = mg.modulator_page(manager, self.chain_manager, source_id)
        if target is None:
            self.ui.show_info("This modulator has no page (it isn't in a chain).")
            return False
        chain_id, proc, page = target
        self._leave_control_pane()
        self.ui.chain_control(chain_id, proc)
        if proc in self._processors:
            self.selectProcessor(self._processors.index(proc))
        if page == mg.PAGE_LANES and self._is_grid_pages():
            model = self.grid_pages.model
            lanes = next((n for n, p in enumerate(model.pages) if p.kind == em_page_lanes()), None)
            if lanes is not None:
                model.page_select(lanes)
        return True

    @Slot(int)
    def nodeTapped(self, i):
        """A tap on a side chain node (zynthian_side_chain.on_release): a processor's pages, a
        second tap its options; the other nodes open their screen (Tk: a subscreen)"""
        nodes = getattr(self, "_nodes", None) or self._chain_nodes()
        if not 0 <= i < len(nodes):
            return
        proc = nodes[i]["proc"]
        if self.ui.movingProcessor:
            self.ui.endMoveProcessor()
        if not (isinstance(proc, str) and proc in self._NODE_SCREENS):
            # (the daw layout: a menu in the control pane closes, the controllers come back; the
            # selected processor's tap only that, not its options)
            if self._leave_control_pane() and i == self.chainNode:
                return
        if proc == "chain_controllers":
            first = next((r for r, e in enumerate(self.pages.entries)
                          if not e["separator"] and e["data"][0] == "chain"), None)
            if first is not None:
                self.setPage(first)
        elif isinstance(proc, str):
            self.ui.openChainScreen(self._NODE_SCREENS[proc])
        elif i == self.chainNode:
            self.ui.show_screen("processor_options")
        else:
            self.selectProcessor(self._processors.index(proc) if proc in self._processors else -1)

    @Slot(int)
    def nodeLongPressed(self, i):
        """Long press on a processor node: move it (zynthian_side_chain.on_long_press). The daw
        layout's chain pane: its presets, in the control pane (a tap shows its options there: moving
        is one of them), opened from its options as their Presets entry does (the pane's
        breadcrumbs: Options > Bank > Preset)"""
        nodes = getattr(self, "_nodes", None) or self._chain_nodes()
        if 0 <= i < len(nodes) and not isinstance(nodes[i]["proc"], str):
            proc = nodes[i]["proc"]
            if getattr(self.ui, "_layout_mode", "keypad") == "daw":
                root = getattr(self.ui, "control_pane_root", None)
                in_options = self.ui.current_processor is proc and callable(root) and root() == "processor_options"
                if in_options and self.ui.current_screen in ("preset", "bank"):
                    return      # (its presets are shown already)
                if self.ui.current_processor is not proc:
                    # (another processor's menu shown: closed first, chain control rebuilt)
                    self._leave_control_pane()
                    if proc in self._processors:
                        self.selectProcessor(self._processors.index(proc))
                if not in_options:
                    self.ui.openChainScreen("processor_options")
                self.ui.cuia_bank_preset()
                return
            if proc in self._processors:
                self.selectProcessor(self._processors.index(proc))
            if self.chain_manager.can_move_processor(proc):
                self.ui.start_move_processor(proc, stay=True)

    # The chain pane (ChainSidePane.qml, the daw layout): the chains, the previous / next one. A
    # menu shown in the control pane (Chain Options, MIDI input, audio output of the chain shown)
    # closes first: chain control is shown again, then the chain changes, as the arrows do there

    @Property("QVariantList", notify=processorsChanged)
    def chains(self):
        """The chains in zynthian's order: name, chan (from 1; 0: none), colorIndex, current"""
        cm = self.chain_manager
        active = cm.get_active_chain()
        out = []
        for i, chain in enumerate(list(getattr(cm, "chains", {}).values())):
            name = ""
            for getter in ("get_title", "get_name"):
                try:
                    name = getattr(chain, getter)() or ""
                except Exception:
                    pass
                if name:
                    break
            chan = getattr(chain, "midi_chan", None)
            out.append({"name": name or f"Chain {chain.chain_id}",
                        "chan": chan + 1 if isinstance(chan, int) and chan < 16 else 0,
                        "colorIndex": i, "current": chain is active})
        return out

    def _leave_control_pane(self):
        """True when a menu was shown in the control pane (and is closed now)"""
        close = getattr(self.ui, "close_control_pane", None)
        return bool(close is not None and close())

    @Slot(int)
    def chainStep(self, step):
        """The previous (-1) / next (1) chain"""
        self._leave_control_pane()
        if step > 0:
            self.chain_manager.next_chain(step)
        elif step < 0:
            self.chain_manager.previous_chain(-step)

    @Slot(int)
    def selectChain(self, i):
        """The chain at index i of chains"""
        ids = list(getattr(self.chain_manager, "chains", {}))
        if 0 <= i < len(ids):
            self._leave_control_pane()
            self.chain_manager.set_active_chain_by_id(ids[i])

    @Property(str, notify=selectPathChanged)
    def selectPath(self):
        """The title as zynthian_gui_control.set_select_path: the processor's preset path (with
        the MIDI learn mode while learning), else the chain's title"""
        proc = self.ui.current_processor
        if proc is not None:
            if self._mode == "control" and self.midi_learning:
                kind = "GLOBAL" if self.midi_learning == MIDI_LEARNING_GLOBAL else "CHAIN"
                return f"{proc.get_basepath()}/{kind} Control MIDI-Learn"
            return proc.get_presetpath()
        chain = self.chain_manager.get_active_chain()
        return chain.get_title() if chain else ""

    @Property(QObject, constant=True)
    def pageModel(self):
        return self.pages

    @Property(int, notify=pageChanged)
    def page(self):
        return self._page

    @Property(QObject, constant=True)
    def c0(self):
        return self.controllers[0]

    @Property(QObject, constant=True)
    def c1(self):
        return self.controllers[1]

    @Property(QObject, constant=True)
    def c2(self):
        return self.controllers[2]

    @Property(QObject, constant=True)
    def c3(self):
        return self.controllers[3]

    def _on_empty_page(self):
        """The selected row is a processor without pages"""
        entries = self.pages.entries
        return 0 <= self._page < len(entries) and bool(entries[self._page]["data"]) \
            and entries[self._page]["data"][0] == "empty"

    @Slot(int)
    def pageTapped(self, index):
        """A tap on the page list: select the page; a tap on the selected row of a processor
        without pages opens its banks / presets"""
        if index == self._page and self._on_empty_page():
            self.ui.cuia_bank_preset()
        else:
            self.setPage(index)

    @Slot(int)
    def setPage(self, index):
        entries = self.pages.entries
        if not 0 <= index < len(entries) or entries[index]["separator"] or index == self._page:
            return
        self._page = index
        kind, proc, arg = entries[index]["data"]
        # The chain controller page shown (zctrl_pages.shown: chain control comes back to it),
        # None for others
        zpages = gd.chain_zctrl_pages(None if self.special_processor else self._built_chain)
        if zpages is not None:
            zpages.set_shown(arg[0] if kind == "chain" else None)
        if kind == "chain":
            # A chain controller page: its four controllers (no processor change)
            zctrls = arg[1]
        elif kind == "empty":
            # A processor without pages: selected, no controllers
            if proc != self.ui.current_processor and not self.special_processor:
                self.ui.set_current_processor(proc)
                self.processorsChanged.emit()
            zctrls = []
        else:
            if proc != self.ui.current_processor and not self.special_processor:
                self.ui.set_current_processor(proc)
                self.processorsChanged.emit()
            proc.set_current_screen_index(arg)
            title = entries[index]["title"]
            try:
                zctrls = proc.get_ctrl_screen(title)
            except Exception as e:
                logging.error(f"controller page '{title}': {e}")
                zctrls = []
        self._page_zctrls = list(zctrls)
        if self._is_grid_pages():
            # The Electra-like pages: the model shows the page and row of this screen, the four
            # controllers are the active row's encoder window
            self.grid_pages.follow_entry(entries[index]["data"])
            zctrls = self.grid_pages.encoder_zctrls()
        for i, c in enumerate(self.controllers):
            c.set_zctrl(zctrls[i] if i < len(zctrls) else None)
        # The selected cell: the page's first controller (until one is touched or turned)
        self._cell = next((i for i, z in enumerate(self._page_zctrls[:gd.CELLS_PER_PAGE]) if z is not None), -1)
        if self._is_grid_pages():
            sel = self.grid_pages.model.zctrl_at(self.grid_pages.model.selected)
            self._cell = self._page_zctrls.index(sel) if sel in self._page_zctrls[:gd.CELLS_PER_PAGE] else self._cell
        try:
            self._set_widget(proc if kind != "chain" else None, zctrls)
        except Exception as e:
            # The page stays selected (and reported) without its widget
            logging.exception(f"widget of page '{entries[index]['title']}': {e}")
            self._widget_type = ""
            self._custom_proc = None
            self._apply_widget_sidebar()
        self.pageChanged.emit()
        self._poke_grid_widget()
        self.ui.setup_zynpots(self)
        self._report_page()

    # The shared selection (zynthian_control_grid_data.shared_selection, docs/qt-control-grid.md):
    # the page, the selected cell and the grid's window are reported on every change, a driver's
    # requests are applied here (in the GUI thread)

    def _chain_id(self):
        chain = None if self.special_processor else self._built_chain
        return chain.chain_id if chain is not None else None

    @property
    def page_index(self):
        """The selected page's index among the pages (zynthian_control_grid_data.chain_pages), -1"""
        return self._page_rows.index(self._page) if self._page in self._page_rows else -1

    def _report_page(self):
        gd.shared_selection.report_page(self._chain_id(), self.page_index, self._cell)

    def report_grid_row(self):
        """The Grid layout's active row (shared_selection.report_grid_row): slot, page, row of
        its model, with the layout's name; layout "" without a Grid layout or before its pages
        are built"""
        m = self.grid_pages.model
        chain = self._chain_id()
        if self._is_grid_pages() and chain is not None and m.current_page is not None:
            gd.shared_selection.report_grid_row(chain, m.slot, m.page, m.row, self.reported_layout())
        else:
            gd.shared_selection.report_grid_row(chain, -1, -1, -1, "")

    def report_window(self):
        """The shared selection's window: none (no layout scrolls a grid of pages by rows; the
        Grid layout reports its row, report_grid_row)"""
        gd.shared_selection.report_window(self._chain_id(), 0, 0, "")

    @property
    def cell(self):
        """The selected cell: a slot (0-3) of the selected page, -1: none"""
        return self._cell

    def set_cell(self, slot):
        """A controller of the selected page touched or turned: the selected cell (Grid: slot
        is the controller slot, i.e. the encoder of the active row's window)"""
        if self._is_grid_pages():
            self.grid_pages.model.select_encoder(slot)
            z = self.controllers[slot].zctrl if 0 <= slot < len(self.controllers) else None
            if z is None or z not in self._page_zctrls[:gd.CELLS_PER_PAGE]:
                return
            slot = self._page_zctrls.index(z)
        if not 0 <= slot < len(self._page_zctrls) or self._page_zctrls[slot] is None or slot == self._cell:
            return
        self._cell = slot
        self._report_page()

    # The Grid layouts (zynqt/screens/control_grid_pages.py): the model's selections show a
    # zynthian screen here, its state changes set the four controllers

    def grid_pages_show_screen(self, slot, screen):
        """The model selected a slot's screen (slot: an GridSlot; screen: the processor's screen
        index, or the chain controllers' page): show it (the model follows in setPage)"""
        for row, e in enumerate(self.pages.entries):
            if e["separator"]:
                continue
            kind, proc, arg = e["data"]
            if slot.processor is None:
                if kind == "chain" and arg[0] == screen:
                    break
            elif proc is slot.processor and (kind == "empty" or (kind == "proc" and arg == screen)):
                break
        else:
            return
        self.setPage(row)

    def grid_pages_state_changed(self):
        """The Grid model's row, window, page or slot changed: the four controllers are the
        active row's encoder window"""
        if not self._is_grid_pages():
            return
        self.report_grid_row()
        changed = False
        for c, z in zip(self.controllers, self.grid_pages.encoder_zctrls()):
            if c.zctrl is not z:
                c.set_zctrl(z)
                changed = True
        if changed and self._shown:
            self.ui.setup_zynpots(self)

    def grid_selection_request(self, kind, chain, page, slot, first_row):
        """A request of the shared selection (any thread): applied in the GUI thread"""
        call = functools.partial(self._apply_selection_request, kind, chain, page, slot, first_row)
        gui = getattr(self.ui, "_gui", None)
        if gui is None:
            call()
        else:
            gui.run(call)

    # Screens that a driver's show request doesn't replace: menus, dialogs, text and file input
    _NO_DRIVER_SHOW = ("option", "file_selector")

    def grid_show_request(self, chain):
        """shared_selection.request_show (any thread): chain control of the active chain to the
        front, in the GUI thread"""
        gui = getattr(self.ui, "_gui", None)
        call = functools.partial(self._apply_show_request, chain)
        if gui is None:
            call()
        else:
            gui.run(call)

    def _apply_show_request(self, chain):
        """Show chain control for the active chain (chain: its chain_id), unless it is shown
        already (not for a special processor) or the screen is busy with something the user is
        doing: a menu, a dialog, the keyboard, the file selector, a move, the busy screen.
        Returns True if it switched"""
        ui = self.ui
        active = self.chain_manager.get_active_chain()
        if active is None or active.chain_id != chain:
            return False
        if self._shown and self.special_processor is None:
            return False
        if (getattr(ui, "current_screen", None) in self._NO_DRIVER_SHOW or getattr(ui, "_confirm_text", "")
                or getattr(ui, "_keyboard_action", None) is not None or getattr(ui, "_busy", False)
                or getattr(ui, "_moving_chain", False) or getattr(ui, "_moving_processor", None) is not None):
            return False
        ui.show_screen("chain_control")
        return True

    def grid_zctrl_request(self, chain, call):
        """A change of a chain's controller pages from a driver (shared_selection.request_zctrl_assign,
        any thread): applied in the GUI thread, the pages rebuilt when they are that chain's"""
        def run():
            call()
            if self._shown and self.special_processor is None and self._built_chain is chain:
                self._build()
        gui = getattr(self.ui, "_gui", None)
        if gui is None:
            run()
        else:
            gui.run(run)

    def _apply_selection_request(self, kind, chain, page, slot, first_row):
        """kind "page" (its first controller the cell), "cell" (page and slot), "open" (as a tap
        on the page's header: pageTapped), "window" (first_row) or "grid_row" (the Grid layout's
        row: slot, page of the slot, row in first_row) of the active chain (chain: its chain_id; others are dropped). Not shown, or
        built for another chain: the pages are built first (the chain's, as a consumer sees them)"""
        if self.special_processor is not None:
            return
        active = self.chain_manager.get_active_chain()
        if active is None or active.chain_id != chain:
            return
        if not self._shown or self._built_chain is not active:
            self._build()
        if kind == "window":
            # (no layout scrolls a grid of pages by rows any more: nothing to move)
            return
        if kind == "grid_row":
            # shared_selection.request_grid_row: page is the slot's page, slot the Grid model's
            # slot, first_row the row; only while a Grid layout is shown (else its model has no
            # pages: the consumer keeps its own row)
            if self._is_grid_pages():
                self.grid_pages.model.show_row(slot, page, first_row)
            return
        if not 0 <= page < len(self._page_rows):
            return
        if kind == "open":
            # As a tap on the page's header: select it, on the selected processor without pages
            # its banks / presets
            self.pageTapped(self._page_rows[page])
            return
        self.setPage(self._page_rows[page])
        if kind == "cell":
            self.set_cell(slot)

    def _set_widget(self, proc, zctrls=()):
        """The page's widget, as zynthian_gui_control: from the page's controllers (envelope,
        filter, audio file path), else the engine's own (audio player, clippy)"""
        self._setting_widget = True
        try:
            self._set_widget_type(proc, zctrls)
        finally:
            self._setting_widget = False
        self._tk_proc = proc if self._widget_type == "tk" else None
        self._apply_widget_sidebar()

    def _set_widget_type(self, proc, zctrls):
        # As zynthian_gui_control.show_widget (upstream 26efa5fdc): the processor's own widget
        # first, on every page; the page's generic widget (from its controllers' types: envelope,
        # filter, drawbar, audio file) only for a processor without one the Qt UI can show
        page_type, file_zctrl = wd.screen_type(zctrls) if proc else (None, None)
        if proc is not None:
            # Widget bundles can be added, removed or updated while running (Tk's show_widget)
            try:
                proc.engine.refresh_custom_gui()
            except Exception as e:
                logging.warning(f"Can't refresh the widget of {proc.engine.name}: {e}")
        # The custom GUI widget off (the processor options' "Custom GUI widget", a preference of
        # the engine shared with Tk, upstream 3c35bf307): only the page's generic widget
        wtype = self._custom_widget_type(proc) if proc is not None and self._custom_gui_allowed(proc) else None
        self._custom_proc = proc if wtype not in (None, "unsupported") else None
        unsupported = ""
        if wtype == "unsupported":
            # A zynthian widget the Qt UI has no view for (a user or external widget: Tk code):
            # the page's generic widget if it has one, else say so (the controllers stay)
            if page_type is not None:
                wtype = None
            else:
                unsupported = f"zynthian_widget_{wd.engine_widget(proc)}"
        if wtype is None:
            wtype = page_type
            if wtype == "drawbar":
                # LV2 drawbar controllers (Calf Organ)
                if self.drawbar_view.processor is not proc or self.drawbar_view.setbfree:
                    self.drawbar_view.set_processor(proc, False)
        elif wtype == "audio_file" and page_type != "audio_file":
            file_zctrl = None
        self._unsupported_widget = unsupported
        if wtype != "tk" and self.tk_view is not None:
            self.tk_view.hide()
        if wtype in ("envelope", "filter"):
            group = proc.get_group_zctrls(zctrls[0].group_symbol) if zctrls and zctrls[0] else list(zctrls)
            (self.envelope_view if wtype == "envelope" else self.filter_view).set_group(group)
        if wtype != "organelle":
            self.organelle_keys.reset()
        if wtype == "audio_file":
            self.audio_view.set_processor(proc, file_zctrl)
            if self._shown:
                self.audio_view.start()
        else:
            self.audio_view.stop()
        self._widget_type = wtype or ""

    @staticmethod
    def _custom_gui_allowed(proc):
        """The processor's own widget is used (engine.get_custom_gui_allow: on by default in the
        Qt UI, whose widget views scale; Tk turns it off by default on V4 layouts and small
        displays, upstream a1cd183d2, where the user can still turn it on)"""
        allow = getattr(proc.engine, "get_custom_gui_allow", None)
        try:
            return allow is None or bool(allow())
        except Exception as e:
            logging.warning(f"Can't get the custom GUI preference of {proc.engine.name}: {e}")
            return True

    def _custom_gui_fullscreen(self):
        """The shown widget is the processor's own and its engine's preference says fullscreen
        (engine.get_custom_gui_fullscreen, upstream edb6176c2)"""
        proc = self._custom_proc
        if proc is None or not self._widget_type:
            return False
        try:
            return bool(proc.engine.get_custom_gui_fullscreen())
        except Exception:
            return False

    @Property(bool, notify=pageChanged)
    def widgetFullscreen(self):
        """The processor's own widget uses the whole control area (the custom GUI's fullscreen
        option): no controller column (keypad layout), a shim widget over the page list or the
        Grid (placement overlay; the widget ⇄ controllers switch, or the shim's bar, still gets
        to the controllers), a Qt widget view over the whole page list instead of half of it
        (keypad layout; in the Grid layouts the Qt views keep their place). The kits' knobs keep
        their controllers"""
        return self._custom_gui_fullscreen()

    def _custom_widget_type(self, proc):
        """The widget type of a processor's own widget (its engine's custom widget, also a QML
        port on the widget shim), its view set up; "unsupported" for one the Qt UI can't show,
        None without one"""
        plugin = wd.plugin_widget(proc)
        if plugin == "setbfree":
            if self.drawbar_view.processor is not proc or not self.drawbar_view.setbfree:
                self.drawbar_view.set_processor(proc, True)
            return "drawbar"
        if plugin == "euclidseq":
            self.euclid_view.set_processor(proc)
            return "euclid"
        if plugin == "organelle":
            if self.organelle_view.processor is not proc:
                self.organelle_keys.reset()
            self.organelle_view.set_processor(proc)
            self.organelle_keys.selector = self.organelle_view.selector
            if not self.organelle_keys.selector:
                self.organelle_keys.set_select_mode(False)   # a preset without the selector
            elif self.organelle_keys.select_mode:
                self._organelle_select_mode(True)   # another page: the selector stays
            return "organelle"
        if plugin == "sooperlooper":
            if self.sl_view.processor is not proc:
                self.sl_view.set_processor(proc)
            return "sooperlooper"
        if plugin:
            if self.plugin_view.processor is not proc or self.plugin_view.name != plugin:
                self.plugin_view.set_processor(proc, plugin)
            return "plugin"
        gui = getattr(proc.engine, "custom_gui_fpath", None)
        if afd.engine_type(proc) != afd.ENG_NONE or (gui and gui.endswith("zynthian_widget_audio_file.py")):
            return "audio_file"
        if (self.tk_view is not None and (wd.engine_widget(proc) or getattr(self.tk_view, "has_port", lambda p: False)(proc))
                and self.tk_view.set_processor(proc)):
            # On the widget shim (also a manual QML port for a plugin without a widget)
            return "tk"
        if wd.engine_widget(proc):
            return "unsupported"
        return None

    @Property(str, notify=pageChanged)
    def widgetType(self):
        return self._widget_type

    @Property(QObject, constant=True)
    def tkView(self):
        """The widget shim's view (null without the shim)"""
        return self.tk_view

    @property
    def short_bold_cuias(self):
        """The CUIAs whose push switches the shown widget wants as short / bold pushes (Tk's
        zynthian_gui_control.short_bold_cuias: the widget's; ui._wants_short_bold)"""
        return self.tk_view.short_bold_cuias() if self._widget_type == "tk" else ()

    def widget_cuia(self, name, params):
        """A CUIA for the shown widget first (zynthian_gui_control.callable_ui_action: its
        cuia_<name>); True if it took it. Before it, UP/DOWN long (only screens that take short /
        bold pushes get them, ui._wants_short_bold): the chain's previous / next processor,
        stopping at the ends, whatever the widget (upstream 63d76a20a, move_processor)"""
        if name in ("arrow_up", "arrow_down") and params and str(params[0]).upper() == "L":
            return self.move_processor(-1 if name == "arrow_up" else 1)
        return self._widget_type == "tk" and self.tk_view.cuia(name, params)

    def move_processor(self, step):
        """The chain's next (step 1) or previous (-1) processor, stopping at the ends
        (zynthian_gui_control.move_processor); False without the current one in the chain"""
        procs = self._processors
        cur = self.ui.current_processor
        if cur not in procs:
            return False
        i = procs.index(cur) + step
        if 0 <= i < len(procs):
            self.selectProcessor(i)
        return True

    @Property(str, notify=pageChanged)
    def unsupportedWidget(self):
        """The module of a widget the Qt UI can't show (widgetType "unsupported")"""
        return self._unsupported_widget

    @Property(QObject, constant=True)
    def waveform(self):
        return self.audio_view

    @Property(QObject, constant=True)
    def envelope(self):
        return self.envelope_view

    @Property(QObject, constant=True)
    def filterView(self):
        return self.filter_view

    @Property(QObject, constant=True)
    def drawbarView(self):
        return self.drawbar_view

    @Property(QObject, constant=True)
    def pluginView(self):
        return self.plugin_view

    @Property(QObject, constant=True)
    def euclidView(self):
        return self.euclid_view

    @Property(QObject, constant=True)
    def organelleView(self):
        return self.organelle_view

    @Property(QObject, constant=True)
    def sooperLooperView(self):
        return self.sl_view

    @Slot(int)
    def selectProcessor(self, i):
        if 0 <= i < len(self._processors):
            proc = self._processors[i]
            for row, e in enumerate(self.pages.entries):
                if not e["separator"] and e["data"][0] in ("proc", "empty") and e["data"][1] == proc:
                    self.setPage(row + (proc.get_current_screen_index() if e["data"][0] == "proc" else 0))
                    return

    def select_mixer_processor(self, page=1):
        """The chain's mixer controls (zynthian_gui_control.select_mixer_processor): page
        number page of its audio mixer processor"""
        rows = [row for row, e in enumerate(self.pages.entries)
                if not e["separator"] and e["data"][0] == "proc"
                and getattr(e["data"][1], "eng_code", None) in ("MI", "MR")]
        if rows:
            self.setPage(rows[min(page, len(rows) - 1)])

    # Knobs, switches and keys, as zynthian_gui_chain_control + zynthian_gui_control

    @Property(bool, notify=modeChanged)
    def selectMode(self):
        return self._mode == "select"

    def set_mode(self, mode):
        if mode != self._mode:
            if mode == "select":
                self.exit_midi_learn()
            self._mode = mode
            self.modeChanged.emit()
            self.ui.setup_zynpots(self)

    def zynpot_steps(self):
        """The kit's encoder behaviour (ZynUI.setup_zynpots): in control mode by each knob's
        controller (zynthian_gui_controller.config), in select mode the page list (the select
        knob) and the processors (knob 2) one per detent"""
        if self._mode == "select":
            return {zynthian_gui_config.select_ctrl: list_step(len(self.pages.entries)), 2: STEP_FIXED}
        return {i: zctrl_step(c.zctrl) for i, c in enumerate(self.controllers[:4])}

    def _knob_controller(self, i):
        """The controller knob i turns, or None: slot i, as zynthian_gui_control (which draws it
        at the layout's ctrl_pos[i]; ctrl_order is not used there)"""
        return self.controllers[i] if 0 <= i < len(self.controllers) else None

    def _processor_step(self, step):
        """The chain's previous / next processor (Tk: the chain sidebar's cursor)"""
        procs = self._processors
        if not procs:
            return
        cur = self.ui.current_processor
        i = procs.index(cur) if cur in procs else 0
        i = max(0, min(len(procs) - 1, i + step))
        self.selectProcessor(i)

    def zynpot(self, i, d):
        """zynthian_gui_chain_control.zynpot_cb: in select mode knob 2 the processor, knob 3 the
        page; in control mode knob i its controller (learning it while MIDI learning). The
        widget first (the Organelle's menu select mode)"""
        if _mod(self).zynpot(i, d):
            # the modulation detail view
            return True
        if _mod(self).learn.active and self._mode == "control":
            # learning modulation: the knob's controller is the target
            c = self._knob_controller(i)
            if c is not None and c.zctrl is not None and _mod(self).target(c.zctrl):
                return True
        if self._widget_type == "organelle" and self.organelle_keys.zynpot(i, d):
            return True
        if self._widget_type == "tk" and self.tk_view.zynpot(i, d):
            return True
        if self._mode == "select":
            if i == 2 and self.isChain:
                self._processor_step(1 if d > 0 else -1)
            elif i == zynthian_gui_config.select_ctrl:
                self.move_page(1 if d > 0 else -1)
            return True
        if i >= len(self.controllers) and self._is_grid_pages():
            # An encoder row of 6 (ZYNPOT 4, 5): the active row's column i
            m = self.grid_pages.model
            if i < m.columns and self.grid_pages.pot_turn(m.row * m.columns + i, d, self.ui.zynpot_push_rotate(i)):
                # a widget's knob
                return True
            if i < m.columns:
                z = m.turn(m.row * m.columns + i, d, self.ui.zynpot_push_rotate(i))
                if z is not None:
                    m.select(m.row * m.columns + i)
                    self.zctrl_changed(z)
            return True
        c = self._knob_controller(i)
        if (c is None or c.zctrl is None) and self._is_grid_pages() and \
                self.grid_pages.encoder_turn(i, d, self.ui.zynpot_push_rotate(i)):
            # a widget's knob (an Electra preset's Lua widget in the active row's window)
            return True
        if c is not None and c.zctrl is not None:
            # (the slot's nudge makes it the selected cell)
            # Fine while the knob is pushed (push-rotate, kits: zynthian_gui_controller.zynpot_cb)
            c.nudge_fine(d, self.ui.zynpot_push_rotate(i))
            if self.midi_learning:
                self.midi_learn(c.index, self.midi_learning)
        return True

    def switch(self, i, t):
        """zynthian_gui_chain_control.switch (+ the control subscreen's): bold while MIDI
        learning the controller's options; 3 bold bank / preset; 0 short rotate the chains; 1
        bold the main menu; 2 in select mode the processor's select"""
        if t == "B" and self.midi_learning:
            c = self._knob_controller(i)
            if c is not None:
                c.options()
            return True
        # The widget next (zynthian_gui_control.switch): the Organelle's select mode and AUX
        if self._widget_type == "organelle" and self.organelle_keys.switch(i, t):
            return True
        if self._widget_type == "tk" and self.tk_view.switch(i, t):
            return True
        if context_button_switch(self, i, t):
            return True
        if t == "P":
            return False
        if i == 3 and t == "B":
            self.ui.cuia_bank_preset()
            return True
        if i == 0 and t == "S":
            if self.isChain:
                self.chain_manager.rotate_chain()
            return True
        if i == 1 and t == "B" and self.isChain:
            # zynthian_gui_chain_control; the special processors' screens (Tk's plain control
            # screen) take the default: the root
            self.ui.show_screen("main_menu")
            return True
        if i == 2 and self._mode == "select":
            self._processor_select(t)
            return True
        return False

    def _processor_select(self, t):
        """Select on the chain sidebar (zynthian_side_chain.switch_select): short the
        processor's options, bold move it (select again ends the move)"""
        proc = self.ui.current_processor
        if self.ui.movingProcessor:
            self.ui.endMoveProcessor()
            if t == "S":
                return
        if proc is None:
            return
        if t == "S":
            self.ui.show_screen("processor_options")
        elif t == "B":
            self.ui.start_move_processor(proc, stay=True)

    def switch_select(self, t="S"):
        """SELECT: short toggles control / select mode, bold the processor's options. In the
        Organelle's menu select mode the short press selects the menu entry (as switch 3)"""
        if t == "S" and self._widget_type == "organelle" and self.organelle_keys.select():
            return True
        if t == "S" and _mod(self).navigate("select"):
            # the modulation detail view: "Add Modulator"
            return True
        if t == "S":
            if self._mode == "select" and self._on_empty_page():
                # Nothing to control: its banks / presets instead
                self.ui.cuia_bank_preset()
                return True
            self.set_mode("select" if self._mode == "control" else "control")
            return True
        if t == "B":
            self.show_menu_processor()
            return True
        return False

    def show_menu_processor(self):
        # Not for the special processors (audio player, tempo, ALSA mixer: Tk's processor
        # options refuse them, build_view with id < -1)
        proc = self.ui.current_processor
        if proc is not None and getattr(proc, "id", 0) < -1:
            return
        self.ui.show_screen("processor_options")

    def show_menu(self):
        """MENU (zynthian_gui_chain_control.show_menu): in select mode the processor's options,
        else select mode. The daw layout (its OPT button): the processor's options at once; the
        chain pane, a toggle of its own, is the touch way to the chain there, select mode stays
        for SELECT and the knobs"""
        if self._mode == "select" or not self.isChain or getattr(self.ui, "_layout_mode", "keypad") == "daw":
            # (the special processors' screens are Tk's plain control screen: its menu)
            self.show_menu_processor()
        else:
            self.set_mode("select")

    def zynpot_push(self, i, on):
        """A V5 knob pushed down (on) / let go (zynqt.ui: cuia__zynpot_push): a momentary controller
        on knob i (a pad) is held while pushed (zctrl.press). True: pushed down and held (the push's
        switch actions are not run)."""
        held = self._pushed
        if not on:
            z = held.pop(i, None)
            if isinstance(z, tuple):
                # a knob push on a Lua Sources control with a switch callback: its release
                self.grid_pages.model.push_send(z, False)
            elif z is not None:
                z.press(False)
                self.zctrl_changed(z)
            return z is not None
        if self._mode != "control" or self.midi_learning or _mod(self).learn.active:
            return False
        if self._is_grid_pages():
            # The Grid layouts: a control whose script hears knob pushes (setSwitchCallback, an
            # Electra One Mini preset's push encoders) on knob i's place gets the push and its
            # release (no MIDI learn on that push)
            m = self.grid_pages.model
            pos = m.encoder_pos(i) if i < m.encoders else -1
            target = m.push_target(pos)
            if target is not None and m.momentary_at(pos) is None and m.push_send(target, True):
                held[i] = target
                return True
        c = self._knob_controller(i)
        z = c.zctrl if c is not None else None
        if z is None or not getattr(z, "is_momentary", False) or getattr(z, "readonly", False):
            return False
        if not z.press(True):
            return False
        held[i] = z
        self.zctrl_changed(z)
        return True

    def cuia_v5_zynpot_switch(self, params):
        """V5 knob pushes: in select mode 2 the processor's select, 3 SELECT; in control mode
        short MIDI learn of that controller (a file path: open it), bold / long its options"""
        try:
            i, t = int(params[0]), str(params[1]).upper()
        except (TypeError, ValueError, IndexError):
            return False
        # The widget first (zynthian_widget_organelle.cuia_v5_zynpot_switch: knob 4's push
        # selects in the menu select mode)
        if self._widget_type == "organelle" and self.organelle_keys.switch(i, t):
            return True
        if self._mode == "select":
            if i == 2:
                self._processor_select(t)
                return True
            if i == 3:
                self.switch_select(t)
                return True
            return False
        c = self._knob_controller(i)
        if t == "S":
            if c is not None and c.zctrl is not None and getattr(c.zctrl, "is_path", False):
                c.zctrl.nudge(0)
            else:
                self.toggle_midi_learn(c.index if c is not None else None)
            return True
        if t in ("B", "L"):
            if c is not None:
                c.options()
            return True
        return False

    def cuia_arrow_right(self, params=None):
        proc = self._sl_alt()
        if proc is not None:
            proc.engine.redo()   # SooperLooper in ALT mode
        else:
            self.navigate("right")
        return True

    def cuia_arrow_left(self, params=None):
        proc = self._sl_alt()
        if proc is not None:
            proc.engine.undo()   # SooperLooper in ALT mode
        else:
            self.navigate("left")
        return True

    def move_page(self, step):
        entries = self.pages.entries
        i = self._page + step
        while 0 <= i < len(entries) and entries[i]["separator"]:
            i += step
        if 0 <= i < len(entries):
            self.setPage(i)

    def navigate(self, what):
        """Arrows: up / down the page; left / right the processor in select mode, else the
        chain; SELECT as switch_select. The modulation detail view first (its bindings, "Add
        Modulator")"""
        if what != "select" and _mod(self).navigate(what):
            return
        if what in ("up", "down") and self._is_grid_pages() and self._mode == "control":
            # the Grid layouts: the active row (window by window), on to the next page and slot
            self.grid_pages.model.row_step(-1 if what == "up" else 1)
        elif what == "up":
            self.move_page(-1)
        elif what == "down":
            self.move_page(1)
        elif what in ("left", "right"):
            step = 1 if what == "right" else -1
            if self._mode == "select":
                self._processor_step(step)
            elif self.isChain:
                if step > 0:
                    self.chain_manager.next_chain()
                else:
                    self.chain_manager.previous_chain()
        elif what == "select":
            self.switch_select("S")
        elif what == "select_bold":
            self.switch_select("B")

    def back(self):
        """BACK: leave MIDI learn, close a detail page of the Grid layout, then select mode
        (zynthian_gui_chain_control.back_action)"""
        if self.midi_learning or self.note_learn:
            self.exit_midi_learn()
            return True
        if _mod(self).learn.active:
            _mod(self).stopLearn()
            return True
        if _mod(self).shown:
            _mod(self).close()
            return True
        if self._is_grid_pages() and self.grid_pages.close_detail():
            # an Anton source's detail page shows over the Grid page: closed (anton_detail_close)
            return True
        if self._mode == "select":
            self.set_mode("control")
            return True
        return False

    def can_back(self):
        """BACK does something here without leaving the screen (the daw bar's back button stays
        active without a screen to go back to): a detail page shows in the Grid layout"""
        return bool(self._shown and self._is_grid_pages() and self.grid_pages.model.detail is not None)

    # Transport keys (zynthian_gui_control passes them to its widget): the audio player / clippy
    # widget plays its file or clip; SooperLooper in ALT mode. Else the global transport.

    def _transport(self, action):
        if self._widget_type == "audio_file" and self.audio_view.processor is not None:
            v = self.audio_view
            return afd.transport(action, v.processor, v.eng_type, v.clip_info, self.ui.state_manager)
        if self._widget_type == "sooperlooper" and self.ui.alt_mode and self.sl_view.processor is not None:
            proc = self.sl_view.processor
            return sld.alt_transport(action, proc, proc.engine.get_monitors_dict() or {})
        return False

    def _sl_alt(self):
        """The SooperLooper processor while its widget is shown in ALT mode, else None"""
        if self._widget_type == "sooperlooper" and self.ui.alt_mode:
            return self.sl_view.processor
        return None

    # SooperLooper in ALT mode (zynthian_widget_sooperlooper): up/down the previous/next loop,
    # left/right undo/redo, program change 5-8 replace, substitute, insert, add a loop

    def cuia_arrow_up(self, params=None):
        proc = self._sl_alt()
        if proc is not None:
            proc.engine.prev_loop()
            return True
        return self._widget_type == "organelle" and self.organelle_keys.arrow(-1)

    def cuia_arrow_down(self, params=None):
        proc = self._sl_alt()
        if proc is not None:
            proc.engine.next_loop()
            return True
        return self._widget_type == "organelle" and self.organelle_keys.arrow(1)

    # Organelle (OrganelleKeys)

    def _organelle_select_mode(self, on):
        """The Organelle's menu select mode: knob 4 shows "Select" instead of its controller (Tk)"""
        if on:
            if self._organelle_selector is None:
                self._organelle_selector = zynthian_controller(None, "Select", {"labels": ["<>"]})
            self.controllers[3].set_zctrl(self._organelle_selector)
        else:
            zctrls = self._page_zctrls
            self.controllers[3].set_zctrl(zctrls[3] if len(zctrls) > 3 else None)
        self.organelle_view.set_select_mode(on)

    def _autolong(self, on):
        if on:
            self.ui.zynswitch_enable_autolong()
        else:
            self.ui.zynswitch_disable_autolong()

    def update_wsleds(self, leds):
        """The keypad LEDs of the widget (zynthian_gui_control.update_wsleds: the Organelle's F3
        select mode, blinking while on, and F4 AUX, green while held). KeypadLeds calls it; the
        Qt UI drives no kit LEDs (V5, Z2) yet"""
        if self._widget_type == "organelle":
            self.organelle_keys.update_wsleds(self.ui.keypad_leds, leds)

    def fkey_labels(self):
        """The keypad's F-key labels for the keys switch() takes (KeypadLeds.functionLabels): the
        Organelle's F3 (menu select mode) and F4 (AUX)"""
        if self._widget_type == "organelle":
            return self.organelle_keys.labels()
        buttons = context_buttons(self)
        if buttons:
            labels = self.grid_pages.button_labels()
            return {sw: labels[n] for sw, n in buttons.items()}
        return {}

    # The view buttons' glyphs (ForkAwesome): what a tap switches to; the chain pane's toggle
    GLYPH_CONTROLLERS = "\uf1de"    # sliders
    GLYPH_WIDGET = "\uf1fe"         # area-chart
    GLYPH_PANE = "\uf0db"           # columns
    GLYPH_EASE = "\uf00a"           # th (a grid of keys)

    # The daw layout's chain pane: shown / hidden by its toggle

    @Property(bool, notify=chainPaneChanged)
    def chainPaneShown(self):
        return self._chain_pane

    @Slot()
    def toggleChainPane(self):
        self.set_chain_pane(not self._chain_pane)

    def set_chain_pane(self, shown, save=True):
        shown = bool(shown)
        if shown != self._chain_pane:
            self._chain_pane = shown
            self.chainPaneChanged.emit()
        if save:
            try:
                import zynconf
                zynconf.save_config({CHAIN_PANE_VAR: "on" if shown else "off"})
            except Exception as e:
                logging.warning(f"Can't save the chain pane setting: {e}")

    def view_button(self):
        """The top bar's view buttons (zynqt.bar_actions, daw layout): the chain pane's toggle (a
        chain, not a special processor's screen; lit while shown), then the page's third-party
        widget (on the widget shim: widgetType "tk") or the controllers, as the shim's bars do
        (its toggleCollapsed): none without such a widget, or while select mode hides it"""
        buttons = []
        if self.isChain:
            buttons.append({"id": "pane", "glyph": self.GLYPH_PANE, "lit": self._chain_pane,
                            "title": "Hide the chain pane" if self._chain_pane else "Show the chain pane",
                            "tap": self.toggleChainPane})
        ease = getattr(getattr(self, "ui", None), "ease_view", None)
        if self.isChain and ease is not None and ease.offered():
            # (zynqt/ease_view.py: the chain's ease-mpe view or the zynthian view, remembered per chain)
            shown = ease.shown
            buttons.append({"id": "ease", "glyph": self.GLYPH_EASE, "lit": shown,
                            "title": "Show the zynthian view" if shown else "Show the ease-mpe view",
                            "tap": ease.toggle})
            if shown:
                return buttons
        v = self.tk_view
        if v is None or self._widget_type != "tk" or not getattr(v, "active", False):
            return buttons
        if self.selectMode and getattr(v, "hideOnSelect", False):
            return buttons
        collapsed = bool(getattr(v, "collapsed", False))
        buttons.append({"id": "view", "glyph": self.GLYPH_WIDGET if collapsed else self.GLYPH_CONTROLLERS,
                        "title": "Show widget" if collapsed else "Show controllers",
                        "tap": v.toggleCollapsed})
        return buttons

    def cuia_program_change(self, params=None):
        proc = self._sl_alt()
        if proc is None:
            return False
        if params:
            sld.alt_program_change(proc, int(params[0]))
        return True

    def cuia_toggle_record(self, params=None):
        return self._transport("record")

    def cuia_stop(self, params=None):
        return self._transport("stop")

    def cuia_play(self, params=None):
        return self._transport("play")

    def cuia_toggle_play(self, params=None):
        return self._transport("toggle_play")

    # MIDI learn (zynthian_gui_control; the learning itself is in the state / chain managers)

    def refresh_bindings(self):
        for c in self.controllers:
            c.changed.emit()
        if self._layout != LAYOUT_V5:
            for c in self.grid_pages.cells:
                if c.zctrl is not None:
                    c.changed.emit()

    def _is_key_range(self):
        return getattr(self.special_processor, "zmop_index", None) is not None and \
            hasattr(self.special_processor, "low")

    @Property(str, notify=learnChanged)
    def learnMode(self):
        """MIDI learn as a mode for the theme (the enterprise frame's colour): "chain", "global"
        or "" (not learning; the note range learning counts as chain)"""
        if _mod(self).learn.active:
            return "modulation"
        if self.note_learn or self.midi_learning == MIDI_LEARNING_CHAIN:
            return "chain"
        return "global" if self.midi_learning == MIDI_LEARNING_GLOBAL else ""

    @Property(str, notify=learnChanged)
    def learnText(self):
        if _mod(self).learn.active:
            return _mod(self).learnText
        if self.note_learn:
            return "Learning the note range: play the lowest and the highest note"
        if not self.midi_learning:
            return ""
        how = "Global" if self.midi_learning == MIDI_LEARNING_GLOBAL else "Chain"
        if self.learn_preselect or self.ui.state_manager.get_midi_learn_zctrl() is None:
            return f"{how} MIDI learn: touch a control"
        return f"{how} MIDI learn: move a control on your MIDI device"

    def _set_learning(self, mode, preselect):
        self.midi_learning = mode
        self.learn_preselect = preselect
        self.refresh_bindings()
        self.learnChanged.emit()

    def enter_midi_learn(self, mode=MIDI_LEARNING_CHAIN, preselect=True):
        if mode > MIDI_LEARNING_DISABLED:
            _mod(self).stopLearn()
            self._set_learning(mode, preselect)

    @Slot()
    def stopLearn(self):
        self.exit_midi_learn()
        _mod(self).stopLearn()

    @Slot()
    def toggleLearn(self):
        self.toggle_midi_learn()

    def exit_midi_learn(self):
        if self.note_learn:
            self.note_learn = 0
            self.ui.state_manager.set_midi_learn(False)
            self.learnChanged.emit()
        if self.midi_learning:
            self.ui.state_manager.disable_learn_cc()
            self._set_learning(MIDI_LEARNING_DISABLED, False)

    def toggle_midi_learn(self, i=None):
        """CUIA TOGGLE_MIDI_LEARN: off -> chain -> global -> off (processors without a chain, e.g.
        the ALSA mixer, tempo, audio2midi and the audio player, start global, as
        zynthian_gui_control since upstream 8a24339c); with a controller slot, learn that one. On
        the key range page: learn the note range"""
        if self._is_key_range():
            if self.note_learn:
                self.exit_midi_learn()
            else:
                self.note_learn = -1
                self.ui.state_manager.set_midi_learn(True)
                self.learnChanged.emit()
            return
        # A chain binding needs a chain: _midi_cc binds nothing in chain mode without one
        proc = self.special_processor
        default = MIDI_LEARNING_GLOBAL if proc is not None and getattr(proc, "chain_id", None) is None \
            else MIDI_LEARNING_CHAIN
        if i is not None:
            zctrl = self.controllers[i].zctrl if 0 <= i < 4 else None
            if zctrl is None:
                self.exit_midi_learn()
                return
            if zctrl != self.ui.state_manager.get_midi_learn_zctrl():
                self.midi_learn(i, self.midi_learning or default)
                return
        if self.midi_learning == MIDI_LEARNING_CHAIN:
            self._set_learning(MIDI_LEARNING_GLOBAL, i is None and self.learn_preselect)
        elif self.midi_learning == MIDI_LEARNING_GLOBAL:
            self.exit_midi_learn()
        else:
            self.enter_midi_learn(default, i is None)

    def midi_learn(self, i, mode=MIDI_LEARNING_CHAIN):
        zctrl = self.controllers[i].zctrl if 0 <= i < 4 else None
        if zctrl is not None and mode > MIDI_LEARNING_DISABLED:
            self.ui.state_manager.enable_learn_cc(zctrl)
            self.enter_midi_learn(mode, False)

    def _midi_cc(self, izmip, chan, num, val):
        """A CC while learning a controller: bind it (zynthian_gui_control.midi_learn_bind)"""
        if _mod(self).learn.active:
            # learning modulation: the CC as source
            _mod(self).midi_cc(izmip, chan, num, val)
            return
        zctrl = self.ui.state_manager.get_midi_learn_zctrl()
        if not self.midi_learning or zctrl is None or num >= 120:
            return
        proc = zctrl.processor
        # Also a global controller without processor (upstream bff98251)
        self.chain_manager.clear_zctrl_midi_binding(zctrl)
        if self.midi_learning == MIDI_LEARNING_GLOBAL:
            self.chain_manager.add_midi_binding(zctrl, num, chan, izmip)
            self.chain_manager.enable_automate_zctrl(zctrl)
        elif proc is not None and proc.chain_id is not None:
            self.chain_manager.add_midi_binding(zctrl, num, chan, izmip, proc.chain_id)
            self.chain_manager.enable_automate_zctrl(zctrl)
        self.exit_midi_learn()

    def _midi_note_on(self, izmip, chan, note, vel):
        """A note while learning the key range page's note range"""
        if not self.note_learn or not self._is_key_range():
            return
        p = self.special_processor
        self.note_learn, low, high, done = note_range_learn(self.note_learn, note, p.low.value, p.high.value)
        if low != p.low.value:
            p.low.set_value(low)
        if high != p.high.value:
            p.high.set_value(high)
        for c in self.controllers:
            c.refresh(True)
        if done:
            self.exit_midi_learn()

    # Modulation (zynqt/screens/modulation.py): the learn modulation mode, the detail view

    @property
    def mod_learning(self):
        return self.mod.learn.active

    @Property(QObject, constant=True)
    def modulation(self):
        return self.mod

    @Slot()
    def learnModulation(self):
        """Learn modulation (from the MIDI learn banner, LEARN_MODULATION): touch a control, then
        move a source or pick one; again: stop"""
        if _mod(self).learn.active:
            _mod(self).stopLearn()
        else:
            _mod(self).start_learn()

    def cuia_learn_modulation(self, params=None):
        if self._mode == "select":
            self.set_mode("control")
        self.learnModulation()
        return True

    def show_modulation(self, zctrl, source_id=None, on_close=None):
        """The detail view of a controller (its modulation, MIDI learn); source_id: its binding of
        that source selected; on_close: called when the user closes it (the modulation matrix)"""
        self.exit_midi_learn()
        _mod(self).open(zctrl, source_id=source_id, on_close=on_close)

    def midi_unlearn_action(self):
        """Clean the MIDI learn of all controllers of the current processor (confirmed)"""
        proc = self.ui.current_processor
        if proc is None:
            return
        question = f"Do you want to clean MIDI-learn for ALL controls in {proc.get_name()}"
        if proc.midi_chan is not None and 0 <= proc.midi_chan < 16:
            question += f" on MIDI channel {proc.midi_chan + 1}"

        def clean():
            self.chain_manager.clean_midi_binding(proc)
            self.refresh_bindings()
        self.ui.confirm(question + "?", clean)

    def midi_restore_defaults_action(self):
        """Restore the engine's default MIDI bindings of all controllers of the current processor
        (confirmed; zynthian_gui_control.midi_restore_defaults_action)"""
        proc = self.ui.current_processor
        if proc is None:
            return

        def restore():
            self.chain_manager.restore_default_midi_binding(proc)
            self.refresh_bindings()
        self.ui.confirm(f"Do you want to restore default MIDI-learn for ALL controls in {proc.get_name()}?", restore)
