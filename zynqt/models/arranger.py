"""The arranger (docs/qt-arranger.md): a zynseq sequence laid out in time, read and play. Tracks as
rows (channel, the chain's name, the launcher group's colour), their patterns as blocks along a
bar ruler (the sequence's timebase: time signatures and tempo changes), the play position from
zynseq; play / stop / locate through zynseq; IMPORT a MIDI file as a song (zyngui.zynthian_smf_song).

Tk's arranger (zyngui/zynthian_gui_arranger.py, off on tomita) edited sequences of the old API; this
one only reads and plays (editing: later, the hooks are the block taps).

The model reads through a backend: ZynseqBackend (libzynseq, the chains) or the playground's fake
(zynqt/playground/fakes.py). Only PySide6 and the standard library at import, for the playground."""

import json
import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

PPQN = 1920
CMD_NOTE_ON = 0x90
SONG_GROUP = 40            # zyngui.zynthian_smf_song.SONG_GROUP
SEQ_STOPPED, SEQ_PLAYING, SEQ_STARTING, SEQ_STOPPING = 0, 1, 2, 3
TIMEBASE_TEMPO, TIMEBASE_TIMESIG = 1, 2
PREVIEW_NOTES = 4000       # notes per block drawn in its preview at most
ZOOM_MIN, ZOOM_MAX = 0.05, 16.0


def bar_grid(timebase, length_beats, default_bpb=4):
    """The bars of a sequence: [{"bar", "beat" (its start), "bpb"}] up to length_beats, from its
    timebase events [{"bar", "tick", "type", "value"}] (zynseq's: a time signature at a bar's start,
    bars before the first one have default_bpb), and its tempo changes [{"beat", "bpm"}]"""
    events = sorted(timebase or [], key=lambda e: (e["bar"], e["tick"]))
    sigs = {e["bar"]: e["value"] for e in events if e["type"] == TIMEBASE_TIMESIG and e["value"]}
    bars = []
    starts = {}
    bar, beat, bpb = 1, 0, default_bpb or 4
    last_sig_bar = max(sigs) if sigs else 1
    while beat < length_beats or bar <= last_sig_bar:
        bpb = sigs.get(bar, bpb)
        starts[bar] = (beat, bpb)
        if beat < length_beats:
            bars.append({"bar": bar, "beat": beat, "bpb": bpb})
        beat += bpb
        bar += 1
        if bar > 65535:
            break
    tempos = []
    for e in events:
        if e["type"] == TIMEBASE_TEMPO and e["value"]:
            start, b = starts.get(e["bar"], (None, bpb))
            if start is None:      # past the bars counted: on from the last one
                last = max(starts)
                start = starts[last][0] + (e["bar"] - last) * starts[last][1]
            tempos.append({"beat": start + e["tick"] / PPQN, "bpm": e["value"] / 100.0})
    return bars, tempos


def bar_at(bars, beat):
    """The bar (an entry of bars) at beat: the last one starting at or before it"""
    found = bars[0] if bars else {"bar": 1, "beat": 0, "bpb": 4}
    for b in bars:
        if b["beat"] > beat + 1e-9:
            break
        found = b
    return found


def song_from_state(state, ref, chain_names=None, colours=None, info=None):
    """The sequence ref (scene, phrase, sequence) of a zynseq state (getState() decoded) for the
    arranger: {title, ref, lengthBeats, bars, tempos, tracks: [{index, channel, name, chain, color,
    group, blocks: [{start, length, pattern, label, notes: [[beat, length, pitch]], low, high}]}]},
    None if there is no such sequence. chain_names: {MIDI channel: chain name}; colours: [16
    colours] by channel; info: the song's information (zynseq.get_song_info: the file's track
    names), else the tracks are named by their chains"""
    scene, phrase, seq = ref
    try:
        jphrase = state["scenes"][scene]["phrases"][phrase]
        jseq = jphrase["sequences"][seq]
    except (KeyError, IndexError, TypeError):
        return None
    if not jseq:
        return None
    patterns = state.get("patns", {})
    tracks = []
    length_clocks = 0
    for i, jtrack in enumerate(jseq.get("tracks", [])):
        chan = jtrack.get("chan", 0)
        blocks = []
        for pos, pid in sorted(((int(p), v) for p, v in (jtrack.get("patns") or {}).items())):
            jpat = patterns.get(str(pid), {})
            beats = jpat.get("beats", 4)
            spb = max(1, jpat.get("steps", beats * 4) // max(1, beats))
            notes = []
            for ev in jpat.get("events", []):
                if len(ev) > 4 and ev[3] == CMD_NOTE_ON:
                    notes.append([(ev[0] + ev[1]) / spb, ev[2] / spb, ev[4]])
            if len(notes) > PREVIEW_NOTES:
                notes = notes[::(len(notes) + PREVIEW_NOTES - 1) // PREVIEW_NOTES]
            pitches = [n[2] for n in notes]
            blocks.append({"start": pos / PPQN, "length": beats, "pattern": pid,
                           "label": f"{pid}", "notes": notes,
                           "low": min(pitches) if pitches else 60, "high": max(pitches) if pitches else 60})
            length_clocks = max(length_clocks, pos + beats * PPQN)
        chain = (chain_names or {}).get(chan) or ""
        try:
            name = info["tracks"][i]["name"] or chain
        except (TypeError, KeyError, IndexError):
            name = chain
        tracks.append({"index": i, "channel": chan, "name": name, "chain": chain if chain != name else "",
                       "group": chan,
                       "color": (colours[chan] if colours and chan < len(colours) else "#808080"),
                       "blocks": blocks})
    length = length_clocks / PPQN
    bars, tempos = bar_grid(jseq.get("timebase"), length, jphrase.get("bpb") or state.get("bpb") or 4)
    title = jseq.get("name") or ""
    return {"title": title, "ref": list(ref), "lengthBeats": length, "bars": bars, "tempos": tempos,
            "tracks": tracks}


def songs_in_state(state, letters="ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    """The sequences worth arranging: [(title, (scene, phrase, sequence))]: the songs (scenes after
    the first: imported MIDI files), then the launcher's sequences with notes (scene 0)"""
    patterns = state.get("patns", {})

    def has_notes(jseq):
        for jtrack in jseq.get("tracks", []) or []:
            for pid in (jtrack.get("patns") or {}).values():
                if any(len(ev) > 4 and ev[3] == CMD_NOTE_ON for ev in patterns.get(str(pid), {}).get("events", [])):
                    return True
        return False

    songs, pads = [], []
    for s, jscene in enumerate(state.get("scenes", [])):
        for p, jphrase in enumerate(jscene.get("phrases", []) or []):
            for q, jseq in enumerate(jphrase.get("sequences", []) or []):
                if not jseq or not has_notes(jseq):
                    continue
                name = jseq.get("name") or ""
                if s > 0:
                    songs.append((name or f"Song {len(songs) + 1}", (s, p, q)))
                else:
                    pad = f"{letters[q % len(letters)]}{p + 1}"
                    pads.append((f"Pad {pad}" + (f": {name}" if name else ""), (s, p, q)))
    return songs + pads


class ZynseqBackend:
    """The arranger's access to libzynseq and the chains (the real UI)"""

    def __init__(self, ui):
        self.ui = ui

    @property
    def zynseq(self):
        return self.ui.state_manager.zynseq

    @property
    def libseq(self):
        return self.zynseq.libseq

    def state(self):
        from zynlibs.zynseq.zynseq import take_string  # the real UI only: the playground has its own backend
        return json.loads(take_string(self.libseq, self.libseq.getState()))

    def chain_names(self):
        names = {}
        for chain in list(self.ui.state_manager.chain_manager.chains.values()):
            chan = getattr(chain, "midi_chan", None)
            if isinstance(chan, int) and 0 <= chan < 16 and chan not in names:
                try:
                    names[chan] = chain.get_title() if hasattr(chain, "get_title") else (chain.title or "")
                except Exception:
                    names[chan] = getattr(chain, "title", "") or ""
        return names

    def colours(self):
        from zyngui import zynthian_gui_config
        return [c["rgb"] for c in zynthian_gui_config.LAUNCHER_COLOUR[:16]]

    def song_info(self, ref):
        return self.zynseq.get_song_info(*ref)

    @property
    def chain_manager(self):
        return self.ui.state_manager.chain_manager

    def chain_states(self, channels):
        """{channel: {chainId, mute, solo, record (None: no record arm: a MIDI-only chain)}} of the
        chain playing each channel (the first one on it), as the mixer has them"""
        cm = self.chain_manager
        out = {}
        for chain in list(cm.chains.values()):
            chan = getattr(chain, "midi_chan", None)
            if chan not in channels or chan in out or chain.chain_id == 0:
                continue
            record = None
            if chain.zynmixer_proc:
                rec = chain.zynmixer_proc.controllers_dict.get("record")
                record = bool(rec.value) if rec is not None else None
            elif not chain.is_midi_only():
                continue
            out[chan] = {"chainId": chain.chain_id, "mute": cm.get_chain_mute(chain.chain_id),
                         "solo": cm.get_chain_solo(chain.chain_id), "record": record}
        return out

    def toggle_chain(self, chain_id, what):
        """Toggle a chain's mute, solo (the chain manager: mixer strip or MIDI input) or record arm
        (the strip's)"""
        cm = self.chain_manager
        if what == "mute":
            cm.set_chain_mute(chain_id, not cm.get_chain_mute(chain_id))
        elif what == "solo":
            cm.set_chain_solo(chain_id, not cm.get_chain_solo(chain_id))
        elif what == "record":
            chain = cm.chains.get(chain_id)
            rec = chain.zynmixer_proc.controllers_dict.get("record") if chain and chain.zynmixer_proc else None
            if rec is not None:
                rec.set_value(int(not rec.value))

    def hold(self, ref):
        """The sequence's hold point (clock), 0xFFFFFFFF for none"""
        return self.libseq.getSequenceHold(*ref)

    def set_hold(self, ref, clock):
        self.libseq.setSequenceHold(*ref, 0xFFFFFFFF if clock is None else int(clock))

    def set_loop(self, ref, start, end):
        self.libseq.setSequenceLoop(*ref, int(start), int(end))

    def tempo_factor(self):
        return float(self.libseq.getTempoFactor())

    def set_tempo_factor(self, factor):
        self.libseq.setTempoFactor(float(factor))

    def track_muted(self, ref, track):
        return bool(self.libseq.isMuted(*ref, track))

    def mute_track(self, ref, track, mute):
        """zynseq's own track mute (runtime: not in the state)"""
        if bool(self.libseq.isMuted(*ref, track)) != bool(mute):
            self.libseq.toggleMute(*ref, track)

    def send_note(self, chan, note, velocity):
        """A note into zynthian's MIDI path (as the UI's: to the chains on chan; velocity 0: off)"""
        from zyncoder.zyncore import lib_zyncore
        if velocity > 0:
            lib_zyncore.ui_send_note_on(chan, note, velocity)
        else:
            lib_zyncore.ui_send_note_off(chan, note, 0)

    def timebase(self):
        """(tempo, beats per bar) of the transport"""
        return float(self.libseq.getTempo()), int(self.libseq.getBpb())

    def set_timebase(self, tempo, bpb):
        self.libseq.setTempo(tempo)
        self.libseq.setBpb(bpb)

    def position(self, ref):
        """(clock, play state)"""
        return self.libseq.getSequencePlayPosition(*ref), self.libseq.getPlayState(*ref)

    def tempo(self):
        return float(self.libseq.getTempo())

    def locate(self, ref, clock):
        self.libseq.setSequencePlayPosition(*ref, int(clock))

    def play(self, ref):
        if ref[0] > 0:
            # A song plays once (enableChannel() on a chain change sets the sequence of that channel
            # in every scene to loop / disabled)
            self.libseq.setSequenceRepeat(*ref, 1)
        self.libseq.setPlayState(*ref, SEQ_STARTING)

    def stop(self, ref):
        self.libseq.setPlayState(*ref, SEQ_STOPPED)

    def import_file(self, path):
        """A MIDI file as a new song: its ref, or raises zynthian_smf_song.SmfError"""
        from zyngui import zynthian_smf_song
        ref, plan = zynthian_smf_song.import_smf(self.libseq, path)
        self.zynseq.set_song_info(ref.scene, ref.phrase, ref.sequence, zynthian_smf_song.song_info(plan, path))
        self.zynseq.refresh_state()
        return (ref.scene, ref.phrase, ref.sequence), plan.info


class Arranger(QObject):
    """The arranger screen (ZynUI: build / hide / bar_actions / CUIAs) and its QML model"""
    name = "arranger"

    songsChanged = Signal()
    songChanged = Signal()
    songSwitched = Signal()     # another sequence shown (the view starts at its beginning)
    chainsChanged = Signal()    # the tracks' chains: mute, solo, record arm
    playChanged = Signal()
    zoomChanged = Signal()

    def __init__(self, ui, backend=None, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.backend = backend if backend is not None else ZynseqBackend(ui)
        self._songs = []           # [(title, ref)]
        self._ref = None           # the sequence shown
        self._shown_ref = None     # ... when songSwitched was sent last
        self._song = None          # its song_from_state dict
        self._clock = 0
        self._state = SEQ_STOPPED
        self._tempo = 120.0
        self._still = 0
        self._zoom = 1.0
        self._shown = False
        self._chains = {}          # channel -> the chain_states() of the tracks' chains
        self._chain_poll = 0
        # The tempo and time signature before a song played (restored when it stops or ends)
        self._saved_timebase = None
        self.last_import = None    # where the file picker starts
        self._timer = QTimer(self, interval=50)
        self._timer.timeout.connect(self._poll)
        # zynseq's model changed (a snapshot loaded, an import, the launcher edited): read it again
        bridge = getattr(ui, "bridge", None)
        if bridge is not None:
            bridge.seqStateChanged.connect(self._seq_state_changed)

    def _seq_state_changed(self):
        if self._shown:
            self.refresh()

    # -- screen (ZynUI) ----------------------------------------------------------------------------

    def build(self):
        self._shown = True
        self.refresh()
        self._timer.start()

    def hide(self):
        self._shown = False
        # still polled while a song plays: its end restores the tempo and time signature
        if self._saved_timebase is None:
            self._timer.stop()

    def back(self):
        return False

    def refresh(self):
        """Read the songs and the shown one again (after an import, a snapshot load)"""
        try:
            state = self.backend.state()
        except Exception as e:
            logging.error(f"arranger: no zynseq state: {e}")
            return
        songs = songs_in_state(state)
        refs = [tuple(r) for _, r in songs]
        if self._ref not in refs:
            self._ref = refs[0] if refs else None
        song = song_from_state(state, self._ref, self.backend.chain_names(), self.backend.colours(),
                               self.backend.song_info(self._ref)) if self._ref else None
        switched = self._ref != self._shown_ref
        self._shown_ref = self._ref
        if songs != self._songs:
            self._songs = songs
            self.songsChanged.emit()
        # only a change redraws (zynseq's state signal comes for any change of its model)
        if song != self._song or switched:
            self._song = song
            self.songChanged.emit()
        if switched:
            self.songSwitched.emit()
        self._poll(force=True)

    def _poll(self, force=False):
        if self._ref is None:
            return
        try:
            clock, state = self.backend.position(self._ref)
            tempo = self.backend.tempo()
        except Exception as e:
            logging.debug(f"arranger: {e}")
            return
        moved = clock != self._clock
        self._still = 0 if moved else self._still + 1
        if self._saved_timebase is not None and state == SEQ_STOPPED and self._state != SEQ_STOPPED:
            # Ended (or stopped elsewhere): the tempo and time signature from before the song
            self._restore_timebase()
            tempo = self.backend.tempo()
        if not self._shown and self._saved_timebase is None:
            self._timer.stop()
        self._chain_poll = (self._chain_poll + 1) % 5
        if force or self._chain_poll == 0:
            self._update_chains()
        if force or moved or state != self._state or tempo != self._tempo:
            self._clock, self._state, self._tempo = clock, state, tempo
            self.playChanged.emit()

    # -- transport ---------------------------------------------------------------------------------

    def cuia_toggle_play(self, params=None):
        self.togglePlay()
        return True

    def cuia_stop(self, params=None):
        self.stop()
        return True

    def cuia_start(self, params=None):
        if not self.playing:
            self.togglePlay()
        return True

    @Slot()
    def togglePlay(self):
        if self._ref is None:
            return
        if self.playing:
            self.stop()
        else:
            if self._saved_timebase is None and self.tempos:
                # The song's timebase changes the transport's tempo / time signature: back after it
                self._saved_timebase = self.backend.timebase()
            self.backend.play(self._ref)
            self._timer.start()
            self._poll(force=True)

    @Slot()
    def stop(self):
        """Stop and back to the start (a pause is later work); the tempo and time signature from
        before the song"""
        if self._ref is None:
            return
        self.backend.stop(self._ref)
        self._locate_beat(0)
        self._restore_timebase()
        self._poll(force=True)

    def _restore_timebase(self):
        if self._saved_timebase is not None:
            tempo, bpb = self._saved_timebase
            self._saved_timebase = None
            self.backend.set_timebase(tempo, bpb)

    @Slot(float)
    def locate(self, beat):
        """The play position to the bar at beat (a tap on the ruler)"""
        if self._ref is None:
            return
        self._locate_beat(bar_at(self.bars, max(0.0, beat))["beat"])
        self._poll(force=True)

    def _locate_beat(self, beat):
        self.backend.locate(self._ref, int(round(beat * PPQN)))

    def navigate(self, what):
        """Arrows: the previous / next bar"""
        bars = self.bars
        if not bars:
            return
        cur = bar_at(bars, self._clock / PPQN)
        i = bars.index(cur)
        if what == "left":
            self._locate_beat(bars[max(0, i - (0 if self._clock / PPQN > cur["beat"] + 1e-6 else 1))]["beat"])
        elif what == "right":
            self._locate_beat(bars[min(len(bars) - 1, i + 1)]["beat"])
        self._poll(force=True)

    # -- songs -------------------------------------------------------------------------------------

    @Slot(int)
    def selectSong(self, index):
        if 0 <= index < len(self._songs):
            self._ref = tuple(self._songs[index][1])
            self.refresh()

    def show_sequence(self, ref):
        """Show the sequence ref (scene, phrase, sequence) in the arranger (the launcher's pad
        sheet)"""
        self._ref = tuple(ref)
        self.ui.show_screen("arranger")
        self.refresh()

    def pick_song(self):
        """The songs as an options list (a sheet in the daw layout)"""
        def chosen(i):
            self.selectSong(i)
        opts = [(title, lambda i=i: chosen(i), None, None) for i, (title, _) in enumerate(self._songs)]
        if not opts:
            opts = [("No sequences with notes: IMPORT a MIDI file", None, None, None)]
        self.ui.show_options("Arranger: show", opts, self.songIndex if self.songIndex >= 0 else 0)

    def import_song(self):
        from zynqt.screens.file_picker import FilePicker
        FilePicker(self.ui).pick("Import MIDI file as a song", ["mid"], self._import_file, self.last_import)

    def _import_file(self, path):
        self.last_import = path
        try:
            ref, info = self.backend.import_file(path)
        except Exception as e:
            logging.error(f"arranger: import of {path} failed: {e}")
            self.ui.show_info(f"Can't import this file: {e}")
            return
        self._ref = tuple(ref)
        self.ui.show_screen("arranger")
        self.refresh()
        if info:
            self.ui.show_info("Imported. " + "; ".join(info[:3]))

    # -- zoom --------------------------------------------------------------------------------------

    @Property(float, notify=zoomChanged)
    def zoom(self):
        """Horizontal zoom (1: the view's default beat width)"""
        return self._zoom

    @Slot(float)
    def setZoom(self, zoom):
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, float(zoom)))
        if zoom != self._zoom:
            self._zoom = zoom
            self.zoomChanged.emit()

    @Slot(float)
    def zoomBy(self, factor):
        self.setZoom(self._zoom * factor)

    # -- the daw bar (docs/qt-daw-actions.md) ------------------------------------------------------

    def bar_actions(self):
        return [
            {"id": "import", "label": "IMPORT", "title": "Import a MIDI file as a song", "tap": self.import_song},
            {"id": "song", "label": "SONG", "title": "Show another song or sequence", "tap": self.pick_song,
             "active": len(self._songs) > 0},
            {"id": "notes", "label": "NOTES", "title": "The song as falling notes",
             "tap": lambda: self.ui.show_screen("note_view"), "active": self._ref is not None},
            {"id": "zoom_out", "glyph": "", "title": "Zoom out", "tap": lambda: self.zoomBy(1 / 1.5)},
            {"id": "zoom_in", "glyph": "", "title": "Zoom in", "tap": lambda: self.zoomBy(1.5)},
        ]

    def update_wsleds(self, leds):
        """The keypad LEDs (as the pattern editor's): STOP, PLAY by the sequence's play state"""
        wsl = self.ui.keypad_leds
        wsl.set_led(leds[2], wsl.wscolor_active2)
        if self._state == SEQ_PLAYING:
            wsl.set_led(leds[3], wsl.wscolor_green)
        elif self._state == SEQ_STARTING:
            wsl.set_led(leds[3], wsl.wscolor_yellow)
        elif self._state == SEQ_STOPPING:
            wsl.set_led(leds[3], wsl.wscolor_red)
        else:
            wsl.set_led(leds[3], wsl.wscolor_active2)

    # -- the tracks' chains: mute, solo, record arm (the mixer's) -----------------------------------

    def _update_chains(self):
        channels = sorted({t["channel"] for t in self.tracks})
        try:
            chains = self.backend.chain_states(channels) if channels else {}
        except Exception as e:
            logging.debug(f"arranger: {e}")
            return
        if chains != self._chains:
            self._chains = chains
            self.chainsChanged.emit()

    @Property("QVariantList", notify=chainsChanged)
    def trackChains(self):
        """Per track: {chainId (-1: no chain on its channel), mute, solo, record (null: no record arm),
        shared (another track plays on the same chain)}"""
        tracks = self.tracks
        counts = {}
        for t in tracks:
            counts[t["channel"]] = counts.get(t["channel"], 0) + 1
        out = []
        for t in tracks:
            c = self._chains.get(t["channel"])
            if c is None:
                out.append({"chainId": -1, "mute": False, "solo": False, "record": None, "shared": False})
            else:
                out.append(dict(c, shared=counts[t["channel"]] > 1))
        return out

    @Slot(int, str)
    def toggleTrack(self, track, what):
        """The mute, solo or record arm of the chain the track plays on (what: mute / solo /
        record)"""
        chains = self.trackChains
        if 0 <= track < len(chains) and chains[track]["chainId"] >= 0:
            self.backend.toggle_chain(chains[track]["chainId"], what)
            self._update_chains()

    # Hooks for editing (later): a block tapped / held
    @Slot(int, int)
    def tapBlock(self, track, block):
        pass

    @Slot(int, int)
    def holdBlock(self, track, block):
        pass

    # -- for QML -----------------------------------------------------------------------------------

    @Property("QVariantList", notify=songsChanged)
    def songs(self):
        return [{"title": t, "ref": list(r)} for t, r in self._songs]

    @Property(int, notify=songChanged)
    def songIndex(self):
        refs = [tuple(r) for _, r in self._songs]
        return refs.index(self._ref) if self._ref in refs else -1

    @Property(bool, notify=songChanged)
    def hasSong(self):
        return self._song is not None

    @Property(str, notify=songChanged)
    def title(self):
        if not self._song:
            return "Arranger"
        t = next((t for t, r in self._songs if tuple(r) == self._ref), "")
        return t or self._song["title"] or "Arranger"

    @Property(float, notify=songChanged)
    def lengthBeats(self):
        return self._song["lengthBeats"] if self._song else 0.0

    @Property("QVariantList", notify=songChanged)
    def bars(self):
        return self._song["bars"] if self._song else []

    @Property("QVariantList", notify=songChanged)
    def tempos(self):
        return self._song["tempos"] if self._song else []

    @Property("QVariantList", notify=songChanged)
    def tracks(self):
        return self._song["tracks"] if self._song else []

    @Property(float, notify=playChanged)
    def position(self):
        """The play position in beats (as of the last poll)"""
        return self._clock / PPQN

    @Property(bool, notify=playChanged)
    def playing(self):
        return self._state in (SEQ_PLAYING, SEQ_STOPPING, SEQ_STARTING)

    @Property(float, notify=playChanged)
    def beatRate(self):
        """Beats per second while the position moves (for the playhead between polls), else 0"""
        if self._state in (SEQ_PLAYING, SEQ_STOPPING) and self._still < 3:
            return self._tempo / 60.0
        return 0.0

    @Property(float, notify=playChanged)
    def tempo(self):
        return self._tempo

    @Property(str, notify=playChanged)
    def positionText(self):
        """bar.beat at the play position, and the tempo"""
        bars = self.bars
        if not bars:
            return ""
        beat = self._clock / PPQN
        b = bar_at(bars, beat)
        return f"{b['bar']}.{int(beat - b['beat']) + 1}  {self._tempo:.0f} BPM"
