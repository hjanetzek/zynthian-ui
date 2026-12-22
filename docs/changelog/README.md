# Strand changelogs

`main` is one linear series on origin/tomita, ordered in feature strands, each marked by a local
branch `strand/<name>` ([rebasing-onto-upstream.md](../rebasing-onto-upstream.md), "Strands").
devtools (the first) and docs (the last) are snapshot strands: one commit each, made from the
branches `devtools` and `docs`, which keep the history and are never rewritten.
Each strand has a changelog here: what the strand changes for a reader, user-visible and
developer-visible, as dated entries, newest first.

| File | Strand (in the order of the stack) |
|---|---|
| [devtools.md](devtools.md) | developer tools (branch `devtools`, snapshot at main's bottom) |
| [upstream.md](upstream.md) | fixes for upstream (pull request zynthian/zynthian-ui#617) |
| [port.md](port.md) | zynthian outside ZynthianOS: paths, desktop mode, PipeWire |
| [tkabs.md](tkabs.md) | toolkit-independent UI logic |
| [loadopt.md](loadopt.md) | load and start-up time |
| [qt.md](qt.md) | the Qt Quick UI |
| [ctrldev.md](ctrldev.md) | controller drivers, the DrivenByMoss drivers and their grid and Qt parts |
| [anton.md](anton.md) | the Lua Sources engine |
| [docs.md](docs.md) | shared docs and plans (branch `docs`, snapshot at main's top) |
| [tkfix.md](tkfix.md) | retired strand: Tk UI improvements (branch `archive/tkfix-2026-11-28`) |

## One living commit per file (code strands); append-only on devtools and docs

In a code strand each file is changed by exactly one commit, the strand's **changelog commit**
(subject `changelog: <name>`). It is the strand's last commit, so the marker points at it, and it
touches only its file: it never conflicts with code, and a rebase with `--update-refs` keeps it
last. New entries are added by amending that commit, not by new commits.

devtools.md (branch devtools) and docs.md, upstream.md, tkfix.md, `../upstream-candidates.md` and
`../upstream-relevance.md` (branch docs) are **append-only** since 2026-12-15: entries and hash remaps are new commits on the
branch; main gets them with its snapshot. Strand upstream is offered upstream as it is, so its
changelog is on the docs branch (the pull request's description is the upstream-facing summary);
so is a retired strand's file (tkfix.md).

## Entries

```
## 2026-11-21: what changed, in a few words

- `0123abcd9` the commit's subject
- notes, and where relevant the doc to read: [qt-theming.md](../qt-theming.md)
```

- A heading per entry, `## YYYY-MM-DD: title`, newest first; several entries per day are fine.
- Commits as hashes **in backticks** (9 characters): the tools remap only those. Group by topic;
  a summary entry names the key commits, not every one.
- Entries reference commits of their own strand or below, never above (the remap runs at the
  changelog commit, when everything below it is final).
- Upstream commits (ancestors of origin/tomita) may be named too; they are never remapped.

## Strand PRs

`tools/push-strands.sh` (in this repository) pushes the markers to the fork as draft pull requests,
one per strand onto the strand below it, and sets each PR's body from the strand's changelog file
plus its commit list ([rebasing-onto-upstream.md](../rebasing-onto-upstream.md), "Strand PRs").
The header line `# Changelog: <name>, what` gives the PR title "strand <name>: what"; relative
links in the file become links to the fork.

## Tools

In zynthian-stuff `tools/history-reorder/` (not in this repository):

- `strand-place.sh [-m TITLE | -n] STRAND COMMIT...` moves commits from the top of main to the end
  of the strand, before its changelog commit (devtools, docs: appends them to the branch), and
  adds an entry (today, TITLE or the first subject, one line per commit) to the strand's
  changelog. It remaps the hashes in every changelog commit it rewrites and on the docs branch
  (a new commit there), makes the docs snapshot again, and checks that the tree changed only in
  the living docs (`docs/changelog/`, `docs/upstream-candidates.md`, `docs/upstream-relevance.md`).
  Edit the entry later by amending the changelog commit (`git rebase -i`, `edit` it, or a fixup).
- `strand-changelog.sh [-e STRAND=TITLE [-c COMMIT...]]...` after any other rewrite of main (an
  upstream rebase, a fixup, a reword): remaps the hashes in all changelog files and in the
  bare-hash docs, and adds entries (on the docs branch as a new commit). After a
  squash `CHANGELOG_MAP=<file of "OLD NEW" lines>` gives the many-to-one map.
- `changelog.py rehash [-v] FILE...` remaps the hashes in a working-tree file (e.g. while editing
  a changelog by hand); `changelog.py list` lists the changelog commits, `living` also the
  bare-hash docs' commits; `bare-docs` prints the bare-hash docs (the list the shell tools use).
- `strand-check.sh` checks that every code strand except upstream ends with its changelog commit,
  that changelog commits touch only their file, that each code strand's file has exactly one
  commit, and that the snapshots equal their branch commits' changes.

The remap maps an old commit to the current one with the same author date, author email and
subject (rebases keep them), so it works for placements and upstream rebases alike.

The bare-hash docs, `docs/upstream-candidates.md` and `docs/upstream-relevance.md` (branch docs,
append-only; `BARE_DOCS` in changelog.py), get the same remap, but for bare hex tokens: commit
links (text and target), backticked hashes and hashes in prose. It leaves alone upstream commits, links to other
repositories (zyncoder, jalv, nura-builds, ...), hashes that aren't commits of zynthian-ui, and
in prose hex without both a digit and a letter (so a hash in prose that would map to all digits
or all letters is written longer, to the first length with both). This replaced the one-off `uc-rehash.py` (a CSV
map from the strand reorder), which is gone.
