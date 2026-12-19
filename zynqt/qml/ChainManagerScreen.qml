// Chain manager: one column per chain (zyn.chainManager.graph), top to bottom chain options,
// MIDI input, processors (parallel ones side by side), outputs; the pinned chains (main) on a
// darker background. Tap opens a node, long press moves the chain or processor; flick to scroll.
// Layers (the toggle at the bottom right, knob 1): Chains, or Modulation (docs/modulation.md "The
// modulation layer"): the modulation edges over the nodes, as zyn.chainManager.modEdges places
// them (zynthian_mod_layer: curves, arrows, badges, stubs for ends out of view); this only draws.
import QtQuick
import QtQuick.Shapes

Item {
    id: root

    readonly property var cm: zyn.chainManager
    readonly property var sel: cm.selection
    ChainManagerMetrics {
        id: m
        screenWidth: root.width * Theme.uiScale
        screenHeight: root.height * Theme.uiScale
    }
    readonly property int blockWidth: m.blockWidth
    readonly property int blockHeight: m.blockHeight
    readonly property int hSpacing: m.hSpacing
    readonly property int vSpacing: m.vSpacing
    readonly property int maxRows: Math.max(0, ...cm.graph.map(c => c.rows.length))
    readonly property bool modLayer: cm.layer === "modulation"
    readonly property var modNodes: cm.modNodes
    readonly property var edgeValues: cm.modEdgeValues
    // the selected node has edges: they are highlighted, the others faded
    readonly property bool selHasEdges: modLayer && sel.length === 3 && modNodes[sel.join(",")] === true
    readonly property real stubTextSize: Math.max(Theme.tkPx(8), Math.round(blockHeight * 0.24))

    // The grid as drawn and the visible part, for the layer's geometry (zynthian_mod_layer)
    function sendMetrics() {
        cm.setLayerMetrics(blockWidth, blockHeight, hSpacing, vSpacing, m.nodeX, m.nodeY,
                           Math.round(stubTextSize * 1.7))
    }
    onBlockWidthChanged: Qt.callLater(sendMetrics)
    onBlockHeightChanged: Qt.callLater(sendMetrics)
    onStubTextSizeChanged: Qt.callLater(sendMetrics)
    Component.onCompleted: { sendMetrics(); sendViewport() }
    function sendViewport() {
        cm.setViewport(flick.contentX, flick.contentY, flick.width, flick.height)
    }
    // (while scrolling at most every 60 ms: the stubs follow the visible edge)
    Timer { id: viewportTimer; interval: 60; onTriggered: root.sendViewport() }
    function viewportMoved() { if (!viewportTimer.running) viewportTimer.start() }

    function edgeColor(e) {
        if (e.state === "refused")
            return Theme.modEdgeRefused
        if (e.state !== "active")
            return Theme.modEdgeInactive
        if (e.color === "modulation")
            return Theme.modEdge
        return Qt.lighter(kindColor(e.color), Theme.modEdgeLighter)
    }

    function kindColor(kind) {
        switch (kind) {
        case "midi": return Theme.nodeMidi
        case "synth": return Theme.nodeSynth
        case "audio": return Theme.nodeAudio
        case "special": return Theme.nodeSpecial
        case "modulation": return Theme.nodeModulation
        default: return Theme.nodeOther
        }
    }

    Rectangle { anchors.fill: parent; color: m.background }

    Flickable {
        id: flick

        anchors.fill: parent
        anchors.leftMargin: m.marginLeft
        anchors.rightMargin: m.marginLeft
        anchors.topMargin: m.marginTop
        anchors.bottomMargin: m.marginTop
        contentWidth: chains.width
        contentHeight: chains.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        // room to scroll the last row above the layer toggle
        bottomMargin: layerToggle.visible ? layerToggle.height + layerToggle.anchors.margins : 0
        onContentXChanged: root.viewportMoved()
        onContentYChanged: root.viewportMoved()
        onWidthChanged: root.viewportMoved()
        onHeightChanged: root.viewportMoved()

        Row {
            id: chains

            Repeater {
                id: chainRepeater
                model: root.cm.graph

                // One chain
                Rectangle {
                    id: column

                    required property var modelData
                    required property int index
                    readonly property int cols: Math.max(1, ...modelData.rows.map(r => r.length))

                    width: cols * (root.blockWidth + root.hSpacing)
                    height: m.fullHeight ? Math.max(flick.height, nodes.height + root.vSpacing)
                                         : root.maxRows * (root.blockHeight + root.vSpacing)
                    // a modulation chain's column tinted in its colour (docs/modulation.md)
                    color: modelData.pinned ? Theme.pinnedBackground
                         : modelData.modulation ? Qt.rgba(Theme.nodeModulation.r, Theme.nodeModulation.g, Theme.nodeModulation.b, 0.25) : "transparent"
                    border.color: zyn.movingChain && modelData.active ? Theme.marker : "transparent"
                    border.width: 3

                    // Divider between chains
                    Rectangle { width: 1; height: parent.height; color: Theme.divider }

                    Column {
                        id: nodes

                        x: m.nodeX
                        y: m.nodeY
                        spacing: root.vSpacing

                        Repeater {
                            model: column.modelData.rows

                            Row {
                                id: nodeRow

                                required property var modelData
                                required property int index
                                spacing: root.hSpacing

                                Repeater {
                                    model: nodeRow.modelData

                                    Panel {
                                        id: node

                                        required property var modelData
                                        required property int index
                                        readonly property bool selected: root.sel[0] === column.index
                                            && root.sel[1] === nodeRow.index && root.sel[2] === index

                                        width: root.blockWidth
                                        height: root.blockHeight
                                        color: root.kindColor(modelData.kind === "chain" && column.modelData.modulation
                                                              ? "modulation" : modelData.kind)
                                        borderColor: selected ? (zyn.movingProcessor ? Theme.marker : m.selectColor) : color
                                        borderWidth: selected ? m.selectWidth : 1
                                        // the modulation layer: the nodes without an edge dimmed (not the selected one)
                                        opacity: (node.modelData.bypassed ? Theme.nodeBypassedOpacity : 1)
                                                 * (root.modLayer && !selected && root.modNodes[column.index + "," + nodeRow.index + "," + index] !== true
                                                    ? Theme.modNodeDimOpacity : 1)

                                        // Connection from the row above (into processors and outputs)
                                        Rectangle {
                                            visible: nodeRow.index > 0 && node.modelData.isDst
                                            x: parent.width / 2 - 1
                                            y: -root.vSpacing
                                            width: 2
                                            height: root.vSpacing
                                            color: Theme.connector
                                        }
                                        // Parallel processors: joined to the first one's line
                                        Rectangle {
                                            visible: node.index > 0 && node.modelData.isDst
                                            x: -root.hSpacing - root.blockWidth / 2
                                            y: -root.vSpacing / 2
                                            width: root.blockWidth + root.hSpacing + 1
                                            height: 2
                                            color: Theme.connector
                                        }
                                        // A synth's audio input beside its MIDI input: down, then into
                                        // the line to the synth below (as Tk's chain manager draws it)
                                        Rectangle {
                                            visible: node.modelData.mergeDown === true
                                            x: parent.width / 2 - 1
                                            y: parent.height
                                            width: 2
                                            height: root.vSpacing / 2 + 1
                                            color: Theme.connector
                                        }
                                        Rectangle {
                                            visible: node.modelData.mergeDown === true
                                            x: -root.hSpacing - root.blockWidth / 2
                                            y: parent.height + root.vSpacing / 2
                                            width: root.blockWidth + root.hSpacing + 1
                                            height: 2
                                            color: Theme.connector
                                        }

                                        Label {
                                            anchors.fill: parent
                                            anchors.margins: 4
                                            horizontalAlignment: Text.AlignHCenter
                                            verticalAlignment: Text.AlignVCenter
                                            wrapMode: node.modelData.kind === "chain" && !m.wrapChainTitles ? Text.NoWrap : Text.Wrap
                                            elide: Text.ElideRight
                                            fontSizeMode: m.fitText ? Text.Fit : Text.FixedSize
                                            minimumPixelSize: 10
                                            text: node.modelData.title
                                            color: node.modelData.bypassed && Theme.nodeBypassedOpacity >= 1 ? Theme.textBypassed
                                                   : (["midi", "synth", "audio", "special", "modulation"].indexOf(node.modelData.kind) >= 0
                                                      ? Theme.nodeText : Theme.text)
                                            title: m.displayFont
                                            size: node.modelData.kind === "chain" ? m.chainTextSize : m.textSize
                                            font.weight: m.boldActiveChain && node.modelData.kind === "chain" && column.modelData.active ? Font.Bold : Font.Normal
                                        }

                                        TapHandler {
                                            enabled: !root.modLayer     // (the layer's own handler takes the taps)
                                            onTapped: root.cm.tapNode(column.index, nodeRow.index, node.index)
                                            onLongPressed: root.cm.longPressNode(column.index, nodeRow.index, node.index)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // The modulation layer: the edges over the nodes (content coordinates, as the nodes)
        Item {
            id: edgeLayer
            objectName: "modEdgeLayer"
            width: Math.max(chains.width, flick.width)
            height: Math.max(chains.height, flick.height)
            visible: root.modLayer
            z: 5

            Repeater {
                id: edgeRepeater
                objectName: "modEdges"
                model: root.modLayer ? root.cm.modEdges : []

                ModEdge {
                    required property var modelData
                    required property int index
                    edge: modelData
                    value: root.edgeValues[index] !== undefined ? root.edgeValues[index] : -1
                    highlighted: root.selHasEdges && (modelData.src.join(",") === root.sel.join(",")
                                                      || modelData.dst.join(",") === root.sel.join(","))
                    faded: root.selHasEdges && !highlighted
                }
            }

            // Taps: a node as in the chains layer, else the edge within reach (the matrix filtered
            // to its pair); a long press on a node moves it
            TapHandler {
                id: layerTap
                enabled: root.modLayer
                onTapped: (eventPoint) => root.cm.tapAt(eventPoint.position.x, eventPoint.position.y)
                onLongPressed: root.cm.longPressAt(layerTap.point.position.x, layerTap.point.position.y)
            }
        }
    }

    Label {
        anchors.centerIn: parent
        visible: root.modLayer && root.cm.modEmptyText !== "" && root.cm.graph.length > 0
        width: parent.width * 0.7
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        text: root.cm.modEmptyText
        color: Theme.textOff
        size: 16
    }

    // The layer toggle: Chains | Modulation (later Audio, MIDI)
    Row {
        id: layerToggle
        objectName: "chainManagerLayers"
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: Math.max(4, Math.round(root.hSpacing))
        visible: !zyn.movingProcessor && !zyn.movingChain && root.cm.graph.length > 0
        z: 10
        spacing: 0
        Repeater {
            model: [["chains", "Chains"], ["modulation", "Modulation"]]
            Panel {
                id: seg
                required property var modelData
                required property int index
                readonly property bool lit: root.cm.layer === modelData[0]
                objectName: "chainManagerLayer_" + modelData[0]
                width: segLabel.implicitWidth + 2 * Math.round(height * 0.4)
                height: Math.round(Math.max(28, Math.min(Theme.fingerPx * 0.8, root.blockHeight * 0.6)))
                radius: Theme.panelRadius
                button: true
                color: lit ? (modelData[0] === "modulation" ? Theme.nodeModulation : Theme.select) : Theme.overlay
                borderColor: lit ? Theme.text : Theme.divider
                borderWidth: 1
                Label {
                    id: segLabel
                    anchors.centerIn: parent
                    text: seg.modelData[1]
                    color: Theme.text
                    size: Math.max(Theme.tkPx(8), Math.round(seg.height * 0.42))
                }
                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: root.cm.setLayer(seg.modelData[0]) }
            }
        }
    }

    // One edge: the curve (thickness from the depth, dash from the latency, colour from the source
    // and state), the arrow into the target (or out of view at a stub), the controller count's
    // badge, the stub's dot and label; its opacity pulses with the source's value
    component ModEdge: Item {
        id: me
        property var edge: ({})
        property real value: -1
        property bool highlighted: false
        property bool faded: false
        readonly property color col: root.edgeColor(edge)
        readonly property real w: (Theme.modEdgeWidthMin + (Theme.modEdgeWidthMax - Theme.modEdgeWidthMin) * edge.weight)
                                  * Theme.uiScale * (highlighted ? Theme.modEdgeHighlightWidth : 1)
        readonly property bool hasStub: edge.stub !== undefined && edge.stub.side !== undefined
        // the curve's and badge's opacity: faded (not the selected node's), pulsing with the value;
        // the stub's label stays readable
        readonly property real lineOpacity: (faded ? Theme.modEdgeOtherOpacity : 1)
            * (value >= 0 ? Theme.modEdgeOpacityMin + (1 - Theme.modEdgeOpacityMin) * value : 0.85)
        anchors.fill: parent

        Shape {
            anchors.fill: parent
            opacity: me.lineOpacity
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeColor: me.col
                strokeWidth: me.w
                fillColor: "transparent"
                capStyle: me.edge.dash === "dot" ? ShapePath.RoundCap : ShapePath.FlatCap
                strokeStyle: me.edge.dash === "solid" ? ShapePath.SolidLine : ShapePath.DashLine
                dashPattern: me.edge.dash === "dot" ? Theme.modEdgeDot : Theme.modEdgeDash
                startX: me.edge.p0[0]; startY: me.edge.p0[1]
                PathCubic {
                    control1X: me.edge.c1[0]; control1Y: me.edge.c1[1]
                    control2X: me.edge.c2[0]; control2Y: me.edge.c2[1]
                    x: me.edge.p3[0]; y: me.edge.p3[1]
                }
            }
            ShapePath {
                strokeColor: "transparent"
                fillColor: me.col
                PathPolyline { path: me.edge.arrow.map(p => Qt.point(p[0], p[1])) }
            }
        }
        // the controller count
        Rectangle {
            visible: me.edge.count > 1
            opacity: Math.max(0.6, me.lineOpacity)
            readonly property real d: Math.round(root.stubTextSize * 1.35)
            x: me.edge.badge[0] - d / 2
            y: me.edge.badge[1] - d / 2
            width: d
            height: d
            radius: d / 2
            color: me.col
            Text {
                anchors.centerIn: parent
                text: me.edge.count
                color: Theme.modBadgeText
                font.family: Theme.fontFamily
                font.pixelSize: root.stubTextSize
                font.bold: true
            }
        }
        // a stub: a dot at the visible edge and the other end's name
        Rectangle {
            visible: me.hasStub
            opacity: me.lineOpacity
            readonly property real d: Math.max(6, me.w * 2.2)
            x: me.hasStub ? me.edge.stub.x - d / 2 : 0
            y: me.hasStub ? me.edge.stub.y - d / 2 : 0
            width: d
            height: d
            radius: d / 2
            color: me.col
        }
        Rectangle {
            id: stubLabel
            visible: me.hasStub && me.edge.stub.label !== ""    // (a shared stub: labelled once)
            opacity: me.faded ? 0.75 : 1
            readonly property string side: me.hasStub ? me.edge.stub.side : ""
            readonly property real gap: Math.max(6, me.w * 2)
            width: Math.min(stubText.implicitWidth + 10, root.blockWidth * 1.4)
            height: Math.round(root.stubTextSize * 1.5)
            radius: Math.min(Theme.panelRadius, height / 2)
            color: Theme.modStubBackground
            border.color: me.col
            border.width: 1
            x: !me.hasStub ? 0 : side === "right" ? me.edge.stub.x - gap - width
               : side === "left" ? me.edge.stub.x + gap : me.edge.stub.x - width / 2
            y: !me.hasStub ? 0 : side === "bottom" ? me.edge.stub.y - gap - height
               : side === "top" ? me.edge.stub.y + gap : me.edge.stub.y - height / 2
            Text {
                id: stubText
                anchors.centerIn: parent
                width: parent.width - 8
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: !me.hasStub ? "" : me.edge.stub.end === "target" ? "\u2192 " + me.edge.stub.label
                                                                       : me.edge.stub.label + " \u2192"
                color: Theme.modStubText
                font.family: Theme.fontFamily
                font.pixelSize: root.stubTextSize
            }
        }
    }

    // Keep the selected node in view (keys, a chain made active elsewhere)
    function ensureVisible() {
        if (sel.length < 3)
            return
        const col = chainRepeater.itemAt(sel[0])
        if (!col)
            return
        const x = col.x + sel[2] * (blockWidth + hSpacing)
        const y = m.nodeY + sel[1] * (blockHeight + vSpacing)
        if (x < flick.contentX)
            flick.contentX = x
        else if (x + blockWidth + hSpacing > flick.contentX + flick.width)
            flick.contentX = Math.min(x + blockWidth + hSpacing - flick.width, Math.max(0, flick.contentWidth - flick.width))
        if (y < flick.contentY)
            flick.contentY = Math.max(0, y - vSpacing / 2)
        else if (y + blockHeight > flick.contentY + flick.height)
            flick.contentY = Math.min(y + blockHeight + vSpacing / 2 - flick.height, Math.max(0, flick.contentHeight - flick.height))
    }
    onSelChanged: Qt.callLater(ensureVisible)

    Label {
        anchors.centerIn: parent
        visible: root.cm.graph.length === 0
        text: "No chains"
        color: Theme.textOff
        size: 24
        title: true
    }

    // Moving a chain (left/right) or processor (arrows), as in the mixer and chain control
    Grid {
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 20
        columns: 3
        spacing: 8
        visible: zyn.movingProcessor || zyn.movingChain
        z: 10
        Item { width: 80; height: 56 }
        MoveKey { text: "▲"; visible: zyn.movingProcessor; onTapped: zyn.moveProcessor("up") }
        Item { width: 80; height: 56; visible: !zyn.movingProcessor }
        Item { width: 80; height: 56 }
        MoveKey { text: "◀"; onTapped: zyn.movingChain ? zyn.moveChain(-1) : zyn.moveProcessor("left") }
        MoveKey { text: "Done"; onTapped: zyn.movingChain ? zyn.endMoveChain() : zyn.endMoveProcessor() }
        MoveKey { text: "▶"; onTapped: zyn.movingChain ? zyn.moveChain(1) : zyn.moveProcessor("right") }
        Item { width: 80; height: 56 }
        MoveKey { text: "▼"; visible: zyn.movingProcessor; onTapped: zyn.moveProcessor("down") }
        Item { width: 80; height: 56; visible: !zyn.movingProcessor }
    }

    component MoveKey: Panel {
        id: moveKey
        property alias text: moveKeyLabel.text
        signal tapped
        width: 80
        height: 56
        radius: 4
        button: true
        color: moveKeyTap.pressed ? Theme.keyText : Theme.overlay
        borderColor: Theme.select
        borderWidth: 2
        Label { id: moveKeyLabel; anchors.centerIn: parent; color: Theme.text; size: 22 }
        TapHandler { id: moveKeyTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: moveKey.tapped() }
    }
}
