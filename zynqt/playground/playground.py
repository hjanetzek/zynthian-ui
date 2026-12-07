#!/usr/bin/env python3
"""The theme playground: the Qt UI's real theme QML (zynqt/qml and its +theme directories) with fake
models (zynqt/playground/fakes.py), no zynthian behind it (no chain manager, JACK, OSC), and a
sidebar to change live what the screens depend on: theme, layout, window size and scale, the
number of chains, pads and their names, the scroll feel (SnapParams.qml), animations. "Copy
params" prints the current values (and puts them on the clipboard) to make them the defaults.

    desktop/theme_playground.sh [--theme NAME] [--preset N]

Screens: the mixer / launcher for now; more go into SCREENS here and the screens list in
Playground.qml. docs/desktop.md, "The theme playground".

--smoke: offscreen, load each theme, change parameters and print what the view shows (JSON), for
tests/unit/test_qt_playground.py."""

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, QUrl, Property, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine, QQmlFileSelector  # noqa: E402

from zynqt.playground import fakes  # noqa: E402
from zynqt.theme import available_themes, theme_selectors  # noqa: E402

QML_DIR = os.path.join(REPO, "zynqt", "qml")
PLAYGROUND_QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Playground.qml")

# Window sizes: name, width, height, device pixel ratio (the screen's own scale)
PRESETS = [
    ("800x480 (V5 kit)", 800, 480, 1.0),
    ("480x320 (V4 kit)", 480, 320, 1.0),
    ("1280x800", 1280, 800, 1.0),
    ("1920x1200 @1.5 (Duet)", 1920, 1200, 1.5),
    ("2400x1080 @2.75 (phone landscape)", 2400, 1080, 2.75),
    ("1024x600", 1024, 600, 1.0),
]
SCREENS = ["launcher", "mixer"]


class Playground(QObject):
    """The playground's state, kept across theme changes (each loads a new engine: the theme's
    singletons and file selectors are per engine)"""
    paramsChanged = Signal()

    def __init__(self, app, theme="tk", preset=3):
        super().__init__()
        self.app = app
        self.engine = None
        self._params = {
            "theme": theme, "layout": "daw", "preset": preset, "width": PRESETS[preset][1],
            "height": PRESETS[preset][2], "dpr": PRESETS[preset][3], "uiScale": 1.0,
            "screen": "launcher", "chains": 9, "midiOnly": 6, "phrases": 16, "visiblePads": 0,
            "visibleChains": 0, "titleLength": 7, "activeChain": -1, "phrase": 0, "animations": True,
        }
        # the SnapParams values changed in the sidebar (re-applied after a theme change)
        self._snap = {}
        self.strips = fakes.Strips([])
        self.main = fakes.Strips([0], main=True)
        self.launcher = fakes.Launcher()
        self.zyn = fakes.Zyn(self.launcher)
        self.meters = fakes.Meters(), fakes.Meters()
        self._apply_models()

    # -- QML ---------------------------------------------------------------------------------------

    @Property("QVariantMap", notify=paramsChanged)
    def params(self):
        return self._params

    @Property("QVariantMap", notify=paramsChanged)
    def snap(self):
        return self._snap

    @Property("QVariantList", constant=True)
    def themes(self):
        return available_themes(QML_DIR)

    @Property("QVariantList", constant=True)
    def presets(self):
        return [p[0] for p in PRESETS]

    @Property("QVariantList", constant=True)
    def screens(self):
        return SCREENS

    @Slot(str, "QVariant")
    def set(self, name, value):
        if self._params.get(name) == value:
            return
        self._params[name] = value
        if name == "preset" and 0 <= value < len(PRESETS):
            _, self._params["width"], self._params["height"], self._params["dpr"] = PRESETS[value]
        self._apply_models()
        self.paramsChanged.emit()
        if name == "theme":
            QTimer.singleShot(0, self.load)

    @Slot(str, "QVariant")
    def setSnap(self, name, value):
        self._snap[name] = value

    @Slot(str, result=str)
    def copyParams(self, snap_json):
        """The current values: SnapParams as QML property lines, the rest as a JSON object; printed
        and on the clipboard"""
        snap = json.loads(snap_json)
        lines = ["// SnapParams.qml"]
        for name, value in snap.items():
            kind = "bool" if isinstance(value, bool) else "string" if isinstance(value, str) else \
                "int" if isinstance(value, int) else "real"
            v = json.dumps(value) if kind == "string" else str(value).lower() if kind == "bool" else repr(value)
            lines.append(f"property {kind} {name}: {v}")
        lines.append("// playground: " + json.dumps(self._params, sort_keys=True))
        text = "\n".join(lines)
        print(text, flush=True)
        self.app.clipboard().setText(text)
        return text

    # -- models ------------------------------------------------------------------------------------

    def _apply_models(self):
        p = self._params
        n, midi = int(p["chains"]), int(p["midiOnly"])
        self.strips.has_mixer = lambda cid: cid <= n - midi
        if self.strips.ids != list(range(1, n + 1)):
            self.strips.set_ids(range(1, n + 1))
        else:
            self.strips.refresh()
        visible = int(p["visiblePads"]) or 6
        self.launcher.configure(int(p["phrases"]), visible, int(p["titleLength"]))
        if self.launcher.phrase != int(p["phrase"]):
            self.launcher.set_phrase(max(0, min(int(p["phrase"]), int(p["phrases"]) - 1)))
        if self.strips.active != int(p["activeChain"]):
            self.strips.set_active(min(int(p["activeChain"]), n - 1))
        self.zyn.visible = int(p["visibleChains"])
        self.zyn.screen = p["screen"]
        self.zyn.changed.emit()

    # -- the engine --------------------------------------------------------------------------------

    def load(self):
        old = self.engine
        name, selectors = theme_selectors(self._params["theme"], QML_DIR)
        engine = QQmlApplicationEngine()
        selector = QQmlFileSelector(engine)
        selector.setExtraSelectors(selectors)
        engine._selector = selector
        ctx = engine.rootContext()
        for prop, obj in (("pg", self), ("zyn", self.zyn), ("mixerStrips", self.strips),
                          ("mainStrip", self.main), ("mixerMeters", self.meters[0]),
                          ("mainMeters", self.meters[1])):
            ctx.setContextProperty(prop, obj)
        engine.load(QUrl.fromLocalFile(PLAYGROUND_QML))
        if not engine.rootObjects():
            raise SystemExit("Playground.qml did not load")
        self.engine = engine
        self._drop(old)
        return engine.rootObjects()[0]

    @staticmethod
    def _drop(engine):
        """Away with an engine: its windows first, at once (with the engine's context gone first,
        their bindings and the models' signals would run without it)"""
        if engine is None:
            return
        for w in engine.rootObjects():
            w.close()
            w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def close(self):
        self._drop(self.engine)
        self.engine = None


def smoke():
    """Offscreen: each theme loads; changing the chains, a feel parameter and the window size
    shows in the view. Prints one JSON object per theme"""
    from PySide6.QtCore import QEventLoop, QObject as _QObject
    from PySide6.QtQuick import QQuickItem  # noqa: F401 (the converter for items)
    import time

    app = QGuiApplication(sys.argv[:1])
    pg = Playground(app)

    def spin(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents(QEventLoop.AllEvents, 5)

    for theme in pg.themes:
        pg._params["theme"] = theme
        win = pg.load()
        spin(400)
        strips = win.findChild(_QObject, "strips")
        stage = win.findChild(_QObject, "stage")
        out = {"theme": theme, "loaded": strips is not None,
               "count": strips.property("count") if strips else None}
        pg.set("chains", 12)
        spin(200)
        out["count12"] = strips.property("count") if strips else None
        win.setSnapParam("snapMs", 333)
        out["snapMs"] = win.property("snapMsNow")
        w0 = stage.property("width")
        pg.set("preset", 0)
        spin(200)
        out["stageWidth"] = [w0, stage.property("width")]
        pg.set("chains", 9)
        pg.set("preset", 3)
        print(json.dumps(out), flush=True)
        spin(50)
    pg.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--theme", default="tk")
    parser.add_argument("--preset", type=int, default=3, help="window size: " +
                        ", ".join(f"{i} {p[0]}" for i, p in enumerate(PRESETS)))
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.smoke:
        smoke()
        return
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("zynthian theme playground")
    pg = Playground(app, args.theme, args.preset)
    pg.load()
    code = app.exec()
    pg.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
