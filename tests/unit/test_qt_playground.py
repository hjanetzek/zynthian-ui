"""The theme playground (zynqt/playground, desktop/theme_playground.sh, docs/desktop.md): each theme
loads with the fake models, and changing the number of chains, a scroll feel parameter
(SnapParams) and the window size shows in the view."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def test_the_playground_loads_each_theme_and_follows_its_parameters():
    pytest.importorskip("PySide6.QtQuick")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(REPO / "zynqt" / "playground" / "playground.py"), "--smoke"],
                         capture_output=True, text=True, env=env, timeout=180)
    assert out.returncode == 0, out.stderr[-3000:]
    results = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
    themes = {r["theme"] for r in results}
    assert {"tk", "classic", "slate", "v4", "enterprise"} <= themes, themes
    names = {r["theme"]: r["name"] for r in results}
    assert names["enterprise"] == "EASE" and names["tk"] == "tk", names
    for r in results:
        assert r["loaded"] and r["count"] == 9 and r["count12"] == 12, r
        assert r["snapMs"] == 333, r
        assert r["stageWidth"] == [1280, 800], r       # the Duet preset, then 800x480
    # no QML errors on the way
    assert "TypeError" not in out.stderr and "ReferenceError" not in out.stderr, out.stderr[-3000:]
