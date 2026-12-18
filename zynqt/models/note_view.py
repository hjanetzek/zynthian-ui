"""The note view (docs/qt-note-view.md): a zynseq sequence's notes falling onto a piano keyboard,
following zynseq's play position. The arranger's song (zyn.arrangerModel) is the one shown.

Time runs in seconds, not beats: the notes fall at a constant speed (pixels per second) whatever the
tempo, so a note takes the same time from entering the view to the hit line at any tempo, and a
slower passage is spread out as it is slower to play. The beats come from zynseq (sequence clock)
and are turned into seconds with the sequence's tempo map.

Only the notes in a window around the play position are in the QML model (NoteWindow), changed by
rows as the window moves (notes enter at the top, leave at the bottom), a few at each poll; the
scrolling itself is one y offset per frame in QML (PlayClock: the polled position extrapolated).

Only PySide6 and the standard library at import (the playground)."""

import bisect
import logging

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, QTimer, Property, Signal, Slot

from zynqt.models.arranger import PPQN, CMD_NOTE_ON, SEQ_PLAYING, SEQ_STOPPING, song_from_state

LOOKAHEAD_MIN, LOOKAHEAD_MAX = 1.0, 12.0
MIN_KEYS = 25          # two octaves (C to C) at least


class TempoMap:
    """Beats <-> seconds of a sequence: tempos [{"beat", "bpm"}] (arranger.bar_grid), before the
    first one `default` BPM"""

    def __init__(self, tempos, default=120.0):
        pts = sorted(((t["beat"], t["bpm"]) for t in tempos or [] if t.get("bpm")), key=lambda t: t[0])
        if not pts or pts[0][0] > 0:
            pts.insert(0, (0.0, pts[0][1] if pts else default))
        self.beats = [b for b, _ in pts]
        self.bpms = [t for _, t in pts]
        self.secs = [0.0]
        for i in range(1, len(pts)):
            self.secs.append(self.secs[-1] + (self.beats[i] - self.beats[i - 1]) * 60.0 / self.bpms[i - 1])

    def seconds(self, beat):
        i = max(0, bisect.bisect_right(self.beats, beat) - 1)
        return self.secs[i] + (beat - self.beats[i]) * 60.0 / self.bpms[i]

    def beat(self, seconds):
        i = max(0, bisect.bisect_right(self.secs, seconds) - 1)
        return self.beats[i] + (seconds - self.secs[i]) * self.bpms[i] / 60.0

    def bpm_at(self, beat):
        return self.bpms[max(0, bisect.bisect_right(self.beats, beat) - 1)]


def song_notes(state, ref):
    """All notes of the sequence ref: [(start beat, length beats, pitch, velocity, track index)] by
    start"""
    scene, phrase, seq = ref
    try:
        jseq = state["scenes"][scene]["phrases"][phrase]["sequences"][seq]
    except (KeyError, IndexError, TypeError):
        return []
    patterns = state.get("patns", {})
    notes = []
    for t, jtrack in enumerate((jseq or {}).get("tracks", [])):
        for pos, pid in ((int(p), v) for p, v in (jtrack.get("patns") or {}).items()):
            jpat = patterns.get(str(pid), {})
            beats = jpat.get("beats", 4)
            spb = max(1, jpat.get("steps", beats * 4) // max(1, beats))
            base = pos / PPQN
            for ev in jpat.get("events", []):
                if len(ev) > 6 and ev[3] == CMD_NOTE_ON:
                    notes.append((base + (ev[0] + ev[1]) / spb, ev[2] / spb, ev[4], ev[6], t))
    notes.sort()
    return notes


def key_range(pitches, min_keys=MIN_KEYS):
    """(lowest, highest) key shown: the notes' range widened to whole octaves (C to C), at least
    min_keys keys, centred around the notes"""
    if not pitches:
        return 48, 72
    lo, hi = min(pitches), max(pitches)
    lo = lo - lo % 12
    hi = hi + (12 - hi % 12) % 12
    while hi - lo + 1 < min_keys:
        if (lo + hi) / 2 > (min(pitches) + max(pitches)) / 2 and lo >= 12:
            lo -= 12
        elif hi <= 115:
            hi += 12
        else:
            lo -= 12
    return max(0, lo), min(127, hi)


class NoteWindow(QAbstractListModel):
    """The notes around the play position for QML: start and length in seconds, pitch, velocity,
    track. Moved by rows: notes appended when they come within the look-ahead, removed from the front
    when they ended more than `behind` seconds ago; a jump back (a locate, a restart) resets it"""

    START, LENGTH, PITCH, VELOCITY, TRACK, MARK = range(Qt.UserRole + 1, Qt.UserRole + 7)
    _ROLES = {START: QByteArray(b"start"), LENGTH: QByteArray(b"length"), PITCH: QByteArray(b"pitch"),
              VELOCITY: QByteArray(b"velocity"), TRACK: QByteArray(b"track"), MARK: QByteArray(b"mark")}

    countChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._notes = []      # [(start s, length s, pitch, velocity, track)] by start
        self._lo = 0
        self._hi = 0
        self._now = None
        self._marks = {}      # note index -> a client's mark (a string: e.g. a practice result)
        self.changes = 0      # rows inserted / removed (for the tests and the measurements)

    def set_notes(self, notes):
        self.beginResetModel()
        self._notes = notes
        self._marks = {}
        self._lo = self._hi = 0
        self._now = None
        self.endResetModel()
        self.countChanged.emit()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._hi - self._lo

    def roleNames(self):
        return self._ROLES

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        i = self._lo + index.row()
        n = self._notes[i]
        if role == self.MARK:
            return self._marks.get(i, "")
        return {self.START: n[0], self.LENGTH: n[1], self.PITCH: n[2], self.VELOCITY: n[3],
                self.TRACK: n[4]}.get(role)

    def all_notes(self):
        """All notes of the song: [(start s, length s, pitch, velocity, track)] by start (indexes as
        for set_mark)"""
        return self._notes

    def set_mark(self, i, mark):
        """A mark on note i (its index in all_notes): the view draws it by the screen's noteStyle;
        "" clears it"""
        if mark:
            self._marks[i] = mark
        else:
            self._marks.pop(i, None)
        if self._lo <= i < self._hi:
            idx = self.index(i - self._lo)
            self.dataChanged.emit(idx, idx, [self.MARK])

    def clear_marks(self):
        self._marks = {}
        if self._hi > self._lo:
            self.dataChanged.emit(self.index(0), self.index(self._hi - self._lo - 1), [self.MARK])

    @Property(int, notify=countChanged)
    def count(self):
        return self._hi - self._lo

    def rows(self):
        return self._notes[self._lo:self._hi]

    def update(self, now, ahead, behind=1.0):
        """Move the window to [now - behind, now + ahead]"""
        notes = self._notes
        before = (self._lo, self._hi)
        if self._now is not None and now < self._now - 0.25:
            # back in time: start again
            self.beginResetModel()
            self._lo = self._hi = 0
            self.endResetModel()
        self._now = now
        if self._hi == self._lo:
            # empty: start at the first note that is still sounding or to come
            first = bisect.bisect_left(notes, (now - behind - 60.0,))
            while first < len(notes) and notes[first][0] + notes[first][1] < now - behind:
                first += 1
            if self._lo != first:
                self._lo = self._hi = first
        # notes coming within the look-ahead
        hi = self._hi
        while hi < len(notes) and notes[hi][0] <= now + ahead:
            hi += 1
        if hi > self._hi:
            n = self._hi - self._lo
            self.beginInsertRows(QModelIndex(), n, n + hi - self._hi - 1)
            self.changes += hi - self._hi
            self._hi = hi
            self.endInsertRows()
        # notes that ended: from the front (a long note there keeps shorter ones after it)
        lo = self._lo
        while lo < self._hi and notes[lo][0] + notes[lo][1] < now - behind:
            lo += 1
        if lo > self._lo:
            self.beginRemoveRows(QModelIndex(), 0, lo - self._lo - 1)
            self.changes += lo - self._lo
            self._lo = lo
            self.endRemoveRows()
        if (self._lo, self._hi) != before:
            self.countChanged.emit()

    def sounding(self, now):
        """{pitch: track} of the notes sounding at now"""
        out = {}
        for start, length, pitch, _, track in self.rows():
            if start <= now < start + length:
                out[pitch] = track
        return out


class NoteView(QObject):
    """The note view screen (ZynUI: build / hide / bar_actions / CUIAs) and its QML model. The
    song is the arranger's (its sequence, backend, transport)"""
    name = "note_view"

    songChanged = Signal()
    playChanged = Signal()
    keysChanged = Signal()
    lookAheadChanged = Signal()

    def __init__(self, ui, arranger, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.arranger = arranger
        self._window = NoteWindow(self)
        self._map = TempoMap([])
        self._ref = None
        self._title = ""
        self._tracks = []          # [{channel, name, color, group}]
        self._low, self._high = 48, 72
        self._length = 0.0         # seconds
        self._seconds = 0.0
        self._rate = 0.0
        self._playing = False
        self._still = 0
        self._sounding = {}
        self._look_ahead = 4.0
        self._shown = False
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self._poll)
        arranger.songSwitched.connect(self._song_switched)

    # -- screen (ZynUI) ----------------------------------------------------------------------------

    def build(self):
        self._shown = True
        self.load()
        self._timer.start()

    def hide(self):
        self._shown = False
        self._timer.stop()

    def back(self):
        return False

    def _song_switched(self):
        if self._shown:
            self.load()

    def load(self):
        """The arranger's song: its notes in seconds, the key range, the tracks"""
        ar = self.arranger
        if ar._ref is None:
            ar.refresh()
        ref = ar._ref
        notes, tracks, title, tempos, length = [], [], "", [], 0.0
        if ref is not None:
            try:
                state = ar.backend.state()
                song = song_from_state(state, ref, ar.backend.chain_names(), ar.backend.colours(),
                                       ar.backend.song_info(ref))
                if song:
                    tempos, title, length = song["tempos"], song["title"], song["lengthBeats"]
                    tracks = [{k: t[k] for k in ("channel", "name", "color", "group")} for t in song["tracks"]]
                    notes = song_notes(state, ref)
            except Exception as e:
                logging.error(f"note view: can't read the song: {e}")
        self._ref = ref
        self._map = TempoMap(tempos)
        m = self._map
        self._window.set_notes([(m.seconds(b), m.seconds(b + d) - m.seconds(b), p, v, t)
                                for b, d, p, v, t in notes])
        self._low, self._high = key_range([n[2] for n in notes])
        self._tracks = tracks
        self._title = ar.title if ref is not None else ""
        self._length = m.seconds(length)
        self._sounding = {}
        self.songChanged.emit()
        self.keysChanged.emit()
        self._poll(force=True)

    def _poll(self, force=False):
        if self._ref is None:
            return
        try:
            clock, state = self.arranger.backend.position(self._ref)
        except Exception as e:
            logging.debug(f"note view: {e}")
            return
        seconds = self._map.seconds(clock / PPQN)
        moved = seconds != self._seconds
        self._still = 0 if moved else self._still + 1
        playing = state in (SEQ_PLAYING, SEQ_STOPPING)
        held = self.arranger.backend.hold(self._ref) == clock
        # song seconds per second: the tempo factor
        rate = self.arranger.backend.tempo_factor() if playing and not held and self._still < 3 else 0.0
        self._window.update(seconds, self._look_ahead * 1.2 + 0.5)
        sounding = self._window.sounding(seconds) if playing else {}
        if sounding != self._sounding:
            self._sounding = sounding
            self.keysChanged.emit()
        if force or moved or rate != self._rate or playing != self._playing:
            self._seconds, self._rate, self._playing = seconds, rate, playing
            self.playChanged.emit()

    # -- transport: the arranger's ---------------------------------------------------------------

    def cuia_toggle_play(self, params=None):
        return self.arranger.cuia_toggle_play(params)

    def cuia_stop(self, params=None):
        return self.arranger.cuia_stop(params)

    def cuia_start(self, params=None):
        return self.arranger.cuia_start(params)

    def navigate(self, what):
        self.arranger.navigate(what)

    def show_sequence(self, ref):
        """The sequence ref as falling notes (the launcher's pad sheet)"""
        self.arranger._ref = tuple(ref)
        self.arranger.refresh()
        self.ui.show_screen("note_view")

    # -- look-ahead (zoom) -----------------------------------------------------------------------

    @Property(float, notify=lookAheadChanged)
    def lookAhead(self):
        """Seconds from the top of the lane to the hit line"""
        return self._look_ahead

    @Slot(float)
    def setLookAhead(self, seconds):
        seconds = max(LOOKAHEAD_MIN, min(LOOKAHEAD_MAX, float(seconds)))
        if seconds != self._look_ahead:
            self._look_ahead = seconds
            self.lookAheadChanged.emit()
            self._window.update(self._seconds, seconds * 1.2 + 0.5)

    @Slot(float)
    def zoomBy(self, factor):
        """factor > 1: zoom in (less time visible, the notes fall faster and longer)"""
        self.setLookAhead(self._look_ahead / factor)

    # -- the daw bar -----------------------------------------------------------------------------

    # Actions of views built on this one (the trainer's PRACTICE), after the note view's own
    extra_actions = ()

    def bar_actions(self):
        return list(self._own_actions()) + [a() if callable(a) else a for a in self.extra_actions]

    def _own_actions(self):
        return [
            {"id": "arranger", "label": "ARRANGE", "title": "The arranger", "tap": lambda: self.ui.show_screen("arranger")},
            {"id": "song", "label": "SONG", "title": "Show another song", "tap": self._pick_song},
            {"id": "zoom_out", "glyph": "", "title": "More time visible", "tap": lambda: self.zoomBy(1 / 1.4)},
            {"id": "zoom_in", "glyph": "", "title": "Less time visible", "tap": lambda: self.zoomBy(1.4)},
        ]

    def _pick_song(self):
        ar = self.arranger

        def chosen(i):
            ar.selectSong(i)
            self.load()
        opts = [(title, lambda i=i: chosen(i), None, None) for i, (title, _) in enumerate(ar._songs)]
        self.ui.show_options("Notes: show", opts or [("No songs", None, None, None)],
                             max(0, ar.songIndex))

    def update_wsleds(self, leds):
        self.arranger.update_wsleds(leds)

    # The on-screen keyboard's keys: notes into zynthian's MIDI path, as a USB keyboard's to the active
    # chain (play_channel None) or to play_channel; listeners (key_listeners: callable(note, velocity),
    # velocity 0 for a release) get them too
    play_channel = None
    key_listeners = ()

    def _channel(self):
        if self.play_channel is not None:
            return self.play_channel
        try:
            chain = self.ui.state_manager.chain_manager.get_active_chain()
            chan = chain.midi_chan if chain else None
        except AttributeError:
            chan = None
        return chan if isinstance(chan, int) and 0 <= chan < 16 else None

    @Slot(int, int)
    def keyPressed(self, note, velocity):
        chan = self._channel()
        if chan is not None:
            self.arranger.backend.send_note(chan, note, velocity)
        for cb in self.key_listeners:
            cb(note, velocity)

    @Slot(int)
    def keyReleased(self, note):
        chan = self._channel()
        if chan is not None:
            self.arranger.backend.send_note(chan, note, 0)
        for cb in self.key_listeners:
            cb(note, 0)

    # -- for QML ---------------------------------------------------------------------------------

    @Property(QObject, constant=True)
    def notes(self):
        return self._window

    @Property(bool, notify=songChanged)
    def hasSong(self):
        return self._ref is not None and self._window._notes != []

    @Property(str, notify=songChanged)
    def title(self):
        return self._title

    @Property("QVariantList", notify=songChanged)
    def tracks(self):
        return self._tracks

    @Property(int, notify=keysChanged)
    def lowKey(self):
        return self._low

    @Property(int, notify=keysChanged)
    def highKey(self):
        return self._high

    @Property("QVariantList", notify=keysChanged)
    def sounding(self):
        """Per key (0..127): the track (+1) of the note sounding there, 0 for none"""
        out = [0] * 128
        for pitch, track in self._sounding.items():
            out[pitch] = track + 1
        return out

    @Property(float, notify=playChanged)
    def position(self):
        """The play position in seconds (as of the last poll)"""
        return self._seconds

    @Property(float, notify=playChanged)
    def rate(self):
        """1 (second per second) while the position moves, else 0"""
        return self._rate

    @Property(bool, notify=playChanged)
    def playing(self):
        return self._playing

    @Property(float, notify=songChanged)
    def length(self):
        return self._length

    @Property(str, notify=playChanged)
    def positionText(self):
        s = int(self._seconds)
        beat = self._map.beat(self._seconds)
        return f"{s // 60}:{s % 60:02d}  {self._map.bpm_at(beat):.0f} BPM"
