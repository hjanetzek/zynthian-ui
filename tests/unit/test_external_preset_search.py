"""zyngine.zynthian_engine: external storage is searched for presets down to the bank list's
depth, not through the whole medium (a desktop's /run/media/$USER may hold whole disks)."""

import sys

import zyngine.zynthian_engine  # noqa: F401 (the module, see engine())
import zyngine.zynthian_engine_fluidsynth  # noqa: F401


def engine():
    """zyngine/__init__ star-imports the engine classes, so go via sys.modules"""
    return sys.modules["zyngine.zynthian_engine"].zynthian_engine


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")


def test_depth_limits_the_search(tmp_path):
    touch(tmp_path / "a" / "b" / "c" / "deep.sfz")
    eng = engine()
    assert not eng.find_some_preset_file(str(tmp_path), ["sfz"], depth=2)
    assert eng.find_some_preset_file(str(tmp_path), ["sfz"], depth=3)
    assert eng.find_all_preset_files(str(tmp_path), ["sfz"], depth=2) == []
    assert eng.find_all_preset_files(str(tmp_path), ["sfz"], depth=3) == [str(tmp_path / "a/b/c/deep.sfz")]


def test_depth_zero_is_the_directory_itself(tmp_path):
    touch(tmp_path / "top.SF2")
    touch(tmp_path / "sub" / "below.sf2")
    eng = engine()
    assert eng.find_all_preset_files(str(tmp_path), ["sf2"], depth=0) == [str(tmp_path / "top.SF2")]
    assert eng.find_some_preset_file(str(tmp_path / "sub"), ["sf2"], depth=0)


def test_without_depth_internal_directories_are_searched_entirely(tmp_path):
    touch(tmp_path / "a" / "b" / "c" / "d" / "deep.sfz")
    assert engine().find_some_preset_file(str(tmp_path), ["sfz"])


def test_bank_list_shows_external_banks_without_walking_deeper(tmp_path, monkeypatch):
    medium = tmp_path / "media" / "disk"
    touch(medium / "Bank" / "Instrument" / "inst.sfz")       # a bank: preset 1 level below it
    touch(medium / "Photos" / "2020" / "x" / "y" / "z.sfz")  # deeper than a bank list shows
    internal = tmp_path / "internal"
    touch(internal / "Factory" / "a" / "b" / "c" / "p.sfz")   # internal: searched entirely
    eng = engine()
    zynconf = sys.modules["zyngine.zynthian_engine"].zynconf
    monkeypatch.setattr(zynconf, "get_external_storage_dirs", lambda path: [str(medium)])
    walked = []
    orig = eng._walk_files

    def walk(path, depth):
        walked.append((path, depth))
        return orig(path, depth)

    monkeypatch.setattr(eng, "_walk_files", staticmethod(walk))
    rows = eng.get_dir_file_list(["sfz"], [("Internal", str(internal))], recursion=1, dirs_only=True)
    titles = [row[2] for row in rows]
    assert titles == ["USB> disk", "Bank", "SD> Internal", "Factory"]
    assert (str(medium), 2) in walked
    assert all(depth <= 2 for path, depth in walked)


def test_fluidsynth_external_banks_to_the_recursion_depth(tmp_path, monkeypatch):
    medium = tmp_path / "disk"
    touch(medium / "GM.sf2")
    touch(medium / "a" / "b" / "c" / "hidden.sf2")
    fs = sys.modules["zyngine.zynthian_engine_fluidsynth"].zynthian_engine_fluidsynth
    zynconf = sys.modules["zyngine.zynthian_engine_fluidsynth"].zynconf
    monkeypatch.setattr(zynconf, "get_external_storage_dirs", lambda path: [str(medium)])
    monkeypatch.setattr(fs, "root_bank_dirs", [])
    banks = fs.get_bank_filelist(recursion=2)
    assert [b[4] for b in banks] == [None, "GM.sf2"]
