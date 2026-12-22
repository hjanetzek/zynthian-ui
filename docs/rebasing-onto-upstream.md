# Rebasing onto upstream (origin/tomita)

How to rebase `main` (the Qt port's branch) onto upstream zynthian-ui, and the checks after it. The
notes of each rebase go into their own file (`docs/rebase-onto-tomita-<date>.md`, with
`docs/upstream-tomita-changes-<date>.md` for what upstream changed).

## Procedure

1. `git fetch origin`; note the old base (`git merge-base main origin/tomita`) and the new one
   (`origin/tomita`). Check that every earlier rebase attempt's resolutions are in `main`. Work on a new branch in its own worktree, never on `main` directly; keep the
   pre-rebase state as a backup **tag** (`git tag backup/main-<date> main`): a backup *branch*
   at a commit of the rebased range would be moved along by `--update-refs` (see [Strands](#strands)).
   Before rebasing, `tools/ease/conflict_map.py OLD_BASE NEW_BASE main` forecasts the conflicts
   (`git merge-tree` per commit, nothing checked out: the commit and strand where each comes up)
   and lists per upstream commit our commits touching the same lines, and where code we moved
   went; `--hunk FILE:START-END` does it for one conflict hunk during the rebase
   ([tools/ease/README.md](../tools/ease/README.md)). Semantic follow-ups (an upstream API our
   code uses without sharing lines) it doesn't see: read the upstream commits it lists without contact.
2. A new devtools snapshot on the new base, then the code strands onto it, then a new docs
   snapshot (see [Strands](#strands), "Snapshot strands"): `S=$(snapshots.py snapshot devtools
   origin/tomita)`, `git rebase --update-refs --onto $S strand/devtools strand/anton` on a branch
   at `strand/anton` (the repository has `rerere.enabled=true` and `merge.conflictStyle=zdiff3`;
   the code markers move along; a devtools update commit below the docs snapshot is not part of
   it, it is folded into the new bottom snapshot), `git branch -f strand/devtools $S`, then
   `snapshots.py snapshot docs strand/anton` as the new main and `strand/docs`. Record every conflict and its
   resolution in the dated notes, by strand. Then check the stack with `strand-check.sh`.
   The changelog commits stay at the strands' ends (they touch only their files, a rebase keeps
   the order); their hashes are now stale. Bring them up to date and add an entry to each strand
   the rebase affected (conflicts, commits dropped because upstream took them):
   `strand-changelog.sh -e "strand/tkabs=rebased onto tomita <hash>: conflicts in …, see
   rebase-onto-tomita-<date>.md" -e …` (see [Changelogs](#changelogs)). Unmapped hashes it
   reports are commits that were dropped: say so in the entry.
3. **Check for upstream changes lost in moved code** (below). Git's conflicts don't cover this case.
4. Run the test suite in the test VM (`tools/test_vm.sh sync && tools/test_vm.sh run all`,
   docs/test-vm.md), never on the host; also at the top of each strand that had conflicts. Then the Qt UI in a compare VM and this repository's Tk UI in
   the Tk VM (docs/qemu-testing.md).
5. The user decides about replacing `main` (force push); no push while CI runs.

### Upstream picks between rebases

New upstream commits (fixes we need now, our own PRs merged upstream) can be taken into `dev`
without a full rebase: `git cherry-pick -x <upstream commit>` — the `-x` trailer
`(cherry picked from commit <sha>)` marks the commit as an **upstream pick**. A placement puts
picks at the bottom of strand upstream (right above the base, in upstream's order). At the next
rebase onto tomita they go away: a pick that applied unchanged is skipped by `git rebase` (the
same patch is in the new base); a pick that needed a conflict resolution (e.g. tests of ours in
the same file) is dropped by hand — list the picks whose source is in the new base with
`git log --grep='cherry picked from commit' main` and check each sha with
`git merge-base --is-ancestor <sha> origin/tomita`. Keep the resolution's own lines (our tests):
if they belong to one of our commits, move them there before dropping the pick.

## Upstream changes lost in moved code

Many of our commits move logic out of a Tk screen or widget (`zyngui/zynthian_gui_*.py`,
`zyngui/zynthian_widget_*.py`) into a toolkit-independent module that both UIs use. If upstream changes
the Tk code that such a commit moves, the rebase usually applies cleanly: our commit deletes the code
from the Tk file, upstream's change goes with it, and the module keeps the old version. Nothing
conflicts, the upstream change is just gone, in both UIs.

This happened in the rebase of about 2026-11-07 that main came from (recorded in
`docs/rebase-onto-tomita-2026-11-15.md`, "Upstream changes lost in moved code"): upstream's envelope
curves (efb40f48) and the routing to all-channel MIDI chains (be13d828) were lost that way. An
earlier attempt had ported both, but main was rebased separately. So also: when there are several
rebase attempts, carry the resolutions over (or build main from the documented one).

The check, after every rebase:

1. List the upstream commits in `OLD_BASE..NEW_BASE` that touch files our series changes:
   `git log --oneline OLD_BASE..NEW_BASE -- $(git diff --name-only NEW_BASE main)`.
2. For each one, check whether our series deletes or moves the lines it added or changed. The report
   tool does this: `tools/ease/refactor_report.py --lost-upstream OLD_BASE NEW_BASE main` lists,
   for each upstream hunk in code that our commits remove, whether its added lines (normalised)
   reappear anywhere in the rebased tree.
3. Port each lost change into the module that now holds the code, with a regression test, and note
   it in the dated rebase notes.

## Strands

`main` is one linear series on top of `origin/tomita`, ordered in feature strands (since
2026-11-19). Each code strand's last commit is its changelog commit (since 2026-11-20, see
[Changelogs](#changelogs)) and is marked by a local branch. devtools and docs are **snapshot
strands** (since 2026-12-15): one commit each, at the bottom and at the top:

| Marker | What |
|---|---|
| `strand/devtools` | snapshot of the branch `devtools`: `tools/` (test VM, QEMU, sync, profiling, screenshots), its docs (qemu-testing, test-vm, performance-measurement), the fork's CI jobs; right on tomita, so every strand (and its CI) has them |
| `strand/upstream` | self-contained fixes for upstream (zynmixer, zynseq, snapshots, engines, xfail drops); applies directly on tomita |
| `strand/port` | the non-ZynthianOS port: `zynthian_paths`, desktop mode, `desktop/`, PipeWire, read-only data, OSC status query |
| `strand/tkabs` | the toolkit-independent UI-logic modules (`zyngui/zynthian_*_data.py`, …) and the Tk screens using them |
| `strand/loadopt` | load and start-up time: jalv -B, lazy imports and lilv, LV2 caches, stop timeouts, engine output drain; LV2 plugin state in snapshots (built on its lazy lilv world and jalv changes) |
| `strand/qt` | the Qt Quick UI: `zynqt/`, `zynthian_qt_main.py`, Qt tests, the Qt docs (`qt-*.md`, `qt-port-plan.md`) |
| `strand/ctrldev` | controller drivers: user driver folders, `ZYNTHIAN_CTRLDEV_PATH`, HID drivers; the DrivenByMoss (DBM) drivers (`zyngine/ctrldev/dbm_zynthian/`, `zynthian_ctrldev_*dbm*`, `tests/dbm/`, `docs/dbm/`; need DrivenByMoss) and their parts on chain control's grid and the Qt UI (host pages, controller views); needs 05 and 07 |
| `strand/anton` | the Lua Sources engine: `zyngine/zynthian_engine_anton.py`, its runtime, `zynlibs/anton/`, the renderer of its Lua widgets (`zynqt/anton_widget.py`, `AntonWidget*.qml`), its port map and Outputs, `tools/sync_anton.sh`, anton-engine.md; the Grid layout, its layout rules (with their fixture tool and test) and widget cells and modulation are general chain control in 07; needs 07 |
| `strand/docs` | snapshot of the branch `docs` (main's top): the shared logs and plans, upstream-candidates and upstream-relevance, rebase notes, architecture, plans (docs of one strand are in that strand); upstream's and tkfix's changelogs |

**Snapshot strands** (since 2026-12-15). The branches `devtools` and `docs` keep the full history
and are **never rewritten**: new commits only, also for their changelogs and
the bare-hash living docs upstream-candidates.md and upstream-relevance.md (append-only). main has each as one commit: "devtools: snapshot of the
devtools branch" right on tomita (`strand/devtools`) and "docs: snapshot of the docs branch" at
the top (`strand/docs`); the message names the branch commit (`devtools@<hash>`,
`docs@<hash>`), and the commit's changes are that branch commit's changes since its tomita base
(`tools/ease/snapshots.py` makes them, `strand-check.sh` verifies
them). The branches can sit on an older tomita.

- **devtools between rebases.** Tools commits are made on dev as before. When main needs them
  before the next rebase, `strand-place.sh devtools COMMIT...` appends them to the branch
  devtools (and an entry to devtools.md there) and puts one commit "devtools: update to
  devtools@<hash>" (the branch's changes since the bottom snapshot) right below the docs
  snapshot, replacing an earlier update commit: only main's top is rewritten. At the next
  rebase onto tomita the update is folded into a new bottom snapshot.
- **docs.** `strand-place.sh docs COMMIT...` appends to the branch docs and makes the docs
  snapshot again. After any rewrite of the code strands, the docs branch's hashes
  (upstream-candidates.md, upstream-relevance.md, upstream.md, docs.md, tkfix.md) are remapped
  by one new commit there and the docs snapshot is made again (strand-place.sh and
  strand-changelog.sh do it).
- **Living docs**, whose commit hashes the tools keep current: the changelogs
  (`docs/changelog/<name>.md`, hashes in backticks) and the bare-hash docs
  `docs/upstream-candidates.md` and `docs/upstream-relevance.md` (hashes as bare tokens; the
  list is `BARE_DOCS` in `tools/ease/changelog.py`, `changelog.py
  bare-docs`, which the shell tools read). upstream-relevance.md, the triage of strand
  upstream's fixes for upstream, lives on the docs branch next to upstream-candidates.md: it is
  about strand upstream, whose changelog is on the docs branch too, and strand upstream has no
  living commit of its own. A new living doc is added to that list, and placed into docs like
  any docs commit.
- Nothing in the code strands may change a file of devtools or docs (they would conflict with
  the next snapshot): a commit that does is split by file.
- The fork has the branches too (`tools/push-strands.sh` pushes them, fast-forward only), so
  the snapshots' hashes resolve there.

**Squashed** (2026-12-15): the code strands were squashed into PR-like chunks (cap about 50
commits each); the fine history is kept at the tags `orig/<strand>-2026-12-15` (and
`orig/main-2026-12-15`, `orig/dev-2026-12-15`) in the backup repository, the map old → new in
zynthian-stuff `results/2026-12-15-squash-plan/`. The rules for later squashes:

- **qt** is squashed linearly by phases: the commit order is kept, the cuts fall where the
  subject of the work changes (it can't be reordered into features).
- **port, tkabs, loadopt, ctrldev, anton**: topic chunks; a commit moves only where it applies
  (check with `git merge-tree`); contiguous cuts are preferred.
- **upstream** is never squashed (one upstream PR per fix).
- **Fixups**: a fixup of a commit in the same chunk is folded in; one whose origin is in an
  earlier chunk stays in its own (later) chunk, and that chunk's message names it with its origin.
- The chunk message lists the original commits (hash and subject) and names the backup tag.
- The changelog commits stay separate at the strand tops. devtools and docs are not squashed
  (their branches keep every commit).

Retired strands: `tkfix` (Tk UI improvements) was retired on 2026-11-29, its commits kept on
branch `archive/tkfix-2026-11-28` (on tomita, outside main), its fixes moved to upstream, its
changelog file (`tkfix.md`) kept on the docs branch; an earlier controller strand was
merged into `ctrldev` the same day (the controller drivers moved above qt). Until 2026-12-13 the
strands had numbers (`01-upstream` … `11-anton`); older notes and changelog entries use those.

**Order inside upstream** (since 2026-11-29). Strand upstream is ordered by the age of the upstream code each
commit fixes, newest first: the commit right on tomita fixes the most recently added or changed
upstream code. Upstream is most likely to fix or rework recent code first; a rebase then drops
those commits without touching the rest, and the per-fix PRs are offered in that order. A commit's
date is the upstream commit date of the lines the fix replaces (`git blame -w origin/tomita`,
ignoring style commits and incidental touches; for pure additions the code it relies on); a
tests-only commit takes the date of the upstream code or test it covers. Ties keep their order. A
commit that only applies after another upstream commit (mostly tests appended to the same test file)
keeps that order, and its prerequisite moves down with it. Features and new APIs (SS_ZS3_LIST,
busy progress, LV2 notAutomatic, ...) form a block at the top of upstream. **Placing a new upstream commit:**
date it by the rule, then put it above the upstream commits with a newer date and below those with an
older one (in `git rebase -i --update-refs origin/tomita`, move its `pick` line there, above
`update-ref refs/heads/strand/upstream`); a fix for code upstream changed in the last days goes
right on tomita. Check that it applies there alone (`git merge-tree --write-tree --merge-base C^
origin/tomita C`); if it needs another upstream commit, it goes right after that one. The dated table of
2026-11-29 and its todo editor are in zynthian-stuff `history/strand01-order-2026-11-29.md`.

**zyncoder alongside** (since 2026-12-21, the user). The fork's zyncoder has two branches like
zynthian-ui: `testing` (packaged as `zyncoder-testing`, in the zynthian-testing group) gets new
zyncoder work first and is what dev and CI's testing runs build against; `ease` (packaged as
`zyncoder`) is the release branch that main and the strand PRs build against. A placement that
moves zynthian-ui commits needing newer zyncoder exports into main also fast-forwards zyncoder's
`ease` to the zyncoder commits they need (and gets zyncoder packaged before main is pushed).

**Features on dev, then down** (since 2026-12-20, the user). Several features are worked on in
parallel, so dev marks where each feature ends: a local branch **`feature/NAME`** at the last
commit of the feature's segment (its commits: those after the previous marker, or main); a feature
that comes back later gets `feature/NAME.2`, ... (readable in gitk like the strand markers). The
repository config `rebase.updateRefs=true` moves the markers along when dev is rebased.
`tools/dev-integrate.sh BRANCH` puts a finished branch on dev (fast-forward, or cherry-picking its
own commits when dev moved on) and sets the marker from the branch name; `-m NAME` marks the
commits since the previous marker for commits that got onto dev otherwise, `-l` lists main..dev
with their features. A placement then works in two steps:
1. sort dev into one **feature strand per feature on top of main** (the notes give the groups;
   a commit without a note is asked about, not guessed), each strand testable on its own
   (suite at its top);
2. per feature strand, check whether it (or a part) can move further down into an existing
   strand (it depends only on what's below; strand-check and the suite at each affected top),
   and move the groups that can; the rest stays a feature strand (or a follow-up strand after
   the strand it needs) until it can. Placed features' markers are deleted.

**Testing strand upstream on ZynthianOS** (since 2026-12-18). After a placement round into upstream,
before pushing: besides the Arch test VMs (main, the strand tops, dev), run the suite once on
`strand/upstream`'s top in a ZynthianOS overlay, upstream's real environment (Debian trixie,
jackd2, no PipeWire): `tools/vm_new.sh --distro zynthianos <name>` (an overlay of the ZynthianOS
base, docs/zynthianos-vm.md), a worktree of `strand/upstream`, `tools/zynthianos_vm.sh --vm <name>
sync <worktree>`, `run-tests default` (gui and native if time allows), then `tools/vm_new.sh rm
<name>`. Failures that come from our test infrastructure on jackd2 (conftest, the JACK test rig)
are fixed in devtools; real upstream failures go to upstream-candidates.md. Not on the ZynthianOS ARM
VMs (only when asked).

Which strand a commit belongs to: by file first (`zynqt/` → qt, `tools/` → devtools, `desktop/` →
port, strand-specific docs with their strand, other `docs/` → docs); code by what it does. Docs
of one strand stay in that strand (since 2026-12-12; docs keeps the shared ones: logs, plans
for several strands, rebase notes, architecture), except for upstream, which is offered upstream as
it is: its docs go to docs. Likewise a tool for one strand only (`tools/sync_anton.sh`) stays in it. A commit
touching several strands' files is split by file. Nura packaging (recipes, sessions, `deploy.sh`)
goes to nura-builds, not here. Dependencies run upwards only: tkabs needs port, loadopt needs port
and tkabs, qt needs everything below it,
ctrldev needs qt and below. anton needs qt, and nothing below depends on it.

**docs is the last strand**: the shared docs come after every strand, so upstream-candidates.md,
upstream-relevance.md and upstream's changelog can name commits of all strands.

**devtools is the first strand** (since 2026-12-15; before that right after loadopt): every strand
and its CI have the tools and the fork's CI jobs. Generic VM, test, profiling and CI tooling is in
devtools, also where it knows about the Qt UI without needing its code (`zyninject.sh`'s Qt
mode, `sync_ui.sh -q`). A Qt commit may add its own tool in `tools/` (`tools/scale_audit.py`, the
Grid layout's fixture tool, `qml_preview.py`, `zynthianos-try-qt.sh`): new files, they stay in qt.

**Strand names are plain words; the stack order comes from history** (since 2026-12-13; the
numbers were dropped the same day): a marker's place is where its commit is. `tools/push-strands.sh` and `strand-check.sh` order
the markers by the commits below them (and fail when they aren't on one line).

**Follow-up strands** (rule since 2026-12-13, not applied to the strands so far). Each strand may
depend only on the strands below it. A follow-up strand sits right after the strand it depends on
and continues an earlier strand's area on top of it, e.g. `qt-anton` after `anton` (Qt work
that needs Lua Sources); its changelog commit names what it requires (`requires: qt,
anton`). Instead of splitting commits or pulling a later strand's code down, a commit of area X
that needs a later strand Y goes into X's follow-up after Y.

- Once a Qt follow-up strand exists, it is the base for anything Qt-related from then on; only
  fixes of commits in the earlier strand (qt) still go into that strand.
- Generic features still belong in their base strand (a split by file is fine); follow-ups are for
  work that only makes sense with the later strand.
- A follow-up goes upstream only with or after its base strands.
- A possible check (not in `strand-check.sh` yet): each strand's top passes its own tests, so no
  strand needs one above it.

Rules:

- The markers are pushed only with `tools/push-strands.sh` ([Strand PRs](#strand-prs)) and are **never checked out** in a
  worktree: `git rebase --update-refs` doesn't move branches that are checked out elsewhere.
- Keep **exactly one set** of markers and no other branch at a commit inside `origin/tomita..main`:
  `--update-refs` moves every local branch that points into the rebased range (backup branches,
  copies of the markers). Use tags for backups.
- New work is committed on top of `main` as usual and moved into its strand when a topic is done
  (batch it, e.g. before a push), not per commit. Moving rewrites main: the force-push rules apply
  (no push while CI runs; other worktrees on main rebase afterwards).

The helper scripts are in `tools/ease/` ([README](../tools/ease/README.md); they run in any
worktree, `$EASE_PYTHON` picks the Python):

- `strand-place.sh [-m TITLE | -n] STRAND COMMIT...`, run on `main` (or a branch that is main
  plus commits, e.g. a copy of dev): for `devtools` or `docs`, see "Snapshot strands" above. For a
  code strand it moves the commits (above STRAND) to the end of the strand, before its
  changelog commit, with a scripted `git rebase -i
  --update-refs` (no editor), and adds an entry for them to the strand's changelog (`-m`: its
  title, default the first commit's subject; `-n`: none). Every living commit the rebase
  rewrites (the changelog commits, and in the linear shape the bare-hash docs' commits) gets
  its hashes remapped. It checks that the tree is unchanged outside the living docs
  (`docs/changelog/`, `docs/upstream-candidates.md`, `docs/upstream-relevance.md`)
  afterwards (a pure reorder: main's CI result stays the same). Conflicts show
  up at the moved commit as in any rebase. Afterwards the docs branch's hashes are remapped (a
  new commit there) and the docs snapshot is made again. Example:
  `strand-place.sh -m "jalv: faster preset loads" strand/loadopt HEAD~1 HEAD`.
- `strand-changelog.sh [-e STRAND=TITLE [-c COMMIT...]]...`: remaps the hashes in the changelogs
  and the bare-hash docs after any other rewrite (upstream rebase, fixup, reword) and
  adds entries: the code strands' changelog commits amended, the docs branch's files (upstream,
  docs, tkfix, upstream-candidates, upstream-relevance) by a new commit there, then the docs snapshot again. After a
  squash `CHANGELOG_MAP=<file of "OLD NEW" lines>` gives the many-to-one map.
- `snapshots.py check | devtools | docs | refresh | snapshot ...`: the snapshot strands (made,
  checked, the branches appended to); strand-place.sh, strand-changelog.sh and strand-check.sh
  call it.
- `strand-check.sh BASE TOP [STRAND...]`: no merge commits, no empty commits, every marker an
  ancestor of the next, every code strand but upstream ending with its changelog commit, changelog
  commits touching only their file, each code strand's changelog file touched once (the snapshots
  are exempt), the snapshots equal to their branch commits' changes, commits per strand:
  `strand-check.sh origin/tomita main` (without markers: all `strand/*` in their order in history).

Without the scripts: `git rebase -i --update-refs strand/loadopt~1` and move the `pick` lines
of the new commits up before the strand's changelog commit (`changelog: loadopt`), then amend
the changelog commit with an entry (`edit` it in the same todo), and update hashes in the
changelog commits above (`changelog.py rehash`).

### Changelogs

Each strand has a living changelog, `docs/changelog/<name>.md` ([README](changelog/README.md)):
dated entries, newest first, with the commits as hashes in backticks and the docs to read. In a
code strand it is one commit, the strand's last, touching only its file; entries are added by
amending it. devtools.md is on the branch devtools, docs.md, upstream.md (strand upstream is
offered upstream as is: no changelog commit of its own), tkfix.md, upstream-candidates.md and
upstream-relevance.md on the branch docs: **append-only** since 2026-12-15 (entries and hash remaps are new commits there;
main gets them with the next snapshot).

- Placing commits: `strand-place.sh` adds the entry; reword it later by amending the changelog
  commit (e.g. `git commit --fixup=amend:<changelog commit>` on top and `git rebase -i
  --autosquash --update-refs <changelog commit>~1`, then `strand-changelog.sh` for the hashes).
- Hashes go stale whenever main is rewritten below a changelog commit; `strand-place.sh` and
  `strand-changelog.sh` remap them (an old commit maps to the one with the same author date,
  author email and subject). Entries name commits of their strand or below only.
- `docs/upstream-candidates.md` and `docs/upstream-relevance.md` (branch docs) get the same
  remap, for their bare hashes (commit links, backticked and prose hashes), and leave upstream
  commits and other repositories' links and hashes alone. A hash in prose needs a digit and a
  letter to be found: one that would map to all digits or all letters is written longer. New rows are new commits on docs (from dev: `strand-place.sh docs`).
- After an upstream rebase: `strand-changelog.sh` with an entry per affected strand (step 2 of
  the procedure).

Other tasks:

- **Test a strand:** `git worktree add --detach ../zr-loadopt strand/loadopt`, then
  `tools/test_vm.sh sync ../zr-loadopt && (cd ../zr-loadopt && <main>/tools/test_vm.sh run default)`
  (the VM keys trees by directory name; the worktree must sit next to `zyncoder` and
  `zynthian-data`). Test the tops of the strands that changed.
- **Offer a strand upstream:** upstream and port apply directly on tomita:
  `git format-patch origin/tomita..strand/upstream`, or for one strand alone on a copy:
  `git switch -c offer/port strand/port~1 && git rebase --onto origin/tomita strand/upstream`
  (`~1`: without the strand's changelog commit; never rebase a marker itself; the copy leaves
  main's range with the rebase). The curated
  `tk-ui-abstraction` branch stays the upstream offer of tkabs.
- **When upstream takes a commit:** the next `git rebase --update-refs origin/tomita` drops it
  (already upstream) or conflicts at the bottom; a strand upstream took whole keeps only its
  changelog commit: give it a last entry, then drop the commit and delete the marker (or keep the
  file, moved to the docs branch like upstream's).

### Strand PRs

Each strand is a **draft pull request in the fork** (hjanetzek/zynthian-ui) onto the strand below
it, for review links, a per-strand diff and CI at each strand's top. They are never merged.

- `upstream-tomita` in the fork mirrors main's base (`git merge-base main origin/tomita`);
  strand devtools' PR (the snapshot) targets it, upstream's targets `strand/devtools`, and so on.
  The branches `devtools` and `docs` are pushed too (fast-forward only).
- `tools/push-strands.sh [-n] [STRAND...]` (default all markers, `-n` dry run) pushes the mirror
  and the markers with `--force-with-lease` against the fork's current value, creates missing
  draft PRs, corrects a PR's base when the stack changed (a strand added or removed; PRs of
  markers that are gone are only reported), and sets each PR's title ("strand port: zynthian
  outside ZynthianOS", from the changelog's header line) and body: a "draft, not for merging"
  header, the strand's changelog (from its own tree, upstream's from the top marker) and the commit
  list. Links in the body point to the fork; issue references (`#123`, `owner/repo#123`),
  upstream issue URLs and @mentions are put in code spans, so the PRs never show up in upstream
  issues. Edits to the body on GitHub are overwritten by the next push.
- It refuses while Actions runs are active in the fork or in nura-builds (no pushes while CI
  runs; `-f` overrides), except runs of `strand/*` and `upstream-tomita`, which it cancels with
  the push (concurrency per strand). It never pushes `main` or `testing`.
- **CI:** no extra workflow. `.github/workflows/tests.yml` (in every strand, from the base on:
  `on: push` and `pull_request`) runs the default suite on each pushed strand branch, i.e. at the
  strand's top, and its check is on the head commit, so the PR shows it. The `pull_request`
  event runs it a second time (the merge ref; same tree, as the base is an ancestor of the head).
  The `upstream-tomita` push runs it at the base: the baseline for failures upstream already has.
- When to run it: after placing commits or a rebase, once `strand-check.sh` passes and nothing
  else runs in CI. Push `main` separately (its own force-push rules).
