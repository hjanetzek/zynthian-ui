# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine
#
# Controller paging: how many controllers a control surface pages at once
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""Controller paging: the controllers a control surface turns at once (UI independent).

zynthian's own knobs turn the 4 controllers of a controller screen. Some control surfaces page 8
(the NI Maschine Jam / Mk2 through DrivenByMoss: two screens of 4 at once). The screens that show
which controllers are active (the Tk controller pages, Qt's chain control, the plugin widgets)
then show the **window**: the screens of the processor's current one, aligned on multiples of
the window (8: screens 0-1, 2-3, ...), as the DrivenByMoss drivers page them
(dbm_zynthian/device.py: its pages of 8 are the windows of :func:`window_screens`).

The size, :func:`page_size`:

- a driver that pages more than 4 announces it while it is active (:func:`announce` /
  :func:`withdraw`, e.g. in its init / end; the largest announced size wins), else
- the admin option "Controller Paging" (``ZYNTHIAN_UI_CTRL_PAGE_SIZE``: 4 or 8, read at the
  start, :func:`configure` when the admin sets it), until zynthian detects the controller itself.

The window is per processor: its controller screens (``get_ctrl_screens()``) and its current
one (``get_current_screen_index()``). Chain controller pages are not part of it. An engine may
have windows of its own (``ctrl_page_windows(processor, size)``: lists of screen indexes, e.g.
an Anton Mini source's pages, a 4 x 2 Mini page of 8 a window): :func:`processor_windows`.

**Surface placement** (:func:`placement`): how a control surface with pads (DrivenByMoss's host
pages: the Maschine JAM, Mk2) places chain control's Grid pages: ``"mirror"`` (the surface shows
the screen's Grid page) or ``"pack"`` (as many of the slot's controllers as fit, pages the screen
doesn't show included). The admin option "Surface Placement" (``ZYNTHIAN_UI_SURFACE_PLACEMENT``,
:func:`configure_placement`), one for every surface. An Anton source's pages are designed
layouts: always mirrored (zyngui.zynthian_grid_placement).
"""

import os
import threading

SIZES = (4, 8)
SCREEN_SIZE = 4                 # the controllers of a zynthian controller screen

_lock = threading.Lock()
_announced = {}                 # owner -> size
_gen = 0                        # bumped on every change of the size (announce, withdraw, set)
_configured = os.environ.get("ZYNTHIAN_UI_CTRL_PAGE_SIZE", SCREEN_SIZE)    # the admin option

MIRROR, PACK = "mirror", "pack"
PLACEMENTS = (MIRROR, PACK)
_placement = os.environ.get("ZYNTHIAN_UI_SURFACE_PLACEMENT", MIRROR)     # the admin option


def configured_size():
    """The admin option's size (4 or 8)"""
    return normalize(_configured)


def normalize(size):
    try:
        size = int(size)
    except (TypeError, ValueError):
        return SCREEN_SIZE
    return size if size in SIZES else SCREEN_SIZE


def page_size():
    """How many controllers are paged at once: the largest a driver announced, else the admin
    option's"""
    with _lock:
        if _announced:
            return max(_announced.values())
    return configured_size()


def generation():
    """Bumped when the size changes (a driver announced or withdrew, the option was set)"""
    return _gen


def announce(owner, size):
    """A driver pages `size` controllers (a multiple of 4) while it is active; `owner` is any
    hashable key (the driver instance). Replaces the owner's earlier announcement."""
    global _gen
    size = normalize(size)
    with _lock:
        if _announced.get(owner) != size:
            _announced[owner] = size
            _gen += 1


def withdraw(owner):
    """The owner's announcement ends (the driver ends, the device is gone)"""
    global _gen
    with _lock:
        if _announced.pop(owner, None) is not None:
            _gen += 1


def configure(size):
    """The admin option's size (zynthian_admin_settings.set_ctrl_page_size); returns it, normalized"""
    global _configured, _gen
    size = normalize(size)
    with _lock:
        _configured = size
        _gen += 1
    return size


def normalize_placement(value):
    value = str(value or "").strip().lower()
    return value if value in PLACEMENTS else MIRROR


def placement():
    """How a control surface places the Grid pages on its pads: MIRROR or PACK (the admin option)"""
    return normalize_placement(_placement)


def configure_placement(value):
    """The admin option's placement (zynthian_admin_settings.set_surface_placement); returns it,
    normalized"""
    global _placement, _gen
    value = normalize_placement(value)
    with _lock:
        _placement = value
        _gen += 1
    return value


def screens_per_window(size=None):
    return max(1, (page_size() if size is None else size) // SCREEN_SIZE)


def window_screens(index, count, size=None):
    """The screen indexes of the window that holds screen `index` (of `count` screens): aligned
    on multiples of the window, cut at the last screen. [] for an index outside."""
    if index is None or count <= 0 or not 0 <= index < count:
        return []
    n = screens_per_window(size)
    first = (index // n) * n
    return list(range(first, min(first + n, count)))


def _screens(processor):
    try:
        return list(processor.get_ctrl_screens().values())
    except Exception:
        return []


def _current(processor):
    try:
        return processor.get_current_screen_index()
    except Exception:
        return None


def aligned_windows(count, size=None):
    """The windows of `count` screens (window_screens), in order"""
    windows = []
    index = 0
    while index < count:
        window = window_screens(index, count, size) or [index]
        windows.append(window)
        index = window[-1] + 1
    return windows


def engine_windows(processor, count, size=None):
    """The windows of the processor's engine (its ctrl_page_windows(processor, size): lists of
    screen indexes), while more than a screen is paged; None: the aligned windows. Screens of no
    engine window are windows of their own; the windows in the order of their first screens."""
    if screens_per_window(size) <= 1:
        return None
    getter = getattr(getattr(processor, "engine", None), "ctrl_page_windows", None)
    if not callable(getter):
        return None
    try:
        own = getter(processor, page_size() if size is None else size)
    except Exception:
        return None
    if not own:
        return None
    windows, seen = [], set()
    for w in own:
        w = sorted({i for i in w if 0 <= i < count} - seen)
        if w:
            windows.append(w)
            seen.update(w)
    windows += [[i] for i in range(count) if i not in seen]
    return sorted(windows, key=lambda w: w[0])


def processor_windows(processor, size=None):
    """The processor's windows: its engine's (engine_windows), else the aligned ones"""
    count = len(_screens(processor))
    return engine_windows(processor, count, size) or aligned_windows(count, size)


def processor_window(processor, size=None):
    """The screen indexes of the processor's window (its current screen's)"""
    current = _current(processor)
    return next((w for w in processor_windows(processor, size) if current in w), [])


def window_zctrls(processor, size=None):
    """The controllers of the processor's window, in screen order (empty slots dropped)"""
    screens = _screens(processor)
    return [z for i in processor_window(processor, size) for z in screens[i] if z is not None]


def screen_of(processor, zctrl):
    """The index of the processor's first screen that holds zctrl, None"""
    for i, zs in enumerate(_screens(processor)):
        if any(z is zctrl for z in zs):
            return i
    return None


def show_zctrl(processor, zctrl):
    """Move the processor's window to the one that holds zctrl, if it isn't in it already (a
    controller touched on a widget while 8 are paged: the control surface follows). Returns True
    if the current screen changed."""
    if page_size() <= SCREEN_SIZE:
        return False
    screen = screen_of(processor, zctrl)
    if screen is None or screen in processor_window(processor):
        return False
    try:
        processor.set_current_screen_index(screen)
    except Exception:
        return False
    return True


def move_window(processor, step=0, index=None):
    """Page the processor's window as a control surface's page buttons do: by `step` windows, or
    to window `index` (0-based); the current screen becomes the window's first. Clamped to the
    screens. Returns True if it moved (CUIA CTRL_PAGE)."""
    windows = processor_windows(processor)
    if not windows:
        return False
    current = _current(processor)
    here = next((w for w, window in enumerate(windows) if current in window), None)
    if here is None:
        current, here = 0, 0
    target = int(index) if index is not None else here + int(step)
    target = max(0, min(len(windows) - 1, target))
    if windows[target][0] == current:
        return False
    try:
        processor.set_current_screen_index(windows[target][0])
    except Exception:
        return False
    return True


def cuia_params(params):
    """CTRL_PAGE's parameter: "+N" / "-N" (also "next", "prev") a step, "N" a window index;
    (step, index)"""
    p = str(params[0]).strip().lower() if params else "next"
    if p in ("next", "+"):
        return 1, None
    if p in ("prev", "previous", "-"):
        return -1, None
    try:
        return (int(p), None) if p[0] in "+-" else (0, int(p))
    except (ValueError, IndexError):
        return 0, None


def window(processor):
    """(size, zctrls): the paging size and the processor's window controllers; what the control
    screens give the plugin widgets (uniwidgets: control.ctrl_page_window(processor))"""
    size = page_size()
    return size, (window_zctrls(processor, size) if processor is not None else [])
