import QtQuick
import ".."

// slate: keypad keys as Electra pads: a dark shade of the key's colour (Theme.keyGroupFills),
// rounded as the unit's pads (LookAndFeel::padRadius), lighter while pressed. A key whose LED is
// lit gets the pad's lit strip (KeyFace.qml)
Panel {
    property color fill: Theme.keyBackground
    property bool pressed: false
    property real minSide: Math.min(width, height)   // the keypad's smallest key side (Keypad.qml)

    anchors.margins: 3
    cornerRadius: 4
    color: Qt.rgba(fill.r * (pressed ? 0.55 : 0.35), fill.g * (pressed ? 0.55 : 0.35),
                   fill.b * (pressed ? 0.55 : 0.35), 1)
    borderColor: "transparent"
    borderWidth: 0
}
