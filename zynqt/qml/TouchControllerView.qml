import QtQuick
import PushSim

// A DrivenByMoss touch controller (zyn.touch, zynqt/touch_controllers.py): the Push 3 drawn over the whole
// window, its pads ease-mpe's (padComponent: set before the surface is made, so its own pads never are); a
// close button in the corner (the bars are covered)
Rectangle {
    id: view
    color: "black"

    // (taps don't fall through to the screens below)
    MouseArea { anchors.fill: parent }

    PushTouchSurface {
        anchors.fill: parent
        sim: zyn.touch.surface
        padComponent: zyn.touch.padComponent
    }

    Rectangle {
        id: closeButton
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 6
        width: Math.round(Math.min(view.width, view.height) * 0.07)
        height: width
        radius: width / 2
        color: "#80303030"
        border.color: "#a0a0a0"
        Text {
            anchors.centerIn: parent
            text: "\u2715"
            color: "white"
            font.pixelSize: Math.round(parent.height * 0.55)
        }
        MouseArea {
            anchors.fill: parent
            onClicked: zyn.touch.toggle()
        }
    }
}
