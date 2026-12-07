#!/usr/bin/python3
"""Which text doesn't grow with the screen scaling (zynqt/scale_audit.py, docs/qt-theming.md
"Screen scaling").

    tools/scale_audit.py DIR [-t TOLERANCE]

DIR holds the dumps of a Qt UI run with ZYNTHIAN_QT_SCALE_AUDIT=DIR: <screen>-<percent>.json,
written after each change of the screen or the scaling (e.g. a preview stepping the scaling with
-s ui_scale_up). For each screen, its dump at 100 % (else the smallest) is compared with each
other scaling; texts whose drawn size changed by less than TOLERANCE (default 0.5) x the scaling's
change are listed. Exit code 1 if any.
"""

import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from zynqt.scale_audit import compare  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("dir")
    p.add_argument("-t", "--tolerance", type=float, default=0.5)
    args = p.parse_args()
    dumps = {}
    for path in glob.glob(os.path.join(args.dir, "*-*.json")):
        m = re.match(r"(.+)-(\d+)\.json$", os.path.basename(path))
        if m:
            dumps.setdefault(m.group(1), {})[int(m.group(2))] = path
    bad = 0
    for screen, by_percent in sorted(dumps.items()):
        if len(by_percent) < 2:
            continue
        base = 100 if 100 in by_percent else min(by_percent)
        with open(by_percent[base]) as f:
            a = json.load(f)
        for percent, path in sorted(by_percent.items()):
            if percent == base:
                continue
            with open(path) as f:
                b = json.load(f)
            flagged = compare(a, b, percent / base, args.tolerance)
            matched = sum(1 for e in a if any(o["key"] == e["key"] for o in b))
            print(f"{screen}: {base}% -> {percent}%: {len(flagged)} of {matched} texts don't follow")
            for ea, eb, growth in flagged:
                print(f"    x{growth:<5} {ea['px']:>6} -> {eb['px']:<6} {ea['key']}")
            bad += len(flagged)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
