// The pattern editor's grid as zynthian_gui_pated_notes draws it, for every theme (shared: layout,
// content and touch; the colours are tokens, tk's as Tk's): the piano roll on the left (9 % of
// the width), the grid (row bands gridRow / gridRowDark, tk none; row lines gridRowLine, the
// tonic's gridRowLineTonic; step lines gridBar / gridBeat / gridStep), notes (noteHue >= 0: that
// hue, lighter with velocity, framed noteFrame; tk -1: grey by velocity, selected blue, the moving
// copy green, as Tk; selected notes framed in the text colour, the others dimmed while selecting),
// the cursor and the kit's block in the selection colour
// (the block filled selectionFill); below: the velocity bar (yellow) and the play ruler (beat
// numbers, step ticks, the playhead marker); the playhead line with its tail moves smoothly over
// the grid (PatternPlayhead, the clock below). Cell sizes from 16 x 16 cells plus the zoom (knob 1,
// pinch). Tap toggles a note, a bold press edits it (the knobs, title bar; the daw layout: the note
// edit overlay, PatternNoteEdit), drag scrolls; select mode: drags add / remove rectangles of notes,
// taps toggle one (docs/qt-daw-actions.md). The toolbar (PatternTools) is the screen's.
import QtQuick

Rectangle {
    id: root

    readonly property var pe: zyn.patternEditor
    readonly property var rows: pe.rows
    readonly property int nRows: rows.length
    readonly property int steps: Math.max(1, pe.steps)
    readonly property var cursor: pe.cursorCell
    readonly property int playheadHeight: 12

    // zynthian_gui_pated_base geometry
    readonly property int gridWidth: Math.floor(width * 0.91)
    readonly property int keyWidth: width - gridWidth
    // Note lanes (Lanes mode): their area under the play ruler, the grid shorter by it
    readonly property int laneHeight: pe.lanesMode && !pe.ccMode ? Math.max(96, Math.round(height * 0.32)) : 0
    readonly property int gridHeight: height - playheadHeight - laneHeight
    readonly property int baseRowHeight: Math.floor(gridHeight / 16)
    readonly property int baseStepWidth: Math.floor(gridWidth / Math.min(16, steps))
    readonly property int maxRowHeight: Math.floor(gridHeight / 6)
    readonly property int minRowHeight: Math.floor(gridHeight / Math.min(36, Math.max(6, nRows)))
    readonly property int maxStepWidth: Math.floor(gridWidth / 8)
    readonly property int minStepWidth: Math.floor(gridWidth / Math.min(64, Math.max(8, steps)))
    readonly property int rowHeight: Math.max(minRowHeight, Math.min(maxRowHeight, baseRowHeight + pe.zoomValue))
    readonly property int stepWidth: Math.max(minStepWidth, Math.min(maxStepWidth, baseStepWidth + pe.zoomValue))
    readonly property int selectThickness: 1 + Math.floor(width / 500)
    readonly property int gridFont: Math.min(20, Math.floor(rowHeight / 2))
    // Rows shown (Tk's view_rows, for the cursor row of the next pattern loaded)
    readonly property int viewRows: Math.max(1, Math.floor(gridHeight / rowHeight))
    onViewRowsChanged: if (height > 0) pe.setViewRows(viewRows)

    function reportZoomLimits() {
        if (gridWidth > 0 && gridHeight > 0) {
            pe.setGridHeight(gridHeight)
            pe.setZoomLimits(Math.min(minRowHeight - baseRowHeight, minStepWidth - baseStepWidth),
                             Math.max(maxRowHeight - baseRowHeight, maxStepWidth - baseStepWidth))
        }
    }
    onMinRowHeightChanged: Qt.callLater(reportZoomLimits)
    onMinStepWidthChanged: Qt.callLater(reportZoomLimits)
    onBaseStepWidthChanged: Qt.callLater(reportZoomLimits)
    onGridHeightChanged: Qt.callLater(reportZoomLimits)

    function rowY(row) { return (nRows - 1 - row) * rowHeight }
    function grey(v) {
        const c = Math.min(255, v + 70) / 255
        return Qt.rgba(c, c, c, 1)
    }

    // Keep the cursor in view (select_cell: set_step_offset / set_keymap_offset); not while the view
    // goes where the model asked (followTimer: it shows the cursor's window)
    function showCursor() {
        if (followTimer.running)
            return
        const y = rowY(cursor[1])
        if (y < grid.contentY)
            grid.contentY = Math.max(0, y)
        else if (y + rowHeight > grid.contentY + grid.height)
            grid.contentY = Math.min(grid.contentHeight - grid.height, y + rowHeight - grid.height)
        const x = cursor[0] * stepWidth
        if (x < grid.contentX)
            grid.contentX = Math.max(0, x)
        else if (x + stepWidth > grid.contentX + grid.width)
            grid.contentX = Math.max(0, Math.min(grid.contentWidth - grid.width, x + stepWidth - grid.width))
    }
    onCursorChanged: Qt.callLater(showCursor)
    // Zoom keeps the bottom row and the left step (Tk: keymap_offset, step_offset)
    property real lastRowHeight: rowHeight
    property real lastStepWidth: stepWidth
    onRowHeightChanged: {
        Qt.callLater(reportView)
        // Not while the screen gets its size (the bindings start from 0): showRefRow places it;
        // a pinch places the grid itself (under the fingers)
        if (lastRowHeight <= 0 || grid.height <= 0 || pinch.active) {
            lastRowHeight = rowHeight
            return
        }
        const bottom = (grid.contentHeight - grid.contentY - grid.height) / lastRowHeight
        lastRowHeight = rowHeight
        Qt.callLater(() => {
            grid.contentY = Math.max(0, Math.min(grid.contentHeight - grid.height,
                                                 grid.contentHeight - grid.height - bottom * rowHeight))
            showCursor()
        })
    }
    onStepWidthChanged: {
        Qt.callLater(reportView)
        const left = grid.contentX / lastStepWidth
        lastStepWidth = stepWidth
        if (pinch.active)
            return
        Qt.callLater(() => {
            grid.contentX = Math.max(0, Math.min(grid.contentWidth - grid.width, left * stepWidth))
            showCursor()
        })
    }
    Connections {
        target: root.pe
        function onPatternChanged() { Qt.callLater(root.showRefRow); coverTimer.restart() }
    }
    // A pattern loaded (or the screen created): once the grid has its size and showed the reference
    // row, the view covers the loop region, the notes and a controller's window (pe.coverView)
    Timer {
        id: coverTimer
        property int tries: 0
        interval: 60
        onTriggered: {
            if ((root.gridWidth <= 0 || grid.height <= 0) && ++tries < 20) {
                restart()
                return
            }
            tries = 0
            root.reportView()
            root.pe.coverView()
        }
    }
    // The view the model asks for (pe.viewRequested, docs/qt-pattern-loop.md "The view follows"): fit
    // (the loop region: the zoom that shows its steps) or follow (notes or the playhead outside the
    // view: zoomed out only if they don't fit), then scrolled there (followTimer: after the zoom's
    // own placing)
    Connections {
        target: root.pe
        function onViewRequested(first, count, low, rows, fit) {
            const stepsZoom = Math.floor(root.gridWidth / Math.max(1, count)) - root.baseStepWidth
            const rowsZoom = Math.floor(root.gridHeight / Math.max(1, rows)) - root.baseRowHeight
            if (fit)
                root.pe.setZoom(stepsZoom)
            else
                root.pe.setZoom(Math.min(root.pe.zoomValue, stepsZoom, rowsZoom))
            followTimer.first = first
            followTimer.low = low
            followTimer.restart()
        }
    }
    Timer {
        id: followTimer
        property int first: 0
        property int low: 0
        interval: 40
        onTriggered: {
            grid.contentX = Math.max(0, Math.min(grid.contentWidth - grid.width, first * root.stepWidth))
            grid.contentY = Math.max(0, Math.min(grid.contentHeight - grid.height,
                                                 grid.contentHeight - grid.height - low * root.rowHeight))
            root.reportView()
        }
    }
    // What the grid shows, for the model's following (pe.setVisibleCells)
    function reportView() {
        if (stepWidth <= 0 || rowHeight <= 0 || grid.width <= 0)
            return
        pe.setViewLimits(Math.floor(grid.width / Math.max(1, minStepWidth)), Math.floor(grid.height / Math.max(1, minRowHeight)))
        pe.setVisibleCells(Math.floor(grid.contentX / stepWidth + 0.01), Math.max(1, Math.floor(grid.width / stepWidth)),
                           Math.max(0, Math.round((grid.contentHeight - grid.contentY - grid.height) / rowHeight)),
                           Math.max(1, Math.floor(grid.height / rowHeight)))
    }
    // Tk (load_pattern, set_keymap_offset): the pattern's reference note as the bottom row, the
    // cursor in the middle of the view rows above it. Also when this screen is created: the
    // pattern was loaded before (the Loader creates the screen after the switch)
    function showRefRow() {
        grid.contentY = Math.max(0, Math.min(grid.contentHeight - grid.height,
                                             grid.contentHeight - grid.height - pe.refRow * rowHeight))
        showCursor()
    }
    Component.onCompleted: {
        if (height > 0) {
            pe.setViewRows(viewRows)
            if (gridHeight > 0)
                pe.setGridHeight(gridHeight)
        }
        Qt.callLater(showRefRow)
        coverTimer.restart()
    }

    color: Theme.background

    // Smooth playhead: the position (steps, with the fraction) extrapolated every frame (or
    // Theme.playheadFps times a second) from the last poll (pe.playPosition at pe.stepRate steps
    // per second, which is 0 while it doesn't move). A new poll value doesn't move the line: the
    // difference to the extrapolation (offset) fades out over `tau` ms, so it neither jumps nor
    // drifts. The extrapolation stops `maxAhead` ms after the last poll (a stalled sequencer), it
    // wraps at pe.playLength; a difference over max(1 step, 150 ms) (start, a jump) snaps. Not
    // moving (stopped, starting, paused) it stands at the polled position.
    QtObject {
        id: clock
        readonly property bool moving: root.visible && root.pe.playing && root.pe.stepRate > 0
        readonly property real len: Math.max(1, root.pe.playLength)
        // the first step played: the loop region's start while it loops (the wrap goes back there)
        readonly property real start: root.pe.playStart
        readonly property real tau: 150
        readonly property real maxAhead: 120
        property real pos: root.pe.playPosition
        property real basePos: 0
        property real baseRate: 0
        property real baseTime: 0
        property real offset: 0
        property bool settling: false       // a fading offset while not moving

        function wrap(p) { p = (p - start) % len; return start + (p < 0 ? p + len : p) }
        function unwrapped(t) {
            const dt = Math.max(0, Math.min(t - baseTime, maxAhead)) / 1000
            return basePos + baseRate * dt + offset * Math.exp(-(t - baseTime) / tau)
        }
        function sample() {
            const t = Date.now()
            const p = root.pe.playPosition
            // (not `moving`: its binding may not have seen this change yet)
            if (!(root.visible && root.pe.playing && root.pe.stepRate > 0)) {
                // stopped, starting or paused: stand at the polled position; from a moving line
                // (a pause) the extrapolation fades back instead of jumping
                let d = baseRate > 0 ? unwrapped(t) - p : 0
                d -= len * Math.round(d / len)
                basePos = p; baseRate = 0; baseTime = t
                offset = Math.abs(d) <= 2 ? d : 0
                settling = offset !== 0
                tick()
                return
            }
            let e = unwrapped(t) - p
            e -= len * Math.round(e / len)
            basePos = p; baseRate = root.pe.stepRate; baseTime = t
            offset = Math.abs(e) <= Math.max(1, 0.15 * baseRate) && Math.abs(e) < len / 2 ? e : 0
            // no tick() here: the frame driver moves the line (a poll would add a repaint)
        }
        function tick() {
            const t = Date.now()
            if (settling && t - baseTime > 5 * tau) {
                // settled: exactly at the polled position (a remainder of a wrapped offset would
                // otherwise leave the line at the pattern's end instead of at 0)
                settling = false
                offset = 0
            }
            pos = basePos < 0 ? basePos : wrap(unwrapped(t))
        }
        readonly property bool animate: moving || settling
    }
    Connections {
        target: root.pe
        function onPlayheadChanged() { clock.sample() }
    }
    FrameAnimation {
        running: clock.animate && Theme.playheadFps <= 0
        onTriggered: clock.tick()
    }
    Timer {
        running: clock.animate && Theme.playheadFps > 0
        interval: Math.max(10, Math.round(1000 / Math.max(1, Theme.playheadFps)))
        repeat: true
        onTriggered: clock.tick()
    }

    // Piano roll
    Item {
        id: keys
        visible: !root.pe.ccMode
        x: 0
        width: root.keyWidth
        height: root.gridHeight
        clip: true
        Column {
            y: -grid.contentY
            Repeater {
                model: root.nRows
                Item {
                    id: key
                    required property int index
                    readonly property int row: root.nRows - 1 - index
                    readonly property var k: root.rows[row]
                    width: root.keyWidth
                    height: root.rowHeight
                    Rectangle {
                        y: 1
                        width: parent.width
                        height: parent.height - 1
                        color: key.k.black ? Theme.patternKeyBlack : Theme.patternKeyWhite
                    }
                    Text {
                        x: 2
                        anchors.verticalCenter: parent.verticalCenter
                        visible: text !== ""
                        text: key.k.name
                        color: key.k.black ? Theme.patternKeyBlackText : Theme.patternKeyWhiteText
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.tkPx(root.gridFont)
                    }
                    TapHandler { onTapped: root.pe.playRow(key.row) }
                }
            }
        }
    }

    Flickable {
        id: grid
        visible: !root.pe.ccMode
        x: root.keyWidth
        width: root.gridWidth
        height: root.gridHeight
        contentWidth: root.steps * root.stepWidth
        contentHeight: Math.max(root.nRows * root.rowHeight, height)
        clip: true
        interactive: !root.pe.selectMode && !pinch.active
        boundsBehavior: Flickable.StopAtBounds
        flickDeceleration: 3000

        // The bottom row shown is the pattern's reference note (Tk's keymap_offset): kept
        // (only after the user scrolled: the programmatic centring would drift by rounding)
        onMovementEnded: refNoteTimer.restart()
        // the user's own scrolling: the view doesn't follow for a while
        onMovementStarted: root.pe.viewTouched()
        onContentXChanged: Qt.callLater(root.reportView)
        onContentYChanged: Qt.callLater(root.reportView)
        onWidthChanged: Qt.callLater(root.reportView)
        onHeightChanged: Qt.callLater(root.reportView)
        Timer {
            id: refNoteTimer
            interval: 300
            onTriggered: root.pe.setRefNote(Math.max(0, Math.round((grid.contentHeight - grid.contentY - grid.height) / root.rowHeight)))
        }
        PatternPinch {
            id: pinch
            grid: grid
            view: root
            // the bottom row kept as the reference note (as after a scroll); the user's zoom
            onActiveChanged: { root.pe.viewTouched(); if (!active) refNoteTimer.restart() }
        }

        Item {
            id: content
            width: grid.contentWidth
            height: grid.contentHeight
            readonly property real rowsTop: height - root.nRows * root.rowHeight

            // Row bands, black keys darker (themes with gridRow; tk none)
            Repeater {
                model: Theme.gridRow.a > 0 || Theme.gridRowDark.a > 0 ? root.nRows : 0
                Rectangle {
                    required property int index
                    y: content.rowsTop + root.rowY(index)
                    width: content.width
                    height: root.rowHeight
                    color: root.rows[index].black ? Theme.gridRowDark : Theme.gridRow
                }
            }
            // Row lines (GRID_LINE_STRONG on the tonic, else GRID_LINE_WEAK)
            Repeater {
                model: root.nRows
                Rectangle {
                    required property int index
                    y: content.rowsTop + root.rowY(index) + root.rowHeight
                    width: content.width
                    height: 1
                    color: root.pe && root.rows[index].note % 12 === root.pe.tonic ? Theme.gridRowLineTonic : Theme.gridRowLine
                }
            }
            // Step lines: bars white, beats grey, steps dark
            Repeater {
                model: root.steps + 1
                Rectangle {
                    required property int index
                    readonly property int spb: Math.max(1, root.pe.stepsPerBeat)
                    readonly property bool beat: index % spb === 0
                    readonly property bool bar: beat && (index / spb) % Math.max(1, root.pe.beatsPerBar) === 0
                    x: index * root.stepWidth
                    width: bar ? Theme.gridBarWidth : 1
                    height: content.height
                    color: bar ? Theme.gridBar : (beat ? Theme.gridBeat : Theme.gridStep)
                }
            }
            // Playhead tail (behind the notes; the line is above them, at the end)
            PatternPlayhead {
                height: content.height
                pos: root.pe.playing ? clock.pos : -1
                stepWidth: root.stepWidth
                steps: root.steps
                showLine: !Theme.playheadLineOnTop
            }
            Item {
                y: content.rowsTop
                width: content.width
                height: root.nRows * root.rowHeight
                Repeater {
                    model: root.pe.events
                    PatternNote {
                        stepWidth: root.stepWidth
                        rowHeight: root.rowHeight
                        nRows: root.nRows
                        // get_cell: no frame, 1 px inside the cell
                        x: Math.floor(modelData.step * root.stepWidth) + 1
                        y: root.rowY(modelData.row) + 1
                        width: Math.max(1, Math.floor(root.stepWidth * modelData.duration) - 1)
                        height: root.rowHeight - 1
                        readonly property bool tkNotes: Theme.noteHue < 0
                        radius: tkNotes ? 0 : 2
                        // selected: a frame in the text colour (it stands out on every note
                        // hue); while selecting, the others dimmed
                        border.width: modelData.selected ? root.selectThickness + 1 : (tkNotes ? 0 : 1)
                        border.color: modelData.selected ? Theme.text : Theme.noteFrame
                        opacity: (modelData.muted ? 0.35 : 1)
                                 * (root.pe.selectMode && root.pe.selectedCount > 0 && !modelData.selected ? 0.45 : 1)
                        readonly property int v: Math.min(255, modelData.velocity + 70)
                        fill: !tkNotes ? Qt.hsla(Theme.noteHue, 0.8, 0.25 + 0.45 * modelData.velocity / 127, 1)
                              : modelData.selected ? Qt.rgba(v / 510, v / 510, v / 255, 1) : root.grey(modelData.velocity)
                    }
                }
                Repeater {
                    model: root.pe.copyEvents
                    PatternNote {
                        stepWidth: root.stepWidth
                        rowHeight: root.rowHeight
                        nRows: root.nRows
                        x: Math.floor(modelData.step * root.stepWidth) + 1
                        y: root.rowY(modelData.row) + 1
                        width: Math.max(1, Math.floor(root.stepWidth * modelData.duration) - 1)
                        height: root.rowHeight - 1
                        readonly property bool tkNotes: Theme.noteHue < 0
                        radius: tkNotes ? 0 : 2
                        border.width: tkNotes ? 0 : 1
                        opacity: (modelData.muted ? 0.35 : 1) * (tkNotes ? 1 : 0.6)
                        readonly property int v: Math.min(255, modelData.velocity + 70)
                        fill: tkNotes ? Qt.rgba(v / 510, v / 255, v / 510, 1) : Theme.selectionFill
                    }
                }
                // Selected block (red frame)
                Rectangle {
                    readonly property var b: root.pe.copyEvents.length ? [] : root.pe.block
                    visible: b.length === 4
                    x: (b[0] || 0) * root.stepWidth
                    y: root.rowY(b[3] || 0)
                    width: ((b[2] || 0) - (b[0] || 0) + 1) * root.stepWidth
                    height: ((b[3] || 0) - (b[1] || 0) + 1) * root.rowHeight
                    color: Theme.selectionFill
                    border.color: Theme.selectionFrame
                    border.width: root.selectThickness
                }
                // Cursor: the note's extent (or one cell), red; hidden in the block mode
                Rectangle {
                    visible: !root.pe.selectMode
                    x: root.cursor[0] * root.stepWidth
                    y: root.rowY(root.cursor[1])
                    width: Math.max(1, Math.floor(root.stepWidth * root.pe.cursorDuration)) + 1
                    height: root.rowHeight + 1
                    color: "transparent"
                    border.color: Theme.select
                    border.width: root.selectThickness
                }
                // Select mode (docs/qt-daw-actions.md "Selecting notes"): a drag adds the notes
                // in its rectangle to the selection (pe.selectRemove: removes them), a tap
                // toggles a note, a long press edits (the note edit overlay in the daw layout);
                // with a copy, a tap pastes it there
                DragHandler {
                    id: rectDrag
                    enabled: root.pe.selectMode && !root.pe.hasCopy
                    target: null
                    dragThreshold: 4
                    property var start: null
                    property var end: null
                    function cell(p) {
                        return [Math.max(0, Math.min(root.steps - 1, Math.floor(p.x / root.stepWidth))),
                                Math.max(0, Math.min(root.nRows - 1, root.nRows - 1 - Math.floor(p.y / root.rowHeight)))]
                    }
                    onActiveChanged: {
                        if (active) {
                            start = cell(centroid.pressPosition)
                            end = cell(centroid.position)
                        } else if (start && end) {
                            root.pe.selectRect(start[0], start[1], end[0], end[1], root.pe.selectRemove)
                            start = null
                            end = null
                        }
                    }
                    onCentroidChanged: if (active && start) end = cell(centroid.position)
                }
                // The rectangle being dragged: the selection's colours adding, the record
                // colour removing (with its sign)
                Rectangle {
                    readonly property var s: rectDrag.start
                    readonly property var e: rectDrag.end
                    readonly property bool remove: root.pe.selectRemove
                    visible: rectDrag.active && s !== null && e !== null
                    x: s && e ? Math.min(s[0], e[0]) * root.stepWidth : 0
                    y: s && e ? root.rowY(Math.max(s[1], e[1])) : 0
                    width: s && e ? (Math.abs(e[0] - s[0]) + 1) * root.stepWidth : 0
                    height: s && e ? (Math.abs(e[1] - s[1]) + 1) * root.rowHeight : 0
                    color: remove ? Qt.rgba(Theme.buttonRecord.r, Theme.buttonRecord.g, Theme.buttonRecord.b, 0.25)
                                  : Theme.selectionFill
                    border.color: remove ? Theme.buttonRecord : Theme.selectionFrame
                    border.width: root.selectThickness + 1
                    Text {
                        x: 4
                        y: 2
                        text: parent.remove ? "−" : "+"
                        color: parent.border.color
                        font.bold: true
                        font.pixelSize: Math.max(12, Math.min(28, root.rowHeight))
                    }
                }
                TapHandler {
                    enabled: root.pe.selectMode
                    longPressThreshold: 0.8
                    function cell(p) {
                        return [Math.floor(p.x / root.stepWidth), root.nRows - 1 - Math.floor(p.y / root.rowHeight)]
                    }
                    onTapped: (eventPoint) => {
                        const c = cell(eventPoint.position)
                        if (root.pe.hasCopy)
                            root.pe.pasteAt(c[0], c[1])
                        else
                            root.pe.toggleSelected(c[0], c[1])
                    }
                    onLongPressed: {
                        const c = cell(point.position)
                        root.pe.touchBold(c[0], c[1])
                    }
                }
                // zynthian_gui_pated_notes on_grid_press / drag / release: a tap toggles the
                // note; held (800 ms) without moving: the note's parameters (edit mode); held,
                // then dragged: on a note up / down its velocity, sideways its duration; on an
                // empty cell the cursor follows and the note is added on release. A drag
                // without holding scrolls (the Flickable).
                MouseArea {
                    anchors.fill: parent
                    enabled: !root.pe.selectMode
                    pressAndHoldInterval: 800
                    preventStealing: held
                    property bool held: false
                    property bool dragged: false
                    property var start: null      // [step, row]
                    property var note: []          // [start step, velocity, duration]
                    property point pressPos
                    function cell(x, y) {
                        return [Math.floor(x / root.stepWidth), root.nRows - 1 - Math.floor(y / root.rowHeight)]
                    }
                    onPressed: (mouse) => {
                        held = false; dragged = false
                        pressPos = Qt.point(mouse.x, mouse.y)
                        start = cell(mouse.x, mouse.y)
                        note = root.pe.noteAt(start[0], start[1])
                        if (note.length)
                            start[0] = note[0]
                        root.pe.setCursor(start[0], start[1])
                    }
                    onPressAndHold: held = true
                    onPositionChanged: (mouse) => {
                        if (!held)
                            return
                        dragged = true
                        if (note.length) {
                            if (Math.abs(mouse.y - pressPos.y) > root.rowHeight / 2 && !durationMode)
                                velocityMode = true
                            else if ((mouse.x > (start[0] + 1) * root.stepWidth || mouse.x < start[0] * root.stepWidth) && !velocityMode)
                                durationMode = true
                            if (velocityMode)
                                root.pe.dragVelocity(start[0], start[1],
                                    Math.round(note[1] + (pressPos.y - mouse.y) / root.rowHeight * root.height / 100))
                            if (durationMode)
                                root.pe.dragDuration(start[0], start[1], Math.floor(mouse.x / root.stepWidth) - start[0])
                        } else {
                            const c = cell(mouse.x, mouse.y)
                            root.pe.setCursor(c[0], c[1])
                        }
                    }
                    property bool velocityMode: false
                    property bool durationMode: false
                    onReleased: (mouse) => {
                        if (!held && root.pe.lanesMode) {
                            // Lanes mode: a tap only focuses the note (the cursor, onPressed)
                        }
                        else if (!held)
                            root.pe.toggleNote(start[0], start[1])
                        else if (!dragged)
                            root.pe.touchBold(start[0], start[1])
                        else if (!note.length)
                            root.pe.toggleNote(root.cursor[0], root.cursor[1])
                        else
                            root.pe.editDone()
                        held = false; velocityMode = false; durationMode = false
                    }
                    onCanceled: { held = false; velocityMode = false; durationMode = false; root.pe.editDone() }
                }
            }
            // A controller's page (pe.viewWindow: first step, steps, lowest and highest row; DBM's
            // ClipEditWindow, docs/controller-view-sync.md): a frame in the selection colour
            Rectangle {
                objectName: "patternControllerWindow"
                readonly property var w: root.pe.viewWindow
                visible: w.length >= 4
                x: visible ? w[0] * root.stepWidth : 0
                y: visible ? content.height - (w[3] + 1) * root.rowHeight : 0
                width: visible ? w[1] * root.stepWidth : 0
                height: visible ? (w[3] - w[2] + 1) * root.rowHeight : 0
                color: "transparent"
                border.color: Theme.selectionFrame
                border.width: Math.max(2, root.selectThickness + 1)
                radius: 2
            }
            // The loop region (docs/qt-pattern-loop.md): while it loops the steps outside it dimmed
            // (they don't play), its edges in the loop colour; off: the edges faint
            Item {
                id: loopShade
                readonly property real sx: loopRuler.shownStart * root.stepWidth
                readonly property real ex: loopRuler.shownEnd * root.stepWidth
                visible: loopRuler.shownRegion
                anchors.fill: parent
                Rectangle {
                    visible: loopRuler.shownLooping
                    width: loopShade.sx; height: parent.height
                    color: Theme.background; opacity: 0.55
                }
                Rectangle {
                    visible: loopRuler.shownLooping
                    x: loopShade.ex; width: parent.width - loopShade.ex; height: parent.height
                    color: Theme.background; opacity: 0.55
                }
                Rectangle {
                    x: Math.round(loopShade.sx) - 1; width: 2; height: parent.height
                    color: Theme.widgetLoop; opacity: loopRuler.shownLooping ? 0.9 : 0.35
                }
                Rectangle {
                    x: Math.round(loopShade.ex) - 1; width: 2; height: parent.height
                    color: Theme.widgetLoop; opacity: loopRuler.shownLooping ? 0.9 : 0.35
                }
            }
            // The ghost playhead (pe.ghostElapsed): where the pattern would be unlooped, in sync with the
            // transport, where growing the loop or turning it off lands; a dimmer line while a region loops
            // and it is elsewhere
            PlayClock {
                id: ghostClock
                polled: root.pe.ghostElapsed
                rate: root.pe.stepRate
                active: root.visible && root.pe.ghostShown
            }
            Rectangle {
                objectName: "patternGhostPlayhead"
                readonly property real gpos: ((ghostClock.pos % root.steps) + root.steps) % root.steps
                readonly property real diff: Math.abs(gpos - clock.pos)
                visible: root.pe.ghostShown && Math.min(diff, root.steps - diff) > 0.25
                x: Math.round(gpos * root.stepWidth) - Math.floor(width / 2)
                width: Math.max(2, Math.round(Theme.playheadLineWidth))
                height: content.height
                color: Theme.playheadColor
                opacity: 0.4
            }
            PatternPlayhead {
                visible: Theme.playheadLineOnTop && shown
                height: content.height
                pos: root.pe.playing ? clock.pos : -1
                stepWidth: root.stepWidth
                steps: root.steps
                showTail: false
            }
        }
    }

    // Velocity bar (under the piano roll; not in the CC view, as zynthian_gui_pated_cc)
    Rectangle {
        visible: !root.pe.ccMode
        x: 0
        y: root.gridHeight
        width: root.keyWidth
        height: root.playheadHeight
        color: Theme.patternRuler
        Rectangle {
            width: parent.width * root.pe.cursorVelocity / 127
            height: parent.height
            color: Theme.velocityBar
        }
    }

    // Play ruler: beat numbers, step ticks, the playhead
    Item {
        x: root.keyWidth
        y: root.gridHeight
        width: root.gridWidth
        height: root.playheadHeight
        clip: true
        Rectangle { anchors.fill: parent; color: Theme.patternRuler }
        Item {
            x: -grid.contentX
            height: parent.height
            // The playhead's marker (Tk: a step-wide block in the selection colour): a notch in
            // the line's colour, moving with it; it stays at the position when stopped
            Rectangle {
                readonly property int w: Math.max(4, 3 * Math.round(Theme.playheadLineWidth))
                x: Math.max(0, Math.min(root.steps * root.stepWidth - w, Math.round(clock.pos * root.stepWidth) - Math.floor(w / 2)))
                width: w
                height: parent.height
                visible: clock.pos >= 0 && clock.pos < root.steps
                color: Theme.playheadColor
            }
            Repeater {
                model: root.steps
                Item {
                    required property int index
                    readonly property int spb: Math.max(1, root.pe.stepsPerBeat)
                    x: index * root.stepWidth
                    Rectangle {
                        visible: parent.index % parent.spb !== 0
                        width: 1
                        height: Math.floor(0.7 * root.playheadHeight)
                        color: Theme.textOff
                    }
                    Text {
                        visible: parent.index % parent.spb === 0
                        x: parent.index === 0 ? 0 : -width / 2
                        y: -2
                        text: Math.floor(parent.index / parent.spb) + 1
                        color: Theme.patternRulerText
                        font.family: Theme.fontFamily
                        font.pixelSize: Theme.tkPx(root.playheadHeight - 2)
                    }
                }
            }
        }
    }

    // The loop region on the play ruler (docs/qt-pattern-loop.md): a band in the loop colour (faint
    // while the loop is off); a drag along the ruler draws a new region, the grips at its edges (a
    // finger high, over the grid's bottom) move its start and end. Snapped to beats, to steps when a
    // step is at least 0.4 finger wide. Shown while dragging, set (libzynseq) on release
    Item {
        id: loopRuler
        objectName: "patternLoopRuler"
        readonly property int grip: Math.max(2 * root.playheadHeight, Math.round(Theme.fingerPx * 0.6))
        readonly property int snap: root.stepWidth >= Theme.fingerPx * 0.4 ? 1 : Math.max(1, root.pe.stepsPerBeat)
        // the drag's preview (-1: none)
        property int dragStart: -1
        property int dragEnd: -1
        readonly property bool dragging: dragStart >= 0
        readonly property int shownStart: dragging ? dragStart : root.pe.loopStart
        readonly property int shownEnd: dragging ? dragEnd : root.pe.loopEnd
        readonly property bool shownRegion: dragging || root.pe.hasLoopRegion
        readonly property bool shownLooping: dragging || root.pe.looping
        readonly property real sx: shownStart * root.stepWidth - grid.contentX
        readonly property real ex: shownEnd * root.stepWidth - grid.contentX
        x: root.keyWidth
        y: root.gridHeight + root.playheadHeight - grip
        width: root.gridWidth
        height: grip
        z: 2
        clip: true

        function stepAt(x) {
            const s = (x + grid.contentX) / root.stepWidth
            return Math.max(0, Math.min(root.steps, Math.round(s / snap) * snap))
        }
        function commit() {
            if (dragging && dragEnd > dragStart)
                root.pe.setLoop(dragStart, dragEnd)
            dragStart = -1
            dragEnd = -1
        }

        // the band on the ruler
        Rectangle {
            visible: loopRuler.shownRegion
            x: loopRuler.sx
            y: loopRuler.grip - root.playheadHeight
            width: Math.max(2, loopRuler.ex - loopRuler.sx)
            height: root.playheadHeight
            color: Theme.widgetLoop
            opacity: loopRuler.shownLooping ? 0.5 : 0.18
        }
        // drawing a region: a drag along the ruler (its height only: the grid keeps its touches)
        MouseArea {
            objectName: "patternLoopDraw"
            y: loopRuler.grip - root.playheadHeight
            width: parent.width
            height: root.playheadHeight
            preventStealing: true
            property int anchor: 0
            onPressed: (mouse) => anchor = loopRuler.stepAt(mouse.x)
            onPositionChanged: (mouse) => {
                const s = loopRuler.stepAt(mouse.x)
                if (s === anchor && !loopRuler.dragging)
                    return
                loopRuler.dragStart = Math.min(anchor, s)
                loopRuler.dragEnd = Math.max(anchor, s)
            }
            onReleased: loopRuler.commit()
            onCanceled: { loopRuler.dragStart = -1; loopRuler.dragEnd = -1 }
            // a double tap: the view fitted to the loop region (the whole pattern without one)
            onDoubleClicked: root.pe.fitLoop()
        }
        // the grips: a tab at each edge, a finger high
        Repeater {
            model: loopRuler.shownRegion ? ["start", "end"] : []
            Item {
                id: gripItem
                required property string modelData
                readonly property bool isStart: modelData === "start"
                objectName: "patternLoopGrip_" + modelData
                width: loopRuler.grip
                height: loopRuler.grip
                x: (isStart ? loopRuler.sx : loopRuler.ex) - width / 2
                Rectangle {
                    // a tab inside the region, on top of the ruler
                    x: gripItem.isStart ? parent.width / 2 : parent.width / 2 - width
                    y: parent.height - root.playheadHeight - height
                    width: Math.max(6, Math.round(loopRuler.grip * 0.3))
                    height: Math.max(6, Math.round((loopRuler.grip - root.playheadHeight) * 0.6))
                    radius: 2
                    color: Theme.widgetLoop
                    opacity: loopRuler.shownLooping ? 0.9 : 0.4
                }
                MouseArea {
                    anchors.fill: parent
                    preventStealing: true
                    onPressed: { loopRuler.dragStart = root.pe.loopStart; loopRuler.dragEnd = root.pe.loopEnd }
                    onPositionChanged: (mouse) => {
                        const s = loopRuler.stepAt(gripItem.x + mouse.x)
                        if (gripItem.isStart)
                            loopRuler.dragStart = Math.max(0, Math.min(loopRuler.dragEnd - 1, s))
                        else
                            loopRuler.dragEnd = Math.min(root.steps, Math.max(loopRuler.dragStart + 1, s))
                    }
                    onReleased: loopRuler.commit()
                    onCanceled: { loopRuler.dragStart = -1; loopRuler.dragEnd = -1 }
                }
            }
        }
    }

    // Note lanes
    PatternNoteLanes {
        visible: root.laneHeight > 0
        y: root.gridHeight + root.playheadHeight
        width: root.width
        height: root.laneHeight
        pe: root.pe
        keyWidth: root.keyWidth
        stepWidth: root.stepWidth
        contentX: grid.contentX
        steps: root.steps
    }

    // CC view
    PatternCcLane {
        visible: root.pe.ccMode
        x: root.keyWidth
        width: root.gridWidth
        height: root.gridHeight
        pe: root.pe
        steps: root.steps
        keyWidth: root.keyWidth
        // the playhead: tail behind the values, line over them
        PatternPlayhead {
            z: -1
            clip: true
            height: parent.height
            pos: root.pe.playing ? clock.pos : -1
            stepWidth: parent.sw
            steps: root.steps
            showLine: false
        }
        PatternPlayhead {
            height: parent.height
            pos: root.pe.playing ? clock.pos : -1
            stepWidth: parent.sw
            steps: root.steps
            showTail: false
        }
    }

    // The note edit overlay (EDIT, a long press on a note in the daw layout) over the grid
    PatternNoteEdit {
        anchors.fill: parent
        pe: root.pe
    }
}
