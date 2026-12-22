#!/usr/bin/env python3
"""refactor_report.py - which definitions moved where in a git refactoring series.

For every commit of a range, the changed Python files are parsed before and
after with ``ast``. Functions, methods (``Class.method``), classes, module- and
class-level assignments and top-level code blocks are matched across all files
of the commit:

  1. identical normalised body (anywhere: "moved unchanged"),
  2. same place (file and qualified name),
  3. same bare name (method -> module function),
  4. body similarity above a threshold.

Normalisation drops docstrings, comments, formatting and indentation (the bodies
are compared as ``ast.unparse()`` tokens), strips attribute prefixes such as
``self.`` (so ``self.foo()`` == ``foo()``), ignores ``self``/``cls`` parameters
and the function's own name, and maps renamed parameters by position.

Leftovers are checked line by line: a new definition whose lines come from the
removed lines of other definitions is "extracted"; a removed definition whose
lines show up in other definitions is "inlined". What is left is really new or
really removed - where behaviour can change.

What it can't see: code split so that no part resembles the old body (it then shows as
"new" plus "removed"/"changed"), and moves whose bodies were rewritten beyond ~35 %
similarity. Statements that only differ in ``self.x`` vs ``x`` (an attribute became a local)
are shown as "equal after normalisation" (~), not hidden.

--lost-upstream OLD_BASE NEW_BASE BRANCH checks a branch rebased from OLD_BASE onto NEW_BASE:
every line that an upstream commit in OLD_BASE..NEW_BASE added or changed and that is still
in NEW_BASE (``git blame -w``) is looked up in BRANCH: kept at its place, or deleted by the
branch and then found (normalised) among the lines the branch added - in the files of the
commit that deleted it, long lines anywhere - unchanged ("arrived"), similar ("changed",
with a check whether upstream's own edit of the line is there), as its pre-upstream version
("reverted"), or nowhere ("lost"). Lines upstream deleted that the branch adds again are
"re-added". Formatting-only upstream hunks are classified "format", not flagged.

Standard library only (Python 3.9+; parsing a repository needs a Python that can parse its
code). The --tui view needs ``textual``.

Examples:
  # the current branch against its upstream (the default)
  refactor_report.py -C ~/src/project
  # a branch against its upstream, into a pager
  refactor_report.py -C ~/src/project my-branch --color always | less -R
  # an explicit range, one commit, or the range as one diff
  refactor_report.py origin/main..my-branch
  refactor_report.py 1a2b3c4d
  refactor_report.py origin/main..my-branch --squash
  # a self-contained HTML report
  refactor_report.py origin/main..my-branch --html -o report.html
  # only the tables and the summary
  refactor_report.py --no-diffs
  # diffs through delta, if installed; the code of new/removed definitions too
  refactor_report.py --delta --bodies
  # interactive: commits -> definitions -> side by side (needs textual)
  refactor_report.py --tui
  # after a rebase of main from OLD onto NEW: upstream changes lost in moved code
  refactor_report.py --lost-upstream OLD NEW main
  refactor_report.py --lost-upstream OLD NEW main --html -o lost.html
"""

from __future__ import annotations

import argparse
import ast
import difflib
import fnmatch
import html
import io
import os
import re
import shutil
import subprocess
import sys
import time
import tokenize
import warnings
from collections import Counter, defaultdict

# Attribute prefixes neutralised before comparing ("self.zyngui.x" -> "x").
# Longest first. Override with --strip.
DEFAULT_STRIP = ["self.zyngui", "self", "cls"]
DEFAULT_THRESHOLD = 0.6
NAME_THRESHOLD = 0.35    # same bare name, other place
MIN_TOKENS = 12          # smaller defs only match by name
THIN_LINES = 4           # "thin" wrapper: at most this many body lines
TOP_K = 8                # similarity candidates scored per definition

KINDS = ["removed", "inlined", "new", "extracted", "moved+changed", "changed",
         "wrapper", "moved", "unchanged"]
KIND_HELP = {
    "removed": "gone, no destination found",
    "inlined": "gone, its lines are found in other definitions",
    "new": "new, no source found",
    "extracted": "new, its lines come from other definitions",
    "moved+changed": "other file/class/name, body changed",
    "changed": "same place, body changed",
    "wrapper": "same place, now calls the moved code",
    "moved": "other file/class/name, same body",
    "unchanged": "same place, same body",
}

# --------------------------------------------------------------------------
# git


class Git:
    def __init__(self, repo):
        self.repo = repo
        self._cat = None

    def run(self, *args, check=True):
        r = subprocess.run(["git", "-C", self.repo] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        if check and r.returncode != 0:
            raise SystemExit("git %s: %s" % (" ".join(args), r.stderr.strip()))
        return r.stdout if r.returncode == 0 else None

    def show(self, rev, path):
        """File content at rev, or None."""
        if self._cat is None:
            self._cat = subprocess.Popen(["git", "-C", self.repo, "cat-file", "--batch"],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._cat.stdin.write(("%s:%s\n" % (rev, path)).encode())
        self._cat.stdin.flush()
        header = self._cat.stdout.readline().decode().split()
        if len(header) < 3 or header[1] == "missing":
            return None
        data = self._cat.stdout.read(int(header[2]))
        self._cat.stdout.read(1)
        return data.decode("utf-8", "replace")

    def close(self):
        if self._cat:
            self._cat.stdin.close()
            self._cat.wait()


def resolve_range(git, spec):
    """Returns (list of (commit, parent, subject), description)."""
    if spec is None:
        spec = "HEAD"
    if ".." not in spec and "^" not in spec:
        up = git.run("rev-parse", "--abbrev-ref", "--symbolic-full-name", spec + "@{upstream}",
                     check=False)
        if up and up.strip():
            spec = "%s..%s" % (up.strip(), spec)
        else:
            spec = spec + "^!"
    out = git.run("rev-list", "--reverse", "--first-parent", "--format=%H %P%x00%s", spec)
    commits = []
    lines = out.splitlines()
    for i in range(0, len(lines) - 1, 2):
        head, _, subject = lines[i + 1].partition("\0")
        parts = head.split()
        commits.append((parts[0], parts[1] if len(parts) > 1 else EMPTY_TREE, subject))
    return commits, spec


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def changed_files(git, parent, commit):
    """[(old path or None, new path or None)] for changed .py files, and the other count."""
    out = git.run("diff-tree", "-r", "-M", "--no-commit-id", "--name-status", parent, commit)
    files, other = [], 0
    for line in out.splitlines():
        f = line.split("\t")
        st = f[0][0]
        if st == "R" or st == "C":
            old, new = f[1], f[2]
        elif st == "A":
            old, new = None, f[1]
        elif st == "D":
            old, new = f[1], None
        else:
            old = new = f[1]
        if (old or new).endswith(".py") or (new or old).endswith(".py"):
            files.append((old, new))
        else:
            other += 1
    return files, other


# --------------------------------------------------------------------------
# definitions

TOKEN_RE = re.compile(r"[A-Za-z_]\w*|\d[\w.]*|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\S")
IDENT_RE = re.compile(r"[A-Za-z_]\w*$")
TRIVIAL = {"else:", "try:", "finally:", "return", "pass", "break", "continue", "return None",
           "return False", "return True", "except:", "except Exception:"}


class Defn:
    __slots__ = ("path", "qual", "place", "name", "type", "start", "end", "lines", "hidden",
                 "norm", "nlines", "tokens", "tcount", "params", "body_start", "id")

    def __repr__(self):
        return "%s:%d %s" % (self.path, self.start, self.qual)

    @property
    def nsrc(self):
        return self.end - self.start + 1


class Normaliser(ast.NodeTransformer):
    def __init__(self, strip):
        self.strip = [tuple(s.split(".")) for s in sorted(strip, key=lambda s: -s.count("."))]

    def visit_Attribute(self, node):
        parts, base = [], node
        while isinstance(base, ast.Attribute):
            parts.append(base.attr)
            base = base.value
        if isinstance(base, ast.Name):
            chain = [base.id] + parts[::-1]
            for pre in self.strip:
                n = len(pre)
                if len(chain) > n and tuple(chain[:n]) == pre:
                    new = ast.Name(id=chain[n], ctx=ast.Load())
                    for attr in chain[n + 1:]:
                        new = ast.Attribute(value=new, attr=attr, ctx=ast.Load())
                    new.ctx = node.ctx
                    return ast.copy_location(new, node)
        return self.generic_visit(node)


def _strip_docstring(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None),
                                                             ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:], body[0]
    return body, None


def _func_params(node):
    a = node.args
    names = [x.arg for x in getattr(a, "posonlyargs", []) + a.args]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    if a.vararg:
        names.append(a.vararg.arg)
    names += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        names.append(a.kwarg.arg)
    return names


def _norm_node(node, normaliser):
    """node normalised (in place: the trees are parsed for this and used once), unparsed."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        node.body, _ = _strip_docstring(node.body)
        if not node.body:
            node.body = [ast.Pass()]
        node.name = "_"
        a = node.args
        if a.posonlyargs and a.posonlyargs[0].arg in ("self", "cls"):
            a.posonlyargs = a.posonlyargs[1:]
        elif a.args and a.args[0].arg in ("self", "cls"):
            a.args = a.args[1:]
        node.decorator_list = [d for d in node.decorator_list if not (
            isinstance(d, ast.Name) and d.id in ("staticmethod", "classmethod"))]
    elif isinstance(node, ast.ClassDef):
        node.name = "_"
    node = normaliser.visit(node)
    try:
        return ast.unparse(node)
    except Exception:
        return ast.dump(node)


def collect(path, text, normaliser):
    """All definitions of a file, or None if it doesn't parse."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    lines = text.splitlines()
    defs = []
    seen = Counter()

    def add(qual, place, name, typ, start, end, hidden, normtext, params, body_start=None):
        seen[qual] += 1
        if seen[qual] > 1:
            qual = "%s#%d" % (qual, seen[qual])
            if not place.endswith(">"):
                place = qual
        d = Defn()
        d.path, d.qual, d.place, d.name, d.type = path, qual, place, name, typ
        d.start, d.end = start, end
        d.lines = lines[start - 1:end]
        d.hidden = hidden
        d.norm = normtext
        d.nlines = [ln.strip() for ln in normtext.splitlines() if ln.strip()]
        d.tokens = TOKEN_RE.findall(normtext)
        d.tcount = Counter(d.tokens)
        d.params = params
        d.body_start = body_start or start
        defs.append(d)

    def visit(body, prefix, in_class):
        group = []

        def flush():
            if not group:
                return
            start, end = group[0].lineno, group[-1].end_lineno
            mod = ast.Module(body=list(group), type_ignores=[])
            normtext = _norm_node(mod, normaliser)
            qual = "%s<code L%d>" % (prefix, start)
            add(qual, "%s<code>" % prefix, "<code>", "code", start, end, set(), normtext, [])
            del group[:]

        for i, node in enumerate(body):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                flush()
                start = min([node.lineno] + [x.lineno for x in node.decorator_list])
                _, doc = _strip_docstring(node.body)
                hidden = set(range(doc.lineno, doc.end_lineno + 1)) if doc else set()
                params = _func_params(node)
                add(prefix + node.name, prefix + node.name, node.name,
                    "method" if in_class else "function", start, node.end_lineno, hidden,
                    _norm_node(node, normaliser), params)
            elif isinstance(node, ast.ClassDef):
                flush()
                start = min([node.lineno] + [x.lineno for x in node.decorator_list])
                cbody, doc = _strip_docstring(node.body)
                first = cbody[0].lineno - 1 if cbody else node.end_lineno
                if doc:
                    first = min(first, doc.lineno - 1)
                header = ast.ClassDef(name=node.name, bases=node.bases, keywords=node.keywords,
                                      body=[ast.Pass()], decorator_list=node.decorator_list)
                if hasattr(node, "type_params"):
                    header.type_params = node.type_params
                add(prefix + node.name, prefix + node.name, node.name, "class", start,
                    max(start, first), set(), _norm_node(header, normaliser), [])
                visit(cbody, prefix + node.name + ".", True)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and all(
                    isinstance(t, ast.Name) or (isinstance(t, ast.Tuple) and all(
                        isinstance(e, ast.Name) for e in t.elts))
                    for t in (node.targets if isinstance(node, ast.Assign) else [node.target])):
                flush()
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = []
                for t in targets:
                    names += [t.id] if isinstance(t, ast.Name) else [e.id for e in t.elts]
                name = ",".join(names)
                add(prefix + name, prefix + name, name, "assign", node.lineno, node.end_lineno,
                    set(), _norm_node(node, normaliser), [])
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                flush()
            elif i == 0 and isinstance(node, ast.Expr) and isinstance(
                    getattr(node, "value", None), ast.Constant):
                pass    # docstring
            elif isinstance(node, ast.Pass) and in_class:
                pass
            else:
                group.append(node)
        flush()

    visit(tree.body, "", False)
    return defs


def sig_lines(d):
    """Significant normalised lines (for the line containment checks)."""
    out = []
    for ln in d.nlines:
        if ln.startswith(("def _(", "async def _(", "class _", "@")) or ln in TRIVIAL or len(ln) < 8:
            continue
        out.append(ln)
    return out


def thin(d):
    return d.type in ("function", "method") and len(
        [ln for ln in d.nlines if not ln.startswith(("def _(", "async def _(", "@"))]) <= THIN_LINES


# --------------------------------------------------------------------------
# matching


class Item:
    """One row of a commit's table."""
    __slots__ = ("kind", "b", "a", "score", "note", "sources", "diff")

    def __init__(self, kind, b=None, a=None, score=None, note="", sources=None):
        self.kind, self.b, self.a, self.score, self.note = kind, b, a, score, note
        self.diff = None    # (changed rows, rows equal after normalisation) for SHOWN kinds
        self.sources = sources or []


def param_map(b, a):
    """Map a's parameter names to b's (same names first, the rest by position)."""
    bs, as_ = list(b.params), list(a.params)
    common = set(bs) & set(as_)
    rb = [p for p in bs if p not in common]
    ra = [p for p in as_ if p not in common]
    return {pa: pb for pa, pb in zip(ra, rb) if pa != pb}


def similarity(b, a, cache):
    key = (id(b), id(a))
    if key in cache:
        return cache[key]
    m = param_map(b, a)
    at = [m.get(t, t) for t in a.tokens] if m else a.tokens
    if at == b.tokens:
        s = 1.0
    else:
        s = difflib.SequenceMatcher(None, b.tokens, at, autojunk=False).ratio()
    cache[key] = s
    return s


def upper_bound(b, a):
    n = len(b.tokens) + len(a.tokens)
    if not n:
        return 0.0
    return 2.0 * sum((b.tcount & a.tcount).values()) / n


COMPATIBLE = {
    "function": {"function", "method", "code"},
    "method": {"function", "method", "code"},
    "code": {"function", "method", "code"},
    "class": {"class"},
    "assign": {"assign"},
}


def match_commit(before, after, threshold):
    """before/after: lists of Defn. Returns a list of Items."""
    items = []
    bplace = {(d.path, d.place): d for d in before}
    aplace = {(d.path, d.place): d for d in after}
    # code blocks: identical ones in the same file and scope are "unchanged"
    bcode = defaultdict(list)
    for d in before:
        if d.type == "code":
            bcode[(d.path, d.place, d.norm)].append(d)

    bpool, apool = [], []
    used_b = set()
    for a in after:
        if a.type == "code":
            lst = bcode.get((a.path, a.place, a.norm))
            if lst:
                b = lst.pop(0)
                used_b.add(id(b))
                items.append(Item("unchanged", b, a, 1.0))
                continue
            apool.append(a)
            continue
        b = bplace.get((a.path, a.place))
        if b is not None and b.norm == a.norm:
            used_b.add(id(b))
            items.append(Item("unchanged", b, a, 1.0))
        else:
            apool.append(a)
    bpool = [b for b in before if id(b) not in used_b]

    cache = {}
    pairs = []
    by_name = defaultdict(list)
    for a in apool:
        by_name[a.name].append(a)
    anames = set(a.name for a in apool)
    for b in bpool:
        cands = {}
        same = aplace.get((b.path, b.place)) if b.type != "code" else None
        if same is not None and same in apool:
            cands[id(same)] = same
        if b.type == "code":
            for a in apool:
                if a.type == "code" and a.path == b.path and a.place == b.place:
                    cands[id(a)] = a
        for a in by_name.get(b.name, ()):
            if b.type != "code":
                cands[id(a)] = a
        if len(b.tokens) >= MIN_TOKENS:
            ubs = []
            for a in apool:
                if a.type in COMPATIBLE[b.type] and len(a.tokens) >= MIN_TOKENS and id(a) not in cands:
                    ub = upper_bound(b, a)
                    if ub >= threshold:
                        ubs.append((ub, id(a), a))
            ubs.sort(key=lambda x: -x[0])
            for _, _, a in ubs[:TOP_K]:
                cands[id(a)] = a
        for a in cands.values():
            s = similarity(b, a, cache)
            in_place = a.path == b.path and a.place == b.place
            same_name = a.name == b.name and b.type != "code"
            if in_place:
                # a thin wrapper that calls new code isn't the old body changed in place
                if s < 0.5 and thin(a) and b.type in ("function", "method") and any(
                        t in anames and t != a.name or t == a.name and len(by_name[t]) > 1
                        for t in set(a.tokens)):
                    continue
                prio = s + 0.05
            elif same_name:
                if s < NAME_THRESHOLD:
                    continue
                prio = s + 0.03
            else:
                if s < threshold or (len(b.tokens) < MIN_TOKENS and s < 1.0):
                    continue
                prio = s
            pairs.append((prio, b, a, s, in_place))
    pairs.sort(key=lambda p: -p[0])
    matched_b, matched_a = {}, {}
    for prio, b, a, s, in_place in pairs:
        if id(b) in matched_b or id(a) in matched_a:
            continue
        matched_b[id(b)] = a
        matched_a[id(a)] = b
        if in_place:
            kind = "unchanged" if s == 1.0 else "changed"
        else:
            kind = "moved" if s == 1.0 else "moved+changed"
        items.append(Item(kind, b, a, s))

    # Rewritten on the way: the old body is paired in place with a low score (or not at all),
    # and what is left in place calls a new definition that resembles the old body better.
    items_by_b = {id(it.b): it for it in items if it.b is not None}
    for b in bpool:
        if b.type not in ("function", "method"):
            continue
        it = items_by_b.get(id(b))
        a0 = aplace.get((b.path, b.place))
        if a0 is None or (it is not None and (it.kind != "changed" or it.score >= 0.5)):
            continue
        if it is None and id(a0) in matched_a:
            continue
        s0 = it.score if it is not None else 0.0
        toks = set(a0.tokens)
        best = None
        for x in apool:
            if x is a0 or id(x) in matched_a or x.name not in toks or \
                    x.type not in COMPATIBLE[b.type]:
                continue
            s = similarity(b, x, cache)
            if s >= NAME_THRESHOLD - 0.05 and s > s0 and (best is None or s > best[0]):
                best = (s, x)
        if best is None and it is None:
            # merged: several old bodies went into one new definition, which a0 calls
            for x in apool:
                if x is a0 or x.name not in toks or x.type not in COMPATIBLE[b.type] or \
                        id(x) not in matched_a:
                    continue
                f = token_containment(b.tokens, x.tokens)
                if f >= 0.5 and (best is None or f > best[0]):
                    best = (f, x)
            if best is not None:
                items.append(Item("moved+changed", b, best[1], similarity(b, best[1], cache),
                                  "merged with %s (%d%% of its tokens there)" % (
                                      matched_a[id(best[1])].qual, round(100 * best[0]))))
                matched_b[id(b)] = best[1]
            continue
        if best is None:
            continue
        s, x = best
        if it is not None:
            items.remove(it)
            del matched_a[id(a0)]
        matched_b[id(b)] = x
        matched_a[id(x)] = b
        items.append(Item("moved" if s == 1.0 else "moved+changed", b, x, s))

    # line pools for the containment checks
    removed_lines = {}
    for b in bpool:
        a = matched_b.get(id(b))
        c = Counter(sig_lines(b))
        if a is not None:
            c -= Counter(sig_lines(a))
        removed_lines[id(b)] = (b, c)
    added_lines = {}
    for a in apool:
        b = matched_a.get(id(a))
        c = Counter(sig_lines(a))
        if b is not None:
            c -= Counter(sig_lines(b))
        added_lines[id(a)] = (a, c)

    # destinations of moved code (for wrappers)
    moved_dest = {}
    for it in items:
        if it.kind in ("moved", "moved+changed"):
            moved_dest[(it.b.path, it.b.place)] = it.a

    unmatched_new = [a for a in apool if id(a) not in matched_a]
    dests = unmatched_new + [it.a for it in items if it.kind in ("moved", "moved+changed")]

    # who calls what (names), for the fuzzy extraction check
    callers = defaultdict(set)
    for a in apool:
        for t in set(a.tokens):
            callers[t].add(id(a))

    for a in apool:
        if id(a) in matched_a:
            continue
        b0 = bplace.get((a.path, a.place)) if a.type != "code" else None
        if b0 is not None and a.type in ("function", "method"):
            toks = set(a.tokens)
            dest = moved_dest.get((a.path, a.place))
            called = [x for x in dests if x.name in toks and x is not a and
                      (x.path, x.place) != (a.path, a.place)]
            if dest is not None and dest.name in toks:
                items.append(Item("wrapper", None, a, None, "calls %s" % dest.qual))
                continue
            if called and thin(a):
                items.append(Item("wrapper", None, a, None, "calls %s" % ", ".join(
                    sorted(set(x.qual for x in called)))))
                continue
        lines = sig_lines(a)
        src = contained(lines, [v for k, v in removed_lines.items()])
        if src and src[0] >= 0.5:
            items.append(Item("extracted", None, a, src[0], sources=src[1]))
            continue
        fz = fuzzy_source(a, bpool, removed_lines, callers.get(a.name, set()), matched_b, aplace)
        if fz:
            items.append(Item("extracted", None, a, fz[0], "~ from %s (%d%% of the tokens)" % (
                fz[1].qual, round(100 * fz[0])), sources=[]))
        else:
            items.append(Item("new", None, a, None, sources=src[1] if src else []))

    for b in bpool:
        if id(b) in matched_b:
            continue
        lines = sig_lines(b)
        dst = contained(lines, [v for k, v in added_lines.items()])
        if dst and dst[0] >= 0.5:
            items.append(Item("inlined", b, None, dst[0], sources=dst[1]))
            continue
        body = TOKEN_RE.findall("\n".join(lines))
        best = None
        if len(body) >= 6:
            for a, add in added_lines.values():
                if not add or a.type not in COMPATIBLE.get(b.type, ()):
                    continue
                f = token_containment(body, removed_tokens(a, add))
                if f >= 0.6 and (best is None or f > best[0]):
                    best = (f, a)
        if best:
            items.append(Item("inlined", b, None, best[0], "~ into %s (%d%% of the tokens)" % (
                best[1].qual, round(100 * best[0]))))
        else:
            items.append(Item("removed", b, None, None, sources=dst[1] if dst else []))
    return items


def token_containment(part, whole):
    """Fraction of part's tokens found, in order, in whole."""
    if not part:
        return 0.0
    if sum((Counter(part) & Counter(whole)).values()) < 0.4 * len(part):
        return 0.0
    sm = difflib.SequenceMatcher(None, part, whole, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(part)


def removed_tokens(b, counter):
    """Tokens of b's normalised lines that are in counter (its removed lines)."""
    c = Counter(counter)
    out = []
    for ln in b.nlines:
        if c.get(ln):
            c[ln] -= 1
            out += TOKEN_RE.findall(ln)
    return out


def fuzzy_source(a, bpool, removed_lines, caller_ids, matched_b, aplace):
    """(fraction, b) if most of a's body tokens are found, in order, in what one definition
    lost. The definitions that now call a (their new version or what is left in their place)
    need less (0.4) than others (0.6)."""
    body = TOKEN_RE.findall("\n".join(sig_lines(a)))
    if len(body) < 6:
        return None
    bc = Counter(body)
    best = None
    for b in bpool:
        if b.type not in COMPATIBLE.get(a.type, ()):
            continue
        rem = removed_lines[id(b)][1]
        if not rem:
            continue
        partner = matched_b.get(id(b))
        same = aplace.get((b.path, b.place))
        called = (partner is not None and id(partner) in caller_ids) or \
            (same is not None and id(same) in caller_ids)
        need = 0.4 if called else 0.6
        rt = removed_tokens(b, rem)
        if sum((bc & Counter(rt)).values()) < need * len(body):
            continue
        sm = difflib.SequenceMatcher(None, body, rt, autojunk=False)
        f = sum(m.size for m in sm.get_matching_blocks()) / len(body)
        if f >= need and (best is None or f > best[0]):
            best = (f, b)
    return best


def contained(lines, pools):
    """Fraction of lines found in the pools, and [(defn, count)] of the best pools."""
    if not lines:
        return None
    found = 0
    per = Counter()
    defs = {}
    for ln in lines:
        hit = False
        for d, c in pools:
            if c.get(ln):
                per[id(d)] += 1
                defs[id(d)] = d
                hit = True
        found += hit
    if not found:
        return None
    best = [(defs[k], n) for k, n in per.most_common(3) if n >= 2 or len(lines) <= 3]
    return found / len(lines), best


# --------------------------------------------------------------------------
# analysis of a range


class CommitReport:
    def __init__(self, sha, subject, items, nfiles, nother, unparsable, elapsed):
        self.sha, self.subject, self.items = sha, subject, items
        self.nfiles, self.nother, self.unparsable, self.elapsed = nfiles, nother, unparsable, elapsed


def analyse(git, parent, commit, normaliser, threshold, exclude):
    files, other = changed_files(git, parent, commit)
    before, after, unparsable = [], [], []
    n = 0
    for old, new in files:
        if any(fnmatch.fnmatch(p, g) for g in exclude for p in (old, new) if p):
            continue
        n += 1
        if old:
            text = git.show(parent, old)
            if text is not None:
                d = collect(old, text, normaliser)
                if d is None:
                    unparsable.append(old + " (before)")
                else:
                    before += d
        if new:
            text = git.show(commit, new)
            if text is not None:
                d = collect(new, text, normaliser)
                if d is None:
                    unparsable.append(new + " (after)")
                else:
                    after += d
    return match_commit(before, after, threshold), n, other, unparsable


# --------------------------------------------------------------------------
# side-by-side diff rows

class Row:
    __slots__ = ("op", "ln", "lt", "rn", "rt")

    def __init__(self, op, ln=None, lt=None, rn=None, rt=None):
        self.op, self.ln, self.lt, self.rn, self.rt = op, ln, lt, rn, rt


def _display_lines(d):
    out = []
    for i, text in enumerate(d.lines):
        n = d.start + i
        if n in d.hidden or not text.strip():
            continue
        out.append((n, text.rstrip()))
    if out:
        ind = min(len(t) - len(t.lstrip()) for _, t in out if t.strip())
        out = [(n, t[ind:] if len(t) - len(t.lstrip()) >= ind else t.lstrip()) for n, t in out]
    return out


def _logical_groups(d):
    """The definition's logical lines: [(key source, [(lineno, text), ...])], text dedented.

    The key source is the line's tokens without comments; comment-only lines are kept as
    their own groups (key: the comment). Docstring and blank lines are left out."""
    raw = [ln.rstrip() for ln in d.lines]
    base = len(raw[0]) - len(raw[0].lstrip()) if raw else 0
    ded = [ln[min(base, len(ln) - len(ln.lstrip())):] for ln in raw]
    groups = []
    try:
        toks = tokenize.generate_tokens(io.StringIO("\n".join(ded) + "\n").readline)
        cur, start = [], None
        for tok in toks:
            if tok.type in (tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
                continue
            if tok.type == tokenize.COMMENT:
                if start is None:
                    groups.append((tok.string, tok.start[0], tok.start[0]))
                continue
            if tok.type == tokenize.NL:
                continue
            if tok.type == tokenize.NEWLINE:
                if start is not None:
                    groups.append((" ".join(cur), start, tok.start[0]))
                cur, start = [], None
                continue
            if start is None:
                start = tok.start[0]
            cur.append(tok.string)
        if start is not None:
            groups.append((" ".join(cur), start, len(ded)))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        groups = [(t.strip(), i + 1, i + 1) for i, t in enumerate(ded) if t.strip()]
    if ded:
        ind = min([len(t) - len(t.lstrip()) for t in ded if t.strip()] or [0])
        ded = [t[ind:] if len(t) - len(t.lstrip()) >= ind else t.lstrip() for t in ded]
    out = []
    for key, r1, r2 in groups:
        rows = [(d.start + r - 1, ded[r - 1]) for r in range(r1, r2 + 1)
                if d.start + r - 1 not in d.hidden and ded[r - 1].strip()]
        if rows:
            out.append((key, rows))
    return out


def _line_key_fn(strip, pmap, keep_names=False):
    pres = [re.compile(r"\b" + re.escape(s) + r"\.") for s in
            sorted(strip, key=lambda s: -s.count("."))]
    selfarg = re.compile(r"\((\s*)(self|cls)\s*(,\s*|\))")
    defname = re.compile(r"^(async\s+)?def\s+\w+")
    pm = [(re.compile(r"\b%s\b" % re.escape(k)), v) for k, v in pmap.items()]

    def key(s):
        s = s.strip()
        if s.startswith("#"):
            return s
        s = re.sub(r"\s+", " ", s)
        s = re.sub(r" ?([^\w\s]) ?", r"\1", s)
        if not keep_names:
            s = defname.sub("def _", s)
        s = selfarg.sub(lambda m: "(" if m.group(3).startswith(",") else "()", s, count=1)
        for p in pres:
            s = p.sub("", s)
        for p, v in pm:
            s = p.sub(v, s)
        s = s.replace('"', "'").replace(",)", ")").replace(",]", "]").replace(",}", "}")
        return s
    return key


def diff_rows(b, a, strip, context):
    """Rows for a side-by-side view of b (left) and a (right), aligned by logical lines."""
    left, right = _logical_groups(b), _logical_groups(a)
    key = _line_key_fn(strip, {})
    rkey = _line_key_fn(strip, param_map(b, a))
    lk = [key(k) for k, _ in left]
    rk = [rkey(k) for k, _ in right]
    sm = difflib.SequenceMatcher(None, lk, rk, autojunk=False)
    rows = []

    def pair(lg, rg, op):
        ll = lg[1] if lg else []
        rl = rg[1] if rg else []
        for k in range(max(len(ll), len(rl))):
            ln, lt = ll[k] if k < len(ll) else (None, None)
            rn, rt = rl[k] if k < len(rl) else (None, None)
            o = op
            if op == "=" and (lt or "").strip() != (rt or "").strip():
                o = "~"
            rows.append(Row(o, ln, lt, rn, rt))

    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2)):
                pair(left[i], right[j], "=")
        else:
            # pair similar lines in order, the rest are deletions/insertions
            j = j1
            for i in range(i1, i2):
                best, bj = 0.0, None
                for jj in range(j, j2):
                    r = difflib.SequenceMatcher(None, lk[i], rk[jj], autojunk=False).ratio()
                    if r > best:
                        best, bj = r, jj
                if bj is not None and best >= 0.5:
                    for jj in range(j, bj):
                        pair(None, right[jj], "+")
                    pair(left[i], right[bj], "!")
                    j = bj + 1
                else:
                    pair(left[i], None, "-")
            for jj in range(j, j2):
                pair(None, right[jj], "+")
    if context is None:
        return rows
    # collapse long runs of unchanged rows
    keep = [r.op not in ("=", "~") for r in rows]
    show = [False] * len(rows)
    for i, k in enumerate(keep):
        if k:
            for j in range(max(0, i - context), min(len(rows), i + context + 1)):
                show[j] = True
    out, skipped = [], 0
    for r, s in zip(rows, show):
        if s:
            if skipped:
                out.append(Row("...", lt="%d unchanged lines" % skipped))
                skipped = 0
            out.append(r)
        else:
            skipped += 1
    if skipped:
        out.append(Row("...", lt="%d unchanged lines" % skipped))
    return out


def window_rows(rows, start, end, ctx=3):
    """The rows around the left side's lines start..end."""
    hit = [i for i, r in enumerate(rows) if r.ln is not None and start <= r.ln <= end]
    if not hit:
        return rows
    lo, hi = max(0, hit[0] - ctx), min(len(rows), hit[-1] + ctx + 1)
    out = []
    if lo:
        out.append(Row("...", lt="%d lines" % lo))
    out += rows[lo:hi]
    if hi < len(rows):
        out.append(Row("...", lt="%d lines" % (len(rows) - hi)))
    return out


def unified(b, a, strip, context):
    left, right = _display_lines(b), _display_lines(a)
    return "".join(difflib.unified_diff(
        [t + "\n" for _, t in left], [t + "\n" for _, t in right],
        "a/%s:%d %s" % (b.path, b.start, b.qual), "b/%s:%d %s" % (a.path, a.start, a.qual),
        n=context if context is not None else 10000))


# --------------------------------------------------------------------------
# output helpers

def loc(d, short=False):
    if d is None:
        return ""
    p = os.path.basename(d.path) if short else d.path
    return "%s:%d %s" % (p, d.start, d.qual)


def nlines(d):
    return d.nsrc if d is not None else 0


def sort_items(items):
    order = {k: i for i, k in enumerate(KINDS)}
    return sorted(items, key=lambda it: (order[it.kind], (it.b or it.a).path,
                                         (it.b or it.a).start))


def sources_text(it):
    if not it.sources:
        return ""
    word = "from" if it.a is not None and it.b is None and it.kind in ("extracted", "new") else "into"
    return "%s %s" % (word, ", ".join("%s (%d line%s)" % (d.qual, n, "s" if n > 1 else "")
                                      for d, n in it.sources))


def summarise(reports):
    counts = Counter()
    lines = Counter()
    for r in reports:
        for it in r.items:
            counts[it.kind] += 1
            lines[it.kind] += nlines(it.b) if it.b is not None else nlines(it.a)
            if it.diff:
                lines[it.kind + ":diff"] += it.diff[0]
                lines[it.kind + ":norm"] += it.diff[1]
    return counts, lines


def diff_stats(reports, strip):
    for r in reports:
        for it in r.items:
            if it.kind in SHOWN:
                rows = diff_rows(it.b, it.a, strip, None)
                it.diff = (sum(1 for x in rows if x.op in "!-+"), sum(1 for x in rows if x.op == "~"))


def lines_text(lines):
    return ("lines moved unchanged: %d; moved and changed: %d (%d rows differ, %d equal after "
            "normalisation); changed in place: %d (%d rows differ)"
            % (lines["moved"], lines["moved+changed"], lines["moved+changed:diff"],
               lines["moved+changed:norm"], lines["changed"], lines["changed:diff"]))


SHOWN = ("moved+changed", "changed")

# --------------------------------------------------------------------------
# text output


class Style:
    def __init__(self, on):
        self.on = on

    def __call__(self, code, s):
        return "\033[%sm%s\033[0m" % (code, s) if self.on and s else s


def fit(s, w):
    s = s.expandtabs(4)
    if len(s) <= w:
        return s + " " * (w - len(s))
    return s[:max(0, w - 1)] + "…"


def intraline(a, b, st, code):
    """a with the parts that differ from b highlighted."""
    if not st.on:
        return a
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        seg = a[i1:i2]
        out.append(seg if op == "equal" else "\033[%sm%s\033[22;27m" % (code, seg))
    return "".join(out)


def text_pair(it, args, st, width, out, rows=None):
    b, a = it.b, it.a
    out.write(st("1", "%s %.2f  " % (it.kind, it.score)) + st("31", "--- %s" % loc(b)) + "\n")
    out.write(" " * (len(it.kind) + 7) + st("32", "+++ %s" % loc(a)) + "\n")
    if args.delta_cmd and rows is None:
        txt = unified(b, a, args.strip, args.context)
        r = subprocess.run(args.delta_cmd + ["--width", str(width)], input=txt,
                           stdout=subprocess.PIPE, universal_newlines=True)
        out.write(r.stdout + "\n")
        return
    if rows is None:
        rows = diff_rows(b, a, args.strip, args.context)
    nw = max([len(str(r.ln or "")) for r in rows] + [len(str(r.rn or "")) for r in rows] + [3])
    col = max(20, (width - 2 * nw - 5) // 2)
    colors = {"-": "31", "+": "32", "!": "33", "~": "36"}
    for r in rows:
        if r.op == "...":
            out.write(st("2", fit("  ⋯ %s" % r.lt, width)) + "\n")
            continue
        lt = fit(r.lt or "", col)
        rt = fit(r.rt or "", col)
        c = colors.get(r.op)
        if r.op == "!":
            lt = intraline(lt, rt, st, "1;7")
            rt = intraline(rt, lt.replace("\033[1;7m", "").replace("\033[22;27m", ""), st, "1;7")
        ln = str(r.ln) if r.ln else ""
        rn = str(r.rn) if r.rn else ""
        mark = {"=": " ", "~": "~", "!": "|", "-": "<", "+": ">"}[r.op]
        left = st("2", ln.rjust(nw)) + " " + (st(c, lt) if c and r.op != "~" else lt)
        right = st("2", rn.rjust(nw)) + " " + (st(c, rt) if c and r.op != "~" else rt)
        out.write(left + " " + st(c or "2", mark) + " " + right + "\n")
    out.write("\n")


def text_table(items, st, width, out):
    rows = []
    for it in items:
        score = "%.2f" % it.score if it.score is not None else ""
        ln = "%s→%s" % (nlines(it.b) or "", nlines(it.a) or "") if it.b and it.a else \
            str(nlines(it.b) or nlines(it.a))
        note = it.note or sources_text(it)
        rows.append((it.kind, loc(it.b, True), loc(it.a, True), score, ln, note))
    if not rows:
        return
    w0 = max(len(r[0]) for r in rows)
    w1 = min(max(len(r[1]) for r in rows), max(20, (width - w0 - 20) // 2))
    w2 = min(max(len(r[2]) for r in rows), max(20, (width - w0 - 20) // 2))
    colors = {"removed": "1;31", "inlined": "31", "new": "1;32", "extracted": "32",
              "moved+changed": "33", "changed": "33", "wrapper": "2", "moved": "36",
              "unchanged": "2"}
    for r in rows:
        line = "%s  %s  %s  %4s %7s" % (r[0].ljust(w0), fit(r[1], w1), fit(r[2], w2), r[3], r[4])
        note = r[5]
        if note and len(line) + 2 + len(note) <= width:
            line, note = line + "  " + note, ""
        out.write(st(colors.get(r[0], ""), line) + "\n")
        if note:
            out.write(st("2", fit(" " * (w0 + 2) + "↳ " + note, width).rstrip()) + "\n")


def text_summary(reports, spec, elapsed, st, width, out):
    counts, lines = summarise(reports)
    out.write(st("1", "Summary: %s, %d commit(s)" % (spec, len(reports))) + "\n\n")
    for k in KINDS:
        if counts[k]:
            out.write("  %-14s %5d defs %7d lines   %s\n" % (k, counts[k], lines[k], KIND_HELP[k]))
    out.write("\n  %s\n" % lines_text(lines))
    for kind, title in (("removed", "Removed without a destination"),
                        ("new", "New without a source")):
        lst = [(r, it) for r in reports for it in r.items if it.kind == kind]
        if not lst:
            continue
        out.write("\n" + st("1", "%s (%d):" % (title, len(lst))) + "\n")
        for r, it in lst:
            d = it.b or it.a
            extra = sources_text(it)
            out.write("  %s %-60s %4d lines%s\n" % (r.sha[:8], loc(d), nlines(d),
                                                   ("  (partly %s)" % extra) if extra else ""))
    out.write("\n  %.2f s\n\n" % elapsed)


def render_text(reports, spec, elapsed, args, out):
    st = Style(args.color_on)
    width = args.width
    text_summary(reports, spec, elapsed, st, width, out)
    for r in reports:
        out.write(st("1;4", "%s %s" % (r.sha[:8], r.subject)) + "\n")
        info = "%d Python file(s)" % r.nfiles
        if r.nother:
            info += ", %d other" % r.nother
        c = Counter(it.kind for it in r.items)
        info += "; " + ", ".join("%s %d" % (k, c[k]) for k in KINDS if c[k])
        out.write(st("2", info) + "\n")
        for u in r.unparsable:
            out.write(st("31", "  not parsed: %s" % u) + "\n")
        items = [it for it in sort_items(r.items) if args.all or it.kind != "unchanged"]
        text_table(items, st, width, out)
        out.write("\n")
        if not args.no_diffs:
            for it in items:
                if it.kind in SHOWN:
                    text_pair(it, args, st, width, out)
                elif args.bodies and it.kind in ONE_SIDED and not (
                        it.kind == "wrapper" and thin(it.a)):
                    d = it.b or it.a
                    out.write(st("1", it.kind) + " " + st("31" if it.b else "32", loc(d)) + "\n")
                    for _, rows in _logical_groups(d):
                        for n, t in rows:
                            out.write(st("2", "%5d " % n) + fit(t, width - 6).rstrip() + "\n")
                    out.write("\n")


# --------------------------------------------------------------------------
# HTML output

CSS = """
:root{--bg:#fff;--fg:#1f2328;--dim:#6e7781;--line:#d0d7de;--del:#ffebe9;--ins:#dafbe1;
--chg:#fff8c5;--norm:#ddf4ff;--mark:#ff818266;--markins:#4ac26b66;--head:#f6f8fa;--link:#0969da}
@media (prefers-color-scheme: dark){:root{--bg:#0d1117;--fg:#e6edf3;--dim:#8b949e;--line:#30363d;
--del:#3d1d20;--ins:#16301f;--chg:#3a3015;--norm:#12263b;--mark:#f8514966;--markins:#2ea04366;
--head:#161b22;--link:#4493f8}}
body{background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,sans-serif;margin:0 auto;
max-width:1600px;padding:0 16px 48px}
a{color:var(--link)} h1{font-size:1.4em} h2{font-size:1.15em;margin-top:2em;border-bottom:1px solid var(--line)}
code,.m,td.c,pre{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px}
table{border-collapse:collapse} .t td,.t th{border-bottom:1px solid var(--line);padding:2px 8px;
text-align:left;vertical-align:top} .t th{background:var(--head)}
.k{white-space:nowrap;font-weight:600} .k-removed,.k-inlined{color:#cf222e} .k-new,.k-extracted{color:#1a7f37}
.k-moved\\+changed,.k-changed{color:#9a6700} .k-moved{color:var(--link)} .k-wrapper,.k-unchanged{color:var(--dim)}
.dim{color:var(--dim)} details{margin:8px 0;border:1px solid var(--line);border-radius:6px}
summary{cursor:pointer;padding:4px 8px;background:var(--head)} .wrap{overflow-x:auto}
.d{width:100%;table-layout:fixed} .d td{padding:0 6px;white-space:pre-wrap;word-break:break-all;vertical-align:top}
.d td.n{width:3.5em;text-align:right;color:var(--dim);user-select:none}
.d td.c{width:calc(50% - 3.5em)} tr.o-del td.l{background:var(--del)} tr.o-ins td.r{background:var(--ins)}
tr.o-chg td.c{background:var(--chg)} tr.o-norm td.c{background:var(--norm)}
tr.o-skip td{color:var(--dim);text-align:center;background:var(--head)}
del{background:var(--mark);text-decoration:none} ins{background:var(--markins);text-decoration:none}
.nav{columns:2 420px} .nav li{break-inside:avoid}
.legend span{margin-right:1.2em}
@media (max-width:700px){.d td.n{width:2.5em}.nav{columns:1}}
"""


def _hl(a, b, tag):
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        seg = html.escape(a[i1:i2])
        out.append(seg if op == "equal" else "<%s>%s</%s>" % (tag, seg, tag))
    return "".join(out)


def html_pair(it, args, out, rows=None):
    b, a = it.b, it.a
    if rows is None:
        rows = diff_rows(b, a, args.strip, args.context)
    nchg = sum(1 for r in rows if r.op in "!-+")
    e = html.escape
    out.write('<details><summary><span class="k k-%s">%s</span> %.2f &nbsp; <code>%s</code> → '
              '<code>%s</code> <span class="dim">(%d changed rows)</span></summary>\n'
              % (it.kind, it.kind, it.score, e(loc(b)), e(loc(a)), nchg))
    out.write('<div class="wrap"><table class="d">\n')
    cls = {"=": "", "~": "o-norm", "!": "o-chg", "-": "o-del", "+": "o-ins"}
    for r in rows:
        if r.op == "...":
            out.write('<tr class="o-skip"><td colspan="4">⋯ %s</td></tr>\n' % e(r.lt))
            continue
        lt, rt = r.lt or "", r.rt or ""
        if r.op == "!":
            lh, rh = _hl(lt, rt, "del"), _hl(rt, lt, "ins")
        else:
            lh, rh = e(lt), e(rt)
        out.write('<tr class="%s"><td class="n">%s</td><td class="c l">%s</td>'
                  '<td class="n">%s</td><td class="c r">%s</td></tr>\n'
                  % (cls[r.op], r.ln or "", lh, r.rn or "", rh))
    out.write("</table></div></details>\n")


def render_html(reports, spec, elapsed, args, out):
    e = html.escape
    counts, lines = summarise(reports)
    out.write('<!doctype html><html lang="en"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width,initial-scale=1">'
              '<title>Refactoring report</title><style>%s</style></head><body>\n' % CSS)
    out.write("<h1>Refactoring report</h1>\n<p><code>%s</code> in <code>%s</code>, %d commit(s), "
              "%.2f s.</p>\n" % (e(spec), e(args.repo_name), len(reports), elapsed))
    out.write('<h2 id="summary">Summary</h2>\n<table class="t"><tr><th>kind</th><th>defs</th>'
              '<th>lines</th><th>meaning</th></tr>\n')
    for k in KINDS:
        if counts[k]:
            out.write('<tr><td class="k k-%s">%s</td><td>%d</td><td>%d</td><td>%s</td></tr>\n'
                      % (k, k, counts[k], lines[k], e(KIND_HELP[k])))
    out.write("</table>\n<p>%s.</p>\n" % e(lines_text(lines).capitalize()))
    for kind, title in (("removed", "Removed without a destination"),
                        ("new", "New without a source")):
        lst = [(r, it) for r in reports for it in r.items if it.kind == kind]
        if not lst:
            continue
        out.write("<h3>%s (%d)</h3>\n<table class=\"t\">\n" % (title, len(lst)))
        for r, it in lst:
            d = it.b or it.a
            out.write('<tr><td><a href="#c%s">%s</a></td><td class="m">%s</td><td>%d lines</td>'
                      '<td class="dim">%s</td></tr>\n'
                      % (r.sha[:8], r.sha[:8], e(loc(d)), nlines(d), e(sources_text(it))))
        out.write("</table>\n")
    out.write('<h2>Commits</h2>\n<ol class="nav">\n')
    for r in reports:
        c = Counter(it.kind for it in r.items)
        out.write('<li><a href="#c%s"><code>%s</code> %s</a> <span class="dim">%s</span></li>\n'
                  % (r.sha[:8], r.sha[:8], e(r.subject),
                     e(", ".join("%s %d" % (k, c[k]) for k in KINDS if c[k] and k != "unchanged"))))
    out.write("</ol>\n")
    out.write('<p class="legend dim">Diff rows: <span style="background:var(--norm)">equal after '
              'normalisation</span><span style="background:var(--chg)">changed</span>'
              '<span style="background:var(--del)">removed</span><span style="background:var(--ins)">'
              'added</span>; docstrings and blank lines are left out.</p>\n')
    for r in reports:
        out.write('<h2 id="c%s"><code>%s</code> %s</h2>\n' % (r.sha[:8], r.sha[:8], e(r.subject)))
        info = "%d Python file(s)" % r.nfiles + (", %d other" % r.nother if r.nother else "")
        out.write('<p class="dim">%s</p>\n' % e(info))
        for u in r.unparsable:
            out.write('<p class="k-removed">not parsed: %s</p>\n' % e(u))
        items = [it for it in sort_items(r.items) if args.all or it.kind != "unchanged"]
        if items:
            out.write('<div class="wrap"><table class="t"><tr><th>kind</th><th>from</th><th>to</th>'
                      '<th>score</th><th>lines</th><th>note</th></tr>\n')
            for it in items:
                ln = "%s→%s" % (nlines(it.b), nlines(it.a)) if it.b and it.a else \
                    str(nlines(it.b) or nlines(it.a))
                out.write('<tr><td class="k k-%s">%s</td><td class="m">%s</td><td class="m">%s</td>'
                          '<td>%s</td><td>%s</td><td class="dim">%s</td></tr>\n'
                          % (it.kind, it.kind, e(loc(it.b)), e(loc(it.a)),
                             "%.2f" % it.score if it.score is not None else "", ln,
                             e(it.note or sources_text(it))))
            out.write("</table></div>\n")
        if not args.no_diffs:
            for it in items:
                if it.kind in SHOWN:
                    html_pair(it, args, out)
                elif it.kind in ONE_SIDED and not (it.kind == "wrapper" and thin(it.a)):
                    html_body(it, out)
    out.write("</body></html>\n")


ONE_SIDED = ("removed", "inlined", "new", "extracted", "wrapper")


def html_body(it, out):
    """The code of a definition without a counterpart (collapsed)."""
    e = html.escape
    d = it.b or it.a
    note = it.note or sources_text(it)
    out.write('<details><summary><span class="k k-%s">%s</span> <code>%s</code> '
              '<span class="dim">%d lines%s</span></summary>\n<div class="wrap"><table class="d">\n'
              % (it.kind, it.kind, e(loc(d)), nlines(d), (" &middot; " + e(note)) if note else ""))
    cls = "o-del" if it.b is not None else "o-ins"
    for _, rows in _logical_groups(d):
        for n, t in rows:
            if it.b is not None:
                out.write('<tr class="%s"><td class="n">%d</td><td class="c l">%s</td>'
                          '<td class="n"></td><td class="c r"></td></tr>\n' % (cls, n, e(t)))
            else:
                out.write('<tr class="%s"><td class="n"></td><td class="c l"></td>'
                          '<td class="n">%d</td><td class="c r">%s</td></tr>\n' % (cls, n, e(t)))
    out.write("</table></div></details>\n")


# --------------------------------------------------------------------------
# --lost-upstream: upstream changes lost in moved code after a rebase
#
# For each line that an upstream commit in OLD..NEW added or changed and that still is in NEW
# (git blame -w in NEW over OLD..NEW): is it still in BRANCH at the same place (not deleted
# by the diff NEW..BRANCH)? If not, does it reappear among the lines BRANCH added (normalised:
# whitespace, quotes, self./prefixes), exactly or similar? Similar lines that resemble the
# line's pre-upstream version at least as much count as "reverted".

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
LOST_STATES = ["lost", "partly lost", "reverted", "re-added", "changed", "arrived", "kept", "format"]
LOST_HELP = {
    "lost": "lines deleted by the branch and found nowhere in what it added",
    "partly lost": "a hunk with lost lines, most of its other lines found",
    "reverted": "the branch has the line's version from before the upstream change",
    "re-added": "upstream deleted the lines, the branch adds them again",
    "changed": "found elsewhere, but changed",
    "arrived": "deleted at its place, found elsewhere unchanged (normalised)",
    "kept": "still at its place",
    "format": "upstream changed only formatting, whitespace or comments",
}
CHANGED_RATIO = 0.75
FLAGGED = ("lost", "partly lost", "reverted", "re-added", "changed")


def strip_comment(s):
    """s without a trailing # comment (quotes respected, roughly)."""
    if "#" not in s:
        return s
    q = None
    i = 0
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\":
                i += 1
            elif s.startswith(q, i):
                i += len(q) - 1
                q = None
        elif c in "\"'":
            q = s[i:i + 3] if s[i:i + 3] in ('"""', "'''") else c
            i += len(q) - 1
        elif c == "#":
            return s[:i]
        i += 1
    return s


def code_tokens(lines):
    out = []
    for ln in lines:
        out += [t.replace('"', "'") for t in TOKEN_RE.findall(strip_comment(ln))]
    return out


def parse_diff(text):
    """{new or old path: {"old": old path, "new": new path, "deleted": {old line: text},
    "added": [(new line, text)], "hunks": [(old texts, new start, new texts)]}}"""
    files = {}
    cur = None
    oln = nln = 0
    hunk = None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            cur = {"old": None, "new": None, "deleted": {}, "added": [], "hunks": []}
            hunk = None
            continue
        if cur is None:
            continue
        if line.startswith("--- ") and hunk is None:
            p = line[4:]
            cur["old"] = None if p == "/dev/null" else p[2:]
            continue
        if line.startswith("+++ ") and hunk is None:
            p = line[4:]
            cur["new"] = None if p == "/dev/null" else p[2:]
            files[cur["new"] or cur["old"]] = cur
            continue
        m = HUNK_RE.match(line)
        if m:
            oln = int(m.group(1))
            nln = int(m.group(3))
            if m.group(2) == "0":
                oln += 1
            hunk = ([], nln, [])
            cur["hunks"].append(hunk)
            continue
        if hunk is None:
            continue
        if line.startswith("-"):
            cur["deleted"][oln] = line[1:]
            hunk[0].append(line[1:])
            oln += 1
        elif line.startswith("+"):
            cur["added"].append((nln, line[1:]))
            hunk[2].append(line[1:])
            nln += 1
        elif line.startswith(" "):
            oln += 1
            nln += 1
    return files


def blame_porcelain(git, args):
    """[(sha, orig line, final line, orig path, text, boundary)]"""
    out = git.run(*(["blame", "--porcelain"] + args), check=False)
    if out is None:
        return []
    res = []
    info = {}
    cur = None
    for line in out.splitlines():
        if line.startswith("\t"):
            sha, orig, final = cur
            d = info[sha]
            res.append((sha, orig, final, d.get("filename"), line[1:], d.get("boundary", False)))
            continue
        parts = line.split(" ")
        if len(parts) >= 3 and len(parts[0]) == 40 and parts[1].isdigit():
            cur = (parts[0], int(parts[1]), int(parts[2]))
            info.setdefault(parts[0], {})
        elif cur is not None:
            if parts[0] == "filename":
                info[cur[0]]["filename"] = line[9:]
            elif parts[0] == "boundary":
                info[cur[0]]["boundary"] = True
    return res


class LineIndex:
    """Lines a branch added, by normalised key, plus a token index for similar lines."""

    def __init__(self, key):
        self.key = key
        self.exact = defaultdict(list)
        self.lines = []
        self.by_token = defaultdict(list)

    def add(self, path, n, text):
        k = self.key(strip_comment(text))
        if not k:
            return
        i = len(self.lines)
        self.lines.append((path, n, text, k))
        self.exact[k].append(i)
        for t in set(TOKEN_RE.findall(k)):
            if len(t) > 2 or t.isdigit():
                self.by_token[t].append(i)

    def similar(self, k, scope=None, limit=3000):
        """[(score, index)] best first, score >= 0.6: the character ratio, or 0.95 x the
        fraction of k's tokens found in order in the line (a line that got longer)."""
        kt = TOKEN_RE.findall(k)
        toks = [t for t in set(kt) if t in self.by_token]
        if not toks:
            return []
        toks.sort(key=lambda t: len(self.by_token[t]))
        cand = set()
        for t in toks[:3]:
            cand.update(self.by_token[t][:limit])
        out = []
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq2(k)
        kc = Counter(kt)
        if scope is not None:
            cand = [i for i in cand if self.lines[i][0] in scope]
        for i in cand:
            lk = self.lines[i][3]
            sm.set_seq1(lk)
            r = sm.ratio() if sm.real_quick_ratio() >= 0.6 and sm.quick_ratio() >= 0.6 else 0.0
            lt = TOKEN_RE.findall(lk)
            if len(lt) <= 3 * len(kt) and sum((kc & Counter(lt)).values()) >= 0.8 * len(kt):
                r = max(r, 0.95 * token_containment(kt, lt))
            if r >= 0.6:
                out.append((r, i))
        out.sort(key=lambda x: -x[0])
        return out


class ULine:
    __slots__ = ("n", "text", "key", "state", "dest", "dest_text", "ratio", "orig", "sub", "note")

    def __init__(self, n, text, key):
        self.n, self.text, self.key = n, text, key
        self.state, self.dest, self.dest_text, self.ratio, self.orig = None, None, None, None, None
        self.sub = True
        self.note = ""


class UHunk:
    def __init__(self, sha, path, lines):
        self.sha, self.path, self.lines = sha, path, lines
        self.state = None
        self.remover = None
        self.hint = None     # (new base defn, branch defn, score)
        self.also = []       # other upstream commits that wrote these lines
        self.deleted = False  # lines upstream deleted (n: the hunk's line in that commit)

    @property
    def start(self):
        return self.lines[0].n

    @property
    def end(self):
        return self.lines[-1].n

    def where(self):
        if self.deleted:
            return "%s (deleted at line %d)" % (self.path, self.start)
        return "%s:%d-%d" % (self.path, self.start, self.end)

    def counts(self):
        c = Counter(ln.state for ln in self.lines if ln.sub)
        return "%d lines: %s" % (sum(c.values()), ", ".join(
            "%d %s" % (c[s], s) for s in LOST_STATES if c[s]))

    def count(self, state):
        return sum(1 for ln in self.lines if ln.sub and ln.state == state)


def lost_upstream(git, old, new, branch, args):
    """Returns (list of (sha, subject, [UHunk]), info dict)."""
    key = _line_key_fn(args.strip, {}, keep_names=True)
    t0 = time.time()
    names = {}
    for line in git.run("rev-list", "--format=%H %s", "%s..%s" % (old, new)).splitlines():
        if not line.startswith("commit "):
            sha, _, subj = line.partition(" ")
            names[sha] = subj
    order = git.run("rev-list", "--reverse", "%s..%s" % (old, new)).split()
    files = [f for f in git.run("diff", "--name-only", old, new, "--", "*.py").split()
             if not any(fnmatch.fnmatch(f, g) for g in args.exclude)]

    # the branch's changes on top of the new base
    bdiff = parse_diff(git.run("-c", "core.quotepath=off", "diff", "--no-ext-diff", "--no-color",
                               "-U0", "-M", new, branch, "--", "*.py"))
    by_old = {}
    index = LineIndex(key)
    for d in bdiff.values():
        if d["old"]:
            by_old[d["old"]] = d
        for n, text in d["added"]:
            index.add(d["new"], n, text)
    chain = git.run("rev-list", "--first-parent", "--reverse", "%s..%s" % (new, branch)).split()
    bsubject = {}

    # upstream lines still in the new base, by upstream commit
    udiffs = {}

    def udiff(sha):
        if sha not in udiffs:
            udiffs[sha] = parse_diff(git.run(
                "-c", "core.quotepath=off", "diff", "--no-ext-diff", "--no-color", "-U0", "-M",
                sha + "^", sha, "--", "*.py", check=False) or "")
        return udiffs[sha]

    hunks = defaultdict(list)
    for f in files:
        rows = blame_porcelain(git, ["-w", "%s..%s" % (old, new), "--", f])
        # the upstream commit's hunks: which of its lines only changed formatting
        run = []
        for sha, orig, final, opath, text, boundary in rows + [(None, 0, 0, None, "", True)]:
            if run and (boundary or sha != run[-1][0] or final != run[-1][2] + 1):
                if not all(not r[4].strip() for r in run):
                    hunks[run[0][0]].append(_make_hunk(run, f, udiff(run[0][0]), key))
                run = []
            if not boundary:
                run.append((sha, orig, final, opath, text))

    # kept or deleted by the branch
    for hl in hunks.values():
        for h in hl:
            d = by_old.get(h.path)
            for ln in h.lines:
                if ln.sub and (d is None or ln.n not in d["deleted"]):
                    ln.state = "kept"

    # who deleted them (reverse blame on the branch: the line's last commit, then its child)
    pos = {c: i for i, c in enumerate(chain)}
    remover_of = {}
    want = defaultdict(list)
    for hl in hunks.values():
        for h in hl:
            if any(ln.sub and ln.state is None for ln in h.lines):
                want[h.path].append(h)
    newsha = git.run("rev-parse", new).strip()
    if not args.no_blame:
        for path, hl in want.items():
            ranges = []
            for h in hl:
                ranges += ["-L", "%d,%d" % (h.start, h.end)]
            rows = blame_porcelain(git, ["--reverse"] + ranges + ["%s..%s" % (new, branch),
                                                                   "--", path])
            for sha, orig, final, opath, text, b in rows:
                if sha == newsha:
                    rem = chain[0] if chain else None
                elif sha in pos and pos[sha] + 1 < len(chain):
                    rem = chain[pos[sha] + 1]
                else:
                    rem = None
                if rem:
                    remover_of[(path, final)] = rem
    touched = {}

    def files_of(sha):
        if sha not in touched:
            touched[sha] = set(git.run("diff-tree", "-r", "-M", "--no-commit-id", "--name-only",
                                       sha).split())
        return touched[sha]

    # where did the deleted lines go? First in the files the deleting commit changed; long,
    # distinctive lines also anywhere in what the branch added.
    for hl in hunks.values():
        for h in hl:
            gone = Counter()
            for ln in h.lines:
                if not ln.sub or ln.state is not None:
                    continue
                rem = remover_of.get((h.path, ln.n))
                if rem:
                    gone[rem] += 1
                where = files_of(rem) if rem else None
                long_line = len(ln.key) >= 30
                found = None
                for scope in ([where] if where else []) + ([None] if long_line or not where else []):
                    for i in index.exact.get(ln.key, ()):
                        if scope is None or index.lines[i][0] in scope:
                            found = (1.0, i)
                            break
                    if found:
                        break
                    if len(ln.key) >= 12:
                        need = CHANGED_RATIO if scope is not None else 0.85
                        for r, i in index.similar(ln.key, scope):
                            if r >= need:
                                found = (r, i)
                                break
                    if found:
                        break
                if found is None:
                    ln.state = "lost"
                    continue
                r, i = found
                p, n, text, k = index.lines[i]
                ln.dest, ln.dest_text, ln.ratio = (p, n), text, r
                if r == 1.0:
                    ln.state = "arrived"
                    continue
                ln.state = "changed"
                if ln.orig:
                    # did upstream's edit of the line (the tokens it added) arrive?
                    olds = [(difflib.SequenceMatcher(None, o, ln.key, autojunk=False).ratio(), o)
                            for o in ln.orig]
                    o = max(olds)[1]
                    delta = Counter(TOKEN_RE.findall(ln.key)) - Counter(TOKEN_RE.findall(o))
                    missing = delta - Counter(TOKEN_RE.findall(k))
                    r_old = difflib.SequenceMatcher(None, o, k, autojunk=False).ratio()
                    if delta and not missing:
                        ln.note = "upstream's edit is there"
                    elif delta:
                        ln.note = "upstream's edit missing: " + " ".join(sorted(missing))
                        if r_old >= r:
                            ln.state = "reverted"
            if gone:
                sha = gone.most_common(1)[0][0]
                if sha not in bsubject:
                    bsubject[sha] = git.run("log", "-1", "--format=%s", sha).strip()
                h.remover = (sha, bsubject[sha])
            states = set(ln.state for ln in h.lines if ln.sub)
            h.state = next((st_ for st_ in LOST_STATES if st_ in states), "format")
            if h.state == "lost" and h.count("arrived") + h.count("changed") > h.count("lost"):
                h.state = "partly lost"

    # lines upstream deleted that the branch adds again (e.g. in its copy of moved code)
    newkeys = {}

    def keys_at(rev, path):
        if (rev, path) not in newkeys:
            text = git.show(rev, path) if path else None
            newkeys[(rev, path)] = set(key(strip_comment(t)) for t in
                                       (text or "").splitlines())
        return newkeys[(rev, path)]

    merges = set(git.run("rev-list", "--merges", "%s..%s" % (old, new)).split())
    # which branch commits touched which files (a re-added line must be in a file that a
    # branch commit changed together with the upstream hunk's file)
    commits_of = defaultdict(set)
    cur_c = None
    for line in git.run("log", "--first-parent", "--name-only", "--format=@%H",
                        "%s..%s" % (new, branch)).splitlines():
        if line.startswith("@"):
            cur_c = line[1:]
        elif line.strip():
            commits_of[line.strip()].add(cur_c)
    for sha in order:
        if sha in merges:
            continue
        for path, d in udiff(sha).items():
            if d["new"] and any(fnmatch.fnmatch(d["new"], g) for g in args.exclude):
                continue
            for olds, nstart, news in d["hunks"]:
                if not olds or code_tokens(olds) == code_tokens(news):
                    continue
                newk = set(key(strip_comment(t)) for t in news)
                lines = []
                for o in olds:
                    k = key(strip_comment(o))
                    if len(k) < 25 or k in newk or k not in index.exact or \
                            k.startswith(("import ", "from ")):
                        continue
                    if k in keys_at(new, d["new"]):
                        continue
                    home = commits_of.get(d["new"] or d["old"], set())
                    hit = [index.lines[i] for i in index.exact[k]
                           if commits_of.get(index.lines[i][0], set()) & home and
                           k not in keys_at(new, index.lines[i][0])]
                    if not hit:
                        continue
                    ln = ULine(nstart, o, k)
                    ln.state = "re-added"
                    ln.dest, ln.dest_text, ln.ratio = hit[0][:2], hit[0][2], 1.0
                    lines.append(ln)
                if lines:
                    h = UHunk(sha, d["new"] or d["old"], lines)
                    h.state = "re-added"
                    h.deleted = True
                    hunks[sha].append(h)

    # the other upstream commits that wrote these lines (blame shows the last one only)
    for hl in hunks.values():
        for h in hl:
            if h.state in FLAGGED and not h.deleted:
                out_ = git.run("log", "-s", "--format=%H", "-L", "%d,%d:%s" % (h.start, h.end, h.path),
                               "%s..%s" % (old, new), check=False) or ""
                h.also = [(c, names.get(c, "")) for c in out_.split() if c != h.sha and c in names]

    # nearest definitions for the hunks that need porting
    if not args.no_diffs:
        normaliser = Normaliser(args.strip)
        ndefs, bdefs = {}, {}
        for hl in hunks.values():
            for h in hl:
                if h.state not in FLAGGED or h.deleted:
                    continue
                if h.path not in ndefs:
                    text = git.show(new, h.path)
                    ndefs[h.path] = collect(h.path, text, normaliser) or [] if text else []
                inner = [d for d in ndefs[h.path] if d.start <= h.start <= d.end and
                         d.type in ("function", "method", "assign")]
                if not inner:
                    continue
                nd = inner[-1]
                paths = {h.path}
                if h.remover:
                    paths |= set(f for f in files_of(h.remover[0]) if f.endswith(".py"))
                cands = []
                for f in sorted(paths):
                    if f not in bdefs:
                        text = git.show(branch, f)
                        bdefs[f] = (collect(f, text, normaliser) or []) if text else []
                    cands += bdefs[f]
                h.hint = nearest_def(nd, cands)
    info = {"files": len(files), "commits": len(order), "elapsed": time.time() - t0,
            "branch_commits": len(chain)}
    out = []
    for sha in order:
        if sha in hunks:
            out.append((sha, names.get(sha, ""), sorted(hunks[sha], key=lambda h: (h.path, h.start))))
    return out, info


_REVS = {}


def git_rev(git, rev, cache=None):
    if rev not in _REVS:
        _REVS[rev] = git.run("rev-parse", rev).strip()
    return _REVS[rev]


def _make_hunk(run, path, udiff, key):
    """A UHunk for a run of blamed lines; marks the lines that only changed formatting."""
    sha, _, _, opath, _ = run[0]
    d = udiff.get(opath) or udiff.get(path)
    by_new = {}
    if d:
        if "by_new" not in d:
            for olds, nstart, news in d["hunks"]:
                same = code_tokens(olds) == code_tokens(news)
                okeys = [key(strip_comment(o)) for o in olds if strip_comment(o).strip()]
                for i in range(len(news)):
                    by_new[nstart + i] = (same, okeys)
            d["by_new"] = by_new
        by_new = d["by_new"]
    lines = []
    for _, orig, final, _, text in run:
        code = strip_comment(text).strip()
        ln = ULine(final, text, key(strip_comment(text)))
        fmt, okeys = by_new.get(orig, (False, []))
        ln.orig = okeys
        if not code or fmt or ln.key in okeys or len(ln.key) < 6 or code in TRIVIAL:
            ln.sub = False
        lines.append(ln)
    return UHunk(sha, path, lines)


def nearest_def(nd, bdefs):
    """The branch definition that is most likely nd now: same place, same name, similar."""
    cache = {}
    best = None
    for d in bdefs:
        if d.path == nd.path and d.qual == nd.qual:
            best = (nd, d, similarity(nd, d, cache))
            if best[2] >= 0.5:
                return best
    for d in bdefs:
        if d.name == nd.name and d.type in COMPATIBLE.get(nd.type, ()):
            s = similarity(nd, d, cache)
            if best is None or s > best[2]:
                best = (nd, d, s)
    if best and best[2] >= 0.5:
        return best
    ubs = sorted(((upper_bound(nd, d), i) for i, d in enumerate(bdefs)
                  if d.type in COMPATIBLE.get(nd.type, ()) and len(d.tokens) >= MIN_TOKENS),
                 reverse=True)[:TOP_K]
    for _, i in ubs:
        s = similarity(nd, bdefs[i], cache)
        if s >= 0.5 and (best is None or s > best[2]):
            best = (nd, bdefs[i], s)
    return best


def lost_text(results, info, spec, args, out):
    st = Style(args.color_on)
    width = args.width
    allh = [h for _, _, hl in results for h in hl]
    hc = Counter(h.state for h in allh)
    lc = Counter(ln.state for h in allh for ln in h.lines if ln.sub)
    out.write(st("1", "Upstream changes in a rebased branch: %s" % spec) + "\n")
    out.write("  %d upstream commits, %d Python files, %d branch commits; %.2f s\n\n"
              % (info["commits"], info["files"], info["branch_commits"], info["elapsed"]))
    out.write("  %-11s %6s %6s\n" % ("", "hunks", "lines"))
    for s in LOST_STATES:
        out.write("  %-11s %6d %6s   %s\n" % (s, hc[s], lc[s] if s not in ("format", "partly lost") else "",
                                            LOST_HELP[s]))
    flagged = [(sha, subj, h) for sha, subj, hl in results for h in hl
               if h.state in FLAGGED]
    if flagged:
        out.write("\n" + st("1", "To check (%d hunks):" % len(flagged)) + "\n")
        for sha, subj, h in flagged:
            also = "".join(" +%s" % c[:8] for c, _ in h.also)
            out.write("  %-8s %s%s %s  %s\n" % (h.state, sha[:8], also, h.where(),
                                                     fit(subj, max(20, width - 70)).rstrip()))
    out.write("\n")
    colors = {"lost": "1;31", "partly lost": "31", "reverted": "31", "re-added": "31", "changed": "33", "arrived": "36", "kept": "2",
              "format": "2"}
    for sha, subj, hl in results:
        shown = [h for h in hl if args.all or h.state not in ("kept", "format")]
        c = Counter(h.state for h in hl)
        out.write(st("1;4", "%s %s" % (sha[:8], subj)) + "\n")
        out.write(st("2", "  " + ", ".join("%s %d" % (s, c[s]) for s in LOST_STATES if c[s]))
                  + "\n")
        for h in shown:
            n = sum(1 for ln in h.lines if ln.sub)
            head = "  %s %s" % (h.state, h.where())
            if h.state not in ("kept", "format"):
                head += "  (%s)" % h.counts()
            if h.remover:
                head += "  removed by %s %s" % (h.remover[0][:8], h.remover[1])
            out.write(st(colors[h.state], fit(head, width).rstrip()) + "\n")
            for c, subj_ in h.also:
                out.write(st("2", fit("    also upstream %s %s" % (c[:8], subj_), width).rstrip())
                          + "\n")
            if h.state in ("kept", "format"):
                continue
            nw = len(str(h.end))
            for ln in h.lines:
                mark = {"lost": "-", "reverted": "<", "re-added": "!", "changed": "~", "arrived": ">",
                        "kept": " "}.get(ln.state, " ")
                left = "    %s %s %s" % (mark, str(ln.n).rjust(nw), ln.text.strip())
                if not ln.sub:
                    out.write(st("2", fit(left, width).rstrip()) + "\n")
                    continue
                if ln.dest and ln.state != "kept":
                    col = max(30, width // 2)
                    right = "%s %s:%d %s" % ("→" if ln.state != "lost" else "≈?",
                                             ln.dest[0], ln.dest[1], ln.dest_text.strip())
                    if ln.state != "arrived":
                        right += "  (%.2f)" % ln.ratio
                    out.write(st(colors.get(ln.state, ""), fit(left, col)) + " " +
                              st("2", fit(right, width - col - 1).rstrip()) + "\n")
                    if ln.note:
                        out.write(st("2", fit(" " * (col + 1) + "↳ " + ln.note, width).rstrip())
                                  + "\n")
                else:
                    out.write(st(colors.get(ln.state, ""), fit(left, width).rstrip()) + "\n")
            if h.hint and not args.no_diffs:
                nd, bd, s = h.hint
                it = Item("changed" if (nd.path, nd.qual) == (bd.path, bd.qual) else "moved+changed",
                          nd, bd, s)
                out.write(st("2", "    its definition, new base vs branch, around the hunk:")
                          + "\n")
                text_pair(it, args, st, width, out,
                          window_rows(diff_rows(nd, bd, args.strip, None), h.start, h.end))
        out.write("\n")


def lost_html(results, info, spec, args, out):
    e = html.escape
    allh = [h for _, _, hl in results for h in hl]
    hc = Counter(h.state for h in allh)
    lc = Counter(ln.state for h in allh for ln in h.lines if ln.sub)
    out.write('<!doctype html><html lang="en"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width,initial-scale=1">'
              '<title>Lost upstream changes</title><style>%s'
              '.s-lost{color:#cf222e;font-weight:600}.s-reverted{color:#cf222e}'
              '.s-changed{color:#9a6700}.s-partly,.s-re-added{color:#cf222e}.s-arrived{color:var(--link)}.s-kept,.s-format{color:var(--dim)}'
              'pre.l{margin:4px 0;overflow-x:auto;padding:4px 8px;background:var(--head)}'
              '</style></head><body>\n' % CSS)
    out.write("<h1>Upstream changes in a rebased branch</h1>\n<p><code>%s</code> in <code>%s</code>: "
              "%d upstream commits, %d Python files, %d branch commits, %.2f s.</p>\n"
              % (e(spec), e(args.repo_name), info["commits"], info["files"],
                 info["branch_commits"], info["elapsed"]))
    out.write('<table class="t"><tr><th>state</th><th>hunks</th><th>lines</th><th>meaning</th></tr>\n')
    for s in LOST_STATES:
        out.write('<tr><td class="s-%s">%s</td><td>%d</td><td>%s</td><td>%s</td></tr>\n'
                  % (s, s, hc[s], lc[s] if s not in ("format", "partly lost") else "",
                     e(LOST_HELP[s])))
    out.write("</table>\n")
    flagged = [(sha, subj, h) for sha, subj, hl in results for h in hl
               if h.state in FLAGGED]
    if flagged:
        out.write("<h2>To check (%d hunks)</h2>\n<table class=\"t\">\n" % len(flagged))
        for sha, subj, h in flagged:
            out.write('<tr><td class="s-%s">%s</td><td><a href="#u%s">%s</a>%s</td>'
                      '<td class="m">%s</td><td>%s</td><td class="dim">%s</td></tr>\n'
                      % (h.state, h.state, sha[:8], sha[:8],
                         "".join(' +<a href="#u%s">%s</a>' % (c[:8], c[:8]) for c, _ in h.also),
                         e(h.where()), e(subj),
                         e("removed by %s %s" % (h.remover[0][:8], h.remover[1]))
                         if h.remover else ""))
        out.write("</table>\n")
    out.write("<h2>Upstream commits</h2>\n")
    for sha, subj, hl in results:
        c = Counter(h.state for h in hl)
        shown = [h for h in hl if args.all or h.state not in ("kept", "format")]
        out.write('<h3 id="u%s"><code>%s</code> %s</h3>\n<p class="dim">%s</p>\n'
                  % (sha[:8], sha[:8], e(subj),
                     e(", ".join("%s %d" % (s, c[s]) for s in LOST_STATES if c[s]))))
        for h in shown:
            n = sum(1 for ln in h.lines if ln.sub)
            out.write('<details%s><summary><span class="s-%s">%s</span> <code>%s</code> '
                      '<span class="dim">%s%s</span></summary>\n'
                      % (" open" if h.state in ("lost", "partly lost", "reverted", "re-added")
                         else "", h.state, h.state, e(h.where()),
                         h.counts()
                         if h.state not in ("kept", "format") else "",
                         e("; removed by %s %s" % (h.remover[0][:8], h.remover[1]))
                         if h.remover else ""))
            for c, subj_ in h.also:
                out.write('<p class="dim">also upstream <a href="#u%s">%s</a> %s</p>\n'
                          % (c[:8], c[:8], e(subj_)))
            out.write('<div class="wrap"><table class="t">\n')
            for ln in h.lines:
                dest = ""
                if ln.dest and ln.sub and ln.state != "kept":
                    dest = "%s %s:%d <code>%s</code>%s" % (
                        "→" if ln.state != "lost" else "nearest:", e(ln.dest[0]), ln.dest[1],
                        e(ln.dest_text.strip()),
                        (" (%.2f)" % ln.ratio if ln.state != "arrived" else "") +
                        (" " + e(ln.note) if ln.note else ""))
                out.write('<tr><td class="s-%s">%s</td><td class="dim">%d</td>'
                          '<td class="m">%s</td><td class="m dim">%s</td></tr>\n'
                          % (ln.state if ln.sub else "format", ln.state if ln.sub else "",
                             ln.n, e(ln.text.strip()), dest))
            out.write("</table></div>\n")
            if h.hint and not args.no_diffs:
                nd, bd, s = h.hint
                it = Item("changed" if (nd.path, nd.qual) == (bd.path, bd.qual) else "moved+changed",
                          nd, bd, s)
                html_pair(it, args, out,
                          window_rows(diff_rows(nd, bd, args.strip, None), h.start, h.end))
            out.write("</details>\n")
    out.write("</body></html>\n")


# --------------------------------------------------------------------------
# TUI (optional, needs textual)

def run_tui(reports, spec, args):
    try:
        from textual.app import App
        from textual.containers import Horizontal, VerticalScroll
        from textual.widgets import Footer, Header, ListItem, ListView, Label, Static
        from rich.text import Text
    except ImportError:
        raise SystemExit("--tui needs textual (pip install textual)")

    def pair_text(it):
        t = Text()
        if it.b is None or it.a is None:
            d = it.b or it.a
            t.append("%s  %s\n" % (it.kind, loc(d)), style="bold")
            note = it.note or sources_text(it)
            if note:
                t.append(note + "\n", style="dim")
            t.append("\n")
            for n, line in _display_lines(d):
                t.append("%5d " % n, style="dim")
                t.append(line + "\n", style="red" if it.b is not None else "green")
            return t
        t.append("%s %.2f\n" % (it.kind, it.score), style="bold")
        t.append("--- %s\n" % loc(it.b), style="red")
        t.append("+++ %s\n\n" % loc(it.a), style="green")
        rows = diff_rows(it.b, it.a, args.strip, args.context)
        col = max(30, (args.width - 60) // 2)
        sty = {"-": "red", "+": "green", "!": "yellow", "~": "cyan", "=": ""}
        for r in rows:
            if r.op == "...":
                t.append("  ⋯ %s\n" % r.lt, style="dim")
                continue
            t.append("%5s " % (r.ln or ""), style="dim")
            t.append(fit(r.lt or "", col), style=sty[r.op] if r.op != "+" else "")
            t.append(" │ ", style="dim")
            t.append("%5s " % (r.rn or ""), style="dim")
            t.append((r.rt or "") + "\n", style=sty[r.op] if r.op != "-" else "")
        return t

    class ReportApp(App):
        CSS = """
        #commits {width: 30%;} #defs {width: 35%;} #view {width: 1fr;}
        ListView {height: 100%;}
        """
        BINDINGS = [("q", "quit", "Quit"), ("tab", "focus_next", "Next pane")]
        TITLE = "refactor report: " + spec

        def compose(self):
            yield Header()
            with Horizontal():
                yield ListView(*[ListItem(Label("%s %s" % (r.sha[:8], r.subject)))
                                 for r in reports], id="commits")
                yield ListView(id="defs")
                with VerticalScroll(id="view"):
                    yield Static(id="body")
            yield Footer()

        def on_mount(self):
            self.current = []
            self.show_commit(0)

        def show_commit(self, i):
            r = reports[i]
            self.current = [it for it in sort_items(r.items) if it.kind != "unchanged"]
            lv = self.query_one("#defs", ListView)
            lv.clear()
            for it in self.current:
                d = it.b or it.a
                lv.append(ListItem(Label("%-13s %s" % (it.kind, d.qual))))
            self.query_one("#body", Static).update(r.subject)

        def on_list_view_highlighted(self, ev):
            if ev.list_view.id == "commits" and ev.list_view.index is not None:
                self.show_commit(ev.list_view.index)
            elif ev.list_view.id == "defs" and ev.list_view.index is not None \
                    and ev.list_view.index < len(self.current):
                self.query_one("#body", Static).update(pair_text(self.current[ev.list_view.index]))

    ReportApp().run()


# --------------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0] + "\n\n" + "\n\n".join(__doc__.split("\n\n")[1:]),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("range", nargs="?",
                   help="A..B, a branch (against its upstream; default: HEAD), or one commit")
    p.add_argument("-C", "--repo", default=".", help="repository path (default: .)")
    p.add_argument("--squash", action="store_true",
                   help="analyse the range as one diff (first parent of the first commit .. last)")
    p.add_argument("--html", action="store_true", help="write one self-contained HTML file")
    p.add_argument("--tui", action="store_true", help="interactive view (needs textual)")
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.add_argument("--no-diffs", action="store_true", help="tables and summary only")
    p.add_argument("--all", action="store_true",
                   help="also list unchanged definitions (--lost-upstream: kept hunks)")
    p.add_argument("--bodies", action="store_true",
                   help="text: also show the code of removed, new, extracted, inlined and "
                   "non-thin wrapper definitions (the HTML report always has them, collapsed)")
    p.add_argument("--context", type=int, default=3,
                   help="unchanged lines around changes in diffs; -1: whole bodies (default: 3)")
    p.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                   help="similarity for matching differently named definitions (default: %s)"
                   % DEFAULT_THRESHOLD)
    p.add_argument("--strip", default=",".join(DEFAULT_STRIP),
                   help="attribute prefixes ignored when comparing, comma separated "
                   "(default: %s)" % ",".join(DEFAULT_STRIP))
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                   help="skip files matching GLOB (repeatable), e.g. 'tests/*'")
    p.add_argument("--width", type=int, help="terminal width (default: detected, or $COLUMNS, or 160)")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--lost-upstream", nargs=3, metavar=("OLD_BASE", "NEW_BASE", "BRANCH"),
                   help="after rebasing BRANCH from OLD_BASE onto NEW_BASE: which lines that "
                   "upstream added in OLD_BASE..NEW_BASE did BRANCH delete, and did they arrive "
                   "elsewhere (the range argument is ignored)")
    p.add_argument("--no-blame", action="store_true",
                   help="--lost-upstream: don't look up the branch commit that removed the lines")
    p.add_argument("--delta", action="store_true",
                   help="hand unified diffs to delta (side by side) if it is installed")
    args = p.parse_args(argv)

    args.strip = [s for s in args.strip.split(",") if s]
    args.context = None if args.context < 0 else args.context
    to_file = args.output and args.output != "-"
    if args.width is None:
        if sys.stdout.isatty() and not to_file:
            args.width = shutil.get_terminal_size((160, 40)).columns
        else:
            args.width = int(os.environ.get("COLUMNS", 160))
    args.color_on = args.color == "always" or (args.color == "auto" and not to_file
                                               and sys.stdout.isatty())
    args.delta_cmd = None
    if args.delta:
        exe = shutil.which("delta")
        if exe:
            args.delta_cmd = [exe, "--side-by-side", "--paging=never"]
        else:
            print("delta not found, using the built-in side-by-side view", file=sys.stderr)

    t0 = time.time()
    git = Git(args.repo)
    top = git.run("rev-parse", "--show-toplevel").strip()
    args.repo_name = os.path.basename(top)
    if args.lost_upstream:
        old_base, new_base, branch = args.lost_upstream
        results, info = lost_upstream(git, old_base, new_base, branch, args)
        git.close()
        spec = "%s..%s against %s" % (old_base, new_base, branch)
        buf = io.StringIO()
        (lost_html if args.html else lost_text)(results, info, spec, args, buf)
        write_out(buf.getvalue(), args, to_file)
        return
    commits, spec = resolve_range(git, args.range)
    if not commits:
        raise SystemExit("no commits in %s" % spec)
    normaliser = Normaliser(args.strip)
    if args.squash:
        first_parent = commits[0][1]
        commits = [(commits[-1][0], first_parent, "%d commits as one diff (%s..%s)"
                    % (len(commits), first_parent[:8], commits[-1][0][:8]))]
    reports = []
    for sha, parent, subject in commits:
        t1 = time.time()
        items, n, other, unp = analyse(git, parent, sha, normaliser, args.threshold, args.exclude)
        reports.append(CommitReport(sha, subject, items, n, other, unp, time.time() - t1))
    git.close()
    diff_stats(reports, args.strip)
    elapsed = time.time() - t0

    if args.tui:
        run_tui(reports, spec, args)
        return
    buf = io.StringIO()
    (render_html if args.html else render_text)(reports, spec, elapsed, args, buf)
    write_out(buf.getvalue(), args, to_file)


def write_out(text, args, to_file):
    if to_file:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        try:
            sys.stdout.write(text)
        except BrokenPipeError:
            pass


if __name__ == "__main__":
    main()
