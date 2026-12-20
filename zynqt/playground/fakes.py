"""Fake models for the Qt UI's QML without zynthian (no chain manager, JACK, zynseq): the mixer
strips (mixerStrips, mainStrip), their meters (mixerMeters, mainMeters), the launcher
(zyn.launcherModel) and the bits of `zyn` the mixer and launcher screens read. Used by the theme
playground (zynqt/playground, desktop/theme_playground.sh) and the offscreen QML tests
(tests/unit/test_qt_mixer_scroll.py); keep them working for both.

Only PySide6: importable on a desktop without zynthian's runtime."""

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, Property, Signal, Slot

ROLES = ["chainId", "name", "midiChan", "level", "balance", "mute", "solo", "record", "isMixbus",
         "meterIndex", "active", "toggle", "toggleLabel", "description", "legend", "hasMixer",
         "activeMidi", "descriptionShort", "hasMute", "hasToggle", "isModulation"]

# Tk's launcher pad colours (zynthian_launcher_data's PAD_COLOUR_* look-alikes), by chain
PAD_COLOURS = ["#cfa85f", "#6f6f6f", "#ff00ff", "#0000ff", "#bfbf00", "#ff5500", "#8855ff", "#22aa88",
               "#cc3355", "#3399cc"]


def default_has_mixer(cid):
    return cid % 3 != 2


class Strips(QAbstractListModel):
    """Mixer strips with chain ids `ids`; has_mixer(cid): an audio chain (False: MIDI only, no
    fader / mute / toggle)"""
    countChanged = Signal()
    activeRowChanged = Signal()

    def __init__(self, ids, main=False, has_mixer=default_has_mixer):
        super().__init__()
        self.ids = list(ids)
        self.main = main
        self.active = -1
        self.has_mixer = has_mixer

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def roleNames(self):
        return {Qt.UserRole + i: r.encode() for i, r in enumerate(ROLES)}

    def data(self, index, role=Qt.DisplayRole):
        cid = self.ids[index.row()]
        r = ROLES[role - Qt.UserRole]
        audio = cid == 0 or self.has_mixer(cid)
        return {"chainId": cid, "name": f"c{cid}", "midiChan": cid, "level": 0.5, "balance": 0.0,
                "mute": False, "solo": False, "record": False, "isMixbus": False, "meterIndex": index.row(),
                "active": index.row() == self.active, "toggle": False, "toggleLabel": "R",
                "description": "Main" if cid == 0 else f"Chain {cid}",
                "legend": "Main" if cid == 0 else ("♫ " if audio else "") + str(cid),
                "hasMixer": audio, "activeMidi": False, "descriptionShort": "",
                # MIDI-only chains mute (their MIDI input) and solo when that's the toggle
                "hasMute": True, "hasToggle": audio, "isModulation": False}[r]

    @Property(int, notify=countChanged)
    def count(self):
        return len(self.ids)

    @Property(int, notify=activeRowChanged)
    def activeRow(self):
        return self.active

    def insert(self, row, cid):
        self.beginInsertRows(QModelIndex(), row, row)
        self.ids.insert(row, cid)
        self.endInsertRows()
        self.countChanged.emit()

    def set_ids(self, ids):
        """Another set of chains (a snapshot load)"""
        self.beginResetModel()
        self.ids = list(ids)
        self.active = min(self.active, len(self.ids) - 1)
        self.endResetModel()
        self.countChanged.emit()
        self.activeRowChanged.emit()

    def refresh(self):
        if self.ids:
            self.dataChanged.emit(self.index(0), self.index(len(self.ids) - 1))

    def set_active(self, row):
        self.active = row
        self.refresh()
        self.activeRowChanged.emit()

    @Slot(int, float)
    def setLevel(self, row, v): pass

    @Slot(int, float)
    def setBalance(self, row, v): pass

    @Slot(int)
    def toggleMute(self, row): pass

    @Slot(int)
    def toggleControl(self, row): pass


class Meters(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._active = False

    @Property("QVariantList", notify=changed)
    def levels(self): return [0.0] * 400

    @Property("QVariantList", notify=changed)
    def progress(self): return [0.0] * 100

    @Property("QVariantList", notify=changed)
    def midiActivity(self): return [False] * 100

    def _get(self): return self._active

    def _set(self, v): self._active = v

    active = Property(bool, _get, _set, notify=changed)


class Launcher(QObject):
    """phrases rows of pads per chain; title_length: the clip names' length (characters)"""
    padsChanged = Signal()
    phraseChanged = Signal()
    padChanged = Signal(int, int)
    movingPhraseChanged = Signal()

    def __init__(self, phrases=16, visible_pads=6, title_length=0):
        super().__init__()
        self._phrase = 0
        self._phrases = phrases
        self._visible = visible_pads
        self.title_length = title_length

    @Property(int, notify=padsChanged)
    def phrases(self): return self._phrases

    @Property(int, notify=padsChanged)
    def visiblePads(self): return self._visible

    @Property(int, notify=phraseChanged)
    def phrase(self): return self._phrase

    @Property(bool, notify=movingPhraseChanged)
    def movingPhrase(self): return False

    def configure(self, phrases=None, visible_pads=None, title_length=None):
        if phrases is not None:
            self._phrases = phrases
        if visible_pads is not None:
            self._visible = visible_pads
        if title_length is not None:
            self.title_length = title_length
        self._phrase = min(self._phrase, self._phrases - 1)
        self.padsChanged.emit()

    def set_phrase(self, phrase):
        self._phrase = phrase
        self.phraseChanged.emit()

    @Slot(int, int, result="QVariantMap")
    def padInfo(self, chain, phrase):
        if not self.title_length:
            title = f"P{phrase}"
        else:
            title = (f"T{chain} " + "Clip name long" * 4)[:self.title_length] if chain else f"{phrase:02d} Phrase"
        if chain == 0:
            return {"title": title, "color": "#6f6f6f", "text_color": "#ffffff", "hasSequence": True,
                    "mode_text": "4↻", "mode_color": "#ffffff", "timesig_text": "4/4", "state_text": "",
                    "tempo_text": "", "loops": [{"top": "#50ff50", "bottom": "#50ff50", "part": "", "text": "1"}]}
        return {"title": title, "color": PAD_COLOURS[chain % len(PAD_COLOURS)], "text_color": "#ffffff",
                "hasSequence": True, "group": (chain - 1) % 6, "mode_text": "\u21bb",
                "timesig_text": "1 + 3\u2669" if phrase % 3 == 2 else "1", "state_text": "\u23f9", "loops": []}

    @Slot(int, int)
    def tapPad(self, c, p): pass

    @Slot(int, int)
    def longPressPad(self, c, p): pass


class Zyn(QObject):
    """The bits of the UI object (`zyn`) the mixer and launcher read; visible: Admin > Visible
    Chains (0: by the screen's width), screen: "launcher" or "mixer\""""
    changed = Signal()

    def __init__(self, launcher, visible=4, screen="launcher"):
        super().__init__()
        self._launcher = launcher
        self.visible = visible
        self.screen = screen

    @Property(str, notify=changed)
    def currentScreen(self): return self.screen

    @Property(str, notify=changed)
    def baseScreen(self): return self.screen

    @Property(QObject, constant=True)
    def launcherModel(self): return self._launcher

    @Property(int, notify=changed)
    def visibleChains(self): return self.visible

    @Property(bool, notify=changed)
    def movingChain(self): return False

    # chain control (the playground's FakeChainControl.qml is its model)
    @Property(bool, notify=changed)
    def movingProcessor(self): return False

    @Slot(int)
    def moveProcessor(self, d): pass

    @Slot()
    def endMoveProcessor(self): pass

    @Property("QVariantMap", constant=True)
    def keypadLeds(self): return {"colors": [], "lit": []}

    @Property(bool, constant=True)
    def started(self): return True

    @Property(float, constant=True)
    def uiScale(self): return 0.0

    @Slot(int)
    def selectChain(self, c): pass

    @Slot(int)
    def openChain(self, c): pass

    @Slot(int)
    def openChainManagerOptions(self, c): pass

    @Slot(int)
    def moveChain(self, d): pass

    @Slot()
    def endMoveChain(self): pass

    @Slot(str, "QVariantList")
    def cuia(self, name, args): pass

    # the top bar (TopBar.qml, TopBarState.qml): a status, and the chain control and bar actions
    # the playground's QML sets (FakeChainControl.qml, its fake barActions: the view button)
    @Property("QVariantMap", constant=True)
    def status(self):
        return {"beat": 1, "bpb": 4, "tempo": 120.0, "cpuLoad": 23, "xrunLevel": 0, "midi": False,
                "midiClock": False, "snapshotTitle": ""}

    @Property(bool, constant=True)
    def topBarShown(self): return True

    @Property(QObject, constant=True)
    def patternEditor(self): return None

    _arranger = None
    _note_view = None

    def _get_nv(self): return self._note_view

    def _set_nv(self, v):
        self._note_view = v
        self.changed.emit()

    noteViewModel = Property(QObject, _get_nv, _set_nv, notify=changed)

    def _get_ar(self): return self._arranger

    def _set_ar(self, v):
        self._arranger = v
        self.changed.emit()

    arrangerModel = Property(QObject, _get_ar, _set_ar, notify=changed)

    _chain_control = None
    _bar_actions = None

    def _get_cc(self): return self._chain_control

    def _set_cc(self, v):
        self._chain_control = v
        self.changed.emit()

    chainControl = Property(QObject, _get_cc, _set_cc, notify=changed)

    def _get_ba(self): return self._bar_actions

    def _set_ba(self, v):
        self._bar_actions = v
        self.changed.emit()

    barActions = Property(QObject, _get_ba, _set_ba, notify=changed)

    # the top bar's "MPE input here" (zynqt/mpe_input.py), set by the QML using it
    _mpe_input = None

    def _get_mi(self): return self._mpe_input

    def _set_mi(self, v):
        self._mpe_input = v
        self.changed.emit()

    mpeInput = Property(QObject, _get_mi, _set_mi, notify=changed)


def context(engine, chains=14, midi_only=None, phrases=16, visible_pads=6, visible=4, title_length=0):
    """The fakes as the engine's context properties; returns them (strips, main, launcher, zyn)"""
    has_mixer = default_has_mixer if midi_only is None else (lambda cid: cid <= chains - midi_only)
    strips = Strips(range(1, chains + 1), has_mixer=has_mixer)
    main = Strips([0], main=True)
    launcher = Launcher(phrases, visible_pads, title_length)
    zyn = Zyn(launcher, visible)
    meters = Meters(), Meters()
    ctx = engine.rootContext()
    for name, obj in (("zyn", zyn), ("mixerStrips", strips), ("mainStrip", main),
                      ("mixerMeters", meters[0]), ("mainMeters", meters[1])):
        ctx.setContextProperty(name, obj)
    # kept with the models: the engine holds no references to context objects
    strips._keep = (main, launcher, zyn, meters)
    return strips, main, launcher, zyn


def register_qml_types():
    """Stand-ins for the QML types zynthian_qt_main.py registers from Python (module Zynthian), so
    screens that use them load (chain control's widgets)"""
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickItem

    class OledDisplay(QQuickItem):
        viewChanged = Signal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self._view = None

        def _get_view(self): return self._view

        def _set_view(self, v): self._view = v

        view = Property(QObject, _get_view, _set_view, notify=viewChanged)

    qmlRegisterType(OledDisplay, "Zynthian", 1, 0, "OledDisplay")
    register_qml_types.keep = OledDisplay


class FakeArrangerBackend:
    """The arranger's backend (zynqt/models/arranger.py) without zynseq: a zynseq-like state with a
    song (scene 1: right hand, left hand, a drum track; 3/4 -> 4/4 -> 6/8, tempo changes) and two
    launcher pads (scene 0), a play position that moves with the time while playing"""

    def __init__(self, bars=40, tracks=3):
        import time
        self._time = time.monotonic
        self.bars = bars
        self.tracks = tracks
        self._clock = 0.0
        self._playing = False
        self._t0 = 0.0
        self._tempo = 90.0
        self._state = self._make_state()
        self.log = []

    def _make_state(self):
        ppqn = 1920
        # bars: 8 of 3/4, then 4/4, the last 8 in 6/8 (3 beats)
        sigs = [(1, 3), (9, 4), (max(10, self.bars - 7), 3)]
        bpbs = []
        for bar in range(1, self.bars + 1):
            bpbs.append(next(b for s, b in reversed(sigs) if bar >= s))
        beats = sum(bpbs)
        spb = 24
        patns, jtracks = {}, []
        scale = [60, 62, 64, 65, 67, 69, 71, 72]
        for t in range(self.tracks):
            events = []
            beat = 0
            for bar, bpb in enumerate(bpbs):
                for b in range(bpb):
                    if t == 0:     # right hand: eighth notes
                        for h in range(2):
                            events.append([(beat + b) * spb + h * 12, 0.0, 11, 0x90, scale[(bar + b * 2 + h) % 8] + 12, 0, 90, 0])
                    elif t == 1:   # left hand: a bass note and a chord
                        if b == 0:
                            events.append([(beat + b) * spb, 0.0, spb, 0x90, 36 + bar % 12, 0, 100, 0])
                        else:
                            events += [[(beat + b) * spb, 0.0, spb - 2, 0x90, n, 0, 70, 0] for n in (48, 52, 55)]
                    else:          # drums
                        events.append([(beat + b) * spb, 0.0, 6, 0x90, 36 if b == 0 else 42, 0, 110, 0])
                beat += bpb
            patns[str(100 + t)] = {"beats": beats, "steps": beats * spb, "events": events}
            jtracks.append({"chan": [0, 1, 9][t % 3], "patns": {"0": 100 + t}})
        # two launcher pads: a pattern of 4 beats on channel 3, 8 on channel 4
        for i, (chan, n) in enumerate(((2, 4), (3, 8))):
            patns[str(10 + i)] = {"beats": n, "steps": n * 4,
                                  "events": [[s, 0.0, 1, 0x90, 60 + s % 12, 0, 100, 0] for s in range(0, n * 4, 2)]}
        def bar_tick(bar, tick=0):
            return {"bar": bar, "tick": tick}
        timebase = [dict(bar_tick(1), type=2, value=3), dict(bar_tick(1), type=1, value=9000),
                    dict(bar_tick(9), type=2, value=4), dict(bar_tick(9), type=1, value=12000),
                    dict(bar_tick(max(10, self.bars // 2), 2 * ppqn), type=1, value=13200),
                    dict(bar_tick(max(10, self.bars - 7)), type=2, value=3)]
        pads = [{} for _ in range(32)]
        pads[2] = {"name": "Riff", "tracks": [{"chan": 2, "patns": {"0": 10}}]}
        pads[3] = {"name": "", "tracks": [{"chan": 3, "patns": {"0": 11}}]}
        song = [{} for _ in range(32)]
        song[0] = {"name": "Two hands", "tracks": jtracks, "timebase": timebase}
        return {"bpb": 4, "patns": patns,
                "scenes": [{"phrases": [{"bpb": 4, "sequences": pads}]},
                           {"phrases": [{"bpb": 4, "sequences": song}]}]}

    # the backend interface
    def state(self):
        return self._state

    def song_info(self, ref):
        if ref == (1, 0, 0):
            return {"title": "Two hands", "file": "", "tracks": [{"name": "Right hand", "channel": 0},
                                                                  {"name": "Left hand", "channel": 1},
                                                                  {"name": "Drums", "channel": 9}]}
        return None

    # the chains on the tracks' channels: 0 and 1 MIDI-only (no record arm), 2.. audio, 9 none
    chains = None

    def chain_states(self, channels):
        if self.chains is None:
            self.chains = {ch: {"chainId": ch + 1, "mute": False, "solo": False,
                                "record": None if ch < 2 else False} for ch in range(9)}
        return {ch: dict(self.chains[ch]) for ch in channels if ch in self.chains}

    def toggle_chain(self, chain_id, what):
        self.log.append(f"toggle {chain_id} {what}")
        for c in self.chains.values():
            if c["chainId"] == chain_id and c.get(what) is not None:
                c[what] = not c[what]

    _timebase = (120.0, 4)
    _hold = 0xFFFFFFFF
    _loop = (0, 0)
    factor = 1.0

    def hold(self, ref):
        return self._hold

    def set_hold(self, ref, clock):
        self._clock = int(self._now_clock())
        self._t0 = self._time()
        self._hold = 0xFFFFFFFF if clock is None else int(clock)

    def set_loop(self, ref, start, end):
        self._loop = (int(start), int(end))

    def tempo_factor(self):
        return self.factor

    def set_tempo_factor(self, factor):
        self._clock = self._now_clock()
        self._t0 = self._time()
        self.factor = float(factor)

    _muted = None

    def track_muted(self, ref, track):
        return track in (self._muted or set())

    def mute_track(self, ref, track, mute):
        self._muted = set(self._muted or set())
        (self._muted.add if mute else self._muted.discard)(track)
        self.log.append(f"mute {track} {bool(mute)}")

    def send_note(self, chan, note, velocity):
        self.log.append(f"note {chan} {note} {velocity}")

    def timebase(self):
        return self._timebase

    def set_timebase(self, tempo, bpb):
        self.log.append(f"timebase {tempo} {bpb}")
        self._timebase = (tempo, bpb)

    def chain_names(self):
        return {0: "Piano right", 1: "Piano left", 2: "Bass", 3: "Lead", 9: "Drums"}

    def colours(self):
        return ["#0000FF", "#BBBB00", "#BB0000", "#BB00BB", "#00BBBB", "#00BB00", "#BB6600", "#6600BB",
                "#7FBBFF", "#FFFF7F", "#FF7F7F", "#FF7FFF", "#7FFFFF", "#7FFF7F", "#FFBB7F", "#BB7FFF"]

    def _tempo_map(self):
        if getattr(self, "_map", None) is None:
            from zynqt.models.arranger import bar_grid
            from zynqt.models.note_view import TempoMap
            jseq = self._state["scenes"][1]["phrases"][0]["sequences"][0]
            _, tempos = bar_grid(jseq["timebase"], 10000, 4)
            self._map = TempoMap(tempos)
        return self._map

    def _now_clock(self):
        """The position moves as zynseq's would: by the song's tempo map"""
        if self._playing:
            m = self._tempo_map()
            seconds = m.seconds(self._clock / 1920) + (self._time() - self._t0) * self.speed * self.factor
            clock = m.beat(seconds) * 1920
            a, b = self._loop
            if b > a and clock >= b:
                clock = a + (clock - a) % (b - a)
            if self._hold != 0xFFFFFFFF and self._clock <= self._hold + 0.5 and clock >= self._hold:
                clock = self._hold          # zynseq stops there
            return clock
        return self._clock

    speed = 1.0     # the fake clock's speed (the playground: slow motion)

    def position(self, ref):
        clock = self._now_clock()
        jseq = self._state["scenes"][ref[0]]["phrases"][ref[1]]["sequences"][ref[2]]
        length = max(self._state["patns"][str(p)]["beats"] for t in jseq["tracks"] for p in t["patns"].values()) * 1920
        if clock >= length:
            self._playing = False
            self._clock = clock = 0
        return int(clock), 1 if self._playing else 0

    def tempo(self):
        return self._tempo_map().bpm_at(self._now_clock() / 1920)

    def locate(self, ref, clock):
        self.log.append(f"locate {clock}")
        self._clock = clock
        self._t0 = self._time()

    def play(self, ref):
        self.log.append("play")
        self._playing = True
        self._t0 = self._time()

    def stop(self, ref):
        self.log.append("stop")
        self._clock = self._now_clock()
        self._playing = False
        self._clock = 0

    def import_file(self, path):
        raise RuntimeError("no import in the playground")


class FakeUi:
    """What the arranger model calls on the UI object, logged"""

    bridge = None

    def __init__(self):
        self.log = []

    def show_screen(self, name):
        self.log.append(f"show {name}")

    def show_options(self, title, options, selected=0):
        self.log.append(f"options {title}: " + ", ".join(o[0] for o in options))

    def show_info(self, text):
        self.log.append(f"info {text}")


def arranger(bars=40, tracks=3):
    """The arranger model on the fake backend, built (as shown)"""
    from zynqt.models.arranger import Arranger
    model = Arranger(FakeUi(), FakeArrangerBackend(bars, tracks))
    model.build()
    return model


def note_view(bars=40, tracks=3):
    """The note view model on the fake arranger (its song), built (as shown): (arranger, note view)"""
    from zynqt.models.note_view import NoteView
    ar = arranger(bars, tracks)
    nv = NoteView(ar.ui, ar)
    nv.build()
    return ar, nv
