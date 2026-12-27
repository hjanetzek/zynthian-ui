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
| `conflict_map.py OLD_BASE NEW_BASE [OUR_TIP]` | for an upstream range: which of our commits (strand, feature) touch each upstream hunk, the inverse per strand, a conflict forecast per commit (`git merge-tree`), where moved code went. Read-only. See below. |
| `nura-test-build.sh [TARGET] [--ui REF] [--zyncoder REF] [--anton REF] [--clapjack REF] [--channel CH]` | not a history tool: builds Nura packages of zynthian-ui, zyncoder, anton-ctrl and clapjack from pushed commits in nura-builds CI (`packages.yml`, testing names by default, the target's channel (edge or v26.12, from its apk repositories) unless `--channel`, nothing published), downloads the run's artifact and installs it on a Nura device or VM (`-H`, `--vm`, …), recording the versions before; `--rollback` reinstalls them, `--no-install`, `--run RUN_ID`. Needs `gh`. |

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

## conflict_map.py

Before a rebase onto upstream (or during one, for a conflict hunk): which of our commits the
upstream range runs into.

```sh
tools/ease/conflict_map.py OLD_BASE NEW_BASE [OUR_TIP]        # Markdown; OUR_TIP default main
tools/ease/conflict_map.py OLD_BASE NEW_BASE main --json -o map.json   # or --html
tools/ease/conflict_map.py OLD_BASE NEW_BASE main --hunk zyngui/zynthian_gui.py:240-300 [--at REV]
tools/ease/conflict_map.py OLD_BASE NEW_BASE main --strand upstream=87d62db6d --strand port=4be74f89b ...
```

- **Common state: OLD_BASE's lines.** Each side's net diff `git diff -U0 OLD_BASE END` gives the
  changed spans (deleted lines; insertions at their gap; a replacement over the span it
  replaces), `git blame OLD_BASE..END` attributes the inserted lines to commits and `git blame
  --reverse` the deleted ones (the commit after the last one that still had the line; through a
  merge, the one commit of the other side that changed the file). Spans that overlap or touch
  are conflict-prone (what git's merge sees), `--near N` (default 10) lines apart is "near".
- **Upstream commits**: per hunk (file, OLD and NEW lines), our commits with their distance and
  strand (`strand/*` markers in the range, or `--strand NAME=REV`, bottom to top; commits above
  the last strand get their feature from the `feature/*` markers, or `--feature NAME=REV`), and
  the moved-code column; then the upstream commits with no change of ours nearby.
- **By strand / feature**: the upstream commits hitting each, with counts and our commits.
- **Forecast**: `git merge-tree --write-tree --merge-base OLD_BASE NEW_BASE C` for each of our
  commits C that touches a file both sides changed (cumulative: the state the rebase reaches
  there), in a temporary object directory (the repository isn't written). A conflict hunk is
  reported at the first commit where it appears, and again at a later commit that itself touches
  the same lines ("again": in a rebase each of them conflicts unless the earlier resolution made
  room). `--tips`: one merge per strand tip (faster; repeats not seen).
- **Moved code** (Python): an upstream hunk in lines one of our commits deleted is looked up in
  that commit's definition moves (refactor_report.py's matching, by the enclosing definition's
  name): where it went and its lines at OUR_TIP, i.e. where the upstream change has to be ported.
- **`--hunk FILE:START-END`**: the same for one range, with the lines in `--at REV` (default
  NEW_BASE; any revision, mapped to OLD_BASE by its diff).

Not seen: changes a later commit of the same side rewrote completely (only the surviving
attribution counts), moves outside Python definitions or changed in place (code extracted from
a function that stays), semantic dependencies (an upstream API change our code relies on without
touching its lines). Read the upstream commits "without contact" that share files with us.

**Tried on the rebase of 2026-12-22** (main 858917702 from tomita 9c0ac5597 onto 87fb8b091: 36
upstream commits, 215 of ours, 22 files changed by both; 7 s, the forecast 62 merges in 3 s;
`--tips` 4 s). All 13 git conflict hunks (11 commits, strands upstream … ctrldev) were forecast
at the commit where they came up, with the upstream commit that caused them; 2 of them only as
"again" (a second commit at the same insertion point: d520195e6 after bc1fe922d, 636781f5b after
eacb3e686), which `--tips` doesn't see. False positives: 2, both "again" rows (40e53a446 in
jalv's imports; 53a52fa0c in test_state_manager.py, which did conflict later in that day's
placement). The moved column pointed to where two upstream changes had to be ported
(`toggle_snapshot_mixer_settings` → zynthian_admin_settings.py, 9db46e204 → the websocket mixin
zynthian_websocket.py). Not seen, as expected: the semantic follow-ups (the Qt keypad LEDs still
using the removed `wsled_state_changed` poller, the mixin's 3600 s accept poll at exit, the new
EDIT_PAD CUIA, listed only as "without contact" in a shared file) and a lost change in code
extracted from a function that stays (6367048de; `refactor_report.py --lost-upstream` finds it).
