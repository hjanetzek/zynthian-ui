"""Mixer strips and meters for the Qt UI.

MixerModel: one row per chain with a mixer processor (channel strips; the main mixbus, chain 0,
in its own model), with the strip's controller values. Values change through zynsigman
(SS_ZYNMIXER_SET_VALUE, via SignalBridge), whoever changed them (this UI, MIDI, OSC, a snapshot).

MixerMeters: the strips' levels, read from zynmixer in one call per mixer at frame rate (like
the Tk mixer's update_dpm_states) and exposed as one list property, which the QML meters bind to.
"""

import logging
import os
from time import monotonic

from zyngui import zynthian_gui_config

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QObject, QTimer, Qt, Property, Signal,
                            Slot)

# A modulation chain's activity meter (docs/modulation.md "Modulation chains"): read this often at most
MODULATION_METER_HZ = 20


def meter_fraction(pos):
    """Meter height fraction of a zynmixer DPM value (getDpm/getDpmHold: inverted meter position,
    0 = full scale, 1 = empty, linear in dB over the configured DPM range, as zynthian_gui_dpm)"""
    return 1.0 - max(0.0, min(1.0, pos))


def fader_label_lines(chain):
    """The strip label, as the Tk mixer's draw_fader_text (upstream #1864, ccc2d58b): (lines, short).

    lines: the chain's title (its name, "Main", the audio input or effect return), then "bank/preset" when
    the processor has several banks and the title doesn't end with the bank (Pianoteq: "PT: <instrument>"),
    else the preset; empty lines left out. short: the second line's shorter form (the preset alone), shown
    when "bank/preset" doesn't fit the strip (Tk measures it against the strip's width), or ""."""
    parts = list(chain.get_description_parts(basepath=False, preset=True)) + ["", "", ""]
    line1 = parts[0] or ""
    bank, preset = parts[1] or "", parts[2] or ""
    short = ""
    if bank and not line1.endswith(bank):
        line2 = bank
        if preset:
            line2 += "/" + preset
            short = preset
    else:
        line2 = preset
    return [line for line in (line1, line2) if line], short


class MixerModel(QAbstractListModel):
    ChainIdRole, NameRole, MidiChanRole, LevelRole, BalanceRole, MuteRole, SoloRole, RecordRole, \
        IsMixbusRole, MeterIndexRole, ActiveRole, ToggleRole, ToggleLabelRole, DescriptionRole, \
        LegendRole, HasMixerRole, ActiveMidiRole, DescriptionShortRole, HasMuteRole, HasToggleRole, \
        IsModulationRole = range(Qt.UserRole + 1, Qt.UserRole + 22)

    _ROLE_NAMES = {ChainIdRole: b"chainId", NameRole: b"name", MidiChanRole: b"midiChan",
                   LevelRole: b"level", BalanceRole: b"balance", MuteRole: b"mute",
                   SoloRole: b"solo", RecordRole: b"record", IsMixbusRole: b"isMixbus",
                   MeterIndexRole: b"meterIndex", ActiveRole: b"active",
                   ToggleRole: b"toggle", ToggleLabelRole: b"toggleLabel",
                   DescriptionRole: b"description", LegendRole: b"legend", HasMixerRole: b"hasMixer",
                   ActiveMidiRole: b"activeMidi", DescriptionShortRole: b"descriptionShort",
                   HasMuteRole: b"hasMute", HasToggleRole: b"hasToggle",
                   IsModulationRole: b"isModulation"}
    _SYMBOL_ROLES = {"level": LevelRole, "balance": BalanceRole, "mute": MuteRole,
                     "solo": SoloRole, "record": RecordRole}
    # A modulation chain's strip (MM, docs/modulation.md "Modulation chains"): the fader is its
    # amount, the mute its hold; no balance, solo, record or sends
    _MODULATION_SYMBOLS = {"level": "amount", "mute": "hold"}

    countChanged = Signal()
    activeRowChanged = Signal()

    def __init__(self, chain_manager, bridge, main_only=False, parent=None):
        super().__init__(parent)
        self.chain_manager = chain_manager
        self.main_only = main_only
        self.chain_ids = []
        bridge.chainsChanged.connect(self.reload)
        bridge.snapshotLoaded.connect(self.update_rows)
        bridge.mixerValueChanged.connect(self._mixer_value)
        bridge.modulationStripChanged.connect(self._modulation_value)
        bridge.activeChainChanged.connect(self._active_chain)
        self.reload()

    # Rows

    def _loading(self):
        """A snapshot is loading: chains and mixer values change many times (each removed and
        added processor, each restored value), and the strips are updated once at the end
        (snapshotLoaded)"""
        try:
            return self.chain_manager.state_manager.is_busy("load snapshot")
        except AttributeError:
            return False

    @Slot()
    def reload(self):
        if not self._loading():
            self.update_rows()

    @Slot()
    def update_rows(self):
        chain_ids = [chain_id for chain_id, chain in self.chain_manager.chains.items()
                     if (chain_id == 0) == self.main_only]
        if chain_ids != self.chain_ids:
            if not self._move_rows(chain_ids):
                self.beginResetModel()
                self.chain_ids = chain_ids
                self.endResetModel()
            self.countChanged.emit()
        self.activeRowChanged.emit()
        # Names, mixer processors, values and meter indexes may have changed
        if self.chain_ids:
            self.dataChanged.emit(self.index(0), self.index(len(self.chain_ids) - 1))

    def _move_rows(self, chain_ids):
        """Remove and insert rows instead of resetting the model, so that the views keep the
        delegates of the strips that stay (a reset rebuilds all of them). Only if those strips
        keep their order; returns False otherwise."""
        new, old = set(chain_ids), set(self.chain_ids)
        if [c for c in self.chain_ids if c in new] != [c for c in chain_ids if c in old]:
            return False
        self.chain_ids = list(self.chain_ids)
        # Remove runs of rows, from the end
        end = len(self.chain_ids)
        while end > 0:
            if self.chain_ids[end - 1] in new:
                end -= 1
                continue
            start = end - 1
            while start > 0 and self.chain_ids[start - 1] not in new:
                start -= 1
            self.beginRemoveRows(QModelIndex(), start, end - 1)
            del self.chain_ids[start:end]
            self.endRemoveRows()
            end = start
        # Insert runs of rows
        row = 0
        while row < len(chain_ids):
            if row < len(self.chain_ids) and self.chain_ids[row] == chain_ids[row]:
                row += 1
                continue
            end = row
            while end < len(chain_ids) and chain_ids[end] not in old:
                end += 1
            if end == row:
                return False  # not reached: the kept strips are in order
            self.beginInsertRows(QModelIndex(), row, end - 1)
            self.chain_ids[row:row] = chain_ids[row:end]
            self.endInsertRows()
            row = end
        return True

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.chain_ids)

    @Property(int, notify=countChanged)
    def count(self):
        return len(self.chain_ids)

    @Property(int, notify=activeRowChanged)
    def activeRow(self):
        """The active chain's row, -1 if it has none (the main chain in the strips' model): for
        views that scroll to it"""
        active = self.chain_manager.active_chain
        try:
            return self.chain_ids.index(active.chain_id) if active else -1
        except ValueError:
            return -1

    def roleNames(self):
        return self._ROLE_NAMES

    def chain(self, row):
        try:
            return self.chain_manager.chains[self.chain_ids[row]]
        except (IndexError, KeyError):
            return None

    @staticmethod
    def _controller(chain, symbol):
        proc = chain.zynmixer_proc if chain else None
        if proc is None:
            mm = getattr(chain, "modulation_proc", None) if chain else None
            if mm is None or symbol not in MixerModel._MODULATION_SYMBOLS:
                return None
            return mm.controllers_dict.get(MixerModel._MODULATION_SYMBOLS[symbol])
        return proc.controllers_dict.get(symbol)

    @staticmethod
    def _strip(chain):
        """The chain's strip processor: its mixer strip, or a modulation chain's (MM)"""
        return chain.zynmixer_proc or getattr(chain, "modulation_proc", None)

    def data(self, index, role=Qt.DisplayRole):
        chain = self.chain(index.row()) if index.isValid() else None
        if chain is None:
            return None
        if role == self.ChainIdRole:
            return chain.chain_id
        if role == self.NameRole:
            return chain.get_name() or f"Chain {chain.chain_id}"
        if role == self.MidiChanRole:
            return -1 if chain.midi_chan is None or chain.midi_chan > 15 else chain.midi_chan
        if role == self.IsMixbusRole:
            return bool(chain.zynmixer_proc and chain.zynmixer_proc.eng_code == "MR")
        if role == self.MeterIndexRole:
            return index.row()
        if role == self.IsModulationRole:
            return getattr(chain, "modulation_proc", None) is not None
        if self._strip(chain) is None and role in (self.MuteRole, self.SoloRole, self.ToggleRole,
                                                    self.ToggleLabelRole, self.HasMuteRole, self.HasToggleRole):
            # A MIDI-only chain (no strip): its mute and solo are its MIDI input's (the chain
            # manager's); the toggle only when it is solo (recording is audio)
            midi = chain.is_midi_only()
            solo_toggle = midi and zynthian_gui_config.mixer_toggle == "solo"
            if role == self.MuteRole:
                return bool(midi and self.chain_manager.get_chain_mute(chain.chain_id))
            if role == self.SoloRole:
                return bool(midi and self.chain_manager.get_chain_solo(chain.chain_id))
            if role == self.ToggleRole:
                return bool(solo_toggle and self.chain_manager.get_chain_solo(chain.chain_id))
            if role == self.ToggleLabelRole:
                return "Solo" if solo_toggle else ""
            if role == self.HasMuteRole:
                return midi
            return solo_toggle
        if role == self.HasMuteRole:
            return self._strip(chain) is not None
        if role == self.HasToggleRole:
            return self._controller(chain, zynthian_gui_config.mixer_toggle) is not None
        if role in (self.ToggleRole, self.ToggleLabelRole):
            # The strip's second button: the controller chosen in admin (mixer_toggle), as Tk
            zctrl = self._controller(chain, zynthian_gui_config.mixer_toggle)
            if role == self.ToggleLabelRole:
                return zctrl.name if zctrl else ""
            return bool(zctrl and zctrl.value)
        if role in (self.DescriptionRole, self.DescriptionShortRole):
            # Two lines (title, bank/preset or preset), as the Tk mixer's vertical strip label, and the
            # second line's short form for strips too narrow for it (fader_label_lines)
            try:
                lines, short = fader_label_lines(chain)
            except Exception:
                lines, short = [chain.get_name() or ""], ""
            return "\n".join(lines) if role == self.DescriptionRole else short
        if role == self.LegendRole:
            return self._legend(chain)
        if role == self.HasMixerRole:
            # (a modulation chain's strip: its fader and meter, no balance: isModulation)
            return self._strip(chain) is not None
        if role == self.ActiveRole:
            active = self.chain_manager.active_chain
            return bool(active and active.chain_id == chain.chain_id)
        if role == self.ActiveMidiRole:
            # The chain that gets the MIDI input (Tk: legend_strip_midi_bg in the highlight colour)
            active = getattr(self.chain_manager, "active_midi_chain", None)
            return bool(active and active.chain_id == chain.chain_id)
        for symbol, r in self._SYMBOL_ROLES.items():
            if role == r:
                zctrl = self._controller(chain, symbol)
                if zctrl is None:
                    return 0.0 if symbol in ("level", "balance") else False
                return float(zctrl.value) if symbol in ("level", "balance") else bool(zctrl.value)
        return None

    @staticmethod
    def _legend(chain):
        """The Tk mixer's legend text (zynthian_gui_mixer strip draw_control): forkawesome icons
        for the chain's kind and its MIDI channel"""
        speaker, mic, quaver, sliders = "\uf028", "\uf130", "\u266b", "\uf1de"
        if chain.chain_id == 0:
            return "Main"
        try:
            if getattr(chain, "modulation_proc", None) is not None:
                # A modulation chain: forkawesome's heartbeat, its MIDI channel if it has one
                if chain.midi_chan is not None and 0 <= chain.midi_chan < 16:
                    return f"\uf21e {chain.midi_chan + 1}"
                return "\uf21e" + (" All" if chain.midi_chan == 0xffff else "")
            if chain.is_generator():
                # Clip launcher chains (MIDI channels 16-31): the launcher column's letter
                if chain.midi_chan is not None and 15 < chain.midi_chan < 32:
                    from zynlibs.zynseq.zynseq import CHANNEL_CHARS
                    return f"{speaker} {CHANNEL_CHARS[chain.midi_chan]}"
                return speaker
            if chain.is_midi():
                # (a synth with audio inputs: the microphone once an input is set)
                audio_in = chain.audio_thru or bool(chain.audio_in and chain.synth_takes_audio())
                txt = (mic + quaver) if audio_in else quaver + " "
                if chain.midi_chan is not None and 0 <= chain.midi_chan < 16:
                    return txt + str(chain.midi_chan + 1)
                return txt + ("All" if chain.midi_chan == 0xffff else "Err")
            if chain.is_audio():
                if chain.zynmixer_proc and chain.zynmixer_proc.eng_code == "MI":
                    return mic
                try:
                    return f"{sliders} {int(chain.title.split(' ')[-1])}"
                except (ValueError, AttributeError, IndexError):
                    return sliders
        except Exception:
            pass
        return ""

    def strip_for(self, mixbus, chan):
        for row, chain_id in enumerate(self.chain_ids):
            chain = self.chain_manager.chains.get(chain_id)
            proc = chain.zynmixer_proc if chain else None
            if proc and proc.mixer_chan == chan and (proc.eng_code == "MR") == mixbus:
                return row
        return None

    @Slot()
    def _active_chain(self):
        if not self._loading():
            self.activeRowChanged.emit()
        if self.chain_ids and not self._loading():
            self.dataChanged.emit(self.index(0), self.index(len(self.chain_ids) - 1),
                                  [self.ActiveRole, self.ActiveMidiRole])

    @Slot(bool, int, str, float)
    def _mixer_value(self, mixbus, chan, symbol, value):
        if self._loading():
            return
        roles = [self._SYMBOL_ROLES[symbol]] if symbol in self._SYMBOL_ROLES else []
        if symbol == zynthian_gui_config.mixer_toggle:
            roles.append(self.ToggleRole)
        row = self.strip_for(mixbus, chan) if roles else None
        if row is not None:
            i = self.index(row)
            self.dataChanged.emit(i, i, roles)

    @Slot(int, str, float)
    def _modulation_value(self, chain_id, symbol, value):
        if self._loading():
            return
        roles = {"amount": [self.LevelRole], "hold": [self.MuteRole]}.get(symbol)
        if roles and chain_id in self.chain_ids:
            i = self.index(self.chain_ids.index(chain_id))
            self.dataChanged.emit(i, i, roles)

    # Changes from the UI: through the processor's controllers, as the Tk mixer does, so MIDI
    # learn, snapshots and feedback work the same

    def _set(self, row, symbol, value):
        zctrl = self._controller(self.chain(row), symbol)
        if zctrl is not None:
            zctrl.set_value(value)

    @Slot(int, float)
    def setLevel(self, row, value):
        self._set(row, "level", max(0.0, min(1.0, value)))

    @Slot(int, float)
    def setBalance(self, row, value):
        self._set(row, "balance", max(-1.0, min(1.0, value)))

    def _midi_changed(self):
        """A MIDI-only chain's mute / solo changed (no mixer signal for them)"""
        if self.chain_ids:
            self.dataChanged.emit(self.index(0), self.index(len(self.chain_ids) - 1),
                                  [self.MuteRole, self.SoloRole, self.ToggleRole])

    @Slot(int)
    def toggleMute(self, row):
        chain = self.chain(row)
        zctrl = self._controller(chain, "mute")
        if zctrl is not None:
            zctrl.set_value(int(not zctrl.value))
        elif chain is not None and chain.is_midi_only():
            self.chain_manager.set_chain_mute(chain.chain_id, not self.chain_manager.get_chain_mute(chain.chain_id))
            self._midi_changed()

    @Slot(int)
    def toggleControl(self, row):
        chain = self.chain(row)
        zctrl = self._controller(chain, zynthian_gui_config.mixer_toggle)
        if zctrl is not None:
            zctrl.set_value(int(not zctrl.value))
        elif chain is not None and chain.is_midi_only() and zynthian_gui_config.mixer_toggle == "solo":
            self.chain_manager.set_chain_solo(chain.chain_id, not self.chain_manager.get_chain_solo(chain.chain_id))
            self._midi_changed()


class MixerMeters(QObject):
    """Levels of the strips of a MixerModel: for row r, levels[4r..4r+3] are channel A, channel
    B, hold A, hold B, as fractions of the meter height (0 = empty). Runs while active.

    Also per row, as the Tk mixer's refresh_status: progress[r], the clip progress (0..100 %) of
    the chain's sequencer channel (the main strip: the phrase, zynseq.progress[32]), and
    midiActivity[r], whether the chain's ZMOP saw MIDI (state_manager.status_midi_zmop)."""

    levelsChanged = Signal()
    activeChanged = Signal()
    activityChanged = Signal()

    def __init__(self, state_manager, model, parent=None):
        super().__init__(parent)
        self.state_manager = state_manager
        self.model = model
        self._levels = []
        self._progress = []
        self._midi = []
        self._active = False
        self._mod_activity = {}     # chain id => (time, a modulation chain's activity)
        hz = int(os.environ.get("ZYNTHIAN_QT_METER_HZ", 30))
        self._timer = QTimer(self, interval=max(10, round(1000 / hz)), timerType=Qt.PreciseTimer)
        self._timer.timeout.connect(self.update)

    @Property("QVariantList", notify=levelsChanged)
    def levels(self):
        return self._levels

    @Property("QVariantList", notify=activityChanged)
    def progress(self):
        return self._progress

    @Property("QVariantList", notify=activityChanged)
    def midiActivity(self):
        return self._midi

    def _update_activity(self):
        sm = self.state_manager
        zynseq = getattr(sm, "zynseq", None)
        zmop = sm.status_midi_zmop or 0
        progress, midi = [], []
        for row in range(self.model.rowCount()):
            chain = self.model.chain(row)
            p = 0.0
            try:
                if chain is not None and zynseq is not None:
                    if chain.midi_chan is not None and chain.midi_chan < 32:
                        p = float(zynseq.progress[chain.midi_chan])
                    elif chain.chain_id == 0:
                        p = float(zynseq.progress[32])
            except (IndexError, TypeError, ValueError):
                p = 0.0
            progress.append(max(0.0, min(100.0, p)))
            midi.append(bool(chain is not None and chain.zmop_index is not None
                             and zmop & (1 << chain.zmop_index)))
        if progress != self._progress or midi != self._midi:
            self._progress = progress
            self._midi = midi
            self.activityChanged.emit()

    def _modulation_activity(self, chain):
        """A modulation chain's activity for its strip's meter (ModulationManager.chain_activity),
        read at most MODULATION_METER_HZ times a second (the meters' timer runs faster)"""
        now = monotonic()
        cached = self._mod_activity.get(chain.chain_id)
        if cached is not None and now - cached[0] < 1.0 / MODULATION_METER_HZ:
            return cached[1]
        value = 0.0
        modulation = getattr(self.state_manager, "modulation", None)
        if modulation is not None:
            try:
                modulation.poll_renderer(now)   # (rate-limited: the CV outputs' monitor values)
                value = float(modulation.chain_activity(chain))
            except Exception as e:
                logging.debug(f"Modulation activity: {e}")
        self._mod_activity[chain.chain_id] = (now, value)
        return value

    def _get_active(self):
        return self._active

    def _set_active(self, active):
        if active == self._active:
            return
        self._active = active
        sm = self.state_manager
        # Kept enabled while websocket "dpm_state" subscribers need it (as zynthian_gui_mixer.hide)
        ui = getattr(zynthian_gui_config, "zyngui", None)
        keep = not active and getattr(ui, "websocket_has_subscribers", lambda s: False)("dpm_state")
        for mixer in (sm.zynmixer_chan, sm.zynmixer_bus):
            if mixer and not keep:
                mixer.enable_dpm(active)
        if active:
            self._timer.start()
        else:
            self._timer.stop()
        self.activeChanged.emit()

    active = Property(bool, _get_active, _set_active, notify=activeChanged)

    @Slot()
    def update(self):
        sm = self.state_manager
        try:
            self._update_activity()
        except Exception as e:
            logging.debug(f"Mixer activity update: {e}")
        try:
            sm.zynmixer_chan.update_dpm_states()
            sm.zynmixer_bus.update_dpm_states()
        except Exception as e:
            logging.debug(f"DPM update: {e}")
            return
        levels = []
        # Peak meters of the chain strips can be switched off (admin); the main strip has them always
        if not (zynthian_gui_config.enable_dpm or self.model.main_only):
            levels = [0.0] * (4 * self.model.rowCount())
            if levels != self._levels:
                self._levels = levels
                self.levelsChanged.emit()
            return
        for row in range(self.model.rowCount()):
            chain = self.model.chain(row)
            proc = chain.zynmixer_proc if chain else None
            if proc is None and getattr(chain, "modulation_proc", None) is not None:
                # A modulation chain: its activity (both bars), at most MODULATION_METER_HZ
                act = self._modulation_activity(chain)
                levels += [act, act, 0.0, 0.0]
                continue
            if proc is None or proc.mixer_chan is None:
                levels += [0.0, 0.0, 0.0, 0.0]
                continue
            dpm = proc.zynmixer.dpm[proc.mixer_chan]
            levels += [meter_fraction(dpm.a), meter_fraction(dpm.b),
                       meter_fraction(dpm.a_hold), meter_fraction(dpm.b_hold)]
        if levels != self._levels:
            self._levels = levels
            self.levelsChanged.emit()
