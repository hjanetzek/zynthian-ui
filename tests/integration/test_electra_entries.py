"""One engine list entry per Electra preset ("EL/<preset>", zynthian_lv2.add_electra_preset_engines,
docs/electra-engine.md "One entry per preset"): the entries made from the User and System banks
(titles, categories, the User bank's preset over the System bank's of the same name, not saved to
the engine config), a processor made from one plays its preset at once, snapshots with "EL/<preset>"
and old ones with "EL" and the preset restore, a snapshot whose preset file is gone makes no
processor. The runtime is the unit tests' fake wrapper (tests/unit/test_electra_engine.FakeZe)."""

import json
import logging
import sys

import pytest

from tests.unit.test_electra_engine import FakeZe

pytestmark = pytest.mark.integration


def mods():
    import zyngine.zynthian_engine_electra  # noqa: F401
    import zyngine.zynthian_lv2  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_electra"], sys.modules["zyngine.zynthian_lv2"]


def write(path, text="{}"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


@pytest.fixture
def banks(tmp_path, monkeypatch):
    """User: Sources/Euclidean_1.2, Arpeggiator/Arp; System: Sources/Euclidean_1.2 (the same
    name), Sources/Send_LFO; a file outside any bank (not listed)"""
    el, _ = mods()
    user, system = tmp_path / "user", tmp_path / "system"
    paths = {
        "euclid_user": write(user / "Sources" / "Euclidean_1.2.eproj"),
        "arp": write(user / "Arpeggiator" / "Arp.eproj"),
        "euclid_system": write(system / "Sources" / "Euclidean_1.2.eproj"),
        "lfo": write(system / "Sources" / "Send_LFO.eproj"),
    }
    write(user / "Loose.eproj")
    monkeypatch.setattr(el.zynthian_engine_electra, "root_bank_dirs",
                        [("User", str(user)), ("System", str(system))])
    return paths


def generic_el():
    return {"ID": "x", "NAME": "Electra", "TITLE": "Electra One sources (emulator)", "TYPE": "MIDI Tool",
            "CAT": "Sequencer", "ENABLED": True, "INDEX": 3, "URL": "", "UI": "", "DESCR": "",
            "QUALITY": 0, "COMPLEX": 0, "EDIT": 0}


def test_an_entry_per_preset_before_the_generic_one(banks, monkeypatch, tmp_path):
    _, lv2 = mods()
    monkeypatch.setattr(lv2, "engines", {"SX": dict(generic_el(), NAME="SysEx"), "EL": generic_el(),
                                         "IR": dict(generic_el(), NAME="Radio")})
    lv2.add_electra_preset_engines()
    keys = list(lv2.engines)
    assert keys == ["SX", "EL/Arp", "EL/Euclidean 1.2", "EL/Send LFO", "EL", "IR"]
    euclid = lv2.engines["EL/Euclidean 1.2"]
    # The User bank's file wins over the System bank's of the same name
    assert euclid["PRESET"] == banks["euclid_user"]
    assert (euclid["TITLE"], euclid["TYPE"], euclid["DESCR"], euclid["ENABLED"]) == \
        ("Euclidean 1.2", "MIDI Tool", lv2.ELECTRA_PRESET_DESCR, True)
    # The category: the bank folder's when it is one, else the generic entry's
    assert euclid["CAT"] == "Sequencer"
    assert lv2.engines["EL/Arp"]["CAT"] == "Arpeggiator"
    assert lv2.engines["EL"]["TITLE"] == lv2.ELECTRA_TITLE
    assert lv2.engines["EL"]["DESCR"] == lv2.ELECTRA_DESCR
    # Made again (a reload): the same, not twice
    lv2.add_electra_preset_engines()
    assert list(lv2.engines) == keys
    # Not saved to the engine config
    monkeypatch.setattr(lv2, "ENGINE_CONFIG_FILE", str(tmp_path / "engine_config.json"))
    lv2.save_engines()
    saved = json.loads((tmp_path / "engine_config.json").read_text())
    assert list(saved) == ["SX", "EL", "IR"]


@pytest.fixture
def cm(state_manager, banks, monkeypatch):
    """The chain manager with the entries and the fake runtime"""
    el, lv2 = mods()
    rtmod = sys.modules["zyngine.zynthian_electra_runtime"]
    monkeypatch.setattr(rtmod, "load_wrapper", FakeZe)
    monkeypatch.setattr(rtmod, "POLL_PERIOD", 3600)
    monkeypatch.setattr(rtmod, "notify", lambda message: None)
    monkeypatch.setattr(el, "LANE_RELIST", (0.05,))
    rtmod._reset_for_tests()
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    monkeypatch.setattr(lv2, "engines", {"EL": generic_el()})
    lv2.add_electra_preset_engines()
    for key, info in lv2.engines.items():
        monkeypatch.setitem(cm.engine_info, key, dict(info, ENGINE=el.zynthian_engine_electra))
    monkeypatch.setattr(sys.modules["zyngine.zynthian_chain_manager"], "sleep", lambda s: None)
    yield cm
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    cm.stop_unused_engines()
    rtmod._reset_for_tests()


def loaded(processor):
    engine = processor.engine
    return engine.lib.ze.sources[engine.lib_slot]["preset"]


def test_a_processor_from_an_entry_plays_its_preset(cm, banks):
    assert cm.add_chain(1, midi_chan=0) == 1
    processor = cm.add_processor(1, "EL/Euclidean 1.2")
    assert processor is not None
    assert processor.eng_code == "EL/Euclidean 1.2"
    assert processor.get_preset_name() == "Euclidean 1.2"
    assert processor.preset_info[0] == banks["euclid_user"]
    assert loaded(processor) == banks["euclid_user"]
    # The bank is selected: its list offers the other presets
    assert processor.bank_info[0].endswith("/user/Sources")
    assert [p[2] for p in processor.preset_list] == ["Euclidean 1.2"]
    # One engine per processor, keyed as the generic entry's
    assert [k for k, e in cm.zyngines.items() if e is processor.engine][0].startswith("EL/")
    # The generic entry still asks for a preset
    other = cm.add_processor(1, "EL")
    assert other is not None and other.get_preset_name() is None
    assert other.engine is not processor.engine


def snapshot(cm):
    return json.loads(json.dumps({"chains": cm.get_state(),
                                  "procs": {pid: p.get_state() for pid, p in cm.processors.items()
                                            if p.chain_id and p.chain_id != 0}}))


def restore(cm, state):
    cm.set_state(state["chains"], {})
    for pid, pstate in state["procs"].items():
        processor = cm.processors.get(int(pid))
        if processor:
            processor.set_state(pstate)


def test_a_snapshot_stores_the_entry_and_restores_it(cm, banks):
    cm.add_chain(1, midi_chan=0)
    processor = cm.add_processor(1, "EL/Send LFO")
    state = snapshot(cm)
    assert any(v == "EL/Send LFO" for s in state["chains"]["1"]["slots"] for v in s.values())
    cm.remove_chain(1)
    restore(cm, state)
    restored = cm.processors[processor.id]
    assert restored.eng_code == "EL/Send LFO"
    assert restored.get_preset_name() == "Send LFO"
    assert loaded(restored) == banks["lfo"]


def test_an_old_snapshot_with_el_and_its_preset_restores(cm, banks):
    preset = [banks["arp"], 0, "Arp", "eproj", "Arp.eproj"]
    state = {"chains": {"1": {"midi_chan": 0, "slots": [{"5": "EL"}]}},
             "procs": {"5": {"processor_type": "EL", "bank_info": [banks["arp"].rsplit("/", 1)[0], None,
                                                                    "Arpeggiator", None, "Arpeggiator"],
                             "preset_info": preset, "controllers": {}}}}
    restore(cm, state)
    processor = cm.processors[5]
    assert processor.eng_code == "EL"
    assert processor.get_preset_name() == "Arp"
    assert loaded(processor) == banks["arp"]


def test_a_snapshot_whose_preset_is_gone_makes_no_processor(cm, caplog):
    state = {"chains": {"1": {"midi_chan": 0, "slots": [{"5": "EL/Gone"}, {"6": "EL"}]}}, "procs": {}}
    with caplog.at_level(logging.ERROR):
        restore(cm, state)
    assert 5 not in cm.processors
    assert cm.processors[6].eng_code == "EL"
    assert "no Electra preset 'Gone'" in caplog.text
    assert not cm.state_manager.is_busy()
