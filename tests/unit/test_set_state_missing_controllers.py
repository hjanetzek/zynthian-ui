"""Controllers of a restored state (snapshot, ZS3, MIDI learn) the processor lacks: one warning per processor
with a cause from the engine (zynthian_engine.missing_controllers_hint) and the symbols (truncated), the values
skipped; the others restored as before."""

import logging
from types import SimpleNamespace

import pytest

from zyngine.zynthian_controller import zynthian_controller
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_alsa_mixer import zynthian_engine_alsa_mixer
from zyngine.zynthian_engine_audioplayer import zynthian_engine_audioplayer
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_state_manager import zynthian_state_manager as StateManager


class FakeEngine:
    """An engine without the hook (as a test fake or an out-of-tree engine)"""

    def __init__(self, hint=None):
        self.hint = hint
        self.hint_calls = []
        self.sent = []

    def send_controller_value(self, zctrl):
        self.sent.append((zctrl.symbol, zctrl.value))

    def missing_controllers_hint(self, processor, symbols, state=None):
        self.hint_calls.append((list(symbols), state))
        return self.hint


def make_processor(engine, symbols=("level", "pan"), name="Test", midi_chan=0):
    processor = zynthian_processor("XX/Test", {"TYPE": "Audio Effect", "NAME": name, "TITLE": "", "CAT": ""})
    processor.engine = engine
    processor.midi_chan = midi_chan
    processor.controllers_dict = {s: zynthian_controller(engine, s, {"value": 0, "value_max": 127}) for s in symbols}
    return processor


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def ctrls_state(*symbols, value=64):
    return {"controllers": {s: {"value": value} for s in symbols}}


# --- set_state ------------------------------------------------------------------------------------------------

def test_missing_controllers_are_one_warning_per_processor(caplog):
    engine = FakeEngine()
    processor = make_processor(engine)
    with caplog.at_level(logging.DEBUG):
        processor.set_state(ctrls_state("level", "gone_1", "pan", "gone_2"))
    assert warnings(caplog) == ["2 controller(s) not restored for processor 1#Test, "
                                "unknown controllers (renamed or removed?): 'gone_1', 'gone_2'"]
    # the others are restored, the missing ones skipped
    assert processor.controllers_dict["level"].value == 64 and processor.controllers_dict["pan"].value == 64
    debug = [r.getMessage() for r in caplog.records if r.levelno == logging.DEBUG]
    assert "Controllers not restored for processor 1#Test: ['gone_1', 'gone_2']" in debug


def test_no_warning_when_all_controllers_exist(caplog):
    processor = make_processor(FakeEngine())
    processor.set_state(ctrls_state("level", "pan"))
    assert warnings(caplog) == []


def test_a_changed_preset_doesnt_warn_twice(caplog, monkeypatch):
    """With a preset set (res True) the engine feedback loop also looks at every controller"""
    processor = make_processor(FakeEngine())
    monkeypatch.setattr(processor, "set_preset", lambda preset_info, force_set_engine=False: True)
    processor.set_state({"preset_info": ["x"], **ctrls_state("level", "gone")})
    assert len(warnings(caplog)) == 1


def test_the_hint_gets_the_symbols_and_the_state(caplog):
    engine = FakeEngine("not here")
    processor = make_processor(engine)
    state = ctrls_state("gone")
    processor.set_state(state)
    assert engine.hint_calls == [(["gone"], state)]
    assert warnings(caplog) == ["1 controller(s) not restored for processor 1#Test, not here: 'gone'"]
    assert caplog.records[-1].funcName == "set_state"


def test_the_list_is_truncated_after_8(caplog):
    processor = make_processor(FakeEngine())
    processor.set_state(ctrls_state(*[f"c{i}" for i in range(11)]))
    (line,) = warnings(caplog)
    assert line.startswith("11 controller(s) not restored")
    assert line.endswith("'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7' +3 more")


def test_a_failing_or_missing_hook_gives_the_default_cause(caplog):
    class Broken(FakeEngine):
        def missing_controllers_hint(self, processor, symbols, state=None):
            raise RuntimeError("boom")

    class Old:
        def send_controller_value(self, zctrl):
            pass

    for engine in (Broken(), Old()):
        caplog.clear()
        make_processor(engine).set_state(ctrls_state("gone"))
        assert warnings(caplog) == ["1 controller(s) not restored for processor 1#Test, "
                                    "unknown controllers (renamed or removed?): 'gone'"]


def test_other_errors_still_name_the_controller(caplog, monkeypatch):
    processor = make_processor(FakeEngine())

    def fail(value, send=True):
        raise ValueError("bad value")
    monkeypatch.setattr(processor.controllers_dict["level"], "set_value", fail)
    processor.set_state(ctrls_state("level"))
    assert warnings(caplog) == ["Can't set controller 'level' of processor 1#Test: bad value"]


def test_the_base_engine_knows_no_cause():
    assert zynthian_engine.missing_controllers_hint(None, None, ["x"]) is None


# --- Audio player ---------------------------------------------------------------------------------------------

@pytest.fixture
def audioplayer():
    engine = zynthian_engine_audioplayer.__new__(zynthian_engine_audioplayer)
    engine.monitors_dict = {}
    return engine


def player(engine, filename=""):
    processor = SimpleNamespace(handle=3)
    engine.monitors_dict[3] = {"filename": filename}
    return processor


def test_audioplayer_without_its_file(audioplayer, tmp_path):
    path = str(tmp_path / "capture" / "take.wav")
    state = {"preset_info": [path, 0, "take", "take.wav"]}
    assert audioplayer.missing_controllers_hint(player(audioplayer), ["gain"], state) == \
        f"no audio file loaded ({path} missing)"


def test_audioplayer_with_an_invalid_file(audioplayer, tmp_path):
    path = tmp_path / "empty.wav"
    path.write_bytes(b"")
    state = {"preset_info": [str(path), 0, "empty", "empty.wav"]}
    assert audioplayer.missing_controllers_hint(player(audioplayer), ["gain"], state) == \
        f"no audio file loaded ({path} not a valid audio file)"


def test_audioplayer_without_a_state(audioplayer):
    assert audioplayer.missing_controllers_hint(player(audioplayer), ["gain"]) == "no audio file loaded"
    assert audioplayer.missing_controllers_hint(player(audioplayer), ["gain"], {"preset_info": None}) == \
        "no audio file loaded"


def test_audioplayer_with_a_file_knows_no_cause(audioplayer):
    assert audioplayer.missing_controllers_hint(player(audioplayer, "/a.wav"), ["gain"], {}) is None


# --- Audio levels (ALSA mixer) --------------------------------------------------------------------------------

def test_alsa_mixer_names_the_soundcard(monkeypatch):
    engine = zynthian_engine_alsa_mixer.__new__(zynthian_engine_alsa_mixer)
    engine.device_name = "Device"
    monkeypatch.setattr(engine, "soundcard_name", "USB Audio")
    assert engine.missing_controllers_hint(None, ["PGA_Gain_Left"]) == \
        "not controls of this soundcard (USB Audio, hw:Device)"
    monkeypatch.setattr(engine, "soundcard_name", "Unknown")
    assert engine.missing_controllers_hint(None, ["PGA_Gain_Left"]) == "not controls of this soundcard (hw:Device)"


# --- MIDI learn restore ---------------------------------------------------------------------------------------

def test_midi_learn_restore_groups_the_missing_controllers(caplog):
    engine = FakeEngine("no audio file loaded")
    processor = make_processor(engine, name="Player")
    bound = []
    sm = SimpleNamespace(
        chain_manager=SimpleNamespace(processors={5: processor},
                                      add_midi_binding=lambda zctrl, *args: bound.append(zctrl.symbol)),
        ctrldev_manager=SimpleNamespace(set_state_drivers=lambda drivers: None),
        update_audio2midi_outputs=lambda: None)
    # (a controller missing in two bindings is listed once)
    state = {"zynmidi": {"midi_learn": {"000107": [[5, "level"], [5, "gain"], [9, "other"]],
                                        "000108": [[5, "position"]], "000109": [[5, "gain"]]}}}
    StateManager.set_midi_capture_state(sm, state, True)
    assert bound == ["level"]
    assert warnings(caplog) == ["Can't MIDI learn 2 controller(s) of processor 1#Player, "
                                "no audio file loaded: 'gain', 'position'"]
    assert engine.hint_calls == [(["gain", "position"], None)]
