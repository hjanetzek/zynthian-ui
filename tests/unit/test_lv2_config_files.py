"""zyngine.zynthian_lv2's files in the user's configuration on a first run: the caches in jalv/ are
saved when the directory isn't there yet (setups made before it was), and a missing engine config
is generated without an error about the legacy jalv/plugins.json."""

import json
import logging
import sys

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def lv2():
    import zyngine.zynthian_lv2  # noqa: F401
    return sys.modules["zyngine.zynthian_lv2"]


def test_plugin_info_cache_saved_without_jalv_dir(lv2, monkeypatch, tmp_path, caplog):
    fpath = tmp_path / "config" / "jalv" / "plugin_info_cache.json"
    monkeypatch.setattr(lv2, "LV2_PLUGIN_INFO_CACHE_FILE", str(fpath))
    with caplog.at_level(logging.ERROR):
        lv2.save_plugin_info_cache({"urn:x": {"NAME": "X"}})
    assert json.loads(fpath.read_text()) == {"urn:x": {"NAME": "X"}}
    assert not caplog.records
    assert lv2.load_plugin_info_cache() == {"urn:x": {"NAME": "X"}}


def test_presets_cache_saved_without_jalv_dir(lv2, monkeypatch, tmp_path, caplog):
    config = tmp_path / "config"
    monkeypatch.setattr(lv2, "_get_plugin_preset_cache_fpath",
                        lambda name: str(config / "jalv" / f"presets_{lv2.sanitize_fname(name)}.json"))
    with caplog.at_level(logging.ERROR):
        lv2.save_plugin_presets_cache("Some Plugin", {"bank": {"presets": []}})
    files = list((config / "jalv").iterdir())
    assert [f.name for f in files] == [f"presets_{lv2.sanitize_fname('Some Plugin')}.json"]
    assert json.loads(files[0].read_text()) == {"bank": {"presets": []}}
    assert not caplog.records


@pytest.fixture
def load_engines_env(lv2, monkeypatch, tmp_path):
    """load_engines() with the config files in tmp_path and the steps after the loading stubbed;
    the generation records the engines it got"""
    config = tmp_path / "config"
    (config / "jalv").mkdir(parents=True)
    monkeypatch.setattr(lv2, "ENGINE_CONFIG_FILE", str(config / "engine_config.json"))
    monkeypatch.setattr(lv2, "JALV_LV2_CONFIG_FILE", str(config / "jalv" / "plugins.json"))
    generated = []

    def generate(refresh=True, reset_rankings=None):
        generated.append(dict(lv2.engines))
        lv2.engines = {"ZY": {"TITLE": "generated"}}
    monkeypatch.setattr(lv2, "generate_engines_config_file", generate)
    for name in ("check_lv2_changes", "add_missing_standalone_engines", "add_anton_preset_engines",
                 "get_engines_by_type"):
        # raising=False: not every version has all of them (add_anton_preset_engines: the Lua Sources
        # engine)
        monkeypatch.setattr(lv2, name, lambda: None, raising=False)
    # The CLAP entries (add_clap_engines, run for real): no clapjack, so no CLAP plugins, whatever
    # is installed (else a clapjack in PATH scans /usr/lib/clap and e.g. Surge XT's "CP/..." entries
    # come in); its caches in tmp_path
    import zyngine.zynthian_clap as clap
    monkeypatch.setattr(clap, "clapjack_bin", lambda: None)
    monkeypatch.setattr(clap, "clap_dirs", lambda: [])
    monkeypatch.setattr(clap, "plugins", None)
    for name, fname in (("CLAP_DIR", ""), ("PLUGINS_FILE", "plugins.json"),
                        ("PLUGIN_INFO_CACHE_FILE", "plugin_info_cache.json"), ("PARAMS_DIR", "params"),
                        ("NOTES_FILE", "notes.json")):
        monkeypatch.setattr(clap, name, str(tmp_path / "clap" / fname))
    monkeypatch.setattr(lv2, "engines", None)
    return config, generated


def without_zm(engines):
    return {k: v for k, v in engines.items() if not k.startswith("ZM/")}


def test_first_run_generates_the_engine_config_without_error(lv2, load_engines_env, caplog):
    config, generated = load_engines_env
    with caplog.at_level(logging.WARNING):
        engines = lv2.load_engines()
    assert generated == [{}]
    # (the ZM modulators' built-in entries come with every load)
    assert without_zm(engines) == {"ZY": {"TITLE": "generated"}}
    assert set(engines) - {"ZY"} == {"ZM/LFO", "ZM/Random", "ZM/CC", "ZM/Note", "ZM/Envelope", "ZM/Slew",
                                         "ZM/Lanes"}
    assert not caplog.records


def test_legacy_plugins_json_still_read(lv2, load_engines_env, caplog):
    config, generated = load_engines_env
    (config / "jalv" / "plugins.json").write_text(json.dumps({"OLD": {"TITLE": "old"}}))
    with caplog.at_level(logging.WARNING):
        lv2.load_engines()
    # The legacy config is the base of the generated one (its rankings, enabled engines)
    assert generated == [{"OLD": {"TITLE": "old"}}]
    assert not caplog.records


def test_engine_config_read_and_not_generated(lv2, load_engines_env):
    config, generated = load_engines_env
    (config / "engine_config.json").write_text(json.dumps({"AE": {"ID": "x", "TITLE": "a"}}))
    (config / "jalv" / "plugins.json").write_text(json.dumps({"OLD": {}}))
    assert without_zm(lv2.load_engines()) == {"AE": {"ID": "x", "TITLE": "a"}}
    assert generated == []


def test_broken_engine_config_logs_an_error(lv2, load_engines_env, caplog):
    config, generated = load_engines_env
    (config / "engine_config.json").write_text("{")
    with caplog.at_level(logging.ERROR):
        lv2.load_engines()
    assert any("Loading engine config failed" in r.getMessage() for r in caplog.records)
