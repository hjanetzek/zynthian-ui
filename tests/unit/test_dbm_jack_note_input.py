"""DrivenByMoss's real-time JACK note input (zyngine/ctrldev/dbm_zynthian/jack_notes.py): the core's client
"dbm_<model>" (in_1: the controller's MIDI, out_1: its notes).

- On a MIDI device it is the driver's externally owned midiproc (zynthian_ctrldev_base.set_external_midiproc):
  not spawned nor terminated by the driver; autoconnect connects the device to in_1 and out_1 to the device's
  zmip while the client is there, else the device to the zmip directly. One device, one uid.
- Of a device without a MIDI port (the Maschines over libdbm_nihost) out_1 is a MIDI input device of its own,
  treated as hardware (uid: the port's name), on which no driver autoloads.
- A device without a stored state starts in active chain mode, also in a slot another device had in MULTI;
  a stored mode (the ZS3's, or its own slot's) is kept. MPE as for any device."""

from types import SimpleNamespace

import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from zyngine.ctrldev import zynthian_ctrldev_base as ctrldev_base
from zyngine.zynthian_ctrldev_manager import zynthian_ctrldev_manager
from tests.unit.test_mpe_keygrid_device import graph, zmip_of  # noqa: F401 (fixture)

pytestmark = pytest.mark.unit

DEVICE = "jackrtpmidid:rtpmidi_out"     # (a network MIDI port: autoconnect takes it as hardware; the controller)
JAM_NOTES = "dbm_maschine_jam:out_1"


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("dbm_maschine_jam:out_1", True),
    ("dbm_push2:out_1", True),
    ("dbm_push2:in_1", False),
    ("dbm_:out_1", False),
    ("xdbm_push2:out_1", False),
    ("dbm_push2:out_2", False),
    (None, False),
])
def test_note_ports_are_recognised(name, expected):
    assert zac.is_dbm_note_port_name(name) is expected


def test_client_name_of_a_driver():
    pytest.importorskip("drivenbymoss")  # dbm_zynthian imports the binding (not in CI's default job)
    from zyngine.ctrldev.dbm_zynthian import jack_notes
    assert jack_notes.client_name("zynthian_ctrldev_dbm_maschine_jam") == "dbm_maschine_jam"
    assert jack_notes.client_name("zynthian_ctrldev_dbm_push2") == "dbm_push2"
    assert jack_notes.CLIENT_PREFIX == zac.DBM_NOTE_CLIENT_PREFIX and jack_notes.OUT_PORT == zac.DBM_NOTE_PORT


def test_note_clients_get_a_prompt_pass():
    port = SimpleNamespace(name="dbm_push2:in_1", is_midi=True, is_physical=False, aliases=[])
    assert zac.prompt_pass_port(port)


# ---------------------------------------------------------------------------
# The external midiproc of a driver (zynthian_ctrldev_base)
# ---------------------------------------------------------------------------

class Driver(ctrldev_base.zynthian_ctrldev_base):
    dev_ids = []

    def midiproc_task(self, jackname):     # (a driver with a task of its own: not run for an external one)
        raise AssertionError("not spawned")


@pytest.fixture
def driver(monkeypatch):
    requests = []
    monkeypatch.setattr(zynautoconnect, "request_midi_connect", lambda *args, **kwargs: requests.append(True))

    def no_process(*args, **kwargs):
        raise AssertionError("no process for an external midiproc")
    monkeypatch.setattr(ctrldev_base.mp, "Process", no_process)
    state = SimpleNamespace(chain_manager=None, zynseq=None)
    d = Driver(state, 0, 0)
    d.requests = requests
    return d


def test_external_midiproc_is_neither_spawned_nor_terminated(driver):
    driver.set_external_midiproc("dbm_push2")
    assert driver.has_external_midiproc() and driver.midiproc and driver.midiproc_jackname == "dbm_push2"
    driver.init_midiproc()
    assert driver.requests == [True], "autoconnect interposes it"
    driver.end_midiproc()
    assert driver.midiproc is None and driver.midiproc_jackname is None
    assert driver.requests == [True, True], "and takes it out again"


# ---------------------------------------------------------------------------
# autoconnect
# ---------------------------------------------------------------------------

def add_client(graph, client):
    graph.jack.ports.append(zac_port(f"{client}:in_1", is_output=False))
    return graph.jack.add(f"{client}:out_1")


def zac_port(name, is_output):
    from tests.unit.test_mpe_keygrid_device import FakePort
    return FakePort(name, is_output)


def interposing_driver(jackname="dbm_push2"):
    return SimpleNamespace(midiproc=ctrldev_base.EXTERNAL_MIDIPROC, midiproc_jackname=jackname)


def test_interposed_between_the_device_and_its_zmip(graph):
    graph.jack.add(DEVICE)
    graph.sm.ctrldev_manager.drivers[0] = interposing_driver()
    add_client(graph, "dbm_push2")
    graph.run()
    assert zmip_of(DEVICE) == 0
    assert (DEVICE, "dbm_push2:in_1") in graph.jack.connections
    assert ("dbm_push2:out_1", "ZynMidiRouter:dev0_in") in graph.jack.connections
    assert (DEVICE, "ZynMidiRouter:dev0_in") not in graph.jack.connections
    assert zmip_of("dbm_push2:out_1") is None, "Not a device of its own: one device, one uid"


def test_without_its_client_the_device_goes_to_its_zmip(graph):
    graph.jack.add(DEVICE)
    graph.sm.ctrldev_manager.drivers[0] = interposing_driver()
    graph.run()
    assert (DEVICE, "ZynMidiRouter:dev0_in") in graph.jack.connections
    # the controller starts: its client is interposed
    add_client(graph, "dbm_push2")
    graph.run()
    assert (DEVICE, "dbm_push2:in_1") in graph.jack.connections
    assert ("dbm_push2:out_1", "ZynMidiRouter:dev0_in") in graph.jack.connections
    assert zmip_of("dbm_push2:out_1") is None


def test_notes_of_a_device_without_midi_port_are_a_device(graph):
    graph.sm.ctrldev_manager.hid_drivers = {"HID:17cc:1500": SimpleNamespace(
        jack_note_client="dbm_maschine_jam", get_driver_name=lambda: "DrivenByMoss Maschine JAM")}
    graph.flags[(0, "acti")] = 0    # (the slot's previous device was in MULTI)
    port = add_client(graph, "dbm_maschine_jam")
    graph.run()
    zmip = zmip_of(JAM_NOTES)
    assert zmip == 0
    assert port.aliases == [JAM_NOTES, "DrivenByMoss Maschine JAM"], "The uid is the port's name"
    assert (JAM_NOTES, "ZynMidiRouter:dev0_in") in graph.jack.connections
    assert graph.flags[(0, "acti")] == 1 and zac.devices_in_mode[0] == 1, "A fresh uid: active chain mode"
    assert zac.get_midi_in_devid(zmip) is None, "No device ID a driver could have"


def test_notes_of_a_device_without_midi_port_as_mpe_device(graph):
    """MPE as for any device: "MPE device" on: MULTI, its zone"""
    zac.mpe_device_uids[JAM_NOTES] = True
    add_client(graph, "dbm_maschine_jam")
    graph.run()
    assert graph.flags[(0, "acti")] == 0 and graph.flags[(0, "mpe")] == (15, 0)


# ---------------------------------------------------------------------------
# Active chain mode for a fresh device
# ---------------------------------------------------------------------------

def test_a_device_in_another_devices_slot_starts_in_active_chain_mode(graph):
    graph.jack.add("QmidiNet:out")
    graph.run()
    assert zmip_of("QmidiNet:out") == 0
    graph.flags[(0, "acti")] = 0        # the user sets MULTI
    graph.jack.remove("QmidiNet:out")
    graph.run()
    # the other slots are taken: the notes take the one QmidiNet had
    fillers = (DEVICE, "RtMidiOut Client:TouchOSC Bridge", "QmidiNet:out_2")
    for name in fillers:
        graph.jack.add(name)
    graph.run()
    assert sorted(zmip_of(n) for n in fillers) == [1, 2, 3]
    add_client(graph, "dbm_maschine_jam")
    graph.run()
    assert zmip_of(JAM_NOTES) == 0
    assert graph.flags[(0, "acti")] == 1 and zac.devices_in_mode[0] == 1


def test_a_device_back_in_its_own_slot_keeps_its_mode(graph):
    graph.jack.add(DEVICE)
    graph.run()
    graph.flags[(0, "acti")] = 0        # the user sets MULTI (not saved)
    graph.jack.remove(DEVICE)
    graph.run()
    graph.jack.add(DEVICE)
    graph.run()
    assert zmip_of(DEVICE) == 0 and graph.flags[(0, "acti")] == 0


def test_a_stored_mode_wins(graph):
    graph.flags[(0, "acti")] = 1
    graph.sm.zs3["zs3-0"]["midi_capture"][JAM_NOTES] = {"zmip_input_mode": False, "zmip_sysex": False,
                                                         "routed_chains": list(range(16))}
    add_client(graph, "dbm_maschine_jam")
    graph.run()
    assert zmip_of(JAM_NOTES) == 0 and graph.flags[(0, "acti")] == 0


# ---------------------------------------------------------------------------
# No driver autoloads on the notes
# ---------------------------------------------------------------------------

def test_no_driver_autoloads_on_the_notes(monkeypatch):
    loaded = []

    class Any:
        @classmethod
        def get_autoload_flag(cls):
            return True

        def __init__(self, *args):
            loaded.append(args)

    manager = SimpleNamespace(drivers={}, available_drivers={None: [Any], "*": [Any], JAM_NOTES: [Any]},
                              get_identity_drivers=lambda izmip: [Any], request_identity=lambda izmip: False,
                              disabled_devices=[])
    monkeypatch.setattr(zynautoconnect, "get_midi_in_devid", lambda izmip: JAM_NOTES)
    monkeypatch.setattr(zynautoconnect, "get_midi_in_uid", lambda izmip: JAM_NOTES)
    assert zynthian_ctrldev_manager.load_driver(manager, 0) is False
    assert loaded == [] and manager.drivers == {}


def test_the_drivers_play_no_notes_themselves():
    """The Python note path is gone: no dbm driver module sends through the UI zmip (ui_send_*)"""
    from pathlib import Path
    ctrldev = Path(ctrldev_base.__file__).parent
    files = list(ctrldev.glob("zynthian_ctrldev_*dbm*.py")) + list((ctrldev / "dbm_zynthian").glob("*.py"))
    assert files
    assert [f.name for f in files if "ui_send" in f.read_text()] == []
