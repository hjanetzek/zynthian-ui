// Frame of the enterprise theme (LCARS): an elbow, a horizontal arm (under the top bar) joined to a
// wider vertical bar (left of the screens) by a rounded outer and inner corner. The colour is the
// screen family's / the mode's (Main.qml: Theme.elbowColors); MIDI learn makes it pulse.
//
// Below the corner the bar is cut into blocks with black gaps (Theme.elbowBlocks): a number block
// (number: the active chain's MIDI channel on the chain screens) and a long block ending flat. With
// the touch column (Admin > LCARS Touch Column) the bar is wider and its blocks are screen keys
// (Theme.touchColumnKeys: label, CUIA, colour), the current screen's lit; keyTapped(cuia).
// Without blocks: one shape ending in a half circle.
import QtQuick
import ".."
import QtQuick.Shapes

Item {
    id: root

    property color color: Theme.elbowColor
    property real arm: 180                    // length of the horizontal arm
    property real thickness: Theme.elbowBar   // of the horizontal arm
    property real barWidth: thickness * 1.6   // of the vertical bar
    property bool learning: false             // MIDI learn: the frame pulses (Theme.animate)
    property string number: ""                // the number block's text
    property bool touchColumn: false
    property string currentKey: ""            // the touch column's key of the screen shown (its CUIA)
    signal keyTapped(string cuia)

    readonly property real gap: 3
    readonly property bool blocks: touchColumn || Theme.elbowBlocks
    readonly property real _R: Math.max(thickness * 2.2, barWidth * 0.8)   // outer corner
    readonly property real _r: thickness                                    // inner corner
    // Where the corner's shape ends and the blocks start
    readonly property real sweepEnd: !blocks ? height
                                     : Math.min(height, Math.max(_R, thickness + _r) + (touchColumn ? 10 : 34))
    readonly property real _end: blocks ? sweepEnd : height - barWidth / 2

    // The learn pulse: opacity only (the render thread animates it), one animation for the frame
    SequentialAnimation on opacity {
        running: root.learning && Theme.animate && root.visible
        loops: Animation.Infinite
        onRunningChanged: if (!running) root.opacity = 1
        OpacityAnimator { from: 1; to: 0.55; duration: 500; easing.type: Easing.InOutSine }
        OpacityAnimator { from: 0.55; to: 1; duration: 500; easing.type: Easing.InOutSine }
    }

    Shape {
        anchors.fill: parent
        ShapePath {
            fillColor: root.color
            strokeColor: "transparent"
            startX: 0; startY: root._R
            PathArc { x: root._R; y: 0; radiusX: root._R; radiusY: root._R; direction: PathArc.Clockwise }
            PathLine { x: root.arm; y: 0 }
            PathLine { x: root.arm; y: root.thickness }
            PathLine { x: root.barWidth + root._r; y: root.thickness }
            PathArc {
                x: root.barWidth; y: root.thickness + root._r
                radiusX: root._r; radiusY: root._r; direction: PathArc.Counterclockwise
            }
            PathLine { x: root.barWidth; y: root._end }
            // the end: a half circle, or (blocks) flat: an arc of a huge radius
            PathArc {
                x: 0; y: root._end
                radiusX: root.blocks ? 100000 : root.barWidth / 2; radiusY: radiusX
                direction: PathArc.Clockwise
            }
            PathLine { x: 0; y: root._R }
        }
    }

    // The sidebar (no touch column): a number block, then a long block to the bottom
    Column {
        visible: root.blocks && !root.touchColumn
        y: root.sweepEnd + root.gap
        width: root.barWidth
        spacing: root.gap
        readonly property var c: Theme.elbowBlockColors.length ? Theme.elbowBlockColors : [root.color]
        Rectangle {
            id: numberBlock
            width: parent.width
            height: Math.min(44, Math.max(0, root.height - root.sweepEnd - root.gap))
            color: parent.c[0]
            BlockLabel { text: root.number; font.pixelSize: Math.min(15, root.barWidth * 0.62); anchors.rightMargin: 2 }
        }
        Rectangle {
            width: parent.width
            height: Math.max(0, root.height - root.sweepEnd - 2 * root.gap - numberBlock.height)
            color: parent.c[1 % parent.c.length]
        }
    }

    // The touch column: screen keys
    Column {
        id: keys
        visible: root.touchColumn
        y: root.sweepEnd + root.gap
        width: root.barWidth
        spacing: root.gap
        readonly property var model: Theme.touchColumnKeys
        readonly property real keyHeight: model.length ? (root.height - y - (model.length - 1) * spacing) / model.length : 0
        Repeater {
            model: keys.model
            Rectangle {
                id: key
                required property var modelData
                readonly property bool current: modelData.cuia === root.currentKey
                width: keys.width
                height: Math.max(0, keys.keyHeight)
                // all keys in their colours (LCARS), the current screen's lighter with a bar
                color: current ? Qt.lighter(modelData.color, 1.18) : modelData.color
                // the current screen's key: a black stripe near its inner edge
                Rectangle {
                    visible: key.current
                    anchors.right: parent.right
                    anchors.rightMargin: 5
                    width: 4; height: parent.height
                    color: Theme.keyFilledText
                }
                BlockLabel {
                    text: key.modelData.label
                    anchors.rightMargin: key.current ? 13 : 6
                    font.pixelSize: Math.min(18, root.barWidth * 0.3)
                }
                // a press lights the key at once, it fades back on release (Theme.animate)
                states: State {
                    name: "down"
                    when: tap.pressed
                    PropertyChanges { key.color: Qt.lighter(key.modelData.color, 1.4) }
                }
                transitions: Transition {
                    from: "down"
                    enabled: Theme.animate
                    ColorAnimation { duration: 180 }
                }
                TapHandler {
                    id: tap
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: root.keyTapped(key.modelData.cuia)
                }
            }
        }
    }

    // A block's label: black caps at the bottom right (LCARS)
    component BlockLabel: Text {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 4
        anchors.bottomMargin: 2
        font.family: Theme.fontFamily
        font.weight: Theme.fontWeight
        font.capitalization: Font.AllUppercase
        color: Theme.keyFilledText
    }
}
