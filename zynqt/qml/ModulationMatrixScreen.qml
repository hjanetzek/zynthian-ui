// The modulation matrix, the screen "Modulation" (docs/modulation.md "The modulation matrix"):
// the bindings as rows, by target (chain > processor > controller, a row per binding: its
// source) or by source (chain > processor > source: its targets), filtered to one chain or all.
// A binding row: the item (on its first row, with "+"), the other end, a depth bar with the live
// value (the source's value x depth, a marker), the depth, mode, curve and the latency badge
// (exact, +P, tick, — refused); refused, dormant and held ones greyed out with their reason.
// Tap: the controller's detail view (chain control's ModulationDetail; closing it comes back),
// long press: remove, wheel: depth, "+": a source for a target, a target for a source. The model
// is zyn.modulationMatrix (zynqt/screens/modulation_matrix.py); the keys and encoders go there.
import QtQuick

Rectangle {
    id: root
    property var mx: zyn.modulationMatrix
    property bool shown: true

    readonly property real m: Math.max(4, Math.round(width * 0.008))
    readonly property real rowH: Math.round(Math.max(28, Math.min(Theme.fingerPx * 0.85, height / 9)))
    readonly property real ts: Math.max(Theme.tkPx(8), Math.round(rowH * 0.42))
    readonly property real smallTs: Math.round(ts * 0.8)
    readonly property var rows: mx ? mx.rows : []

    color: Theme.background

    component Btn: Rectangle {
        id: btn
        property alias text: btnText.text
        property bool lit: false
        signal tapped
        height: root.rowH
        width: btnText.implicitWidth + 2 * root.m + 8
        radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 2) : 0
        color: btnTap.pressed ? Theme.select : (lit ? Theme.panelHighlight : Theme.panel)
        border.color: lit ? Theme.controlGridModulation : Theme.frame
        border.width: 1
        Text {
            id: btnText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, btn.width - 6)
            elide: Text.ElideRight
            color: btnTap.pressed ? Theme.selectText : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: root.ts
        }
        TapHandler { id: btnTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: btn.tapped() }
    }

    // The toolbar: the grouping, the chain filter
    Row {
        id: toolbar
        objectName: "modMatrixToolbar"
        x: root.m
        y: root.m
        spacing: root.m
        Btn {
            objectName: "modMatrixByTarget"
            text: "By target"
            lit: root.mx.grouping === "target"
            onTapped: root.mx.setGrouping("target")
        }
        Btn {
            objectName: "modMatrixBySource"
            text: "By source"
            lit: root.mx.grouping === "source"
            onTapped: root.mx.setGrouping("source")
        }
        Btn {
            objectName: "modMatrixChain"
            text: (root.mx.pairFilter ? "Pair: " : "Chain: ") + root.mx.chainName + "  ▾"
            lit: root.mx.chainFilter >= 0
            width: Math.min(implicitWidth, root.width * 0.4)
            readonly property real implicitWidth: chainMetrics.width + 2 * root.m + 8
            TextMetrics { id: chainMetrics; font.family: Theme.fontFamily; font.pixelSize: root.ts; text: (root.mx.pairFilter ? "Pair: " : "Chain: ") + root.mx.chainName + "  ▾" }
            onTapped: root.mx.chooseChain()
        }
    }

    // The columns of a binding row, as fractions of the row's width after the indent
    readonly property var col: ({ item: 0.24, other: 0.27, bar: 0.2, depth: 0.08, mode: 0.06, curve: 0.06, latency: 0.09 })

    ListView {
        id: list
        objectName: "modMatrixRows"
        x: root.m
        y: toolbar.y + toolbar.height + root.m
        width: root.width - 2 * root.m
        height: root.height - y - root.m
        clip: true
        spacing: 2
        boundsBehavior: Flickable.StopAtBounds
        model: root.rows
        currentIndex: root.mx.selected
        highlightMoveDuration: 0
        highlightFollowsCurrentItem: false
        onCurrentIndexChanged: Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain))

        delegate: Rectangle {
            id: row
            required property int index
            required property var modelData
            readonly property string kind: modelData.kind
            readonly property bool binding: kind === "binding"
            readonly property bool selected: index === list.currentIndex
            readonly property real indent: modelData.level * root.m * 2
            readonly property real depth: root.mx.depths[index] !== undefined ? root.mx.depths[index] : 0
            readonly property real value: root.mx.values[index] !== undefined ? root.mx.values[index] : 0
            readonly property real w: width - indent - root.m
            width: list.width
            height: kind === "chain" ? Math.round(root.rowH * 0.9) : kind === "processor" ? Math.round(root.rowH * 0.75) : root.rowH
            color: selected ? Theme.panelHighlight : (kind === "chain" ? Theme.panel : "transparent")
            border.color: selected ? Theme.controlGridModulation : "transparent"
            border.width: selected ? 2 : 0
            radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 4) : 0

            // a chain's colour at the left: a modulation chain's in the modulation colour
            Rectangle {
                visible: row.kind === "chain"
                width: Math.max(3, Math.round(root.m * 0.8))
                height: parent.height
                radius: Math.min(2, width / 2)
                color: row.modelData.modulation ? Theme.nodeModulation : Theme.nodeSynth
            }

            // headers: the chain's or processor's name
            Text {
                visible: !row.binding && row.kind !== "item"
                x: row.indent + root.m * 2
                width: parent.width - x - plus.width - 2 * root.m
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight
                text: row.modelData.title
                color: row.kind === "chain" ? Theme.text : Theme.textOff
                font.family: Theme.fontFamily
                font.weight: row.kind === "chain" ? Font.DemiBold : Font.Normal
                font.pixelSize: row.kind === "chain" ? root.ts : root.smallTs
            }

            // a binding or an unbound source
            Item {
                id: cells
                visible: row.binding || row.kind === "item"
                x: row.indent + root.m
                width: row.w
                height: parent.height
                opacity: row.binding && !row.modelData.active ? 0.45 : 1

                Text {
                    id: itemText
                    width: cells.width * root.col.item - plus.width - root.m
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: row.modelData.title
                    // (a per-voice target whose destination in the synth is "Off": greyed)
                    color: row.modelData.off && root.mx.grouping !== "source" ? Theme.textOff : Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: root.ts
                }
                Text {
                    id: otherText
                    x: cells.width * root.col.item
                    width: cells.width * root.col.other - root.m
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: (row.binding ? (root.mx.grouping === "source" ? "▶ " : "◀ ") : "") + row.modelData.other
                    color: row.modelData.off && root.mx.grouping === "source" ? Theme.textOff : Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: root.smallTs
                }
                // the depth bar (from the middle) and the live value's marker
                Rectangle {
                    id: bar
                    visible: row.binding && row.modelData.active
                    x: cells.width * (root.col.item + root.col.other)
                    width: cells.width * root.col.bar - root.m
                    height: Math.max(6, Math.round(parent.height * 0.32))
                    anchors.verticalCenter: parent.verticalCenter
                    color: Theme.panel
                    Rectangle {
                        readonly property real pos: (Math.max(-1, Math.min(1, row.depth)) + 1) / 2
                        x: bar.width * Math.min(0.5, pos)
                        width: Math.max(2, bar.width * Math.abs(pos - 0.5))
                        height: parent.height
                        color: Theme.controlGridModulation
                        opacity: 0.55
                    }
                    Rectangle { x: bar.width / 2 - 1; width: 2; height: parent.height; color: Theme.textOff }
                    Rectangle {
                        objectName: "modMatrixValue"
                        // the source's contribution now: value x depth
                        readonly property real pos: (Math.max(-1, Math.min(1, row.value * row.depth)) + 1) / 2
                        x: Math.round(bar.width * pos) - 2
                        width: 4
                        height: parent.height + 4
                        y: -2
                        color: Theme.text
                    }
                }
                // or the reason (refused, dormant, held)
                Text {
                    visible: row.binding && !row.modelData.active
                    x: bar.x
                    width: cells.width * (root.col.bar + root.col.depth + root.col.mode + root.col.curve) - root.m
                    anchors.verticalCenter: parent.verticalCenter
                    elide: Text.ElideRight
                    text: row.modelData.state + (row.modelData.reason ? ": " + row.modelData.reason : "")
                    color: Theme.textOff
                    font.family: Theme.fontFamily
                    font.italic: true
                    font.pixelSize: root.smallTs
                }
                Row {
                    visible: row.binding && row.modelData.active
                    x: cells.width * (root.col.item + root.col.other + root.col.bar)
                    anchors.verticalCenter: parent.verticalCenter
                    Repeater {
                        model: [[(row.depth >= 0 ? "+" : "") + row.depth.toFixed(2), root.col.depth],
                                [row.modelData.mode, root.col.mode], [row.modelData.curve, root.col.curve]]
                        Text {
                            required property var modelData
                            width: cells.width * modelData[1]
                            elide: Text.ElideRight
                            text: modelData[0]
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: root.smallTs
                        }
                    }
                }
                // the latency badge
                Rectangle {
                    visible: row.binding
                    x: cells.width * (1 - root.col.latency)
                    width: cells.width * root.col.latency - 2
                    height: Math.round(parent.height * 0.6)
                    anchors.verticalCenter: parent.verticalCenter
                    radius: height / 2
                    color: "transparent"
                    border.width: 1
                    border.color: row.modelData.latency === "exact" ? Theme.controlGridModulation : Theme.textOff
                    Text {
                        anchors.centerIn: parent
                        text: row.modelData.latency
                        color: row.modelData.latency === "exact" ? Theme.text : Theme.textOff
                        font.family: Theme.fontFamily
                        font.pixelSize: Math.round(root.smallTs * 0.9)
                    }
                }
            }

            TapHandler {
                longPressThreshold: 0.5
                // (a tap on "+" is the button's: both handlers see it)
                function onPlus(p) {
                    return plus.visible && plus.contains(plus.mapFromItem(row, p.position))
                }
                onTapped: (p) => { if (!onPlus(p)) root.mx.tapRow(row.index) }
                onLongPressed: if (!onPlus(point)) root.mx.longPressRow(row.index)
            }
            WheelHandler { onWheel: event => root.mx.nudgeDepth(row.index, event.angleDelta.y > 0 ? 1 : -1) }

            // "+": a source for a target, a target for a source
            Rectangle {
                id: plus
                objectName: "modMatrixPlus"
                visible: row.modelData.plus
                width: visible ? Math.round(row.height * 0.8) : 0
                height: width
                anchors.verticalCenter: parent.verticalCenter
                x: row.binding || row.kind === "item" ? row.indent + root.m + cells.width * root.col.item - width - root.m
                                                      : parent.width - width - root.m
                radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 2) : 0
                color: plusTap.pressed ? Theme.select : Theme.panel
                border.color: Theme.frame
                border.width: 1
                Text {
                    anchors.centerIn: parent
                    text: "+"
                    color: plusTap.pressed ? Theme.selectText : Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: root.ts
                }
                TapHandler { id: plusTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: root.mx.plusRow(row.index) }
            }
        }
    }

    Text {
        anchors.centerIn: list
        width: list.width * 0.75
        visible: root.mx.empty
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: root.mx.emptyText
        color: Theme.textOff
        font.family: Theme.fontFamily
        font.pixelSize: root.ts
    }
}
