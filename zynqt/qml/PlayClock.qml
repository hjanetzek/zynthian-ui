// A smooth play position between polls (the arranger's playhead; later the note view's): the
// position extrapolated every frame (or Theme.playheadFps times a second) from the last polled
// one (`polled`, at `rate` units per second, 0 while it doesn't move). A new poll value doesn't
// move it: the difference to the extrapolation fades out over `tau` ms, so it neither jumps nor
// drifts; a difference over max(1 unit, 150 ms) (start, locate) snaps. The extrapolation stops
// `maxAhead` ms after the last poll (a stalled sequencer). The pattern editor has the same clock
// with wrapping (PatternEditorView.qml).
import QtQuick

Item {
    id: clock
    property real polled: 0
    property real rate: 0
    property bool active: true          // the view is shown
    readonly property real pos: _pos

    property real tau: 150
    property real maxAhead: 160
    property real _pos: 0
    property real _basePos: 0
    property real _baseRate: 0
    property real _baseTime: 0
    property real _offset: 0
    property bool _settling: false
    readonly property bool _moving: active && rate > 0
    readonly property bool animating: _moving || _settling

    function _at(t) {
        const dt = Math.max(0, Math.min(t - _baseTime, maxAhead)) / 1000
        return _basePos + _baseRate * dt + _offset * Math.exp(-(t - _baseTime) / tau)
    }
    function sample() {
        const t = Date.now()
        if (!(active && rate > 0)) {
            const d = _baseRate > 0 ? _at(t) - polled : 0
            _basePos = polled; _baseRate = 0; _baseTime = t
            _offset = Math.abs(d) <= 2 ? d : 0
            _settling = _offset !== 0
            tick()
            return
        }
        const e = _at(t) - polled
        _basePos = polled; _baseRate = rate; _baseTime = t
        _offset = Math.abs(e) <= Math.max(1, 0.15 * rate) ? e : 0
    }
    function tick() {
        const t = Date.now()
        if (_settling && t - _baseTime > 5 * tau) {
            _settling = false
            _offset = 0
        }
        _pos = _at(t)
    }
    onPolledChanged: sample()
    onRateChanged: sample()
    onActiveChanged: sample()
    Component.onCompleted: sample()

    FrameAnimation {
        running: clock.animating && Theme.playheadFps <= 0
        onTriggered: clock.tick()
    }
    Timer {
        running: clock.animating && Theme.playheadFps > 0
        interval: Math.max(10, Math.round(1000 / Math.max(1, Theme.playheadFps)))
        repeat: true
        onTriggered: clock.tick()
    }
}
