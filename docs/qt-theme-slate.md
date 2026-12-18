# The Slate theme (Qt UI), modelled on the Electra One's screen

Status 2026-12-06 (branch `electra-theme`; named "electra" until 2026-12-06). `ZYNTHIAN_QT_THEME=slate` (or Admin > Theme) makes
zynthian look like the Electra One mk2's screen. Only the look changes: layout and behaviour are
tk's as in every theme ([qt-theme-development.md](qt-theme-development.md), "What a theme may
change").

## Design system

One set of rules for every screen (round 5, after a review against the unit's references). The
tokens are in `+slate/Theme.qml`.

**Palette roles** (ThemeBase's `paletteRed` ... `paletteWhite`, the Electra Editor's colours):

| Colour | Role |
|---|---|
| red F45C51 | selection (`select` = red x 0.5), back, record, mute, destructive |
| green 03A598 | confirm, play, meter low |
| orange F49500 | toggle on, warning, meter mid, playhead, clip progress |
| blue 529DEC | the default control accent, solo, links |
| purple C44795 | MIDI, modulation |
| white | main / chain, text |

A pad is its colour x 0.35 (`padIdle`) when idle, x 0.55 (`padOn`) with the lit strip when on.

**Greys**, only these: `g0` #000 ground; `g1` #1c1c1c card (tiles, cells, strips, keys, status
bar); `g2` #2b2b2b control in a card (buttons, legends, list header bands, fader tracks); `g3`
#4a4a4a outline (unselected tabs and empty slots only); `g4` #5a5a5a neutral fader, disabled
text, `g4Selected` #7c7c7c the selected strip's fader; text #fff, secondary (`textOff`) #a0a0a0.

**Shapes**: radius 4 (`radius`) for cards, pads, keys, buttons; 2 (`barRadius`) for bars; dots
and the top bar fully round. One gap (`cardGap`, 1.25 % of the height: 6 px at 480) between
cards (grid cells, launcher pads, tiles); list rows have none.

**Type** (Open Sans, from the font size F): value 1.6F Regular (`valuePx`); title and list F
SemiBold caps; name 0.75F SemiBold caps, at least 11 px at 480 (`namePx`); micro 0.6F (`microPx`:
pad corners, dB scale). Caps everywhere but values, body text and names the user gave.

**States**:

| State | Look |
|---|---|
| selected | the `select` fill |
| active container whose fill can't change (strip, pad, node) | a 2 px `frameActive` (red) frame, nothing else |
| on / playing | colour x 0.55 with the lit strip |
| idle | colour x 0.35, or `g1` |
| empty | `g0` with a 1 px `g3` outline |
| disabled | the content in `g4` on the unchanged card |
| inactive set (Grid layout) | `gridPagesDimOpacity` |

Shared tokens added for it (defaults keep the other themes as they were): `listRowFill`,
`listRowFrame`, `listHeaderFrame`, `tabFill`, `tabFrame`, `gridPagesBarHeight`,
`gridPagesBarTextSize`, `gridPagesBarWeight`, `gridPagesBarCaps`,
`gridPagesRowPlain`, `gridPagesGroupTitleCentred`; `ChainManagerMetrics.wrapChainTitles`.

## The look

- Black ground; controls flat, without plates, as on the unit.
- **Faders** (chain control's controller column, the grid layouts' cells, the Grid layout's
  cells): the value in large type, a fader bar under it (track: the control's colour at 30 %, the
  value from the origin in the colour, the firmware's `paintFaderTrack`), the name in small caps
  below, centred (the Electra Mini's Send LFO page is the model).
- **Lists**: the label in large type over a row of dots, the current one lit (the unit's list
  control).
- **Toggles / triggers** and the **keypad**: Electra pads (`paintPad`): a dark shade of the colour
  (35 %), lighter (50 %) with the lit strip down the left when on. Keypad keys dark grey, BACK and
  REC red, SEL and PLAY green, the cursor keys a darker grey; a lit LED as the strip (not on the
  cursor keys: no yellow state highlight).
- **Groups**: the grid layouts' pages as Electra groups (`paintStandardGroup`): a thin rounded frame
  in a dim shade of the section colour, the title centred in the top border in the colour; the
  selected page as the highlighted group (the title on a dark bar, the frame in full colour).
- **Mixer**: tk's mixer (`MixerScreen.qml`: Tk's geometry, the vertical label, the legend)
  restyled: each strip a card (the selected one framed in red) with the track's colour as a line
  along its top (the palette by chain, main white); the toggle and mute buttons Electra pads; the
  balance an Electra bar from the centre; the fader a wide Electra bar in mid grey (the selected
  strip's lighter; dark enough for the white label), so the two peak meters beside it read: green / orange / red zones up
  to the level, the peak hold as a line, a clip lamp on top; the label over the bar outlined; the
  legend a pad. The main bus the same, with tk's dB scale between bar and meters.
- **Launcher** (the PAD key): tk's launcher (the mixer's strips with a column of pads each,
  `+slate/MixerScreen.qml`), with fewer, larger strips (pads about 0.18 x the screen height
  square, about 1.8x the first electra launcher's; the rest scroll as in tk) and Electra pads
  (`+slate/LauncherPad.qml`) as the control view's cards: the grid's gap between them, an empty
  slot the card with a 1 px outline, a pad with a sequence a dark shade of its group colour,
  playing pads lighter with the lit strip, the selected one framed in red; Tk's pad greys and
  state colours mapped to the Electra's (`launcherColors`). The strips keep the mixer's toggle
  (R) and speaker pads on top, two slim meters beside them, the clip progress on the legend.
- **Main menu and add chain**: classic's 4x4 grids (the screens' four columns, tiles filling the
  screen, placeholder cells; `+slate/GridTile.qml` from classic's: icon above, small caps title
  below) as Electra menu buttons. Admin is a list in every theme.
- **Outlines**: none on cards, tiles, pads, strips, buttons, list headers and dialogs (`frame`
  transparent, `frameWidth` 0): the unit marks structure by fills. 1 px outlines only where the
  unit draws them: the Grid layouts' unselected tabs (`tabFrame`, the page buttons) and empty
  slots (cells of a page without a controller, empty launcher pads). The selection is the filled
  colour; the active chain's strip and the selected pad keep the red frame (the active marker);
  the grid's selected cell a bar at its left (`controlGridCurrentCap`).
- **Lists**: plain rows on black (no card, no gap), the selected one in `select`, section headers
  `g2` bands; the presets counter an Electra card (`+slate/SelectorControls.qml`).
- **Chain manager**: on black, no column lines, the chains' titles on one line shrunk to fit,
  the selected node framed in red (`+slate/ChainManagerMetrics.qml`, `+slate/ChainNode.qml`
  for chain control's side chain in the keypad layout).
- **Chain pane** (the daw layout's chain control column, docs/qt-layout-modes.md "The chain
  pane"): list cards (`g1`, radius 4, `chainPaneGap` apart) at least the finger size high, a
  strip at the left in the palette colour of the node's kind (MIDI purple, synth blue, audio
  green, special orange, the rest white; in the chains list the launcher's group colours), the
  selected one in `select`; the title in the name style (semibold caps), the subtitle (channel,
  chain name) in small type `textOff`; bypassed in `g4`; no lines between them
  (`+slate/ChainPaneItem.qml`). The buttons are the bar's (`BarButton`, the ◀ ▼ ▶ keys' plates).
- **Grid pages**: a title band (`g2`, the selected page's in `select`) with the title centred in
  caps in the section colour; no frames. The selected cell a red 4 px cap.
- **Electra layout frame**: tabs in the name style as high as the top bar, row numbers plain text (the active one `select`), group titles centred in caps in the
  section colour.
- **Keyboard**: opaque black, keys and dialogs at tk's sizes (no `dialogScale` of its own), its
  highlight green x 0.6 as the dialogs' YES; the selection is the red pad colour at half
  (`#7a2e28`, a pad that is on), the active frame red.
- **The page bar**: the top bar as the Electra's status bar, a dark strip with rounded ends, the
  title in bold caps (`+slate/TopBar.qml`, tk's bar with the strip), 0.75x tk's height (30 px
  at 480).
- **Active set**: the Grid layout dims the inactive control sets to `gridPagesDimOpacity`
  (the unit's default style; ThemeBase's tokens, unchanged).
- Controller widgets (envelope, filter, ...) on a dark navy ground with the curve in blue over a
  translucent fill, as the unit's scope / envelope panels.

## Files and tokens

Built on the base theme, tk (`BASES` in `zynqt/theme.py` has no entry: selectors `["slate"]`;
until round 2 it was on classic). Its sizes are tk's, from the font size F (`Theme.qml`), so it
scales with the screen as tk does; its own components replace tk's where those draw Tk's
colours or another look.

| File | |
|---|---|
| `zynqt/qml/+slate/Theme.qml` | the tokens (below) |
| `+slate/Controller.qml` | chain control's controller slot as an Electra fader / pad |
| `+slate/ControlCell.qml` | the grid4x6 / Grid layout cell: fader, list dots, pad |
| `+slate/ControlGridPage.qml` | a grid page as an Electra group |
| `+slate/KeyPlate.qml`, `KeyFace.qml` | keypad keys as pads; tk's labels and icons in white, the LED as the lit strip |
| `+slate/TopBar.qml` | tk's top bar with the page bar's strip and palette meters (a copy: keep it in step with `TopBar.qml`) |
| `+slate/MixerScreen.qml` | tk's mixer and launcher restyled (a copy: keep it in step with `MixerScreen.qml`) |
| `+slate/LauncherPad.qml` | a launcher pad (from classic's, its content and touch) as an Electra pad card |
| `+slate/GridTile.qml` | classic's main menu / add chain tile as an Electra menu button |
| `+slate/ChainPaneItem.qml` | an item of the daw layout's chain pane as an Electra list card |
| `fonts/Open_Sans/` | Open Sans Regular, SemiBold, Bold (OFL 1.1) |

Tokens: the palette is ThemeBase's `paletteWhite` ... `palettePurple` (the Electra's named
colours F45C51, F49500, 529DEC, 03A598, C44795, FFFFFF), so Electra pages and the rest of the UI
use the same colours; `controlGridColors` are these five, `controlGridChainColor` white,
`paletteBackground` black. `shade(c, k)` in the theme is the firmware's `Colours565::darker` (each
channel times k). Sizes: tk's formulas (list rows 1.8F, text F, keypad W / 5, ...), the top bar
0.75x tk's, the title 0.55 of it. tk components kept as they are: lists, the info pane (its stars
in Tk's colours), the chain manager's nodes. 

## Fonts and licences

The mk2 draws in Open Sans (SemiCondensed, weight 550; electra-one `host/hires/hires.cpp` maps
its faces to Open Sans and Liberation Sans). Open Sans is under the SIL Open Font License 1.1:
the static Regular, SemiBold and Bold (3.003) are vendored in `fonts/Open_Sans/` with `OFL.txt`
(fontconfig finds them through the `fonts` link the install creates). No SemiCondensed face is
used (Qt can't narrow a static face; names are SemiBold at normal width). Nothing is copied from
the firmware's bitmaps or from electra-one's sources (GPL-3.0); only colours, radii and the
drawing rules were read.

## What still differs from the unit

- The value text's size follows zynthian's cells: the Grid layout's 6 x 6 rows at 800x480 are
  lower than the unit's, so values are smaller than on the Electra.
- The Grid layout's group labels, tabs and row markers are `GridPages.qml`'s (shared, token
  driven): its groups keep their line style, not the framed groups of the grid pages.
- The status area is tk's (two slim meters, the heart); tk's lists have no cards.
- No dials: zynthian's controllers are all drawn as faders, lists or pads.
- Mixed-case values ("Off", "Sine") as zynthian gives them; the unit shows what the preset says.
- The page bar is at the top (zynthian's layout); the unit's is at the bottom, thinner, with the
  title centred in mixed case.
- v5's controller column draws lists as faders (ControllerProxy has no list data); the grid and
  Grid layouts draw them as dots.

## Compared with the unit (round 2, prioritised)

Against send-lfo1.png and euclidean1.png (probably hardware), the emulator fixtures and the
firmware's LookAndFeel. Done in round 2: 1-3.

1. Mixer: classic's white handles and grey slots, nothing of the unit's look. Now tk's mixer
   with Electra vertical faders, pads and cards (and the whole theme on tk).
2. Top bar: much taller than the unit's status bar (22 of 600 px). Now 0.75x of round 1.
3. Keypad: every key in a palette colour, busier than the unit's mostly grey pads. Now grey, with
   only BACK / SEL / REC / PLAY coloured.
4. Electra-layout groups: a line and a small label (the shared GridPages), not the unit's
   framed groups with the title in the border (open: needs a shared hook).
5. v5 list controllers as faders instead of the label over dots (open: needs list data in
   ControllerProxy).
6. Lists and menus: zynthian's large left-aligned rows; the unit's menus are small centred caps
   on dark buttons (kept: zynthian's lists need the room for long names).
7. Electra-layout values smaller than the unit's (zynthian's 6x6 rows at 800x480 are lower).

## Screenshots

zynthian-stuff `screenshots/electra-theme/` (private): `before-*` tk, `after-*` electra, at
800x480 (keypad off) and 1280x800: mixer, chain control (v5, grid4x6, Grid), main menu, admin,
presets, chain options, a confirm dialog, the keyboard, the keypad (1280x800, docked).
