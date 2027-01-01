"""Admin menu (zynthian_gui_admin), the entries available in desktop mode. The settings are shared
with the Tk UI (zyngui.zynthian_admin_settings); values are picked from an options list (Tk's
param editor)."""

import logging
import os
import shutil
import subprocess

import zynautoconnect
from zyncoder.zyncore import lib_zyncore
from zyngine import zynthian_ctrl_paging
from zyngui import zynthian_admin_settings, zynthian_gui_config as cfg, zynthian_ui_scale
import zynconf
from zynconf import zynthian_paths
from zynqt import layout as zynlayout, multitouch as zynmultitouch, theme as zyntheme, touch_size as zyntouch
from zynqt.screens.base import NOT_PORTED, SelectorScreen, entry, separator

TEST_AUDIO = f"{zynthian_paths.data_dir}/files/Audio/Oya.mp3"
TEST_MIDI = f"{zynthian_paths.data_dir}/files/Midi/roland_take5.mid"
LAYOUT_LABELS = {"v5": "4 controllers", "grid": "Grid"}
# The Grid layout's Anton pages (ZYNTHIAN_QT_GRID_ANTON): the layout a project with both loads on Auto
ANTON_PAGES_LABELS = {"mk2": "Mk2 preferred (6x6)", "mini": "Mini preferred (4x2)"}
ANTON_PAGES_INFO = ("The Grid layout shows a Lua Sources preset's Mk2 pages 6x6 and its Mini pages 4x2. "
                    "A preset with both loads the preferred one; a source's own layout choice wins.")
QML_DIR = os.path.join(os.path.dirname(os.path.abspath(zyntheme.__file__)), "qml")


def _check(flag):
    return "☒ " if flag else "☐ "


def _signed(value):
    return f"+{value}" if value > 0 else str(value)


class Admin(SelectorScreen):
    name = "admin"
    default_icon = "zynthian_logo.png"   # Tk's selector_info default

    def __init__(self, ui, parent=None):
        super().__init__(ui, parent)
        self.test_audio_proc = None
        # Screen Scaling's label follows the keys while Admin is shown
        signal = getattr(ui, "uiScaleChanged", None)
        if signal is not None:
            signal.connect(self._ui_scale_changed)

    def _ui_scale_changed(self):
        if self.ui.list_screens.get(self.ui.current_screen) is self:
            self.fill()

    def pick(self, title, choices, current, action):
        """Options list of (label, value), the current value selected; action(value) then refill"""
        selected = next((i for i, (_, v) in enumerate(choices) if v == current), 0)

        def chosen(value):
            action(value)
            self.fill()

        self.ui.show_options(title, [(label, lambda v=value: chosen(v), None, None) for label, value in choices],
                             selected)

    def audio_levels_entry(self):
        """Audio Levels, only when no switch shows them (SCREEN_ALSA_MIXER; e.g. V4 classic
        wiring), as zynthian_gui_admin since upstream 1132870f (#1838); else None"""
        if cfg.is_cuia_on_switch("SCREEN_ALSA_MIXER"):
            return None
        return entry("Audio Levels", lambda x: self.ui.cuia_screen_alsa_mixer(), icon="meters.png",
                     info="Show audio levels view: soundcard input & output levels and other mixer controls.")

    def fill(self):
        self.set_title("Admin")
        s = zynthian_admin_settings

        def toggle(func):
            return lambda e: (func(), self.fill())

        def todo(title, icon):
            return entry(title, icon=icon, enabled=False, info=NOT_PORTED)

        e = [separator("> MIDI")]
        if cfg.midi_prog_change_zs3:
            e.append(entry("Program Change => ZS3", toggle(s.toggle_prog_change_zs3), icon="midi_settings.png",
                           info="MIDI Program Change messages can be used for learning/recalling ZS3s (subsnapshots) or for changing processor presets."))
        else:
            e.append(entry("Program Change => Processor Presets", toggle(s.toggle_prog_change_zs3),
                           icon="midi_settings.png",
                           info="MIDI Program Change messages can be used for learning/recalling ZS3s (subsnapshots) or for changing processor presets."))
            e.append(entry(_check(cfg.midi_bank_change) + "MIDI Bank Change", toggle(s.toggle_bank_change),
                           icon="midi_settings.png", info=("Select bank when MIDI Program Change received" if cfg.midi_bank_change
                                 else "Don't select bank when MIDI Program Change received")))
        gtrans = lib_zyncore.get_global_transpose()
        e.append(entry(f"Global Transpose ({_signed(gtrans) if gtrans else 'None'})",
                       lambda x: self.pick("Global Transpose", [(_signed(v), v) for v in range(-24, 25)],
                                           lib_zyncore.get_global_transpose(), lib_zyncore.set_global_transpose),
                       icon="midi_settings.png",
                       info="MIDI note transpose.\nThis effects all MIDI messages and is in addition to individual chain transpose."))
        e.append(entry(_check(lib_zyncore.get_active_midi_chan()) + "Active MIDI channel",
                       toggle(s.toggle_active_midi_channel), icon="midi_settings.png",
                       info="Send active MIDI channel messages to all chains with the same MIDI channel. When disabled, only "
                            "active chain receives."))
        e.append(entry(_check(cfg.auto_midi_chan) + "Auto MIDI channel", toggle(s.toggle_auto_midi_chan),
                       icon="midi_settings.png",
                       info="A new chain takes the lowest free MIDI channel instead of asking for one. When all "
                            "channels are used, it asks."))
        e.append(entry(_check(cfg.midi_usb_by_port) + "MIDI-USB mapped by port", toggle(s.toggle_usbmidi_by_port),
                       icon="midi_settings.png", info=("MIDI ports are indexed by their device name and the physical USB port to which they are plugged"
                             if cfg.midi_usb_by_port else "MIDI ports are indexed by their device name only.")))
        e.append(entry(f"Channel Pressure => CC ({cfg.midi_chanpress_cc or 'NONE'})",
                       lambda x: self.pick("Channel Pressure => CC",
                                           [("NONE", 0)] + [(f"CC {v}", v) for v in range(1, 120)],
                                           cfg.midi_chanpress_cc or 0,
                                           lambda v: s.set_chanpress_cc(v, self.state_manager)),
                       icon="midi_settings.png", info="Map channel pressure messages (monoAT) to the selected CC."))
        e.append(entry("Controller Settings", lambda x: self.ui.show_screen("controller_settings"),
                       icon="midi_settings.png", level=True,
                       info="The settings of the connected controllers which have their own (the DrivenByMoss "
                            "controllers): scales, note repeat, workflow, pads, displays, ..."))
        e.append(entry("Test MIDI", lambda x: self.test_midi(), icon="midi_output.png",
                       info="Play a MIDI track to test MIDI output.\n\nThis will play the MIDI through any loaded chains."))

        e.append(separator("> AUDIO"))
        levels = self.audio_levels_entry()
        if levels:
            e.append(levels)
        e.append(entry(f"Main Output ({s.main_output_label()})",
                       lambda x: self.pick("Main Output", s.main_output_choices(), cfg.main_output,
                                           s.set_main_output),
                       icon="audio_output.png", info="The hardware outputs of the main mix (chains routed to "
                       "\"Main output\"). Default: the first two."))
        e.append(entry(f"PFL Output ({cfg.pfl_output})",
                       lambda x: self.pick("PFL Output", [(v, v) for v in s.pfl_output_labels()], cfg.pfl_output,
                                           s.set_pfl_output),
                       icon="headphones.png", info="Select the audio output device for pre-fader listening."))
        e.append(todo("ZynVoice", "audio_options.png"))
        e.append(entry("Hotplug USB Audio", lambda x: self.hotplug_menu(), icon="audio_options.png", level=True,
                       info="Use USB audio devices plugged in at runtime (alsa_in/alsa_out). Not needed with "
                            "PipeWire, which adds them itself."))
        e.append(entry(_check(cfg.snapshot_mixer_settings) + "Audio Levels on Snapshots",
                       toggle(s.toggle_snapshot_mixer_settings), icon="meter.png",
                       info="Soundcard parameters are saved with snapshot" if cfg.snapshot_mixer_settings
                       else "Soundcard parameters are not saved with snapshot"))
        e.append(entry(_check(cfg.enable_dpm) + "Mixer Peak Meters", toggle(s.toggle_dpm), icon="meters.png",
                       info="Peak programme meters are enabled." if cfg.enable_dpm
                       else "Peak programme meters are disabled.\nThis saves a little CPU power."))
        if self.test_audio_proc and self.test_audio_proc.poll() is None:
            e.append(entry("\u25a0 Stop Test Audio", lambda x: self.stop_test_audio(), icon="audio_test.png",
                           info="Stop the test audio."))
        else:
            e.append(entry("Test Audio", lambda x: self.test_audio(), icon="audio_output.png",
                           enabled=self.audio_test_command() is not None,
                           info="Play an audio track to test audio output.\n\nPress BACK to cancel playback."))

        e.append(separator("> USER INTERFACE"))
        vis = cfg.visible_mixer_strips
        e.append(entry(f"Visible Chains ({vis if vis > 0 else 'Auto'})",
                       lambda x: self.pick("Visible chains", [("Auto", 0)] + [(str(v), v) for v in range(4, 17)],
                                           cfg.visible_mixer_strips,
                                           lambda v: (s.set_visible_mixer_strips(v), self.ui.mixer_settings_changed())),
                       icon="settings.png", info="Quantity of chains shown in mixer"))
        e.append(entry(f"Visible Launchers ({cfg.visible_launchers})",
                       lambda x: self.pick("Visible launchers", [(str(v), v) for v in range(1, 17)],
                                           cfg.visible_launchers, self.set_visible_launchers),
                       icon="settings.png", info="Quantity of launchers shown in mixer"))
        e.append(entry(f"Mixer Toggle Control ({cfg.mixer_toggle})",
                       lambda x: self.pick("Toggle Control", [(v, v) for v in s.MIXER_TOGGLES], cfg.mixer_toggle,
                                           lambda v: (s.set_mixer_toggle(v), self.ui.mixer_settings_changed())),
                       icon="settings.png", info="The toggle control to show at top of each mixer channel"))
        e.append(entry(f"Layout ({zynlayout.MODES.get(self.ui.layoutMode, self.ui.layoutMode)})",
                       lambda x: self.layout_menu(), icon="settings.png",
                       info="The frame around the screens. Keypad: the top bar and the V5 keypad (docked or "
                       "hidden), as on the kits. Touch DAW: a bar with screen switches, the screen's options, "
                       "transport and help, options lists as sheets (tablets, touch laptops). Applied at once "
                       "and saved."))
        e.append(entry(_check(self.ui.keypadDocked) + "Docked Touch Keypad", toggle(self.ui.toggle_keypad_docked_saved),
                       icon="settings.png", info="The touch keys beside the screens (phones, touch-only devices). Saved. "
                       "A tap on the top bar's status area also shows / hides it, for this session only."))
        cc = self.ui.chain_control_screen
        if cc.theme_layout is not None:
            e.append(entry(f"Chain Control Layout ({LAYOUT_LABELS.get(cc.controlLayout, cc.controlLayout)})",
                           lambda x: self.control_layout_menu(), icon="settings.png",
                           info="How chain control shows the controller pages: the page list and four "
                           "controllers, or a grid (zynthian's pages a row each, four rows a screen; Lua "
                           "Sources presets in their Mk2 6x6 or Mini 4x2 pages). Saved."))
            if cc.controlLayout == "grid":
                e.append(entry(f"Lua Sources Pages ({ANTON_PAGES_LABELS[cc.anton_pages]})",
                               lambda x: self.pick("Lua Sources Pages", [(_check(v == cc.anton_pages) + label, v)
                                                                  for v, label in ANTON_PAGES_LABELS.items()],
                                                   cc.anton_pages, cc.set_anton_pages),
                               icon="settings.png", info=ANTON_PAGES_INFO))
        e.append(entry(_check(cfg.preset_preload) + "Preset Preload", toggle(s.toggle_preset_preload),
                       icon="settings.png", info="Pre-load presets while browsing the list" if cfg.preset_preload
                       else "Do not pre-load preset for while browsing the list"))

        nav = {"v5_keypad_left": "V5 keypad at Left", "v5_keypad_right": "V5 keypad at right"}.get(
            cfg.touch_navigation, "None")
        e.append(entry(f"Touch Navigation: {nav}", lambda x: self.touch_navigation_menu(), icon="settings.png",
                       info="Enable touch-screen V5 buttons."))

        e.append(entry(f"Controller Paging ({zynthian_ctrl_paging.configured_size()})",
                       lambda x: self.pick("Controller Paging", list(s.CTRL_PAGING_OPTIONS), zynthian_ctrl_paging.configured_size(),
                                           s.set_ctrl_page_size),
                       icon="settings.png", info=s.CTRL_PAGING_INFO))
        e.append(entry(f"Surface Placement ({s.surface_placement_label()})",
                       lambda x: self.pick("Surface Placement", list(s.SURFACE_PLACEMENT_OPTIONS),
                                           zynthian_ctrl_paging.placement(), s.set_surface_placement),
                       icon="settings.png", info=s.SURFACE_PLACEMENT_INFO))

        e.append(separator("> SCREEN"))
        e.append(entry(f"Theme ({zyntheme.display_name(self.running_theme())})", lambda x: self.theme_menu(),
                       icon="settings.png",
                       info="The look of the user interface. Saved for the next start."))
        e.append(entry(f"Screen Scaling ({self.screen_scale_label()})", lambda x: self.screen_scale_menu(),
                       icon="settings.png",
                       info="The size of everything on the screen, on top of the screen's own scale "
                       f"(now {self.ui.ui_scale_text()}); the layout follows as on a screen with larger "
                       "or smaller pixels. Applied at once and saved. Ctrl +/- (UI_SCALE_UP / "
                       "UI_SCALE_DOWN) change it until Ctrl+0 (UI_SCALE_RESET) or a restart."))
        e.append(entry(f"Touch Size ({self.ui.touchSizePercent}%)", lambda x: self.touch_size_menu(),
                       icon="settings.png",
                       info="The size of touch targets (the chain pane's rows and buttons, ...) in "
                       "millimetres on the screen, whatever its resolution and the screen scaling: 100% "
                       "is about 9 mm, larger for big fingers or gloves, smaller for a stylus. Applied at "
                       "once and saved."))
        e.append(entry(f"Multitouch ({self.multitouch_label()})", lambda x: self.multitouch_menu(),
                       icon="settings.png",
                       info="Several fingers at once: chords on a widget's keys, a fader held while "
                       "another moves, a pinch, COPY held while pads are tapped. Auto asks the "
                       "touchscreen. Off (a mouse, a single-touch screen): single-touch ways instead "
                       "(a held, still press before a drag turns a widget knob fine, zoom buttons in "
                       "the pattern editor, widget keys that latch). Applied at once and saved."))
        e.append(entry(_check(self.ui.animations) + "Animations", toggle(self.ui.toggleAnimations),
                       icon="settings.png", info="Colour transitions, the MIDI learn pulse and press feedback "
                       "in themes that animate (EASE). Off: everything changes at once. Saved."))
        if self.running_theme() == "enterprise":
            e.append(entry(_check(self.ui.touchColumn) + "Touch Column", toggle(self.ui.toggleTouchColumn),
                           icon="settings.png", info="The frame's left bar as a column of screen keys (mixer, "
                           "launcher, chain control, sequencer, menu, back) for devices without keys. Saved."))
        e.append(entry("Calibrate Touchscreen", lambda x: self.ui.cuia_screen_calibrate(), icon="settings.png",
                       info="Show touchscreen calibration.\nTouch each crosshair until it changes color.\n"
                            "Screen closes after 15s of inactivity."))
        e.append(entry("Clean Screen", lambda x: self.ui.cuia_screen_clean(), icon="settings.png",
                       info="10s countdown with no touch trigger. Allows screen to be cleaned without "
                            "triggering any action."))

        e.append(separator("> SYSTEM"))
        e.append(entry("Restart UI", lambda x: self.ui.confirm("Restart the user interface?",
                                                                 lambda: self.ui.exit(102, reason="admin: Restart UI")),
                       icon="settings.png", info="Save the state and restart zynthian."))
        e.append(entry("Exit", lambda x: self.ui.confirm("Exit zynthian?", lambda: self.ui.exit(101, reason="admin: Exit")),
                       icon="poweroff.png", info="Stop zynthian UI but do not reboot."))
        # The selection stays where it was (Tk's selector keeps its index)
        self.set_entries(e, self._index if 0 < self._index < len(e) else None)

    def set_visible_launchers(self, value):
        zynthian_admin_settings.set_visible_launchers(value)
        self.ui.launcher.padsChanged.emit()

    def layout_menu(self):
        """The layout mode (zynqt.layout, ZYNTHIAN_QT_LAYOUT)"""
        self.pick("Layout", [(_check(v == self.ui.layoutMode) + label, v) for v, label in zynlayout.MODES.items()],
                  self.ui.layoutMode, self.ui.setLayoutMode)

    def touch_navigation_menu(self):
        """zynthian_gui_admin.touch_navigation_menu: None / keypad left / right, then restart"""
        def apply(value):
            if value != cfg.touch_navigation:
                def do():
                    zynconf.save_config({"ZYNTHIAN_UI_TOUCH_NAVIGATION": value})
                    self.ui.exit(102, reason="admin: touch navigation changed")
                self.ui.confirm("Restart UI to apply touch-navigation settings?", do)
        self.pick("Touch Navigation", [("None", ""), ("V5 keypad at left", "v5_keypad_left"),
                                       ("V5 keypad at right", "v5_keypad_right")], cfg.touch_navigation, apply)

    # Chain control's layout (ZYNTHIAN_QT_CONTROL_LAYOUT, docs/qt-grid-layout.md)

    def control_layout_menu(self):
        cc = self.ui.chain_control_screen
        default = LAYOUT_LABELS.get(cc.theme_layout, cc.theme_layout)
        choices = [(f"Default ({default})", "")] + [(label, v) for v, label in LAYOUT_LABELS.items()]
        self.pick("Chain Control Layout", [(_check(v == cc.layout_setting) + label, v) for label, v in choices],
                  cc.layout_setting, cc.set_layout_setting)

    # Screen scaling (ZYNTHIAN_UI_SCREEN_SCALE, zyngui/zynthian_ui_scale.py)

    def screen_scale_label(self):
        """The configured scaling, and the one shown when the keys changed it"""
        text = zynthian_ui_scale.label(self.ui.uiScaleSetting)
        if self.ui.uiScalePercent != self.ui.uiScaleSetting:
            text += f", now {zynthian_ui_scale.label(self.ui.uiScalePercent)}"
        return text

    def screen_scale_menu(self):
        setting = self.ui.uiScaleSetting

        def label(percent):
            text = zynthian_ui_scale.label(percent)
            if percent == zynthian_ui_scale.DEFAULT:
                text += " (the screen's own)"
            return _check(percent == setting) + text

        self.pick("Screen Scaling", [(label(p), p) for p in zynthian_ui_scale.STEPS], setting,
                  lambda p: self.ui.set_ui_scale(p, save=True))

    # The finger size's factor (ZYNTHIAN_UI_TOUCH_SIZE, zynqt/touch_size.py)

    def touch_size_menu(self):
        setting = self.ui.touchSizePercent
        self.pick("Touch Size", [(_check(p == setting) + f"{p}%" + (" (9 mm)" if p == zyntouch.DEFAULT else ""), p)
                                 for p in zyntouch.STEPS], setting, self.ui.setTouchSize)

    # Multitouch (ZYNTHIAN_UI_MULTITOUCH, zynqt/multitouch.py)

    def multitouch_label(self):
        """"Auto: on", "Off", ..."""
        mode = self.ui.multitouchMode
        text = zynmultitouch.MODES.get(mode, mode)
        if mode == zynmultitouch.DEFAULT:
            text += ": " + ("on" if self.ui.multitouch else "off")
        return text

    def multitouch_menu(self):
        mode = self.ui.multitouchMode
        detected, why = self.ui.detect_multitouch(), self.ui.multitouch_detected[1]
        labels = {"auto": f"Auto ({'on' if detected else 'off'}: {why})",
                  "on": "On (several fingers at once)",
                  "off": "Off (single touch, mouse)"}
        self.pick("Multitouch", [(_check(v == mode) + labels[v], v) for v in zynmultitouch.MODES],
                  mode, self.ui.setMultitouchMode)

    # Theme (ZYNTHIAN_QT_THEME, zynqt/theme.py)

    def running_theme(self):
        return getattr(self.ui, "theme_name", None) or os.environ.get(zyntheme.VAR) or zyntheme.DEFAULT

    def theme_menu(self):
        """The themes there are (zynqt/qml/+<name>/), the user's choice marked, and Default (no
        choice: the session's or kit's theme); a change is saved and applied at once (the QML is
        loaded again, zynthian keeps running)"""
        chosen = zyntheme.user_theme()
        system = zyntheme.session_theme()
        session = system or zyntheme.DEFAULT
        running = self.running_theme()
        where = "the custom config" if zyntheme.custom_config_sets_theme() else "zynthian's config"

        def label(text, value):
            return _check(value == chosen) + text

        def info(value):
            if not value:
                if system:
                    return (f"No theme of your own: the system's, {zyntheme.display_name(system)} "
                            "(/etc/default/zynthian, set by the kit).")
                return f"No theme of your own: the default, {zyntheme.display_name(session)}."
            text = zyntheme.DESCRIPTIONS.get(value, f"The theme in zynqt/qml/+{value}/.")
            return text + f"\n\nSaved in {where}." + ("\n(running now)" if value == running else "")

        def apply(value):
            if value == chosen:
                return
            name = zyntheme.display_name(value) or f"default ({zyntheme.display_name(session)})"

            def do():
                try:
                    zyntheme.save_theme(value)
                except Exception as err:
                    logging.error(f"Can't save the theme => {err}")
                    self.ui.show_info(f"Can't save the theme: {err}")
                    return
                # then "Theme (<new>)"
                self.ui.switch_theme(value or zyntheme.session_theme(), self.fill)
            self.ui.confirm(f"Switch to theme {name}?", do)

        choices = [("", f"Default ({zyntheme.display_name(session)})")] + \
            [(t, zyntheme.display_name(t)) for t in zyntheme.available_themes(QML_DIR)]
        selected = next((i for i, (v, _) in enumerate(choices) if v == chosen), 0)
        self.ui.show_options("Theme", [(label(text, v), lambda v=v: apply(v), info(v), None)
                                       for v, text in choices], selected)

    # Hotplug USB audio

    def hotplug_menu(self):
        def run(action, device):
            if action == "tts":
                self.ui.show_info("ZynVoice is not ported yet.")
                return
            zynthian_admin_settings.hotplug_apply(action, device, self.state_manager)
            self.hotplug_menu()

        options = [(label, (lambda a=action, d=device: run(a, d)) if action else None, info, None)
                   for label, action, device, info in zynthian_admin_settings.hotplug_options()]
        self.ui.show_options("Hotplug Audio", options)

    # Tests

    def test_midi(self):
        self.state_manager.toggle_midi_playback(TEST_MIDI)
        self.ui.show_screen("midi_recorder")

    @staticmethod
    def audio_test_command():
        if shutil.which("mplayer"):
            return ["mplayer", "-nogui", "-noconsolecontrols", "-nolirc", "-nojoystick", "-really-quiet",
                    "-ao", "jack", TEST_AUDIO]
        if shutil.which("pw-play"):
            return ["pw-play", TEST_AUDIO]
        return None

    def test_audio(self):
        cmd = self.audio_test_command()
        try:
            self.test_audio_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as ex:
            logging.error(f"Test audio failed => {ex}")
            return
        zynautoconnect.request_audio_connect()
        self.ui.show_info("TEST AUDIO", 3000)
        self.fill()

    def stop_test_audio(self):
        if self.test_audio_proc:
            self.test_audio_proc.terminate()
            self.test_audio_proc = None
        self.fill()
