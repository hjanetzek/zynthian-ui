---
name: upstream-pr
description: Write the description, commit messages and replies of a pull request for upstream zynthian (zynthian/zynthian-ui, zyncoder, …) so a maintainer grasps it in seconds. Use when preparing, drafting, shortening or reviewing an upstream PR text or an issue comment, or when the user says "upstream PR", "PR text", "make it simpler", "too long".
---

# Upstream PR texts

Maintainers read many PRs. Write the shortest text that lets them check the bug and trust the
fix. The size of the text follows the size of the problem, not the effort we spent.

## Before you write
- Name the bug in one sentence a user would understand. If you can't, the PR isn't ready.
- Decide its size: **oversight** (typo, wrong variable, missing `.id`, off-by-one: the diff explains
  itself), **bug** (a cause the diff alone doesn't show), or **design change** (behaviour or API
  changes, threads, ownership).
- Upstream's rule stays: steps a user can follow on a stock zynthian ("No steps to reproduce =>
  no error => no fix"). Have them reproduced by hand before posting.

## Size of the text
**Oversight**: 2–4 lines, no headings.
```
Removing a processor drops all chain controllers of its chain: purge_zctrls() looks up the
processor object in a dict keyed by id (missing `.id`).

Steps: mark two controllers as Chain Controller, add and remove an effect → the CHAIN pages are gone.
```

**Bug**: Problem / Steps / Fix, each one short paragraph or a numbered list. Test: one line.

**Design change**: Problem / Steps / Fix / Why this way / Test. Say what alternatives were
dropped in one line each, not more.

## Rules
- Lead with the symptom the user sees, then the cause in code terms. One cause, the root one.
- Steps: numbered, exact menu paths as the UI names them, the visible result last. No setup
  the stock image already has.
- Say what the diff does, not how the code worked before line by line.
- Numbers only when they decide something (e.g. "crashes 6 of 6 runs, 0 of 10 with the fix").
- Test: name the test and that it fails before, passes after. One line. Suite totals only if
  something else changed.
- Leave out: our fork, our VMs and tooling, private paths, session history, how we found it,
  apologies, "this PR", restating the title.
- One PR per fix. Two commits (failing test as strict xfail, then the fix) when a test exists.
- Commit messages: the same short text; the subject is the fixed behaviour, not "fix X".
- Replies to maintainers: answer the question asked, in the first sentence.

## Never cut
The steps to reproduce, the visible result, anything that changes behaviour beyond the bug,
and known limits or risks of the fix (one line each).

## Before posting
Show the user the exact text; post only after their OK for that text.
