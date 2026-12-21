// The pattern editor's note lanes (clip lanes, PatternLanes in zynqt/screens/pattern_lanes.py), for every
// theme (colours from the theme's tokens): under the grid while the Lanes mode is on. Left, in the piano roll's
// column, the lane tabs 1..4; right, aligned with the grid's steps (its zoom and scroll), the active lane of the
// target notes (the selected ones, else the cursor's), all from the focused note's start: the focused curve
// bright with its breakpoints over the note's extent, the other selected notes' dim, the focused note's other
// lanes faint. Touch: a drag draws freehand (simplified into breakpoints on release, applied to every target),
// a drag from a breakpoint moves it, a tap selects a breakpoint or adds one, a long press on one removes it.
// Lane recording (B5): the arm button (bottom right: what records into the active lane, red while it records)
// opens the arm menu; the lane slider (right edge) when the active lane records from it.
import QtQuick
import QtQuick.Shapes

Item {
    id: root
    property var pe: zyn.patternEditor
    readonly property var nl: pe.noteLanes
    property real keyWidth: 72
    property real stepWidth: 30
    property real contentX: 0
    property int steps: 16
    readonly property real pad: 6
    readonly property real anchorX: nl.anchor * stepWidth
    readonly property real h: height
    function yOf(v) { return pad + (1 - v) * (h - 2 * pad) }
    function vOf(y) { return Math.max(0, Math.min(1, 1 - (y - pad) / (h - 2 * pad))) }
    function xOf(p) { return anchorX + p * stepWidth }          // content x of steps from the anchor
    function pOf(x) { return (x - anchorX) / stepWidth }

    Rectangle { anchors.fill: parent; color: Theme.patternRuler }

    // Lane tabs, 2 x 2
    Grid {
        id: tabs
        columns: 2
        width: root.keyWidth
        height: root.height
        spacing: 2
        Repeater {
            model: 4
            Rectangle {
                required property int index
                readonly property bool on: index === root.nl.laneIndex
                width: (tabs.width - tabs.spacing) / 2
                height: (tabs.height - tabs.spacing) / 2
                radius: 3
                color: tabTap.pressed ? Theme.keyText : (on ? Theme.buttonOn : Theme.keyBackground)
                Text {
                    anchors.centerIn: parent
                    text: parent.index + 1
                    color: parent.on ? Theme.buttonOnText : Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.tkPx(Math.min(20, parent.height * 0.5))
                    font.bold: parent.on
                }
                TapHandler { id: tabTap; onTapped: root.nl.setLane(parent.index) }
            }
        }
    }

    Item {
        id: area
        x: root.keyWidth
        width: root.width - root.keyWidth
        height: root.height
        clip: true
        Rectangle { anchors.fill: parent; color: Theme.background; opacity: 0.6 }

        Item {
            id: content
            x: -root.contentX
            width: root.steps * root.stepWidth
            height: area.height

            // Beat lines
            Repeater {
                model: root.steps + 1
                Rectangle {
                    required property int index
                    readonly property int spb: Math.max(1, root.pe.stepsPerBeat)
                    visible: index % spb === 0
                    x: index * root.stepWidth
                    width: 1
                    height: content.height
                    color: Theme.gridBeat
                    opacity: 0.6
                }
            }
            // Value lines: 0, 50 %, 100 %
            Repeater {
                model: 3
                Rectangle {
                    required property int index
                    y: root.yOf(index / 2)
                    width: content.width
                    height: 1
                    color: Theme.gridRowLine
                }
            }
            // The focused note's extent
            Rectangle {
                visible: root.nl.anchor >= 0
                x: root.anchorX
                width: Math.max(1, root.nl.focusDuration * root.stepWidth)
                height: content.height
                color: Theme.selectionFill
                border.color: Theme.selectionFrame
                border.width: 1
            }
            // The focused note's other lanes (faint)
            Repeater {
                model: root.nl.otherLanes
                Shape {
                    required property var modelData
                    anchors.fill: parent
                    preferredRendererType: Shape.GeometryRenderer
                    opacity: 0.25
                    ShapePath {
                        strokeWidth: 1
                        strokeColor: Theme.textOff
                        fillColor: "transparent"
                        PathPolyline { path: modelData.map(p => Qt.point(root.xOf(p[0]), root.yOf(p[1]))) }
                    }
                }
            }
            // The targets' curves on the active lane, the focused one last
            Repeater {
                model: root.nl.curves
                Shape {
                    required property var modelData
                    anchors.fill: parent
                    preferredRendererType: Shape.GeometryRenderer
                    opacity: modelData.focus ? 1 : 0.45
                    ShapePath {
                        strokeWidth: modelData.focus ? 3 : 2
                        strokeColor: modelData.focus ? Theme.marker : Theme.ccLaneText
                        fillColor: "transparent"
                        joinStyle: ShapePath.RoundJoin
                        PathPolyline { path: modelData.points.map(p => Qt.point(root.xOf(p[0]), root.yOf(p[1]))) }
                    }
                }
            }
            // The focused note's breakpoints, the selected one framed
            Repeater {
                model: root.nl.breakpoints
                Rectangle {
                    required property var modelData
                    required property int index
                    readonly property bool sel: index === root.nl.pointIndex
                    readonly property real s: sel ? 14 : 10
                    x: root.xOf(modelData[0]) - s / 2
                    y: root.yOf(modelData[1]) - s / 2
                    width: s
                    height: s
                    radius: modelData[2] === 2 ? s / 2 : (modelData[2] === 0 ? 0 : 2)
                    color: sel ? Theme.select : Theme.marker
                    border.color: Theme.background
                    border.width: 1
                }
            }
            // The stroke being drawn
            Shape {
                anchors.fill: parent
                visible: touch.drawing
                preferredRendererType: Shape.GeometryRenderer
                ShapePath {
                    strokeWidth: 2
                    strokeColor: Theme.select
                    fillColor: "transparent"
                    PathPolyline { path: touch.stroke }
                }
            }

            MouseArea {
                id: touch
                anchors.fill: parent
                enabled: root.nl.anchor >= 0
                pressAndHoldInterval: 700
                preventStealing: true
                property int grab: -1          // the breakpoint being moved
                property bool drawing: false
                property bool moved: false
                property bool held: false
                property var stroke: []        // content points of the stroke (drawn)
                property var samples: []       // [steps from the anchor, value]
                property point pressPos
                function nearest(x, y) {
                    const bp = root.nl.breakpoints
                    let best = -1, bd = 22 * 22
                    for (let i = 0; i < bp.length; ++i) {
                        const dx = root.xOf(bp[i][0]) - x, dy = root.yOf(bp[i][1]) - y
                        const d = dx * dx + dy * dy
                        if (d < bd) { bd = d; best = i }
                    }
                    return best
                }
                onPressed: (mouse) => {
                    pressPos = Qt.point(mouse.x, mouse.y)
                    moved = false; held = false; drawing = false
                    grab = nearest(mouse.x, mouse.y)
                    stroke = [Qt.point(mouse.x, mouse.y)]
                    samples = [[root.pOf(mouse.x), root.vOf(mouse.y)]]
                }
                onPositionChanged: (mouse) => {
                    if (!moved && Math.abs(mouse.x - pressPos.x) + Math.abs(mouse.y - pressPos.y) < 6)
                        return
                    moved = true
                    if (held)
                        return
                    if (grab >= 0) {
                        root.nl.movePoint(grab, root.pOf(mouse.x), root.vOf(mouse.y))
                        return
                    }
                    drawing = true
                    const s = stroke.slice(); s.push(Qt.point(mouse.x, mouse.y)); stroke = s
                    samples.push([root.pOf(mouse.x), root.vOf(mouse.y)])
                }
                onPressAndHold: {
                    if (moved)
                        return
                    held = true
                    if (grab >= 0)
                        root.nl.removePoint(grab)
                }
                onReleased: (mouse) => {
                    if (held) {
                    } else if (grab >= 0 && moved) {
                        root.nl.pointDone()
                    } else if (drawing) {
                        root.nl.draw(samples)
                    } else if (grab >= 0) {
                        root.nl.selectPoint(grab)
                    } else {
                        root.nl.addPoint(root.pOf(mouse.x), root.vOf(mouse.y))
                    }
                    drawing = false; grab = -1; stroke = []
                }
                onCanceled: { if (grab >= 0) root.nl.pointDone(); drawing = false; grab = -1; stroke = [] }
            }
        }

        // The lane slider: a recording source sampled by the worker (while the active lane is armed to it)
        Rectangle {
            id: slider
            visible: root.nl.sliderShown
            anchors.right: parent.right
            width: 44
            height: parent.height
            color: Theme.keyBackground
            opacity: 0.9
            Rectangle {
                anchors.bottom: parent.bottom
                anchors.horizontalCenter: parent.horizontalCenter
                width: parent.width - 12
                height: root.nl.sliderValue * (parent.height - 4)
                radius: 3
                color: root.nl.recordActive ? Theme.buttonRecord : Theme.marker
            }
            MouseArea {
                anchors.fill: parent
                preventStealing: true
                function set(y) { root.nl.setSlider(Math.max(0, Math.min(1, 1 - y / height))) }
                onPressed: (mouse) => set(mouse.y)
                onPositionChanged: (mouse) => set(mouse.y)
            }
        }

        // The arm button: the active lane's recording source and mode, red while recording (or punching)
        Rectangle {
            id: arm
            anchors.right: slider.visible ? slider.left : parent.right
            anchors.rightMargin: 6
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 4
            height: Math.max(30, armText.implicitHeight + 10)
            width: armText.implicitWidth + 18
            radius: 4
            opacity: 0.92
            readonly property bool live: root.nl.recordActive && root.nl.armed
            color: armTap.pressed ? Theme.keyText : (live ? Theme.buttonRecord : Theme.keyBackground)
            border.color: root.nl.armed ? Theme.buttonRecord : Theme.gridRowLine
            border.width: root.nl.armed ? 2 : 1
            Text {
                id: armText
                anchors.centerIn: parent
                text: (root.nl.recordActive ? "\u25cf " : "") + (root.nl.overdub ? "PUNCH " : "") + root.nl.recordText
                color: arm.live ? Theme.buttonOnText : Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.tkPx(13)
                font.bold: root.nl.armed
            }
            TapHandler { id: armTap; onTapped: root.nl.armMenu() }
        }

        // The lane's name and what is edited (top left), the selected breakpoint (top right)
        Text {
            x: 6
            y: 2
            text: root.nl.laneTitle + (root.nl.targetCount > 1 ? "  ·  " + root.nl.targetCount + " notes" : "")
                  + (root.nl.anchor < 0 ? "  ·  tap a note (or select notes) to draw its curve" : "")
            color: Theme.textOff
            style: Text.Outline         // readable over the curves
            styleColor: Theme.background
            font.family: Theme.fontFamily
            font.pixelSize: Theme.tkPx(13)
        }
        Text {
            anchors.right: parent.right
            anchors.rightMargin: 6
            y: 2
            text: root.nl.pointText
            color: Theme.textOff
            style: Text.Outline         // readable over the curves
            styleColor: Theme.background
            font.family: Theme.fontFamily
            font.pixelSize: Theme.tkPx(13)
        }
    }
}
