# zynthian on a Linux desktop

zynthian runs as an application on a desktop (Arch, Alpine/postmarketOS, Debian, ...): no splash
screens, no system management, JACK from the desktop (PipeWire with pipewire-jack, or jackd).
The launcher is `desktop/zynthian_desktop.sh`; the directory layout is in
`desktop/zynthian_desktop_env.sh`. Everything zynthian writes is the user's:

| What | Where |
|---|---|
| configuration | `~/.config/zynthian` (`zynthian_envars.sh`, `engine_config.json`, MIDI profiles, ...) |
| my-data (snapshots, presets, captures) | `~/.local/share/zynthian/my-data` |
| user plugins, widget bundles | `~/.local/share/zynthian/plugins` |
| source mode only: venv, jalv | `~/.local/share/zynthian/venv`, `~/.local/share/zynthian/sw` |

There are four ways to run it. All of them use the same configuration and data, so only one
zynthian runs at a time (the second launcher waits, `run_checkout.sh` refuses).

## 1. The packaged zynthian

With the packages installed (Arch: arch-builds' `zynthian-ui`, `zyncoder`, `zynthian-jalv`,
`zynthian-data`, `zynthian-help`, `zynthian-sys-config`, `zynthian-desktop`; Nura: `zynthian-ui`):

```sh
zynthian-desktop-qt        # the menu entry "zynthian (Qt)": the Qt UI in a window
zynthian-desktop           # the menu entry "zynthian": the UI the configuration chooses
zynthian                   # the bare launcher (/usr/bin/zynthian), no JACK check or LV2 rescan
```

`/usr/bin/zynthian` sets `ZYNTHIAN_DIR=/usr/share/zynthian`, `ZYNTHIAN_LIB_DIR=/usr/lib/zynthian`
and `PYTHONPATH=/usr/share/zynthian/python` and runs the packaged
`/usr/share/zynthian/zynthian-ui/desktop/zynthian_desktop.sh`. `zynthian-desktop` adds what a
desktop needs: a check for a JACK server, `PIPEWIRE_LATENCY` (see below), a rescan of the engine
list after LV2 plugins changed, and with `--ui qt` a window with the desktop's decorations.

## 2. A checkout on the packaged runtime (everyday development)

`desktop/run_checkout.sh` runs this checkout's Python (`zynthian_qt_main.py`, zyngine, zyngui,
zynqt, zynconf, ..., and the zyncoder Python of the `zyncoder` link) on everything else from the
packages. Nothing to build or set up:

```sh
cd ~/src/zynthian-ui                         # with zyncoder cloned next to it (the zyncoder link)
desktop/run_checkout.sh                      # the Qt UI in a window, 960x600
desktop/run_checkout.sh --size kiosk         # 1280x800, the Duet's logical size
desktop/run_checkout.sh --fullscreen         # the kiosk: full screen, no decorations
desktop/run_checkout.sh --theme tk           # a theme, whatever Admin > Theme says
desktop/run_checkout.sh --headless           # no window: headless labwc, 1920x1200 at scale 1.5
desktop/run_checkout.sh --native checkout    # the libraries this checkout built, see below
desktop/run_checkout.sh --help
```

Stop it with Ctrl+C, the UI's Power > Exit or by closing its window (Qt UI: as Exit, status 101):
zynthian saves its state (last_state) and stops its engines. The log (ZYNTHIAN_LOG_LEVEL=20) has a
`last state:` line for every save or delete, with the reason (exit code, before clean all, before
loading a snapshot), and a `start:` line saying what a start loaded (the last state, the default
snapshot or none). A crash (status 1) keeps the last state as recovery.zss instead. A failure
before the last state is read — a broken installation: a native library, one of its symbols or a
module missing, e.g. zynthian-ui newer than its libzynseq — exits with 204 instead: the launcher
says the installation looks broken, tries twice more and keeps the last state where it is.

**Autosave and recovery** (both UIs): while the state differs from the last snapshot saved or
loaded, zynthian writes it to `snapshots/autosave.zss` every 90 s (`ZYNTHIAN_UI_AUTOSAVE_SECONDS`,
0 = off), only while it isn't busy (a snapshot load, an engine start, the exit). A clean exit
(Exit, closing the window, RESTART_UI, SIGTERM) saves the last state and removes the autosave; a
snapshot save removes it too (the state is in a file then). What a clean exit can't cover — a
crash, `kill -9`, the launcher's stop timeout, a power loss — leaves the session marker
`snapshots/.running` behind: the next start keeps the autosave as `recovery-autosave.zss`, loads
the last state (or the default snapshot) as always and then asks **"Recover unsaved session
(autosave from HH:MM)?"**. YES loads it; NO keeps it, listed in the snapshot browser as
"Recovered Autosave" (the launcher's recovery.zss as "Recovery") until the next unclean exit with an
autosave replaces it. It is offered, never loaded unasked: after a crash it may be the cause. The
log has `recovery:` lines (INFO) for the offer and the answer, `autosave:` lines (DEBUG) for every
tick. Snapshot files are written atomically (a temporary file renamed over the old one), so a kill
while saving leaves the previous file whole.

**JACK stall watchdog** (both UIs, `zyngine/zynthian_jack_watchdog.py`): when zynthian's JACK
clients stop running while the JACK server goes on with its cycles — seen on a jack2 1.9.22
NetJACK2 slave after its master's jackd restarted: every cycle "client = ZynMidiRouter was not
finished, state = Triggered", and every `jack_client_close` blocked for good — zynthian saves the
last state (at most 15 s) and leaves with RESTART_UI's exit code (102) without closing a JACK
client; the launcher starts it again, and the server drops the old clients with the process. The
watchdog thread compares the main mixbus' process cycles with JACK's frame time once a second: no
cycle for 10 s (`ZYNTHIAN_JACK_STALL_SECONDS`, 0 = off) while the frame time ran on is a stall; a
stopped server (frame time stands still) is none. A second stall within 5 minutes of a restart for
one is only logged (`$XDG_RUNTIME_DIR/zynthian-jack-stall-UID`): no restart loop when the server
itself is broken. The same exit when a thread hangs in JACK calls: seen on the Duet after the
Pi master's reboot, the UI hung while the Autoconnect thread sat in `jack_port_get_all_connections`
(jack2 sleeps a period in each graph query while a graph change is pending, here for good), and a
request whose answer never comes (a client that doesn't answer its notifications puts the request
channel out of step) hangs for good. zynthian times python-jack's calls that may wait for the
server (requests: connect, port register, client open/close, metadata, ...; graph queries:
`get_ports`, `get_all_connections`, ...), for every python-jack client of the process (the
autoconnect's, the controller drivers'): a thread inside them for 3/4 of the last 20 s
(`ZYNTHIAN_JACK_REQUEST_STALL_SECONDS`, 0 = off) while the server's frame time ran on is a stall.
A long autoconnect pass or snapshot load isn't (its time goes to Python and to the autoconnect
lock's waits), nor a burst of waiting queries at a NetJACK2 reconnect, nor a server that doesn't run
its cycles (a slave waiting for its master). The log names the thread, its autoconnect pass and the
call, then the stacks of all threads. The last state's save sends no JACK request (the routes as the
chains keep them, the MIDI devices as zynautoconnect found them) and doesn't take the autoconnect
lock; it is bounded all the same. Log lines: `JACK stall:` (ERROR). The exit, too, is bounded: stopping the state
manager (its engines and JACK clients) may take 25 s (`ZYNTHIAN_SHUTDOWN_TIMEOUT`, 0 = no limit,
below the launcher's `ZYNTHIAN_STOP_TIMEOUT` of 30 s); past that zynthian logs the stacks of its
threads and leaves with the exit code asked for (RESTART_UI restarts, Exit ends). So does the Qt
UI when its event loop hasn't ended 5 s after that (`ZYNTHIAN_QUIT_TIMEOUT`, 0 = no limit; in the
log `Timeout (0:00:05)!` and the stacks): the GUI thread may hang in a Qt call with the GIL held,
so the deadline runs outside Python (faulthandler, a POSIX timer calling `_exit`). It ends the
loop with `QGuiApplication.exit()`, not `quit()`: quit() closes the windows first, and hiding a
QQuickWindow waits for its render thread, which may wait for the GIL for a Python slot
(frameSwapped, painted items): RESTART_UI hung for good (2027-01-02, with a norns chain).

**Screen scaling keys** (Qt UI): Ctrl+Plus (or Ctrl+=, the keypad's +) and Ctrl+Minus make the
whole UI a step larger or smaller, laid out again as on a screen with larger or smaller pixels;
Ctrl+0 goes back to Admin > Screen > Screen Scaling's value. Use it to see how a change looks on
another screen without restarting: `--size 800x480` at 75 % is laid out as a 1067x640 screen, the
kiosk size at 150 % as the Duet at output scale 2.25. The keys' changes aren't saved (the Admin
entry is); the CUIAs are `UI_SCALE_UP`, `UI_SCALE_DOWN`, `UI_SCALE_RESET` (e.g. `tools/zynctl.sh
ui_scale_up` for a headless preview). docs/qt-theming.md, "Screen scaling".

What comes from where:

| | `--runtime package` (default when installed) |
|---|---|
| zynthian-ui Python, QML, `lv2/` widget bundles | the checkout |
| zyncoder Python (`zyncore.py`) | the checkout's `zyncoder` link (`../zyncoder`) |
| native libraries (libzyncore, libzynseq, libzynmixer, libzynaudioplayer, libzynsmf, libzynclippy, libzynaudio2midi) | `/usr/lib/zynthian` (`--native package`, the default) |
| jalv (zynthian's, with `-B`) | `/usr/lib/zynthian/bin` |
| Python modules | the system's (PySide6, numpy, ...) + `/usr/share/zynthian/python` (bundled ones) |
| zynthian-data, zynthian-help, zynthian-sys | `/usr/share/zynthian` |
| configuration, my-data | the user's (as the package) |

It prints this table at start. `ZYNTHIAN_PACKAGE_PREFIX` points it at another prefix (default
`/usr`; e.g. `/usr/local` after `desktop/install.sh PREFIX=/usr/local`).

**Native libraries.** zynthian loads each library from `ZYNTHIAN_LIB_DIR` if it is there, else
from its build directory in the tree (`zynconf/zynthian_paths.native_lib`, `zyncoder/zyncore.py`).
`--native package` (default) sets `ZYNTHIAN_LIB_DIR=/usr/lib/zynthian`: the packaged libraries win,
also when the checkout has builds of its own (they are often stale; the start says so).
`--native checkout` points `ZYNTHIAN_LIB_DIR` at `$XDG_RUNTIME_DIR/zynthian-checkout/lib`, links to
the checkout's builds (`zynlibs/*/build/*.so`, `zyncoder/build/libzyncore.so`) and, for the
libraries it hasn't built, to the packaged ones; build them with `zynlibs/build.sh` and zyncoder's
`build.sh` first. Use it when the change is in C.

**The mismatch check.** When the checkout calls a native function the libraries don't have yet
(the checkout is newer than the package: e.g. zynseq's `getPatternState`, zyncore's
`zmip_set_flag_sysex`), Python fails late, with an `AttributeError: ... undefined symbol` when
the call first runs: at start for the functions an `__init__` calls, much later for the others.
`desktop/native_check.py` runs at each start: it collects the calls (`libseq.NAME`,
`lib_zyncore.NAME`, ...) from the checkout's Python, keeps those the checkout's C sources define
(zynlibs/, zyncoder's files of the desktop build), and looks for them in the library's symbols
(`nm -D`). Missing ones are a warning with the place of the call:

```
WARNING: /home/me/src/zyncoder/build/libzyncore.so is older than this zynthian-ui: it lacks 3 function(s) the Python calls (AttributeError when they are used):
  zmip_set_flag_sysex  (zynautoconnect/zynthian_autoconnect.py:437)
  zmip_set_cc_ui_only  (zyngine/zynthian_chain_manager.py:1978)
  zmip_get_flag_sysex  (zynqt/screens/routing.py:202)
  => rebuild them in the checkout (zyncoder/build.sh, zynlibs/build.sh), or use --native package
```

zynthian still starts (much of it works); update the packages, or build the libraries and use
`--native checkout`. On its own: `desktop/native_check.py . [LIB...]`.

**Window and headless.** The window is the one `zynthian-desktop-qt` makes: Qt's Wayland platform
in a Wayland session (else X11), the desktop's decorations and scaling, `ZYNTHIAN_FULLSCREEN`
off unless `--fullscreen`. `--ui` and `--theme` win over the configuration (the launcher applies
`ZYNTHIAN_DESKTOP_FORCE_UI` / `ZYNTHIAN_DESKTOP_FORCE_QT_THEME` after sourcing it). `--headless`
starts a labwc with wlroots' headless backend in its own runtime directory (PipeWire stays the
session's) and runs zynthian full screen there; it prints `WAYLAND_DISPLAY=<socket path>`, so
`WAYLAND_DISPLAY=<it> grim shot.png` takes a screenshot. It needs labwc and wlr-randr.

**Another zynthian.** It refuses to start while one runs (OSC port 1370 or websocket port 8370
in use, or a `zynthian_qt_main.py`/`zynthian_main.py` of the user): both would share the
configuration, last_state and the ports.

**PipeWire.** As `zynthian-desktop`, it sets `PIPEWIRE_LATENCY` to 256 frames (what zynthian's
engines are tuned for), or PipeWire's forced or minimum quantum when that is set or larger: the
period zynthian starts ZynAddSubFX with must be the one its JACK client gets.

## 3. Headless previews: `desktop/preview_qt.sh`

`run_checkout.sh --headless` with screenshots and CUIAs, for theme work and regressions:

```sh
desktop/preview_qt.sh                                     # /tmp/zynthian-qt.png after 20 s
desktop/preview_qt.sh -o /tmp/p.png -w 25 -s screen_mixer -s "show_screen main_menu" -s screen_admin
desktop/preview_qt.sh -r 800x480@1 -t tk                  # the V5's screen, Tk look
desktop/preview_qt.sh -k                                  # keep it running (Ctrl+C stops)
desktop/preview_qt.sh -- --native checkout                # more run_checkout.sh options
```

- `-r WxH@SCALE`: the headless output, default `1920x1200@1.5` (the Duet: 1280x800 logical);
  `PREVIEW_SCALE` still sets the scale.
- `-s CUIA`: name and arguments separated by spaces; sent over the UI websocket with
  `tools/zynctl.sh` (port 8370, `NAME:arg,...`), with OSC (`oscsend`, port 1370) when the
  websocket isn't up or uv is missing; a screenshot 2 s after each (`FILE-1.png`, ...).
- Screen scaling: `ZYNTHIAN_UI_SCREEN_SCALE=150 desktop/preview_qt.sh ...` starts at 150 % (when
  zynthian_envars.sh doesn't set it), `-s ui_scale_up` / `-s ui_scale_down` step it at run time.
- zynthian's output: `/tmp/zynthian-qt.log` (`ZYNTHIAN_QT_TIMING=1`: the screens' timings).
- Without packages it runs a source setup (4.); with neither it says what is missing.

It uses your configuration and data: a test leaves its last_state (and whatever it changes in the
Admin menu) behind. Back up `~/.local/share/zynthian/my-data/snapshots/last_state.zss` (or the
whole `~/.local/share/zynthian` and `~/.config/zynthian`) first when that matters.

## 4. Source mode: no packages

On a system without zynthian packages the checkouts next to this one provide everything:

```
<dir>/zynthian-ui    this checkout
<dir>/zyncoder       github.com/zynthian/zyncoder (zynthian-ui's zyncoder link points here)
<dir>/zynthian-sys, zynthian-data, zynthian-help
<dir>/jalv           github.com/zynthian/jalv, branch asyncli (the LV2 engine needs it)
```

```sh
desktop/setup_desktop.sh           # builds zyncore, the zynlibs and jalv; venv; config and data dirs
desktop/zynthian_desktop.sh        # run it (or desktop/run_checkout.sh --runtime source)
```

`setup_desktop.sh` needs uv, a C/C++ toolchain with CMake, meson (jalv), and the development
packages the native parts link: JACK, liblo, libsndfile, libsamplerate, rubberband (zynlibs,
zyncore), lilv and its LV2 stack (jalv; lilv's Python binding is fetched into the venv). The venv
(`~/.local/share/zynthian/venv`) holds the Python packages at the versions `setup_desktop.sh`
lists; jalv goes to `~/.local/share/zynthian/sw/bin`. `setup_desktop.sh build` rebuilds the native
parts after a pull, `setup_desktop.sh venv` updates the venv. A packaged run (1., 2.) ignores both.

## The first run: the user's directories

`desktop/zynthian_firstrun.sh` (installed: `zynthian --setup-dirs`, or
`/usr/share/zynthian/zynthian-ui/desktop/zynthian_firstrun.sh`) makes the user's configuration and
data directories: `setup_desktop.sh dirs` when `~/.config/zynthian/zynthian_envars.sh` is missing
(the wiring and MIDI profiles, `sidechain.json`, the factory snapshots, ...), and on every call the
directories older setups may lack (`jalv/` for the LV2 caches, `plugins/lv2-widgets`). The
launcher calls it before it starts zynthian; everything else that reads the configuration and may
start before the launcher calls it too: zynthian-webconf's `zynthian_webconf.sh`, a kiosk session's
first-run service. It is idempotent and safe to run concurrently: a lock
(`~/.config/zynthian/.firstrun.lock`, flock) lets one caller do the work, the others wait (at most
`ZYNTHIAN_FIRSTRUN_LOCK_TIMEOUT`, 120 s) and find it done; `zynthian_envars.sh` is written last, so
its presence means the directories are complete. Exit status 0 when they are there.

`setup_desktop.sh dirs` copies only the factory files the user's directories lack: a profile, a
`sidechain.json` or a factory snapshot the user changed stays as it is, one that is missing (deleted,
or new in zynthian-sys) is copied.

### A zynthian kit's hardware: `--kit`

On a zynthian kit (a Pi with the kit's sound card, display and controls) the envars need the kit's
hardware settings instead of the desktop's (DUMMIES wiring, a 1024x600 window, no sound card).
zynthian-sys has them per kit in `config/zynthian_envars_<KIT>.sh` (V4, V5, V5_pi5, Z2, MINI_V2,
...), but such a file is ZynthianOS' whole envars: merged whole it sets `ZYNTHIAN_DIR=/zynthian`,
`ZYNTHIAN_CONFIG_DIR`, `ZYNTHIAN_SCRIPT_MIDI_PROFILE=/zynthian/...` and breaks zynthian
(`zynconf.load_config`: no `/zynthian/config/zynthian_envars.sh`). So only the hardware is taken:

    zynthian_firstrun.sh --kit KIT [-n] [--envars FILE]   # the first run, then the kit (under its lock)
    zynthian_kit_envars.sh [-n] [--envars FILE] KIT|KITFILE
    zynthian_kit_envars.sh --list                         # the kits zynthian-sys has

(installed in `/usr/share/zynthian/zynthian-ui/desktop/`). A distribution's kit tool calls them
(Arch's `zynthian-kit`, arch-builds' zynthian-hw), so the list of hardware keys lives here:

- `ZYNTHIAN_KIT_VERSION`; every `ZYNTHIAN_WIRING_*` (layout, encoder and switch pins, MCP23017
  address and INT pins, the custom switches, Zynaptik, ZynTOF, the layout's custom profile);
- `SOUNDCARD_NAME`, `SOUNDCARD_CONFIG`, `SOUNDCARD_MIXER`;
- `DISPLAY_NAME`, `_CONFIG`, `_WIDTH`, `_HEIGHT`, `_ROTATION`, `_KERNEL_OPTIONS`, `FRAMEBUFFER`;
- the UI settings that follow the display and controls: `ZYNTHIAN_UI_GRAPHIC_LAYOUT`, `_FONT_SIZE`,
  `_ENABLE_CURSOR`, `_TOUCH_NAVIGATION`, `_VISIBLE_MIXER_STRIPS`.

Never: the paths (`*_DIR`, `*_PATH`, `ZYNTHIAN_SCRIPT_*`, `LV2_PATH`), `JACKD_OPTIONS` (ZynthianOS'
jackd command line; here JACK is the session's), the boot and board settings (overclocking, USB,
onboard audio, `ZYNTHIAN_CUSTOM_*`), the preferences (colours, font family, timings), and no value
with `/zynthian`, `/media` or a `$` reference in it, whatever its key. Each kit setting replaces the
envars' line of its key (or is added at the end); a hardware setting the envars has and the kit
hasn't (the previous kit's switches, a graphic layout) is removed; all other lines stay. It prints
what it set, removed and skipped; writes only on a change (idempotent), after a copy to
`zynthian_envars.sh.bak-<date>-<time>`. `-n` shows the changes without writing. An unknown kit is an
error that lists the known ones. `--envars FILE` merges into FILE only (no first run of the user's
directories); `zynthian_kit_envars.sh` alone needs the envars to exist. The boot side (the overlays
in config.txt, the kernel options, the user's groups) is the kit tool's.

### Power off and reboot on an Arch device

With `ZYNTHIAN_DESKTOP=1` (the Arch paths) Admin's Power Off and Reboot do nothing, as on a
desktop computer. A device that should power off (a kit) sets `ZYNTHIAN_POWER_METHOD=logind` in
zynthian's environment (its unit or kiosk `device.d`): zynthian then runs `systemctl
--no-ask-password poweroff|reboot`, which needs systemd and a polkit rule for the user without a
logind session (arch-builds' device-zynthian-rpi4 ships one). `exit_code` and `desktop` force the
other two ways; unset, zynthian guesses as before.

## Plugin GUIs

Processor options > **Plugin GUI** shows or hides the plugin's own window, in a session that shows plugin
windows: `ZYNTHIAN_NATIVE_GUI` set (`desktop/zynthian_desktop_env.sh` sets it on a desktop with `DISPLAY` that
isn't fullscreen; zynthian's niri session; a kiosk can set it in `zynthian_envars.sh`) and `DISPLAY` (the
windows are X11 ones, XWayland under Wayland). Elsewhere the entry isn't there and the hosts run without one.

- **LV2** (the jalv engine): a plugin whose UIs include an X11 UI (`ui:X11UI`: DPF's, JUCE's, x42's, rncbc's
  beside their Qt UI) runs in the console jalv with `--x11-ui` (zynthian-jalv; jalv ZYNTHIAN.md "X11 UIs in the
  console"): `ui show|hide` answered `#GUI> shown|hidden`, the person's close of the window said as hidden;
  hidden, the UI is freed, shown again it is made with the current values. Plugins with GTK or Qt UIs only
  have no entry and run in the plain console jalv. The engine reads all of a plugin's installed UI classes
  (`zynthian_lv2.get_plugin_ui_classes()`; `get_plugin_ui()`'s single preferred class may be Qt's) and picks
  the command in `set_host_command()`; Qt plugins on xcb, DPF's scaled by `ZYNTHIAN_NATIVE_GUI_SCALE`
  (`DPF_SCALE_FACTOR`). A plugin whose UI jalv can't show (`error: no plugin window: the plugin has no X11 UI`,
  `... the UI didn't instantiate`) loses the entry; other window errors (no X display) are logged and keep it.
- **CLAP**: clapjack's window (docs/clap-engine.md "Plugin GUI").

Without GTK a jalv is much smaller than the jalv.gtk3 -H it replaces (Arch VM, pipewire-jack, XWayland;
RSS / threads; `jalv --x11-ui` vs `jalv.gtk3 -H` for the same plugin):

| Plugin | started (hidden) | shown | hidden again |
|---|---|---|---|
| Nekobi (DPF) | 20.7 MB / 4 vs 76.5 MB / 9 | 67.5 MB / 5 vs 91.2 MB / 10 | 52.8 MB / 4 vs 88.2 MB / 9 |
| Surge XT (JUCE) | 77.9 MB / 5 vs 97.3 MB / 9 | 107.5 MB / 5 vs 127.9 MB / 9 | 105.5 MB / 6 vs 126.4 MB / 10 |
| synthv1 (Qt X11 UI) | 43.3 MB / 7 vs 60.8 MB / 11 | 66.8 MB / 11 vs 83.0 MB / 15 | 64.6 MB / 11 vs 80.8 MB / 15 |

## The theme playground: `desktop/theme_playground.sh`

A dev tool, not zynthian: the Qt UI's real theme QML (`zynqt/qml` and its `+theme` directories,
loaded with the theme's file selectors as zynthian does) with fake models
(`zynqt/playground/fakes.py`, the same ones the offscreen QML tests use), no chain manager, JACK or
OSC behind it, and a sidebar to change live:

- view: theme (tk, classic, galactica, enterprise (shown as EASE), slate, v4), layout (keypad / daw; the daw bar is
  a stand-in of its height), screen (launcher / mixer / chain_control), window size presets (800x480, 480x320,
  1280x800, 1920x1200 @1.5 like the Duet, 2400x1080 @2.75 phone landscape, 1024x600) or width,
  height and pixel ratio, UI scale (Admin > Screen Scaling), animations (Admin > Animations);
- content: chains and how many of them are MIDI only (no fader / mute header), visible chains
  (Admin > Visible Chains, 0 auto), phrases, visible pads, clip name length, the selected chain
  and phrase (the view follows them as it follows the encoders);
- chain control (`FakeChainControl.qml`): the control layout (v5, grid), the current
  chain (of "Chains"), its processors, select mode, long names, the screen's pixels per mm and
  the touch size (the finger size, docs/qt-theming.md); in the daw layout the chain pane, its
  buttons and chains list work, and Chain Options / MIDI Input / Audio Output open a fake menu
  (`FakeSelectorScreen.qml`) in the control pane; "Synth widget": the chain's synth gets a fake
  third-party widget (`FakeTkWidgetArea.qml`, standing in for the widget shim's area) and the top
  bar (the theme's real `TopBar.qml`, on chain control) its view button (daw layout; the keypad
  layout shows the shim's strips instead; `--set ccWidget=true`, collapsed:
  `--prop fakeCc.widgetCollapsed=true`); "Qt widget (filter)": a fake filter widget on the page (in the
  Grid layout: in the chain pane's lower half; `--set ccQtWidget=true`); "Chain pane (daw)": the chain pane's toggle (also the
  top bar's first button; `--set ccPane=false`), select mode off by default;
- the scroll feel of the mixer and launcher (`zynqt/qml/SnapParams.qml`): start distance, axis
  lock and its angle, snap duration and curve, snap-to-next fraction, flick speed, deceleration
  and limits, velocity window, overshoot at the ends.

The stage shows the screen at the window's logical size divided by the UI scale and drawn that
much larger, as zynthian's window does (shrunk to fit when the preset is larger than the
playground's window; the label above says how much). Drag on it with the mouse or touch.
"Copy params" prints the current values (SnapParams as QML property lines to paste into
`SnapParams.qml` as defaults, the rest as JSON) and puts them on the clipboard.

The stage **reloads when a QML file changes** (the UI's or the playground's; the parameters are
kept, a file that doesn't load leaves the last stage and is retried on the next save; `--no-reload`
turns it off), so an edit shows without a restart.

```sh
desktop/theme_playground.sh                     # tk, the Duet's size
desktop/theme_playground.sh --theme slate --preset 0
desktop/theme_playground.sh --theme slate --preset 3 --screen chain_control
# offscreen screenshots: the stage at 100 %, parameters and QML properties set first
QT_QPA_PLATFORM=offscreen desktop/theme_playground.sh --theme tk --screen chain_control \
    --set controlLayout='"v5"' --prop 'fakeCc.openedScreen="audio_out"' --shot /tmp/cc.png
```

It uses the system's python3 when that has PySide6, else `uv run` with PySide6 from PyPI
(`PLAYGROUND_PYSIDE` sets the requirement). More screens (options list, selector)
go into `SCREENS` in `zynqt/playground/playground.py`, a Component in `Playground.qml` and the
models they read in `fakes.py`. `tests/unit/test_qt_playground.py` loads each theme offscreen
(`playground.py --smoke`).
