// Touch on a cell of chain control's Grid layouts (GridPages, docs/qt-grid-layout.md),
// as ControlCellTouch with the place across a wide cell (an envelope: the stage under the
// finger): drag up / down changes it like an encoder (one step per 8 px; the active row stays),
// a tap selects its row (and switches a toggle, presses a trigger, steps a list, opens a file
// controller's file selector; while MIDI learning: learns it), a momentary pad is held while
// pressed, a long press selects its row and
// opens the controller's options, the wheel nudges it. Fills its parent.
import QtQuick

Item {
    id: touch
    property var ctrl: null           // GridPagesCellProxy
    readonly property bool valid: ctrl !== null && ctrl.valid
    readonly property bool active: ctrl !== null && ctrl.active

    anchors.fill: parent

    function dx(x) { return width > 0 ? Math.max(0, Math.min(0.999, x / width)) : 0 }

    DragHandler {
        target: null
        enabled: touch.active && touch.ctrl.enabled
        xAxis.enabled: Theme.uiSideways
        yAxis.enabled: !Theme.uiSideways
        property real lastY: 0
        property real startX: 0
        onActiveChanged: {
            lastY = 0
            if (active) {
                startX = touch.dx(centroid.pressPosition.x)
                touch.ctrl.touchedAt(startX)
            }
        }
        onTranslationChanged: {
            const steps = Math.trunc((lastY - Theme.localDrag(touch, centroid).y) / 8)
            if (steps !== 0) {
                touch.ctrl.nudgeAt(steps, startX)
                lastY -= steps * 8
            }
        }
    }
    TapHandler {
        enabled: touch.valid
        // a momentary controller (a pad) is held while pressed: its press on touch down, its
        // release on touch up (or when a drag takes the point over)
        onPressedChanged: touch.ctrl.pressAt(pressed, touch.dx(point.position.x))
        onTapped: (point) => touch.ctrl.tappedAt(touch.dx(point.position.x))
        onLongPressed: touch.ctrl.optionsAt(touch.dx(point.position.x))
    }
    WheelHandler {
        enabled: touch.active && touch.ctrl.enabled
        onWheel: event => touch.ctrl.nudgeAt(event.angleDelta.y > 0 ? 1 : -1, touch.dx(point.position.x))
    }
}
