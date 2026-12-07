// One axis of a view that rests on whole items (the mixer's strips, the launcher's pad rows; Tk's
// left chain / top phrase): offset is the first item shown at rest, in [0, maxOffset]. A drag
// moves the content freely in pixels (delta beyond offset * step, clamped to the ends); when it
// ends, the content glides on with the drag's speed (a flick) and settles on the nearest whole
// item, animated (snapMs; at once without animations, Admin > Animations), then offset is that
// item and delta 0. Moves by the controllers (the selection following encoders, keys, CUIAs; the
// wheel) go the same way: moveTo() / stepBy() glide to the item with the snap's animation, a new
// target restarting it from where the content is (fast encoder steps never lag behind). Views
// place their content at position (pixels from the first item) and read target (where the
// content is heading: offset at rest) for decisions such as following the selection.
import QtQuick

QtObject {
    id: axis

    property int offset: 0
    property int maxOffset: 0
    property real step: 1
    property real delta: 0
    readonly property real position: offset * step + delta
    readonly property bool dragging: _dragging
    readonly property bool busy: _dragging || anim.running
    // the item the content rests on or is heading to
    readonly property int target: anim.running ? _target : offset
    // the snap after a slow drag; a flick takes up to flickMs
    property int snapMs: Theme.animationsEnabled ? 120 : 0
    property int flickMs: Theme.animationsEnabled ? 300 : 0
    // how far a flick carries on: the release speed (px/ms) x this (ms)
    property real flickCarry: 250
    // slower than this (px/ms) at the release, or no movement for holdMs before it: no flick
    property real flickSpeed: 0.3
    property int holdMs: 80

    property bool _dragging: false
    property real _start: 0
    property real _lastD: 0
    property real _lastT: 0
    property real _v: 0
    property int _target: 0

    function clampIndex(i) { return Math.max(0, Math.min(maxOffset, i)) }
    function setPosition(p) {
        delta = Math.max(0, Math.min(maxOffset * step, p)) - offset * step
    }
    function begin() {
        anim.stop()
        _dragging = true
        _start = position
        _v = 0
        _lastD = 0
        _lastT = Date.now()
    }
    // d: the finger's travel since begin() (the content moves the other way)
    function move(d) {
        if (!_dragging)
            return
        const t = Date.now()
        if (t > _lastT) {
            _v = 0.6 * (d - _lastD) / (t - _lastT) + 0.4 * _v
            _lastD = d
            _lastT = t
        }
        setPosition(_start - d)
    }
    function end() {
        if (!_dragging)
            return
        _dragging = false
        const v = Date.now() - _lastT > holdMs ? 0 : _v
        const flick = Math.abs(v) >= flickSpeed
        const target = clampIndex(Math.round((position - (flick ? v * flickCarry : 0)) / step))
        snapTo(target, flick ? flickMs : snapMs)
    }
    function snapTo(index, ms) {
        anim.stop()
        index = clampIndex(index)
        _target = index
        const to = index * step - offset * step
        if (ms <= 0 || Math.abs(to - delta) < 0.5) {
            delta = to
            settle()
            return
        }
        anim.duration = ms
        anim.easing.type = ms > snapMs ? Easing.OutQuad : Easing.OutCubic
        anim.to = to
        anim.start()
    }
    // At rest on the nearest whole item: offset from the position, delta 0
    function settle() {
        anim.stop()
        _dragging = false
        const i = clampIndex(Math.round(position / Math.max(1, step)))
        delta = 0
        offset = i
    }
    // The controllers: to item index (the selection following), n items on (the wheel), glided
    // with the snap's animation from wherever the content is; ignored during a drag
    function moveTo(index) {
        if (_dragging)
            return
        index = clampIndex(index)
        if (index !== target || delta !== 0)
            snapTo(index, snapMs)
    }
    function stepBy(n) {
        moveTo(target + n)
    }

    property NumberAnimation anim: NumberAnimation {
        target: axis
        property: "delta"
        onFinished: axis.settle()
    }
    // Another item size: back to rest (the pixels of a drag mean nothing at the new size)
    onStepChanged: if (delta !== 0 || anim.running) settle()
}
