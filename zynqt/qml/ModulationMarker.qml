// The modulation indicator of a controller cell (docs/modulation.md "UX"), over any theme's cell:
// a strip along the cell's bottom edge when the controller has modulation bindings (the track
// dim), the part between the base (ctrl.fraction, what the cell shows) and the effective value
// (ctrl.modFraction, polled at chain control's 50 ms tick) in controlGridModulation, and a marker
// at the effective value. No input (touch goes to the cell). Fills its parent.
import QtQuick

Item {
    id: root
    property var ctrl: null           // a ControllerProxy (modBound, modFraction, fraction)
    readonly property bool bound: ctrl !== null && ctrl.modBound === true
    readonly property real eff: bound ? ctrl.modFraction : -1
    readonly property real base: bound ? ctrl.fraction : 0
    readonly property int pad: Math.max(2, Math.round(Math.min(width, height) * 0.05))
    readonly property int thick: Math.max(3, Math.round(Math.min(width, height) * 0.05))
    readonly property real span: width - 2 * pad

    anchors.fill: parent
    visible: bound
    enabled: false

    Rectangle {
        id: track
        x: root.pad
        y: root.height - root.thick - 1
        width: root.span
        height: root.thick
        color: Theme.controlGridModulation
        opacity: 0.3
    }
    Rectangle {
        visible: root.eff >= 0
        x: root.pad + root.span * Math.min(root.base, root.eff)
        y: track.y
        width: Math.max(1, root.span * Math.abs(root.eff - root.base))
        height: root.thick
        color: Theme.controlGridModulation
        opacity: 0.6
    }
    Rectangle {
        visible: root.eff >= 0
        width: Math.max(5, root.thick * 2)
        height: Math.min(root.height / 2, root.thick * 3)
        x: root.pad + root.span * root.eff - width / 2
        y: root.height - height
        radius: width / 3
        color: Theme.controlGridModulation
    }
}
