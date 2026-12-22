"""zynthian_lv2.add_engine() with a bundle without plugins (e.g. presets): it's installed and
nothing is registered; `uri` was unbound (or the previous bundle's) and the install "failed"."""

from zyngine import zynthian_lv2


def test_bundle_without_plugin(tmp_path, monkeypatch):
    src = tmp_path / "upload" / "presets.lv2"
    src.mkdir(parents=True)
    (src / "manifest.ttl").write_text("# presets only\n")
    lv2_dir = tmp_path / "lv2"
    lv2_dir.mkdir()
    monkeypatch.setattr(zynthian_lv2, "LV2_DIR", str(lv2_dir))
    monkeypatch.setattr(zynthian_lv2, "get_info_from_ttl", lambda path: {})
    engines = dict(zynthian_lv2.engines)

    assert zynthian_lv2.add_engine(str(tmp_path / "upload")) is None
    assert (lv2_dir / "presets.lv2" / "manifest.ttl").is_file()
    assert zynthian_lv2.engines == engines
