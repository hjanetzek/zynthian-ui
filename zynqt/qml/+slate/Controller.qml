// slate: one controller slot (ControllerProxy) as an Electra fader: the value in large type,
// a fader bar under it (track: the colour at 30 %, the value from the left in the colour), the
// name in small caps below, all centred, on the black ground (no plate). Toggles: a pad (dark
// shade, the lit strip at its left when on). The content is tk's (Controller.qml: the name with
// spaces, Tk's value text, read-only and select mode dimmed), the touch shared.
import QtQuick
import ".."

Item {
    id: root

    property var ctrl: null
    property bool dimmed: false     // Tk's enable(False): select mode
    readonly property bool active: ctrl !== null && ctrl.active
    readonly property bool greyed: dimmed || (active && ctrl.readonly)
    readonly property bool toggle: active && ctrl.isToggle
    readonly property color colour: Theme.paletteBlue
    readonly property real f: active ? ctrl.fraction : 0
    readonly property int pad: Math.max(4, Math.round(height * 0.05))
    readonly property real nameSize: Math.max(10, Math.min(18, height * 0.16))
    readonly property real valueSize: Math.max(14, Math.min(40, height * 0.3))

    function shade(c, k) { return Qt.rgba(c.r * k, c.g * k, c.b * k, 1) }

    Item {
        anchors.fill: parent
        visible: root.active
        opacity: root.greyed ? Theme.gridPagesDimOpacity : 1

        // MIDI binding: small, at the top right
        Label {
            id: bindText
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 2
            visible: text !== ""
            text: root.active ? root.ctrl.bindText : ""
            color: {
                const k = root.active ? root.ctrl.bindKind : ""
                return k === "xy" ? Theme.bindXy
                     : k === "learnGlobal" || k === "abs" ? Theme.bindGlobal
                     : k === "learn" ? Theme.bindChain
                     : k === "chain" && text.indexOf("#") >= 0 ? Theme.bindChain : Theme.textOff
            }
            size: 12
            title: true
            SequentialAnimation on opacity {
                running: root.active && root.ctrl.bindKind.indexOf("learn") === 0
                loops: Animation.Infinite
                onRunningChanged: if (!running) bindText.opacity = 1
                NumberAnimation { to: 0.3; duration: 400 }
                NumberAnimation { to: 1; duration: 400 }
            }
        }

        Label {
            id: nameText
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: root.pad
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 8
            text: root.active ? root.ctrl.name.replace(/_/g, " ") : ""
            color: Theme.text
            size: root.nameSize
            title: true
        }

        // The fader bar (path controllers: none, as tk's arc)
        Item {
            id: bar
            visible: root.active && !root.toggle && !root.ctrl.isPath
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: nameText.top
            anchors.margins: root.pad
            anchors.bottomMargin: Math.round(root.pad * 1.5)
            height: Math.max(8, Math.round(root.height * 0.16))
            Rectangle {
                anchors.fill: parent
                radius: 3
                color: root.shade(root.colour, 0.3)
            }
            Rectangle {
                width: Math.max(root.f > 0 ? 3 : 0, root.f * parent.width)
                height: parent.height
                radius: 3
                color: root.colour
            }
        }

        // A toggle: an Electra pad, the strip lit when on
        Rectangle {
            id: padBox
            visible: root.toggle
            anchors.fill: bar
            radius: 4
            color: root.shade(root.colour, root.f > 0.5 ? 0.5 : 0.35)
            Rectangle {
                visible: root.f > 0.5
                width: 10
                height: parent.height
                radius: 4
                color: root.colour
                Rectangle { x: 6; width: 4; height: parent.height; color: padBox.color }
            }
        }

        Label {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: bar.top
            anchors.top: bindText.visible ? bindText.bottom : parent.top
            anchors.leftMargin: root.pad
            anchors.rightMargin: root.pad
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignBottom
            fontSizeMode: Text.Fit
            minimumPixelSize: 10
            elide: Text.ElideRight
            text: root.active ? root.ctrl.tkValueText : ""
            color: Theme.valueText
            body: true   // values keep their units' case (dB, Hz)
            font.weight: Font.Normal
            size: root.valueSize
        }
    }

    // Touch as every theme's controller (shared)
    ControllerTouch { ctrl: root.ctrl }
}
