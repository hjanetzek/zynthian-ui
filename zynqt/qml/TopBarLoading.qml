// The top bar's loading indicator, for every theme's TopBar (shared; a theme places it): what the
// engines still load after they started (zyn.loading, engine.get_loading: norns starting
// SuperCollider, loading a script), as a turning arc and the text, without blocking the UI (the busy
// overlay covers what the UI waits for). Hidden: no width, the title keeps its room.
import QtQuick

Item {
    id: ld

    // the height of the bar's title area
    property real areaHeight: height
    readonly property string text: zyn.loading
    readonly property bool shown: text !== ""

    objectName: "topBarLoading"
    width: shown ? Math.min(spinner.width + label.implicitWidth + gap * 3, maxWidth) : 0
    visible: shown
    property real maxWidth: 300
    readonly property real gap: Math.round(areaHeight * 0.18)

    Canvas {
        id: spinner
        anchors.left: parent.left
        anchors.leftMargin: ld.gap
        anchors.verticalCenter: parent.verticalCenter
        width: Math.round(ld.areaHeight * 0.5)
        height: width
        onPaint: {
            var ctx = getContext("2d")
            ctx.reset()
            ctx.lineWidth = Math.max(2, width * 0.14)
            ctx.strokeStyle = Theme.barLit
            ctx.beginPath()
            ctx.arc(width / 2, height / 2, width / 2 - ctx.lineWidth, 0, Math.PI * 1.4)
            ctx.stroke()
        }
        RotationAnimator on rotation {
            running: ld.shown
            from: 0; to: 360; duration: 1000
            loops: Animation.Infinite
        }
    }
    Text {
        id: label
        anchors.left: spinner.right
        anchors.leftMargin: ld.gap
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: ld.text
        elide: Text.ElideRight
        color: Theme.textOff
        font.family: Theme.textFamily
        font.pixelSize: Math.round(ld.areaHeight * 0.36)
    }
}
