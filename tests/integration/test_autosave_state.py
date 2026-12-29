"""The autosave on the real state manager: a stable dirty check (get_state twice, same JSON), zs3-0 left
as it was, a save or load superseding the autosave, the session files not taken as the loaded
snapshot's name."""

import json
import os


def test_autosave_on_the_real_state_manager(state_manager):
    sm = state_manager
    a = sm.autosave
    os.makedirs(sm.snapshot_dir, exist_ok=True)
    assert a.begin_session() is None
    sm.save_zs3("zs3-0", "Last state")
    zs3_0 = sm.zs3["zs3-0"]
    # A stable state: get_state twice gives the same JSON (no volatile data in the dirty check)
    assert a.get_state_json() == a.get_state_json()
    assert sm.zs3["zs3-0"] is zs3_0
    assert a.tick() is False          # baseline
    assert a.tick() is False          # unchanged
    sm.zs3["zs3-5"] = {"title": "a change", "active_chain": 0, "global": {}}
    assert a.tick() is True
    assert os.path.isfile(a.autosave_fpath)
    state = json.load(open(a.autosave_fpath))
    assert "zs3-5" in state["zs3"]
    # The autosave loads, and is not taken as the loaded snapshot's name
    sm.last_snapshot_fpath = "/x/000/001-song.zss"
    assert sm.load_snapshot(a.autosave_fpath) is not None
    assert sm.last_snapshot_fpath != a.autosave_fpath
    # A save supersedes it
    fpath = os.path.join(sm.snapshot_dir, "000", "002-saved.zss")
    os.makedirs(os.path.dirname(fpath), exist_ok=True)
    assert sm.save_snapshot(fpath)
    assert not os.path.isfile(a.autosave_fpath)
    assert sm.last_snapshot_fpath == fpath
    assert a.tick() is False          # baseline: the saved state
    a.end_session()
    assert not os.path.isfile(a.marker_fpath)
