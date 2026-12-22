pragma Singleton
// The feel of the views that scroll by whole items (SnapAxis: the mixer's strips, the launcher's
// pads) in one place: the defaults, tuned in the theme playground (desktop/theme_playground.sh,
// docs/desktop.md; its "Copy params" prints them in this form). Lengths in item pixels (the
// screen's logical pixels / screen scaling), times in ms, speeds in px/ms.
import QtQuick

QtObject {
    // A drag starts after startDistanceMm on the screen (pixelsPerMm: Main.qml binds it to the
    // screen's; at least Qt's start drag distance), then keeps to the axis it started along when
    // it is within lockAngle degrees of it (0: never locks); between, both axes (diagonal)
    property real startDistanceMm: 2.5
    property real pixelsPerMm: 6
    readonly property real startDistance: Math.max(4, Math.min(Qt.styleHints.startDragDistance,
                                                               12), startDistanceMm * pixelsPerMm / Theme.uiScale)
    property bool axisLock: true
    property real lockAngle: 30

    // The snap after a slow drag (and the glide of the controllers' moves): duration and curve.
    // "matched" starts with the content's speed at the release and ends at rest (a cubic Hermite
    // curve: no jolt where the finger lets go); the others are easing curves from rest
    property int snapMs: 180
    property string snapCurve: "matched"     // matched, outcubic, outquad, outexpo, linear
    // A slow drag moves on to the next item once it has gone this part of one (0.5: the nearest)
    property real snapFraction: 0.35

    // Flicks: faster than flickSpeed at the release the content glides on, slowing down by
    // flickDecel (px/ms²) to the item it reaches (at most maxFlickItems on; 0: no limit), in at
    // most flickMaxMs; the release speed comes from the last velocityWindowMs of the drag, 0
    // when the finger rested holdMs before letting go
    property real flickSpeed: 0.35
    property real flickDecel: 0.004
    property int maxFlickItems: 4
    property int flickMaxMs: 450
    property int velocityWindowMs: 80
    property int holdMs: 70
    // Tests: the finger's time in ms (their events' fake clock) instead of Date.now(), so the
    // release speed doesn't depend on how fast the machine runs the test (-1: real time)
    property real clockOverride: -1

    // At the ends: how far past them (a part of an item) the content follows the finger, with
    // resistance (0: stops at the ends)
    property real overshoot: 0.15
    property real overshootResistance: 0.35

    // Off: everything at once (as Admin > Animations off)
    property bool animate: true
    readonly property bool animated: animate && Theme.animationsEnabled

    // Which axes a drag of (dx, dy) moves: {x, y}
    function lockAxes(dx, dy) {
        if (!axisLock || lockAngle <= 0)
            return { x: true, y: true }
        const a = Math.atan2(Math.abs(dy), Math.abs(dx)) * 180 / Math.PI
        if (a <= lockAngle)
            return { x: true, y: false }
        if (a >= 90 - lockAngle)
            return { x: false, y: true }
        return { x: true, y: true }
    }
}
