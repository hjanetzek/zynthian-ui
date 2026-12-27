"""DrivenByMoss's JACK note input with the REAL router and a real JACK server (dummy jackd): a stand-in for the core's
client "dbm_push2" (in_1 -> out_1, raising each note by an octave, as a key table would) interposed by autoconnect
between a controller's MIDI port (a network MIDI port, which autoconnect takes as hardware) and the controller's
zmip, as the driver's external midiproc. The notes reach the chains as any keyboard's: the active chain in active
chain mode, by channel in MULTI. Without the client, the controller's port is connected to its zmip directly."""

import time
from types import SimpleNamespace

import jack
import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from zyngine.ctrldev import zynthian_ctrldev_base as ctrldev_base
from tests.jacktest import MidiSource, Recorder, TestClient as JackTestClient

pytestmark = [pytest.mark.native, pytest.mark.jack]

NUM_DEVS = 4
DEVICE = "QmidiNet:out"


class FakeDbmClient(JackTestClient):
    """The core's note input: in_1 to out_1, notes an octave up"""

    def __init__(self, server, name="dbm_push2"):
        super().__init__(server, name)
        self.inp = self.client.midi_inports.register("in_1")
        self.out = self.client.midi_outports.register("out_1")

    def process(self, frame, nframes):
        self.out.clear_buffer()
        for offset, data in self.inp.incoming_midi_events():
            data = bytearray(data)
            if len(data) == 3 and data[0] & 0xE0 == 0x80:
                data[1] = min(127, data[1] + 12)
            self.out.write_midi_event(offset, bytes(data))


class Permissive(SimpleNamespace):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: None


@pytest.fixture
def rig(router, jack_server, monkeypatch):
    lib = router.lib
    jclient = jack.Client("zac_test", servername=jack_server.name, no_start_server=True)
    jclient.activate()
    driver = SimpleNamespace(midiproc=ctrldev_base.EXTERNAL_MIDIPROC, midiproc_jackname="dbm_push2")
    ctrldev = Permissive(drivers={0: driver}, hid_drivers={}, get_hid_claimed_midi_dev_ids=lambda: set())
    sm = Permissive(ctrldev_manager=ctrldev, zs3={"zs3-0": {"midi_capture": {}}}, last_zs3_id="zs3-0",
                    mpe_keygrid_states={}, audio2midi_routes={},
                    get_zmop_step_index=lambda: lib.zmop_get_step_index(), get_zmip_ui_index=lambda: 28,
                    get_zmip_step_index=lambda: lib.zmip_get_step_index(), get_zmip_seq_index=lambda: lib.zmip_get_seq_index(),
                    get_zmip_int_index=lambda: lib.zmip_get_int_index())
    from zyngui import zynthian_gui_config
    monkeypatch.setattr(zynthian_gui_config, "midi_usb_by_port", False, raising=False)
    for name, value in (("jclient", jclient), ("state_manager", sm), ("chain_manager", Permissive(chains={}, processors={})),
                        ("lib_zyncore", lib), ("max_num_devs", NUM_DEVS), ("max_num_chains", 16),
                        ("devices_in_mode", [None] * 64), ("devices_out", [None] * NUM_DEVS),
                        ("devices_out_name", [None] * NUM_DEVS), ("devices_in_uid", {}), ("last_zmip_by_uid", {}),
                        ("hw_midi_src_ports", []), ("hw_midi_dst_ports", []), ("zyn_routed_midi", {}),
                        ("midi_port_names", {}), ("ext_clock_device_name", None), ("ext_clock_zmip", -1),
                        ("ctrl_fb_procs", []), ("midi_clock_output_ports", []), ("zynseq_input_exclude_ports", []),
                        ("mpe_device_uids", {})):
        monkeypatch.setattr(zac, name, value, raising=False)
    devices_in = [None] * 64
    monkeypatch.setattr(zac, "devices_in", devices_in)
    monkeypatch.setattr(zynautoconnect, "devices_in", devices_in)

    src = MidiSource(jack_server, name="QmidiNet")
    rec = Recorder(jack_server, name="zyntest_rec", midi_ports=("ch0", "ch1"))
    clients = [src, rec]
    for c in clients:
        c.activate()
    rec.client.connect("ZynMidiRouter:ch0_out", rec.midi_ports["ch0"])
    rec.client.connect("ZynMidiRouter:ch1_out", rec.midi_ports["ch1"])

    def run():
        zac._update_hw_midi_ports(False)
        zac._midi_autoconnect()

    def send(event):
        """Send an event from the controller's port, in real time, until it arrives somewhere (the router learns
        the connections asynchronously); returns what each chain got"""
        for _ in range(50):
            rec.clear()
            src.schedule([(src.frame_time + 512, bytes(event))])
            time.sleep(0.1)
            got = {name: [data for _, data in evs] for name, evs in rec.midi.items() if evs}
            if got:
                return got
        return {}

    r = SimpleNamespace(lib=lib, jclient=jclient, src=src, rec=rec, run=run, send=send, clients=clients,
                        server=jack_server)
    yield r
    for c in clients:
        c.close()
    jclient.deactivate()
    jclient.close()


def connections(jclient, port):
    return {p.name for p in jclient.get_all_connections(port)}


def test_without_the_client_the_device_goes_to_its_zmip(rig):
    rig.run()
    assert zac.devices_in[0] is not None and zac.devices_in[0].name == DEVICE
    assert connections(rig.jclient, DEVICE) == {"ZynMidiRouter:dev0_in"}


def test_notes_through_the_note_input_to_the_active_chain_and_by_channel(rig):
    dbm = FakeDbmClient(rig.server)
    rig.clients.append(dbm)
    dbm.activate()
    rig.run()
    assert zac.devices_in[0].name == DEVICE, "The controller keeps its zmip"
    assert connections(rig.jclient, DEVICE) == {"dbm_push2:in_1"}
    assert connections(rig.jclient, "dbm_push2:out_1") == {"ZynMidiRouter:dev0_in"}
    assert all(p is None or not p.name.startswith("dbm_") for p in zac.devices_in[:NUM_DEVS]), \
        "The note output is no device of its own"

    lib = rig.lib
    lib.zmop_set_midi_chan(0, 3)
    lib.zmop_set_midi_chan(1, 5)
    # Active chain mode (a fresh device): the active chain, on its channel
    assert lib.zmip_get_flag_active_chain(0)
    lib.set_active_chain(1)
    assert rig.send([0x99, 60, 100]) == {"ch1": [bytes([0x95, 72, 100])]}, "Through the note input (an octave up)"
    assert rig.send([0x89, 60, 0]) == {"ch1": [bytes([0x85, 72, 0])]}
    # MULTI: by channel
    lib.zmip_set_flag_active_chain(0, 0)
    assert rig.send([0x93, 60, 100]) == {"ch0": [bytes([0x93, 72, 100])]}
    assert rig.send([0x83, 60, 0]) == {"ch0": [bytes([0x83, 72, 0])]}
    assert rig.send([0x95, 61, 100]) == {"ch1": [bytes([0x95, 73, 100])]}
    assert rig.send([0x85, 61, 0]) == {"ch1": [bytes([0x85, 73, 0])]}

    # The client goes (the controller restarts): the device to its zmip again; back: interposed again
    rig.clients.remove(dbm)
    dbm.close()
    time.sleep(0.2)
    rig.run()
    assert connections(rig.jclient, DEVICE) == {"ZynMidiRouter:dev0_in"}
    dbm = FakeDbmClient(rig.server)
    rig.clients.append(dbm)
    dbm.activate()
    time.sleep(0.2)
    rig.run()
    assert connections(rig.jclient, DEVICE) == {"dbm_push2:in_1"}
    assert connections(rig.jclient, "dbm_push2:out_1") == {"ZynMidiRouter:dev0_in"}
