"""The finger size's factor (docs/qt-theming.md "Finger size"): the themes size touch targets in
physical mm (Theme.fingerPx: fingerMm from the screen's pixels per mm); Admin > Touch Size scales
that for the user (larger fingers, gloves, a stylus), as a percentage saved as
ZYNTHIAN_UI_TOUCH_SIZE (empty: 100). Independent of the screen scaling (zyngui.zynthian_ui_scale),
which zooms the content: the finger size stays physical."""

import os

VAR = "ZYNTHIAN_UI_TOUCH_SIZE"
STEPS = (70, 80, 90, 100, 110, 125, 150, 175, 200)
DEFAULT = 100
MIN = STEPS[0]
MAX = STEPS[-1]


def clamp(percent):
    return max(MIN, min(MAX, int(round(percent))))


def parse(value):
    """The percentage of a setting: "" / None / unreadable 100; "125" or "125%" 125; a factor
    ("1.25", below 10) 125; clamped to MIN..MAX"""
    text = str(value if value is not None else "").strip().lower().rstrip("%").strip()
    try:
        number = float(text)
    except ValueError:
        return DEFAULT
    if number <= 0:
        return DEFAULT
    if number < 10:
        number *= 100
    return clamp(number)


def configured(environ=None):
    return parse((environ if environ is not None else os.environ).get(VAR, ""))


def setting_value(percent):
    """What is saved: "" for the default, else the number"""
    percent = clamp(percent)
    return "" if percent == DEFAULT else str(percent)


def factor(percent):
    return clamp(percent) / 100
