#!/usr/bin/env python3
"""The living doc commits of zynthian-ui: the strands' changelogs (docs/changelog/<name>.md) and
the bare-token living docs (BARE_DOCS: docs/upstream-candidates.md, docs/upstream-relevance.md;
on the docs branch, in main's docs snapshot).

A living commit touches exactly one file and is the only commit that touches it (entries are added
by amending it). Commit references in the changelogs are written in backticks (`0123abcd9`); in
the BARE_DOCS they are bare hex tokens: commit links
([abcd1234](https://github.com/hjanetzek/zynthian-ui/commit/abcd1234): text and target), backticked
hashes and hashes in prose. `rehash` and `amend` map them to the current history.

Subcommands (run in the repository; BASE defaults to origin/tomita):
  list [--base BASE] [TOP]
      the changelog commits in BASE..TOP (default HEAD), oldest first: "<hash> <file>"
  living [--base BASE] [TOP]
      as list, plus the commits of the BARE_DOCS: every commit `amend` rewrites
  rehash [--base BASE] [--rev REV] [-v] FILE...
      map the hashes in the working-tree FILEs to commits of BASE..REV (default HEAD); FILEs
      named like a BARE_DOCS file get the bare-token scan, others the `hash` one; -v: every token
  amend [--base BASE]
      exec step inside a rebase: if HEAD is a living commit, add the entries for its file
      (changelogs only) from $CHANGELOG_ENTRIES (lines "name<TAB>title<TAB>hash ..."), map its
      hashes to BASE..HEAD and amend HEAD when the file changed
  bare-docs
      print the BARE_DOCS, one per line (for the shell tools' living-doc whitelists)
  entry FILE TITLE [HASH...]
      add an entry (today, TITLE, the commits' subjects) to the working-tree FILE

Mapping: a token that names a commit of BASE..REV or an ancestor of BASE (upstream) stays; a
token that names another commit (an older version of a rewritten one) is mapped to the commit of
BASE..REV with the same author date, author email and subject. Reorders, placements and upstream
rebases keep these, so the map is exact. Tokens that aren't commits stay. Unmapped ones (e.g.
dropped because upstream took them) are reported on stderr.
A squash maps many commits to one; give its map in $CHANGELOG_MAP (files of "OLD NEW" lines, full
hashes, separated by ":"; e.g. the map a squash wrote): a token listed
there maps to NEW, which then maps on as above (NEW may itself have been rewritten since).

Bare tokens (BARE_DOCS): hex runs of 7-40 characters. Left alone: links and URLs to
other repositories (github.com/<owner>/<repo> with repo != zynthian-ui: text and target), tokens
that don't name a commit here (other repositories' hashes: counted "other" when they resolve in
a sibling checkout, see $CHANGELOG_OTHER_REPOS; else "unresolved"), and in prose, tokens without
both a digit and a letter (numbers, words; in a commit link or backticks any hex counts). So a
hash mapped in prose that would be all digits or all letters is written longer, up to the first
length with both (e.g. 004071882 -> 004071882a), else the next remap couldn't find it.
"""
import datetime, os, re, subprocess as sp, sys

TOKEN = re.compile(r"`([0-9a-f]{7,40})`")
# strand names are plain lowercase words (README.md is not a changelog)
CL_FILE = re.compile(r"^docs/changelog/([a-z0-9][a-z0-9-]*)\.md$")
# living docs with bare hex tokens (on the docs branch); the shell tools read this list (bare-docs)
BARE_DOCS = ("docs/upstream-candidates.md", "docs/upstream-relevance.md")
BARE = re.compile(r"\b[0-9a-f]{7,40}\b")
URL = r"https?://[^\s)\]>]+"
MDLINK = re.compile(r"\[[^\]\n]*\]\((" + URL + r")\)")
BAREURL = re.compile(URL)
OURS = re.compile(r"^https?://github\.com/[^/]+/zynthian-ui(?:[/#?]|$)")
OTHER_REPOS = ("zyncoder", "jalv", "nura-builds", "zynthian-webconf", "zynthian-sys", "zynthian-data")


def is_living(f):
    return bool(CL_FILE.match(f)) or f in BARE_DOCS


def git(*a, check=True):
    r = sp.run(["git", *a], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"git {' '.join(a)}: {r.stderr.strip()}")
    return r.stdout if r.returncode == 0 else None


def changelog_commits(base, top, match=CL_FILE.match):
    """[(hash, file)] of BASE..TOP, oldest first: commits that touch exactly one file, a changelog file."""
    out = git("log", "--reverse", "--format=%x00%H", "--name-only", "--no-renames", f"{base}..{top}")
    res = []
    for block in out.split("\x00")[1:]:
        lines = [l for l in block.split("\n") if l]
        if len(lines) == 2 and match(lines[1]):
            res.append((lines[0], lines[1]))
    return res


class Mapper:
    def __init__(self, base, rev):
        self.base = git("rev-parse", base).strip()
        self.inrange, self.bykey, self.cache = set(), {}, {}
        self.explicit = {}
        for path in filter(None, os.environ.get("CHANGELOG_MAP", "").split(":")):
            for line in open(path):
                p = line.split()
                if len(p) >= 2 and not line.startswith("#"):
                    self.explicit[p[0]] = p[1]
        out = git("log", "--format=%H%x00%aI%x00%ae%x00%s", f"{base}..{rev}")
        for line in out.splitlines():
            h, *key = line.split("\x00")
            self.inrange.add(h)
            self.bykey.setdefault(tuple(key), []).append(h)

    def map(self, tok):
        if tok not in self.cache:
            self.cache[tok] = self._map(tok)
        return self.cache[tok]

    def _map(self, tok):
        full = git("rev-parse", "-q", "--verify", tok + "^{commit}", check=False)
        if not full:
            return tok, "not a commit"
        full = full.strip()
        if full in self.inrange:
            return tok, "current"
        if sp.run(["git", "merge-base", "--is-ancestor", full, self.base]).returncode == 0:
            return tok, "upstream"
        if full in self.explicit:
            full = self.explicit[full]
            if full in self.inrange:
                return git("rev-parse", f"--short={len(tok)}", full).strip(), "mapped"
        key = tuple(git("log", "-1", "--format=%aI%x00%ae%x00%s", full).strip().split("\x00"))
        cand = self.bykey.get(key, [])
        if len(cand) != 1:
            return tok, f"unmapped ({len(cand)} candidates): {key[2]}"
        return git("rev-parse", f"--short={len(tok)}", cand[0]).strip(), "mapped"

    def apply(self, text, name, verbose=False):
        if os.path.basename(name) in {os.path.basename(f) for f in BARE_DOCS}:
            return self.apply_bare(text, name, verbose)
        stats = {}
        def sub(m):
            new, how = self.map(m.group(1))
            stats[how.split(" ")[0]] = stats.get(how.split(" ")[0], 0) + 1
            if how.startswith("unmapped"):
                print(f"changelog: {name}: {m.group(1)} {how}", file=sys.stderr)
            if verbose:
                print(f"  {how.split(' ')[0]:10} {m.group(1)} -> {new}")
            return f"`{new}`"
        return TOKEN.sub(sub, text), stats

    def other_repo(self, tok):
        """The sibling checkout (other repository) in which TOK names a commit, or None."""
        dirs = os.environ.get("CHANGELOG_OTHER_REPOS")
        if dirs is None:
            top = git("rev-parse", "--show-toplevel").strip()
            dirs = " ".join(os.path.join(os.path.dirname(top), r) for r in OTHER_REPOS)
        for d in dirs.split():
            if os.path.isdir(d) and sp.run(["git", "-C", d, "rev-parse", "-q", "--verify", tok + "^{commit}"],
                                           capture_output=True).returncode == 0:
                return os.path.basename(d)
        return None

    def apply_bare(self, text, name, verbose=False):
        """Map bare hex tokens (BARE_DOCS); see the module doc for what stays."""
        protected = []
        for m in MDLINK.finditer(text):
            if not OURS.match(m.group(1)):
                protected.append((m.start(), m.end()))
        for m in BAREURL.finditer(text):
            if not OURS.match(m.group(0)):
                protected.append((m.start(), m.end()))
        stats = {}
        def count(how, tok, new, note=""):
            stats[how] = stats.get(how, 0) + 1
            if verbose:
                print(f"  {how:10} {tok}{' -> ' + new if new != tok else ''}{'  ' + note if note else ''}")
        def sub(m):
            tok, a, b = m.group(0), m.start(), m.end()
            if any(s <= a < e for s, e in protected):
                count("other", tok, tok, "(link to another repository)"); return tok
            strong = (text[a - 1:a] in "[`" and text[b:b + 1] in "]`" and a > 0) or text[:a].endswith("/commit/")
            if not strong and not hexword(tok):
                return tok  # a number or a word
            new, how = self.map(tok)
            if how == "not a commit":
                repo = self.other_repo(tok)
                if repo:
                    count("other", tok, tok, f"({repo})"); return tok
                print(f"changelog: {name}: {tok} unresolved (no commit here or in a sibling repository)", file=sys.stderr)
                count("unresolved", tok, tok); return tok
            if how.startswith("unmapped"):
                print(f"changelog: {name}: {tok} {how}", file=sys.stderr)
            if how == "mapped" and not strong and not hexword(new):
                # in prose a token needs a digit and a letter to be found next time: lengthen it
                full = git("rev-parse", new + "^{commit}").strip()
                n = len(new)
                while n < len(full) and not hexword(full[:n]):
                    n += 1
                new = full[:n]
            count(how.split(" ")[0], tok, new)
            return new
        return BARE.sub(sub, text), stats


def hexword(tok):
    """a bare token in prose counts as a hash only with both a digit and a letter"""
    return bool(re.search(r"\d", tok) and re.search(r"[a-f]", tok))


def subject(h):
    return git("log", "-1", "--format=%s", h).strip()


def add_entry(text, title, hashes, date=None):
    """Insert '## DATE: TITLE' with one line per commit above the first entry (newest first)."""
    date = date or datetime.date.today().isoformat()
    body = "".join(f"- `{git('rev-parse', '--short=9', h).strip()}` {subject(h)}\n" for h in hashes)
    entry = f"## {date}: {title}\n\n" + (body + "\n" if body else "")
    m = re.search(r"^## ", text, re.M)
    if m:
        return text[:m.start()] + entry + text[m.start():]
    return text.rstrip("\n") + "\n\n" + entry.rstrip("\n") + "\n"


def opt(args, name, default):
    if name in args:
        i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
    return default


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd = args.pop(0)
    base = opt(args, "--base", "origin/tomita")
    if cmd in ("list", "living"):
        for h, f in changelog_commits(base, args[0] if args else "HEAD",
                                      CL_FILE.match if cmd == "list" else is_living):
            print(h, f)
    elif cmd == "rehash":
        mapper = Mapper(base, opt(args, "--rev", "HEAD"))
        verbose = "-v" in args
        for f in [a for a in args if a != "-v"]:
            text = open(f).read()
            new, stats = mapper.apply(text, f, verbose)
            if new != text:
                open(f, "w").write(new)
            print(f"{f}: {stats}")
    elif cmd == "bare-docs":
        print("\n".join(BARE_DOCS))
    elif cmd == "entry":
        f, title, *hashes = args
        text = open(f).read()
        open(f, "w").write(add_entry(text, title, hashes))
    elif cmd == "amend":
        files = git("diff-tree", "--no-commit-id", "--name-only", "-r", "--no-renames", "HEAD").split()
        if len(files) != 1 or not is_living(files[0]):
            return
        f = files[0]; name = CL_FILE.match(f).group(1) if CL_FILE.match(f) else None
        text = open(f).read(); new = text
        entries = os.environ.get("CHANGELOG_ENTRIES")
        if name and entries and os.path.exists(entries):
            for line in open(entries):
                parts = line.rstrip("\n").split("\t")
                if parts[0] == name:
                    new = add_entry(new, parts[1], parts[2].split() if len(parts) > 2 else [])
        new, stats = Mapper(base, "HEAD").apply(new, f)
        if new != text:
            open(f, "w").write(new)
            git("add", f)
            git("commit", "-q", "--amend", "--no-edit", "--no-verify")
            print(f"changelog: {f} updated {stats}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
