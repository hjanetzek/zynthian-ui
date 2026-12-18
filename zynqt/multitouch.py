"""Multitouch (docs/qt-touch.md): whether the screen takes several fingers at once (chords on a
widget's keys, a fader held while another is moved, a pinch, COPY held while pads are tapped). Many
kits' screens can't (resistive, single-touch), nor can a mouse; then the UI offers single-touch
ways for what needs two fingers. Admin > Screen > Multitouch, saved as ZYNTHIAN_UI_MULTITOUCH:
"auto" (empty, the default: detected from the input devices), "on" or "off".

Detection (auto): a touchscreen that reports more than one touch point. Two sources:
- the kernel's input devices (/proc/bus/input/devices, Linux): a touchscreen as udev tells one
  (udev's input_id rules: absolute X / Y, INPUT_PROP_DIRECT or BTN_TOUCH; not a pen, not a
  touchpad, not an absolute mouse such as QEMU's tablets: mouse buttons without MT axes); multitouch if it has ABS_MT_SLOT
  (protocol B, slots for fingers) or ABS_MT_POSITION_X (protocol A), single-touch otherwise (a
  resistive screen: ads7846, ...);
- Qt's input devices (QInputDevice.devices(): type TouchScreen, maximumPoints). Under Wayland
  Qt doesn't know the count (it reports 10 for every touchscreen), on xcb (XInput2) and eglfs it
  does.
The kernel's word counts when it lists a touchscreen (Wayland, eglfs, X11 on the device); Qt's
when it lists none (a nested or remote session, other systems). No touchscreen: off (a mouse)."""

import logging
import os

VAR = "ZYNTHIAN_UI_MULTITOUCH"
MODES = {"auto": "Auto", "on": "On", "off": "Off"}
DEFAULT = "auto"
PROC_DEVICES = "/proc/bus/input/devices"

# linux/input-event-codes.h
INPUT_PROP_POINTER = 0x00
INPUT_PROP_DIRECT = 0x01
BTN_LEFT = 0x110
BTN_TOOL_PEN = 0x140
BTN_TOOL_FINGER = 0x145
BTN_TOUCH = 0x14a
ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2f
ABS_MT_POSITION_X = 0x35


def parse(value):
    """The mode of a setting: "on" / "off" (also 1 / 0, yes / no, true / false), else auto"""
    text = str(value if value is not None else "").strip().lower()
    if text in ("on", "1", "yes", "true"):
        return "on"
    if text in ("off", "0", "no", "false"):
        return "off"
    return DEFAULT


def configured(environ=None):
    return parse((environ if environ is not None else os.environ).get(VAR, ""))


def setting_value(mode):
    """What is saved: "" for auto, else the mode"""
    mode = parse(mode)
    return "" if mode == DEFAULT else mode


def resolve(mode, detected):
    """The state the UI works with: on / off as set, auto as detected"""
    mode = parse(mode)
    return detected if mode == DEFAULT else mode == "on"


# The kernel's input devices

def _bits(text, width=None):
    """A /proc/bus/input/devices bitmap ("B: ABS=673800001000003": hex words, the highest first,
    each one of the kernel's longs) as an int; width: the kernel's long in bits (None: from
    uname, so a 32-bit userland on a 64-bit kernel reads it right)"""
    if width is None:
        width = 64 if "64" in os.uname().machine else 32
    value = 0
    for w in text.split():
        value = (value << width) | int(w, 16)
    return value


def kernel_touchscreens(text=None, width=None):
    """The direct-touch devices of /proc/bus/input/devices (text: its content, None reads it):
    [(name, multitouch)], None when it can't be read (not Linux, no /proc)"""
    if text is None:
        try:
            with open(PROC_DEVICES) as f:
                text = f.read()
        except OSError:
            return None
    found = []
    for block in text.split("\n\n"):
        name, props, absbits, keys = "", 0, 0, 0
        for line in block.splitlines():
            if line.startswith("N: Name="):
                name = line[8:].strip().strip('"')
            elif line.startswith("B: PROP="):
                props = _bits(line[8:], width)
            elif line.startswith("B: ABS="):
                absbits = _bits(line[7:], width)
            elif line.startswith("B: KEY="):
                keys = _bits(line[7:], width)
        if props >> INPUT_PROP_POINTER & 1:
            continue
        multi = bool(absbits >> ABS_MT_SLOT & 1 or absbits >> ABS_MT_POSITION_X & 1)
        if not (absbits >> ABS_X & 1 and absbits >> ABS_Y & 1) and not multi:
            continue
        # as udev's input_id: a pen is a tablet, a finger without DIRECT a touchpad, mouse
        # buttons without MT axes an absolute mouse (QEMU's / VMware's tablet), then BTN_TOUCH
        # or DIRECT a touchscreen
        direct = props >> INPUT_PROP_DIRECT & 1
        if keys >> BTN_TOOL_PEN & 1:
            continue
        if keys >> BTN_TOOL_FINGER & 1 and not direct:
            continue
        if not multi and keys >> BTN_LEFT & 1:
            continue
        if not (direct or keys >> BTN_TOUCH & 1):
            continue
        found.append((name, multi))
    return found


# Qt's input devices

def qt_touchscreens(devices=None):
    """Qt's touchscreens [(name, maximumPoints)] (devices: QInputDevice-like objects, None:
    QInputDevice.devices(), which needs the QGuiApplication)"""
    if devices is None:
        try:
            from PySide6.QtGui import QInputDevice
            devices = QInputDevice.devices()
        except Exception as e:
            logging.debug(f"No Qt input devices: {e}")
            return []
    try:
        from PySide6.QtGui import QInputDevice
        touch = QInputDevice.DeviceType.TouchScreen
    except Exception:
        touch = "TouchScreen"
    found = []
    for d in devices:
        try:
            if d.type() != touch:
                continue
            points = d.maximumPoints() if hasattr(d, "maximumPoints") else 1
            found.append((d.name(), int(points)))
        except Exception:
            continue
    return found


def detect(kernel=None, qt=None, platform=None):
    """(multitouch, why): kernel / qt as kernel_touchscreens() / qt_touchscreens() give them
    (None: asked now); platform: Qt's platform name (for the log)"""
    if kernel is None:
        kernel = kernel_touchscreens()
    if qt is None:
        qt = qt_touchscreens()
    where = f" ({platform})" if platform else ""
    if kernel:
        multi = [n for n, m in kernel if m]
        if multi:
            return True, f"multitouch screen {', '.join(multi)}"
        return False, f"single-touch screen {', '.join(n for n, _ in kernel)}"
    if qt:
        multi = [f"{n} ({p} points)" for n, p in qt if p > 1]
        if multi:
            return True, f"Qt{where}: touchscreen {', '.join(multi)}"
        return False, f"Qt{where}: single-touch screen {', '.join(n for n, _ in qt)}"
    return False, "no touchscreen" + ("" if kernel is None else " (kernel)") + where


# The state the UI works with (ZynUI sets it; Python code without the UI asks it here)

_current = True


def current():
    """True: several fingers at once (the default without a UI, e.g. in tests)"""
    return _current


def set_current(value):
    global _current
    _current = bool(value)
