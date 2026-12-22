#!/usr/bin/env python3
"""conflict_map.py - which of our commits an upstream range runs into, before (or while) rebasing.

For the upstream range OLD_BASE..NEW_BASE and our commits OLD_BASE..OUR_TIP (default main):

  * per upstream commit, its hunks and our commits whose changes overlap them or are within
    --near lines (default 10), with their strand (strand/* markers, or --strand) and feature
    (feature/* markers above the last strand, as on dev);
  * the inverse: per strand / feature, the upstream commits hitting it;
  * a forecast: `git merge-tree --write-tree` of NEW_BASE with our commits (cumulative, per commit
    that touches a file both sides changed; --tips: per strand tip only), the conflict hunks that
    would come up and the commit / strand where each comes up first. Nothing is checked out; the
    merge objects go to a temporary object directory, the repository is not written;
  * moved code: an upstream hunk in lines one of our commits deleted (Python files) is looked up in
    that commit's definition moves (refactor_report.py's matching): where the definition went and
    where it is in OUR_TIP, so the upstream change can be ported there;
  * --hunk FILE:START-END [--at REV]: the same for one range (e.g. a conflict hunk in a rebase;
    lines in REV, default NEW_BASE).

Common state: everything is mapped to OLD_BASE's lines. Each side's net diff `git diff -U0
OLD_BASE..END` gives the changed spans in OLD_BASE coordinates (deleted lines; inserted lines at
their gap, a replacement over the span it replaces); `git blame OLD_BASE..END` attributes inserted
lines, `git blame --reverse OLD_BASE..END` deleted ones (the commit after the last one that had the
line). Two spans conflict-prone: overlapping or adjacent (as git's merge sees it); near: within N
OLD_BASE lines. What isn't seen: a change that a later commit of the same side undid or rewrote
completely (only the surviving attribution counts), moves outside Python definitions, semantic
dependencies (a new upstream API our code needs: read the upstream commits that touch nothing).

Output: Markdown (default), --json, --html. Standard library and git only (plus refactor_report.py
next to this file for the moved code). Read-only.

Examples:
  tools/ease/conflict_map.py 9c0ac5597 origin/tomita main
  tools/ease/conflict_map.py OLD NEW dev --json -o map.json
  tools/ease/conflict_map.py OLD NEW main --hunk zyngui/zynthian_gui.py:120-140
"""
import argparse
import bisect
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


# --------------------------------------------------------------------------
# git

class Git:
    def __init__(self, repo):
        self.repo = repo
        self.env = None

    def run(self, *args, check=True, env=None, ok=(0,)):
        r = subprocess.run(["git", "-C", self.repo, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env, text=True, errors="replace")
        if check and r.returncode not in ok:
            sys.exit("conflict_map: git %s: %s" % (" ".join(args), r.stderr.strip()))
        return r.stdout if check else (r.returncode, r.stdout)

    def rev(self, r):
        return self.run("rev-parse", "--verify", "-q", r + "^{commit}").strip()

    def exists(self, rev, path):
        return self.run("cat-file", "-e", "%s:%s" % (rev, path), check=False)[0] == 0

    def show(self, rev, path, env=None):
        rc, out = self.run("show", "%s:%s" % (rev, path), check=False, env=env)
        return out if rc == 0 else None

    def scratch_env(self):
        """An environment whose new objects go to a temporary directory (the repository's as alternate)."""
        if self.env is None:
            objects = os.path.abspath(os.path.join(self.repo, self.run("rev-parse", "--git-common-dir").strip(),
                                                   "objects"))
            self.tmp = tempfile.mkdtemp(prefix="conflict_map-")
            alt = [objects] + [a for a in os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES", "").split(":") if a]
            self.env = dict(os.environ, GIT_OBJECT_DIRECTORY=self.tmp,
                            GIT_ALTERNATE_OBJECT_DIRECTORIES=":".join(alt))
        return self.env

    def close(self):
        if self.env is not None:
            shutil.rmtree(self.tmp, ignore_errors=True)


def parse_diff(text):
    """git diff -U0 output -> [(old_start, old_count, new_start, new_count)]"""
    out = []
    for line in text.splitlines():
        m = HUNK_RE.match(line)
        if m:
            out.append((int(m.group(1)), int(m.group(2) or 1), int(m.group(3)), int(m.group(4) or 1)))
    return out


def blame_shas(git, rng, path, reverse=False):
    """[sha per line] of `git blame [--reverse] RANGE -- path` (the file at the range's end, or with
    --reverse at its start); None when the file isn't there."""
    args = ["blame", "--porcelain"] + (["--reverse"] if reverse else []) + [rng, "--", path]
    rc, out = git.run(*args, check=False)
    if rc:
        return None
    shas = []
    expect_header = True
    for line in out.split("\n"):
        if expect_header:
            if not line:
                continue
            sha = line.split(" ", 1)[0]
            expect_header = False
        elif line.startswith("\t"):
            shas.append(sha)
            expect_header = True
    return shas


# --------------------------------------------------------------------------
# one side's changes in OLD_BASE coordinates

class Span:
    """A change of one commit in one file, in OLD_BASE lines [start, end) (start == end: an insertion
    before line start); end_lines: the lines it inserted, in the side's END version."""
    __slots__ = ("path", "commit", "start", "end", "end_lines", "deleted")

    def __init__(self, path, commit, start, end, end_lines=(), deleted=0):
        self.path, self.commit, self.start, self.end = path, commit, start, end
        self.end_lines = list(end_lines)
        self.deleted = deleted

    def dist(self, a, b):
        """distance in OLD_BASE lines to [a, b): 0 = overlapping or adjacent"""
        return max(a - self.end, self.start - b, 0)

    def old_text(self):
        return "%d" % self.start if self.start == self.end else "%d-%d" % (self.start, self.end - 1)

    def end_text(self):
        return ranges_text(self.end_lines)


def ranges_text(lines):
    if not lines:
        return ""
    out, s = [], lines[0]
    prev = s
    for x in lines[1:] + [None]:
        if x is not None and x == prev + 1:
            prev = x
            continue
        out.append(str(s) if s == prev else "%d-%d" % (s, prev))
        if x is not None:
            s = prev = x
    return ",".join(out)


class Side:
    """OLD_BASE..END: commits (oldest first), children, and per file the changed spans by commit."""

    def __init__(self, git, old, end, name):
        self.git, self.old, self.end, self.name = git, old, end, name
        self.commits, self.parents, self.children = [], {}, {}
        for line in git.run("rev-list", "--reverse", "--topo-order", "--parents", "%s..%s" % (old, end)).split("\n"):
            if not line:
                continue
            c, *ps = line.split()
            self.commits.append(c)
            self.parents[c] = ps
            for p in ps:
                self.children.setdefault(p, []).append(c)
        self.index = {c: i for i, c in enumerate(self.commits)}
        self.files = set(git.run("diff", "--name-only", "--no-renames", old, end).split("\n")) - {""}
        self._spans = {}
        self._diffs = {}

    def deleter(self, last, path):
        """the commit that deleted a line whose last commit was LAST"""
        kids = [k for k in self.children.get(last, []) if k in self.index]
        if len(kids) > 1:
            touching = [k for k in kids if self.git.run("diff", "--quiet", last, k, "--", path, check=False)[0]]
            kids = touching or kids
        kid = kids[0] if kids else None
        if kid and len(self.parents.get(kid, [])) > 1:
            # a merge: LAST came in through one parent, the deletion through another; the one commit
            # on that other side (since they forked) that changed the file, if there is one
            ps = self.parents[kid]
            frm = [p for p in ps if p == last or self.git.run("merge-base", "--is-ancestor", last, p,
                                                              check=False)[0] == 0]
            side = set()
            for p in frm[:1]:
                for o in ps:
                    if o != p:
                        side |= {c for c in self.git.run("rev-list", "%s..%s" % (p, o), "--", path).split()
                                 if c in self.index}
            if len(side) == 1:
                kid = side.pop()
        return kid

    def diff(self, path, rev=None):
        key = (path, rev)
        if key not in self._diffs:
            self._diffs[key] = parse_diff(self.git.run("diff", "-U0", "--no-renames", "--no-ext-diff",
                                                       self.old, rev or self.end, "--", path))
        return self._diffs[key]

    def spans(self, path):
        """[Span] of the commits of this side in PATH, merged per commit"""
        if path in self._spans:
            return self._spans[path]
        hunks = self.diff(path) if path in self.files else []
        res = []
        if hunks:
            rng = "%s..%s" % (self.old, self.end)
            fwd = blame_shas(self.git, rng, path) if any(h[3] for h in hunks) else []
            rev = blame_shas(self.git, rng, path, reverse=True) if any(h[1] for h in hunks) else []
            if fwd is None:
                fwd = []
            if rev is None:
                rev = []
            raw = []   # (commit, start, end, end_lines, deleted)
            for os_, oc, ns, nc in hunks:
                if oc == 0:
                    a = b = os_ + 1   # -U0: an insertion after line os_
                else:
                    a, b = os_, os_ + oc
                by = {}
                for k in range(oc):
                    ln = os_ + k
                    last = rev[ln - 1] if ln - 1 < len(rev) else None
                    c = self.deleter(last, path) if last and last != self.end else None
                    c = c or "?"
                    by.setdefault(c, [None, None, [], 0])
                    e = by[c]
                    e[0] = ln if e[0] is None else min(e[0], ln)
                    e[1] = ln + 1 if e[1] is None else max(e[1], ln + 1)
                    e[3] += 1
                for k in range(nc):
                    ln = ns + k
                    c = fwd[ln - 1] if ln - 1 < len(fwd) else "?"
                    if c not in self.index:
                        c = "?"
                    by.setdefault(c, [None, None, [], 0])
                    e = by[c]
                    e[0] = a if e[0] is None else min(e[0], a)
                    e[1] = b if e[1] is None else max(e[1], b)
                    e[2].append(ln)
                for c, (s, t, lines, d) in by.items():
                    raw.append((c, s, t, lines, d))
            # merge per commit: spans that touch
            raw.sort(key=lambda r: (r[0], r[1], r[2]))
            for c, s, t, lines, d in raw:
                if res and res[-1].commit == c and s <= res[-1].end:
                    last = res[-1]
                    last.end = max(last.end, t)
                    last.end_lines += lines
                    last.deleted += d
                else:
                    res.append(Span(path, c, s, t, lines, d))
            res.sort(key=lambda sp: (sp.start, sp.end))
        self._spans[path] = res
        return res

    def map_to_old(self, path, start, end, rev=None):
        """lines [start, end] of PATH in REV (default END) -> OLD_BASE interval [a, b)"""
        hunks = self.diff(path, rev)
        a = b = None
        for k in range(start, end + 1):
            hit, delta = None, 0
            for os_, oc, ns, nc in hunks:
                if nc and ns <= k < ns + nc:   # an inserted line: the span it replaces, or its gap
                    hit = (os_ + 1, os_ + 1) if oc == 0 else (os_, os_ + oc)
                    break
                if (ns + nc - 1 < k) if nc else (ns < k):
                    delta += nc - oc
                else:
                    break
            if hit is None:
                hit = (k - delta, k - delta + 1)
            a = hit[0] if a is None else min(a, hit[0])
            b = hit[1] if b is None else max(b, hit[1])
        return a, b


# --------------------------------------------------------------------------
# strands and features

def strand_list(git, ours, args):
    """[(name, tip)] bottom to top: --strand NAME=REV, else the strand/* markers in OLD..TIP"""
    if args.strand:
        out = []
        for s in args.strand:
            name, _, rev = s.partition("=")
            out.append((name, git.rev(rev or name)))
    else:
        out = []
        refs = git.run("for-each-ref", "--format=%(refname:short) %(objectname)", args.strand_refs).split("\n")
        for line in filter(None, refs):
            name, sha = line.split()
            if sha in ours.index or sha == ours.end:
                out.append((name.split("/", 1)[1] if name.startswith("strand/") else name, sha))
    out = [(n, t) for n, t in out if t in ours.index]
    out.sort(key=lambda x: ours.index[x[1]])
    return out


def feature_list(git, ours, strands, args):
    """[(name, tip)] of the feature markers above the last strand (dev's segments)"""
    if args.feature:
        out = [(n, git.rev(r or n)) for n, _, r in (f.partition("=") for f in args.feature)]
    else:
        out = []
        refs = git.run("for-each-ref", "--format=%(refname:short) %(objectname)", args.feature_refs).split("\n")
        for line in filter(None, refs):
            name, sha = line.split()
            out.append((name.split("/", 1)[1] if name.startswith("feature/") else name, sha))
    floor = ours.index[strands[-1][1]] if strands else -1
    out = [(n, t) for n, t in out if t in ours.index and ours.index[t] > floor]
    out.sort(key=lambda x: ours.index[x[1]])
    return out


def segment_of(ours, segs, unsorted):
    """commit -> name of the first segment tip at or above it"""
    tips = [ours.index[t] for _, t in segs]
    names = [n for n, _ in segs]

    def f(c):
        if c not in ours.index:
            return "?"
        i = bisect.bisect_left(tips, ours.index[c])
        return names[i] if i < len(names) else unsorted
    return f


# --------------------------------------------------------------------------
# moved code (refactor_report.py)

class Mover:
    def __init__(self, git, ours):
        self.git, self.ours = git, ours
        self.rr = None
        self._an, self._defs = {}, {}
        try:
            sys.path.insert(0, HERE)
            import refactor_report as rr
            self.rr = rr
            self.gitrr = rr.Git(git.repo)
            self.norm = rr.Normaliser(rr.DEFAULT_STRIP)
        except Exception as e:  # pragma: no cover
            print("conflict_map: no moved-code lookup (%s)" % e, file=sys.stderr)

    def defs(self, rev, path):
        key = (rev, path)
        if key not in self._defs:
            text = self.git.show(rev, path)
            self._defs[key] = (self.rr.collect(path, text, self.norm) or []) if text else []
        return self._defs[key]

    def enclosing(self, rev, path, a, b):
        """the innermost definitions of PATH at REV around OLD lines [a, b)"""
        ds = [d for d in self.defs(rev, path) if d.start <= max(a, b - 1) and d.end >= a]
        if not ds:
            return []
        inner = min(d.end - d.start for d in ds)
        return [d for d in ds if d.end - d.start == inner]

    def analysis(self, commit):
        if commit not in self._an:
            parent = self.ours.parents[commit][0]
            items, *_ = self.rr.analyse(self.gitrr, parent, commit, self.norm, self.rr.DEFAULT_THRESHOLD, [])
            self._an[commit] = items
        return self._an[commit]

    def where(self, path, a, b, commit):
        """[{qual, kind, to_path, to_qual, tip_lines}] for upstream lines [a, b) of PATH our COMMIT deleted"""
        if not self.rr or not path.endswith(".py") or commit not in self.ours.parents:
            return []
        out = []
        for d in self.enclosing(self.ours.old, path, a, b):
            for it in self.analysis(commit):
                if it.b is None or it.b.path != path or it.b.qual != d.qual:
                    continue
                if it.a is not None and (it.a.path, it.a.qual) == (path, d.qual):
                    continue   # changed in place: no move
                r = {"qual": d.qual, "kind": it.kind}
                if it.a is not None:
                    r["to_path"], r["to_qual"] = it.a.path, it.a.qual
                    at = [x for x in self.defs(self.ours.end, it.a.path) if x.qual == it.a.qual]
                    r["tip_lines"] = "%d-%d" % (at[0].start, at[0].end) if at else None
                out.append(r)
        return out

    def close(self):
        if self.rr:
            self.gitrr.close()


# --------------------------------------------------------------------------
# the map

class Map:
    def __init__(self, git, args):
        self.git, self.args = git, args
        self.old, self.new, self.tip = git.rev(args.old_base), git.rev(args.new_base), git.rev(args.our_tip)
        for n, v in (("OLD_BASE", self.old), ("NEW_BASE", self.new), ("OUR_TIP", self.tip)):
            if not v:
                sys.exit("conflict_map: %s is no commit" % n)
        for n, v in (("NEW_BASE", self.new), ("OUR_TIP", self.tip)):
            if git.run("merge-base", "--is-ancestor", self.old, v, check=False)[0]:
                sys.exit("conflict_map: OLD_BASE is not an ancestor of %s" % n)
        self.up = Side(git, self.old, self.new, "upstream")
        self.ours = Side(git, self.old, self.tip, "ours")
        self.strands = strand_list(git, self.ours, args)
        self.features = feature_list(git, self.ours, self.strands, args)
        self.strand_of = segment_of(self.ours, self.strands, "(above %s)" % (self.strands[-1][0] if self.strands
                                                                             else "strands"))
        self.feature_of = segment_of(self.ours, self.features, "(unsorted)") if self.features else None
        self.info = {}
        fmt = "%H%x00%h%x00%as%x00%an%x00%s"
        for side in (self.up, self.ours):
            if side.commits:
                out = git.run("show", "-s", "--format=" + fmt, *side.commits)
                for line in filter(None, out.split("\n")):
                    h, short, date, author, subj = line.split("\0")
                    self.info[h] = {"short": short[:9], "date": date, "subject": subj}
        self.both = sorted(self.up.files & self.ours.files)
        self.mover = Mover(git, self.ours) if not args.no_moves else None

    def label(self, c):
        i = self.info.get(c)
        return "%s %s" % (i["short"], i["subject"]) if i else "(unattributed)" if c == "?" else c[:9]

    def where(self, c):
        s = self.strand_of(c)
        if self.feature_of and s.startswith("(above"):
            return "feature " + self.feature_of(c)
        return s

    def compute_spans(self):
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(lambda p: (self.up.spans(p), self.ours.spans(p)), self.both))

    def contacts(self, path, a, b, side, near):
        """[(span, dist)] of SIDE's spans in PATH within NEAR of [a, b)"""
        best = {}
        for sp in side.spans(path):
            d = sp.dist(a, b)
            if d <= near and (sp.commit not in best or d < best[sp.commit][1]
                              or (d == 0 and sp.deleted and not best[sp.commit][0].deleted)):
                best[sp.commit] = (sp, d)
        return list(best.values())

    def moved(self, path, a, b, contacts):
        """moved-code lookups for our deleting spans that cover [a, b)"""
        if not self.mover:
            return []
        out = []
        for sp, d in contacts:
            if d == 0 and sp.deleted and sp.start <= a and (b <= sp.end or a == b) and sp.commit != "?":
                for r in self.mover.where(path, a, max(b, a + 1), sp.commit):
                    r["commit"] = sp.commit
                    out.append(r)
        return out

    # ---- upstream commits

    def upstream_view(self):
        near = self.args.near
        rows = {}
        for path in self.both:
            for u in self.up.spans(path):
                cs = self.contacts(path, u.start, u.end, self.ours, near)
                rows.setdefault(u.commit, []).append({
                    "path": path, "old": u.old_text(), "new": u.end_text(), "old_start": u.start, "old_end": u.end,
                    "ours": [{"commit": sp.commit, "dist": d, "strand": self.where(sp.commit), "old": sp.old_text(),
                              "tip": sp.end_text()} for sp, d in sorted(cs, key=lambda x: (x[1], x[0].start))],
                    "moved": self.moved(path, u.start, u.end, cs)})
        out = []
        for c in self.up.commits + ["?"]:
            files = set(self.git.run("diff-tree", "-r", "--no-commit-id", "--name-only", "-m", "--first-parent",
                                     c).split("\n")) - {""} if c != "?" else set()
            hunks = rows.get(c, [])
            if c == "?" and not hunks:
                continue
            i = self.info.get(c, {"short": "?", "date": "", "subject": "(unattributed lines)"})
            out.append({"commit": c, "short": i["short"], "date": i["date"], "subject": i["subject"],
                        "merge": len(self.up.parents.get(c, [])) > 1, "files": sorted(files),
                        "shared_files": sorted(files & set(self.both)), "hunks": hunks})
        return out

    def inverse_view(self, upv):
        by = {}
        for u in upv:
            for h in u["hunks"]:
                for o in h["ours"]:
                    e = by.setdefault(o["strand"], {})
                    k = e.setdefault(u["commit"], {"overlap": 0, "near": 0, "files": set(), "ours": set()})
                    k["overlap" if o["dist"] == 0 else "near"] += 1
                    k["files"].add(h["path"])
                    k["ours"].add(o["commit"])
        order = [n for n, _ in self.strands] + ["(above %s)" % self.strands[-1][0] if self.strands else "(above strands)"]
        order += ["feature " + n for n, _ in self.features] + ["feature (unsorted)", "?"]
        out = []
        for s in sorted(by, key=lambda s: order.index(s) if s in order else len(order)):
            ups = []
            for c, k in by[s].items():
                i = self.info.get(c, {"short": "?", "subject": "(unattributed)"})
                ups.append({"commit": c, "short": i["short"], "subject": i["subject"], "overlap": k["overlap"],
                            "near": k["near"], "files": sorted(k["files"]), "ours": sorted(k["ours"],
                            key=lambda x: self.ours.index.get(x, -1))})
            ups.sort(key=lambda x: self.up.index.get(x["commit"], 1 << 30))
            out.append({"strand": s, "upstream": ups})
        return out

    # ---- forecast

    def merge(self, commit):
        env = self.git.scratch_env()
        rc, out = self.git.run("-c", "merge.conflictStyle=diff3", "merge-tree", "--write-tree", "--merge-base",
                               self.old, self.new, commit, check=False, env=env)
        lines = out.split("\n")
        tree = lines[0].strip()
        conflicted = {}
        msgs = []
        i = 1
        while i < len(lines) and lines[i]:
            meta, _, path = lines[i].partition("\t")
            conflicted.setdefault(path, set()).add(meta.split()[-1])
            i += 1
        msgs = [m for m in lines[i + 1:] if m.startswith("CONFLICT")]
        if rc not in (0, 1):
            sys.exit("conflict_map: git merge-tree failed at %s: %s" % (commit[:9], out[-500:]))
        hunks = []
        for path in sorted(conflicted):
            if conflicted[path] != {"1", "2", "3"}:
                hunks.append({"path": path, "kind": "file", "stages": sorted(conflicted[path]), "merged": "",
                              "old_start": 1, "old_end": 1 << 30})
                continue
            text = self.git.show(tree, path, env=env) or ""
            hunks += self.parse_conflicts(path, text, commit)
        return hunks, msgs

    def old_path(self, path, commit):
        """PATH's name in OLD_BASE (renamed by upstream or by us)"""
        if self.git.exists(self.old, path):
            return path
        for rev in (self.new, commit):
            for line in self.git.run("diff", "--name-status", "-M", self.old, rev).split("\n"):
                f = line.split("\t")
                if len(f) == 3 and f[0].startswith("R") and f[2] == path:
                    return f[1]
        return path

    def parse_conflicts(self, path, text, commit):
        opath = self.old_path(path, commit)
        old_lines = (self.git.show(self.old, opath) or "").split("\n")
        out = []
        st, start, sec = None, 0, {"ours": [], "base": [], "theirs": []}
        before = []
        n = 0
        for n, line in enumerate(text.split("\n"), 1):
            if line.startswith("<<<<<<< "):
                st, start, sec = "ours", n, {"ours": [], "base": [], "theirs": []}
                continue
            if st == "ours" and line.startswith("||||||| "):
                st = "base"
                continue
            if st in ("ours", "base") and line == "=======":
                st = "theirs"
                continue
            if st == "theirs" and line.startswith(">>>>>>> "):
                a, b = self.locate(path, old_lines, sec, before, start)
                out.append({"path": path, "old_path": opath, "kind": "content", "merged": "%d-%d" % (start, n), "old_start": a,
                            "old_end": b, "base_lines": len(sec["base"]), "upstream_lines": len(sec["ours"]),
                            "our_lines": len(sec["theirs"])})
                st = None
                continue
            if st:
                sec[st].append(line)
            else:
                before.append(line)
        return out

    def locate(self, path, old_lines, sec, before, hint):
        """OLD_BASE interval of a conflict hunk: its base section found in OLD_BASE (nearest to the hint),
        else the gap after the last context line before it"""
        def find(seq):
            if not seq:
                return None
            best = None
            first = seq[0]
            for i, line in enumerate(old_lines):
                if line == first and old_lines[i:i + len(seq)] == seq:
                    if best is None or abs(i - hint) < abs(best - hint):
                        best = i
            return best
        i = find(sec["base"])
        if i is not None:
            return i + 1, i + 1 + len(sec["base"])
        for k in range(1, min(6, len(before)) + 1):
            ctx = before[-k:]
            i = find(ctx)
            if i is not None:
                g = i + len(ctx) + 1
                return g, g
        return 1, 1 << 30

    def attribute(self, h, upto=None):
        """upstream and our commits at a conflict hunk (overlapping: dist 0)"""
        path = h.get("old_path") or h["path"]
        a, b = h["old_start"], h["old_end"]
        ups = sorted({sp.commit for sp, _ in self.contacts(path, a, b, self.up, 0) if sp.commit != "?"},
                     key=lambda c: self.up.index.get(c, 1 << 30))
        ours = sorted({sp.commit for sp, _ in self.contacts(path, a, b, self.ours, 0)
                       if sp.commit != "?" and upto is None or self.ours.index.get(sp.commit, -1) <= upto},
                      key=lambda c: self.ours.index.get(c, 1 << 30))
        return ups, ours

    def forecast(self):
        t0 = time.time()
        both = set(self.both)
        if self.args.tips:
            points = [t for _, t in self.strands] + ([self.tip] if not self.strands or self.strands[-1][1] != self.tip
                                                     else [])
        else:
            touched = []
            cur = None
            for line in self.git.run("log", "--reverse", "--topo-order", "--format=%x00%H", "--name-only",
                                     "--no-renames", "%s..%s" % (self.old, self.tip)).split("\n"):
                if line.startswith("\0"):
                    cur = line[1:]
                elif line and line in both and (not touched or touched[-1] != cur):
                    touched.append(cur)
            points = touched
        seen = {}   # path -> [(a, b, first commit)] already reported
        events = []
        for c in points:
            hunks, msgs = self.merge(c)
            new = []
            for h in hunks:
                ups, ours = self.attribute(h, self.ours.index.get(c))
                prev = seen.setdefault(h["path"], [])
                same = [x for x in prev if max(h["old_start"], x[0]) <= min(h["old_end"], x[1])]
                if same and (self.args.tips or c not in ours):
                    continue   # the same conflict as at an earlier commit (overlapping or adjacent)
                prev.append((h["old_start"], h["old_end"], c))
                h = dict(h, upstream=ups, ours=ours, again=same[0][2] if same else None)
                new.append(h)
            if new:
                events.append({"at": c, "strand": self.where(c), "hunks": new,
                               "messages": [m for m in msgs if any(h["path"] in m for h in new)]})
        return {"mode": "strand tips" if self.args.tips else "per commit", "merges": len(points),
                "seconds": round(time.time() - t0, 2), "events": events}

    # ---- one hunk

    def hunk(self, spec, at):
        m = re.match(r"^(.*):(\d+)(?:-(\d+))?$", spec)
        if not m:
            sys.exit("conflict_map: --hunk FILE:START-END")
        path, s, e = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
        rev = self.git.rev(at)
        if rev == self.old:
            a, b = s, e + 1
        else:
            a, b = self.up.map_to_old(path, s, e, rev)
        near = self.args.near
        ups = self.contacts(path, a, b, self.up, near)
        ours = self.contacts(path, a, b, self.ours, near)
        return {"path": path, "at": at, "lines": "%d-%d" % (s, e), "old_start": a, "old_end": b,
                "upstream": [{"commit": sp.commit, "dist": d, "label": self.label(sp.commit), "old": sp.old_text(),
                              "new": sp.end_text()} for sp, d in sorted(ups, key=lambda x: x[1])],
                "ours": [{"commit": sp.commit, "dist": d, "label": self.label(sp.commit), "strand": self.where(sp.commit),
                          "old": sp.old_text(), "tip": sp.end_text()} for sp, d in sorted(ours, key=lambda x: x[1])],
                "moved": self.moved(path, a, b, ours)}


# --------------------------------------------------------------------------
# output

def md_escape(s):
    return s.replace("|", "\\|")


def render_md(m, data):
    a = m.args
    L = []
    w = L.append
    if "hunk" in data:
        h = data["hunk"]
        w("# Conflict map: %s:%s (at %s)" % (h["path"], h["lines"], h["at"]))
        w("")
        w("OLD_BASE %s lines %s; near: %d lines." % (m.old[:9], Span(h["path"], "", h["old_start"],
                                                                      h["old_end"]).old_text(), a.near))
        w("")
        w("| side | commit | strand | dist | OLD lines | lines at its end |")
        w("|---|---|---|---:|---|---|")
        for u in h["upstream"]:
            w("| upstream | %s | | %d | %s | %s |" % (md_escape(u["label"]), u["dist"], u["old"], u["new"]))
        for o in h["ours"]:
            w("| ours | %s | %s | %d | %s | %s |" % (md_escape(o["label"]), o["strand"], o["dist"], o["old"], o["tip"]))
        for mv in h["moved"]:
            w("")
            w("Moved: `%s` %s by %s → %s" % (mv["qual"], mv["kind"], m.label(mv["commit"]), moved_to(mv)))
        return "\n".join(L) + "\n"
    w("# Conflict map: %s..%s onto %s" % (m.old[:9], m.new[:9], a.our_tip))
    w("")
    w("Upstream %s..%s: %d commits; ours %s..%s (%s): %d commits; files changed by both: %d; near: %d "
      "lines (OLD_BASE). %.1f s." % (m.old[:9], m.new[:9], len(m.up.commits), m.old[:9], m.tip[:9], a.our_tip,
                                     len(m.ours.commits), len(m.both), a.near, data["seconds"]))
    w("")
    if m.strands:
        w("Strands: " + ", ".join("%s %s (%d)" % (n, t[:9], c) for (n, t), c in zip(m.strands, strand_counts(m))))
        if m.features:
            w("")
            w("Features: " + ", ".join("%s %s" % (n, t[:9]) for n, t in m.features))
        w("")
    fc = data.get("forecast")
    if fc:
        w("## Forecast (`git merge-tree`, %s: %d merges, %.1f s)" % (fc["mode"], fc["merges"], fc["seconds"]))
        w("")
        if not fc["events"]:
            w("No conflicts.")
        else:
            w("| strand | %s | file | merged lines | OLD lines | upstream | ours |"
              % ("at (strand tip)" if fc["mode"] == "strand tips" else "first at"))
            w("|---|---|---|---|---|---|---|")
            for ev in fc["events"]:
                for h in ev["hunks"]:
                    old = "?" if h["old_end"] >= 1 << 30 else Span("", "", h["old_start"], h["old_end"]).old_text()
                    kind = "" if h["kind"] == "content" else " (%s, stages %s)" % (h["kind"], ",".join(h["stages"]))
                    again = " (again: the region conflicted at %s)" % m.info[h["again"]]["short"] if h.get("again") else ""
                    w("| %s | %s%s | %s%s | %s | %s | %s | %s |" % (
                        ev["strand"], md_escape(m.label(ev["at"])), again, h["path"], kind, h["merged"], old,
                        ", ".join(m.info.get(c, {"short": c[:9]})["short"] for c in h["upstream"]) or "—",
                        ", ".join(m.info.get(c, {"short": c[:9]})["short"] for c in h["ours"]) or "—"))
        w("")
    w("## By strand / feature: the upstream commits hitting it")
    w("")
    w("| strand | upstream commit | overlap | near | files | our commits |")
    w("|---|---|---:|---:|---|---|")
    for s in data["inverse"]:
        for u in s["upstream"]:
            w("| %s | %s %s | %d | %d | %s | %s |" % (
                s["strand"], u["short"], md_escape(u["subject"][:70]), u["overlap"], u["near"],
                ", ".join(f.rsplit("/", 1)[-1] for f in u["files"]),
                ", ".join(m.info.get(c, {"short": c[:9]})["short"] for c in u["ours"])))
    w("")
    w("## Upstream commits")
    w("")
    quiet = []
    for u in data["upstream"]:
        hit = [h for h in u["hunks"] if h["ours"]]
        if not hit:
            quiet.append(u)
            continue
        w("### %s %s (%s%s)" % (u["short"], md_escape(u["subject"]), u["date"], ", merge" if u["merge"] else ""))
        w("")
        w("| file | OLD lines | NEW lines | our commits (dist) | moved |")
        w("|---|---|---|---|---|")
        for h in hit:
            ours = "<br>".join("%s %s (%s, %d)" % (m.info.get(o["commit"], {"short": "?"})["short"],
                                                     md_escape(m.info.get(o["commit"], {"subject": ""})["subject"][:60]),
                                                     o["strand"], o["dist"]) for o in h["ours"])
            mv = "<br>".join("`%s` → %s" % (x["qual"], moved_to(x)) for x in h["moved"])
            w("| %s | %s | %s | %s | %s |" % (h["path"], h["old"], h["new"], ours, mv))
        w("")
    if quiet:
        w("### Without contact (no change of ours within %d lines)" % a.near)
        w("")
        for u in quiet:
            sf = u["shared_files"]
            w("- %s %s%s" % (u["short"], md_escape(u["subject"]), " (merge)" if u["merge"] else
                             " — shared files: " + ", ".join(sf) if sf else ""))
        w("")
    return "\n".join(L) + "\n"


def moved_to(mv):
    if "to_path" not in mv:
        return "(%s, no destination)" % mv["kind"]
    tip = (" (tip lines %s)" % mv["tip_lines"]) if mv.get("tip_lines") else " (not at the tip under that name)"
    return "%s `%s`%s" % (mv["to_path"], mv["to_qual"], tip)


def strand_counts(m):
    out, prev = [], -1
    for _, t in m.strands:
        i = m.ours.index[t]
        out.append(i - prev)
        prev = i
    return out


def render_html(md):
    """a minimal Markdown (headings, tables, lists, paragraphs) to HTML page"""
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>conflict map</title><style>"
           "body{font:14px system-ui,sans-serif;margin:1.5em;max-width:110em}table{border-collapse:collapse;"
           "margin:.5em 0}td,th{border:1px solid #bbb;padding:2px 6px;vertical-align:top;text-align:left}"
           "code{background:#eee;padding:0 2px}@media(prefers-color-scheme:dark){body{background:#111;color:#ddd}"
           "code{background:#333}td,th{border-color:#555}}</style></head><body>"]
    def inline(s):
        s = html.escape(s.replace("\\|", "\0"), quote=False).replace("\0", "|").replace("&lt;br&gt;", "<br>")
        return re.sub(r"`([^`]*)`", r"<code>\1</code>", s)
    rows, inlist = [], False
    def flush():
        nonlocal rows
        if rows:
            out.append("<table>")
            for i, r in enumerate(rows):
                if i == 1:
                    continue
                tag = "th" if i == 0 else "td"
                out.append("<tr>" + "".join("<%s>%s</%s>" % (tag, inline(c.strip()), tag) for c in r) + "</tr>")
            out.append("</table>")
            rows = []
    for line in md.split("\n"):
        if line.startswith("|"):
            rows.append(re.split(r"(?<!\\)\|", line.strip())[1:-1])
            continue
        flush()
        if line.startswith("- "):
            if not inlist:
                out.append("<ul>")
                inlist = True
            out.append("<li>%s</li>" % inline(line[2:]))
            continue
        if inlist:
            out.append("</ul>")
            inlist = False
        m = re.match(r"^(#+) (.*)", line)
        if m:
            out.append("<h%d>%s</h%d>" % (len(m.group(1)), inline(m.group(2)), len(m.group(1))))
        elif line:
            out.append("<p>%s</p>" % inline(line))
    flush()
    out.append("</body></html>")
    return "\n".join(out) + "\n"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                epilog="\n\n".join(__doc__.split("\n\n")[1:]),
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("old_base", metavar="OLD_BASE")
    p.add_argument("new_base", metavar="NEW_BASE")
    p.add_argument("our_tip", metavar="OUR_TIP", nargs="?", default="main")
    p.add_argument("-C", "--repo", default=".", help="repository (default: .)")
    p.add_argument("--near", type=int, default=10, help="lines (OLD_BASE) that count as near (default 10)")
    p.add_argument("--hunk", metavar="FILE:START-END", help="only this range (lines in --at)")
    p.add_argument("--at", metavar="REV", help="the revision of --hunk's lines (default NEW_BASE; OLD_BASE "
                   "or any descendant of it)")
    p.add_argument("--strand", action="append", metavar="NAME=REV",
                   help="a strand tip, bottom to top (repeatable; default: the --strand-refs markers in the range)")
    p.add_argument("--strand-refs", default="refs/heads/strand/*", help="default refs/heads/strand/*")
    p.add_argument("--feature", action="append", metavar="NAME=REV", help="a feature marker (repeatable)")
    p.add_argument("--feature-refs", default="refs/heads/feature/*", help="default refs/heads/feature/*")
    p.add_argument("--tips", action="store_true", help="forecast at the strand tips only (faster, less precise)")
    p.add_argument("--no-forecast", action="store_true", help="no git merge-tree forecast")
    p.add_argument("--no-moves", action="store_true", help="no moved-code lookup")
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="JSON instead of Markdown")
    fmt.add_argument("--html", action="store_true", help="an HTML page instead of Markdown")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    return p.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    t0 = time.time()
    git = Git(a.repo)
    m = Map(git, a)
    try:
        if a.hunk:
            data = {"hunk": m.hunk(a.hunk, a.at or a.new_base)}
        else:
            m.compute_spans()
            upv = m.upstream_view()
            data = {"old_base": m.old, "new_base": m.new, "our_tip": m.tip, "near": a.near,
                    "strands": [{"name": n, "tip": t} for n, t in m.strands],
                    "features": [{"name": n, "tip": t} for n, t in m.features],
                    "shared_files": m.both, "upstream": upv, "inverse": m.inverse_view(upv)}
            if not a.no_forecast:
                data["forecast"] = m.forecast()
        data["seconds"] = round(time.time() - t0, 2)
        if a.json:
            data["commits"] = m.info
            text = json.dumps(data, indent=1, default=sorted) + "\n"
        else:
            text = render_md(m, data)
            if a.html:
                text = render_html(text)
    finally:
        git.close()
        if m.mover:
            m.mover.close()
    if a.output:
        with open(a.output, "w") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
