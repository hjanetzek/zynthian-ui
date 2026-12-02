#!/usr/bin/env python3
"""The test fixture of zyngine/electra_layout.py (a copy of electra-one's tools/lv2/electra_layout.py):
real engines' controller screens and the pages electra-one's tool makes of them, so
tests/unit/test_electra_layout.py can check that the copy gives the same pages (docs/qt-electra-layout.md).

    # 1. controller screens as neutral controls (JSON), from zynthian's engines (needs zyngine
    #    importable: run it in the test VM, tools/test_vm.sh shell python3 tools/electra_layout_fixture.py ...)
    tools/electra_layout_fixture.py engines -o engines.json
    #    or from LV2 bundles with electra-one's lv2model (zynthian's grouping of LV2 ports)
    tools/electra_layout_fixture.py lv2 --electra-one ~/bastel/github/electra-one -o lv2.json BUNDLE.lv2 ...
    # 2. the expected pages from electra-one's electra_layout.py (the 2 x 2 pages; the row pages
    #    from electra-one's pack_rows when it has one, else from this repository's copy, noted
    #    in the fixture as "rows_source")
    tools/electra_layout_fixture.py generate --electra-one ~/bastel/github/electra-one \\
        -o tests/unit/data/electra_layout_fixture.json engines.json lv2.json
"""

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROW_SIZES = [(6, 6), (4, 2)]
ROW_MARKER = "\n\n# -- row packing"


# Controls <-> JSON

FIELDS = ("name", "symbol", "kind", "minimum", "maximum", "default", "points", "logarithmic", "unit", "envelope",
          "group_name", "span")


def control_dict(c):
    d = {f: getattr(c, f) for f in FIELDS}
    d["points"] = [[v, label] for v, label in c.points]
    return d


def control_of(layout, d):
    return layout.Control(d["name"], d["symbol"], d["kind"], d["minimum"], d["maximum"], d["default"],
                          points=[tuple(p) for p in d["points"]], logarithmic=d["logarithmic"], unit=d["unit"],
                          envelope=d["envelope"], group_name=d["group_name"],
                          span=tuple(d.get("span", (1, 1))))


def screens_of(layout, case):
    return [(s["page"], s["key"], s["group"], [control_of(layout, c) for c in s["controls"]]) for s in case["screens"]]


# The pages as JSON (what the test compares)

def blocks_json(layout, screens):
    """The 2 x 2 pages as electra-one's layout_json() gives them"""
    return layout.layout_json(screens)


def rows_json(pages):
    return [{"name": p.name, "sections": p.sections, "labels": [list(lab) for lab in p.labels],
             "rows": [[{"column": c.column, "span": c.span, "rows": c.rows, "kind": c.kind, "name": c.name,
                        "symbols": [x.symbol for x in c.controls], "group": c.group_name, "section": c.section_name}
                       for c in row] for row in p.rows]} for p in pages]


def expected(layout, case, row_layout):
    screens = screens_of(layout, case)
    out = {"blocks": blocks_json(layout, screens), "rows": {}}
    for columns, rows in ROW_SIZES:
        screens = screens_of(row_layout, case)
        out["rows"][f"{columns}x{rows}"] = rows_json(row_layout.pack_rows(screens, columns, rows))
    return out


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shared_part(text):
    """The part of the layout module both repositories share: without zynthian's origin comment
    (before the docstring) and its row packing section"""
    start = text.index('"""')
    end = text.find(ROW_MARKER)
    return text[start:end if end >= 0 else len(text)].rstrip() + "\n"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


# Inputs

def engines_cases():
    """Static controller screens of zynthian's engines, as zynthian builds their zctrls"""
    sys.path.insert(0, str(REPO))
    import tests.bootstrap  # noqa: F401  (fakes for zyncore, a sandbox)
    from zyngine.zynthian_controller import zynthian_controller
    from zyngui.zynthian_electra_model import zctrl_control
    import importlib
    # (the modules: zyngine's package exports the classes under the modules' names)
    zynadd = importlib.import_module("zyngine.zynthian_engine_zynaddsubfx")
    fluid = importlib.import_module("zyngine.zynthian_engine_fluidsynth")
    setbfree = importlib.import_module("zyngine.zynthian_engine_setbfree")
    zynadd, fluid, setbfree = (sys.modules[m.__name__] for m in (zynadd, fluid, setbfree))

    class Proc:
        def get_midi_chan(self):
            return 0

    def build(name, eng_cls, ctrls, screens):
        eng = eng_cls.__new__(eng_cls)
        zctrls = {}
        for ctrl in ctrls:
            options = eng.get_ctrl_options(ctrl, Proc())
            options.pop("processor", None)
            zctrls[ctrl[0]] = zynthian_controller(None, ctrl[0], options)
        out = []
        for j, (title, keys) in enumerate(screens):
            controls = [zctrl_control(zctrls[k], title, j) for k in keys if k in zctrls]
            if controls:
                out.append({"page": title, "key": controls[0].group_key, "group": controls[0].group_name,
                            "controls": [control_dict(c) for c in controls]})
        return {"name": name, "screens": out}

    cases = [
        build("ZynAddSubFX", zynadd.zynthian_engine_zynaddsubfx, zynadd.zynthian_engine_zynaddsubfx._ctrls,
              zynadd.zynthian_engine_zynaddsubfx._ctrl_screens),
        build("FluidSynth", fluid.zynthian_engine_fluidsynth, fluid.zynthian_engine_fluidsynth._ctrls,
              fluid.zynthian_engine_fluidsynth.default_ctrl_screens),
    ]
    sb = setbfree.zynthian_engine_setbfree
    # (per manual: the upper one's)
    ctrls = list((getattr(sb, "manual_ctrls", None) or [[]])[0])
    screens = list((getattr(sb, "manual_ctrl_screens", None) or [[]])[0])
    if ctrls and screens:
        cases.append(build("setBfree", sb, ctrls, screens))
    # The mixer strip: its screens with controllers as zynmixer's (zynthian_engine_audio_mixer)
    mixer = [
        ("level", [("gain", {"value_min": 0.0, "value_max": 2.0, "value": 1.0}),
                   ("level", {"value_min": 0.0, "value_max": 1.0, "value": 0.8}),
                   ("balance", {"value_min": -1.0, "value_max": 1.0, "value": 0.0})]),
        ("toggles", [(s, {"labels": ["off", "on"], "value": 0}) for s in ("mute", "solo", "pfl", "ab_mixgroup")]),
        ("signal", [(s, {"labels": ["off", "on"], "value": 0}) for s in ("mono", "phase", "ms")]),
        ("recorder", [("record", {"labels": ["off", "on"], "value": 0})]),
        ("send 1 - Effect Return 1", [("send_1_level", {"value_min": 0.0, "value_max": 1.0, "value": 0.0}),
                                      ("send_1_mode", {"labels": ["post", "pre"], "value": 0})]),
    ]
    screens = []
    for j, (title, ctrls) in enumerate(mixer):
        controls = [zctrl_control(zynthian_controller(None, s, dict(o)), title, j) for s, o in ctrls]
        screens.append({"page": title, "key": controls[0].group_key, "group": controls[0].group_name,
                        "controls": [control_dict(c) for c in controls]})
    cases.append({"name": "Mixer", "screens": screens})
    return cases


def lv2_cases(electra_one, bundles):
    sys.path.insert(0, str(Path(electra_one) / "tools" / "lv2"))
    import lv2_to_electra
    import lv2model
    cases = []
    for bundle in bundles:
        for plugin in lv2model.load_bundle(Path(bundle)):
            screens = lv2_to_electra.screens(plugin)
            cases.append({"name": plugin.name, "screens": [
                {"page": n, "key": k, "group": g, "controls": [control_dict(c) for c in cs]}
                for n, k, g, cs in screens]})
    return cases


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("engines")
    a.add_argument("-o", "--output", required=True)
    a = sub.add_parser("lv2")
    a.add_argument("--electra-one", required=True)
    a.add_argument("-o", "--output", required=True)
    a.add_argument("bundles", nargs="+")
    a = sub.add_parser("generate")
    a.add_argument("--electra-one", required=True)
    a.add_argument("-o", "--output", required=True)
    a.add_argument("inputs", nargs="+")
    args = ap.parse_args()

    if args.cmd == "engines":
        cases = engines_cases()
    elif args.cmd == "lv2":
        cases = lv2_cases(args.electra_one, args.bundles)
    if args.cmd in ("engines", "lv2"):
        Path(args.output).write_text(json.dumps({"cases": cases}, indent=1) + "\n")
        print(f"{args.output}: {len(cases)} cases")
        return

    source = Path(args.electra_one) / "tools" / "lv2" / "electra_layout.py"
    theirs = load_module(source, "electra_layout_upstream")
    ours_path = REPO / "zyngine" / "electra_layout.py"
    ours = load_module(ours_path, "electra_layout_zynthian")
    has_rows = hasattr(theirs, "pack_rows")
    row_layout = theirs if has_rows else ours
    try:
        commit = subprocess.run(["git", "-C", str(args.electra_one), "log", "-1", "--format=%h", "--", str(source)],
                                capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        commit = ""
    cases = []
    for path in args.inputs:
        cases += json.loads(Path(path).read_text())["cases"]
    fixture = {
        "source": f"electra-one tools/lv2/electra_layout.py {commit}".strip(),
        "source_sha256": sha(shared_part(source.read_text())),
        "rows_source": "electra-one" if has_rows else "zynthian-ui zyngine/electra_layout.py (electra-one has no "
                                                      "row packing yet: regenerate when it has)",
        "cases": [dict(case, expected=expected(theirs, case, row_layout)) for case in cases],
    }
    # (one case a line: the fixture stays small and its diffs readable per case)
    head = {k: v for k, v in fixture.items() if k != "cases"}
    lines = [json.dumps(case, separators=(",", ":")) for case in fixture["cases"]]
    text = json.dumps(head, indent=1)[:-2] + ',\n "cases": [\n' + ",\n".join(lines) + "\n ]\n}\n"
    json.loads(text)
    Path(args.output).write_text(text)
    print(f"{args.output}: {len(cases)} cases, 2x2 from {fixture['source']}, rows from {fixture['rows_source']}")


if __name__ == "__main__":
    main()
