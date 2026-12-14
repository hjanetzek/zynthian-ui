"""A jalv's JACK client name: allocated uniquely, taken from jalv as JACK really named it.

Seen in arch-builds' snapshot test (aarch64, PipeWire, 001-ThreeOnThree): pipewire-jack's
jack_client_open can return before its own node is registered; jack_get_client_name then gives
its placeholder "pw-<name>", which jalv prints as its "JACK Name:". zynthian took that as the
processor's jackname: no port matched it (the chain stayed silent, unrouted) and the next Obxd
was given "Obxd-01" again, which PipeWire showed as "Obxd-01-237" (a duplicate name).
"""

import sys
import threading
import time
import types

import pytest

from tests.integration.test_engine_start_failure import FakeJalv, bare_engine, run_with_deadline

pytestmark = pytest.mark.integration


@pytest.fixture
def jalv_mod():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    FakeJalv.instances = []
    yield sys.modules["zyngine.zynthian_engine_jalv"]
    for proc in FakeJalv.instances:
        proc.kill()


# --- the name jalv reports ------------------------------------------------------------------------------------
@pytest.mark.parametrize("output, expected", [
    ("Plugin:       urn:x\nJACK Name:    Obxd-01\nSample rate:  48000 Hz\n", "Obxd-01"),
    # pipewire-jack's placeholder: the node wasn't registered yet when jalv asked
    ("JACK Name:    pw-Obxd-01\n", "Obxd-01"),
    # renames: jackd ("-01") and PipeWire ("-<node id>") for a name in use
    ("JACK Name:    Obxd-01-01\n", "Obxd-01-01"),
    ("JACK Name:    Obxd-01-237\n", "Obxd-01-237"),
    # jalv >= 1.10 writes "JACK name:"
    ("JACK name: Obxd-01-237\n", "Obxd-01-237"),
    # no name in the output: the requested one
    ("Plugin:       urn:x\n", "Obxd-01"),
    (None, "Obxd-01"),
    # a client actually called pw-... is no placeholder
    ("JACK Name:    pw-Obxd-01\n", "pw-Obxd-01"),
])
def test_jack_name_from_output(jalv_mod, output, expected):
    requested = "pw-Obxd-01" if expected == "pw-Obxd-01" else "Obxd-01"
    assert jalv_mod.jack_name_from_output(output, requested) == expected


@pytest.fixture
def popen_reporting(monkeypatch, jalv_mod):
    """Fake jalvs that report ``report(requested name)`` as their JACK name and show the prompt"""
    class Factory:
        commands = []

        def report(self, name):
            return name

        def __call__(self, command, **kwargs):
            self.commands.append(command)
            name = command[command.index("-n") + 1]
            return FakeJalv(["Plugin:       urn:test:plugin", f"JACK Name:    {self.report(name)}",
                             "Sample rate:  48000 Hz"], "prompt")
    factory = Factory()
    monkeypatch.setattr(jalv_mod, "Popen", factory)
    return factory


def test_start_uses_the_requested_name_for_the_pipewire_placeholder(jalv_mod, popen_reporting):
    popen_reporting.report = lambda name: "pw-" + name
    engine = bare_engine(jalv_mod)
    engine.processors = []
    run_with_deadline(engine.start)
    engine.proc_exit = True
    assert engine.jackname == "broken"


def test_a_restarted_jalv_renamed_by_jack_takes_its_processors_along(jalv_mod, popen_reporting):
    engine = bare_engine(jalv_mod)
    proc = types.SimpleNamespace(jackname="broken")
    other = types.SimpleNamespace(jackname="broken:part")  # not the engine's plain name: kept
    engine.processors = [proc, other]
    popen_reporting.report = lambda name: name + "-01"  # jackd: the name is still in use
    run_with_deadline(engine.start)
    engine.proc_exit = True
    assert engine.jackname == "broken-01"
    assert proc.jackname == "broken-01"
    assert other.jackname == "broken:part"


# --- allocation ------------------------------------------------------------------------------------------------
@pytest.fixture
def cm(state_manager):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    return cm


def fake_processors(cm, monkeypatch, *names, delay=0):
    procs = [types.SimpleNamespace(get_jackname=lambda n=n: n) for n in names]

    def get_processors(*args, **kwargs):
        time.sleep(delay)  # widen the window between looking at the names and taking one
        return list(procs)
    monkeypatch.setattr(cm, "get_processors", get_processors)


@pytest.mark.parametrize("names, expected", [
    ([], "Obxd-01"),
    (["Obxd-01"], "Obxd-02"),
    (["Obxd-02"], "Obxd-01"),
    # a jackname with pipewire-jack's placeholder prefix (an older zynthian took it as is)
    (["pw-Obxd-01"], "Obxd-02"),
    # renamed clients hold their number too
    (["Obxd-01-237"], "Obxd-02"),
    (["Obxd-01-01", "Obxd-02"], "Obxd-03"),
    # other plugins whose name starts the same
    (["Obxd_Mk2-01", "ObxdX-01", "Obxd-Mk2-01"], "Obxd-01"),
    # other processors' port patterns
    (["zynaddsubfx:part0/", "", None, "fluidsynth:(l|r)_00"], "Obxd-01"),
])
def test_next_jackname_skips_the_numbers_in_use(cm, monkeypatch, names, expected):
    fake_processors(cm, monkeypatch, *names)
    assert cm.get_next_jackname("Obxd") == expected


def test_next_jackname_skips_jack_clients_and_engines(cm, monkeypatch, fake_autoconnect):
    fake_processors(cm, monkeypatch)
    # a jalv still ending (its client not gone yet) and an engine without a processor
    fake_autoconnect.get_client_names.return_value = {"Obxd-01", "system", "zynmixer_chan"}
    monkeypatch.setitem(cm.zyngines, "JV/99", types.SimpleNamespace(jackname="Obxd-02"))
    assert cm.get_next_jackname("Obxd") == "Obxd-03"


def test_next_jackname_reserves_until_released(cm, monkeypatch):
    fake_processors(cm, monkeypatch)
    assert cm.get_next_jackname("Obxd") == "Obxd-01"
    assert cm.get_next_jackname("Obxd") == "Obxd-02"
    cm.release_jacknames()
    assert cm.get_next_jackname("Obxd") == "Obxd-01"
    cm.release_jacknames()


def test_next_jackname_reservation_expires(cm, monkeypatch):
    fake_processors(cm, monkeypatch)
    assert cm.get_next_jackname("Obxd") == "Obxd-01"
    monkeypatch.setattr(cm, "JACKNAME_RESERVE_SECONDS", 0)
    time.sleep(0.01)
    assert cm.get_next_jackname("Obxd") == "Obxd-01"
    cm.release_jacknames()


def test_next_jackname_release_is_per_thread(cm, monkeypatch):
    fake_processors(cm, monkeypatch)
    names = []
    t = threading.Thread(target=lambda: names.append(cm.get_next_jackname("Obxd")))
    t.start()
    t.join()
    cm.release_jacknames()  # this thread's: none
    assert names == ["Obxd-01"]
    assert cm.get_next_jackname("Obxd") == "Obxd-02"
    cm.release_jacknames()


def test_concurrent_allocations_get_different_names(cm, monkeypatch):
    fake_processors(cm, monkeypatch, "Obxd-01", delay=0.02)
    n = 12
    barrier = threading.Barrier(n)
    names = []
    lock = threading.Lock()

    def allocate():
        barrier.wait()
        name = cm.get_next_jackname("Obxd")
        with lock:
            names.append(name)
    threads = [threading.Thread(target=allocate) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(names) == [f"Obxd-{i:02}" for i in range(2, n + 2)]
    cm.jacknames_reserved.clear()


# --- two instances of a plugin in a snapshot -----------------------------------------------------------------
@pytest.fixture
def twin_cm(cm, monkeypatch, jalv_mod, popen_reporting):
    """A jalv plugin "Twin" (the real engine class, LV2 lookups stubbed, jalv faked)"""
    monkeypatch.setitem(cm.engine_info, "JV/Twin", {
        "NAME": "Twin", "TITLE": "Twin", "TYPE": "MIDI Synth", "CAT": "Synth", "URL": "urn:test:twin",
        "UI": False, "ENGINE": jalv_mod.zynthian_engine_jalv, "ENABLED": True, "INDEX": 99,
        "DESCR": "", "QUALITY": 0, "COMPLEX": 0, "EDIT": 0, "ID": "99"})
    cls = jalv_mod.zynthian_engine_jalv
    monkeypatch.setattr(cls, "get_lv2_controllers_dict", lambda self: {})
    monkeypatch.setattr(cls, "generate_ctrl_screens", lambda self, d: None)
    monkeypatch.setattr(cls, "get_custom_gui_fpath", lambda self: None)
    monkeypatch.setattr(cls, "load_preset_info", lambda self: None)
    monkeypatch.setattr(cls, "set_command_bundles", lambda self: None)
    monkeypatch.setattr(jalv_mod.zynthian_lv2, "check_lv2_changes", lambda: None)
    monkeypatch.setattr(jalv_mod.zynthian_lv2, "plugin_has_state", lambda url: False)
    yield cm
    for engine in list(cm.zyngines.values()):
        engine.proc_exit = True


def test_first_instance_reported_with_the_placeholder(twin_cm, popen_reporting):
    # The first jalv's node registers late (pipewire-jack's "pw-Twin-01"), the second doesn't
    reported = []

    def report(name):
        reported.append(name)
        return "pw-" + name if len(reported) == 1 else name
    popen_reporting.report = report
    state = {
        1: {"midi_chan": 0, "slots": [{"1": "JV/Twin"}]},
        2: {"midi_chan": 1, "slots": [{"2": "JV/Twin"}]},
    }
    run_with_deadline(lambda: twin_cm.set_state(state, {}), 30)
    names = [p.get_jackname() for c in (1, 2) for p in twin_cm.get_chain(c).get_processors()]
    assert names == ["Twin-01", "Twin-02"]
    assert reported == ["Twin-01", "Twin-02"]
    assert not twin_cm.jacknames_reserved
