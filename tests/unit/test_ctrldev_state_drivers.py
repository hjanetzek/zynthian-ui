"""zynthian_ctrldev_manager.get_state_drivers(): a device whose uid can't be got is logged and
skipped; the log line itself raised UnboundLocalError (`uid`) and lost the whole state."""

from types import SimpleNamespace

import zynautoconnect
from zyngine.zynthian_ctrldev_manager import zynthian_ctrldev_manager


def test_device_without_uid_is_skipped(monkeypatch):
    def uid(izmip):
        if izmip == 3:
            raise IndexError("no such device")
        return f"USB:dev{izmip}"
    monkeypatch.setattr(zynautoconnect, "get_midi_in_uid", uid)
    manager = zynthian_ctrldev_manager.__new__(zynthian_ctrldev_manager)
    manager.drivers = {3: SimpleNamespace(get_state=lambda: {"a": 1}),
                       4: SimpleNamespace(get_state=lambda: {"b": 2})}
    manager.hid_drivers = {}
    assert manager.get_state_drivers() == {"USB:dev4": {"b": 2}}
