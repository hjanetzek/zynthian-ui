"""zynthian_qt_main.py's exit code when it fails: before the last state is read (its modules don't
import, the UI's set-up raises, e.g. zynthian-ui newer than its libzynseq: an undefined symbol)
START_FAILED_EXIT_CODE (204), which the launchers don't count against the last state; after
ZynUI.start (the last state's load) 1, which sets the last state aside (desktop/zynthian_desktop.sh).
The real script in a directory of its own with fakes of zyngui and zynqt, offscreen."""

import os
import shutil
import subprocess
import sys
import textwrap

import pytest

pytest.importorskip("PySide6.QtQml")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAKES = {
    "zyngui/__init__.py": "",
    "zyngui/zynthian_gui_config.py": """
        import os
        if os.environ["FAKE_FAIL"] == "import":
            raise AttributeError("libzynseq.so: undefined symbol: getSequenceElapsed")
        zyngui = None

        def get_env_int(name, default):
            return default

        def init_zyncore():
            pass

        def check_wiring_layout(layouts):
            return False

        touch_navigation = ""
    """,
    "zynqt/__init__.py": "",
    "zynqt/keyboard.py": """
        from PySide6.QtCore import QObject

        class KeyBindingFilter(QObject):
            def __init__(self, ui, parent=None):
                super().__init__(parent)

        def load_bindings():
            pass
    """,
    "zynqt/ui.py": """
        import os
        from PySide6.QtCore import QObject, Signal

        class UserActivityFilter(QObject):
            def __init__(self, ui, parent=None):
                super().__init__(parent)

        WindowCloseFilter = UserActivityFilter

        class ZynUI(QObject):
            mixerSettingsChanged = Signal()

            def __init__(self):
                super().__init__()
                if os.environ["FAKE_FAIL"] == "setup":
                    raise AttributeError("'NoneType' object has no attribute 'getTempo'")
                self.chain_manager = self.bridge = self.state_manager = None
                self.exit_code = 0
                self.theme_name = None

            def start(self):
                raise RuntimeError("the last state's load failed")

            def shutdown(self, save_state=True):
                print(f"SHUTDOWN save_state={save_state}", flush=True)
    """,
    "zynqt/models/__init__.py": "",
    "zynqt/models/mixer.py": """
        class MixerModel:
            def __init__(self, *args, **kwargs):
                pass

            def reload(self):
                pass

        MixerMeters = MixerModel
    """,
    "zynqt/models/organelle.py": """
        from PySide6.QtQuick import QQuickItem

        class OledDisplay(QQuickItem):
            pass
    """,
    "zynqt/theme.py": """
        def theme_selectors(name, qml_dir):
            return "tk", []

        def drop_once_lines():
            pass
    """,
    "zynqt/gui_gc.py": "def start(parent=None):\n    pass\n",
    "zynqt/widget_shim.py": "def register_qml():\n    pass\n",
    "zynqt/remote.py": "def register_qml():\n    pass\n",
    "zynqt/anton_widget.py": """
        def register_qml():
            pass

        def setup(engine):
            return "python"
    """,
    "zynqt/ease_view.py": "def setup_engine(engine):\n    pass\n",
    "zynqt/qml/Main.qml": "import QtQuick\nimport QtQuick.Window\nWindow { width: 100; height: 100 }\n",
}


def run_main(tmp_path, fail):
    for name, text in FAKES.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    shutil.copy(os.path.join(ROOT, "zynthian_qt_main.py"), tmp_path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ZYNTHIAN_", "PYTHON"))}
    env.update(QT_QPA_PLATFORM="offscreen", FAKE_FAIL=fail, XDG_RUNTIME_DIR=str(tmp_path))
    return subprocess.run([sys.executable, str(tmp_path / "zynthian_qt_main.py")], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)


def test_import_failure_exits_204(tmp_path):
    proc = run_main(tmp_path, "import")
    assert proc.returncode == 204, proc.stdout + proc.stderr
    assert "can't start (loading its modules)" in proc.stderr
    assert "undefined symbol: getSequenceElapsed" in proc.stderr


def test_setup_failure_exits_204(tmp_path):
    proc = run_main(tmp_path, "setup")
    assert proc.returncode == 204, proc.stdout + proc.stderr
    assert "can't start (setting up the UI)" in proc.stderr
    assert "getTempo" in proc.stderr


def test_failure_after_the_state_load_started_exits_1(tmp_path):
    proc = run_main(tmp_path, "start")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "the last state's load failed" in proc.stderr
    # Stopped without saving the state (it may be the cause)
    assert "SHUTDOWN save_state=False" in proc.stdout
