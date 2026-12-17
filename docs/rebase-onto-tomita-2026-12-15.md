# Squash and rebase of main onto origin/tomita 1c11b55a (2026-12-15)

`main` 462d27189 (tomita c615f57d6 + 849 commits in 9 strands) squashed into PR-like chunks,
devtools and docs turned into snapshot strands of branches that keep their history, then rebased
onto `origin/tomita` 1c11b55a4: 18 upstream commits, 17 files, +574/−35
(docs/upstream-tomita-changes-2026-12-15.md). The plan and its simulation are in zynthian-stuff
`results/2026-12-15-squash-plan/` (PLAN.md, sim/, exec/, the old → new map
`squash-2026-12-15-map.txt`, the issues log). Rules: rebasing-onto-upstream.md "Strands".

Backups (tags in the backup repository, not here): `orig/<strand>-2026-12-15` for every old
marker (upstream port tkabs loadopt devtools qt ctrldev anton docs), `orig/main-2026-12-15`
(462d27189) and `orig/dev-2026-12-15` (5b2fc88c3). A bisect at commit level runs there.

## The squash (on c615f57d6)

Built with plumbing (exec/build.py: merge-tree and commit-tree, the chunk texts in exec/chunks.py).
Before the rebase, with devtools and docs merged in, the new tree was **equal to the old main's**
(`tree == tree(462d27189)`).

| Strand | Before | After |
|---|---:|---:|
| devtools | 83 (strand above loadopt) | 1 snapshot commit at the bottom; the branch `devtools` has 85 (− the test harness fix, + the qemu split commit, + 2 of this day) |
| upstream | 89 | 90 (not squashed; + the test harness fix from devtools) |
| port | 54 | 5 |
| tkabs | 63 | 5 |
| loadopt | 33 | 4 |
| qt | 448 | 16 (15 phases; the daw layout chunk has 54 commits, over the cap, as decided) |
| ctrldev | 14 | 3 |
| anton | 20 | 3 |
| docs | 45 | 1 snapshot commit at the top; the branch `docs` has 49 (+ 4 of this day, these notes included) |

Chunk messages: subject, a description, the fixups folded in, the cross-chunk fixups that stay in
the chunk with their origin, and the list of the original commits (hash, subject) with the
backup tag. Author: the user, with the author date of the chunk's newest commit. The changelog
commits stay separate at the code strands' tops.

Moves by file (devtools and docs must not touch code strand files and vice versa):

- `5e23753c5` (tests: children of the private jackd keep LD_LIBRARY_PATH) from devtools to
  strand upstream, right after `574cec55d` (the zynmixer fix that adds test_exit.py);
- `acebf21c7`'s `desktop/setup_desktop.sh` hunk to port's desktop chunk;
- `e6a5d45e8`'s `docs/qemu-testing.md` and `tools/qemu_setup.sh` hunks to a devtools commit
  ("qemu_setup.sh, qemu-testing.md: uniwidgets.hook ...");
- the `docs/qt-cuia-plan.md` hunk of `4a5127406` and the `docs/ui-reimplementation-plan.md` hunk
  of `7eda1696b` to qt's "developer tools, CUIA plan" chunk.

## The rebase

1. The code strands (126 commits) with `git rebase --update-refs origin/tomita` in a scratch
   worktree; the branches devtools and docs rebased once onto 1c11b55a4 (their creation, no
   conflicts).
2. The devtools snapshot on 1c11b55a4 (`snapshots.py snapshot devtools`), the code strands onto
   it (`git rebase --update-refs --onto <snapshot> origin/tomita`, no conflicts; `tests.yml` at
   `strand/qt` is the old main's), the docs snapshot on the code top.

One conflict, in step 1:

| Strand | Chunk | Conflict | Resolution |
|---|---|---|---|
| port | "Port: configurable directories, desktop mode, data on other systems" | `tests/unit/test_zynconf.py`: upstream's #633 tests (atomic save) and our wiring-profile tests appended at the end of the file | both (rerere had the resolution of the dev pick of #633) |

Nothing of strand upstream was dropped: tomita took none of its fixes. The upstream picks on dev
(`ec26c254e` #633, `2f085bae6` #632, cherry-picked with -x) were dropped when dev was moved:
both are in tomita (a9ab19f23, 69a36279d).

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream c615f57d6 origin/tomita <code top>`: 0 lost, 0 partly lost,
0 reverted, 0 changed, 28 hunks kept at their place. `lostcheck.sh`: nothing missing.

## Changelogs

The code strands' changelog commits: `strand-changelog.sh` with `CHANGELOG_MAP` (the many-to-one
map of the squash) and an entry per strand ("squashed: N commits into M chunks ..., rebased onto
tomita 1c11b55a4 ..."), remapped again after step 2. The older entries keep their subjects; their
hashes now name the chunk each commit went into. devtools.md (branch devtools) and docs.md,
upstream.md, tkfix.md, upstream-candidates.md (branch docs): remapped by new commits on the
branches, with entries; append-only from now on. Unmapped as before: 13 hashes in tkfix.md (the
archived strand), 19 in upstream-candidates.md (commits no main has had for earlier rewrites).

## dev

dev (5b2fc88c3, main + 79 commits) moved onto the new main: 77 commits (the two picks dropped).
Four conflicts, all in `docs/upstream-candidates.md` (rows added next to rows whose hashes were
remapped): each resolved as the commit's own version of the file with its hashes remapped. The
new dev differs from the old one only by tomita's changes, the remapped hashes and this day's docs
and tools changes.

## Tests

In an Arch test VM (`tools/test_vm.sh run all`):

| Tree | default | gui | native |
|---|---|---|---|
| new main | 2291 passed, 5 skipped, 30 xfailed | 2294 passed, 1 failed (test_player.py), 1 skipped | 395 passed, 17 xfailed |
| new dev | 2522 passed, 2 failed (test_player.py) | 2527 passed, 1 failed (test_player.py) | 402 passed, 17 xfailed |

The failures are all in `tests/native/zynaudioplayer/test_player.py` (the known flake: playback
positions within 0.12 s after a start): on rerun the file fails or passes at random, on the old
main 462d27189 too (28 passed, then 1 failed, in the same VM). The merged-branch variant of the
same code tree (tested first) passed main completely. The Qt UI of the new dev starts in an Arch
overlay VM (`sync_ui.sh --vm`, mixer shown, no traceback).

## Tools

zynthian-stuff `tools/history-reorder/`: `snapshots.py` (new) makes and checks the snapshots and
appends to the branches; `strand-place.sh` (also `devtools` and `docs` as targets) and
`strand-changelog.sh` use it; `strand-check.sh` exempts the snapshots from the changelog rules and
checks them; `changelog.py` reads `CHANGELOG_MAP`. This repository: `tools/push-strands.sh` also
pushes the branches devtools and docs (fast-forward only) and names the branch commit in the
snapshot strands' PRs.
