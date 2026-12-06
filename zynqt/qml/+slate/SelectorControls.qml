// slate: the selector counter under the info pane (SelectorControls.qml: tk's zselector on
// the bank / preset / MIDI recorder screens) as an Electra control card: the caption in the name
// style (semibold caps) at the top left, the position in the value style at the right with
// "/count" in the micro size under it, right-aligned with it.
import QtQuick
import ".."

Item {
    id: root
    property var screen: null
    readonly property bool shown: screen !== null && screen.selectorShown !== undefined && screen.selectorShown
    // the height before screen scaling (a part of the screen: grows with the scaling)
    readonly property real screenHeight: parent ? Math.min(parent.height * Theme.uiScale, 2 * parent.height / 3) : 0

    visible: shown
    implicitHeight: shown ? (screen.selectorTiny ? Math.floor(screenHeight / 6) : Math.floor(0.19 * screenHeight)) : 0

    Rectangle {
        id: slot
        anchors.fill: parent
        anchors.topMargin: Theme.cardGap
        radius: Theme.radius
        color: Theme.g1
        readonly property int pad: Math.max(4, Math.round(height * 0.08))

        Text {
            x: slot.pad
            y: slot.pad
            width: slot.width - 2 * slot.pad
            text: root.shown ? root.screen.selectorCaption : ""
            color: Theme.textOff
            font.family: Theme.fontFamily
            font.weight: Theme.fontWeight
            font.capitalization: Font.AllUppercase
            font.pixelSize: Theme.namePx
            elide: Text.ElideRight
        }
        Text {
            id: value
            anchors.right: parent.right
            anchors.rightMargin: slot.pad
            anchors.bottom: count.top
            text: root.shown ? root.screen.selectorValue : ""
            color: Theme.valueText
            font.family: Theme.textFamily
            font.pixelSize: Math.min(Theme.valuePx, Math.round(slot.height * 0.45))
        }
        Text {
            id: count
            anchors.right: parent.right
            anchors.rightMargin: slot.pad
            anchors.bottom: parent.bottom
            anchors.bottomMargin: slot.pad
            text: root.shown ? "/" + root.screen.selectorMax : ""
            color: Theme.textOff
            font.family: Theme.textFamily
            font.pixelSize: Theme.microPx
        }
    }
}
