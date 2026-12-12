# The note view

A sequence's notes falling onto a piano keyboard, following zynseq's play position: phase 3 of the
zynkids plan (arranger + MIDI import + note view = the prototype), and a DAW view of its own. Input
and matching (the trainer) are not part of it.

## Reaching it

- The arranger's bar: **NOTES** shows the arranger's song as notes (`note_view`); there **ARRANGE**
  goes back, **SONG** picks another song, zoom out / in change the look-ahead.
- A launcher pad's sheet: **Show as notes**.
- STEP is lit on it (the sequencer's views); STEP from it goes to the pattern editor or the arranger
  (the one shown last). ▶ ■ and the arrows are the arranger's (play, stop to the start, bars).
- Keypad layout: no button (as the arranger).

## The screen

- **Keyboard** at the bottom (`PianoKeyboard.qml`), 1.6 to 3.2 finger sizes or 22 % of the
  height: the song's key range widened to whole octaves (C to C), at least two octaves (25 keys).
  The keys of the notes sounding are lit in their track's colour. Each key emits
  `keyPressed(note, velocity)` / `keyReleased(note)` (to `NoteView.keyPressed`, which does nothing
  yet: the trainer will send them as notes and match them).
- **Lanes** above it: a column per key (white keys full width, black keys narrower, darker), a line
  at each C. **Notes** as bars in their key's column, length = duration, in the track's colour (the
  launcher group of its channel, as the arranger; later per hand), falling to the **hit line** (the
  keyboard's top edge) where they are due. Top left: the time and the tempo.
- **Look-ahead**: the seconds from the top of the lane to the hit line, 1..12 s (default 4), the
  zoom (bar buttons; the playground's sidebar).

## Decisions

- **Time in seconds, not beats.** The notes fall at a constant speed (lane height / look-ahead,
  pixels per second): a note takes the same time from the top to the hit line at any tempo, so the
  reading distance (how much warning a player gets) stays the same; a slower passage is spread out
  (longer bars, wider gaps) exactly as it takes longer to play. Per beat, a tempo change would
  speed up or slow down the fall itself. The beats from zynseq become seconds through the
  sequence's tempo map (`TempoMap`, from the timebase as the arranger reads it).
- **Only a window of notes in QML.** `NoteWindow` (a list model) holds the notes from 1 s before
  the position to the look-ahead x 1.2 + 0.5 s; each poll (40 ms) appends the notes coming into it
  and removes those that ended (rows: QML creates and destroys only those delegates); a jump back
  (locate, restart) resets it.
- **One offset per frame.** The notes are placed once by their start in seconds inside a container;
  per frame only the container's y moves (`PlayClock`: the polled position extrapolated at 1 s per
  second while playing, as the arranger's playhead). No model change, no binding per note per
  frame.
- **Rectangle + Repeater suffices** (measured below): the per-frame cost doesn't depend on the
  number of notes in view; what costs is creating delegates when many notes enter at once (loading
  a dense song, a large look-ahead jump). A custom item / Shape would only be needed if the Duet
  shows hitches there.
- The keys lit come from Python (the window's notes sounding at the polled position, 40 ms steps),
  not per frame in QML.

## Performance

Real UI in the QEMU VM (Qt UI, OpenGL through the host GPU, 1280x800, daw layout), frame intervals
from `frameSwapped` while the song plays, CPU of zynthian's threads (`tools/thread_cpu.sh`):

| song, look-ahead | notes in view | fps | frame interval p95 / max | render thread | Python |
|---|---|---|---|---|---|
| two_hands (2 tracks), 4 s | 37 | 60.0 | 17.5 / 19.1 ms | 4.6 % | 4.1 % |
| two_hands, 12 s | 96 | 60.0 | 17.6 / 19.8 ms | 4.9 % | 4.4 % |
| Bladerunner (15 tracks), 4 s | 206 | 60.1 | 17.2 / 19.1 ms | 5.1 % | 3.9 % |
| Bladerunner, 6 s | 306 | 60.0 | 18.0 / 27.6 ms | – | – |
| Bladerunner, 12 s | 439 | 54.5 | 18.2 / 245 ms (5 frames > 25 ms) | 5.6 % | 5.5 % |

The long frames are at the start (the window filled with ~400 notes in one go: delegate creation);
steady playing is at 60 fps. Not measured on the Duet (Panfrost, XWayland without glamor): the
playground shows the frame times of the last 2 s and the notes in view
(`desktop/theme_playground.sh --screen notes`) for that check; the per-frame work there is the same
single transform. If the Duet hitches when notes enter, the next step is creating the bars
incrementally (a few per frame) or drawing them in one custom item.

## Hooks for views built on it

The on-screen keyboard's keys go into zynthian's MIDI path as a USB keyboard's (the active chain's
channel, or `play_channel`) and to `key_listeners`; `NoteWindow.set_mark(i, mark)` marks a note
(drawn by the screen's `noteStyle` / `noteOpacity`); `extra_actions` adds bar actions; the screen
exposes `keyboard`, `scroller`, `laneItem`, `clockPos`. The rate follows zynseq's tempo factor and
stops at a hold point. Used by the zynkids trainer.

## Model

`zynqt/models/note_view.py`: `NoteView` (screen object and QML model, `zyn.noteViewModel`; the song
is the arranger's: its sequence, backend and transport), `NoteWindow`, `TempoMap`, `song_notes()`
(all notes of a sequence from zynseq's state: patterns at their positions, step + offset),
`key_range()`. The playground's fake: `fakes.note_view()` (the fake arranger's song; its clock
follows the song's tempo map).

## Tests

`tests/unit/test_qt_note_view.py`: the tempo map both ways, the key range, the window moved by rows
(inserts, removes, the reset on a jump back), the model on the fake (title, tracks, key range,
playing in seconds, lit keys, look-ahead, a pad's sequence), and `NoteViewScreen.qml` offscreen (tk,
slate): a key per note of the range, the delegates = the window, the first note due at the hit
line, the notes falling while playing, keys lit.
