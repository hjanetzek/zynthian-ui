# Per-screen actions in the daw layout

What the kit reaches on the mixer, the launcher (pads) and the pattern editor (step sequencer), how,
and how the touch DAW layout (docs/qt-layout-modes.md) reaches it: by touch on the screen, by the
bar's fixed buttons, or by the screen's own buttons in the bar's context area (this step).

Sources: the help pages (zynthian-help `V4/mixer.html`, `launcher.html`, `pattern_editor.html`,
`pated_cc.html`; there is no `V5/` folder, and no page for the arranger or other zynseq screens: the
arranger is gone on tomita, Qt maps it to the launcher), the Tk screens (`zynthian_gui_mixer.py`:
mixer and launcher mode; `zynthian_gui_pated_base.py`, `_notes`, `_cc`), their Qt ports
(`zynqt/screens/mixer_nav.py`, `zynqt/models/launcher.py`, `zynqt/screens/pattern_editor.py`) and the
V5 wiring profile (keys: zynthian-stuff `results/2026-12-06-layout-modes.md` section 1).

Kit notation: K1–K4 the V5 knobs (turn / push S / bold B), SEL, BACK, OPT the keys, F1–F4 under
ALT, sw0–sw2 Tk's switches (V5: sw0 = OPT, sw1 = BACK, sw2 = the knob 3 key).
"before": reachable by touch in the daw layout before this step. "now": the context button.

## Mixer

| action | kit (V5) | before | now |
|---|---|---|---|
| select chain | K4 turn, ← → | tap a strip | – |
| chain level / balance, main level | K1 / K2 / K3 turn, ↑ ↓ | drag fader, balance (double tap: centre) | – |
| toggle (rec arm / solo, Admin), mute | K1 push, K2 push | the strip's buttons | – |
| chain control | SEL, K4 push, CTRL | tap the legend; CHAIN | – |
| main chain control | ALT + CTRL | tap the main strip's legend | – |
| chain options | bold SEL | long press the legend | – |
| the chain's mixer controls | bold K1 | chain control, its page list | – |
| **add chain** | K3 push (launcher: ALT F3) | main menu only | **ADD** |
| **move chain** | bold K3 (launcher: bold ALT F3) | chain options → Move | **MOVE** |
| **chain manager** | bold BACK, bold sw0 | none (← is hidden: the mixer has no history) | **CHAINS** |
| ALSA mixer | bold MIX | main menu only (Audio Levels) | – (not on the bar, 2026-12-30) |
| launcher | BACK, PAD | PADS | – |
| main menu | bold sw1 | ≡ | – |

## Launcher (pads)

| action | kit (V5) | before | now |
|---|---|---|---|
| select pad | K2 / K4 turn, arrows | tap (also starts / stops it) | – |
| play / stop pad, phrase | SEL, K4 push | tap | – |
| edit pad (pattern editor, clip, phrase options) | bold SEL, bold K4 | long press | long press: the pad's sheet (below) |
| move phrase | phrase options → Move, K4 | phrase options → Move (▲ Done ▼) | – |
| **copy pad to clipboard 1 / 2** | bold ALT F1 / F2 (the selected pad) | none (not in the Qt UI at all) | **COPY**, then tap the pad (long press: 2); the pad's sheet |
| **paste clipboard 1 / 2** | ALT F1 / F2 (the selected pad) | none (not in the Qt UI at all) | **PASTE**, then tap pads (long press: 2); the pad's sheet |
| clear pattern, length, rename | pattern editor menu | pattern editor menu | the pad's sheet |
| the pad's sequence options (Tk's bold SEL menu) | – (Tk: the phrase menu of the pad's channel) | none | the pad's sheet: Sequence options |
| **add chain** | ALT F3, K3 push | main menu only | **ADD** |
| **move chain** | bold ALT F3, bold K3 | the mixer's chain options | **MOVE** |
| **chain manager** | bold BACK, bold sw0 | none (no history: ← hidden) | **CHAINS** |
| tempo | bold sw2, METRO | TEMPO | – |
| mixer | BACK, MIX | MIX | – |

### Copy and paste by touch

Selecting a pad by touch also starts or stops it, so the kit's way (act on the selected pad) is
useless on a touchscreen. COPY and PASTE arm a mode instead, in which a pad tap copies or pastes
that pad and never starts or stops it:

- **Armed**: a quick tap on COPY arms it (lit, the top bar's title "Tap the pad to copy
  (clipboard 1)", inverted as the edit modes): the next pad tapped is copied, then the mode ends
  (a pad that can't be copied, a phrase launcher, keeps it armed). A quick tap on PASTE arms it
  until PASTE is tapped again, BACK (←, it doesn't leave the launcher then) or another screen:
  every pad tapped meanwhile gets the clipboard (a pattern that isn't empty after a
  confirmation). One of the two at a time.
- **Hold and tap**: hold COPY or PASTE and tap pads with another finger: one-shot, the mode ends
  when the button is released (also when it was armed before). The button arms on its press, so a
  quick tap is the armed mode and press-hold-tap-release the one-shot. Needs multitouch; with one
  finger (Admin > Multitouch off, a mouse) the armed mode does it all (docs/qt-touch.md).
- **Clipboard 2**: a long press on COPY / PASTE (0.8 s; the label shows COPY 2 / PASTE 2), unless
  pads were tapped while holding it before.
- The kit (ALT F1 / F2 on the selected pad) is unchanged; MORE's list arms them as a quick tap.
- Mechanism: an action with `press(down)` (BarActions.pressed; DawBar sends the button's down and
  up, its tap is no action of its own) and a screen hint (`bar_hint()`, TopBarState shows it).

### The pad's sheet (long press)

A long press on a pad (0.5 s, at the threshold while still held, so it's clear the tap won't fire;
a ring and a strip fill up on the pad while held: PadHoldRing.qml) opens the pad's sheet in the daw
layout: Edit pattern / clip (as the bold press: the pattern editor, the clip's controls), Copy to
clipboard 1 / 2, Paste (each slot that fits), Clear pattern (confirmed), Rename, Sequence options
(Tk's bold SELECT menu on a pad: the phrase menu of its channel: duration (= play mode), automate,
tempo, beats per bar, ...), Show in arranger, Show as notes, then the pattern's options (2026-12-18):

- **> PATTERN**: Program Change, Length, Steps/Beat, Quantization, Swing Amount, Swing Divisor,
  Time Humanization, Velocity Humanization, Note Play Chance, Scale, Tonic, Transpose pattern.
- **> FILES**: Load pattern, Save pattern, Import from SMF, Export to SMF.
- **Left out** (the editor's own): Edit CC / Notes, the CC view's Interpolate and CC number, Rest-step
  note (MIDI recording), chord mode / type / diatonic key (note entry), Grid zoom, the clipboard
  entries (the sheet has its own Copy / Paste), Clear pattern ALL / notes (the sheet's Clear
  pattern), Record MIDI, New note values, Undo all; Rename and Play mode of the sequence (the
  sheet's Rename; Sequence options has the play mode as Duration).
- **Shared code**: `zynqt/screens/pattern_menu.py` (`PatternMenu`) builds the pattern editor's menu
  (PATTERN, OPT there; Tk's entries and order, with the editor's own) and the sheet's entries
  (`pattern_entries()`). libseq's pattern functions act on its selected pattern: the menu selects
  the pad's pattern for every read and change. A change to the notes from the sheet (transpose, an
  SMF import) is an undo step of that pattern (the editor's undo sees it); length, steps per beat,
  loading a file reset its undo history (as in the editor).

Decided: the keypad layout keeps Tk's bold press = edit (kits, parity), with the ring as feedback;
the sheet is daw only.

### OPT on the launcher (2026-12-18)

In the daw layout the launcher has options (`Launcher.show_menu`), so OPT is active there (its toggle
rules, "OPT" below): a pad selected, its sheet (as its long press); the main column (the phrase
launchers), or a pad with nothing to edit (an audio chain without clips: no pattern, no clip), the
selected phrase's options. The selection is the launcher's: the active chain and the selected phrase
(a tap or a long press on a pad selects both). The keypad layout's MENU keeps Tk's behaviour (the
main menu): `show_menu` is None there.

## Pattern editor (notes and CC)

"now" since 2026-12-18: the toolbar (below) in the daw layout, the bar's context keeps the rest.

| action | kit (V5) | before | now |
|---|---|---|---|
| cursor | K3 / K4 turn, arrows | tap a cell | – |
| add / remove note (CC point) | SEL, K4 push | tap; CC: draw | – |
| velocity / duration of a note | bold SEL (parameter mode), K2–K4 | hold and drag | – (hold and drag) |
| **note parameters** | bold SEL, K4 parameter, K3 value, K2 fine | long press: the single edit mode, bar ◀ ▶ − + | long press: the **note edit overlay** |
| note parameters, kit's edit modes | bold SEL | bar ◀ ▶ − + | bar **◀ ▶ − +** (kept) |
| zoom | K2 turn | pinch | without multitouch: bar **zoom out / in** (docs/qt-touch.md) |
| reset zoom / length | K2 push / bold K2 | menu (Grid zoom, Length) | – |
| menu (pattern options) | OPT (sw0) | OPT | OPT, toolbar **PATTERN** |
| play / record the pattern | sw2 / bold sw2, PLAY / REC | ▶ ● | ▶ ● (the bar's transport) |
| **undo / redo** | bold BACK + K4; ALT ← → (↑ ↓: all) | bar ↺ ↻ (hold: all) | bar **↺ ↻** (hold: all) |
| **CC / note editor** | K1 push, ALT F4 | bar CC / NOTES | toolbar **CC / NOTES** |
| **CC number** | K1 turn (CC); bold K1: all CCs | bar CC# | toolbar: the entry button shows it, a tap the list |
| new note values | – | menu | toolbar: the entry button (Vel 100 Dur 1 ...): the note edit panel |
| **select mode** | K3 push, ALT F3; K3 / K4 the block | bar SELECT, then drag a block | toolbar **SELECT** (lit; hold: all notes) |
| **select notes** | K3 / K4 the block | one block (drag) | drag adds a rectangle, **+ ADD / − REMOVE**, tap toggles a note, **CLEAR** |
| **copy / cut / delete** | SEL / K3 push / – | bar COPY CUT DEL (the block) | toolbar **COPY CUT DEL** (the selected notes) |
| paste the copy | K3 / K4 move it, SEL | tap where | tap where |
| **edit the selected notes** | bold SEL in the block, K4 / K3 | bar EDIT, then ◀ ▶ − + | toolbar **EDIT n**: the note edit overlay |
| copy / paste the pattern (clipboard) | (bold) ALT F1 / F2 | menu | – (menu) |
| leave an edit mode | BACK | ← | ← (BACK) |

### The toolbar (2026-12-18)

The classic theme's toolbar moved into a shared component, `PatternTools.qml`; every theme shows it
in the daw layout (`PatternToolbar.qml`: tk / Slate / v4 only there; `+classic/PatternToolbar.qml`:
classic, EASE and galactica also in the keypad layout, unchanged there: ▶ ● Undo Redo CC, the entry
values, Select, Copy Cut Del, Menu):

```
[SELECT]  Pattern 1 (A1) — Chromatic                          [Vel 100 Dur 1] [CC] [PATTERN]
[SELECT] [+ ADD] [COPY] [CUT] [DEL] [EDIT 3] [CLEAR]  Sel...  [Vel 100 Dur 1] [CC] [PATTERN]
```

- Left: SELECT (held: all notes) and, while selecting, the selection's tools. Right-aligned:
  the new notes' values (a tap: the note edit panel for them, below; the CC view: the CC lane, a
  tap its list), CC / NOTES, **PATTERN** (the pattern options, as the bar's OPT). The title between
  them (elided). While selecting, the entry button narrows (130 instead of 230 base width).
- No ▶ ● (the bar's transport), no undo / redo (the bar's ↺ ↻, below).
- Buttons at least `Theme.fingerPx` wide, `fingerMinPx` (at least 40 px) high, themed (Panel,
  `keyBackground`, `buttonOn`, pill buttons where the theme has them).
- **The bar's context** (no duplicates with the toolbar): **LOOP** (the pattern's loop region on /
  off, lit while it loops; held: the whole pattern; docs/qt-pattern-loop.md), **↺ ↻** undo / redo
  (held: undo all / redo all); in the kit's note parameter modes (bold SELECT) their ◀ ▶ − + first, then ↺ ↻; without
  multitouch zoom out / in after them. Empty while the note edit panel is open (its own buttons).
- Round 1 moved undo / redo, CC / NOTES, CC#, SELECT, COPY, CUT, DEL, EDIT from the bar to the
  toolbar; round 2 (same day) moved undo / redo back to the bar as icons.

### Selecting notes (2026-12-18)

The selection is a set of notes (event keys, `PatternEditor.selected_events`), not one block:

- **SELECT** turns the select mode on (the grid doesn't scroll then). A **drag** adds the notes in
  its rectangle to the selection: a note is in when its row is and it overlaps the rectangle's
  steps (long notes count where they sound). The toolbar's **+ ADD / − REMOVE** toggle makes drags
  take the notes out instead (lit, the record colour). Decided: a toolbar toggle, not a gesture
  (two-finger or start-on-a-selected-note gestures are ambiguous with pinch and the single tap).
- The rectangle being dragged shows what it does: the selection colours with **+** while adding,
  the record colour with **−** while removing.
- A **tap** on a note toggles it; on an empty cell it does nothing. **CLEAR** empties the selection.
- Selected notes are framed in the text colour; while selecting with notes selected, the others
  are dimmed.
- The selection stays when SELECT is turned off (shown; EDIT and BACK still see it) and when it is
  turned on again (to add to it); BACK leaves the select mode, a second BACK clears it. Notes removed
  (a tap outside select mode, undo, a cut) leave it; transposed notes take it with them.
- **COPY / CUT / DEL / EDIT** work on the selected notes. COPY and CUT then paste where tapped
  (the copy's first step and lowest row there), as before; a move is CUT + tap. libseq's pattern
  buffer only takes rectangles (`copyPatternBuffer`): the other notes inside the selection's box are
  taken out for the copy and put back with all their settings (zynthian-stuff
  `results/2026-12-18-pattern-editor-issues.txt` 1).
- The kit is unchanged: K3 push starts Tk's block at the cursor (clearing the selection), the
  knobs move it, SEL copies the block's notes (when nothing is selected), bold SEL edits them in the
  MULTI mode; bold K3 selects all.

### Editing notes: the note edit overlay (2026-12-18)

**EDIT** (the selected notes) and, in the daw layout, a **long press on a note** (that note; in
select mode on a selected note: the selection) open an overlay over the grid (`PatternNoteEdit.qml`,
a sheet at the right, themed: sheet colours, plates, finger size). Decided: the keypad layout keeps
Tk's single edit mode on a long press (the kits' knobs, parity); hold-and-drag (velocity / duration)
stays as it was.

**New notes**: the toolbar's entry button, a long press on an empty cell and the menu's New note
values open the same panel ("New notes") for the values new notes get: the same controls without
transpose, single values (never mixed), duration up to 64 steps; − + step the value. They change no
note and make no undo step; Cancel / BACK restore the values it opened with. The keypad layout keeps
the options list (classic's toolbar).

| control | slider / value | − + (‹ ›) | knob 2 (fine) |
|---|---|---|---|
| Velocity (1–127) | absolute: all notes to the value | relative: each note ±1 | ±1 |
| Duration (0.1–pattern steps) | absolute, 0.1 steps | relative: each ±0.5 | ±0.1 |
| Offset (0–99 %) | absolute | relative: each ±5 % | ±1 % |
| Transpose | – (shows the offset since opening, "+2") | relative: a semitone | a semitone |
| Play chance (0–100 %) | absolute | relative: each ±5 % | ±1 % |
| Play frequency (NEVER, ALWAYS, PLAY/2 ...) | the label | absolute: all to the previous / next of the common (lowest) value | as ‹ › |
| Stutter count (0–32, retriggers) | absolute | relative: each ±1 | ±1 |
| Stutter velocity, ramp, frequency | the label | as Play frequency | as ‹ › |
| Stutter chance (0–100 %) | absolute | relative: each ±5 % | ±1 % |

- **Mixed values**: the text "mixed 60–100" (numbers) or "mixed: 3 values" (options), in italics;
  the slider shows the notes' range as a band. A slider touch sets all notes to that value.
- **Transpose** moves each note a semitone (keymap rows don't matter: a scale's keymap may not show
  the new note). Refused as a whole when a note would leave 0–127 or land on another note's start
  ("Can't transpose onto other notes"). zynseq has no "stutter duration": the stutter's count,
  velocity, ramp, frequency and chance are its parameters.
- − and + repeat while held.
- **Live, with a per-opening undo snapshot**: the changes go into the pattern as they are made, without
  undo steps. **OK** (and a **tap outside**: the changes are live, as Anton's detail panel) keeps them
  as **one** undo step; **Cancel** or **BACK** restore the pattern as it was when the overlay opened
  (snapshot + undo: the cancelled edit stays as a redo step until the next change). The selection
  and the cursor stay as they were (focus returns to the grid).
- **Knobs and keys**: K4 (knob 3) and ↑ ↓ the row (lit), K3 (knob 2) and ← → its value (fine steps), SELECT
  OK, BACK Cancel. The toolbar is disabled while it is open.
- `pe.noteEditOpen`, `noteEditTitle` ("New notes" for the entry values), `noteEditRows` ({key, name, kind, text, mixed, value, lo, hi,
  min, max, step, labels}), `noteEditRow`; `editSelection()`, `editNoteAt(step, row)`,
  `noteEditSet(key, value)`, `noteEditNudge(key, ±1)`, `setNoteEditRow(i)`, `noteEditClose(keep)`.
- Tests: `tests/unit/test_qt_pattern_editor_selection.py` (selection, overlay, long press, bar),
  `tests/native/zynseq/test_pattern_editor_selection.py` (copy of a non-rectangular selection, Cancel
  and OK on the real libzynseq), `tests/unit/test_qt_pattern_toolbar.py` (the toolbar per theme and
  layout offscreen, the overlay's taps).

### Note lanes: per-note curves (clip lanes, 2026-12-20)

Per-note automation curves drawn in the pattern editor (design: zynthian-stuff `research/2026-12-20-per-note-
modulation-and-clip-lanes-design.md` §3; data: zynseq's note lanes, `zynlibs/zynseq/notelanes.h`). Up to 4 lanes per
note, up to 64 breakpoints each, in steps from the note's start (or stretched over its duration), 16-bit values.
Lane 1 plays as **polyphonic key pressure** while the note sounds (the pattern option "Send lane 1 as poly
pressure", on by default): a synth that takes poly pressure follows it per key, and with **per-note modulation**
(docs/zynmod.md) the MPE expander turns it into each voice's MPE pressure. Lanes 2-4 are stored (and drawn) for the
coming bridge to zynmod's "Clip lane" sources.

```
[SELECT]  Pattern 1 (A1) — Chromatic                    [SHAPE] [LANES] [CC] [PATTERN]
┌──────── the grid (shorter by the lane area) ─────────────────────────────────────────┐
│ notes with curves have a dot at their start                                         │
├───┬──────────────────────────────────────────────────────────────────────────────────┤
│1 2│ 1 Pressure → poly pressure · 3 notes                       +0.75 st  20 %  Curve │
│3 4│   the curves of the active lane, from the focused note's start                   │
└───┴──────────────────────────────────────────────────────────────────────────────────┘
```

- **LANES** (toolbar; the pattern menu "Note lanes (per-note curves)" in every layout) shows the lane area under
  the play ruler: about a third of the view (at least 96 px); the grid keeps its zoom (pinch, knob) and scroll,
  the lane area follows them. CC and Lanes exclude each other. In Lanes mode a tap on a note focuses it (the
  cursor) instead of removing it; SELECT and its rectangles work as before.
- **What is edited:** the selected notes, else the cursor's note. Their curves are drawn from the focused note's
  start (the cursor's note, else the first selected): the focused one bright with its breakpoints over the note's
  extent, the others dim, the focused note's other lanes faint. **Every edit makes one curve set and gives it to
  all of them** (a group edit; libzynseq shares the set, a later single-note edit splits it off).
- **Touch:** a drag draws freehand (simplified into breakpoints on release, Ramer-Douglas-Peucker, 1/128 of the
  range; it replaces the breakpoints between its ends); a drag from a breakpoint moves it (one undo step at the
  release); a tap selects a breakpoint or adds one; a long press on one removes it.
- **Tabs 1-4** in the piano roll's column; the lane's name in the area's title.
- **SHAPE** (toolbar): the presets **Rise, Fall, Swell, Vibrato, Flat** (over the focused note's duration),
  "Stretch to note length" (converts the positions so the curve stays, then follows duration changes), clear
  the lane / all lanes; the lane's name, bipolar, and "Send lane 1 as poly pressure".
- **Knobs** (Lanes mode, no edit mode): 0 the lane, 1 the selected breakpoint's time (quarter steps), 2 its value,
  3 the breakpoint (past the ends: the previous / next note). **SELECT** adds a breakpoint a step after the
  selected one (at the curve's value), **bold SELECT** cycles its segment's shape (step, linear, curve). Arrows:
  left / right the breakpoint, up / down the value.
- Undo / redo, copy / paste, the note edit overlay's transpose and duration, pattern copies keep the curves.
  A **steps-per-beat change** scales the step-based lanes with the notes (each set once into a new one, shared sets
  stay shared; stretched lanes as they are), so the curves keep their timing in beats.
- Code: `zynqt/screens/pattern_lanes.py` (`PatternLanes`, `pe.noteLanes`), `zynqt/qml/PatternNoteLanes.qml`,
  `zynlibs/zynseq/notelanes.py` (the evaluation as the player's, presets, simplification). Tests:
  `tests/native/zynseq/test_pattern_editor_lanes.py`, `test_note_lanes.py`, `test_note_lanes_play.py`.
- Tk keeps the data (its edits go through libzynseq, which keeps the curves); no Tk lane editor.

#### Recording the lanes (clip lanes B5, 2026-12-21)

Curves recorded with the notes, or punched into notes that play (design §3.2; code `zynlibs/zynseq/lanerecord.h`,
`lanerecord.py`). The arm state is the pattern's: saved with it (snapshot, pattern copies).

- **Arm** (the button bottom right in the lane area, or the lanes menu's "Record from: …"): the **active lane's
  source**:
  - **Poly pressure** — each key's pressure into its own note;
  - **Channel pressure**, **Pitch bend**, a **CC** ("CC: learn…": the next CC, channel pressure or bend from any
    device arms it; any channel and input) — into the **newest** held note or **all** held notes (the menu's
    "Held notes");
  - the **lane slider** (a bar at the lane area's right edge while the active lane records from it) or **knob
    1-4** (an armed knob moves its value instead of its editing function in Lanes mode): sampled at 100 Hz.

  The button shows the source ("← CC 1 · newest"), red with a dot while recording.
- **Record:** "Record MIDI" (the arm menu, the pattern menu, ● Rec, switch 2 bold) and play the pattern: each
  note is added at its note-off with its lanes: the source's movement while the note was held, thinned to at most
  64 breakpoints within 1/512 of the range (sparse values hold, a knob left still makes no curve). A poly
  pressure lane starts at 0, an MPE note's pressure at its channel's last value, but these are stand-ins: the
  first pressure within **20 ms** of the note-on (a keyboard sends it a few ms after) is the start value, without
  a step from the stand-in (`LANE_START_MS`, lanerecord.h); none by then, the stand-in stays.
- **MPE input** (an MPE device such as the keygrid) needs no arming: each note's member-channel **bend, pressure
  and CC74** go into the lanes **Pitch** (bipolar, 48 semitones), **Pressure** and **Timbre** (the lane of that
  name, else the first unused default lane, which gets the definition); the master channel's to every sounding
  note of the device (its bend added at 2 of 48 semitones). An armed lane of the source (bend, channel pressure,
  CC 74) takes it instead. Overlapping notes of a pitch on two member channels are two notes; two devices on the
  same member channels stay apart. zynthian's MIDI master channel must not be the zone's master channel (the
  router filters it before recording).
- **Lane punch (overdub):** "Lane punch while playing" in the arm menu; while the pattern plays without "Record
  MIDI", moving an armed channel-wide source replaces the lane of the sounding note (newest or all) **from the
  first movement on**, written when the note ends. One undo step per pass (the pattern's loop, or the end).
- Playback: lane 1 as poly pressure (B3), all lanes per voice through a Clip lanes modulator (docs/zynmod.md).
- Not yet: punch from poly pressure or MPE (only channel-wide sources punch), a ZM source as a recording source,
  the touchscreen keyboard's slide; no Tk arm controls (Tk has no lane editor; the arm state survives Tk edits).
- Tests: `tests/native/zynseq/test_lane_record.py` (through the router's step ring; the end-to-end playback per
  voice), `test_lane_record_stress.py` (TSan, ASan, no allocation in the callback), `tests/unit/test_lane_record.py`,
  `test_pattern_editor_lanes.py` (the arm menu).

## Arranger

| action | kit (V5) | touch | bar |
|---|---|---|---|
| play / stop the sequence shown | PLAY, STOP | – | ▶ ■ (stop: back to the start) |
| mute / solo / record arm of a track's chain | – | M S R in the track header | – |
| locate | arrows: previous / next bar | tap the ruler | – |
| scroll, zoom | – | drag / flick, pinch | **zoom out / in** |
| import a MIDI file as a song | – | – | **IMPORT** |
| show another song / sequence | – | – | **SONG** |

docs/qt-arranger.md.

## OPT (2026-12-17)

The bar's OPT is a toggle of the current screen's options (its `show_menu`: the presets' FAV /
SAVE ..., the pattern editor's menu, a processor's options in the control pane), never the main
menu: that has its own button (☰). `zyn.optionsState`:

| state | when | look |
|---|---|---|
| inactive | the screen has no options (or a dialog is shown) | dimmed, a tap does nothing |
| active | it has | normal |
| selected | its options are shown: the screen OPT opened, or one opened from it without options of its own | lit (the bar's indicator) |

A tap while selected goes back to the screen OPT was pressed on (BACK's rules, level by level). A
screen opened from the options that has options of its own (a processor's options → its presets)
makes OPT active again: a tap opens those (a new toggle).

Screens with options (their `show_menu`, 2026-12-17): the bank and preset lists, ZS3, snapshots,
the MIDI recorder (the selected entry's options), chain control (the processor's options; in the
daw layout in the control pane), the pattern editor (its menu) and, since 2026-12-18, the launcher
in the daw layout (the selected pad's sheet or phrase options, "OPT on the launcher" above). The
mixer, the arranger and the other screens have none yet.
`zyn.optionsToggle` (ui.py), the bar button in `DawBar.qml`. The keypad's OPT key (V5 sw0, the
`MENU` CUIA) keeps zynthian's behaviour: the screen's menu, else the main menu. Later the options
may move elsewhere (e.g. the presets' FAV / SAVE as buttons in the right side pane).

## Presets and banks (2026-12-18)

CHAIN goes from chain control to the presets and back (chain control → presets → chain control),
no longer on to the bank list. The control pane's header (daw layout) shows where one is and the
way back:

```
[←] [OPTIONS] [BANK] [PRESET]                                        [✖]
```

- ← one level back as the kits' back switch (`zyn.paneBack`, switch 1 short; not the BACK CUIA,
  which goes from the presets to chain control as in Tk): from the presets to the banks when
  there is more than one;
- the breadcrumbs (`zyn.paneCrumbs`, `zyn.paneJump`): the pane's stack from the screen the side
  pane opened (Chain, Options, MIDI In, ...) to the current one, lit; a tap jumps back there. A
  processor's presets get a Bank crumb before them when it has more than one bank, also when the
  bank list wasn't shown on the way (its tap: the switch rule, the bank list);
- ✖ closes the pane (`zyn.closePane`). No title: the top bar shows it.

Beside the preset list, in the info pane's place: the selected preset's options (OPT's menu:
Favourite, Save, Rename, Delete, Save new preset, the engine's own) without the rescan (Scan for
new presets: OPT's menu keeps it); a tap runs the option there (the favourite toggle opens no
menu). Likewise the bank list: the selected bank's options when it has any (a user bank of an LV2
plugin or the audio player: Rename, Delete). Generic: a selector screen's side list
(`sideEntries` [{title, current, header}], `sideTitle`, `sideSelect`, `SelectorSide.qml`), empty by
default; `Preset.preset_options` / `Bank.bank_options` build both the menu and the side list.

The keypad layout keeps Tk's lists and the V5's CTRL cycle.

## The mechanism

- **Screens declare their actions**: `bar_actions()` on the screen object (as `fkey_labels()`),
  a list of `{id, label | glyph, title, tap, hold, lit, active}`. `tap` / `hold` is a CUIA as the
  wiring configuration writes it, the one the kit's knob or key sends (`V5_ZYNPOT_SWITCH 2,S`,
  `BACK B`, `COPY 0`), so the screen's own handler runs exactly as for the kit; or a callable where
  no CUIA does it (undo, the select toggle, the parameter knobs of the edit modes). `lit`: a mode
  that is on (SELECT), `active: False` dims it (nothing to paste). The list follows the screen's
  state (the pattern editor's edit modes).
- **`zynqt/bar_actions.py`** (`zyn.barActions`) polls the screen shown (150 ms, and on a screen
  change) in the daw layout; nothing under a sheet or a dialog (they take the input). QML gets the
  actions without the callables (`items`); `trigger(id, held)` runs one, `overflow(entries)` shows
  MORE's list as an options list (a side sheet), closed before the entry runs (so the screen gets
  it as from the bar).
- **`DawBar.qml`** (the bar, out of `LayoutDaw.qml`): the context area has four slots between the
  panel buttons and OPT. They are buttons with priorities of their own (half steps between the fixed
  buttons'), so a narrower bar keeps one slot and leaves the others out with the buttons around
  them. The slots show the screen's actions, then the bar's buttons it had to leave out (150 %:
  ALT, TEMPO, ⓘ); more than the slots: the last one is **MORE**, the rest in its list. The slots
  stay when a screen has no actions (empty), so the buttons never move between screens.
- The bar's own buttons go through `zyn.barPress(id, held)` (`zynqt.layout.BAR_CUIAS`, the panel
  switches) so MORE's list can run the ones left out.

| window | buttons | context slots | width |
|---|---|---|---|
| 1280x800, 100 % (the Duet) | all 13 | 4 | 75 px |
| 1280x800, 150 % (853x533) | without ALT, TEMPO, ⓘ | 3 (ALT, TEMPO, ⓘ there when the screen has none) | 65 px |
| 1280x800, 200 % (640x400) | without ALT, TEMPO, ⓘ, ● | 1 (MORE) | 64 px |
| 800x480 | all 13 | 4 | 47 px |

## Decisions and what is left out

- **Kit parity first**: where the kit's knob push or key does it, the button sends that CUIA (ADD,
  MOVE, CHAINS, CC/NOTES, CUT, select all); callables only where the kit uses a mode with
  knob turns (undo / redo instead of the history mode, the parameter editor's knobs, the select
  toggle as the classic toolbar's).
- **Launcher clipboard ported** (Qt had none): COPY / PASTE CUIAs on the launcher, ALT F1 / F2 / F3
  in its `switch()` and F-key labels as Tk (V5 / touch keypad switch numbers, as the Qt pattern
  editor; Z2 / MCP23017 numbers are not handled, as before), audio clips (`copy_clip`) too. The
  clipboard is the pattern editor's list, in Tk's format (`("PAT", phrase, sequence, pattern)`,
  `("CLP", ...)`): patterns copied on the pads paste in the pattern editor and back.
- One clipboard slot per button: COPY / PASTE use slot 1, slot 2 by long press (the kit's F1 / F2
  pair would need two more buttons).
- The launcher's view stays the launcher under a sheet (MixerScreen's launcherMode follows
  zyn.baseScreen; it showed the mixer under the phrase options before).
- **Later, the same scheme** (an armed mode from a bar button, hold and tap for one-shot, a hint in
  the top bar): the mixer's MOVE
  (tap the target position). Not done yet.
- **TODO**: drag-select a range of pads in copy mode (a block of pads: phrases x chains), paste
  it at a target pad.
- **ALT** stays a bar button (it is still needed by widgets and the transport's ALT functions);
  per-screen ALT visibility is later work.
- Left out: zoom reset and length (menu, pinch), the CC editor's "all CCs" toggle (bold K1), the
  pattern clipboard on the pattern editor's bar (menu), the mixer's chain mixer-controls shortcut
  (bold K1: chain control has it), pasting a moved block with the knobs (touch taps paste), MIDI
  learn and ZS3 actions (other screens: next steps).
- The touch keypad's F1 / F2 LEDs on the launcher blink by the paste state as Tk's.
