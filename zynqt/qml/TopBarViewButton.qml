// The top bar's view buttons, for every theme's TopBar (shared; a theme may override it with
// +<theme>/TopBarViewButton.qml): at the left, in front of the title, the shown screen's
// view_button() (zyn.barActions.viewButtons, zynqt/bar_actions.py: chain control's chain pane
// toggle and its widget ⇄ controllers switch; only in the daw layout). None: no width, the title
// starts where it did. The bar places it in its title area (left, top, bottom: areaHeight); each
// button takes the finger size (Theme.fingerPx) wide and as much of the area's height, the bar's
// button plate (BarButton) with the glyph of what a tap switches to, lit: a part that is shown.
import QtQuick

Item {
    id: vb

    // the height of the bar's title area (the buttons are centred in it)
    property real areaHeight: height
    readonly property var buttons: {
        const ba = zyn.barActions
        if (!ba)
            return []
        if (ba.viewButtons !== undefined)
            return ba.viewButtons
        // (a BarActions with one button: older fakes)
        return ba.viewButton && ba.viewButton.id ? [ba.viewButton] : []
    }
    // the first one
    readonly property var button: buttons.length ? buttons[0] : ({})
    readonly property bool shown: buttons.length > 0
    // (a property set by a test or the playground: tapped, it calls this instead)
    property var trigger: function (id) { zyn.barActions.triggerView(id) }
    readonly property real buttonWidth: Math.max(Theme.fingerMinPx, Math.min(Theme.fingerPx, Math.round(areaHeight * 1.25)))
    readonly property real gap: Math.max(2, Math.round(areaHeight * 0.08))

    objectName: "topBarViewButton"
    width: shown ? buttons.length * buttonWidth + (buttons.length - 1) * gap : 0
    visible: shown

    Row {
        anchors.verticalCenter: parent.verticalCenter
        spacing: vb.gap
        Repeater {
            model: vb.buttons
            BarButton {
                required property var modelData
                required property int index
                // the widget switch keeps the name tests know; the others by their id
                objectName: viewId === "view" || viewId === "" ? "topBarViewPlate" : "topBarViewPlate_" + viewId
                readonly property string viewId: modelData.id || ""
                width: vb.buttonWidth
                height: Math.min(vb.areaHeight - 2 * Math.max(1, Math.round(vb.areaHeight * 0.06)), Theme.fingerPx)
                glyph: modelData.glyph || ""
                label: modelData.label || ""
                glyphScale: 0.55
                lit: !!modelData.lit
                active: modelData.active !== false
                onTapped: vb.trigger(viewId)
            }
        }
    }
}
