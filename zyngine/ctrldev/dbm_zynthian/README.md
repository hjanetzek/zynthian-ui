# DrivenByMoss on Zynthian

zynthian controller drivers (ctrldev) which run DrivenByMoss controllers on zynthian: the core runs
the controller, zynthian is its DAW.

The drivers live in zynthian-ui (moved from `backends/zynthian` of
[drivenbymoss-rust](https://github.com/hjanetzek/drivenbymoss-rust) on 2026-11-25, with their
history). The core (the native library `libdrivenbymoss.so`), its Python binding `drivenbymoss`,
the reference host `dbm_host` and the protocol
([doc/TYPED_PROTOCOL_PLAN.md](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/TYPED_PROTOCOL_PLAN.md)) stay in drivenbymoss-rust and come
from the drivenbymoss package. Plan and state: [doc/ZYNTHIAN_PLAN.md](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_PLAN.md),
analysis: [doc/ZYNTHIAN_INTEGRATION.md](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_INTEGRATION.md) (both in drivenbymoss-rust);
here: [docs/dbm/](../../../docs/dbm/) (the CPU profile).

## Layout

| Path | Content |
| --- | --- |
| `zyngine/ctrldev/` | The driver base `zynthian_ctrldev_base_dbm.py`, one module per controller (`zynthian_ctrldev_dbm_*.py`), the model adapter package `dbm_zynthian/` (this folder) |
| `tests/dbm/` | The tests without the zynthian UI (`run_tests.py`), the conformance scenarios against the adapter (`zyn_conformance.py`) |
| `docs/dbm/` | The CPU profile: `ZYNTHIAN_CPU.md` |

## Finding DrivenByMoss

`dbm_zynthian.import_dbm` (run when the package is imported) finds the Python packages
`drivenbymoss` and `dbm_host`: on the Python path, else in `$DBM_PYTHON_DIR`, else in
`/usr/share/drivenbymoss/python` (the drivenbymoss package). The binding loads the native library
from `$DBM_LIBRARY`, which defaults to `/usr/lib/drivenbymoss/libdrivenbymoss.so` (the package).
The core loads libdbm_nihost (the Maschines in-process) itself.

- On a device: the drivenbymoss package; nothing to set.
- For development: a drivenbymoss-rust checkout, built with `cargo build --lib`:
  `DBM_PYTHON_DIR=<drivenbymoss-rust>/bindings/python` and
  `DBM_LIBRARY=<drivenbymoss-rust>/target/debug/libdrivenbymoss.so`.

Then `import_dbm` compares the binding's protocol (`drivenbymoss.protocol.VERSION_MAJOR` and
`HASH`) with the library's (`dbm_protocol_info`). On a different major version or table hash it
logs an error ("DrivenByMoss: the library … has protocol …: the dbm drivers are not loaded") once
and raises `DbmProtocolError` (an `ImportError`): zynthian's ctrldev manager then skips the dbm
driver modules and loads the others. Install a binding and a library of one build to fix it.

Controllers: the Novation Launch Control XL; the Native Instruments Maschine Mk2 and Maschine JAM
(in-process, below); the Novation
Launchpad X, Mini MkIII, Pro Mk3, Pro and MkII on their MIDI ports. zynthian's own Launchpad
drivers (on the DAW ports) autoload; pick "DrivenByMoss Launchpad …" in the MIDI device options
of the MIDI port (`Launchpad X IN 2`), which then unloads zynthian's driver of that device
([plan §7b](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_PLAN.md)). The MkII has no zynthian driver and autoloads.

The core's browser browses the banks and presets of the active chain's current processor (the
Mk2's BROWSE: knob 1 the bank, knob 8 the preset, ENCODER PUSH loads, BROWSE again cancels);
meanwhile zynthian shows its preset view of that processor ([plan §3.7](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_PLAN.md)).
With zynthian's Preset Preload on, the preset under the cursor sounds, also after a bank change;
cancel brings back the bank and preset loaded before. The Mk2's knobs move one entry per knob
event (the core's browse mode), fast on knobs without detents; the encoder steps one per click.

On the Mk2 the group button of the "+" track (after the last chain) opens zynthian's Add Chain
view and the browse mode on its entries (the encoder moves, zynthian's grid follows; ENCODER PUSH
picks the chain type, BROWSE cancels); then the browse mode continues with zynthian's engine
screen (knob 1 the category, the encoder the engine; PUSH picks it, BROWSE goes back to the chain
types). zynthian then asks for the MIDI channel of a MIDI chain, or adds the chain at once
([plan §3.7b](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_PLAN.md)).

Knobs (relative changes) move stepped parameters (on/off switches, labels, integers) by whole
steps: a short turn switches a toggle (right on, left off) or moves one label
([plan §7](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_PLAN.md)).

The Maschines run in zynthian's process: zynthian's ctrldev manager loads their drivers without a
MIDI port when the device is in `/sys/class/hidraw`
([doc/ZYNTHIAN_INTEGRATION.md §10](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/ZYNTHIAN_INTEGRATION.md)), and the core drives the device itself
(`device_transport`: libdbm_nihost, its reading thread, the device's hello and gone, the LEDs and
displays after each tick). The dbm-nihost daemon and its MIDI ports are not used.

The drivers read zynthian at two rates: the transport, the meters, the playing notes and steps on
every tick, the rest at once after a change signal of zynthian or a command of the controller,
else 4 times a second ([docs/dbm/ZYNTHIAN_CPU.md](../../../docs/dbm/ZYNTHIAN_CPU.md)). Send levels and processor parameters changed in
zynthian's UI therefore reach the controller within 250 ms.

The drivers use zynthian-ui's PipeWire port names, the `dev_in_2_dev_out` fix and
`getTransportState` in `zynseq.h` (all in this repository).

## Notes: the core's JACK note input

The core plays a controller's notes itself, in real time (`dbm_enable_jack_note_input`, which
`dbm_host.Bridge.start` calls from `Bridge.jack_note_input_name`, and fails if refused;
`dbm_zynthian/jack_notes.py` has the names): when the controller starts,
it opens the JACK client `dbm_<model>` (the driver module's name after `zynthian_ctrldev_dbm_`:
`dbm_push2`, `dbm_maschine_jam`, `dbm_launchpad_x`) with `in_1` (the controller's MIDI) and `out_1`
(the notes after the note inputs' filters and key and velocity tables, poly and channel pressure, MPE
member channels with the MCM, the core's own notes: chords, note repeat, previews). Non-MPE notes go
out on the cursor track's MIDI channel: the drivers report each chain's (`/track/{n}/midiChannel`).
The driver plays no notes. While the note input is enabled the controller's input comes from `in_1`:
the driver's tick thread lets the core read it every 4 ms (`dbm_poll_devices`). The client opens when
the controller starts and closes (after note-offs) when it stops or restarts and when the JACK server
goes; autoconnect connects it again by name.

- **A controller on a MIDI port** (Push, Launchpads, Launch Control XL): the client is the driver's midiproc, owned by the core (`set_external_midiproc` in
  `zynthian_ctrldev_base.py`). While it is there, autoconnect connects the controller's port to
  `in_1` and `out_1` to the controller's zmip, and the driver routes the zmip to the chains while the
  client's ports are there (`jack_note_input_ports`): the notes
  reach them as any keyboard's, with the device's settings (active chain or MULTI, "MPE device" and its
  zone with "MPE input here" on a chain, filters, MIDI learn, pattern and step recording through the
  zmip's route to zynseq). The device keeps its uid. The driver only keeps the zmip's notes as the
  playing notes (the pads light). Without the client (the controller asleep, the JACK server gone) the
  controller's port goes to its zmip directly, kept from the chains, and the driver gives its MIDI to
  the core.
- **A controller without a MIDI port** (the Maschines over libdbm_nihost): `out_1` is a MIDI input
  device of its own, named after the driver (uid `dbm_<model>:out_1`); no driver loads on it. Its
  settings are a device's as above; the ctrldev manager shows its MIDI to the driver (playing notes).

A new device without a stored state starts in active chain mode.

## The host's pages (chain control's grid)

With zynthian-ui's grid module (`zyngui/zynthian_control_grid_data.py` with `chain_pages` and
`shared_selection`) a controller with a grid (the Maschine JAM:
Select + SONG) shows the active chain's controller pages as zynthian's grid layouts do, and its
selection is chain control's: a press on a cell selects its page and cell on zynthian's screen,
a change on the screen moves the controller's highlight (`dbm_zynthian/host_page.py`,
[doc/HOST_PAGE_PLAN.md §12](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/HOST_PAGE_PLAN.md)). Without that module (a stock zynthian)
the host-page commands are not declared and the controller has no host source.

An engine's surface sections (`zynthian_engine.get_surface_sections`: pads and encoders of its own,
e.g. a virtual grid and arc) follow the processor's parameter pages as host pages of its own
section: a pads section a page per window of the surface's pads (the JAM: 8 x 8 windows, a press
goes to the engine with the pad's place in the whole section, the brightness as `HostCellLevel`),
an encoders section fader cells on the strips (turns and touches go to the engine). The engine
hears `surface_shown` while a surface shows one of them.

## Snapshots: the ZS3s on the pads

The core's `snapshots` feature (area 0x0E / 0x8E; the Maschine JAM's snapshot view, Select +
SONG) shows zynthian's ZS3s (`dbm_zynthian/snapshots.py`), **by program number**: pad i (0..63)
is the ZS3 bound to program change i on any channel (`*/i`), the one program change i recalls.

- Pad = load, SHIFT + pad = store (overwrites at once, as zynthian's "Update"; an empty pad
  creates `*/i`), CLEAR + pad = delete (no confirmation). Through the CUIAs `ZS3_LOAD`,
  `ZS3_SAVE`, `ZS3_DELETE` (zynthian's UI thread); ignored while zynthian is busy.
- Reported: count 128 (the program slots), appendOnly false (every empty pad is a store
  target), the active pad (the last ZS3 if it is a `*/P` one), exists and the title per pad; no
  colours.
- **Not on the grid:** ZS3s without a program number (`zs3-N`, "Save as new ZS3"), channel
  bound ones (`C/P`, MIDI learn on a channel), programs 64..127, and the default state `zs3-0`
  (it is not program 0: program 0 is `*/0`, pad 0).
- Entering the view shows the ZS3 screen (`TOGGLE_SCREEN zs3` if it isn't shown; not
  `SCREEN_ZS3`, which turns on program change learning).
- Changes on zynthian's side arrive with `SS_ZS3_LIST` (zynthian-ui with it), `SS_SAVE_ZS3`,
  `SS_LOAD_ZS3`, or the slow pass.

## Device IDs from the environment

`ZYNTHIAN_DBM_DEVICE_<MODEL>` (the driver module's model, upper-cased, e.g.
`ZYNTHIAN_DBM_DEVICE_MASCHINE_JAM`) replaces a driver's device IDs: a comma-separated list of
zynthian device IDs, e.g. a simulator's ports (the Maschines have none of their own). Read when the
driver module is loaded. The in-process HID matching (`hid_ids`) stays.

## Running zynthian against a DrivenByMoss checkout

```sh
cd <drivenbymoss-rust> && cargo build --lib
DBM_PYTHON_DIR=<drivenbymoss-rust>/bindings/python \
DBM_LIBRARY=<drivenbymoss-rust>/target/debug/libdrivenbymoss.so \
    <zynthian-ui>/desktop/zynthian_desktop.sh
```

## Tests

From zynthian-ui's root:

```sh
export DBM_PYTHON_DIR=<drivenbymoss-rust>/bindings/python
export DBM_LIBRARY=<drivenbymoss-rust>/target/debug/libdrivenbymoss.so
python3 tests/dbm/run_tests.py [-v]        # or ./run_tests.sh dbm [-v]
python3 tests/dbm/zyn_conformance.py launchcontrol_xl track_mix [phase|all]
python3 tests/dbm/zyn_conformance.py maschine_mk2 global 2
python3 tests/dbm/zyn_conformance.py maschine_jam session 3
```

Without `DBM_PYTHON_DIR` they use the installed drivenbymoss package; without either,
`run_tests.py` exits with 77 ("skipped"). They need plain Python 3.11+ (no JACK, no zynthian
dependencies: `tests/dbm/zynstubs.py` stands in for them, so pytest doesn't collect them:
`tests/dbm/conftest.py`). `$ZYNTHIAN_UI_DIR` runs them against another zynthian-ui checkout
(default: this one). The conformance tests also need the profiles of the Bitwig setups
(`~/.local/share/dbm-conformance/profiles/<setup>`, or `DBM_PROFILE_DIR`).
`tests/integration/test_ctrldev_drivers.py` (pytest) also runs the dbm drivers through its
contract when DrivenByMoss is found, and skips them otherwise.

The drivers talk to the core in the binary protocol only ([doc/TYPED_PROTOCOL_PLAN.md](https://github.com/hjanetzek/drivenbymoss-rust/blob/main/doc/TYPED_PROTOCOL_PLAN.md): one buffer
of records per report and per call, exact doubles), as `dbm_host`. The handled commands are
passed to the core, which derives the command features from them: the transport and the clip
launcher only with zynseq.

## Parameter values: polling, and zynthian's CC feedback broker

Checked 2026-11-21 against zynthian-ui on upstream tomita 3dbab929 (main 84de173ff).

- The driver reads parameter values itself on its tick thread (`dbm_zynthian/model.py`:
  `zctrl.value`, `zctrl.get_value2label()`), and the core compares them with what the device
  shows, as with Bitwig. That stays the model: no push notifications needed.
- Don't use `zctrl.is_dirty` for this: zynthian's UIs reset that flag when they redraw, so whoever
  reads it first consumes the change.
- zynthian no longer has per-controller value callbacks: upstream added a callback list
  (91d51107) and replaced it with the CC feedback broker (`zyngine/zynthian_cc_feedback.py`,
  d6d08865, 6f18babb). `zctrl.feedback` is the broker while the controller is bound to a
  registered device.
- The broker sends the values of MIDI-learned bindings (and bindings a driver sets with
  `set_bindings()`) back to devices that register their MIDI input with
  `register(zmip, cb, value)`; `cb(zctrl, chan, cc)` runs in whatever thread set the value. It
  doesn't fit DBM: it is keyed by MIDI input, so HID devices without a MIDI port (the Maschines)
  can't register, and DBM shows pages of parameters and the mixer rather than CC bindings.
- **Don't register a DBM-driven device with the broker.** It would send CC values to the device
  and compete with DBM's own LEDs and displays. The drivers don't register now.
- Possible later use: if a DBM-driven MIDI controller should also show a binding the user made by
  MIDI learn (an LED ring on a learned knob), registering with a `value` function that gives that
  device's representation is the built-in way to do it.
- **DEV-COMPAT(drivenbymoss<host-pad-mode cfa8055)** in `host_page.py` (`HOST_CELL_NOTE`) and
  `reporter.py` (`CHANNEL_PAD_SURFACE`): `getattr(M, ..., None)` and their `is not None` checks
  are for the drivenbymoss package before drivenbymoss-rust's host-pad-mode (HostCellNote,
  ChannelPadSurface, HostPageSurface's mode). Once the package has them, use the keys directly and
  drop the checks; in `tests/dbm/test_host_page.py` the surface strings' `MODE` (" controls" only
  with bindings that have `HostSurfaceMode`) becomes part of the strings.
