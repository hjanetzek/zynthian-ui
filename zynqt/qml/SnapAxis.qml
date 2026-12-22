// One axis of a view that rests on whole items (the mixer's strips, the launcher's pad rows; Tk's
// left chain / top phrase): offset is the first item shown at rest, in [0, maxOffset]. A drag
// moves the content freely in pixels (delta beyond offset * step; a little past the ends with
// resistance, SnapParams.overshoot); when it ends, the content glides on with the drag's speed (a
// flick, slowing down evenly) or snaps (a slow drag: to the next item once past
// SnapParams.snapFraction of one), and comes to rest on a whole item; then offset is that item and
// delta 0. The glide starts with the content's speed at the release ("matched" curve) so there is
// no jolt where the finger lets go. Moves by the controllers (the selection following encoders,
// keys, CUIAs; the wheel) go the same way: moveTo() / stepBy(), a new target restarting the glide
// from where the content is and how fast it moves (fast encoder steps never lag behind). Views
// place their content at position and read target (where the content is heading: offset at
// rest). All feel parameters: SnapParams.qml.
import QtQuick

QtObject {
    id: axis

    property int offset: 0
    property int maxOffset: 0
    property real step: 1
    property real delta: 0
    readonly property real position: offset * step + delta
    readonly property bool dragging: _dragging
    readonly property bool busy: _dragging || glide.running
    // the item the content rests on or is heading to
    readonly property int target: glide.running ? _target : offset

    property bool _dragging: false
    property real _start: 0
    property var _samples: []          // [time ms, finger travel] of the last velocityWindowMs
    property int _target: 0
    // the glide: from position _from with speed _v0 (px/ms) to _to in _ms along _curve
    property real _from: 0
    property real _to: 0
    property real _v0: 0
    property real _ms: 1
    property real _t0: 0
    property string _curve: "matched"

    // The finger's time (ms): real time, or the tests' event clock (SnapParams.clockOverride)
    function _now() { return SnapParams.clockOverride >= 0 ? SnapParams.clockOverride : Date.now() }
    function clampIndex(i) { return Math.max(0, Math.min(maxOffset, i)) }
    // The position for a finger at p: past the ends with resistance, at most overshoot of an item
    function _bounded(p) {
        const max = maxOffset * step
        const room = SnapParams.overshoot * step
        if (p < 0)
            return -Math.min(room, -p * SnapParams.overshootResistance)
        if (p > max)
            return max + Math.min(room, (p - max) * SnapParams.overshootResistance)
        return p
    }
    function setPosition(p) {
        delta = p - offset * step
    }
    function begin() {
        // a drag caught during a glide goes on from where the content is
        glide.running = false
        _dragging = true
        _start = position
        _samples = [[_now(), 0]]
    }
    // d: the finger's travel since begin() (the content moves the other way)
    function move(d) {
        if (!_dragging)
            return
        const t = _now()
        const s = _samples.filter(x => t - x[0] <= SnapParams.velocityWindowMs)
        s.push([t, d])
        _samples = s
        setPosition(_bounded(_start - d))
    }
    // The content's speed at the release (px/ms, in content direction): over the last
    // velocityWindowMs; 0 when the finger rested holdMs before letting go
    function _releaseSpeed() {
        const s = _samples
        if (s.length < 2 || _now() - s[s.length - 1][0] > SnapParams.holdMs)
            return 0
        const a = s[0], b = s[s.length - 1]
        return b[0] > a[0] ? -(b[1] - a[1]) / (b[0] - a[0]) : 0
    }
    function end() {
        if (!_dragging)
            return
        _dragging = false
        const v = _releaseSpeed()
        const p = position
        let index
        let ms = SnapParams.snapMs
        if (Math.abs(v) >= SnapParams.flickSpeed) {
            // a flick: on to where an even slowing down would stop, a whole item, a limited number on
            const stop = p + Math.sign(v) * v * v / (2 * SnapParams.flickDecel)
            index = Math.round(stop / step)
            const from = Math.round(_start / step)
            if (SnapParams.maxFlickItems > 0)
                index = Math.max(from - SnapParams.maxFlickItems, Math.min(from + SnapParams.maxFlickItems, index))
            // as long as an even slowing down from the release speed takes for that distance
            const dist = Math.abs(clampIndex(index) * step - p)
            ms = Math.max(SnapParams.snapMs, Math.min(SnapParams.flickMaxMs, 2 * dist / Math.abs(v)))
        } else {
            // slow: on to the next item past snapFraction of it, in the drag's direction
            const f = p / step
            const moved = p - _start
            if (moved > 0)
                index = Math.floor(f) + (f - Math.floor(f) >= SnapParams.snapFraction ? 1 : 0)
            else if (moved < 0)
                index = Math.ceil(f) - (Math.ceil(f) - f >= SnapParams.snapFraction ? 1 : 0)
            else
                index = Math.round(f)
        }
        _glideTo(clampIndex(index), ms, v)
    }
    // The glide to item index in ms, starting with speed v (px/ms)
    function _glideTo(index, ms, v) {
        _target = index
        const to = index * step
        if (!SnapParams.animated || ms <= 0 || (Math.abs(to - position) < 0.5 && Math.abs(v) < 0.01)) {
            glide.running = false
            delta = to - offset * step
            settle()
            return
        }
        // a speed away from the item would swing far past the start: from rest then
        _v0 = (to - position) * v < 0 ? 0 : v
        _from = position
        _to = to
        _ms = ms
        _curve = SnapParams.snapCurve
        _t0 = Date.now()
        glide.running = true
    }
    // The position along the glide at time t (ms since its start)
    function _at(t) {
        const u = Math.max(0, Math.min(1, t / _ms))
        const d = _to - _from
        switch (_curve) {
        case "linear": return _from + d * u
        case "outquad": return _from + d * (1 - (1 - u) * (1 - u))
        case "outcubic": return _from + d * (1 - Math.pow(1 - u, 3))
        case "outexpo": return _from + d * (u >= 1 ? 1 : 1 - Math.pow(2, -10 * u))
        }
        // matched: the cubic Hermite curve from (_from, speed _v0) to (_to, at rest); a start
        // speed more than 3 x the average would overshoot: capped there
        const v0 = Math.sign(_v0) * Math.min(Math.abs(_v0), 3 * Math.abs(d) / _ms)
        const h10 = u * u * u - 2 * u * u + u, h01 = -2 * u * u * u + 3 * u * u
        return _from + h10 * _ms * v0 + h01 * d
    }
    // The content's speed now (px/ms; 0 at rest)
    function _speed() {
        if (!glide.running)
            return 0
        const t = Date.now() - _t0
        return _at(t + 1) - _at(t)
    }
    // At rest on the nearest whole item: offset from the position, delta 0
    function settle() {
        glide.running = false
        _dragging = false
        const i = clampIndex(Math.round(position / Math.max(1, step)))
        delta = 0
        offset = i
    }
    // The controllers: to item index (the selection following), n items on (the wheel), glided
    // from wherever the content is, with its speed; ignored during a drag
    function moveTo(index) {
        if (_dragging)
            return
        index = clampIndex(index)
        if (index !== target || delta !== 0)
            _glideTo(index, SnapParams.snapMs, _speed())
    }
    function stepBy(n) {
        moveTo(target + n)
    }

    property FrameAnimation glide: FrameAnimation {
        onTriggered: {
            const t = Date.now() - axis._t0
            axis.setPosition(axis._at(t))
            if (t >= axis._ms)
                axis.settle()
        }
    }
    // Another item size: back to rest (the pixels of a drag mean nothing at the new size)
    onStepChanged: if (delta !== 0 || glide.running) settle()
}
