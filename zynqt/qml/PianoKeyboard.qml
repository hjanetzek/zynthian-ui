// A piano keyboard from key `low` to `high` (MIDI notes, C to C at best) across its width: white
// keys side by side, black keys narrower on top. keyX / keyW give each key's column (the note
// view's lanes line up with it). `lit` (per key, 0..127: 0 off, else a colour index + 1) lights keys
// in colourOf(index). Touch on a key emits keyPressed / keyReleased (nothing listens yet: the
// trainer will send them as notes).
import QtQuick

Item {
    id: kb
    property int low: 48
    property int high: 72
    property var lit: []
    property var colourOf: function (i) { return Theme.keyText }

    signal keyPressed(int note, int velocity)
    signal keyReleased(int note)

    function isBlack(p) { const n = p % 12; return n === 1 || n === 3 || n === 6 || n === 8 || n === 10 }
    readonly property int whiteCount: {
        let n = 0
        for (let p = low; p <= high; ++p)
            if (!isBlack(p)) ++n
        return Math.max(1, n)
    }
    readonly property real whiteWidth: width / whiteCount
    readonly property real blackWidth: whiteWidth * 0.6
    // Column of each key (0..127; keys outside the range: width 0)
    readonly property var keyX: geometry[0]
    readonly property var keyW: geometry[1]
    readonly property var geometry: {
        const xs = new Array(128).fill(0), ws = new Array(128).fill(0)
        let w = 0
        for (let p = low; p <= high; ++p) {
            if (isBlack(p)) {
                xs[p] = w * whiteWidth - blackWidth / 2
                ws[p] = blackWidth
            } else {
                xs[p] = w * whiteWidth
                ws[p] = whiteWidth
                ++w
            }
        }
        return [xs, ws]
    }
    readonly property var keys: {
        const whites = [], blacks = []
        for (let p = low; p <= high; ++p)
            (isBlack(p) ? blacks : whites).push(p)
        return whites.concat(blacks)       // blacks drawn last, on top
    }

    Repeater {
        model: kb.keys
        Rectangle {
            id: key
            required property int modelData
            readonly property bool black: kb.isBlack(modelData)
            readonly property int on: kb.lit.length > modelData ? kb.lit[modelData] : 0
            x: kb.keyX[modelData] + (black ? 0 : 0.5)
            width: kb.keyW[modelData] - (black ? 0 : 1)
            height: black ? kb.height * 0.62 : kb.height
            z: black ? 1 : 0
            radius: Math.min(4, width / 6)
            color: on > 0 ? kb.colourOf(on - 1) : (black ? "#1a1a1a" : "#f4f4f4")
            border.color: black ? "#000000" : "#808080"
            border.width: 1
            // C and the octave number
            Text {
                visible: !key.black && key.modelData % 12 === 0
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 3
                anchors.horizontalCenter: parent.horizontalCenter
                text: "C" + (Math.floor(key.modelData / 12) - 1)
                color: "#606060"
                font.pixelSize: Math.max(8, Math.min(14, kb.whiteWidth * 0.4))
            }
            TapHandler {
                onPressedChanged: pressed ? kb.keyPressed(key.modelData, 100) : kb.keyReleased(key.modelData)
            }
        }
    }
}
