// Chain control's overlays, centred over area (the page list): the MIDI learn banner (also learn
// modulation's, with its source picker), the keys moving a processor
import QtQuick

Item {
    id: root
    property var cc: zyn.chainControl
    property Item area: root
    z: 10

    // MIDI learn in progress: what to do, and a button to stop (as BACK)
    Panel {
        x: root.area.x + (root.area.width - width) / 2
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
        width: Math.min(root.area.width - 16, learnLabel.implicitWidth + stopLearn.width + (modLearn.visible ? modLearn.width + 8 : 0) + 48)
        height: 64
        radius: 6
        z: 10
        visible: root.cc.learnText !== ""
        color: Theme.keyBackground
        borderColor: Theme.bindGlobal
        borderWidth: 2
        cut: Theme.cutLarge
        Label {
            id: learnLabel
            anchors.left: parent.left
            anchors.right: modLearn.visible ? modLearn.left : stopLearn.left
            anchors.verticalCenter: parent.verticalCenter
            anchors.margins: 16
            text: root.cc.learnText
            color: Theme.text
            wrapMode: Text.WordWrap
            body: true
            size: 18
        }
        // MIDI learn -> learn modulation (touch a control, then move a source or pick one)
        MoveKey {
            id: modLearn
            visible: root.cc.learnMode === "chain" || root.cc.learnMode === "global"
            anchors.right: stopLearn.left
            anchors.verticalCenter: parent.verticalCenter
            anchors.rightMargin: 8
            width: 110
            text: "Modulation"
            height: 48
            labelSize: 16
            onTapped: root.cc.learnModulation()
        }
        MoveKey {
            id: stopLearn
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.rightMargin: 8
            text: "Stop"
            height: 48
            onTapped: root.cc.stopLearn()
        }
    }

    // Learn modulation, the target chosen: the sources (moving ones framed; one moving alone is
    // picked by itself, as is a MIDI CC moved), a tap picks one
    Panel {
        id: picker
        readonly property var mv: root.cc.modulation
        x: root.area.x + (root.area.width - width) / 2
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20 + 64 + 8
        width: Math.min(root.area.width - 16, 560)
        height: Math.min(root.area.height - 64 - 48, pickFlow.implicitHeight + 16)
        visible: mv.learning && mv.learnState === "source"
        z: 10
        color: Theme.keyBackground
        borderColor: Theme.controlGridModulation
        borderWidth: 2
        Flickable {
            anchors.fill: parent
            anchors.margins: 8
            clip: true
            contentHeight: pickFlow.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            Flow {
                id: pickFlow
                width: parent.width
                spacing: 6
                Repeater {
                    model: picker.mv.sources
                    Rectangle {
                        id: pick
                        required property int index
                        required property var modelData
                        readonly property real v: picker.mv.sourceValues[index] !== undefined ? picker.mv.sourceValues[index] : 0
                        width: (pickFlow.width - 6) / 2
                        height: 44
                        color: pickTap.pressed ? Theme.select : Theme.panel
                        border.color: picker.mv.sourceMoving[index] ? Theme.controlGridModulation : "transparent"
                        border.width: 2
                        Label {
                            x: 8; y: 4
                            width: parent.width - 16
                            elide: Text.ElideRight
                            text: (pick.modelData.groupName ? pick.modelData.groupName + ": " : "") + pick.modelData.name
                            body: true
                            size: 14
                        }
                        Rectangle {
                            x: 8
                            width: parent.width - 16
                            height: 5
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 5
                            color: Theme.panelHighlight
                            Rectangle {
                                readonly property real zero: pick.modelData.bipolar ? 0.5 : 0
                                readonly property real pos: pick.modelData.bipolar ? (pick.v + 1) / 2 : pick.v
                                x: parent.width * Math.min(zero, pos)
                                width: Math.max(2, parent.width * Math.abs(pos - zero))
                                height: parent.height
                                color: Theme.controlGridModulation
                            }
                        }
                        TapHandler { id: pickTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: picker.mv.pickSource(pick.modelData.id) }
                    }
                }
            }
        }
    }

    // Moving the current processor (processor options: Move)
    Grid {
        x: root.area.x + (root.area.width - width) / 2
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 20
        columns: 3
        spacing: 8
        visible: zyn.movingProcessor
        z: 10
        Item { width: 80; height: 56 }
        MoveKey { text: "\u25b2"; onTapped: zyn.moveProcessor("up") }
        Item { width: 80; height: 56 }
        MoveKey { text: "\u25c0"; onTapped: zyn.moveProcessor("left") }
        MoveKey { text: "Done"; onTapped: zyn.endMoveProcessor() }
        MoveKey { text: "\u25b6"; onTapped: zyn.moveProcessor("right") }
        Item { width: 80; height: 56 }
        MoveKey { text: "\u25bc"; onTapped: zyn.moveProcessor("down") }
    }

    component MoveKey: Panel {
        id: moveKey
        property alias text: moveKeyLabel.text
        property alias labelSize: moveKeyLabel.size
        signal tapped
        width: 80
        height: 56
        radius: 4
        button: true
        color: moveKeyTap.pressed ? Theme.keyText : Theme.overlay
        borderColor: Theme.select
        borderWidth: 2
        Label { id: moveKeyLabel; anchors.centerIn: parent; color: Theme.text; size: 22 }
        TapHandler { id: moveKeyTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: moveKey.tapped() }
    }
}
