# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: processors as the core's devices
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

"""The processors of the active chain as the core's cursor device and its siblings (phase 2,
doc/HOST_BRIDGE_GUIDE.md §3.5, §4.6).

| Core | zynthian |
| --- | --- |
| device chain | the active chain's processors without the mixer strip (``MI``/``MR``), in chain order |
| cursor device | ``chain.current_processor`` (if it is not the mixer strip), else the first processor |
| name, bypass | ``processor.get_name()``, ``is_bypassed()``/``set_bypass()`` |
| parameter page of 8 | a paging window of 8 (``zynthian_ctrl_paging.window_screens``: the window rule lives there, today two controller screens of 4, ``get_ctrl_screens()`` in their order, aligned on even screens); page ``p`` = the p-th window |
| page name | the name of the window's first screen |
| selected page | the window of ``current_screen_index``; ``parameterPage p`` selects its first screen |
| parameter value | the zctrl, normalized: by index for zctrls with ticks/labels, else linear between ``value_min`` and ``value_max`` |
| ``param/<i>/value/inc`` | stepped zctrls (ticks/labels, toggles, integers) by whole steps: the increments are summed up to a step, at the most ``MAX_STEP_DISTANCE`` (a toggle switches with a short turn in either direction); continuous ones linear |
| parameter text | ``get_value2label()`` |

The first instrument (``/primary``, the model setup's ``deviceIds`` ``FIRST_INSTRUMENT``) is the
active chain's first processor of the type "MIDI Synth" (the synth engine), with the same name,
bypass and pages.

Not mapped: window, expand, pinning, remove, duplicate, moving, layers, drum pads.
"""

import importlib

from zyngine.ctrldev.dbm_zynthian.model import ZctrlParameter

# zynthian's controller paging (UI independent, in zyngui: loaded as the grid modules are,
# host_page.grid_module): the window rule of the device pages and the host pages
paging = importlib.import_module("zyngui.zynthian_ctrl_paging")

PARAMS_PER_SCREEN = paging.SCREEN_SIZE
PARAMS_PER_PAGE = 8
"""The core's parameter page: the paging window of 8 (the JAM / Mk2 drivers announce it)."""


def page_windows(count):
    """The parameter pages of a processor of ``count`` screens: the screen indexes of each
    paging window of PARAMS_PER_PAGE (zynthian_ctrl_paging.window_screens), in order"""
    windows = []
    index = 0
    while index < count:
        window = paging.window_screens(index, count, PARAMS_PER_PAGE) or [index]
        windows.append(window)
        index = window[-1] + 1
    return windows


MIXER_ENGINES = ("MI", "MR")
INSTRUMENT_TYPE = "MIDI Synth"
MAX_STEP_DISTANCE = 0.05
"""A relative change (``/inc``) moves a stepped zctrl by one step after this normalized
distance at the most (the Maschine Mk2: about 6 knob events), also if its steps are wider: a
toggle switches with a short turn."""


class DeviceParameter(ZctrlParameter):
    """A processor's zctrl as a normalized value; zctrls with ticks (labels, enums) by index.

    Stepped zctrls (ticks, toggles, integers) change by whole steps on ``inc``: the core's
    increments (a knob event of the Mk2 is about 1/118) are summed per zctrl (``remainders``,
    kept by the device) until they reach a step, or ``MAX_STEP_DISTANCE`` for wide steps; a
    change of direction or of the value from elsewhere starts the sum anew. Rounding a small
    increment on the value itself would never cross a toggle's middle or an integer's next
    value (zynthian: ``int()``, the toggle's ``value_mid``)."""

    def __init__(self, get_zctrl, remainders=None):
        super().__init__(get_zctrl)
        self.remainders = remainders if remainders is not None else {}

    @staticmethod
    def _ticks(zctrl):
        ticks = getattr(zctrl, "ticks", None)
        return ticks if ticks and len(ticks) > 1 else None

    @staticmethod
    def _usable(zctrl):
        return zctrl is not None and not getattr(zctrl, "is_path", False) and isinstance(zctrl.value, (int, float))

    @classmethod
    def _steps(cls, zctrl):
        """The values of a stepped zctrl in their order (ticks, the toggle's two values, the
        integers of the range), None if it is continuous."""
        ticks = cls._ticks(zctrl)
        if ticks:
            return list(ticks)
        if zctrl.value_min is None or zctrl.value_max is None or zctrl.value_max <= zctrl.value_min:
            return None
        if getattr(zctrl, "is_toggle", False):
            return [zctrl.value_min, zctrl.value_max]
        if getattr(zctrl, "is_integer", False) and not getattr(zctrl, "is_logarithmic", False):
            return None if zctrl.value_max - zctrl.value_min < 1 else range(int(zctrl.value_min), int(zctrl.value_max) + 1)
        return None

    @staticmethod
    def _index(steps, value):
        """The index of the step closest to the value."""
        if isinstance(steps, range):
            return max(0, min(len(steps) - 1, round(value) - steps.start))
        return min(range(len(steps)), key=lambda i: abs(steps[i] - value))

    @property
    def value(self):
        zctrl = self.zctrl
        if not self._usable(zctrl):
            return 0.0
        ticks = self._ticks(zctrl)
        if ticks:
            return self._index(ticks, zctrl.value) / (len(ticks) - 1)
        return self._normalize(zctrl, zctrl.value)

    @property
    def default(self):
        zctrl = self.zctrl
        if not self._usable(zctrl) or zctrl.value_default is None:
            return 0.0
        return self._normalize(zctrl, zctrl.value_default)

    def set(self, value):
        zctrl = self.zctrl
        if not self._usable(zctrl):
            return False
        value = min(1.0, max(0.0, float(value)))
        ticks = self._ticks(zctrl)
        if ticks:
            zctrl.set_value(ticks[round(value * (len(ticks) - 1))])
        else:
            zctrl.set_value(zctrl.value_min + value * (zctrl.value_max - zctrl.value_min))
        return True

    def inc(self, delta):
        zctrl = self.zctrl
        if not self._usable(zctrl):
            return
        delta = float(delta)
        steps = self._steps(zctrl)
        if steps is None or len(steps) < 2 or not delta:
            self.set(self.value + delta)
            return
        key = getattr(zctrl, "symbol", None) or id(zctrl)
        index = self._index(steps, zctrl.value)
        last_index, remainder = self.remainders.get(key, (index, 0.0))
        if last_index != index or remainder * delta < 0:
            remainder = 0.0
        # Normalized distance per step: the step, at the most MAX_STEP_DISTANCE
        distance = min(1.0 / (len(steps) - 1), MAX_STEP_DISTANCE)
        remainder += delta / distance
        move = int(remainder)  # Towards 0: the rest stays for the next increment
        remainder -= move
        target = max(0, min(len(steps) - 1, index + move))
        if target in (0, len(steps) - 1) and target != index + move:
            remainder = 0.0  # At the end: no rest to turn back first
        if target != index:
            zctrl.set_value(steps[target])
        self.remainders[key] = (self._index(steps, zctrl.value), remainder)

    def reset(self):
        zctrl = self.zctrl
        if self._usable(zctrl) and zctrl.value_default is not None:
            zctrl.reset_value()

    @property
    def name(self):
        zctrl = self.zctrl
        if zctrl is None:
            return ""
        return getattr(zctrl, "short_name", None) or zctrl.name or zctrl.symbol


class ProcessorDevice:
    """A processor as a device of the core."""

    def __init__(self, processor):
        self.processor = processor
        self.remainders = {}
        """The rests of the relative changes of its stepped zctrls (DeviceParameter.inc)."""

    @property
    def name(self):
        try:
            return self.processor.get_name() or ""
        except Exception:
            return ""

    @property
    def enabled(self):
        try:
            return not self.processor.is_bypassed()
        except Exception:
            return True

    def set_enabled(self, enabled):
        self.processor.set_bypass(not enabled)

    def toggle_bypass(self):
        self.processor.toggle_bypass()

    def screens(self):
        """(name, zctrls) of the controller screens, in their order."""
        try:
            return list(self.processor.get_ctrl_screens().items())
        except Exception:
            return []

    def page_names(self):
        screens = self.screens()
        return [screens[window[0]][0] for window in page_windows(len(screens))]

    @property
    def selected_page(self):
        index = self.processor.get_current_screen_index()
        if index is None or index < 0:
            return -1
        return next((p for p, window in enumerate(page_windows(len(self.screens()))) if index in window), -1)

    def select_page(self, page):
        windows = page_windows(len(self.screens()))
        if windows:
            page = max(0, min(int(page), len(windows) - 1))
            self.processor.set_current_screen_index(windows[page][0])

    def zctrl(self, index):
        """The zctrl of the flat parameter index (page index // 8), None if there is none."""
        screens = self.screens()
        page, slot = divmod(index, PARAMS_PER_PAGE)
        windows = page_windows(len(screens))
        window = windows[page] if page < len(windows) else []
        if slot // PARAMS_PER_SCREEN >= len(window):
            return None
        zctrls = screens[window[slot // PARAMS_PER_SCREEN]][1]
        position = slot % PARAMS_PER_SCREEN
        return zctrls[position] if position < len(zctrls) else None

    def parameter(self, index):
        return DeviceParameter(lambda: self.zctrl(index), self.remainders)


class DeviceChain:
    """The processors of the active chain, the cursor device and the sibling window."""

    def __init__(self, model):
        self.model = model
        self.sibling_offset = 0
        self._devices = {}

    @property
    def chain(self):
        return self.model.chain_manager.active_chain

    def _device(self, processor):
        device = self._devices.get(id(processor))
        if device is None or device.processor is not processor:
            device = ProcessorDevice(processor)
            self._devices[id(processor)] = device
        return device

    def devices(self):
        chain = self.chain
        if chain is None:
            return []
        try:
            processors = chain.get_processors()
        except Exception:
            return []
        return [self._device(p) for p in processors if getattr(p, "eng_code", None) not in MIXER_ENGINES]

    def cursor(self):
        devices = self.devices()
        if not devices:
            return None
        current = getattr(self.chain, "current_processor", None)
        for device in devices:
            if device.processor is current:
                return device
        return devices[0]

    def primary(self):
        """The first instrument: the first "MIDI Synth" processor of the active chain."""
        for device in self.devices():
            if getattr(device.processor, "type", None) == INSTRUMENT_TYPE:
                return device
        return None

    def select(self, device):
        self.chain.set_current_processor(device.processor)

    def select_neighbour(self, direction):
        devices = self.devices()
        cursor = self.cursor()
        if cursor is None:
            return
        position = devices.index(cursor) + direction
        if 0 <= position < len(devices):
            self.select(devices[position])

    def scroll_siblings(self, direction, size):
        count = len(self.devices())
        offset = self.sibling_offset + direction * size
        if 0 <= offset < max(count, 1):
            self.sibling_offset = offset
