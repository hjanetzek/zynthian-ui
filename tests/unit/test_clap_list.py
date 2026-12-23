"""zynthian_clap: the CLAP plugin list (clapjack --scan) and parameters (clapjack --describe), their
caches and the engine list entries "CP/<id>".

clapjack is a fake program (a Python script) that prints the lines clapjack would and logs its
arguments; the cache files go to tmp_path.
"""

import json
import os
import stat
import sys

import pytest

from zyngine import zynthian_clap

FAKE = r'''#!PYTHON
import json, os, sys
with open(os.environ["FAKE_CLAPJACK_LOG"], "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1] == "--scan":
    for path in sys.argv[2:]:
        name = os.path.basename(path)[:-5]
        if name == "Broken":
            print(json.dumps({"error": "can't load", "path": path}))
            continue
        st = os.stat(path)
        clap_id = "org.dup" if name.startswith("Dup") else "org.example." + name.lower()
        ptype = {"Synth": "MIDI Synth", "Odd": "Other"}.get(name, "Audio Effect")
        print(json.dumps({"id": clap_id, "name": name, "vendor": "v", "version": "1",
                          "description": name + " plugin", "features": [], "type": ptype,
                          "category": "Synth" if ptype == "MIDI Synth" else "Other",
                          "path": path, "mtime": int(st.st_mtime), "size": st.st_size, "presets": False}))
elif sys.argv[1] == "--describe":
    ref = sys.argv[2]
    if "missing" in ref:
        print(json.dumps({"error": "no such plugin"}))
        sys.exit(1)
    print("a plugin's own print to stdout")
    synth = "synth" in ref
    notes = {"inputs": 1, "supported": ["clap", "midi"], "preferred": "clap", "mpe": "host"} if synth else None
    gui = {"x11": True, "x11_floating": False, "wayland": False, "wayland_floating": False} if synth else None
    print(json.dumps({"plugin": ref.split("#")[1], "name": "X", "params": 2, "notes": notes,
                      "per_note_params": 1 if synth else 0, "gui": gui}))
    for i in range(2):
        print(json.dumps({"index": i, "id": 10 + i, "name": "P%d" % i, "module": "", "min": 0, "max": 1,
                          "default": 0, "stepped": False, "toggle": False, "readonly": False,
                          "hidden": False, "labels": []}))
'''


@pytest.fixture
def clap(tmp_path, monkeypatch):
    """A fake clapjack, libraries in tmp_path/lib, the caches in tmp_path/clap. Returns
    (lib dir, calls(): the fake's argument lists so far)"""
    prog = tmp_path / "clapjack"
    prog.write_text(FAKE.replace("PYTHON", sys.executable))
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "calls.log"
    monkeypatch.setenv("FAKE_CLAPJACK_LOG", str(log))
    monkeypatch.setattr(zynthian_clap, "clapjack_bin", lambda: str(prog))
    cache = tmp_path / "clap"
    monkeypatch.setattr(zynthian_clap, "CLAP_DIR", str(cache))
    monkeypatch.setattr(zynthian_clap, "PLUGINS_FILE", str(cache / "plugins.json"))
    monkeypatch.setattr(zynthian_clap, "PLUGIN_INFO_CACHE_FILE", str(cache / "plugin_info_cache.json"))
    monkeypatch.setattr(zynthian_clap, "PARAMS_DIR", str(cache / "params"))
    monkeypatch.setattr(zynthian_clap, "NOTES_FILE", str(cache / "notes.json"))
    monkeypatch.setattr(zynthian_clap, "plugins", None)
    lib = tmp_path / "lib"
    lib.mkdir()
    monkeypatch.setattr(zynthian_clap, "clap_dirs", lambda: [str(lib)])

    def calls():
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]
    return lib, calls


def library(lib, name, data=b"x"):
    path = lib / f"{name}.clap"
    path.write_bytes(data)
    return str(path)


def test_scan_cached_by_stamp(clap):
    lib, calls = clap
    synth = library(lib, "Synth")
    library(lib, "Fx")
    library(lib, "Broken")
    (lib / "notes.txt").write_text("not a plugin")
    found = zynthian_clap.scan()
    assert sorted(p["name"] for p in found) == ["Fx", "Synth"]
    assert len(calls()) == 1 and calls()[0][0] == "--scan" and len(calls()[0]) == 4
    # unchanged: nothing scanned (the broken one neither: its error is cached)
    assert sorted(p["name"] for p in zynthian_clap.scan()) == ["Fx", "Synth"]
    assert len(calls()) == 1
    # a changed library (size), a new one: only they are scanned
    with open(synth, "ab") as fh:
        fh.write(b"more")
    library(lib, "Odd")
    assert sorted(p["name"] for p in zynthian_clap.scan()) == ["Fx", "Odd", "Synth"]
    assert sorted(os.path.basename(p) for p in calls()[1][1:]) == ["Odd.clap", "Synth.clap"]
    # one removed: gone from the cache too
    os.remove(synth)
    assert sorted(p["name"] for p in zynthian_clap.scan()) == ["Fx", "Odd"]
    cache = json.load(open(zynthian_clap.PLUGIN_INFO_CACHE_FILE))
    assert not any(p.endswith("Synth.clap") for p in cache)
    # force: all again
    zynthian_clap.scan(force=True)
    assert len(calls()[-1]) == 1 + 3


def test_without_clapjack(clap, monkeypatch):
    lib, calls = clap
    library(lib, "Synth")
    monkeypatch.setattr(zynthian_clap, "clapjack_bin", lambda: None)
    assert zynthian_clap.scan() == []
    engines = {"CP/org.old": {"TITLE": "Old (CLAP)", "TYPE": "MIDI Synth"}, "ZY": {"TITLE": "ZynAddSubFX", "TYPE": "MIDI Synth"}}
    zynthian_clap.add_clap_engines(engines)
    assert list(engines) == ["ZY"]
    assert calls() == []


def test_duplicate_ids_keyed_by_file(clap):
    lib, calls = clap
    library(lib, "DupA")
    library(lib, "DupB")
    library(lib, "Synth")
    plugins = zynthian_clap.get_plugins()
    assert sorted(plugins) == ["CP/org.dup@DupA", "CP/org.dup@DupB", "CP/org.example.synth"]
    assert json.load(open(zynthian_clap.PLUGINS_FILE)).keys() == plugins.keys()


def test_engine_entries(clap):
    lib, calls = clap
    library(lib, "Synth")
    library(lib, "Odd")
    library(lib, "Fx")
    engines = {
        "AE": {"TITLE": "Aeolus", "TYPE": "MIDI Synth"},
        "JV/Zebra": {"TITLE": "Zebra", "TYPE": "MIDI Synth"},
        "JV/Delay": {"TITLE": "Delay", "TYPE": "Audio Effect"},
        # the user's settings of a plugin listed before; a plugin gone
        "CP/org.example.synth": {"TITLE": "My Synth", "ENABLED": False, "QUALITY": 4, "TYPE": "MIDI Synth",
                                 "CAT": "Piano", "MPE": True},
        "CP/org.example.gone": {"TITLE": "Gone (CLAP)", "TYPE": "Audio Effect"},
    }
    zynthian_clap.add_clap_engines(engines)
    assert "CP/org.example.gone" not in engines
    synth = engines["CP/org.example.synth"]
    assert (synth["TITLE"], synth["ENABLED"], synth["QUALITY"], synth["CAT"], synth["MPE"]) == \
        ("My Synth", False, 4, "Piano", True)
    assert synth["URL"].endswith("Synth.clap#org.example.synth")
    assert synth["CLAP"]["id"] == "org.example.synth" and synth["CLAP"]["path"].endswith("Synth.clap")
    fx = engines["CP/org.example.fx"]
    assert (fx["TITLE"], fx["TYPE"], fx["ENABLED"], fx["DESCR"]) == ("Fx (CLAP)", "Audio Effect", True, "Fx plugin")
    # "Other" (no features zynthian knows): an audio effect
    assert engines["CP/org.example.odd"]["TYPE"] == "Audio Effect"
    # in title order among their type's
    keys = list(engines)
    assert keys.index("AE") < keys.index("CP/org.example.synth") < keys.index("JV/Zebra")
    assert keys.index("JV/Delay") < keys.index("CP/org.example.fx") < keys.index("CP/org.example.odd")


def test_add_with_old_engines(clap):
    # generate_engines_config_file: a new list, the user's settings from the current one
    lib, calls = clap
    library(lib, "Synth")
    new = {"ZY": {"TITLE": "ZynAddSubFX", "TYPE": "MIDI Synth"}}
    zynthian_clap.add_clap_engines(new, old_engines={"CP/org.example.synth": {"ENABLED": False}})
    assert new["CP/org.example.synth"]["ENABLED"] is False


def test_params_cached(clap):
    lib, calls = clap
    path = library(lib, "Synth")
    ref = f"{path}#org.example.synth"
    params = zynthian_clap.get_params("CP/org.example.synth", ref, path)
    assert [p["id"] for p in params] == [10, 11]
    assert zynthian_clap.get_params("CP/org.example.synth", ref, path) == params
    assert [c[0] for c in calls()] == ["--describe"]
    # the library changed: described again
    with open(path, "ab") as fh:
        fh.write(b"v2")
    zynthian_clap.get_params("CP/org.example.synth", ref, path)
    # another clapjack: described again
    prog = zynthian_clap.clapjack_bin()
    with open(prog, "a") as fh:
        fh.write("\n# v2\n")
    zynthian_clap.get_params("CP/org.example.synth", ref, path)
    assert [c[0] for c in calls()] == ["--describe"] * 3
    assert zynthian_clap.get_params("CP/org.example.synth", ref, path) == params
    assert len(calls()) == 3


def test_scan_again_for_another_clapjack(clap):
    lib, calls = clap
    library(lib, "Synth")
    zynthian_clap.scan()
    zynthian_clap.scan()
    with open(zynthian_clap.clapjack_bin(), "a") as fh:
        fh.write("\n# v2\n")
    zynthian_clap.scan()
    assert [c[0] for c in calls()] == ["--scan"] * 2


def test_params_rescans_update_the_cache(clap):
    lib, calls = clap
    path = library(lib, "Synth")
    ref = f"{path}#org.example.synth"
    code = "CP/org.example.synth"
    params = zynthian_clap.get_params(code, ref, path)
    # "changed info": only the changed ones
    renamed = dict(params[1], name="Renamed")
    assert zynthian_clap.update_params(code, [renamed]) == 1
    assert [p["name"] for p in zynthian_clap.get_params(code, ref, path)] == ["P0", "Renamed"]
    # "changed all": the new list
    zynthian_clap.save_params(code, [renamed])
    assert zynthian_clap.get_params(code, ref, path) == [renamed]
    assert [c[0] for c in calls()] == ["--describe"]
    # without a cache: nothing
    assert zynthian_clap.update_params("CP/none", [renamed]) == 0
    zynthian_clap.save_params("CP/none", [renamed])
    assert not os.path.exists(zynthian_clap.params_file("CP/none"))


def test_mpe_from_describe(clap):
    # --describe's note input (who reads MPE) is the entry's CLAP "mpe" and the MPE flag
    from zyngine import zynthian_lv2
    lib, calls = clap
    synth = library(lib, "Synth")
    fx = library(lib, "Fx")
    engines = {}
    zynthian_clap.add_clap_engines(engines)
    # not described yet: unknown
    assert engines["CP/org.example.synth"]["CLAP"]["mpe"] is None
    zynthian_clap.get_params("CP/org.example.synth", f"{synth}#org.example.synth", synth)
    zynthian_clap.get_params("CP/org.example.fx", f"{fx}#org.example.fx", fx)
    notes = zynthian_clap.get_notes("CP/org.example.synth", f"{synth}#org.example.synth", synth)
    assert notes["notes"]["mpe"] == "host" and notes["per_note_params"] == 1
    # and its editor (the engine's Plugin GUI entry)
    assert notes["gui"]["x11"] and zynthian_clap.notes_x11_gui(notes)
    fx_notes = zynthian_clap.get_notes("CP/org.example.fx", f"{fx}#org.example.fx", fx)
    assert fx_notes["gui"] is None and not zynthian_clap.notes_x11_gui(fx_notes)
    assert not zynthian_clap.notes_x11_gui(None)
    zynthian_clap.add_clap_engines(engines)
    entry = engines["CP/org.example.synth"]
    assert entry["CLAP"]["mpe"] == "host" and engines["CP/org.example.fx"]["CLAP"]["mpe"] is None
    assert zynthian_lv2.is_mpe_engine("CP/org.example.synth", entry)
    assert not zynthian_lv2.is_mpe_engine("CP/org.example.fx", engines["CP/org.example.fx"])
    # the user's flag first
    assert not zynthian_lv2.is_mpe_engine("CP/org.example.synth", dict(entry, MPE=False))
    # a changed library: unknown again until described
    with open(synth, "ab") as fh:
        fh.write(b"v2")
    zynthian_clap.add_clap_engines(engines, refresh=True)
    assert engines["CP/org.example.synth"]["CLAP"]["mpe"] is None
    assert zynthian_clap.get_notes("CP/org.example.synth", f"{synth}#org.example.synth", synth) is None


def test_describe_failure(clap):
    lib, calls = clap
    path = library(lib, "Synth")
    assert zynthian_clap.get_params("CP/missing", f"{path}#missing", path) is None
    assert not os.path.exists(zynthian_clap.params_file("CP/missing"))
