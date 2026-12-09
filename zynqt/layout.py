"""The Qt UI's layout mode (docs/qt-layout-modes.md): the frame around the screens, a dimension of
its own beside the theme. "keypad" is the frame as it always was (the top bar, the docked V5
keypad or none; the kits); "daw" is the touch frame for tablets and touchscreen laptops: one
bottom bar with panel switches, the screen's options, transport, help, and the generic options
list as a side sheet over the screen that opened it.

The mode is ZYNTHIAN_QT_LAYOUT, from the environment the launcher gives zynthian: the session's
or the shell's value, or the user's choice (Admin > Layout), which is saved in zynthian_envars.sh
and so comes the same way at the next start (desktop/run_checkout.sh --layout wins over both, as
--theme does). Unset or unknown: "keypad", as before. The planned modes (daw-split, phone, auto)
fall back to keypad until they exist."""

import logging
import os

VAR = "ZYNTHIAN_QT_LAYOUT"
DEFAULT = "keypad"
# The modes there are, in the order Admin offers them, with their labels
MODES = {"keypad": "Keypad", "daw": "Touch DAW"}
# Modes of the design (zynthian-stuff results/2026-12-06-layout-modes.md) not built yet
PLANNED = ("daw-split", "phone", "auto")

# Screens shown as a side sheet over the screen under them in the layouts with sheets (daw): only
# the generic options list in this step. It is a NO_HISTORY screen (zynqt.ui), so the screen
# under it is the last history entry, the one that opened it
SHEET_SCREENS = ("option",)

# Screens shown in a host screen's control pane in the layouts with sheets (daw): chain control's
# menus (its side pane's Chain Options, MIDI Input, Audio Input / Output, MIDI Output) appear right
# of the side pane instead of full screen. They are history screens: the host is the last history
# entry that isn't one of them (a pane screen opened from another, Chain Options' entries, stays in
# the pane), so BACK goes back through them to the host, as in the keypad layout
PANE_SCREENS = ("chain_options", "midi_in", "midi_out", "audio_in", "audio_out")
PANE_HOSTS = ("chain_control",)

# The panel buttons of the daw bar: (short, bold) CUIA pairs applied with Tk's custom switch rule
# (keypad_leds.current_screen_switch: a short press on the shown screen's key runs the bold
# action), as the V5 keypad's keys. MIXER toggles mixer <-> launcher (the V5's MIX key goes to the
# ALSA mixer from the mixer instead: the bar has no PAD key, the ALSA mixer is in the main menu);
# CHAIN is the V5's CTRL key (chain control -> presets -> banks -> back); ZS3 the V5's ZS3 key
# (ZS3 -> snapshots); STEP the pattern editor
PANEL_SWITCHES = {
    "mixer": ("SCREEN_AUDIO_MIXER", "SCREEN_LAUNCHER"),
    "chain": ("CHAIN_CONTROL", "BANK_PRESET"),
    "step": ("SCREEN_PATTERN_EDITOR", ""),
    "zs3": ("SCREEN_ZS3", "SCREEN_SNAPSHOT"),
}

# The daw bar's other buttons: (tap, long press) CUIAs, the ones the V5 profile gives the keypad's
# keys (zyn.barPress; the panel switches go by PANEL_SWITCHES). Long press "" = the tap's
BAR_CUIAS = {
    "back": ("BACK S", "BACK B"),
    "options": ("MENU", ""),
    "alt": ("TOGGLE_ALT_MODE", ""),
    "tempo": ("TEMPO", ""),
    "record": ("TOGGLE_RECORD", ""),
    "stop": ("STOP", "ALL_NOTES_OFF"),
    "play": ("TOGGLE_PLAY", ""),
    "menu": ("MAIN_MENU", ""),
    "help": ("HELP", ""),
}

# The workflow (keypad_leds.current_workflow) or screen -> the panel button that is lit
PANEL_OF_WORKFLOW = {"chain_control": "chain", "bank_preset": "chain", "audio_player": "chain",
                     "tempo": "chain", "alsa_mixer": "chain", "audio2midi": "chain",
                     "pated": "step", "zs3": "zs3", "snapshot": "zs3"}


def normalize(value):
    """The layout mode for a ZYNTHIAN_QT_LAYOUT value: a known mode, else the default (planned and
    unknown values with a warning)"""
    mode = (value or "").strip().lower()
    if not mode:
        return DEFAULT
    if mode in MODES:
        return mode
    if mode in PLANNED:
        logging.warning(f"{VAR}={mode}: not built yet, using {DEFAULT}")
    else:
        logging.warning(f"{VAR}={mode}: unknown layout (known: {', '.join(MODES)}), using {DEFAULT}")
    return DEFAULT


def configured(environ=None):
    """The layout mode zynthian starts in: ZYNTHIAN_QT_LAYOUT (the environment, the saved Admin
    choice), else keypad"""
    env = os.environ if environ is None else environ
    return normalize(env.get(VAR))


def sheet_base(current, history, sheets=SHEET_SCREENS):
    """The screen drawn under the current one when that is a sheet: the last history entry (the
    opener of a NO_HISTORY sheet); else None (the current screen is drawn full size)"""
    if current in sheets and history and history[-1] not in sheets:
        return history[-1]
    return None


def pane_host(current, history, panes=PANE_SCREENS, hosts=PANE_HOSTS):
    """The host screen drawn under current when current is shown in its control pane: a pane screen
    whose history goes back through pane screens only to a host; else None"""
    if current not in panes:
        return None
    for name in reversed(history):
        if name in hosts:
            return name
        if name not in panes:
            return None
    return None


def current_panel(workflow, current):
    """The daw bar's panel button that is lit for the screen shown: by the screen (mixer and
    launcher: "mixer") or by its workflow (keypad_leds.current_workflow), "" for none"""
    if current in ("mixer", "launcher"):
        return "mixer"
    return PANEL_OF_WORKFLOW.get(workflow or "", "")
