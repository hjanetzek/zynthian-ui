import QtQuick
import ".."

// Enterprise: filled keys in the key's colour, all with one corner radius: Theme.keyRadius of the
// keypad's smallest key side (minSide, without the margins; 0.25), so all keys are rounded plates
// with the same corners, side and bottom keys alike. A press lights the key at once; with
// Theme.animate it fades back on release (a colour transition, nothing per frame in Python)
Panel {
    id: plate
    property color fill: Theme.keyBackground
    property bool pressed: false
    property real minSide: Math.min(width, height)   // the keypad's smallest key side (Keypad.qml)

    anchors.margins: 3
    cornerRadius: Theme.keyRadius > 0 ? Theme.keyRadius * Math.max(0, minSide - 2 * anchors.margins) : -1
    color: fill
    borderColor: "transparent"
    borderWidth: 0

    states: State {
        name: "down"
        when: plate.pressed
        PropertyChanges { plate.color: Qt.lighter(plate.fill, 1.3) }
    }
    transitions: Transition {
        from: "down"
        enabled: Theme.animate
        ColorAnimation { duration: 180 }
    }
}
