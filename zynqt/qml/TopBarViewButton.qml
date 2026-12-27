// The top bar's view buttons, for every theme's TopBar (shared; a theme may override it with
// +<theme>/TopBarViewButton.qml): at the left, in front of the title, the shown screen's
// view_button() (zyn.barActions.viewButtons, zynqt/bar_actions.py: chain control's chain pane
// toggle and its widget ⇄ controllers switch; only in the daw layout). None: no width, the title
// starts where it did. The bar places it in its title area (left, top, bottom: areaHeight); each
// button takes the finger size (Theme.fingerPx) wide and as much of the area's height, the bar's
// button plate (BarButton) with the glyph of what a tap switches to, lit: a part that is shown.
// In the daw layout the back button comes first (2026-12-18: moved here from the bottom bar, room
// there): BACK S, long press BACK B (the root), grey and inactive without a history.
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
    // the daw layout's back button (the bar's ← before)
    readonly property bool backShown: Theme.layoutMode === "daw"
    readonly property int count: buttons.length + (backShown ? 1 : 0)
    readonly property bool shown: count > 0
    // (a property set by a test or the playground: tapped, it calls this instead)
    property var trigger: function (id, held) { zyn.barActions.triggerView(id, !!held) }
    readonly property real buttonWidth: Math.max(Theme.fingerMinPx, Math.min(Theme.fingerPx, Math.round(areaHeight * 1.25)))
    readonly property real gap: Math.max(2, Math.round(areaHeight * 0.08))

    objectName: "topBarViewButton"
    width: shown ? count * buttonWidth + (count - 1) * gap : 0
    visible: shown

    Row {
        anchors.verticalCenter: parent.verticalCenter
        spacing: vb.gap
        BarButton {
            objectName: "topBarBack"
            visible: vb.backShown
            width: vb.buttonWidth
            height: Math.min(vb.areaHeight - 2 * Math.max(1, Math.round(vb.areaHeight * 0.06)), Theme.fingerPx)
            key: 12          // BACK's plate and LED
            glyph: ""
            glyphScale: 0.55
            neutral: !zyn.canGoBack
            active: !!zyn.canGoBack
            onTapped: zyn.barPress("back", false)
            onHeld: zyn.barPress("back", true)
        }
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
                onTapped: vb.trigger(viewId, false)
                // (a long press: the button's hold, e.g. the ease-mpe toggle's modes)
                onHeld: if (modelData.hold) vb.trigger(viewId, true)
            }
        }
    }
}
