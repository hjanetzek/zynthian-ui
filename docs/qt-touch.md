# Touch settings of the Qt Quick UI: finger size and multitouch

Two settings say what the touchscreen is like, both in **Admin > Screen**:

| setting | what it says | saved as | details |
|---|---|---|---|
| **Touch Size** | how large a finger is: touch targets in physical mm (9 mm at 100 %, 70 % to 200 %) | `ZYNTHIAN_UI_TOUCH_SIZE` | docs/qt-theming.md "Finger size" |
| **Multitouch** | whether the screen takes several fingers at once: Auto (detected), On, Off | `ZYNTHIAN_UI_MULTITOUCH` (empty: auto) | below |

With a multitouch screen (the Duet, phones, most tablets and capacitive panels) zynthian plays
like an instrument: a four-finger chord on a widget's keys (the Duet's FM1Player, below), a fader
held while another one moves, a pinch zoom, COPY held while pads are tapped. Many kits' screens
can't do that (resistive, single-touch), nor can a mouse on a desktop. Then the UI knows it and
offers **single-touch ways** for what needs two fingers; with multitouch nothing changes.

The website (zynthian-ease) shows it: `docs/assets/screens/duet/enterprise-fm1player.webp`, four
fingers holding a chord on FM1Player's own widget on the Duet (the EASE theme, id `enterprise`); its page
`docs/whats-new/multitouch.md` is the user's side of this one.

## The setting

- **Admin > Screen > Multitouch (Auto: on)**: the list offers **Auto** (with what the detection
  found, asked again when the list opens: "Auto (on: multitouch screen hid-over-i2c 27C6:0E31)"),
  **On** and **Off**. Applied at once (no restart) and saved.
- `ZYNTHIAN_UI_MULTITOUCH`: `auto` / empty (default), `on`, `off` (also `1` / `0`, `yes` / `no`).
- Code: `zynqt/multitouch.py` (parse, detection, the state), `ZynUI.multitouch` /
  `multitouchMode` / `setMultitouchMode` / `detect_multitouch`, QML `zyn.multitouch` and
  **`Theme.multitouch`** (Main.qml binds it; themes and components read the Theme one, the
  playground sets it), Python `zynqt.multitouch.current()` (screens and models without the UI
  object: the pattern editor, the Grid layout's gestures; True without a UI, e.g. in tests).
- The theme playground has a "Multitouch" switch (chain control's section).

## Detection (auto)

At start (logged: `Multitouch detection: yes (multitouch screen ...)`, then `Multitouch on (Auto)`)
and whenever Admin's list opens:

1. **The kernel's input devices** (`/proc/bus/input/devices`, readable without the input group): a
   touchscreen as udev's `input_id` tells one: absolute X / Y with `INPUT_PROP_DIRECT` or
   `BTN_TOUCH`; not a pen (`BTN_TOOL_PEN`: a tablet), not a touchpad (`INPUT_PROP_POINTER`, or
   `BTN_TOOL_FINGER` without DIRECT), not an absolute mouse (mouse buttons without MT axes: QEMU's
   virtio and USB tablets, VMware's mouse). **Multitouch** if it has `ABS_MT_SLOT`
   (protocol B) or `ABS_MT_POSITION_X` (protocol A); a resistive screen (ads7846, ...) has only
   `ABS_X` / `ABS_Y`. The bitmaps are read with the kernel's long size (uname), so a 32-bit
   userland on a 64-bit kernel reads them right.
2. **Qt's input devices** (`QInputDevice.devices()`: `TouchScreen`, `maximumPoints() > 1`) when the
   kernel lists no touchscreen (a nested or remote session, another OS).
3. Neither: **off** (a mouse).

Why the kernel first: **Qt's Wayland backend doesn't know the touch point count**; it reports 10
for every touchscreen (`qwaylandinputdevice.cpp`: "TODO number of touchpoints"), so under Wayland
(Nura's niri / cage sessions) a single-touch screen would look like a multitouch one. Under xcb
(XInput2's touch class) and eglfs (evdevtouch reads the slots) Qt's count is right, and the
kernel's agrees.

| device | kernel | Qt | auto |
|---|---|---|---|
| Lenovo Duet (niri, Wayland) | `hid-over-i2c 27C6:0E31`: DIRECT, MT slots (its stylus: a pen, left out) | 10 points (Wayland's fixed value) | **on** |
| V5 kit, official 7" / capacitive DSI | DIRECT, MT slots (ft5x06, goodix) | 10 / the real count | on |
| resistive kit screens (ads7846, ...) | ABS X / Y, BTN_TOUCH, no MT | 1 (xcb, eglfs); 10 under Wayland | **off** |
| desktop, mouse | none (a touchpad is POINTER) | none | **off** |
| QEMU VM (virtio / USB tablet) | none (a tablet with mouse buttons is an absolute mouse, as udev says) | none | **off**; `tools/vm/mtouch.py` (uniwidgets) makes a uinput MT screen: on |

Hotplug: Qt 6 has no signal for new input devices; a screen plugged in later is found when
Admin's list opens (or at the next start).

## Where the UI uses several fingers (inventory)

| where | what multitouch does | needs it? | without multitouch |
|---|---|---|---|
| uniwidgets declarations (`DeclView.qml`, `Touch.qml`: each item grabs its own touch point) | a chord on `zw.Momentary` keys (FM1Player's keyboard), a fader held while a button is tapped | **yes** for chords | keys latch: proposal for uniwidgets, below |
| uniwidgets `StepGrid.qml` (MultiPointTouchArea) | several steps held at once | no (benefit) | one at a time |
| Grid layout's widget cells (`GridWidgetCell.qml`, MultiPointTouchArea, ids 0-9; `WidgetGestures`) | each finger its own stream to the Lua widget; **fine** knob turns while another finger rests on the cell; two dragging fingers turn two knobs | **yes** for fine | **done**: a press that rests 0.5 s (`FINE_HOLD_MS`) before its drag turns fine |
| pattern editor (`PatternPinch.qml`) | pinch zoom | **yes** on touch (the kit: K2; the menu: Grid zoom) | **done**: zoom out / in on the daw bar (MORE's list when the slots are full) |
| arranger (`ArrangerScreen.qml` PinchHandler) | pinch zoom | no: the bar has zoom out / in | – |
| launcher COPY / PASTE (`docs/qt-daw-actions.md` "Copy and paste by touch") | hold the button, tap pads with another finger: one-shot | no: a quick tap arms the mode (one finger), a long press is clipboard 2 | works as it is (tested: `test_launcher_copy_and_paste_need_one_finger`) |
| mixer faders, chain control's cells, the controller column (a DragHandler each) | several faders / knobs moved at once | no (benefit) | one at a time |
| note view's keyboard (`PianoKeyboard.qml`, a TapHandler per key) | chords | not yet (nothing listens to its keys) | the trainer will need a latch too |
| the touch keypad (`Keypad.qml`, a TapHandler per key) | two keys held at once | no: the V5's functions are single keys, bold / long presses, ALT as a mode | – |
| pad / processor long presses (`PadHoldRing.qml`), SnapAxis drags and flicks, sheets, the daw bar's held actions (SELECT held: all notes; ↺ held: undo all) | one finger | no | – |

## uniwidgets (proposals, not done here)

zynthian-ui tells widgets about the device in two places:

- **Python**: `zynqt.widget_shim.set_host_info(multitouch=...)` keeps `{"multitouch": bool}` and
  calls the hook's **`uniwidgets.hook.set_host_info(info)`** if it has one (when the hook loads
  and on every change). `widget_shim.host_info()` has the last one.
- **QML**: `zyn.multitouch` (context property of every engine) and `Theme.multitouch`.

Proposed for uniwidgets (its runner already has the pieces: `zw.Momentary(latch=True,
long_latch=..., long_ms=450)`, `self.latch_arm()`, the "long-press latch opt-in" of 8ef3fde):

1. `uniwidgets.hook.set_host_info(info)`: keep it in the runtime (e.g. `Runtime.multitouch`, a
   host property the standalone runner sets from Qt's devices or a `--single-touch` flag).
2. Without multitouch, **latchable keys latch on a long press** (as `long_latch=True`, whatever
   the declaration says, for `latch=True` momentaries: a chord is built a key at a time, a tap lets
   a latched key go), and the latch arm (`latch_arm()`, a HOLD / LATCH key of the widget) is
   shown where a declaration offers it. With multitouch: unchanged (a hold of any length stays a
   plain hold, a firmware's own hold gestures).
3. A small "latched" mark on held keys (MomentaryKey has `latched` in its state) so a chord left
   latched is visible; a "release all" for the widget (an existing CUIA such as ALL_NOTES_OFF lets
   go of the latches too).
4. The Tk shim (`TkWidgetArea.qml`) passes one point anyway (Tk widgets are single-touch).

## Next

- uniwidgets: the proposals above (ask first: a separate repo).
- The note view's keyboard (the piano trainer): the latch scheme of the widgets when it plays.
- Lua widgets (Grid layout): the state could reach the scripts (an Anton host flag) so presets
  offer their own single-touch ways.
- A hint on first use of a two-finger gesture without multitouch ("Single touch: hold still, then
  drag for fine")? Only if users miss the resting press.
