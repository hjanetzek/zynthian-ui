// The top bar's view button, for every theme's TopBar (shared; a theme may override it with
// +<theme>/TopBarViewButton.qml): at the left, in front of the title, the shown screen's
// view_button() (zyn.barActions.viewButton, zynqt/bar_actions.py: chain control's widget ⇄
// controllers switch; only in the daw layout). None: no width, the title starts where it did.
// The bar places it in its title area (left, top, bottom: areaHeight); it takes the finger size
// (Theme.fingerPx) wide and as much of the area's height, the bar's button plate (BarButton) with
// the glyph of what a tap switches to.
import QtQuick

Item {
    id: vb

    // the height of the bar's title area (the button is centred in it)
    property real areaHeight: height
    readonly property var button: zyn.barActions ? zyn.barActions.viewButton : ({})
    readonly property bool shown: !!button && button.id !== undefined && button.id !== ""
    // (a property set by a test or the playground: tapped, it calls this instead)
    property var trigger: function () { zyn.barActions.triggerView() }

    objectName: "topBarViewButton"
    width: shown ? Math.max(Theme.fingerMinPx, Math.min(Theme.fingerPx, Math.round(areaHeight * 1.25))) : 0
    visible: shown

    BarButton {
        id: plate
        objectName: "topBarViewPlate"
        anchors.verticalCenter: parent.verticalCenter
        width: parent.width
        height: Math.min(vb.areaHeight - 2 * Math.max(1, Math.round(vb.areaHeight * 0.06)), Theme.fingerPx)
        glyph: vb.shown ? (vb.button.glyph || "") : ""
        label: vb.shown ? (vb.button.label || "") : ""
        glyphScale: 0.55
        lit: vb.shown && !!vb.button.lit
        active: !vb.shown || vb.button.active !== false
        onTapped: vb.trigger()
    }
}
