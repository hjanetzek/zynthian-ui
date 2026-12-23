"""tools/performance/make_performance.py's spec handling (no zynthian needed): the form checks with
their messages, the references, MIDI channels and note names, the clip lane sets, the bank file
numbering; the spec examples of the skill and the README stay valid."""

import importlib.util
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def load_tool():
    spec = importlib.util.spec_from_file_location("make_performance", REPO / "tools/performance/make_performance.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # (__name__ is not "__zyninject__": nothing starts)
    return mod


mp = load_tool()

MODAL = "https://github.com/hjanetzek/amyx/dsp/modal_res_synth"


def base(**kw):
    spec = {"name": "demo", "chains": [{"id": "modal", "channel": 1, "synth": MODAL,
                                        "modulators": [{"id": "env", "kind": "Envelope"}]}]}
    spec.update(kw)
    return spec


def errors(spec):
    return mp.validate_spec(spec)[0]


def test_a_minimal_spec_is_valid():
    errs, refs = mp.validate_spec(base(bindings=[{"source": "env/out", "target": "modal/mpe:pressure"}]))
    assert errs == []
    assert refs["modal"][0] == "chain" and refs["env"][:2] == ("modal", "modulator")


def test_unknown_keys_are_named_with_the_allowed_ones():
    spec = base()
    spec["chains"][0]["synht"] = MODAL
    spec["tempo_bpm"] = 120
    errs = errors(spec)
    assert any("unknown key 'synht'" in e and "synth" in e for e in errs)
    assert any("unknown key 'tempo_bpm'" in e for e in errs)


@pytest.mark.parametrize("name", [None, "", "a/b", "-x"])
def test_name_is_a_file_name(name):
    assert any(e.startswith("name:") for e in errors(base(name=name)))


def test_channels_one_to_sixteen_or_all_and_unique():
    assert mp.midi_chan(1) == 0 and mp.midi_chan(16) == 15 and mp.midi_chan("all") == 0xFFFF
    assert mp.midi_chan(None) is None
    for bad in (0, 17, "1"):
        with pytest.raises(ValueError):
            mp.midi_chan(bad)
    spec = base()
    spec["chains"].append({"id": "two", "channel": 1, "synth": MODAL})
    assert any("channel 1 is chain modal's too" in e for e in errors(spec))
    spec["chains"][1]["channel"] = None
    assert any("channel required" in e for e in errors(spec))


def test_a_modulation_chain_shares_a_channel_and_has_no_synth():
    spec = base()
    spec["chains"].append({"id": "mods", "modulation": True, "channel": 1,
                           "modulators": [{"id": "lfo", "kind": "LFO"}]})
    assert errors(spec) == []
    spec["chains"][1]["synth"] = MODAL
    assert any("a modulation chain has no synth" in e for e in errors(spec))
    spec["chains"][1] = {"id": "mods", "modulation": True}
    assert any("needs a modulator" in e for e in errors(spec))


def test_processor_refs_default_and_must_be_unique():
    chain = {"id": "c", "channel": 1, "synth": MODAL, "effects": ["JV/AMYX Plate Reverb", {"plugin": "JV/X"}],
             "modulators": ["LFO", {"kind": "LFO"}, {"kind": "Envelope", "id": "env"}]}
    refs = [r for r, _, _ in mp.chain_procs(chain, 0)]
    assert refs == ["c", "c.fx1", "c.fx2", "c.lfo1", "c.lfo2", "env"]
    spec = base()
    spec["chains"][0]["effects"] = [{"id": "env", "plugin": "JV/X"}]
    assert any("the id is used twice" in e for e in errors(spec))


def test_modulators_take_a_kind_or_a_plugin_effects_no_device():
    spec = base()
    spec["chains"][0]["modulators"] = [{"id": "m", "kind": "LFO", "plugin": "JV/AMS LFO"}]
    spec["chains"][0]["effects"] = [{"id": "fx", "plugin": "JV/X", "device": ":chain"}]
    errs = errors(spec)
    assert any("kind (a ZM kind) or plugin" in e for e in errs)
    assert any("device is for modulators" in e for e in errs)


def test_bindings_resolve_their_processors_and_options():
    spec = base(bindings=[{"source": "nope/out", "target": "modal/brightness"},
                          {"source": "env/out", "target": "modal", "mode": "wobble", "curve": "s",
                           "reduce": "median", "depth": 2, "range": [0.5, 0.2]}])
    errs = errors(spec)
    assert any("no processor 'nope'" in e for e in errs)
    assert any("not a reference" in e for e in errs)
    for word in ("mode 'wobble'", "curve 's'", "reduce 'median'", "depth -1..1", "range [lo, hi]"):
        assert any(word in e for e in errs), word


def test_refs_keep_colons_in_the_symbol():
    assert mp.split_ref("modal/mpe:cc1") == ("modal", "mpe:cc1")
    assert mp.split_ref("vco/cv:expFM") == ("vco", "cv:expFM")
    assert mp.split_ref("modal/modulation wheel") == ("modal", "modulation wheel")


def test_plugin_refs():
    assert mp.plugin_ref({"uri": MODAL}) == MODAL and mp.plugin_ref("JV/X") == "JV/X"
    assert mp.is_uri(MODAL) and mp.is_uri("urn:ams:lfo") and not mp.is_uri("JV/AMS LFO")
    with pytest.raises(ValueError):
        mp.plugin_ref({"uri": MODAL, "engine": "JV/X"})


@pytest.mark.parametrize("name,num", [("C4", 60), ("c4", 60), ("F#3", 54), ("Bb2", 46), ("C-1", 0), (64, 64)])
def test_note_names(name, num):
    assert mp.note_number(name) == num


def test_pattern_checks():
    spec = base()
    spec["chains"][0]["pattern"] = {"notes": [{"step": 0, "note": "H4"}, {"note": 60},
                                              {"step": 1, "note": 60, "lanes": ["wobble"]}],
                                    "controls": [{"step": 0, "cc": 128}]}
    errs = errors(spec)
    assert any("not a note: 'H4'" in e for e in errs)
    assert any("step (0..) required" in e for e in errs)
    assert any("lanes[0]" in e for e in errs)
    assert any("cc 0..127" in e for e in errs)


def test_note_lane_sets():
    def presets(name, d):
        return [[0.0, 0, 1, 0], [d, 65535, 1, 0]] if name == "rise" else [[0.0, 1, 0, 0]]
    s = mp.note_lanes_set(["rise", None, {"stretch": True, "points": [[0, 5, 1, 0]]}], 4.0, presets)
    assert len(s["lanes"]) == 4
    assert s["lanes"][0] == {"stretch": False, "points": [[0.0, 0, 1, 0], [4.0, 65535, 1, 0]]}
    assert s["lanes"][1] == {"stretch": False, "points": []}
    assert s["lanes"][2] == {"stretch": True, "points": [[0, 5, 1, 0]]}


def test_bank_file_numbers():
    names = ["001-a.zss", "007-modaltest.zss", "014-test-x.zss", "notes.txt", "011-y.zss"]
    assert mp.next_bank_file(names, "demo") == "015-demo.zss"
    assert mp.next_bank_file([], "demo") == "001-demo.zss"


def test_zs3_and_active_chain_refs():
    errs = errors(base(zs3=[{"title": "Q", "controls": {"nope/x": 1}}], active_chain="env"))
    assert any("no processor 'nope'" in e for e in errs)
    assert any("active_chain: no chain 'env'" in e for e in errs)


def yaml_blocks(path):
    text = path.read_text()
    return [m.group(1) for m in re.finditer(r"```yaml\n(.*?)```", text, re.S)]


@pytest.mark.parametrize("doc", [".claude/skills/zynthian-performance/SKILL.md", "tools/performance/README.md"])
def test_doc_examples_are_valid(doc):
    yaml = pytest.importorskip("yaml")
    blocks = [b for b in yaml_blocks(REPO / doc) if b.lstrip().startswith(("name:", "#"))]
    assert blocks
    for block in blocks:
        spec = yaml.safe_load(block)
        if isinstance(spec, dict) and "chains" in spec:
            assert errors(spec) == [], block


ARP = "http://moddevices.com/plugins/mod-devel/arpeggiator"


def test_midi_tools_on_a_midi_out_chain_to_another_chain():
    spec = base(chains=[
        {"id": "arp", "channel": 2, "midi_out": ["modal"],
         "midi_tools": [{"id": "arp1", "plugin": ARP, "controls": {"sync": 0}}]},
        {"id": "modal", "channel": 1, "synth": MODAL, "transpose": {"octave": 1}}])
    errs, refs = mp.validate_spec(spec)
    assert errs == []
    assert refs["arp1"][:2] == ("arp", "midi_tool")
    procs = mp.chain_procs(spec["chains"][0], 0)
    assert [(r, k) for r, k, _ in procs] == [("arp1", "midi_tool")]


def test_midi_tools_are_a_list_of_plugins_on_any_chain():
    errs = errors(base(chains=[{"id": "modal", "channel": 1, "synth": MODAL, "midi_tools": [{"id": "x"}]}]))
    assert not any("midi_tools: a list" in e for e in errs), "an instrument chain takes MIDI tools too"
    assert any("a MIDI tool needs its plugin" in e for e in errs)
    errs = errors(base(chains=[{"id": "modal", "channel": 1, "synth": MODAL, "midi_tools": "AT/Echo"}]))
    assert any("midi_tools: a list of MIDI tool plugins" in e for e in errs)
    errs = errors(base(chains=[{"id": "a", "channel": 2, "midi_out": ["a"]}]))
    assert any("midi_out to itself" in e for e in errs)


def test_transpose_range():
    errs = errors(base(chains=[{"id": "modal", "channel": 1, "synth": MODAL, "transpose": {"octave": 12}}]))
    assert any("transpose" in e for e in errs)
