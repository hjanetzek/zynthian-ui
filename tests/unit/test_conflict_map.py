"""tools/ease/conflict_map.py: the range logic (OLD_BASE coordinates, attribution, distances), the
merge-tree forecast and the moved-code lookup, on a tiny temporary git repository."""
import importlib.util
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = os.path.join(ROOT, "tools", "ease", "conflict_map.py")

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def load():
    spec = importlib.util.spec_from_file_location("conflict_map", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cm = load()

ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t",
           GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


class Repo:
    def __init__(self, path):
        self.path = path
        self.git("init", "-q", "-b", "base")
        self.n = 0

    def git(self, *args):
        return subprocess.run(["git", "-C", self.path, *args], check=True, env=ENV, capture_output=True,
                              text=True).stdout.strip()

    def write(self, name, text):
        p = os.path.join(self.path, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def commit(self, msg, **files):
        for name, text in files.items():
            name = name.replace("__", "/")
            if text is None:
                self.git("rm", "-q", name)
            else:
                self.write(name, text)
                self.git("add", name)
        self.n += 1
        # distinct dates keep the order stable
        env_date = "2026-01-01T00:%02d:00" % self.n
        subprocess.run(["git", "-C", self.path, "commit", "-q", "-m", msg], check=True,
                       env=dict(ENV, GIT_AUTHOR_DATE=env_date, GIT_COMMITTER_DATE=env_date))
        return self.git("rev-parse", "HEAD")


def lines(n, change=None):
    """'line 1'..'line n', with {k: text} replacing line k (None: deleted)"""
    out = []
    for k in range(1, n + 1):
        t = (change or {}).get(k, "line %d" % k)
        if t is not None:
            out.append(t)
    return "\n".join(out) + "\n"


@pytest.fixture
def repo(tmp_path):
    """base: a.txt (30 lines); upstream: line 10 changed, 3 lines inserted at the top of b.txt;
    ours: strand s1 = A (line 11, adjacent), B (line 25); strand s2 = C (deletes 5-6), D (b.txt line 20)"""
    r = Repo(str(tmp_path))
    r.base = r.commit("base", **{"a.txt": lines(30), "b.txt": lines(40)})
    r.git("checkout", "-q", "-b", "up")
    r.u1 = r.commit("U1: line 10", **{"a.txt": lines(30, {10: "up 10"})})
    r.u2 = r.commit("U2: b head", **{"b.txt": "x\ny\nz\n" + lines(40)})
    r.git("checkout", "-q", "-b", "ours", r.base)
    r.a = r.commit("A: line 11", **{"a.txt": lines(30, {11: "our 11"})})
    r.b = r.commit("B: line 25", **{"a.txt": lines(30, {11: "our 11", 25: "our 25"})})
    r.c = r.commit("C: delete 5-6", **{"a.txt": lines(30, {5: None, 6: None, 11: "our 11", 25: "our 25"})})
    r.d = r.commit("D: b line 20", **{"b.txt": lines(40, {20: "our 20"})})
    return r


def make_map(r, *extra, tip="ours"):
    a = cm.parse_args(["-C", r.path, r.base, "up", tip, "--strand", "s1=%s" % r.b, "--strand", "s2=%s" % r.d,
                       *extra])
    return cm.Map(cm.Git(r.path), a)


def run_json(r, *extra, tip="ours"):
    out = os.path.join(r.path, "..", "out-%d.json" % os.getpid())
    cm.main(["-C", r.path, r.base, "up", tip, "--strand", "s1=%s" % r.b, "--strand", "s2=%s" % r.d,
             "--json", "-o", out, *extra])
    with open(out) as f:
        return json.load(f)


def test_span_distance():
    s = cm.Span("f", "c", 10, 12)          # lines 10-11
    assert s.dist(12, 13) == 0             # adjacent
    assert s.dist(11, 12) == 0             # overlapping
    assert s.dist(15, 16) == 3
    assert s.dist(5, 7) == 3
    ins = cm.Span("f", "c", 10, 10)        # an insertion before line 10
    assert ins.dist(10, 10) == 0 and ins.dist(9, 10) == 0 and ins.dist(12, 13) == 2


def test_ranges_text():
    assert cm.ranges_text([1, 2, 3, 7, 9, 10]) == "1-3,7,9-10"
    assert cm.ranges_text([]) == ""


def test_spans_in_old_base_coordinates(repo):
    m = make_map(repo)
    up = {(s.commit, s.start, s.end) for s in m.up.spans("a.txt")}
    assert up == {(repo.u1, 10, 11)}
    ours = {s.commit: (s.start, s.end, s.deleted) for s in m.ours.spans("a.txt")}
    assert ours[repo.c] == (5, 7, 2)        # deleted lines, found by blame --reverse
    assert ours[repo.a][:2] == (11, 12)     # a replacement: the span it replaces
    assert ours[repo.b][:2] == (25, 26)
    # upstream's insertion at the top of b.txt: a gap before OLD line 1
    assert [(s.commit, s.start, s.end) for s in m.up.spans("b.txt")] == [(repo.u2, 1, 1)]


def test_map_to_old(repo):
    m = make_map(repo)
    # NEW_BASE (up) has 3 lines more at the top of b.txt
    assert m.up.map_to_old("b.txt", 24, 24, "up") == (21, 22)
    assert m.up.map_to_old("b.txt", 1, 2, "up") == (1, 1)     # inserted lines: their gap
    assert m.up.map_to_old("a.txt", 10, 10, "up") == (10, 11)
    # in OUR_TIP, lines 5-6 are gone: tip line 5 is OLD line 7
    assert m.up.map_to_old("a.txt", 5, 5, repo.d) == (7, 8)


def test_overlap_near_and_strands(repo):
    d = run_json(repo, "--near", "10", "--no-forecast")
    u1 = next(u for u in d["upstream"] if u["commit"] == repo.u1)
    (h,) = u1["hunks"]
    got = {o["commit"]: (o["dist"], o["strand"]) for o in h["ours"]}
    assert got == {repo.a: (0, "s1"), repo.c: (3, "s2")}       # B (line 25) is 14 lines away
    d = run_json(repo, "--near", "20", "--no-forecast")
    u1 = next(u for u in d["upstream"] if u["commit"] == repo.u1)
    assert {o["commit"] for o in u1["hunks"][0]["ours"]} == {repo.a, repo.b, repo.c}
    # b.txt: upstream's insertion at the top is 19 lines from D's line 20
    u2 = next(u for u in d["upstream"] if u["commit"] == repo.u2)
    assert [o["commit"] for o in u2["hunks"][0]["ours"]] == [repo.d]
    inv = {s["strand"]: [u["commit"] for u in s["upstream"]] for s in d["inverse"]}
    assert inv["s1"] == [repo.u1] and set(inv["s2"]) == {repo.u1, repo.u2}


def test_forecast_names_the_first_conflicting_commit(repo, tmp_path):
    before = subprocess.run(["git", "-C", repo.path, "count-objects", "-v"], capture_output=True, text=True,
                            env=ENV).stdout
    d = run_json(repo, "--no-moves")
    ev = d["forecast"]["events"]
    assert [e["at"] for e in ev] == [repo.a]
    (h,) = ev[0]["hunks"]
    assert h["path"] == "a.txt" and h["upstream"] == [repo.u1] and h["ours"] == [repo.a]
    assert (h["old_start"], h["old_end"]) == (10, 12)
    assert ev[0]["strand"] == "s1"
    # nothing written to the repository
    after = subprocess.run(["git", "-C", repo.path, "count-objects", "-v"], capture_output=True, text=True,
                           env=ENV).stdout
    assert before == after
    tips = run_json(repo, "--no-moves", "--tips")["forecast"]
    assert tips["mode"] == "strand tips" and [e["at"] for e in tips["events"]] == [repo.b]


def test_hunk_at_new_base(repo):
    d = run_json(repo, "--hunk", "b.txt:23-23", "--near", "0")     # NEW line 23 = OLD line 20
    h = d["hunk"]
    assert (h["old_start"], h["old_end"]) == (20, 21)
    assert [o["commit"] for o in h["ours"]] == [repo.d] and h["upstream"] == []
    d = run_json(repo, "--hunk", "a.txt:12-12", "--at", repo.base, "--near", "1")
    assert {u["commit"] for u in d["hunk"]["upstream"]} == {repo.u1}
    assert {o["commit"] for o in d["hunk"]["ours"]} == {repo.a}


def test_features_above_the_strands(repo):
    repo.git("checkout", "-q", "ours")
    e = repo.commit("E: line 9", **{"a.txt": lines(30, {5: None, 6: None, 9: "our 9", 11: "our 11",
                                                          25: "our 25"})})
    d = run_json(repo, "--feature", "nine=%s" % e, "--no-forecast")
    u1 = next(u for u in d["upstream"] if u["commit"] == repo.u1)
    got = {o["commit"]: o["strand"] for o in u1["hunks"][0]["ours"]}
    assert got[e] == "feature nine"


def test_moved_code(tmp_path):
    r = Repo(str(tmp_path))
    mod = "def keep():\n    return 0\n\n\ndef moved(x):\n    y = x + 1\n    return y * 2\n"
    r.base = r.commit("base", **{"pkg__m.py": mod, "pkg__n.py": "def other():\n    return 1\n"})
    r.git("checkout", "-q", "-b", "up")
    r.commit("U: moved() changed", **{"pkg__m.py": mod.replace("return y * 2", "return y * 3")})
    r.git("checkout", "-q", "-b", "ours", r.base)
    r.mv = r.commit("move moved() to n.py", **{
        "pkg__m.py": "def keep():\n    return 0\n",
        "pkg__n.py": "def other():\n    return 1\n\n\ndef moved(x):\n    y = x + 1\n    return y * 2\n"})
    out = os.path.join(str(tmp_path), "..", "moved.json")
    cm.main(["-C", r.path, r.base, "up", "ours", "--strand", "s=%s" % r.mv, "--json", "-o", out])
    with open(out) as f:
        d = json.load(f)
    hunks = [h for u in d["upstream"] for h in u["hunks"]]
    (h,) = hunks
    assert h["path"] == "pkg/m.py" and h["ours"][0]["commit"] == r.mv
    (mv,) = h["moved"]
    assert (mv["qual"], mv["to_path"], mv["to_qual"], mv["tip_lines"]) == ("moved", "pkg/n.py", "moved", "5-7")
    # the forecast: our deletion against upstream's change in the moved lines
    assert d["forecast"]["events"][0]["at"] == r.mv
