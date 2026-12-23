"""jalv engine: the plugin's own window on demand (Processor options > Plugin GUI; docs/desktop.md "Plugin GUIs").

In a session that shows plugin windows (ZYNTHIAN_NATIVE_GUI and DISPLAY) a plugin whose UIs include an X11
UI runs in the console jalv with --x11-ui (zynthian-jalv: no GTK), which answers "ui show|hide|toggle"
with "#GUI> shown|hidden"; plugins with GTK or Qt UIs only, and every plugin outside such a session, run in
the plain console jalv. jalv is faked as a stream, as in test_jalv_state_replies.py.
"""

import os
import sys
import threading
import types
from threading import Event, RLock

import pytest


def jalv_mod():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_jalv"]


def lv2_mod():
    import zyngine.zynthian_engine_jalv  # noqa: F401  (zyngine's import order)
    return sys.modules["zyngine.zynthian_lv2"]


URL = "urn:test:synth"


class FakeJalv:
    """stdin: the engine's commands, answered by answer(cmd) -> lines; stdout: a pipe"""

    def __init__(self, answer):
        self.answer = answer
        self.commands = []
        rfd, self.wfd = os.pipe()
        self.stdout = os.fdopen(rfd, "r")
        self.stdin = self

    def writelines(self, lines):
        for chunk in lines:
            for cmd in chunk.rstrip("\n").split("\n"):
                self.commands.append(cmd)
                out = "".join(line + "\n" for line in self.answer(cmd))
                if out:
                    os.write(self.wfd, out.encode())

    def poll(self):
        return None

    def close(self):
        os.close(self.wfd)


def bare_engine(native_gui="X11UI", name="Test"):
    """An LV2 engine without jalv and without __init__, as __init__ leaves it before set_host_command()"""
    cls = jalv_mod().zynthian_engine_jalv
    eng = cls.__new__(cls)
    eng.name = "Jalv/" + name
    eng.nickname = "JV/" + name
    eng.type = "MIDI Synth"
    eng.plugin_name = name
    eng.plugin_url = URL
    eng.jackname = name + "-01"
    eng.native_gui = native_gui
    eng.native_gui_classes = frozenset()
    eng.native_gui_shown = False
    eng.minimize_native_gui = False
    eng.command_env = {"QT_QPA_PLATFORM": "wayland", "QT_SCALE_FACTOR": "2", "DISPLAY": ":0"}
    eng.config_remote_display = lambda: False
    eng.proc = None
    return eng


@pytest.fixture
def gui_session(monkeypatch):
    """A session that shows plugin windows (desktop/zynthian_desktop_env.sh); the signals sent"""
    monkeypatch.setenv("ZYNTHIAN_NATIVE_GUI", "1")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("ZYNTHIAN_NATIVE_GUI_SCALE", raising=False)
    sent = []
    from zyngine.zynthian_signal_manager import zynsigman
    monkeypatch.setattr(zynsigman, "send_queued", lambda s, ss, **kw: sent.append((s, ss, kw)))
    return sent


@pytest.fixture
def ui_classes(monkeypatch):
    """The plugin's UI classes as zynthian_lv2 gives them (set classes["value"]); the URIs asked"""
    state = {"value": frozenset(), "asked": []}

    def get(url):
        state["asked"].append(url)
        return frozenset(state["value"])
    monkeypatch.setattr(lv2_mod(), "get_plugin_ui_classes", get)
    return state


# --- The command line per UI class ----------------------------------------------------------------

@pytest.mark.parametrize("native_gui, classes", [
    ("X11UI", {"X11UI"}),                      # DPF's, JUCE's (Surge XT), x42's
    ("Qt5UI", {"Qt5UI", "X11UI"}),             # rncbc's synthv1 & co.: the preferred class is Qt's
    ("GtkUI", {"GtkUI", "X11UI"}),
])
def test_a_plugin_with_an_x11_ui_runs_in_console_jalv_x11_ui(gui_session, ui_classes, native_gui, classes):
    ui_classes["value"] = classes
    eng = bare_engine(native_gui)
    eng.set_host_command()
    assert eng.command == ["jalv", "--x11-ui", "-n", "Test-01", URL]
    assert ui_classes["asked"] == [URL]
    # Qt plugins on xcb, none of the session's Qt settings, the real display; nothing of GTK's
    assert eng.command_env["QT_QPA_PLATFORM"] == "xcb"
    assert "QT_SCALE_FACTOR" not in eng.command_env
    assert eng.command_env["DISPLAY"] == ":0"
    assert "GDK_BACKEND" not in eng.command_env and "GTK_THEME" not in eng.command_env
    assert "DPF_SCALE_FACTOR" not in eng.command_env
    eng.proc = object()
    assert eng.has_native_gui()


def test_dpf_plugins_get_the_sessions_gui_scale(gui_session, ui_classes, monkeypatch):
    monkeypatch.setenv("ZYNTHIAN_NATIVE_GUI_SCALE", "1.5")
    ui_classes["value"] = {"X11UI"}
    eng = bare_engine()
    eng.set_host_command()
    assert eng.command[:2] == ["jalv", "--x11-ui"]
    assert eng.command_env["DPF_SCALE_FACTOR"] == "1.5"


@pytest.mark.parametrize("native_gui, classes", [
    ("GtkUI", {"GtkUI"}),                      # GTK 2 (abGate, eq10q)
    ("Qt5UI", {"Qt5UI"}),
    (None, set()),                             # no UI
    (False, {"X11UI"}),                        # broken_ui: off (tuna, 3BandEQ)
])
def test_a_plugin_without_an_x11_ui_runs_in_plain_console_jalv(gui_session, ui_classes, native_gui, classes):
    ui_classes["value"] = classes
    eng = bare_engine(native_gui)
    eng.set_host_command()
    assert eng.command == ["jalv", "-n", "Test-01", URL]
    assert eng.command_env["QT_QPA_PLATFORM"] == "offscreen"
    eng.proc = object()
    assert not eng.has_native_gui()


@pytest.mark.parametrize("env", [{}, {"ZYNTHIAN_NATIVE_GUI": "0", "DISPLAY": ":0"}, {"ZYNTHIAN_NATIVE_GUI": "1"}])
def test_without_a_gui_session_plain_console_jalv(monkeypatch, ui_classes, env):
    for name in ("ZYNTHIAN_NATIVE_GUI", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    ui_classes["value"] = {"X11UI"}
    eng = bare_engine()
    eng.set_host_command()
    assert eng.command == ["jalv", "-n", "Test-01", URL]
    assert "--x11-ui" not in eng.command
    assert eng.command_env["QT_QPA_PLATFORM"] == "offscreen"
    assert eng.command_env["DISPLAY"] == "X"        # as before: headless Qt plugins
    # the plugin's UIs aren't looked up (no lilv world for it)
    assert ui_classes["asked"] == []
    eng.proc = object()
    assert not eng.has_native_gui()


# --- Show, hide, the person's close (#GUI>) ------------------------------------------------------

def until(cond):
    for _ in range(200):
        if cond():
            return True
        threading.Event().wait(0.01)
    return False


def window_answer(cmd):
    """jalv --x11-ui with an X display"""
    if cmd in ("ui show", "ui toggle"):
        return ["#GUI> shown"]
    if cmd == "ui hide":
        return ["#GUI> hidden"]
    return []


@pytest.fixture
def engine(gui_session, ui_classes):
    """An engine with an X11 UI, started as jalv --x11-ui, reading a FakeJalv"""
    ui_classes["value"] = {"X11UI"}
    eng = bare_engine()
    eng.set_host_command()
    eng.command_prompt = ">"
    eng.ctr_index_only_until = 0.0
    eng.proc_exit = False
    eng.restart_lock = RLock()
    eng.state_cmd_done = Event()
    eng.state_cmd_done.set()
    eng.state_cmd_result = None
    eng.state_cmd_pending = None
    eng.fake = FakeJalv(window_answer)
    eng.proc = eng.fake
    reader = threading.Thread(target=eng.proc_poll_thread_task, daemon=True)
    reader.start()
    yield eng
    eng.proc_exit = True
    eng.fake.close()
    reader.join(2)


def gui_signals(sent, engine):
    from zyngine.zynthian_signal_manager import zynsigman
    assert all((s, ss) == (zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI) and kw["engine"] is engine
               for s, ss, kw in sent)
    return len(sent)


def tk_titles(engine):
    from zyngui.zynthian_gui_processor_options import zynthian_gui_processor_options
    engine.custom_gui_fpath = None
    engine.options = {"replace": True}
    proc = types.SimpleNamespace(eng_code=engine.nickname, type=engine.type, name="Test", chain=None,
                                 engine=engine, controllers_dict={})
    screen = zynthian_gui_processor_options.__new__(zynthian_gui_processor_options)
    screen.processor = proc
    screen.last_random = {}
    screen.zyngui = types.SimpleNamespace(state_manager=types.SimpleNamespace())
    try:
        zynthian_gui_processor_options.fill_list(screen)
    except AttributeError:
        pass  # the base selector's part (no Tk here): the list is filled by then
    return [entry[2] for entry in screen.list_data]


def test_show_and_hide(engine, gui_session):
    assert "\u2610 Plugin GUI" in tk_titles(engine)
    engine.show_native_gui()            # toggle: show
    assert engine.fake.commands[-1] == "ui show"
    assert until(lambda: engine.native_gui_shown)
    assert "\u2612 Plugin GUI" in tk_titles(engine)
    engine.show_native_gui()            # toggle: hide
    assert engine.fake.commands[-1] == "ui hide"
    assert until(lambda: not engine.native_gui_shown)
    # a signal per change: show, hide (the assumed states; a "#GUI> shown" read late, after the hide was
    # assumed, flips the mark once more until its "#GUI> hidden")
    assert gui_signals(gui_session, engine) in (2, 4)


def test_closed_by_the_person(engine, gui_session):
    engine.show_native_gui(True)
    assert until(lambda: engine.native_gui_shown)
    sent = gui_signals(gui_session, engine)
    # The person closes the window: jalv says so by itself (and frees the UI)
    os.write(engine.fake.wfd, b"#GUI> hidden\n")
    assert until(lambda: not engine.native_gui_shown)
    assert gui_signals(gui_session, engine) == sent + 1
    assert "\u2610 Plugin GUI" in tk_titles(engine)
    # shown again on the next show (jalv makes the UI again with the current values)
    engine.show_native_gui()
    assert engine.fake.commands[-1] == "ui show"
    assert until(lambda: engine.native_gui_shown)


@pytest.mark.parametrize("reason", ["the plugin has no X11 UI", "the UI didn't instantiate"])
def test_a_ui_jalv_cant_show_isnt_offered_any_more(engine, gui_session, reason):
    engine.fake.answer = lambda cmd: [f"error: no plugin window: {reason}", "#GUI> hidden"] \
        if cmd == "ui show" else []
    engine.show_native_gui(True)
    assert until(lambda: not engine.has_native_gui())
    assert until(lambda: not engine.native_gui_shown)
    assert not any("Plugin GUI" in t for t in tk_titles(engine))
    assert gui_signals(gui_session, engine)


def test_no_x_display_keeps_the_option(engine, gui_session):
    engine.fake.answer = lambda cmd: ["error: no plugin window: no X display", "#GUI> hidden"] \
        if cmd == "ui show" else []
    engine.show_native_gui(True)
    assert until(lambda: not engine.native_gui_shown)
    assert engine.has_native_gui()


def test_messages_name_jalv(engine):
    assert engine.program == "jalv"


# --- zynthian_lv2: all the installed UI classes ---------------------------------------------------

class FakeUI:
    def __init__(self, binary, classes):
        self.binary = binary
        self.classes = classes

    def get_binary_uri(self):
        return "file://" + self.binary if self.binary else None

    def get_classes(self):
        return ["http://lv2plug.in/ns/extensions/ui#" + c for c in self.classes]


def test_installed_ui_classes(tmp_path):
    so = tmp_path / "synth_ui.so"
    so.write_bytes(b"")
    uis = [FakeUI(str(so), ["Qt5UI"]), FakeUI(str(so), ["X11UI"]),
           FakeUI(str(tmp_path / "missing_ui.so"), ["GtkUI"])]   # built without its GUI
    assert lv2_mod()._installed_ui_classes(uis) == (True, {"Qt5UI", "X11UI"})
    assert lv2_mod()._installed_ui_classes([]) == (False, set())
