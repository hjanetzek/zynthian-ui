"""Computer keyboard bindings (zynthian_main.cb_keybinding): keys -> CUIAs, from the key binding
configuration that webconf's "UI > Keyboard Binding" page edits (zyngui.zynthian_gui_keybinding,
<config dir>/keybinding.json, Tk's defaults without it).

The map is keyed by X11 keycode (evdev code + 8) and X11 modifier bits (shift 1, caps lock 2,
ctrl 4, alt 8, num lock 16, super 64, altgr 128): what QKeyEvent.nativeScanCode() and
nativeModifiers() give on Wayland and X11. As in the Tk UI, ZYNSWITCH / ZYNPOT bindings send
press and release ("i,P" / "i,R"; "...,T" toggles on each press), the others run on press, also
repeated while the key is held.

Screen scaling keys, as a browser's zoom, by the key's character (any keyboard layout, the keypad's
too): Ctrl+Plus (or Ctrl+=) UI_SCALE_UP, Ctrl+Minus UI_SCALE_DOWN, Ctrl+0 UI_SCALE_RESET; a binding
of the user's own for the same key and modifiers wins.
"""

import logging

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QWindow

from zyngui import zynthian_gui_keybinding

# Modifier bits of the binding map, for keys without native modifiers (other platforms)
_QT_MODIFIERS = ((Qt.ShiftModifier, 1), (Qt.ControlModifier, 4), (Qt.AltModifier, 8),
                 (Qt.MetaModifier, 64))

# Screen scaling keys with Ctrl (Shift allowed: "+" is Shift+= on many layouts)
SCALE_KEYS = {Qt.Key_Plus: "UI_SCALE_UP", Qt.Key_Equal: "UI_SCALE_UP", Qt.Key_Minus: "UI_SCALE_DOWN",
              Qt.Key_0: "UI_SCALE_RESET"}


def scale_key_action(key, qt_modifiers):
    """The screen scaling CUIA of a key (Qt key code, Qt modifiers), or None: Ctrl, maybe Shift and
    the keypad, nothing else"""
    mods = Qt.KeyboardModifier(qt_modifiers) & ~(Qt.ShiftModifier | Qt.KeypadModifier)
    if mods != Qt.ControlModifier:
        return None
    return SCALE_KEYS.get(key)


def bound_exactly(keycode, modifiers):
    """A binding of exactly this key and modifiers (not the key's binding without modifiers that
    get_key_action falls back to)"""
    mask = 253 if keycode in (63, 77, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 104, 106) else 239
    return getattr(zynthian_gui_keybinding, "binding_map", {}).get(f"{keycode},{modifiers & mask}")


class KeyBindingFilter(QObject):

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.toggles = {}   # keycode -> state of a ",T" binding

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.KeyPress, QEvent.KeyRelease):
            return False
        # The application filter sees a key event once per receiver (the window, then the item
        # it is passed on to): handle it at the window only
        if not isinstance(obj, QWindow):
            return False
        if self.ui.keyboardShown:
            return False    # typing into the on-screen keyboard's text field
        keycode = event.nativeScanCode()
        modifiers = event.nativeModifiers()
        if not modifiers:
            mods = event.modifiers()
            modifiers = sum(bit for flag, bit in _QT_MODIFIERS if mods & flag)
        scale = scale_key_action(event.key(), event.modifiers())
        if scale and not (keycode and bound_exactly(keycode, modifiers)):
            cuia = scale
        elif keycode:
            cuia = zynthian_gui_keybinding.get_key_action(keycode, modifiers)
        else:
            return False
        if not cuia:
            return False
        press = kind == QEvent.KeyPress
        queue = self.ui.cuia_queue
        if cuia.lower().startswith("zyn"):
            # Switch / encoder emulation: press and release, no auto repeat
            if event.isAutoRepeat():
                return True
            if cuia.endswith(",T"):
                if press:
                    state = self.toggles[keycode] = not self.toggles.get(keycode, False)
                    queue.put_nowait(cuia[:-1] + ("P" if state else "R"))
            else:
                queue.put_nowait(cuia + (",P" if press else ",R"))
        elif press:
            queue.put_nowait(cuia)
        logging.debug(f"key {keycode} mod {modifiers} -> {cuia} ({'press' if press else 'release'})")
        return True


def load_bindings():
    zynthian_gui_keybinding.load()
