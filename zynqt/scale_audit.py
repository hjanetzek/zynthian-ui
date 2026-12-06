"""Screen scaling audit (docs/qt-theming.md "Screen scaling"): which text doesn't grow with the
screen scaling.

walk(root) lists the visible text items of a Qt Quick scene with their size as drawn: the font's
pixel size and the item's height times the scale of the transforms above it (Main.qml's ui item:
uiScale), times the screen's device pixel ratio. compare(a, b, ratio) matches two such lists (the
same screen at two scalings, b's factor / a's = ratio) and returns the texts whose drawn size grew
by less than half of what the scaling asks for: sizes that are a part of the screen as it is
(the window, a parent's size) instead of the screen before scaling (Theme.refWidth / refHeight).

ZYNTHIAN_QT_SCALE_AUDIT=DIR (zynthian_qt_main.py): after each change of the screen or the scaling
the Qt UI writes DIR/<screen>-<percent>.json; tools/scale_audit.py compares them.
"""

import json
import os
from collections import defaultdict

TEXT_CLASSES = ("QQuickText", "QQuickTextEdit", "QQuickTextInput")


def _class_name(item):
    name = item.metaObject().className()
    # QML types derived from Text: QQuickText_QMLTYPE_12, Label_QMLTYPE_3, ...
    return name.split("_QML")[0]


def _is_text(item):
    mo = item.metaObject()
    while mo is not None:
        if mo.className() in TEXT_CLASSES:
            return True
        mo = mo.superClass()
    return False


def _scene_scale(item):
    from PySide6.QtCore import QPointF
    a = item.mapToScene(QPointF(0, 0))
    b = item.mapToScene(QPointF(0, 1))
    return ((b.x() - a.x()) ** 2 + (b.y() - a.y()) ** 2) ** 0.5


def walk(root, dpr=1.0):
    """The visible, non-empty text items under root (a QQuickItem): dicts with "key" (the
    ancestors' QML type names and the text), "text", "px" (the font's pixel size as drawn) and
    "height" (the item's height as drawn)"""
    out = []

    def visit(item, path):
        if not item.isVisible() or item.opacity() <= 0.01:
            return
        here = path + (_class_name(item),)
        if _is_text(item):
            text = " / ".join(str(item.property("text") or "").split("\n")).strip()
            font = item.property("font")
            if text and font is not None:
                px = font.pixelSize()
                if px <= 0:
                    px = font.pointSizeF() * 4 / 3
                scale = _scene_scale(item) * dpr
                out.append({"key": "/".join(here[-4:]) + "|" + text[:40], "text": text[:80],
                            "px": round(px * scale, 2), "height": round(item.height() * scale, 2)})
        for child in item.childItems():
            visit(child, here)

    visit(root, ())
    return out


def compare(a, b, ratio, tolerance=0.5):
    """The entries of a whose match in b (same key, in order) grew less than tolerance x the
    scaling's change: [(entry_a, entry_b, growth)]; growth = b's px / a's px. ratio > 1: b is the
    larger scaling (for ratio < 1 the entries that shrank too little)."""
    by_key = defaultdict(list)
    for e in b:
        by_key[e["key"]].append(e)
    flagged = []
    want = 1 + tolerance * (ratio - 1)
    for e in a:
        matches = by_key.get(e["key"])
        if not matches or e["px"] <= 0:
            continue
        other = matches.pop(0)
        growth = other["px"] / e["px"]
        if (ratio > 1 and growth < want) or (ratio < 1 and growth > want):
            flagged.append((e, other, round(growth, 3)))
    return flagged


def dump(window, path):
    """Write walk(window.contentItem()) as JSON to path"""
    entries = walk(window.contentItem(), window.devicePixelRatio())
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump(entries, f, indent=0)
    return entries
