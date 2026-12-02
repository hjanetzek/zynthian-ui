"""Lua widgets of Electra presets in the Qt UI (docs/qt-electra-layout.md "Widget cells"): the
QML module ElectraWidget (electra-one's native QQuickPaintedItem that replays a widget's display
list, host/widget/), found next to libzynelectra.so and added to each QML engine's import path,
and ElectraWidgetPy, the Python fallback with the same properties, which draws the frame with
zynlibs/zynelectra/zynelectra_widget.render() into an image when the module can't be loaded.

The module is checked once per process (an `import ElectraWidget` item created in the first
engine); a failure is logged once and the cells use the fallback (QML: zynElectraWidget is
"native" or "python").
"""

import logging
import os

from PySide6.QtCore import Property, QByteArray, QPointF, QRectF, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtQml import QQmlComponent, qmlRegisterType
from PySide6.QtQuick import QQuickPaintedItem

MODULE = "ElectraWidget"
TEST_QML = b"import QtQuick\nimport ElectraWidget\nElectraWidget {}\n"

_mode = None        # "native" / "python", after the first check
_reason = ""


def qml_dir():
    """The directory holding the ElectraWidget module (ElectraWidget/qmldir), None:
    $ZYNTHIAN_ELECTRA_QML (only it, when set: an empty one forces the fallback), else qml/ next to
    the library (electra-one's build: build/libzynelectra.so, build/qml), ZYNTHIAN_LIB_DIR's qml/,
    /usr/lib/zynthian/qml, /usr/lib/electra-one/qml"""
    env = os.environ.get("ZYNTHIAN_ELECTRA_QML")
    if env is not None:
        return env if os.path.isfile(os.path.join(env, MODULE, "qmldir")) else None
    candidates = []
    try:
        from zyngine.zynthian_electra_runtime import library_path
        lib = library_path()
        if os.path.isabs(lib):
            candidates.append(os.path.join(os.path.dirname(os.path.realpath(lib)), "qml"))
            candidates.append(os.path.join(os.path.dirname(lib), "qml"))
    except Exception as e:
        logging.debug(f"ElectraWidget: no library path => {e}")
    lib_dir = os.environ.get("ZYNTHIAN_LIB_DIR")
    if lib_dir:
        candidates.append(os.path.join(lib_dir, "qml"))
    candidates += ["/usr/lib/zynthian/qml", "/usr/lib/electra-one/qml"]
    for d in candidates:
        if os.path.isfile(os.path.join(d, MODULE, "qmldir")):
            return d
    return None


def register_qml():
    """The fallback's QML type (before the first engine loads)"""
    qmlRegisterType(ElectraWidgetPy, "Zynthian", 1, 0, "ElectraWidgetPy")


def setup(engine):
    """A new QML engine: the module's directory on its import path; the first time, whether an
    ElectraWidget item can be made (else the fallback, logged once). Returns the mode"""
    global _mode, _reason
    directory = qml_dir()
    if directory:
        engine.addImportPath(directory)
    if _mode is None:
        if directory is None:
            _mode, _reason = "python", "no ElectraWidget module found (ZYNTHIAN_ELECTRA_QML, beside libzynelectra.so, /usr/lib/zynthian/qml)"
        else:
            component = QQmlComponent(engine)
            component.setData(QByteArray(TEST_QML), "electra-widget-check.qml")
            item = component.create() if component.isReady() else None
            if item is not None:
                _mode = "native"
                item.deleteLater()
            else:
                _mode = "python"
                _reason = "; ".join(e.toString() for e in component.errors()) or "can't create an item"
        if _mode == "native":
            logging.info(f"ElectraWidget: the native module from {directory}")
        else:
            logging.warning(f"ElectraWidget: {_reason}; widget cells drawn by the Python replayer")
    return _mode


def mode():
    return _mode or "python"


def palette_of(theme):
    """A QML theme map ({"16": colour, ...}) as the replayer's palette {index: QColor}"""
    palette = {}
    for key, value in (theme or {}).items():
        try:
            index = int(key)
        except (TypeError, ValueError):
            continue
        colour = value if isinstance(value, QColor) else QColor(str(value))
        if colour.isValid():
            palette[index] = colour
    return palette


def mapping(width, height, logical_w, logical_h, preserve_aspect):
    """(sx, sy, ox, oy) from logical coordinates to the item's, as the replayers scale"""
    if logical_w <= 0 or logical_h <= 0 or width <= 0 or height <= 0:
        return 0.0, 0.0, 0.0, 0.0
    sx, sy = width / logical_w, height / logical_h
    ox = oy = 0.0
    if preserve_aspect:
        sx = sy = min(sx, sy)
        ox = (width - logical_w * sx) / 2
        oy = (height - logical_h * sy) / 2
    return sx, sy, ox, oy


class ElectraWidgetPy(QQuickPaintedItem):
    """The ElectraWidget item's fallback: the same properties (frame, generation, theme,
    preserveAspect; logicalWidth/Height, valid; toLogical). The frame is rendered by
    zynelectra_widget.render() into an image at the item's size and device pixel ratio when the
    frame, the size or the theme change; paint() draws that image. Touch is the QML cell's
    (ElectraWidgetCell), as for the native item."""

    frameChanged = Signal()
    generationChanged = Signal()
    themeChanged = Signal()
    preserveAspectChanged = Signal()
    touched = Signal(int, float, float, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = b""
        self._generation = 0
        self._theme = {}
        self._palette = {}
        self._aspect = False
        self._size = (0, 0)
        self._image = None
        self._image_key = None
        self.setAntialiasing(True)
        self.setFillColor(QColor(0, 0, 0, 0))
        self.widthChanged.connect(self._invalidate)
        self.heightChanged.connect(self._invalidate)

    def _invalidate(self):
        self._image_key = None
        self.update()

    def getFrame(self):
        return QByteArray(self._frame)

    def setFrame(self, frame):
        data = bytes(frame.data()) if isinstance(frame, QByteArray) else bytes(frame or b"")
        self._frame = data
        self._size = (0, 0)
        if len(data) >= 16 and data[:2] == b"ED":
            self._size = (int.from_bytes(data[4:6], "little"), int.from_bytes(data[6:8], "little"))
        self.frameChanged.emit()
        self._invalidate()

    frame = Property(QByteArray, getFrame, setFrame, notify=frameChanged)

    def getGeneration(self):
        return self._generation

    def setGeneration(self, generation):
        if generation != self._generation:
            self._generation = generation
            self.generationChanged.emit()

    generation = Property(int, getGeneration, setGeneration, notify=generationChanged)

    def getTheme(self):
        return self._theme

    def setTheme(self, theme):
        self._theme = dict(theme or {})
        self._palette = palette_of(self._theme)
        self.themeChanged.emit()
        self._invalidate()

    theme = Property("QVariantMap", getTheme, setTheme, notify=themeChanged)

    def getPreserveAspect(self):
        return self._aspect

    def setPreserveAspect(self, on):
        if bool(on) != self._aspect:
            self._aspect = bool(on)
            self.preserveAspectChanged.emit()
            self._invalidate()

    preserveAspect = Property(bool, getPreserveAspect, setPreserveAspect, notify=preserveAspectChanged)

    @Property(int, notify=frameChanged)
    def logicalWidth(self):
        return self._size[0]

    @Property(int, notify=frameChanged)
    def logicalHeight(self):
        return self._size[1]

    @Property(bool, notify=frameChanged)
    def valid(self):
        return self._size[0] > 0 and self._size[1] > 0

    @Slot(float, float, result=QPointF)
    def toLogical(self, x, y):
        sx, sy, ox, oy = mapping(self.width(), self.height(), self._size[0], self._size[1], self._aspect)
        if sx <= 0 or sy <= 0:
            return QPointF()
        return QPointF((x - ox) / sx, (y - oy) / sy)

    def _render(self):
        from zynlibs.zynelectra import zynelectra_widget
        w, h = self.width(), self.height()
        window = self.window()
        dpr = window.effectiveDevicePixelRatio() if window is not None else 1.0
        key = (self._generation, len(self._frame), hash(self._frame), w, h, dpr, self._aspect,
               tuple(sorted((k, v.rgba()) for k, v in self._palette.items())))
        if key == self._image_key and self._image is not None:
            return self._image
        try:
            self._image = zynelectra_widget.render(self._frame, w, h, dpr, self._palette or None, self._aspect)
        except Exception as e:
            logging.warning(f"ElectraWidgetPy: can't draw the frame => {e}")
            self._image = None
        self._image_key = key
        return self._image

    def paint(self, painter):
        if not self.valid or self.width() <= 0 or self.height() <= 0:
            return
        image = self._render()
        if image is not None:
            painter.drawImage(QRectF(0, 0, self.width(), self.height()), image)
