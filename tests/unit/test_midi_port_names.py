"""zynautoconnect's names for MIDI ports (build_midi_port_name, update_midi_port_aliases) when the
ALSA alias can't be parsed or naming fails: a name anyway, never an UnboundLocalError."""

import zynautoconnect.zynthian_autoconnect as zac


class FakePort:
    def __init__(self, name, aliases=(), is_output=True):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.aliases = list(aliases)
        self.is_output = is_output
        self.is_input = not is_output
        self.uuid = 0

    def set_alias(self, alias):
        self.aliases.append(alias)

    def unset_alias(self, alias):
        self.aliases.remove(alias)


def test_unparsable_hw_alias_falls_back_to_the_port_names():
    # "in-hw-<card>-<slot>-<idx>-<name>" expected; a shorter alias failed the split and
    # port_name was unbound at the return
    port = FakePort("a2j:dev [20] (capture): port", aliases=["in-hw-1"])
    assert zac.build_midi_port_name(port) == ("a2j:dev [20] (capture): port IN 1", port.shortname)


def test_failing_name_leaves_the_aliases_unchanged(monkeypatch):
    def fail(port):
        raise RuntimeError("no name")
    monkeypatch.setattr(zac, "build_midi_port_name", fail)
    port = FakePort("dev:port", aliases=["a", "b"])
    assert zac.update_midi_port_aliases(port) is False
    assert port.aliases == ["a", "b"]
