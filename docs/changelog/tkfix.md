# Changelog: tkfix, Tk UI improvements (retired)

What strand tkfix of `main` changed, newest entry first: improvements of the Tk UI that aren't the
toolkit abstraction; the strand applied directly on origin/tomita. Retired on 2026-11-29: its
commits are on branch `archive/tkfix-2026-11-28` (all 18, on tomita 046817e4), the fixes among
them moved to strand upstream. There is no marker any more; this file stays in the branch `docs`, next to
upstream's (see [README.md](README.md)).

## 2026-11-29: retired: the strand's 18 commits kept together on branch `archive/tkfix-2026-11-28` (on tomita 046817e4, outside main), the fixes moved to 01, the rest dropped from main

They were the first attempts at a faster, flicker-free Tk UI. Nothing above 02 used them; they
conflicted at upstream rebases in the Tk files upstream changes most (mixer, `zynthian_gui.py`,
control screen), and upstream reworks these parts itself (main-thread work, mixer drawing).

- Moved to 01: `1a64949cb`, `0b9e8e85f` (Tk mixer strips without mixer widgets, with
  tests/unit/test_mixer_strip_widgets.py), `4c7b56ecf` (engine selector with a type without
  engines), `1ad30a47c` (chain manager when a chain can't move), `76e1c6067` (top bar with a CPU
  load above 100 %).
- Dropped (on the archive branch): the mixer's layout cache, the grid selector's icon cache, the
  title scroll timer only while shown, the touch keypad LED changes (skip unchanged colours, draw
  on show(), refresh after a screen change), the info icons' blending, the panel colour behind
  screens and the black main frame, chain control's flicker work (no rebuild on CTRL, subscreens
  kept in the grid, lists hosted in the control screen), the control screen's list re-grid.

## 2026-11-28: rebased onto tomita 046817e4: one conflict in the mixer commit (upstream's try/except toggle guard 85cbbf2f; our has_mixer_widgets() guard kept); see rebase-onto-tomita-2026-11-28.md

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-20: rebased onto tomita 88635347: no conflicts; upstream 88635347 adds its own fader_horizontal check beside our has_mixer_widgets() guards in the Tk mixer, see rebase-onto-tomita-2026-11-20b.md

## 2026-11-20: the strand when the changelog started

18 commits on strand 01, written 2026-11-03 to 2026-11-05.

- **Fewer redraws:** the mixer skips strips without mixer widgets and doesn't rebuild unchanged
  layouts, the grid selector caches its icons, the title scroll timer runs only while shown, the
  touch keypad LEDs skip unchanged colours and update right after a screen change
  (`1a64949cb`, `0b9e8e85f`, `4c4e7830f`, `4208b8520`, `7341c9a0d`, `4451f94f7`, `15c06cfdf`,
  `ba90cc800`).
- **No flashing:** the panel colour behind screens, the main frame's gaps as divider lines, info
  icons blended onto their background (`a298768ef`, `a29be5246`, `adfabf722`).
- **Chain control and screens:** no rebuild on CTRL for the shown screen, subscreens kept in the
  grid, chain options and routing in the control screen's list, no re-grid per selection
  (`b195a9bba`, `1e862afd7`, `9507a903b`, `79d8fafee`).
- **Fixes:** the engine selector with a type without engines, the chain manager when a chain can't
  move, the top bar with a CPU load above 100 % (`4c7b56ecf`, `1ad30a47c`, `76e1c6067`).
