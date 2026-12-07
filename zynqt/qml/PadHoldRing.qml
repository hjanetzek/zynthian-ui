// A launcher pad's long press feedback (LauncherPad.qml): while the pad is held, an outline and a
// strip along its bottom fill up to the long press threshold, so it's clear when the press is
// long enough (it then opens the pad's sheet or editor and won't start / stop the pad). Hidden for
// quick taps (the first 20 %). Themes may override this file.
import QtQuick

Item {
    id: ring

    property bool active: false
    property real duration: 500      // ms: the TapHandler's longPressThreshold
    property color color: Theme.text   // apart from the selection outline (Theme.select)
    property real progress: 0

    visible: active && progress > 0.2
    NumberAnimation on progress {
        running: ring.active
        from: 0
        to: 1
        duration: ring.duration
    }
    onActiveChanged: if (!active) progress = 0

    readonly property real lineWidth: Math.max(2, Math.round(Math.min(width, height) * 0.05))

    Rectangle {
        anchors.fill: parent
        color: "transparent"
        border.width: ring.lineWidth
        border.color: ring.color
        opacity: ring.progress
    }
    Rectangle {
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        width: parent.width * ring.progress
        height: ring.lineWidth * 2
        color: ring.color
    }
}
