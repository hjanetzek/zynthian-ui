"""Snapshot files are written atomically (zynthian_state_manager.write_snapshot_file): a crash,
kill or full disk while writing leaves the previous file whole, no temporary file behind."""

import json
import os
import sys

import pytest


def _module():
    return sys.modules["zyngine.zynthian_state_manager"]


def test_write_is_atomic_when_the_write_fails_midway(tmp_path, monkeypatch, zyncore):
    import builtins
    sm_cls = _module().zynthian_state_manager
    fpath = tmp_path / "last_state.zss"
    fpath.write_text('{"old": true}')
    real_open = builtins.open

    class Crash(Exception):
        pass

    class HalfWriter:
        """A file whose write stops halfway (a crash, a full disk)"""
        def __init__(self, fh):
            self.fh = fh

        def write(self, data):
            self.fh.write(data[:len(data) // 2])
            self.fh.flush()
            raise Crash()

        def __getattr__(self, name):
            return getattr(self.fh, name)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.fh.close()

    def fake_open(path, mode="r", *a, **kw):
        fh = real_open(path, mode, *a, **kw)
        return HalfWriter(fh) if "w" in mode else fh

    monkeypatch.setattr(builtins, "open", fake_open)
    with pytest.raises(Crash):
        sm_cls.write_snapshot_file(str(fpath), json.dumps({"new": "x" * 1000}))
    monkeypatch.setattr(builtins, "open", real_open)
    # The old file whole, no temporary file left
    assert json.loads(fpath.read_text()) == {"old": True}
    assert sorted(os.listdir(tmp_path)) == ["last_state.zss"]
    # And a write that completes replaces it
    sm_cls.write_snapshot_file(str(fpath), '{"new": 1}')
    assert json.loads(fpath.read_text()) == {"new": 1}
    assert sorted(os.listdir(tmp_path)) == ["last_state.zss"]
