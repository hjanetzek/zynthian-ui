"""Chain routing: audio outputs and MIDI inputs/outputs of the active chain (zynthian_gui_audio_out,
zynthian_gui_midi_config in chain mode). The lists and route changes are shared with the Tk UI
(zyngui.zynthian_audio_out_data, zyngui.zynthian_midi_config_data)."""

import zynautoconnect
from zyncoder.zyncore import lib_zyncore
from zyngui.zynthian_audio_out_data import alsa_input_controls, audio_in_list, audio_out_list
from zyngui.zynthian_midi_config_data import (MPE_DEVICE_INFO, MPE_ZONE_INFO, REPEAT_KEY_INFO, RECORD_OFFSET_INFO, RECORD_OFFSET_MEASURE_INFO,
                                               device_drivers, driver_description, midi_config_action,
                                               midi_config_list, record_offset_measure_text)
from zynqt.screens.base import NOT_PORTED, SelectorScreen, entry
from zynqt.screens.chain_screens import list_data_entries


class AudioOut(SelectorScreen):
    name = "audio_out"
    default_icon = "zynthian_logo.png"   # Tk's selector_info default

    def build(self):
        self.playback_ports = zynautoconnect.get_hw_audio_dst_ports()
        super().build()

    def fill(self):
        chain = self.chain_manager.get_active_chain()
        self.set_title(f"{chain.get_name()}/Send Audio to ...")
        self.set_entries(list_data_entries(audio_out_list(self.chain_manager, self.playback_ports)))

    def select_action(self, index, t):
        if t == "S":
            self.chain_manager.get_active_chain().toggle_audio_out(self.entries[index]["data"][0])
            self.fill()


class AudioIn(SelectorScreen):
    """Audio inputs of the active chain (zynthian_gui_audio_in): tap toggles, long press shows the
    input's ALSA levels. With a target (show_for): its inputs instead (as Tk's set_chain), until
    the screen is left."""

    name = "audio_in"
    default_icon = "zynthian_logo.png"   # Tk's selector_info default
    target = None

    def show_for(self, target):
        self.target = target
        self.ui.show_screen(self.name)

    def hide(self):
        self.target = None

    def _chain(self):
        return self.target or self.chain_manager.get_active_chain()

    def build(self):
        self.capture_ports = zynautoconnect.get_audio_capture_ports()
        super().build()

    def fill(self):
        chain = self._chain()
        self.set_title(f"{chain.get_name()}/Capture Audio from ...")
        self.set_entries(list_data_entries(audio_in_list(chain, self.capture_ports)))

    def select_action(self, index, t):
        row = self.entries[index]["data"]
        if not row:
            return
        if t == "S":
            self._chain().toggle_audio_in(row[0])
            self.fill()
        else:
            ctrls = alsa_input_controls(self.state_manager, row[1])
            if ctrls:
                self.ui.show_screen("alsa_mixer", params=ctrls)
            else:
                self.ui.show_info("No ALSA level controls for this input.")


class MidiRouting(SelectorScreen):
    """MIDI inputs (midi_in) or outputs (midi_out) of the active chain"""

    midi_input = True

    def fill(self):
        chain = self.chain_manager.get_active_chain()
        self.set_title(f"{chain.get_name()}/MIDI {'Input' if self.midi_input else 'Output'}")
        if not chain.is_midi() or chain.midi_chan is None:
            self.set_entries([entry("This chain has no MIDI.", enabled=False)])
            return
        self.set_entries(list_data_entries(midi_config_list(self.state_manager, chain, self.midi_input)))

    def select_action(self, index, t):
        if t != "S":
            row = self.entries[index]["data"]
            if row and isinstance(row[1], int) and not isinstance(row[0], int):
                show_device_options(self.ui, self.midi_input, row[1], self.fill)
            else:
                self.ui.show_info(NOT_PORTED)
            return
        chain = self.chain_manager.get_active_chain()
        what = midi_config_action(self.state_manager, chain, self.midi_input, self.entries[index]["data"])
        if what == "midi_chan":
            self.ui.set_midi_channel()
        elif what in ("midi_cc", "midi_key_range"):
            self.ui.show_screen(what)
        elif what:
            self.ui.show_info(NOT_PORTED)
        else:
            self.fill()


class MidiIn(MidiRouting):
    name = "midi_in"
    midi_input = True


class MidiOut(MidiRouting):
    name = "midi_out"
    midi_input = False


class MidiDevices(SelectorScreen):
    """MIDI devices and services (zynthian_gui_midi_config without a chain): the main menu's
    MIDI Input and MIDI Output. Services can be switched on and off; device options are not
    ported yet."""

    midi_input = True

    def fill(self):
        self.set_title(f"MIDI {'Input' if self.midi_input else 'Output'} Devices")
        self.set_entries(list_data_entries(midi_config_list(self.state_manager, None, self.midi_input)))

    def select_action(self, index, t):
        row = self.entries[index]["data"]
        if t != "S" and row and row[0] in zynautoconnect.AUDIO2MIDI_UIDS and self.midi_input:
            # An audio to MIDI converter output: long press (Tk: bold select) shows the controls
            # of its channel (tap: its options, as any device)
            self.ui.cuia_screen_audio2midi([zynautoconnect.AUDIO2MIDI_UIDS.index(row[0]) + 1])
            return
        what = midi_config_action(self.state_manager, None, self.midi_input, row)
        if what == "options" and isinstance(row[1], int):
            show_device_options(self.ui, self.midi_input, row[1], self.fill)
        elif what:
            self.ui.show_info(NOT_PORTED)
        else:
            self.fill()


class MidiDevicesIn(MidiDevices):
    name = "midi_devices_in"
    midi_input = True


class MidiDevicesOut(MidiDevices):
    name = "midi_devices_out"
    midi_input = False


def show_device_options(ui, midi_input, idev, refresh):
    """Options of MIDI device idev (as zynthian_gui_midi_config.show_options/menu_cb): input mode,
    sequencer capture, MIDI clock, SysEx to chains, MPE device, recording offset (set, measured), controller
    drivers (ctrldev), port name."""
    try:
        port = (zynautoconnect.devices_in if midi_input else zynautoconnect.devices_out)[idev]
    except (IndexError, TypeError):
        return
    if port is None:
        return

    def act(func):
        def run():
            try:
                func()
            except Exception as e:
                ui.show_info(f"Failed: {e}")
            refresh()
        return run

    opts = []
    if midi_input and port.aliases[0] in zynautoconnect.AUDIO2MIDI_UIDS:
        # An audio to MIDI converter output (zynthian_gui_midi_config.get_options): the controls
        # of its channel
        channel = zynautoconnect.AUDIO2MIDI_UIDS.index(port.aliases[0]) + 1
        opts.append(("Audio \u2794 MIDI controls", lambda: ui.cuia_screen_audio2midi([channel]),
                     f"Audio input of channel {channel}, onset & release thresholds, noise filter and the"
                     f" mode of output {channel}.", "midi_audio.png"))
    if midi_input:
        mpe_device = zynautoconnect.is_mpe_input_zmip(idev)
        if mpe_device:
            opts.append(("Input mode (Multitimbral, MPE)", None,
                         "An MPE device is always multitimbral: its member channels reach the chains as sent. "
                         "Switch off \"MPE device\" for another input mode.", "midi_input.png"))
        elif zynautoconnect.get_midi_in_dev_mode(idev):
            opts.append(("Input mode (Active chain)", act(lambda: (lib_zyncore.zmip_set_flag_active_chain(idev, False),
                                                                  zynautoconnect.update_midi_in_dev_mode(idev))),
                         "Active chain mode: MIDI goes to the active chain. Select for multitimbral mode.",
                         "midi_input.png"))
        else:
            opts.append(("Input mode (Multitimbral)", act(lambda: (lib_zyncore.zmip_set_flag_active_chain(idev, True),
                                                                  zynautoconnect.update_midi_in_dev_mode(idev))),
                         "Multitimbral mode: MIDI goes to the chains on its channel. Select for active chain mode.",
                         "midi_input.png"))
        capture = port.aliases[0] not in zynautoconnect.get_zynseq_exclude_ports()
        opts.append((("☒" if capture else "☐") + " Sequencer capture",
                     act(lambda: zynautoconnect.toggle_zynseq_input_zmop(idev)),
                     "Use this input device for live recording from the step sequencer.", "midi_input.png"))
        clock = zynautoconnect.get_ext_clock_zmip() == idev
        opts.append((("☒" if clock else "☐") + " MIDI Clock Source",
                     act(lambda: zynautoconnect.set_ext_clock_zmip(-1 if clock else idev)),
                     "Sync to MIDI clock from this device (only one device at a time).", "midi_input.png"))
        sysex = bool(lib_zyncore.zmip_get_flag_sysex(idev))
        opts.append((("☒" if sysex else "☐") + " SysEx to chains",
                     act(lambda: lib_zyncore.zmip_set_flag_sysex(idev, not sysex)),
                     "Send System Exclusive messages from this device to chains, e.g. to load patches from an"
                     " editor. Follows input mode: active chain or all routed chains.", "midi_input.png"))
        opts.append((("☒" if mpe_device else "☐") + " MPE device",
                     act(lambda: zynautoconnect.set_mpe_device(idev, not mpe_device)),
                     MPE_DEVICE_INFO.split("\n\n", 1)[1], "midi_input.png"))
        if mpe_device:
            zone = zynautoconnect.get_mpe_device_zone(idev)
            for z in zynautoconnect.MPE_ZONES:
                opts.append(((" ☒ " if z == zone else " ☐ ") + zynautoconnect.MPE_ZONE_LABELS[z],
                             act(lambda z=z: zynautoconnect.set_mpe_device_zone(idev, z)),
                             MPE_ZONE_INFO.split("\n\n", 1)[1], "midi_input.png"))
        repeat = zynautoconnect.get_repeat_key(idev)
        nxt = zynautoconnect.REPEAT_KEY_MODES[(zynautoconnect.REPEAT_KEY_MODES.index(repeat) + 1)
                                              % len(zynautoconnect.REPEAT_KEY_MODES)]
        opts.append((f"Repeated key: {zynautoconnect.REPEAT_KEY_LABELS[repeat]}",
                     act(lambda: zynautoconnect.set_repeat_key(idev, nxt)),
                     REPEAT_KEY_INFO.split("\n\n", 1)[1], "midi_input.png"))

        def set_offset(ms):
            zynautoconnect.set_record_offset_ms(idev, ms)
            refresh()

        opts.append((f"Recording offset: {zynautoconnect.record_offset_label(idev)}",
                     lambda: ui.edit_value("Recording offset (ms)", zynautoconnect.get_record_offset_ms(idev), 0,
                                           zynautoconnect.RECORD_OFFSET_MAX_MS, set_offset),
                     RECORD_OFFSET_INFO.split("\n\n", 1)[1], "midi_input.png"))
        if zynautoconnect.get_record_offset_measure_ports(idev):
            def measured(ms):
                ui.show_info(record_offset_measure_text(ms), 4000)
                refresh()

            def measure():
                ui.show_info("Measuring the MIDI round trip...", 3000)
                ui.run_background(lambda: zynautoconnect.measure_record_offset(idev), measured)

            opts.append(("Measure recording offset", measure, RECORD_OFFSET_MEASURE_INFO.split("\n\n", 1)[1],
                         "midi_input.png"))
    else:
        sending = port.aliases[0] in zynautoconnect.get_midi_clock_output_ports()
        opts.append((("☒" if sending else "☐") + " Send MIDI Clock",
                     act(lambda: zynautoconnect.toggle_midi_clock_output_zmop(idev)),
                     "Send MIDI clock to this device.", "midi_output.png"))

    if midi_input:
        cdm = ui.state_manager.ctrldev_manager
        drivers = device_drivers(ui.state_manager, idev)
        if drivers:
            opts.append(("Drivers", None, None, None))
        for driver_class, loaded in drivers:
            if loaded:
                action = act(lambda: cdm.unload_driver(idev, True))
            else:
                action = act(lambda c=driver_class: cdm.load_driver(idev, c.__name__))
            opts.append((("☒ " if loaded else "☐ ") + driver_class.get_driver_name(), action,
                         driver_description(driver_class, ui.state_manager, idev), "midi_input.png"))
        if drivers:
            opts.append(("Advanced", None, None, None))

    def rename(name):
        zynautoconnect.set_port_friendly_name(port, name)
        refresh()

    opts.append(("Rename port",
                 lambda: ui.show_keyboard(rename, port.aliases[1], "Port name"), "Rename this port.", None))
    opts.append(("Reset name", act(lambda: zynautoconnect.set_port_friendly_name(port)),
                 "Back to the port's own name.", None))
    ui.show_options(port.aliases[1], opts)
