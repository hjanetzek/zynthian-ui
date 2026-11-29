# Rebase of main onto origin/tomita 93399851, with strand 01 reordered (2026-11-29, evening)

`main` 03a9b76cd (tomita e5403431f + 8 strands) plus the jackd test-harness commits of branch
`jackd-fix` (bf4660e95, caa2b3f30 and a fixup of "docs: upstream candidates") rebased onto
`origin/tomita` 93399851b: 3 upstream commits, 5 files, +86/−33
(docs/upstream-tomita-changes-2026-11-29b.md). Basis: docs/rebase-onto-tomita-2026-11-29.md.
Procedure: docs/rebasing-onto-upstream.md, on the branch `order-2026-11-29` in its own worktree
(`zynthian-ui-order`). Backup tag: `backup/main-pre-order-2026-11-29` = 03a9b76cd.

In the same run strand 01 was reordered by the age of the upstream code each fix touches, newest
first ([Strands](rebasing-onto-upstream.md#strands), "Order inside 01"); the dated table and the
todo editor are in zynthian-stuff `history/strand01-order-2026-11-29.md`.

## Steps

1. The fixup squashed into the living "docs: upstream candidates" commit
   (`git rebase -i --autosquash --update-refs`; tree unchanged).
2. `git -c rerere.enabled=false rebase -i --update-refs origin/tomita` with
   `strand01-order-todo_edit.py` as the sequence editor: 73 picks in 01 ordered (the two jackd
   commits moved in from above strand 10, to positions 9 and 10), the whole series rebased onto
   93399851 in the same run.
3. The new upstream commits' impact (below), the lost-upstream check, a Qt follow-up in 07.
4. Changelogs: `strand-changelog.sh -b origin/tomita` with entries for 01 (the order, the two
   jackd commits) and 05 (the conflict); 07's entry came with `strand-place.sh` (the Qt commit);
   the upstream candidates' two new rows remapped.

## Conflicts, by strand

One, resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 05 | zyngui: websocket server and feedback streams in a toolkit-independent mixin | `zynthian_gui.py`: upstream 533cbae3 added the `"power_save"` stream and `power_save_feedback()` in the code the commit moves to `zyngui/zynthian_websocket.py` | the commit's side in both hunks (hunk by hunk: `git checkout --theirs` of the whole file would also drop upstream's non-conflicting `power_save_feedback()` call in the control loop); the stream, `power_save_sent` and `power_save_feedback()` ported into the mixin |

Strand 01 applied without a conflict in the new order on 93399851, as in the trial on e5403431.
No commit dropped (588 before, 589 after: the Qt commit below).

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream e5403431f 93399851b <top>`: 0 lost, 0 partly lost, 0 changed,
0 reverted, 0 re-added; 3 hunks arrived (533cbae3's stream, `power_save_sent` and
`power_save_feedback()` in `zyngui/zynthian_websocket.py`, the port above), 8 kept at their place,
1 format-only (690698b4's docstring).

## Qt UI

- 690698b4 (Organelle deadlock): not needed. The Qt Organelle view
  (`zynqt/models/organelle.py`) gets the OSC messages in the engine's OSC thread and hands them
  to the GUI thread by a queued signal; that thread makes no UI calls and takes no lock.
- 533cbae3 (`"power_save"` feedback): the Qt UI uses the same websocket mixin, so it has the stream;
  its power save tick (`ZynUI._power_save_tick`) now calls `power_save_feedback()` after
  `power_save_check()`, as zynthian_gui's control loop: 07 "qt: "power_save" websocket feedback
  from the power save tick (upstream 533cbae3)", test in `tests/unit/test_qt_websocket.py`.
- 93399851 (LED state in power save): the Qt keypad LEDs have no power save mode; open, in the
  issues log.

## Checks

- `strand-check.sh` over origin/tomita..top: ok (01: 73 commits; 03: 46; 05: 53; 06: 31; 07: 286;
  08: 14; 09: 47; 10: 39 at the time of the check, before this notes commit).
- No Claude-Session lines in 01; 01's subjects in the order of the list.
- `ruff check --select F` (by file, rule and message) against main 03a9b76cd: 722 and 722, nothing new.
- Outside `docs/changelog/` and `docs/upstream-candidates.md`, the tree differs from the
  pre-rebase top only by the three upstream commits, the port into the mixin and the Qt commit.
- Tests in a test VM of its own (`/mnt/ssd860/qemu/order-test`, port 2268, deleted afterwards):
  `run all` at the top (before this notes commit; docs only after it): default 1603 passed, 42
  skipped, 30 xfailed; gui 1607 passed, 38 skipped, 30 xfailed; native 375 passed, 17 xfailed.
  `run default` at the 01 top: 1135 passed, 6 skipped, 30 xfailed.
- Qt Organelle check in a compare VM: skipped (690698b4 changes only the Tk widget's canvas
  refresh; the Qt view doesn't share that code).
