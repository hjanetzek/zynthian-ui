"""The autosave and the recovery after an unclean exit (zyngine.zynthian_autosave), on a fake state
manager: the session marker, the offer only after an unclean exit with an autosave, the dirty check,
no autosave while busy, YES/NO. The real state manager's part (atomic writes, get_state): in
tests/integration/test_autosave_state.py."""

import os
from types import SimpleNamespace

import pytest

from zyngine import zynthian_autosave as za


class FakeSM:
    def __init__(self, snapshot_dir):
        self.snapshot_dir = str(snapshot_dir)
        self.busy = set()
        self.exit_flag = False
        self.last_snapshot_count = 0
        self.zs3 = {"zs3-0": {"title": "Last state", "v": 0}}
        self.value = 1
        self.loaded = []
        self.get_state_calls = 0

    def get_state(self, busy_details=True):
        assert busy_details is False
        self.get_state_calls += 1
        self.zs3["zs3-0"] = {"title": "Last state", "v": self.value}
        return {"value": self.value, "zs3": self.zs3}

    @staticmethod
    def write_snapshot_file(fpath, data):
        with open(fpath, "w") as fh:
            fh.write(data)

    def load_snapshot(self, fpath):
        self.loaded.append(fpath)
        return {"loaded": fpath}


@pytest.fixture
def sm(tmp_path):
    return FakeSM(tmp_path)


@pytest.fixture
def autosave(sm):
    return za.zynthian_autosave(sm, interval=90)


def exists(sm, name):
    return os.path.isfile(os.path.join(sm.snapshot_dir, name))


def touch(sm, name, text="{}"):
    with open(os.path.join(sm.snapshot_dir, name), "w") as fh:
        fh.write(text)


# Session marker and the offer

def test_first_start_writes_the_marker_and_offers_nothing(sm, autosave):
    assert autosave.begin_session() is None
    assert exists(sm, ".running")


def test_clean_exit_removes_marker_and_autosave(sm, autosave):
    autosave.begin_session()
    touch(sm, "autosave.zss")
    autosave.end_session()
    assert not exists(sm, ".running")
    assert not exists(sm, "autosave.zss")
    # The next start: nothing to offer
    assert za.zynthian_autosave(sm).begin_session() is None


def test_unclean_exit_with_autosave_offers_it_once(sm, autosave):
    autosave.begin_session()
    touch(sm, "autosave.zss", '{"unsaved": 1}')
    # kill -9: no end_session. The next start keeps the autosave as recovery-autosave.zss
    nxt = za.zynthian_autosave(sm)
    offer = nxt.begin_session()
    assert offer == os.path.join(sm.snapshot_dir, "recovery-autosave.zss")
    assert not exists(sm, "autosave.zss")
    assert open(offer).read() == '{"unsaved": 1}'
    # Declined, then a clean exit: not offered again, the file kept
    nxt.decline(offer)
    nxt.end_session()
    assert za.zynthian_autosave(sm).begin_session() is None
    assert exists(sm, "recovery-autosave.zss")


def test_unclean_exit_without_autosave_offers_nothing(sm, autosave):
    autosave.begin_session()
    assert za.zynthian_autosave(sm).begin_session() is None


def test_stray_autosave_without_marker_is_not_offered(sm, autosave):
    touch(sm, "autosave.zss")
    assert autosave.begin_session() is None
    assert not exists(sm, "autosave.zss")


def test_yes_loads_the_recovery_file_and_keeps_it_unsaved(sm, autosave):
    offer = os.path.join(sm.snapshot_dir, "recovery-autosave.zss")
    touch(sm, "recovery-autosave.zss")
    assert autosave.recover(offer) == {"loaded": offer}
    assert sm.loaded == [offer]
    # The state manager reports the load: a recovered autosave is unsaved, the next tick writes it
    autosave.note_loaded(offer)
    assert autosave.tick() is True
    assert exists(sm, "autosave.zss")


def test_recovery_text_names_the_time(sm, autosave):
    touch(sm, "recovery-autosave.zss")
    os.utime(os.path.join(sm.snapshot_dir, "recovery-autosave.zss"))
    text = autosave.recovery_text()
    assert text.startswith("Recover unsaved session (autosave from ")
    assert text[-7:-5].isdigit() and text[-5] == ":"


# Dirty check

def test_baseline_then_writes_only_on_changes(sm, autosave):
    autosave.begin_session()
    # The first tick takes the started state as the baseline
    assert autosave.tick() is False
    assert not exists(sm, "autosave.zss")
    assert autosave.tick() is False
    sm.value = 2
    assert autosave.tick() is True
    assert exists(sm, "autosave.zss")
    mtime = os.path.getmtime(os.path.join(sm.snapshot_dir, "autosave.zss"))
    assert autosave.tick() is False
    assert os.path.getmtime(os.path.join(sm.snapshot_dir, "autosave.zss")) == mtime
    assert autosave.writes == 1


def test_save_removes_the_autosave_and_resets_the_baseline(sm, autosave):
    autosave.tick()
    sm.value = 2
    assert autosave.tick() is True
    autosave.note_saved(os.path.join(sm.snapshot_dir, "000", "001-x.zss"))
    assert not exists(sm, "autosave.zss")
    assert autosave.tick() is False      # baseline: the saved state
    assert not exists(sm, "autosave.zss")
    sm.value = 3
    assert autosave.tick() is True


def test_load_takes_the_loaded_state_as_baseline(sm, autosave):
    autosave.tick()
    sm.value = 2
    autosave.tick()
    sm.value = 5
    autosave.note_loaded(os.path.join(sm.snapshot_dir, "000", "001-x.zss"))
    assert autosave.tick() is False
    assert not exists(sm, "autosave.zss")


def test_autosave_keeps_zs3_0(sm, autosave):
    before = sm.zs3["zs3-0"]
    sm.value = 7
    autosave.tick()
    assert sm.zs3["zs3-0"] is before


# Busy and exit

def test_skipped_while_busy(sm, autosave):
    autosave.tick()
    sm.value = 2
    sm.busy.add("load snapshot")
    autosave.due = 0
    calls = sm.get_state_calls
    # The thread's loop: no tick while busy, retried soon
    autosave.stop_event.clear()
    stop = autosave.stop_event
    waits = iter([False, True])
    autosave.stop_event = SimpleNamespace(wait=lambda t: next(waits), is_set=lambda: False,
                                          set=stop.set, clear=stop.clear)
    autosave._run()
    assert sm.get_state_calls == calls
    assert not exists(sm, "autosave.zss")
    assert autosave.due > 0


def test_discarded_when_a_load_starts_meanwhile(sm, autosave):
    autosave.tick()
    sm.value = 2
    real = sm.get_state

    def get_state(busy_details=True):
        state = real(busy_details)
        sm.last_snapshot_count += 1      # a load ran while the state was taken
        return state

    sm.get_state = get_state
    assert autosave.tick() is False
    assert not exists(sm, "autosave.zss")


def test_off_with_interval_0(sm):
    a = za.zynthian_autosave(sm, interval=0)
    a.start()
    assert a.thread is None


def test_thread_writes_and_stops(sm, autosave, monkeypatch):
    monkeypatch.setattr(za, "BASELINE_DELAY", 0)
    autosave.interval = 0.01
    autosave.start()
    try:
        import time
        deadline = time.monotonic() + 10
        while autosave.last_hash is None and time.monotonic() < deadline:
            time.sleep(0.05)
        sm.value = 9
        while not exists(sm, "autosave.zss") and time.monotonic() < deadline:
            time.sleep(0.05)
        assert exists(sm, "autosave.zss")
    finally:
        autosave.stop()
    assert autosave.thread is None
