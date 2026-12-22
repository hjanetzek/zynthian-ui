// slate: a cell of chain control's grid and of the Grid layouts (ControlGrid, GridPages)
// drawn as the Electra's controls on a dark card (no outline): a continuous value in
// large type over a fader bar (track: the page's colour at 30 %, the value from the origin in the
// colour), the name in small caps below; a list its label over a row of dots (the current one
// lit); a toggle / trigger an Electra pad (a dark shade of the colour, lighter with the lit strip
// at its left when on) with the value inside. Same properties as tk's cell (ControlCell.qml),
// the touch shared (ControlCellTouch).
import QtQuick
import ".."

Panel {
    id: root

    property var ctrl: null           // GridCellProxy
    property bool dimmed: false       // select mode
    property color accent: Theme.select   // the page's section colour

    readonly property bool active: ctrl !== null && ctrl.active
    readonly property string kind: active ? ctrl.kind : "empty"
    readonly property bool greyed: dimmed || (active && !ctrl.enabled)
    readonly property bool continuous: kind === "float" || kind === "integer"
    readonly property bool isPad: kind === "toggle" || kind === "trigger"
    readonly property bool on: isPad && active && (ctrl.listIndex > 0 || ctrl.held === true)
    readonly property int pad: Math.max(3, Math.round(Math.min(width, height) * 0.06))
    readonly property real nameSize: Math.max(8, Math.min(16, height * 0.13)) / Theme.fontScale
    readonly property real valueSize: Math.max(10, Math.min(40, height * 0.32)) / Theme.fontScale
    readonly property int barHeight: Math.max(5, Math.round(height * 0.12))

    function shade(c, k) { return Qt.rgba(c.r * k, c.g * k, c.b * k, 1) }

    visible: ctrl !== null && ctrl.valid
    // a card without outline; a slot of a page without a controller an empty slot: a 1 px
    // outline on the ground (the unit's empty slot)
    color: active ? Theme.panel : "transparent"
    borderColor: active ? "transparent" : Theme.e1Outline
    borderWidth: active ? 0 : 1

    Item {
        anchors.fill: parent
        visible: root.active
        opacity: root.greyed ? Theme.gridPagesDimOpacity : 1

        // the MIDI binding: small, at the top right
        Label {
            id: bind
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Math.max(2, Math.round(root.pad / 2))
            visible: text !== ""
            text: root.active ? root.ctrl.bindText : ""
            size: root.nameSize * 0.75
            title: true
            color: {
                const k = root.active ? root.ctrl.bindKind : ""
                return k === "xy" ? Theme.bindXy
                     : k === "learnGlobal" || k === "abs" ? Theme.bindGlobal
                     : k === "learn" ? Theme.bindChain
                     : k === "chain" && text.indexOf("#") >= 0 ? Theme.bindChain : Theme.textOff
            }
            SequentialAnimation on opacity {
                running: root.active && root.ctrl.bindKind.indexOf("learn") === 0
                loops: Animation.Infinite
                onRunningChanged: if (!running) bind.opacity = 1
                NumberAnimation { to: 0.3; duration: 400 }
                NumberAnimation { to: 1; duration: 400 }
            }
        }

        // The name: small caps, centred along the bottom
        Label {
            id: name
            x: root.pad
            anchors.bottom: parent.bottom
            anchors.bottomMargin: root.pad
            width: root.width - 2 * root.pad
            horizontalAlignment: Text.AlignHCenter
            text: root.active ? root.ctrl.gridName : ""
            color: Theme.text
            size: root.nameSize
            title: true
            wrapMode: Text.NoWrap
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 7
            elide: Text.ElideRight
        }

        // The control: a fader bar, a list's dots or a pad, above the name
        Item {
            id: bar
            x: root.pad
            anchors.bottom: name.top
            anchors.bottomMargin: Math.max(2, Math.round(root.pad * 0.8))
            width: root.width - 2 * root.pad
            height: root.isPad ? Math.max(root.barHeight, Math.round(root.height * 0.4))
                  : root.kind === "list" ? Math.max(5, Math.round(root.barHeight * 0.6)) : root.barHeight
            visible: root.continuous || root.kind === "list" || root.isPad
            readonly property real f: root.active ? root.ctrl.fraction : 0
            readonly property real o: root.active ? root.ctrl.origin : 0
            readonly property int n: root.active ? root.ctrl.listCount : 0
            readonly property int i: root.active ? root.ctrl.listIndex : -1

            // fader: the track, the value from the origin; on a bipolar origin a 1 px mark
            Rectangle {
                visible: root.continuous
                anchors.fill: parent
                radius: 3
                color: root.shade(root.accent, 0.3)
            }
            Rectangle {
                visible: root.continuous
                readonly property real a: Math.min(bar.o, bar.f)
                readonly property real b: Math.max(bar.o, bar.f)
                x: a * bar.width
                width: b > a ? Math.max(2, (b - a) * bar.width) : (bar.o > 0 ? 1 : 0)
                height: parent.height
                radius: b > a ? 3 : 0
                color: root.accent
            }

            // list: a row of dots, fitted to the width (spacing a third of a dot); when a dot would be
            // smaller than 3 px (long lists, narrow cells), a marker on a line
            Item {
                id: dots
                readonly property int n: root.kind === "list" ? bar.n : 0
                readonly property real d: n > 0 ? Math.min(bar.height, bar.width / (n + (n - 1) / 3)) : 0
                readonly property bool fits: n > 0 && n <= 16 && d >= 3
                visible: fits
                anchors.fill: parent
                Row {
                    anchors.centerIn: parent
                    spacing: Math.max(1, Math.min(Math.round(bar.height * 0.5), Math.floor(dots.d / 3)))
                    Repeater {
                        model: dots.fits ? dots.n : 0
                        Rectangle {
                            required property int index
                            width: Math.floor(dots.d)
                            height: width
                            anchors.verticalCenter: parent.verticalCenter
                            radius: height / 2
                            color: index === bar.i ? root.accent : root.shade(root.accent, 0.35)
                        }
                    }
                }
            }
            Rectangle {
                visible: root.kind === "list" && bar.n > 0 && !dots.fits
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width
                height: 2
                color: root.shade(root.accent, 0.35)
                Rectangle {
                    x: Math.max(0, bar.i) / Math.max(1, bar.n - 1) * (parent.width - width)
                    anchors.verticalCenter: parent.verticalCenter
                    width: bar.height
                    height: bar.height
                    radius: height / 2
                    color: root.accent
                }
            }

            // toggle / trigger: an Electra pad
            Rectangle {
                id: padBox
                visible: root.isPad
                anchors.fill: parent
                radius: 4
                color: root.shade(root.accent, root.on ? 0.5 : 0.35)
                Rectangle {
                    visible: root.on
                    width: Math.max(6, Math.round(padBox.width * 0.06))
                    height: parent.height
                    radius: 4
                    color: root.accent
                    Rectangle { x: parent.width - 4; width: 4; height: parent.height; color: padBox.color }
                }
                Label {
                    anchors.fill: parent
                    anchors.leftMargin: root.pad + (root.on ? 6 : 0)
                    anchors.rightMargin: root.pad
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: root.active ? root.ctrl.valueText : ""
                    color: Theme.text
                    size: root.nameSize
                    title: true
                    fontSizeMode: Text.Fit
                    minimumPixelSize: 7
                    elide: Text.ElideRight
                }
            }
        }

        // The value: large, centred above the bar (pads show it inside)
        Label {
            visible: !root.isPad
            x: root.pad
            anchors.top: bind.visible ? bind.bottom : parent.top
            anchors.topMargin: bind.visible ? 0 : root.pad
            anchors.bottom: bar.visible ? bar.top : name.top
            anchors.bottomMargin: Math.max(1, Math.round(root.pad / 2))
            width: root.width - 2 * root.pad
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignBottom
            text: root.active ? root.ctrl.valueText : ""
            color: Theme.valueText
            size: root.valueSize
            body: true      // values keep their units' case (dB, Hz)
            font.weight: Font.Normal
            minimumPixelSize: 8
            fontSizeMode: Text.Fit
            elide: Text.ElideRight
        }
    }
}
