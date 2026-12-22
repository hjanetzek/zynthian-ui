#!/usr/bin/env python3
"""hashrows.py FILE: zdiff3 conflicts where ours differs from base mostly by remapped commit hashes:
ours, minus the lines the commit removed (matched with hex hashes normalised), plus the lines it added
(at the place of its first removed line, else at the end of the region)"""
import re, sys
H = re.compile(r"\b[0-9a-f]{7,40}\b")
norm = lambda s: H.sub("#", s)
f = sys.argv[1]; out = []; st = None; o = b = t = []
for line in open(f).read().split("\n"):
    if line.startswith("<<<<<<< "): st, o, b, t = "o", [], [], []; continue
    if st == "o" and line.startswith("||||||| "): st = "b"; continue
    if st in ("o", "b") and line == "=======": st = "t"; continue
    if st == "t" and line.startswith(">>>>>>> "):
        bs, ts = set(b), set(t)
        removed = {norm(x) for x in b if x not in ts}
        added = [x for x in t if x not in bs]
        res, placed = [], False
        for x in o:
            if norm(x) in removed:
                if not placed: res += added; placed = True
                continue
            res.append(x)
        if not placed: res += added
        out += res; st = None; continue
    (o if st == "o" else b if st == "b" else t if st == "t" else out).append(line)
open(f, "w").write("\n".join(out))
