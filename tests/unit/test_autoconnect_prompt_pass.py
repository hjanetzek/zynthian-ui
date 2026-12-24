"""The prompt MIDI pass after a port that matters registered (zynautoconnect PromptPass,
prompt_pass_port): a replugged device or a restarted client of a chain's MIDI output is connected a few
tens of ms after its registration, not on the deferred pass up to 2 s later; bursts are coalesced and
rate-limited."""

from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac


def test_a_request_is_due_after_the_debounce():
    pp = zac.PromptPass(debounce=0.03, max_delay=0.12, min_interval=0.25)
    assert pp.due() is None and not pp.take(0.0)
    pp.request(10.0)
    assert pp.due() == pytest.approx(10.03)
    assert not pp.take(10.02)
    assert pp.take(10.03)
    assert pp.due() is None and not pp.take(10.5)


def test_a_burst_is_one_pass_at_most_max_delay_after_its_first_request():
    pp = zac.PromptPass(debounce=0.03, max_delay=0.12, min_interval=0.25)
    for i in range(10):         # a port every 10 ms: the debounce alone would wait on
        t = 10.0 + i * 0.01
        pp.request(t)
        assert not pp.take(t)
    assert pp.due() == pytest.approx(10.12)
    assert not pp.take(10.11)
    assert pp.take(10.12)
    assert pp.passes == 1 and pp.requests == 10


def test_a_quick_burst_is_due_shortly_after_its_last_port():
    pp = zac.PromptPass(debounce=0.03, max_delay=0.12, min_interval=0.25)
    pp.request(10.0)
    pp.request(10.005)          # a USB device's in and out
    assert pp.due() == pytest.approx(10.035)


def test_passes_are_rate_limited():
    pp = zac.PromptPass(debounce=0.03, max_delay=0.12, min_interval=0.25)
    pp.request(10.0)
    assert pp.take(10.03)
    pp.request(10.04)           # during the pass: a new burst
    pp.done(10.1)
    assert pp.due() == pytest.approx(10.35)
    assert not pp.take(10.2)
    assert pp.take(10.35)


def test_a_full_pass_covers_what_is_pending():
    pp = zac.PromptPass()
    pp.request(10.0)
    pp.cancel()
    assert pp.due() is None and not pp.take(11.0)


def test_a_load_burst_costs_one_pass_per_interval():
    """A snapshot load registering ports that matter for 2 s, one every 5 ms, the thread taking the
    pass as soon as it's due, each pass 50 ms"""
    pp = zac.PromptPass(debounce=0.03, max_delay=0.12, min_interval=0.25)
    t, end, running_until = 0.0, 2.0, None
    while t < end + 1.0:
        if t < end:
            pp.request(t)
        if running_until is not None and t >= running_until:
            pp.done(t)
            running_until = None
        if running_until is None and pp.take(t):
            running_until = t + 0.05
        t = round(t + 0.005, 3)
    # one pass per 0.25 s + the pass's 50 ms, the first after 0.12 s
    assert 6 <= pp.passes <= 8


# prompt_pass_port

def port(name, is_midi=True, is_physical=False, aliases=()):
    return SimpleNamespace(name=name, is_midi=is_midi, is_physical=is_physical, aliases=list(aliases))


@pytest.fixture
def chains(monkeypatch):
    procs = {
        1: SimpleNamespace(eng_code="AT", get_jackname=lambda engine=False: "anton-01"),
        2: SimpleNamespace(eng_code="CP/org.surge", get_jackname=lambda engine=False: "Surge_XT-01"),
        3: SimpleNamespace(eng_code="JV/x", get_jackname=lambda engine=False: "Dexed-01"),
    }
    cm = SimpleNamespace(
        chains={"mpe": SimpleNamespace(midi_out=["zyn-mpe-dev:mpe_in", 2]),
                "x": SimpleNamespace(midi_out=["USB:my-synth MIDI 1"])},
        processors=procs)
    monkeypatch.setattr(zac, "chain_manager", cm)
    monkeypatch.setattr(zac, "mpe_device_uids", {})


@pytest.mark.parametrize("p", [
    port("system:midi_capture_1", is_physical=True),
    port("Midi-Bridge:Launchkey MIDI 1 (capture)", is_physical=True),
    port("zyn-mpe-dev:mpe_in"),                                 # a chain's midi_out, by name
    port("a2j:synth [20] (playback)", aliases=["USB:my-synth MIDI 1"]),  # ... by alias
    port("ZynMidiReturn1:ch3_in"),
    port("anton-01:out_2"),
    port("Surge_XT-01:midi_in"),
    port("QmidiNet:in"),
    port("ease-mpe:mpe_out"),
])
def test_ports_that_matter(chains, p):
    assert zac.prompt_pass_port(p)


@pytest.mark.parametrize("p", [
    port("system:capture_1", is_midi=False, is_physical=True),  # audio
    port("Dexed-01:midi_in"),                                   # an engine: its load requests a pass
    port("zyn-other:in"),
    port("anton-02:out"),                                       # no such processor
])
def test_ports_that_dont(chains, p):
    assert not zac.prompt_pass_port(p)


def test_a_known_mpe_device(chains, monkeypatch):
    monkeypatch.setattr(zac, "mpe_device_uids", {"USB:Linnstrument": True, "USB:Off": False})
    assert zac.prompt_pass_port(port("a2j:linn", aliases=["USB:Linnstrument"]))
    assert not zac.prompt_pass_port(port("a2j:off", aliases=["USB:Off"]))


def test_errors_mean_no(monkeypatch):
    monkeypatch.setattr(zac, "chain_manager", None)
    assert not zac.prompt_pass_port(SimpleNamespace(name="x:y"))    # no is_midi


def test_the_callback_requests_and_wakes(chains, monkeypatch):
    pp = zac.PromptPass()
    monkeypatch.setattr(zac, "prompt_pass", pp)
    monkeypatch.setattr(zac, "deferred_audio_connect", False)
    monkeypatch.setattr(zac, "deferred_midi_connect", False)
    zac.wake_event.clear()
    zac.cb_jack_port_registration(port("Dexed-01:midi_in"), True)
    assert pp.due() is None and not zac.wake_event.is_set()
    assert zac.deferred_midi_connect                             # the deferred pass, as before
    zac.cb_jack_port_registration(port("zyn-mpe-dev:mpe_in"), False)
    assert pp.due() is None
    zac.cb_jack_port_registration(port("zyn-mpe-dev:mpe_in"), True)
    assert pp.due() is not None and zac.wake_event.is_set()
    zac.wake_event.clear()


def test_the_thread_runs_the_prompt_pass(chains, monkeypatch):
    """The autoconnect thread itself (fakes for the passes): the deferred pass at start, then a
    registration's prompt MIDI pass within tens of ms, not at the next 2 s check; one for a burst"""
    import threading
    import time
    passes = []
    first = threading.Event()
    prompt = threading.Event()

    def midi_pass():
        passes.append(time.monotonic())
        (prompt if first.is_set() else first).set()

    pp = zac.PromptPass()
    monkeypatch.setattr(zac, "prompt_pass", pp)
    monkeypatch.setattr(zac, "exit_flag", False)
    monkeypatch.setattr(zac, "paused_flag", False)
    monkeypatch.setattr(zac, "record_offset_check", False)
    monkeypatch.setattr(zac, "deferred_midi_connect", True)
    monkeypatch.setattr(zac, "deferred_audio_connect", False)
    monkeypatch.setattr(zac, "update_hw_midi_ports", lambda force=False: False)
    monkeypatch.setattr(zac, "update_hid_drivers", lambda: None)
    monkeypatch.setattr(zac, "update_hw_audio_ports", lambda: False)
    monkeypatch.setattr(zac, "audio_autoconnect", lambda: None)
    monkeypatch.setattr(zac, "midi_autoconnect", midi_pass)
    zac.wake_event.clear()
    th = threading.Thread(target=zac.auto_connect_thread, daemon=True)
    th.start()
    try:
        assert first.wait(1.0)
        time.sleep(0.05)
        t0 = time.monotonic()
        for i in range(4):
            zac.cb_jack_port_registration(port(f"zyn-mpe-dev:mpe_in"), True)
        assert prompt.wait(1.0)
        assert passes[-1] - t0 < 0.15
        time.sleep(0.3)
        assert len(passes) == 2 and pp.passes == 1
    finally:
        zac.exit_flag = True
        zac.wake_event.set()
        th.join(3)
