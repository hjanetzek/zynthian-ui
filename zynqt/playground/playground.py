#!/usr/bin/env python3
"""The theme playground: the Qt UI's real theme QML (zynqt/qml and its +theme directories) with fake
models (zynqt/playground/fakes.py), no zynthian behind it (no chain manager, JACK, OSC), and a
sidebar to change live what the screens depend on: theme, layout, window size and scale, the
number of chains, pads and their names, the scroll feel (SnapParams.qml), animations. "Copy
params" prints the current values (and puts them on the clipboard) to make them the defaults.

    desktop/theme_playground.sh [--theme NAME] [--preset N]

Screens: the mixer / launcher, chain control (FakeChainControl.qml: chains, the side pane, the
page list or the Grid layout), the arranger (fakes.FakeArrangerBackend: a song, two pads), the note view (its song falling);
more go into SCREENS here and the screens list in Playground.qml.
The stage reloads when a QML file changes (the parameters kept; --no-reload: not). docs/desktop.md, "The theme playground".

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
from zynqt.theme import available_themes, display_name, theme_selectors  # noqa: E402

QML_DIR = os.path.join(REPO, "zynqt", "qml")
PLAYGROUND_QML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Playground.qml")

# Window sizes: name, width, height, device pixel ratio (the screen's own scale), physical pixels
# per mm (the screen's size: the V5's 7", the V4's 3.5", a 10.1" tablet, the Duet's 216x135 mm as
# its compositor reports it, a 6.3" phone, a 7" panel)
PRESETS = [
    ("800x480 (V5 kit)", 800, 480, 1.0, 5.25),
    ("480x320 (V4 kit)", 480, 320, 1.0, 6.5),
    ("1280x800", 1280, 800, 1.0, 5.9),
    ("1920x1200 @1.5 (Duet)", 1920, 1200, 1.5, 8.89),
    ("2400x1080 @2.75 (phone landscape)", 2400, 1080, 2.75, 16.4),
    ("1024x600", 1024, 600, 1.0, 6.7),
]
SCREENS = ["launcher", "mixer", "chain_control", "arranger", "notes"]
# Chain control's layouts the playground fakes (ZYNTHIAN_QT_CONTROL_LAYOUT)
CONTROL_LAYOUTS = ["v5", "grid", "grid4x2"]


class Playground(QObject):
    """The playground's state, kept across theme changes (each loads a new engine: the theme's
    singletons and file selectors are per engine)"""
    paramsChanged = Signal()

    def __init__(self, app, theme="tk", preset=3, screen="launcher", layout="daw"):
        super().__init__()
        self.app = app
        self.engine = None
        fakes.register_qml_types()
        self._params = {
            "theme": theme, "layout": layout, "preset": preset, "width": PRESETS[preset][1],
            "height": PRESETS[preset][2], "dpr": PRESETS[preset][3], "ppmm": PRESETS[preset][4], "uiScale": 1.0,
            "screen": screen, "chains": 9, "midiOnly": 6, "phrases": 16, "visiblePads": 0,
            "visibleChains": 0, "titleLength": 7, "activeChain": -1, "phrase": 0, "animations": True,
            # chain control
            "controlLayout": "grid", "ccChain": 0, "ccItems": 3, "selectMode": False, "longNames": False,
            "ccWidget": False, "ccPane": True, "ccQtWidget": False,
            "touchSize": 1.0, "multitouch": True,
            # the arranger (fakes.FakeArrangerBackend)
            "arBars": 40, "arTracks": 3,
        }
        # the SnapParams values changed in the sidebar (re-applied after a theme change)
        self._snap = {}
        self.strips = fakes.Strips([])
        self.main = fakes.Strips([0], main=True)
        self.launcher = fakes.Launcher()
        self.zyn = fakes.Zyn(self.launcher)
        self.meters = fakes.Meters(), fakes.Meters()
        self.arranger = None
        self._apply_models()

    # -- QML ---------------------------------------------------------------------------------------

    @Property("QVariantMap", notify=paramsChanged)
    def params(self):
        return self._params

    # --shot: the window as large as the stage at 100 %
    shot_mode = False

    @Property(bool, constant=True)
    def shotMode(self):
        return self.shot_mode

    @Property("QVariantMap", notify=paramsChanged)
    def snap(self):
        return self._snap

    @Property("QVariantList", constant=True)
    def themes(self):
        return available_themes(QML_DIR)

    @Property("QVariantList", constant=True)
    def themeNames(self):
        """The themes' names for the user, in the order of themes"""
        return [display_name(t) for t in available_themes(QML_DIR)]

    @Property("QVariantList", constant=True)
    def presets(self):
        return [p[0] for p in PRESETS]

    @Property("QVariantList", constant=True)
    def screens(self):
        return SCREENS

    @Property("QVariantList", constant=True)
    def controlLayouts(self):
        return CONTROL_LAYOUTS

    @Slot(str, "QVariant")
    def set(self, name, value):
        if self._params.get(name) == value:
            return
        self._params[name] = value
        if name == "preset" and 0 <= value < len(PRESETS):
            _, self._params["width"], self._params["height"], self._params["dpr"], self._params["ppmm"] = PRESETS[value]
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
        ar = (int(p["arBars"]), int(p["arTracks"]))
        if self.arranger is None or getattr(self.arranger, "_fake_size", None) != ar:
            if self.arranger is not None:
                self.arranger.hide()
            if getattr(self, "note_view", None) is not None:
                self.note_view.hide()
            self.arranger, self.note_view = fakes.note_view(*ar)
            self.arranger._fake_size = ar
            self.zyn.arrangerModel = self.arranger
            self.zyn.noteViewModel = self.note_view
        self.zyn.visible = int(p["visibleChains"])
        self.zyn.screen = p["screen"]
        self.zyn.changed.emit()

    # -- reloading on edits ------------------------------------------------------------------------

    def watch(self, interval=400):
        """Reload the stage (a new engine, the parameters kept) when a QML file of the UI or the
        playground changes: their modification times polled (editors replace files, which a file
        watcher loses)"""
        self._mtimes = self._qml_mtimes()
        self._watch = QTimer(self, interval=interval)
        self._watch.timeout.connect(self._check_files)
        self._watch.start()

    @staticmethod
    def _qml_mtimes():
        out = {}
        for top in (QML_DIR, os.path.dirname(PLAYGROUND_QML)):
            for d, _, files in os.walk(top):
                for f in files:
                    if f.endswith((".qml", "qmldir", ".js")):
                        path = os.path.join(d, f)
                        try:
                            out[path] = os.stat(path).st_mtime_ns
                        except OSError:
                            pass
        return out

    def _check_files(self):
        now = self._qml_mtimes()
        if now != self._mtimes:
            changed = sorted(p for p in set(now) | set(self._mtimes) if now.get(p) != self._mtimes.get(p))
            self._mtimes = now
            print("reloading: " + ", ".join(os.path.relpath(p, REPO) for p in changed), flush=True)
            try:
                self.load()
            except SystemExit as e:
                print(f"reload failed: {e} (fix the file, it reloads on the next save)", flush=True)

    # -- the engine --------------------------------------------------------------------------------

    def load(self):
        old = self.engine
        name, selectors = theme_selectors(self._params["theme"], QML_DIR)
        engine = QQmlApplicationEngine()
        selector = QQmlFileSelector(engine)
        selector.setExtraSelectors(selectors)
        engine._selector = selector
        engine.warnings.connect(lambda ws: [print(f"QML: {w.toString()}", file=sys.stderr, flush=True) for w in ws])
        ctx = engine.rootContext()
        for prop, obj in (("pg", self), ("zyn", self.zyn), ("mixerStrips", self.strips),
                          ("mainStrip", self.main), ("mixerMeters", self.meters[0]),
                          ("mainMeters", self.meters[1])):
            ctx.setContextProperty(prop, obj)
        engine.load(QUrl.fromLocalFile(PLAYGROUND_QML))
        if not engine.rootObjects():
            engine.deleteLater()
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
        box = win.findChild(_QObject, "themeBox")
        out = {"theme": theme, "loaded": strips is not None,
               "count": strips.property("count") if strips else None,
               "name": box.property("currentText") if box else None}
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


def shot(pg, win, path):
    """The stage at its size (the window made large enough to show it at 100 %)"""
    stage = win.findChild(QObject, "stage")
    img = win.grabWindow()
    x, y = int(stage.property("x")) + 340, int(stage.property("y"))
    w = int(round(pg._params["width"] / pg._params["dpr"]))
    h = int(round(pg._params["height"] / pg._params["dpr"]))
    img.copy(x, y, w, h).save(path)
    print(f"saved {path} ({w}x{h})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--theme", default="tk")
    parser.add_argument("--preset", type=int, default=3, help="window size: " +
                        ", ".join(f"{i} {p[0]}" for i, p in enumerate(PRESETS)))
    parser.add_argument("--screen", default="launcher", choices=SCREENS)
    parser.add_argument("--layout", default="daw", choices=["keypad", "daw"])
    parser.add_argument("--set", action="append", default=[], metavar="NAME=JSON",
                        help="a parameter (e.g. --set ccItems=5 --set controlLayout='\"v5\"')")
    parser.add_argument("--prop", action="append", default=[], metavar="OBJECT.PROP=JSON",
                        help="set a property of a QML object by objectName before the shot "
                        "(e.g. --prop chainPane.chainsShown=true)")
    parser.add_argument("--shot", metavar="PNG", help="save the stage (the window at its real size) and exit")
    parser.add_argument("--no-reload", action="store_true", help="don't reload when a QML file changes")
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.smoke:
        smoke()
        return
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("zynthian theme playground")
    pg = Playground(app, args.theme, args.preset, args.screen, args.layout)
    for item in args.set:
        name, _, value = item.partition("=")
        try:
            value = json.loads(value)
        except ValueError:
            pass
        pg._params[name] = value
    pg._apply_models()
    pg.shot_mode = bool(args.shot)
    win = pg.load()
    def set_props():
        for item in args.prop:
            target, _, value = item.partition("=")
            obj_name, _, prop = target.rpartition(".")
            obj = win.findChild(QObject, obj_name)
            if obj is None:
                print(f"no object {obj_name}", flush=True)
                continue
            obj.setProperty(prop, json.loads(value))
    if args.prop:
        QTimer.singleShot(600, set_props)
    if args.shot:
        QTimer.singleShot(1200, lambda: (shot(pg, win, args.shot), app.quit()))
    if not args.no_reload:
        pg.watch()
    code = app.exec()
    pg.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
