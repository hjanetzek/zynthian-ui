"""Third-party zynthian widgets (Tk code: zyngui:widget bundles, user widgets) in the Qt UI through
the widget shim of an external package, uniwidgets (declarations drawn natively, and a tkinter
stand-in painted by Qt for Tk widgets). Its hook, uniwidgets.hook, is imported from Python's path
(a system install); ZYNTHIAN_QT_WIDGET_SHIM, if set, is a directory put first on that path (a
development checkout or a deploy). Without the package, or if it fails to load, such widgets show
the "can't show" note as before.

The shim gets the chain control's widget slot: ChainControl asks it for pages whose processor
has a widget without a Qt view (widgetType "tk"), and passes it the refresh, knobs, switches
and CUIAs first, as zynthian_gui_control does with its widgets."""

import importlib
import logging
import os
import sys

ENV = "ZYNTHIAN_QT_WIDGET_SHIM"
HOOK = "uniwidgets.hook"

_hook = None
_tried = False
# What the UI tells widgets about the device (set_host_info): {"multitouch": bool}
_host_info = {}


def hook():
    """The shim's hook module (uniwidgets.hook), None without it"""
    global _hook, _tried
    if _tried:
        return _hook
    _tried = True
    path = os.environ.get(ENV, "").strip()
    if path:
        path = os.path.expanduser(path)
        if path not in sys.path:
            sys.path.insert(0, path)
    where = path or "Python's path"
    try:
        _hook = importlib.import_module(HOOK)
    except ModuleNotFoundError as e:
        if not (e.name and HOOK.startswith(e.name)):
            logging.exception(f"Can't load the widget shim from {where}: {e}")
        elif path:
            logging.error(f"No widget shim (uniwidgets) in {path} or on Python's path")
        else:
            logging.info("No widget shim (uniwidgets not installed)")
    except Exception as e:
        logging.exception(f"Can't load the widget shim from {where}: {e}")
    if _hook is not None:
        src = os.path.dirname(os.path.dirname(getattr(_hook, "__file__", "") or ""))
        logging.info(f"Widget shim {HOOK} from {src} (API {getattr(_hook, 'API_VERSION', '?')})")
        _pass_host_info()
    return _hook


def set_host_info(**info):
    """The device's traits for widgets (multitouch: several fingers at once; without it a
    widget's keys can latch, docs/qt-touch.md): kept, and passed to the hook's
    set_host_info(info) if it has one (now, or when it loads)"""
    _host_info.update(info)
    if _hook is not None:
        _pass_host_info()


def host_info():
    return dict(_host_info)


def _pass_host_info():
    f = getattr(_hook, "set_host_info", None)
    if callable(f):
        try:
            f(dict(_host_info))
        except Exception as e:
            logging.exception(f"Widget shim host info: {e}")


def register_qml():
    """Before the QML engine loads"""
    h = hook()
    if h is not None:
        try:
            h.register_qml()
        except Exception as e:
            logging.exception(f"Widget shim QML types: {e}")


def create_view(chain_control):
    """The shim's view for a ChainControl, None without the shim"""
    h = hook()
    if h is None:
        return None
    try:
        return h.create_view(chain_control)
    except Exception as e:
        logging.exception(f"Widget shim view: {e}")
        return None
