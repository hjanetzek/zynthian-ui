#!/usr/bin/env python3
"""zynthian-ui's main since 2026-12-15 is linear again, with two snapshot strands:

    origin/tomita
    -> devtools snapshot   (strand/devtools: one commit, the delta of the branch devtools)
    -> upstream port tkabs loadopt qt ctrldev anton   (the code strands, squashed chunks)
    -> [devtools update]   ("devtools: update to devtools@<hash>", between rebases only)
    -> docs snapshot       (strand/docs = main's top: one commit, the delta of the branch docs)

The branches devtools and docs keep the full history and are never rewritten (append-only, also
their changelogs and the bare-token living docs, changelog.BARE_DOCS: docs/upstream-candidates.md,
docs/upstream-relevance.md). A snapshot commit names the branch commit it
was made from (devtools@<full hash>, docs@<full hash>) and is regenerated from it. Between
rebases onto tomita, devtools commits needed on main are appended to the branch and the single
update commit below the docs snapshot is created or replaced (only main's top is rewritten); at
the next rebase it is folded into a new bottom snapshot. docs commits: appended to the branch,
the top snapshot regenerated. (docs: docs/rebasing-onto-upstream.md "Strands")

Subcommands (run in the repository; the current branch is main or main + commits, e.g. dev):
  model
      exit 0 when the repository has this shape (branches devtools, docs and the markers
      strand/devtools, strand/docs, the latter a docs snapshot)
  check [TOP]
      the snapshot shape of TOP (default HEAD): strand/devtools's tree is the devtools commit's
      delta on its parent, the update commit (if any) the delta between the two devtools
      commits, strand/docs's tree the docs commit's delta on its parent; notes branch commits
      not on main yet
  devtools [-m TITLE | -n] COMMIT...
      append COMMITs (above main) to the branch devtools, a changelog entry as a new commit
      there (devtools.md), then the update commit and the docs snapshot made again; the current
      branch's other commits above main rebased onto the new top
  docs [-m TITLE | -n] COMMIT...
      likewise for the branch docs (entry in docs/changelog/docs.md), the docs snapshot again
  refresh [-b BASE] [-e NAME=TITLE [-c COMMIT...]]...
      after a rewrite of the code strands: the docs branch's living docs (docs.md, upstream.md,
      tkfix.md, and the BARE_DOCS: upstream-candidates.md, upstream-relevance.md) mapped to main's commits by a new commit there (if a
      hash changed), entries for those files, the docs snapshot made again
  changelog [-b BASE] [-e STRAND=TITLE [-c COMMIT...]]...
      strand-changelog.sh for this shape: the code strands' changelog commits (its linear mode,
      STRAND_LINEAR=1), then refresh with the entries for upstream, docs and tkfix
  snapshot devtools|docs ONTO [BRANCH_COMMIT]
      print a new snapshot commit of the branch (default its tip) on ONTO (a rebase onto tomita:
      the devtools snapshot on the new tomita, then the code strands onto it, then docs)

Hashes: changelog.py's Mapper ($CHANGELOG_MAP for a many-to-one map, e.g. after a squash).
"""
import os, re, subprocess as sp, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import changelog as cl

TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
SNAP_SUBJECT = {"devtools": "devtools: snapshot of the devtools branch", "docs": "docs: snapshot of the docs branch"}
UPDATE_PREFIX = "devtools: update to devtools@"
DOCS_LIVING = ("docs/changelog/docs.md", "docs/changelog/upstream.md", "docs/changelog/tkfix.md") + cl.BARE_DOCS
# pathspecs: everything but the living docs (the changelogs and the BARE_DOCS)
NOT_LIVING = (".", ":!docs/changelog/[a-z0-9]*.md") + tuple(":!" + f for f in cl.BARE_DOCS)


def git(*a, check=True, inp=None, env=None):
    r = sp.run(["git", *a], capture_output=True, text=True, input=inp, env=dict(os.environ, **(env or {})))
    if check and r.returncode:
        sys.exit(f"snapshots.py: git {' '.join(a)}: {r.stdout}{r.stderr}".strip())
    return r.stdout.strip() if r.returncode == 0 else None


def rp(x):
    return git("rev-parse", "--verify", x + "^{commit}")


def subject(c):
    return git("log", "-1", "--format=%s", c)


def named(c, branch):
    """the branch commit (full hash) a snapshot or update commit C names (the last one named)"""
    found = re.findall(rf"\b{branch}@([0-9a-f]{{40}})\b", git("log", "-1", "--format=%B", c))
    if not found:
        sys.exit(f"snapshots.py: {c[:9]} names no {branch}@<hash>")
    return found[-1]


def is_model():
    for r in ("refs/heads/devtools", "refs/heads/docs", "refs/heads/strand/devtools", "refs/heads/strand/docs"):
        if git("show-ref", "-q", "--verify", r, check=False) is None:
            return False
    return subject(rp("strand/docs")) == SNAP_SUBJECT["docs"]


def shape(top="HEAD"):
    """(S, U or None, D): the bottom snapshot, the update commit, the top snapshot"""
    S, D = rp("strand/devtools"), rp("strand/docs")
    for c, s in ((S, "devtools"), (D, "docs")):
        if subject(c) != SNAP_SUBJECT[s]:
            sys.exit(f"snapshots.py: strand/{s} ({c[:9]}) isn't \"{SNAP_SUBJECT[s]}\"")
    if git("merge-base", "--is-ancestor", D, top, check=False) is None:
        sys.exit(f"snapshots.py: strand/docs ({D[:9]}) isn't in {top}")
    U = rp(D + "^")
    return S, (U if subject(U).startswith(UPDATE_PREFIX) else None), D


def delta_tree(onto, frm, to):
    """ONTO's tree plus the changes FROM..TO (a 3-way merge with FROM as the base)"""
    r = git("merge-tree", "--write-tree", "--merge-base", frm, onto, to, check=False)
    if r is None:
        sys.exit(f"snapshots.py: the changes {frm[:9]}..{to[:9]} conflict on {onto[:9]}")
    return r.split()[0]


def fork(branch_commit, onto):
    return git("merge-base", branch_commit, onto)


def make_snapshot(kind, onto, bc):
    base = fork(bc, onto)
    n = git("rev-list", "--count", f"{base}..{bc}")
    dates = sorted(git("log", "--format=%ad", "--date=short", f"{base}..{bc}").split())
    msg = (f"{SNAP_SUBJECT[kind]}\n\nThe changes of branch {kind} at {kind}@{bc}: {n} commits, "
           f"{dates[0] if dates else '-'} to {dates[-1] if dates else '-'},\nbased on tomita "
           f"{base[:9]}. The branch keeps the history and is never rewritten; this commit is\n"
           f"made again from it whenever it changes (docs/rebasing-onto-upstream.md, \"Strands\").\n\n{TRAILER}\n")
    return git("commit-tree", delta_tree(onto, base, bc), "-p", onto, inp=msg)


def make_update(onto, frm, to):
    n = git("rev-list", "--count", f"{frm}..{to}")
    msg = (f"{UPDATE_PREFIX}{to[:9]}\n\nThe changes of branch devtools from devtools@{frm} (the snapshot at main's\n"
           f"bottom) to devtools@{to}: {n} commits. Replaced on each update, folded into the\n"
           f"bottom snapshot at the next rebase onto tomita.\n\n{TRAILER}\n")
    return git("commit-tree", delta_tree(onto, frm, to), "-p", onto, inp=msg)


def commit_files(parent, files, message):
    with tempfile.TemporaryDirectory() as d:
        env = {"GIT_INDEX_FILE": os.path.join(d, "index")}
        git("read-tree", parent, env=env)
        for path, text in files.items():
            blob = git("hash-object", "-w", "--stdin", inp=text)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = git("write-tree", env=env)
    return git("commit-tree", tree, "-p", parent, inp=message)


def append(branch, commits, title, noentry):
    tip = rp(f"refs/heads/{branch}")
    cur, new = tip, []
    for c in commits:
        t = git("merge-tree", "--write-tree", "--merge-base", c + "^", cur, c, check=False)
        if t is None:
            sys.exit(f"snapshots.py: {c[:9]} doesn't apply on {branch}: nothing changed")
        env = dict(zip(("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_AUTHOR_DATE"),
                       git("log", "-1", "--format=%an%x00%ae%x00%ad", "--date=raw", c).split("\x00")))
        cur = git("commit-tree", t.split()[0], "-p", cur, inp=git("log", "-1", "--format=%B", c) + "\n", env=env)
        new.append(cur)
    f = f"docs/changelog/{branch}.md"
    if not noentry and git("cat-file", "-e", f"{cur}:{f}", check=False) is not None:
        title = title or (subject(new[0]) + (f" (+ {len(new) - 1} more)" if len(new) > 1 else ""))
        text = cl.add_entry(git("show", f"{cur}:{f}") + "\n", title, new)
        cur = commit_files(cur, {f: text}, f"changelog: {branch}: {title}\n\n{TRAILER}\n")
    git("update-ref", f"refs/heads/{branch}", cur, tip)
    print(f"{branch}: {len(new)} commits appended, now {cur[:9]}")


def remap_docs(rev, base, entries=()):
    """a new commit on docs: its living docs mapped to BASE..REV plus the docs branch"""
    tip = rp("refs/heads/docs")
    both = git("commit-tree", git("rev-parse", rev + "^{tree}"), "-p", rev, "-p", tip, inp="range\n")
    mapper = cl.Mapper(base, both)
    changed = {}
    for f in DOCS_LIVING:
        if git("cat-file", "-e", f"{tip}:{f}", check=False) is None:
            continue
        text = git("show", f"{tip}:{f}") + "\n"
        new = text
        for name, title, hashes in entries:
            if f == f"docs/changelog/{name}.md":
                new = cl.add_entry(new, title, hashes)
        new, stats = mapper.apply(new, f)
        if new != text:
            changed[f] = new
            print(f"docs: {f} {stats}")
    if changed:
        names = ", ".join(sorted(os.path.basename(f)[:-3] for f in changed))
        c = commit_files(tip, changed, f"living docs ({names}): entries, hashes after a rewrite of main\n\n{TRAILER}\n")
        git("update-ref", "refs/heads/docs", c, tip)


def rebuild_top(code, update_to=None, drop=(), allow_changes=False):
    """main's top again on CODE (the last code strand's top): the update commit (devtools@UPDATE_TO,
    if it differs from the bottom snapshot's), the docs snapshot; the current branch's commits
    above the old docs snapshot (without DROP) rebased onto it; strand/docs moved"""
    S, U, D = shape()
    bottom = named(S, "devtools")
    to = update_to or (named(U, "devtools") if U else bottom)
    top = code
    if to != bottom:
        top = make_update(top, bottom, to)
    newD = make_snapshot("docs", top, rp("refs/heads/docs"))
    orig = rp("HEAD")
    if orig == D:
        git("reset", "-q", "--keep", newD)
    else:
        p = os.path.join(git("rev-parse", "--absolute-git-dir"), "snapshots-drop.sh")
        with open(p, "w") as f:
            f.write("#!/bin/sh\nawk -v d='%s' 'BEGIN { n = split(d, x, \" \") } $1 == \"pick\" { for (i = 1; i <= n; i++) "
                    "if (index(x[i], $2) == 1 || index($2, x[i]) == 1) $1 = \"drop\" } { print }' \"$1\" > \"$1.t\" && "
                    "mv \"$1.t\" \"$1\"\n" % " ".join(drop))
        os.chmod(p, 0o755)
        if sp.run(["git", "rebase", "-q", "-i", "--onto", newD, D], env=dict(os.environ, GIT_SEQUENCE_EDITOR=p)).returncode:
            git("update-ref", "refs/heads/strand/docs", newD)
            sys.exit(f"snapshots.py: the rebase of the commits above main stopped: resolve, git rebase --continue (main = {newD[:9]})")
    git("update-ref", "refs/heads/strand/docs", newD)
    other = git("diff", "--name-only", orig, "HEAD", "--", *NOT_LIVING)
    if other and not allow_changes:
        sys.exit(f"snapshots.py: WARNING: main (strand/docs) is now {newD[:9]}, but the tree changed outside the living docs: {other.split()}")
    print(f"main (strand/docs) is now {newD[:9]}; changed outside the living docs: {other.split() or 'nothing'}")
    return newD


def check(top):
    S, U, D = shape(top)
    ok = True
    def say(good, text):
        nonlocal ok
        ok = ok and good
        print(("ok    " if good else "WRONG ") + text)
    bdt = named(S, "devtools")
    say(git("rev-parse", f"{S}^{{tree}}") == delta_tree(rp(S + "^"), fork(bdt, rp(S + "^")), bdt),
        f"strand/devtools {S[:9]} = devtools@{bdt[:9]}'s changes on {rp(S + '^')[:9]}")
    last = bdt
    if U:
        udt = named(U, "devtools")
        say(git("rev-parse", f"{U}^{{tree}}") == delta_tree(rp(U + "^"), bdt, udt),
            f"update {U[:9]} = devtools@{bdt[:9]}..devtools@{udt[:9]}")
        last = udt
    bdc = named(D, "docs")
    say(git("rev-parse", f"{D}^{{tree}}") == delta_tree(rp(D + "^"), fork(bdc, rp(D + "^")), bdc),
        f"strand/docs {D[:9]} = docs@{bdc[:9]}'s changes on {rp(D + '^')[:9]}")
    for b, c in (("devtools", last), ("docs", bdc)):
        tip = rp(f"refs/heads/{b}")
        if tip == c:
            continue
        if git("merge-base", "--is-ancestor", c, tip, check=False) is None:
            say(False, f"{b}@{c[:9]} isn't on the branch {b} (rewritten?)")
        else:
            print(f"note  {b} has {git('rev-list', '--count', f'{c}..{tip}')} commits not on main yet")
    return ok


def opts(args, flags):
    out = {}
    while args and args[0] in flags:
        f = args.pop(0)
        out[f] = args.pop(0) if flags[f] else True
    return out


def entries_args(args):
    base, entries, cur = "origin/tomita", [], None
    while args:
        f = args.pop(0)
        if f == "-b":
            base = args.pop(0)
        elif f == "-e":
            s, t = args.pop(0).split("=", 1)
            cur = [s.removeprefix("strand/"), t, []]
            entries.append(cur)
        elif f == "-c":
            cur[2].append(rp(args.pop(0)))
        else:
            sys.exit(__doc__)
    return base, entries


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd = args.pop(0)
    if cmd == "model":
        sys.exit(0 if is_model() else 1)
    elif cmd == "check":
        sys.exit(0 if check(args[0] if args else "HEAD") else 1)
    elif cmd in ("devtools", "docs"):
        o = opts(args, {"-m": 1, "-n": 0})
        commits = [rp(c) for c in args]
        S, U, D = shape()
        for c in commits:
            if c == D or git("merge-base", "--is-ancestor", D, c, check=False) is None:
                sys.exit(f"snapshots.py: {c[:9]} is not above main (strand/docs {D[:9]})")
        append(cmd, commits, o.get("-m"), o.get("-n"))
        code = rp((U or D) + "^")
        rebuild_top(code, rp("refs/heads/devtools") if cmd == "devtools" else None, commits)
    elif cmd == "refresh":
        base, entries = entries_args(args)
        S, U, D = shape()
        code = rp((U or D) + "^")
        remap_docs(code, base, [(n, t, cs) for n, t, cs in entries])
        rebuild_top(code)
    elif cmd == "changelog":
        base, entries = entries_args(args)
        S, U, D = shape()
        code_entries = [e for e in entries if git("cat-file", "-e", f"{D}^:docs/changelog/{e[0]}.md", check=False) is not None
                        and f"docs/changelog/{e[0]}.md" not in DOCS_LIVING and e[0] != "devtools"]
        if any(e[0] == "devtools" for e in entries):
            sys.exit("snapshots.py: devtools.md is on the branch devtools: an entry there is a commit on it (snapshots.py devtools)")
        a = []
        for s, t, cs in code_entries:
            a += ["-e", f"{s}={t}"] + sum((["-c", c] for c in cs), [])
        if sp.run([os.path.join(HERE, "strand-changelog.sh"), "-b", base, *a],
                  env=dict(os.environ, STRAND_LINEAR="1")).returncode:
            sys.exit("snapshots.py: strand-changelog.sh failed")
        S, U, D = shape()
        code = rp((U or D) + "^")
        remap_docs(code, base, [e for e in entries if e not in code_entries])
        rebuild_top(code)
    elif cmd == "snapshot":
        kind, onto = args[0], rp(args[1])
        print(make_snapshot(kind, onto, rp(args[2]) if len(args) > 2 else rp(f"refs/heads/{kind}")))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
