# tools/ease: the fork's history and rebase tools

Tools for keeping this fork's history (main as a linear stack of strands on `origin/tomita`, dev
on top of it) and for rebasing it onto upstream. They belong to the fork, not to zynthian: the
whole directory can be removed when the fork is no longer kept this way. Nothing here depends on
a particular machine; everything runs in the repository (any worktree), reads git, and is
standard-library Python 3.11+ or POSIX sh. The procedure they serve:
[docs/rebasing-onto-upstream.md](../../docs/rebasing-onto-upstream.md) (Strands, Changelogs),
[docs/changelog/README.md](../../docs/changelog/README.md).

The shell tools run the Python ones with `$EASE_PYTHON` (default `uv run --no-project -q python3`
when uv is installed, else `python3`).

| Tool | What |
|---|---|
| `strand-check.sh BASE TOP [STRAND...]` | checks the stack: linear, no empty commits, markers stacked in order, each code strand ending with its changelog commit, changelog commits touching only their file, the snapshots equal to their branch commits' changes. Read-only. |
| `strand-place.sh [-m TITLE \| -n] [-b BASE] STRAND COMMIT...` | moves commits from the top of main (or main + commits) to the end of a strand, before its changelog commit (devtools, docs: appends them to the branch), adds a changelog entry, remaps the living docs' hashes, checks the tree changed only in the living docs. Rewrites history. |
| `strand-changelog.sh [-b BASE] [-e STRAND=TITLE [-c COMMIT...]]...` | after any other rewrite (upstream rebase, fixup, reword): remaps the hashes in the changelogs and the bare-hash docs, adds entries. Rewrites history. |
| `changelog.py list \| living \| rehash \| amend \| bare-docs \| entry` | the living doc commits (changelogs, `BARE_DOCS`) and the hash mapper the tools above use. `CHANGELOG_MAP` (many-to-one map after a squash), `CHANGELOG_OTHER_REPOS` (sibling checkouts whose hashes are left alone; default the `OTHER_REPOS` next to this repository). |
| `snapshots.py model \| check \| devtools \| docs \| refresh \| changelog \| snapshot` | the snapshot strands (strand/devtools at main's bottom, strand/docs at its top): makes, checks, appends to the branches. Called by the three shell tools. |
| `refactor_report.py [RANGE] \| --lost-upstream OLD NEW BRANCH` | which definitions moved where in a series (per commit, AST-matched); after a rebase, upstream changes lost in code our commits moved. Read-only. Text, `--html -o FILE`, `--tui` (needs textual). |
| `hashrows.py FILE` | resolves zdiff3 conflicts in a working-tree file where ours differs from base only by remapped commit hashes (living docs during a rebase): ours minus the lines the commit removed (hashes normalised) plus the lines it added. Edits FILE. |

## refactor_report.py

```sh
tools/ease/refactor_report.py [-C REPO] [RANGE]          # text (ANSI on a terminal), side by side
tools/ease/refactor_report.py RANGE --html -o report.html
tools/ease/refactor_report.py --lost-upstream OLD_BASE NEW_BASE BRANCH [--html -o lost.html]
```

RANGE: `A..B`, a branch (against its upstream; default `HEAD`), or one commit; `--squash` treats
it as one diff. `--no-diffs`, `--bodies`, `--all`, `--context N`, `--threshold`, `--exclude GLOB`,
`--strip` (attribute prefixes stripped before comparing; default `self.zyngui`, `self`, `cls`),
`--delta`, `--no-blame`. Review kinds: removed, inlined, new, extracted, moved+changed, changed,
wrapper, moved, unchanged. `--lost-upstream` states per upstream line: lost, partly lost,
reverted, re-added, changed, arrived, kept / format. OLD_BASE must be the base the branch had
before the rebase in question (a loss in an earlier rebase isn't visible from a later range).
