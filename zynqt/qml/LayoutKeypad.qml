// The keypad layout (zyn.layoutMode "keypad", the default; docs/qt-layout-modes.md): the frame as
// it always was. The top bar, the docked V5 touch keypad (or none: the kits, desktop windows) and,
// in themes with it, the enterprise elbow. Main.qml keeps the screens and their overlays and lays
// them out inside screensLeft/Top/Right/Bottom.
import QtQuick

Item {
    id: frame

    // Main.qml's window: its state (keypadDocked, elbowShown, frameColor, ...), its screens
    // (screensItem) and the layer above them and their dialogs (topLayerItem: the keypad, over
    // everything but the power save black)
    property var shell

    readonly property real screensLeft: shell.screensLeft + (shell.elbowShown ? shell.elbowBarWidth + 8 : 0)
    readonly property real screensTop: topBar.height + (shell.elbowShown ? 6 : 0)
    readonly property real screensRight: shell.screensRight
    readonly property real screensBottom: shell.keypadDocked ? Theme.keypadKeyHeight : 0

    // The docked keypad, created when first shown (or after the first frame)
    Deferred {
        parent: frame.shell.topLayerItem
        x: frame.shell.keypadRight ? parent.width - width : 0
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Theme.keypadWidth
        z: 20
        visible: frame.shell.keypadDocked
        needed: frame.shell.keypadDocked
        sourceComponent: Component {
            Keypad {
                rightHanded: frame.shell.keypadRight
                keyHeight: Theme.keypadKeyHeight
            }
        }
    }

    // Enterprise: the elbow frames the screens, its arm continues as the top bar's segments
    // (not with the top bar hidden)

    TopBar {
        id: topBar

        anchors.left: parent.left
        anchors.leftMargin: frame.shell.screensLeft
        onStatusTapped: zyn.toggleKeypadDocked()
        anchors.right: parent.right
        anchors.rightMargin: frame.shell.screensRight
        anchors.top: parent.top
        // HIDE_TOPBAR: the screens get its height. Enterprise: taller, the segments below the status
        height: zyn.topBarShown ? (Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight) : 0
        visible: zyn.topBarShown
        barStart: frame.shell.elbowShown ? frame.shell.elbowArm + 6 : 0
        frameColor: elbow.color
        frameLearning: elbow.learning
        title: zyn.currentList ? zyn.currentList.title : frame.shell.screenTitle(zyn.currentScreen)
    }

    Elbow {
        id: elbow
        visible: frame.shell.elbowShown
        x: frame.shell.screensLeft + (frame.shell.keypadDocked && Theme.keyFilled ? 3 : 0)
        y: topBar.height - thickness
        width: parent.width - x - frame.shell.screensRight
        height: frame.shell.screensItem.y + frame.shell.screensItem.height - y
        arm: frame.shell.elbowArm
        barWidth: frame.shell.elbowBarWidth
        color: frame.shell.frameColor
        Behavior on color { enabled: Theme.animate; ColorAnimation { duration: Theme.motionMs } }
        // MIDI learn changes what every touch does: the frame pulses (opacity only, the
        // render thread animates it; stopped when not learning)
        learning: frame.shell.learnMode !== ""
        // The number block: the active chain's MIDI channel on the chain screens
        number: frame.shell.screenFamily === "control" ? zyn.activeChainChannel : ""
        touchColumn: frame.shell.touchColumnShown
        currentKey: frame.shell.touchKey
        onKeyTapped: (cuia) => zyn.cuia(cuia, [])
    }
}
