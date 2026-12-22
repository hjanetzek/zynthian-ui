// The note view (docs/qt-note-view.md): a sequence's notes falling onto a piano keyboard. One lane
// per key above the keyboard, the notes as bars (length = duration) in their track's colour,
// reaching the hit line (the keyboard's top edge) when they are due; the keys of the notes sounding
// lit. The model is zyn.noteViewModel (zynqt/models/note_view.py; the playground's fake): the notes
// of a time window (a list model changed by rows), the position in seconds. Per frame only the
// notes' container moves (one y offset: PlayClock's extrapolated position x pixels per second).
import QtQuick

Rectangle {
    id: root
    property var nv: zyn.noteViewModel
    property bool shown: true

    readonly property real fp: Theme.fingerPx
    readonly property real keyboardHeight: Math.round(Math.max(1.6 * fp, Math.min(3.2 * fp, height * 0.22)))
    readonly property real laneHeight: height - keyboardHeight
    // pixels per second: the look-ahead (seconds) fills the lane
    readonly property real pps: laneHeight / (nv ? nv.lookAhead : 4)
    readonly property var tracks: nv ? nv.tracks : []
    // For views built on this one (the parts to place their own items)
    readonly property alias keyboard: kb
    readonly property alias scroller: scroller
    readonly property alias laneItem: lane
    readonly property real clockPos: clock.pos
    // A note's colour by its mark (NoteWindow.set_mark: a client's state of the note, "" none)
    property var noteStyle: function (mark, colour) { return colour }
    property var noteOpacity: function (mark) { return 1 }

    color: Theme.background
    clip: true

    function trackColour(i) {
        const t = tracks[i]
        if (!t)
            return Theme.keyText
        const c = Theme.launcherGroupColors
        return Theme.tame(c.length > t.group ? c[t.group] : t.color)
    }

    PlayClock {
        id: clock
        polled: root.nv ? root.nv.position : 0
        rate: root.nv ? root.nv.rate : 0
        active: root.visible && root.shown
    }

    // -- the lanes -------------------------------------------------------------------------------
    Item {
        id: lane
        objectName: "noteLane"
        width: parent.width
        height: root.laneHeight
        clip: true
        Rectangle { anchors.fill: parent; color: Theme.gridRowDark }
        // the black keys' lanes darker, a line at each C
        Repeater {
            model: kb.keys
            Rectangle {
                required property int modelData
                readonly property bool black: kb.isBlack(modelData)
                visible: black || modelData % 12 === 0
                x: black ? kb.keyX[modelData] : kb.keyX[modelData] - 0.5
                width: black ? kb.keyW[modelData] : 1
                height: lane.height
                color: black ? Theme.background : Theme.gridBar
                opacity: black ? 0.55 : 0.35
            }
        }
        // the notes: placed by their time in seconds; the container moves with the clock
        Item {
            id: scroller
            objectName: "noteScroller"
            y: lane.height + clock.pos * root.pps
            Repeater {
                model: root.nv ? root.nv.notes : null
                Rectangle {
                    required property real start
                    required property real length
                    required property int pitch
                    required property int track
                    required property string mark
                    readonly property bool black: kb.isBlack(pitch)
                    opacity: root.noteOpacity(mark)
                    x: kb.keyX[pitch] + 1
                    width: Math.max(2, kb.keyW[pitch] - 2)
                    y: -(start + length) * root.pps
                    height: Math.max(3, length * root.pps - 1)
                    radius: Math.min(5, width / 4)
                    color: root.noteStyle(mark, root.trackColour(track))
                    border.color: black ? Qt.darker(color, 1.6) : "transparent"
                    border.width: black ? 1 : 0
                }
            }
        }
        // where the notes are due
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: Math.max(2, Math.round(Theme.playheadLineWidth))
            color: Theme.playheadColor
        }
        Label {
            x: 8
            y: 6
            text: root.nv ? root.nv.positionText : ""
            color: Theme.patternRulerText
            size: 13
            body: true
        }
    }

    PianoKeyboard {
        id: kb
        objectName: "noteKeyboard"
        y: root.laneHeight
        width: parent.width
        height: root.keyboardHeight
        low: root.nv ? root.nv.lowKey : 48
        high: root.nv ? root.nv.highKey : 72
        lit: root.nv ? root.nv.sounding : []
        colourOf: root.trackColour
        onKeyPressed: (note, velocity) => root.nv.keyPressed(note, velocity)
        onKeyReleased: (note) => root.nv.keyReleased(note)
    }

    Label {
        anchors.centerIn: lane
        width: parent.width * 0.7
        visible: !root.nv || !root.nv.hasSong
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: "No notes to show: IMPORT a MIDI file in the arranger."
        color: Theme.patternRulerText
        size: 18
        body: true
    }
}
