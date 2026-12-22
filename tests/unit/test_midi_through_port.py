"""The ALSA sequencer's "Midi Through" client is not a MIDI device: it sends back what it receives,
so as a device (dev<n>_out -> Midi Through -> dev<n>_in) zynthian's MIDI output would come straight
back as input. autoconnect leaves its ports out of the hardware MIDI ports whatever the JACK
backend names them: a2jmidid, jackd -X seq (the name is "system:midi_capture_<n>", the ALSA name
is in the aliases) or PipeWire's MIDI bridge (pipewire-jack). The names are those seen on an Arch
VM (PipeWire 1.6.12, jack2 1.9.22, a2jmidid 9)."""

import re

import pytest

from zynautoconnect import zynthian_autoconnect as zac


class FakePort:
    def __init__(self, name, is_output, aliases=()):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.aliases = list(aliases)
        self.is_output = is_output
        self.is_input = not is_output
        self.is_physical = True

    def set_alias(self, alias):
        self.aliases.append(alias)

    def unset_alias(self, alias):
        self.aliases.remove(alias)


# (name, is_output, aliases) of the Midi Through ports, by backend
MIDI_THROUGH_PORTS = {
    "a2j": [
        ("a2j:Midi Through [14] (capture): Midi Through Port-0", True, ()),
        ("a2j:Midi Through [14] (playback): Midi Through Port-0", False, ()),
    ],
    "jackd -X seq": [
        ("system:midi_capture_1", True, ("alsa_pcm:Midi-Through/midi_playback_1", "Midi-Through:midi/playback_1")),
        ("system:midi_playback_1", False, ("alsa_pcm:Midi-Through/midi_capture_1", "Midi-Through:midi/capture_1")),
    ],
    "pipewire": [
        ("Midi-Bridge:Midi Through: Port-0 (capture)", True, ()),
        ("Midi-Bridge:Midi Through: Port-0 (playback)", False, ()),
    ],
}

# A real device next to it, by backend
DEVICE_PORTS = {
    "a2j": [
        ("a2j:nanoKONTROL2 [20] (capture): nanoKONTROL2 MIDI 1", True, ()),
        ("a2j:nanoKONTROL2 [20] (playback): nanoKONTROL2 MIDI 1", False, ()),
    ],
    "jackd -X seq": [
        ("system:midi_capture_2", True, ("alsa_pcm:nanoKONTROL2/midi_playback_1", "nanoKONTROL2:midi/playback_1")),
        ("system:midi_playback_2", False, ("alsa_pcm:nanoKONTROL2/midi_capture_1", "nanoKONTROL2:midi/capture_1")),
    ],
    "pipewire": [
        ("Midi-Bridge:nanoKONTROL2: nanoKONTROL2 MIDI 1 (capture)", True, ()),
        ("Midi-Bridge:nanoKONTROL2: nanoKONTROL2 MIDI 1 (playback)", False, ()),
    ],
}

BACKENDS = sorted(MIDI_THROUGH_PORTS)


@pytest.mark.parametrize("backend", BACKENDS)
def test_midi_through_ports_are_recognised(backend):
    for name, is_output, aliases in MIDI_THROUGH_PORTS[backend]:
        assert zac.is_midi_through_port(FakePort(name, is_output, aliases)), name


@pytest.mark.parametrize("backend", BACKENDS)
def test_device_ports_are_not_midi_through(backend):
    for name, is_output, aliases in DEVICE_PORTS[backend]:
        assert not zac.is_midi_through_port(FakePort(name, is_output, aliases)), name


@pytest.mark.parametrize("name", [
    "Midi-Bridge:Midi Through Clone: Port-0 (capture)",     # a client only named like it
    "a2j:Midi Through Clone [130] (capture): Port-0",
    "Midi-Bridge:Launch Control XL: Midi Through (capture)",  # a device port named like it
    "ZynMidiRouter:dev0_out",
])
def test_only_the_midi_through_client_matches(name):
    assert not zac.is_midi_through_port(FakePort(name, True))


class FakeJack:
    def __init__(self, ports):
        self.ports = ports

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False, is_output=False,
                  is_physical=False, **kwargs):
        return [p for p in self.ports if (not name_pattern or re.search(name_pattern, p.name))
                and (not is_input or p.is_input) and (not is_output or p.is_output)
                and (not is_physical or p.is_physical)]


@pytest.mark.parametrize("backend", BACKENDS)
def test_the_hardware_midi_ports_leave_midi_through_out(backend, monkeypatch):
    ports = [FakePort(*p) for p in MIDI_THROUGH_PORTS[backend] + DEVICE_PORTS[backend]]
    monkeypatch.setattr(zac, "jclient", FakeJack(ports))
    monkeypatch.setattr(zac, "hw_midi_src_ports", [])
    monkeypatch.setattr(zac, "hw_midi_dst_ports", [])
    monkeypatch.setattr(zac, "midi_port_names", {})
    monkeypatch.setattr(zac, "is_host_usb_connected", lambda: False)
    monkeypatch.setattr(zac, "get_mpe_keygrid_ports", lambda: [])

    assert zac._update_hw_midi_ports(False)

    device_src, device_dst = (name for name, _, _ in DEVICE_PORTS[backend])
    assert [p.name for p in zac.hw_midi_src_ports] == [device_src]
    assert [p.name for p in zac.hw_midi_dst_ports] == [device_dst]
    # and on the next pass too (the device ports are known, Midi Through stays out)
    zac._update_hw_midi_ports(False)
    assert [p.name for p in zac.hw_midi_src_ports] == [device_src]
    assert [p.name for p in zac.hw_midi_dst_ports] == [device_dst]
