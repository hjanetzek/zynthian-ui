"""zynthian_ctrldev_manager's virtual devices (a device drawn on zynthian's screen, the DBM touch
controllers): loaded on demand under "VIRT:<name>", kept with the HID drivers, their state in the
snapshots as theirs, unloaded again."""

import pytest

manager_module = pytest.importorskip("zyngine.zynthian_ctrldev_manager")


class FakeDriver:
    inits = 0

    def __init__(self, state_manager, idev_in, idev_out, surface=None):
        assert idev_in is None and idev_out is None
        self.surface = surface
        self.state = {}
        self.ended = False

    @classmethod
    def get_driver_name(cls):
        return "fake touch"

    def init(self):
        FakeDriver.inits += 1

    def end(self):
        self.ended = True

    def get_state(self):
        return self.state

    def set_state(self, state):
        self.state = dict(state)


@pytest.fixture
def manager():
    m = object.__new__(manager_module.zynthian_ctrldev_manager)
    m.state_manager, m.drivers, m.hid_drivers, m.disabled_devices = None, {}, {}, []
    return m


def test_a_virtual_driver_loads_on_demand_and_keeps_its_state(manager):
    surface = object()
    d = manager.load_virtual_driver("push3", FakeDriver, surface=surface)
    assert d.surface is surface and manager.hid_drivers == {"VIRT:push3": d}
    assert manager.load_virtual_driver("push3", FakeDriver) is d            # (runs already: the same one)
    d.state = {"dbm_document": {"x": 1}}
    assert manager.get_state_drivers() == {"VIRT:push3": {"dbm_document": {"x": 1}}}
    manager.set_state_drivers({"VIRT:push3": {"dbm_document": {"x": 2}}})
    assert d.state == {"dbm_document": {"x": 2}}
    assert manager.unload_virtual_driver("push3") and d.ended and manager.hid_drivers == {}
    manager.set_state_drivers({"VIRT:push3": {"dbm_document": {}}})          # (not loaded: logged, no error)
