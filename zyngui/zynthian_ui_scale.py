# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Screen scaling: a factor on top of the screen's own scale (the compositor's output scale, Qt's
# device pixel ratio), as a percentage. Admin > Screen Scaling saves it (ZYNTHIAN_UI_SCREEN_SCALE);
# the Qt UI applies it at once and lets the user change it for a while with keys and CUIAs
# (UI_SCALE_UP / UI_SCALE_DOWN / UI_SCALE_RESET); the Tk UI applies it at its start, to the font
# size. UI-independent: no Tk, no Qt.
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

import os

VAR = "ZYNTHIAN_UI_SCREEN_SCALE"

# The steps the keys go through and Admin offers (percent): the usual output scales and their
# ratios (67 = 1 / 1.5, 133 = 2 / 1.5: the Duet at scale 2 or 1 while it runs at 1.5)
STEPS = (50, 67, 75, 80, 90, 100, 110, 125, 133, 150, 175, 200)
DEFAULT = 100
MIN = STEPS[0]
MAX = STEPS[-1]


def clamp(percent):
    return max(MIN, min(MAX, int(round(percent))))


def parse(value):
    """The percentage of a setting: "" / "auto" / None / anything unreadable 100 (the screen's own
    scale); "125" or "125%" 125; a factor ("1.25", a number below 10) 125. Clamped to MIN..MAX."""
    if value is None:
        return DEFAULT
    text = str(value).strip().lower().rstrip("%").strip()
    if text in ("", "auto"):
        return DEFAULT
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
    """The saved setting (the environment the launcher gave, zynthian_envars.sh) as a percentage"""
    return parse((environ if environ is not None else os.environ).get(VAR, ""))


def setting_value(percent):
    """What is saved for a percentage: "" for the default (no line of its own), else the number"""
    percent = clamp(percent)
    return "" if percent == DEFAULT else str(percent)


def step(percent, direction):
    """The next step up (direction > 0) or down (< 0) from percent; from a value between steps the
    nearest step in that direction; at the end it stays"""
    if direction > 0:
        return next((s for s in STEPS if s > percent), clamp(max(percent, MAX)))
    if direction < 0:
        return next((s for s in reversed(STEPS) if s < percent), clamp(min(percent, MIN)))
    return clamp(percent)


def factor(percent):
    return clamp(percent) / 100


def label(percent):
    return f"{clamp(percent)}%"


def effective_text(percent, device_pixel_ratio):
    """The scale as shown: "125%", and with the screen's own scale (a device pixel ratio other than
    1) what both give, e.g. "125% x screen 1.5 = 1.88" """
    text = label(percent)
    dpr = device_pixel_ratio or 1.0
    if abs(dpr - 1.0) > 0.001:
        text += f" × screen {dpr:g} = {factor(percent) * dpr:.2f}"
    return text
