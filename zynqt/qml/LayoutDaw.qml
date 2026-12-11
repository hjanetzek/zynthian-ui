// The touch DAW layout (zyn.layoutMode "daw"; docs/qt-layout-modes.md): for tablets and touch
// laptops, no keypad. The top bar as in the keypad layout (title, status: what Tk shows), and one
// bar along the bottom with everything the keypad's keys did that touch can't reach otherwise:
//
//   ← | MIXER CHAIN STEP ZS3 | (the screen's actions) | ⋯ ALT | TEMPO | ● ■ ▶ | ≡ ⓘ
//
// ← is BACK (shown when there is a screen to go back to); the panel switches show their screen and
// on it the second one (zyn.panelSwitch: Tk's custom switch rule, as the keypad's MIX and CTRL keys);
// ⋯ the screen's options (MENU, the OPT key); ALT, TEMPO (the METRO key) and the transport send the
// keypad keys' CUIAs, so the screens' own handling of them (pattern editor, audio player, widgets)
// is the same; ≡ the main menu, ⓘ the screen's help. The context area has the screen's own actions
// (zyn.barActions: what the kit's knob pushes, F keys and bold presses do there, docs/qt-daw-actions.md).
// Narrow windows (or screen scaling) shrink the buttons, then leave out the less needed ones
// (prio): those go into the context area, under its MORE button when it is full.
import QtQuick

Item {
    id: frame

    // Main.qml's window (LayoutKeypad.qml)
    property var shell

    readonly property real screensLeft: 0
    readonly property real screensTop: topBar.height
    readonly property real screensRight: 0
    readonly property real screensBottom: bar.height + Theme.barTopGap

    TopBar {
        id: topBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: zyn.topBarShown ? (Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight) : 0
        visible: zyn.topBarShown
        barStart: 0
        frameColor: frame.shell.frameColor
        title: zyn.currentList ? zyn.currentList.title : frame.shell.screenTitle(zyn.currentScreen)
    }

    DawBar {
        id: bar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Theme.barHeight
    }
}
