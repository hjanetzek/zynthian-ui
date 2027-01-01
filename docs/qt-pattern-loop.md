# The loop region of a pattern

A zynseq pattern has a **loop region**: the steps it plays, a part of itself, without changing its
length or its notes (non-destructive). Before, a pattern had only its length, so "shorten the
loop" (DrivenByMoss' clip loop, the Launchpad's Clip Length view) changed the length
(`setBeatsInPattern`) and cut the notes past it.

## What it does

- A region is `[start, end)` in **steps** of the pattern (end exclusive: its length is
  `end - start`). Default: no region (the whole pattern). A region reaching the pattern's end
  follows a change of the length (it is stored as "to the end").
- **Loop on** (the default) and a region shorter than the pattern: wherever the pattern is placed
  (a launcher pad, a track of a sequence, the arranger's blocks) it plays from the region's start,
  ends after its end, and its block is that long. A pad (an endless sequence) so plays the region
  again and again, at the region's length. **Loop off**: the whole pattern plays; the region is
  kept.
- The notes outside the region are kept (shown dimmed in the pattern editor, not played).
- Notes running past the region's end are cut there (their note-off a tick before the region
  starts again): no stuck notes and no note-off of the last lap cutting a note of the new one.
- Saved in the pattern's state (`getState` / `setState`, `getPatternState` / `setPattern`):
  `"loop": {"start", "end", "on"}`, only when it isn't the default (pattern.schema.json). Snapshots
  keep it.

Decided (each with its reason; the issues log of seq-loop has them too):

| question | decision | why |
|---|---|---|
| unit | steps | the pattern's own unit (events, step entry, the editor's grid) |
| default | loop on, no region | the same as before; DrivenByMoss / Bitwig launcher clips loop by default, so a shortened loop is heard at once |
| a sequence block longer than its region | the block is as long as the region (played once); the sequence's length follows | a pad's length must be the region's for "shorten the loop" to give a shorter loop; repeating the region inside the whole block would give irregular bars (3 + 3 + 3 + 3 + 3 + 1). `addPattern`'s overlap check still uses the whole pattern, so a region growing back never overlaps the next block; in a sequence of several blocks a shortened one leaves a silent gap |
| notes across the end | cut at the end while looping; loop off unchanged | as Bitwig; no note-off of the previous lap in the new one |
| recording | into the region: the edit sequence's position 0 is the region's start; a note held across the end wraps by the region's length | the region is what plays, so what is played along lands where it is heard |
| step entry | within the region, wraps to its start; `getPatternPlayhead()` reports pattern steps (start + position) | the cursor stays where the notes play |
| steps per beat changed | the region keeps its beats (scaled like the events) | as the notes |
| the pattern shortened | the region's end is cut there; a start past the new end drops the region | the region stays within the pattern |
| the length grown | a region up to the end grows with it, another stays | "to the end" is the common case |

## Changing the region while it plays

A playing pattern has a **global position**: where the whole pattern would be had it played unlooped
from its start, in sync with the transport. libzynseq counts the clocks a sequence played since it
started (`Sequence::getElapsed`, `getSequenceElapsed()`: from its start position; a locate by the
user starts it again); the global position of a block is that count less the block's start, modulo
the pattern's whole length. Decided by the user (2027-01-02, "global sync"): the region repeats as
before, and a change while playing (`SequenceManager::syncPatternTime`, under the lock, after the
lengths) goes by the global position G:

| change while playing | goes to | e.g. bar 3 (beats 8..11) looping, the change 2.6 beats after the start: G = beat 2.6 |
|---|---|---|
| region grown, G inside | G | to the whole pattern: 3, 4, 5, ... |
| loop off | G (the whole pattern plays) | 3, 4, 5, ... |
| moved or shrunk, G inside the new region | G | to beats 0..3: 3, 0, 1, 2 |
| moved or shrunk, G outside it | the new region, phase-aligned: its start on multiples of its length from the block's start | beats 10..13: 2.6 into it, 13, 10, 11 ...; beats 8, 9: 0.6 into it, 9, 8 ... |
| loop on, G inside the region | G | bar 1 on: 3, 0, 1, 2 |
| loop on, G outside it | the region, phase-aligned | bar 3 on: 11, 8, 9, 10 |

Why phase-aligned for G outside: the region then wraps on the transport's grid as if it had looped
from the start, so a pad stays in step with the other pads; going to its start would shift it. The
change takes effect at once (the next JACK period). A sequence that started after a block's start
(the arranger's later blocks) has no global position for it: the position stays.

The **ghost playhead** in the pattern editor shows G while a region loops (a dimmer line in the
playhead colour, when it is more than a quarter step away from the real one), so it is visible in
advance where growing the loop or turning it off lands.

## API

libzynseq (`zynseq.h`), pattern by id, steps:

| function | |
|---|---|
| `void setPatternLoop(uint32_t pattern, uint32_t start, uint32_t end)` | the region; `end <= start` (or 0): none; clamped into the pattern; the on state is kept |
| `uint32_t getPatternLoopStart(uint32_t pattern)` | its first step (0 without a region) |
| `uint32_t getPatternLoopEnd(uint32_t pattern)` | the step after it (the pattern's steps without a region) |
| `void setPatternLoopOn(uint32_t pattern, bool on)` | on / off |
| `bool getPatternLoopOn(uint32_t pattern)` | |
| `uint32_t getSequenceElapsed(uint8_t scene, uint8_t phrase, uint8_t sequence)` | clocks played since the sequence started (the global position: modulo a pattern's length) |

Both setters update the lengths of the sequences that play the pattern
(`updateAllSequenceLengths`) and mark it modified (the pattern editor polls that). Inside:
`Pattern::setLoop / getLoopStart / getLoopEnd / setLoopOn / isLooping / getPlayStart /
getPlayEnd / getPlaySteps / getPlayLength`; `Track` plays a block from `getPlayStart()` for
`getPlayLength()` clocks.

Python (`zynseq.py`): `get_pattern_loop(pattern)` → `(start, end, on)`;
`set_pattern_loop(pattern, start=None, end=None, on=None)` (None: as it is).

## The pattern editor (Qt)

- The **play ruler** shows the region as a band in the loop colour (`Theme.widgetLoop`; faint while
  the loop is off). A **drag along the ruler** draws a new region; the **grips** at its edges (a
  half finger high, over the grid's bottom) move its start and end. Snapped to beats, to steps
  when a step is at least 0.4 finger wide (zoomed in). Shown while dragging, set on release.
- Over the grid: while it loops, the steps outside the region are dimmed, its edges are lines in
  the loop colour.
- **LOOP** on the daw bar: on / off, lit while the pattern loops; without a region it makes the
  bar at the cursor the region; **held: the view fitted to the region**. The pattern menu (OPT /
  the keypad layout) has the same toggle: "Loop region (beat 3 to 5)", and with a region "Fit view
  to the loop region" and "Loop region: the whole pattern" (no region).
- **Fit**: LOOP held, a **double tap on the ruler**, or the menu entry zoom and scroll to the region
  (the whole pattern without one) with a step of margin on either side, showing **at least 4 bars**
  (`ZYNTHIAN_QT_PATTERN_FIT_BARS`, default 4, lower for small screens, 0: no context): a shorter
  region shows its block of the 4-bar grid (bars 1-4, 5-8, ...), or centred if it straddles two; a
  pattern shorter than that: all of it (the zoom for the steps; the rows stay). The covered range
  below includes this context too: the view shows no less unless the user zooms in (until the next
  change from elsewhere, after the idle time). Fitted, the view **follows the region** when it is changed
  elsewhere (DrivenByMoss), until the user scrolls or zooms. Not fitted, it follows a region
  changed elsewhere if the view showed all of the old one.
- The playhead counts from the region's start and wraps there.

## The view follows

The editor shows what other code changes, without reopening it:

- **Length, steps per beat** (a controller grows the pattern), **notes** and the **loop region**:
  zynseq marks a pattern modified for every change (`setPatternModified`, any pattern: the global
  flag `isPatternModified`), which the editor polls (40 ms). Then it reads the notes, the region and
  the pattern's shape again (`shapeChanged`: the grid's and the ruler's steps; the cursor kept
  within the pattern).
- **The covered range**: the view always covers the part played (the loop region; the whole
  pattern without one), the existing notes (their steps and pitch rows) and a controller's page
  (DrivenByMoss' edit window, `show_window`: drawn as a rectangle in the selection frame colour,
  not zoomed to). It is applied when a pattern loads, when notes, the length or the region change
  elsewhere (a controller, the websocket, step entry, live recording) and when the controller's
  page moves: a d-pad move inside the covered range only moves the rectangle, a page outside it
  (in time or pitch) grows or moves the view. **While recording** the playhead stays in view too (a
  page on when it leaves, its next steps at the left).
- **Fitted** to the loop (LOOP held, a double tap on the ruler): the covered range is the region
  and the controller's page only (not the notes), until the user scrolls or zooms.
- **The rule** (`plan_view` in `zynqt/screens/pattern_editor.py`, tested on its own): only after the
  user left the view alone for 2.5 s (`FOLLOW_IDLE`: no drag, flick, pinch, zoom button or knob);
  per axis (steps; keymap rows, the pitch) the view stays if it shows the covered range, else it
  scrolls as little as needed to show it with a step / row of margin, else (it doesn't fit) it
  zooms out to it (a pattern longer than the grid's smallest zoom: its start in view). It never zooms in (only a fit does). The grid reports what it shows
  (`setVisibleCells`), the model asks for a view (`viewRequested`: first step, steps, bottom row,
  rows, fit), the grid zooms (fit: to the steps; follow: out only) and scrolls.

Model: `PatternEditor.loopStart / loopEnd / loopOn / looping / hasLoopRegion / playStart`,
`setLoop(start, end)`, `toggleLoop()`, `clearLoop()`; a change from elsewhere (DrivenByMoss) is
read back when the pattern is marked modified.

## DrivenByMoss

`zyngine/ctrldev/dbm_zynthian` maps the core's clip loop (Bitwig's `ClipLoopStart`,
`ClipLoopLength`, `ClipLoop`, in beats) to the region:

- `loopStart`, `loopLength` (also `/inc`), `loop` set it. Beats are rounded to the nearest step;
  a region is at least a step. A length past the pattern's end grows the pattern (whole beats:
  empty, nothing lost); a moved start keeps the length within the pattern.
- `end` (the clip's play end) sets the pattern's length as before, but while the loop is on only
  longer: the Launchpad's Clip Length view sends `loopStart`, `loopLength`, `end`, `start` for a
  range of pads, and its end must not cut the pattern. `start` other than 0 is accepted while the
  loop is on (the pattern plays from the region's start); with the loop off it is not applied
  (as before).
- Reported: `/clip/loop` (on), `/clip/loopStart`, `/clip/loopLength` from the region;
  `/clip/start` 0, `/clip/end` the pattern's beats.

## Tests

`tests/native/zynseq/test_pattern_loop.py` (playback, no stuck notes, loop off, locate, clamping,
state, the region changed while it plays), `tests/native/zynseq/test_record_ring.py` (recording and step entry into a region),
`tests/unit/test_qt_pattern_loop.py` (the editor's model), `tests/dbm/test_clip.py`,
`tests/dbm/test_launchpad.py` (the clip loop, the Clip Length view).
