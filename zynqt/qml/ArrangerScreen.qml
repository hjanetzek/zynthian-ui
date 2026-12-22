// The arranger (docs/qt-arranger.md): a zynseq sequence laid out in time, read and play. Tracks
// as rows (the chain's name and channel, the launcher group's colour), their patterns as blocks
// with a preview of their notes, along a ruler of bars (time signature and tempo changes marked)
// with the playhead. A tap on the ruler moves the play position to that bar; drag (or flick) to
// scroll, pinch or the bar's ZOOM buttons to zoom. The model is zyn.arrangerModel (zynqt/models/
// arranger.py; the playground's fake). Colours from the theme's tokens (pattern editor's grid and
// ruler, the launcher groups), sizes from the finger size.
import QtQuick

Rectangle {
    id: root
    property var ar: zyn.arrangerModel
    property bool shown: true

    readonly property real fp: Theme.fingerPx
    // the track's name and channel, and its chain's mute / solo / record arm buttons
    readonly property real headerWidth: Math.round(Math.max(3.8 * fp, Math.min(5.5 * fp, width * 0.22)))
    readonly property real headerButton: Math.round(Math.min(0.8 * fp, rowHeight - 8))
    readonly property var trackChains: ar ? ar.trackChains : []
    readonly property real rulerHeight: Math.round(fp * 0.95)
    readonly property var tracks: ar ? ar.tracks : []
    readonly property var bars: ar ? ar.bars : []
    readonly property real rowHeight: Math.round(Math.max(fp * 1.1, Math.min(fp * 3,
                                          (height - rulerHeight) / Math.max(1, tracks.length))))
    readonly property real viewWidth: Math.max(1, width - headerWidth)
    // The default zoom shows 16 bars of 4/4; ar.zoom scales it
    readonly property real beatWidth: Math.max(0.5, viewWidth / 64 * (ar ? ar.zoom : 1))
    readonly property real lengthBeats: ar ? ar.lengthBeats : 0
    // Bar lines and labels thinned out when zoomed out
    readonly property real barWidth: 4 * beatWidth
    readonly property int lineEvery: Math.max(1, Math.ceil(6 / barWidth))
    readonly property int labelEvery: [1, 2, 4, 8, 16, 32, 64].find(n => n * barWidth >= fp * 1.2) || 128

    color: Theme.background
    clip: true

    function xOf(beat) { return beat * beatWidth }
    function beatAt(x) { return x / beatWidth }

    PlayClock {
        id: clock
        polled: root.ar ? root.ar.position : 0
        rate: root.ar ? root.ar.beatRate : 0
        active: root.visible && root.shown
    }
    readonly property real playX: xOf(clock.pos)

    // Follow the playhead while playing (not while the user drags or flicks): a page on when it
    // passes 85 % of the view, back when it is left of it (locate)
    onPlayXChanged: {
        if (!ar || !ar.playing || body.moving || body.dragging || pinch.active)
            return
        const vx = playX - body.contentX
        if (vx > viewWidth * 0.85 || vx < 0)
            body.contentX = Math.max(0, Math.min(body.contentWidth - viewWidth, playX - viewWidth * 0.1))
    }
    // The zoom keeps the play position (or the view's centre) in place
    property real _zoomAnchorBeat: -1
    property real _zoomAnchorX: 0
    Connections {
        target: root.ar
        function onZoomChanged() {
            if (pinch.active)
                return
            const anchorBeat = root.ar.playing || (root.playX >= body.contentX && root.playX <= body.contentX + root.viewWidth)
                ? clock.pos : root.beatAt(body.contentX + root.viewWidth / 2)
            const ax = anchorBeat * root.beatWidth   // the new beat width (bindings already updated)
            const vx = root.ar.playing ? root.viewWidth * 0.3 : root.viewWidth / 2
            body.contentX = Math.max(0, Math.min(body.contentWidth - root.viewWidth, ax - vx))
        }
        function onSongSwitched() { body.contentX = 0; body.contentY = 0 }
    }

    // -- the ruler -----------------------------------------------------------------------------
    Rectangle {
        id: ruler
        objectName: "arrangerRuler"
        x: root.headerWidth
        width: root.viewWidth
        height: root.rulerHeight
        color: Theme.patternRuler
        clip: true
        Item {
            x: -body.contentX
            width: body.contentWidth
            height: parent.height
            Repeater {
                model: root.bars
                Item {
                    required property var modelData
                    required property int index
                    readonly property bool changed: index === 0 || root.bars[index - 1].bpb !== modelData.bpb
                    readonly property bool labelled: (modelData.bar - 1) % root.labelEvery === 0
                    visible: labelled || changed
                    x: root.xOf(modelData.beat)
                    width: 1
                    height: parent.height
                    Rectangle {
                        width: 1
                        height: parent.height * (labelled ? 0.5 : 0.25)
                        anchors.bottom: parent.bottom
                        color: Theme.patternRulerText
                    }
                    Label {
                        x: 3
                        y: 1
                        visible: labelled
                        text: modelData.bar
                        color: Theme.patternRulerText
                        size: 13
                    }
                    Label {
                        x: 3
                        anchors.bottom: parent.bottom
                        visible: changed
                        text: modelData.bpb + "/4"
                        color: Theme.keyText
                        size: 11
                    }
                }
            }
            Repeater {
                model: root.ar ? root.ar.tempos : []
                Label {
                    required property var modelData
                    x: root.xOf(modelData.beat) + 3
                    y: Math.round(root.rulerHeight * 0.45)
                    text: "♩" + Math.round(modelData.bpm)
                    color: Theme.playheadColor
                    size: 11
                    body: true
                }
            }
        }
        // A tap moves the play position to the bar under it
        TapHandler {
            onTapped: (ev) => root.ar.locate(root.beatAt(ev.position.x + body.contentX))
        }
    }

    // -- the track headers -----------------------------------------------------------------------
    Rectangle {
        id: corner
        width: root.headerWidth
        height: root.rulerHeight
        color: Theme.patternRuler
        Label {
            anchors.fill: parent
            anchors.leftMargin: 6
            anchors.rightMargin: 4
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            text: root.ar ? root.ar.positionText : ""
            color: Theme.patternRulerText
            size: 13
            body: true
        }
    }
    Item {
        id: headers
        y: root.rulerHeight
        width: root.headerWidth
        height: root.height - root.rulerHeight
        clip: true
        Column {
            y: -body.contentY
            Repeater {
                model: root.tracks
                Rectangle {
                    required property var modelData
                    required property int index
                    width: root.headerWidth
                    height: root.rowHeight
                    color: index % 2 ? Theme.gridRowDark : Theme.gridRow
                    Rectangle {
                        width: Math.max(4, Math.round(root.fp * 0.12))
                        height: parent.height
                        color: root.trackColor(modelData)
                    }
                    Column {
                        id: names
                        anchors.verticalCenter: parent.verticalCenter
                        x: Math.round(root.fp * 0.25)
                        width: buttons.x - x - 4
                        Label {
                            width: parent.width
                            elide: Text.ElideRight
                            text: modelData.name || ("CH " + (modelData.channel + 1))
                            size: 15
                            title: true
                        }
                        Label {
                            width: parent.width
                            elide: Text.ElideRight
                            visible: root.rowHeight > root.fp * 1.2
                            text: "CH " + (modelData.channel + 1) + (modelData.chain ? " \u00b7 " + modelData.chain : "")
                            color: Theme.patternRulerText
                            size: 12
                            body: true
                        }
                    }
                    // The chain's mute, solo, record arm (as the mixer's strip): all tracks on that chain
                    Row {
                        id: buttons
                        readonly property var chain: root.trackChains[index] || ({ chainId: -1 })
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.right: parent.right
                        anchors.rightMargin: 4
                        spacing: 3
                        visible: chain.chainId >= 0
                        HeaderButton { what: "mute"; text: "M"; on: buttons.chain.mute === true; onColor: Theme.mute }
                        HeaderButton { what: "solo"; text: "S"; on: buttons.chain.solo === true; onColor: Theme.solo }
                        HeaderButton {
                            what: "record"; text: "R"; on: buttons.chain.record === true; onColor: "#cc0000"
                            // a MIDI-only chain has no record arm (recording is audio)
                            opacity: buttons.chain.record === null || buttons.chain.record === undefined ? 0 : 1
                            enabled: opacity > 0
                        }
                    }
                    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.gridRowLine }
                }
            }
        }
    }

    function trackColor(t) {
        const c = Theme.launcherGroupColors
        return Theme.tame(c.length > t.group ? c[t.group] : t.color)
    }

    // -- the tracks ------------------------------------------------------------------------------
    Flickable {
        id: body
        objectName: "arrangerBody"
        x: root.headerWidth
        y: root.rulerHeight
        width: root.viewWidth
        height: root.height - root.rulerHeight
        contentWidth: Math.max(width, root.xOf(root.lengthBeats) + root.viewWidth * 0.2)
        contentHeight: Math.max(height, root.tracks.length * root.rowHeight)
        boundsBehavior: Flickable.StopAtBounds
        interactive: !pinch.active
        clip: true

        // rows
        Repeater {
            model: root.tracks
            Rectangle {
                required property int index
                y: index * root.rowHeight
                width: body.contentWidth
                height: root.rowHeight
                color: index % 2 ? Theme.gridRowDark : Theme.gridRow
                Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.gridRowLine }
            }
        }
        // bar and beat lines
        Repeater {
            model: root.bars
            Rectangle {
                required property var modelData
                required property int index
                visible: index % root.lineEvery === 0
                x: Math.round(root.xOf(modelData.beat))
                width: Math.max(1, Math.round(Theme.gridBarWidth / 2))
                height: body.contentHeight
                color: Theme.gridBar
                opacity: 0.6
            }
        }
        // the blocks: patterns at their positions
        Repeater {
            model: root.tracks
            Item {
                id: row
                required property var modelData
                required property int index
                readonly property int trackIndex: index
                readonly property color colour: root.trackColor(modelData)
                // the notes a step lighter than the block's frame; dark group colours (blue) tinted white
                readonly property real luma: 0.2126 * colour.r + 0.7152 * colour.g + 0.0722 * colour.b
                readonly property color noteColour: luma < 0.3 ? Qt.tint(colour, "#a0ffffff") : Qt.lighter(colour, 1.15)
                y: index * root.rowHeight
                width: body.contentWidth
                height: root.rowHeight
                Repeater {
                    model: row.modelData.blocks
                    Rectangle {
                        id: block
                        required property var modelData
                        required property int index
                        x: Math.round(root.xOf(modelData.start)) + 1
                        y: 3
                        width: Math.max(2, Math.round(root.xOf(modelData.length)) - 2)
                        height: root.rowHeight - 6
                        radius: Math.min(6, height / 6)
                        color: Qt.rgba(row.colour.r, row.colour.g, row.colour.b, 0.22)
                        border.color: row.colour
                        border.width: 1
                        // the notes: drawn for a window of three view widths around the view
                        Canvas {
                            id: notes
                            readonly property real span: root.viewWidth * 3
                            readonly property real winX: Math.max(0, Math.min(block.width - span,
                                Math.floor((body.contentX - block.x) / root.viewWidth) * root.viewWidth - root.viewWidth))
                            x: Math.max(0, winX)
                            y: 2
                            width: Math.min(span, block.width)
                            height: block.height - 4
                            visible: block.x < body.contentX + root.viewWidth && block.x + block.width > body.contentX
                            onWinXChanged: requestPaint()
                            onWidthChanged: requestPaint()
                            onHeightChanged: requestPaint()
                            Connections {
                                target: root
                                function onBeatWidthChanged() { notes.requestPaint() }
                            }
                            onPaint: {
                                const ctx = getContext("2d")
                                ctx.reset()
                                const ns = block.modelData.notes
                                const lo = block.modelData.low, hi = block.modelData.high
                                const range = Math.max(12, hi - lo + 1)
                                const h = height
                                const nh = Math.max(1.5, Math.min(h / range, h / 8))
                                const bw = root.beatWidth
                                const x0 = x, x1 = x + width
                                ctx.fillStyle = row.noteColour
                                for (let i = 0; i < ns.length; ++i) {
                                    const n = ns[i]
                                    const nx = n[0] * bw
                                    if (nx > x1)
                                        break
                                    const nw = Math.max(1.5, n[1] * bw - 1)
                                    if (nx + nw < x0)
                                        continue
                                    const ny = h - nh - (n[2] - lo + (range - (hi - lo + 1)) / 2) / range * (h - nh)
                                    ctx.fillRect(nx - x0, ny, nw, nh)
                                }
                            }
                        }
                        // the label stays in view while the block is scrolled
                        Label {
                            x: Math.max(4, Math.min(block.width - width - 4, body.contentX - block.x + 4))
                            y: 2
                            visible: block.width > width + 8
                            text: "Pattern " + block.modelData.label
                            color: Theme.text
                            size: 11
                            body: true
                        }
                        TapHandler {
                            onTapped: root.ar.tapBlock(row.trackIndex, block.index)
                            onLongPressed: root.ar.holdBlock(row.trackIndex, block.index)
                        }
                    }
                }
            }
        }

        PinchHandler {
            id: pinch
            target: null
            grabPermissions: PointerHandler.CanTakeOverFromAnything
            xAxis.enabled: false
            yAxis.enabled: false
            property real startZoom: 1
            property real anchorBeat: 0
            property real anchorX: 0
            onActiveChanged: {
                if (!active)
                    return
                body.cancelFlick()
                startZoom = root.ar.zoom
                const c = body.mapFromItem(null, centroid.scenePosition.x, centroid.scenePosition.y)
                anchorX = c.x
                anchorBeat = root.beatAt(body.contentX + c.x)
            }
            onActiveScaleChanged: {
                if (!active)
                    return
                root.ar.setZoom(startZoom * activeScale)
                body.contentX = Math.max(0, Math.min(body.contentWidth - root.viewWidth, anchorBeat * root.beatWidth - anchorX))
            }
        }
    }

    // -- the playhead ----------------------------------------------------------------------------
    Item {
        x: root.headerWidth
        width: root.viewWidth
        height: root.height
        clip: true
        Rectangle {
            objectName: "arrangerPlayhead"
            readonly property real vx: root.playX - body.contentX
            visible: root.ar !== null && root.ar.hasSong && vx >= -2 && vx <= root.viewWidth + 2
            x: Math.round(vx) - Math.floor(width / 2)
            width: Math.max(2, Math.round(Theme.playheadLineWidth))
            height: parent.height
            color: Theme.playheadColor
        }
    }

    // -- nothing to show -------------------------------------------------------------------------
    Label {
        anchors.centerIn: parent
        width: parent.width * 0.7
        visible: !root.ar || !root.ar.hasSong
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: "Nothing to arrange yet: IMPORT a MIDI file, or put notes into a launcher pad."
        color: Theme.patternRulerText
        size: 18
        body: true
    }

    component HeaderButton: Rectangle {
        id: hb
        required property string what
        property alias text: hbLabel.text
        property bool on: false
        property color onColor: Theme.mute
        // the delegate's track index (the header's Repeater)
        readonly property int track: parent && parent.parent ? parent.parent.index : -1
        width: root.headerButton
        height: root.headerButton
        radius: Math.round(width / 6)
        color: on ? onColor : Theme.keyBackground
        border.color: on ? onColor : Theme.gridRowLine
        Label {
            id: hbLabel
            anchors.centerIn: parent
            color: Theme.text
            size: 14
            title: true
        }
        TapHandler { onTapped: root.ar.toggleTrack(hb.track, hb.what) }
    }
}
