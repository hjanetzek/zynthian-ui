// The detail view of one controller (docs/qt-grid-layout.md "Modulation", docs/modulation.md
// "UX"), over chain control in every layout: opened by a long press on a cell of the Grid
// layout or by the controller options' "Modulation...". At the left a bigger control (the
// theme's ControlCell with the modulation marker; drag or wheel: the base value) and its MIDI
// learn (chain / global learn, the options); at the right its modulation bindings (the source's
// live value, depth as a bipolar fader, mode modulate / set, remove) and the sources to add
// (this chain's lanes first, the modulation chains' ZM modulators, other chains' lanes), "Add
// Modulator" (SELECT: the modulator picker of ADD -> Modulation, its output bound), learn: move a
// source or a MIDI CC. A tap on a source binds it at depth 0.5. BACK or Close ends it. The model is
// ChainControl.modulation (zynqt/screens/modulation.py).
import QtQuick

Rectangle {
    id: root
    property var cc: zyn.chainControl
    readonly property var mv: cc.modulation
    readonly property real m: Math.max(4, Math.round(width * 0.01))
    readonly property real rowH: Math.max(28, Math.min(48, Math.round(height * 0.085)))
    readonly property real ts: Math.max(Theme.tkPx(8), Math.round(rowH * 0.42))

    visible: mv.shown
    color: Theme.background
    z: 20

    // touch stays here (nothing below gets a press while the view is shown)
    MouseArea { anchors.fill: parent; onWheel: wheel => wheel.accepted = true }

    // A centred bar of a value (-1..1 bipolar from the middle, 0..1 from the left)
    component ValueBar: Rectangle {
        property real value: 0
        property bool bipolar: true
        property color tint: Theme.controlGridModulation
        color: Theme.panelHighlight
        Rectangle {
            readonly property real zero: parent.bipolar ? 0.5 : 0
            readonly property real pos: parent.bipolar ? (Math.max(-1, Math.min(1, parent.value)) + 1) / 2 : Math.max(0, Math.min(1, parent.value))
            x: parent.width * Math.min(zero, pos)
            width: Math.max(2, parent.width * Math.abs(pos - zero))
            height: parent.height
            color: parent.tint
        }
    }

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

    // Header: processor and controller, Close
    Item {
        id: header
        x: root.m
        y: root.m
        width: root.width - 2 * root.m
        height: root.rowH
        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - closeBtn.width - root.m
            elide: Text.ElideRight
            text: (root.mv.processorName ? root.mv.processorName + "  ›  " : "") + root.mv.title
            color: root.mv.titleOff ? Theme.textOff : Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: Math.round(root.ts * 1.15)
        }
        Btn { id: closeBtn; anchors.right: parent.right; text: "Close"; onTapped: root.mv.close() }
    }

    // Left: the control and its MIDI learn
    Item {
        id: left
        x: root.m
        y: header.y + header.height + root.m
        width: Math.round(root.width * 0.33)
        height: root.height - y - root.m

        Item {
            id: big
            width: parent.width
            height: Math.min(Math.round(width * 0.75), parent.height - learnCol.height - root.m)
            ControlCell {
                anchors.fill: parent
                ctrl: root.mv.ctrl
                accent: Theme.select
            }
            ModulationMarker { ctrl: root.mv.ctrl }
            DragHandler {
                target: null
                xAxis.enabled: Theme.uiSideways
                yAxis.enabled: !Theme.uiSideways
                property real lastY: 0
                onActiveChanged: lastY = 0
                onTranslationChanged: {
                    const steps = Math.trunc((lastY - Theme.localDrag(big, centroid).y) / 8)
                    if (steps !== 0) {
                        root.mv.nudgeBase(steps)
                        lastY -= steps * 8
                    }
                }
            }
            WheelHandler { onWheel: event => root.mv.nudgeBase(event.angleDelta.y > 0 ? 1 : -1) }
        }

        Column {
            id: learnCol
            anchors.bottom: parent.bottom
            width: parent.width
            spacing: root.m
            Text {
                width: parent.width
                text: "MIDI learn" + (root.mv.ctrl.bindText ? ":  " + root.mv.ctrl.bindText : "")
                      + (root.mv.canLearn ? "" : " (from the control's page)")
                color: Theme.textOff
                font.family: Theme.fontFamily
                font.pixelSize: root.ts
            }
            Row {
                spacing: root.m
                visible: root.mv.canLearn
                Btn { text: "Chain learn"; width: (learnCol.width - root.m) / 2; onTapped: root.mv.midiLearn(1) }
                Btn { text: "Global learn"; width: (learnCol.width - root.m) / 2; onTapped: root.mv.midiLearn(2) }
            }
            Btn { visible: root.mv.canLearn; text: "Options..."; width: learnCol.width; onTapped: root.mv.options() }
        }
    }

    // Right: bindings and sources
    Item {
        id: right
        x: left.x + left.width + 2 * root.m
        y: left.y
        width: root.width - x - root.m
        height: left.height

        Text {
            visible: !root.mv.supported
            width: parent.width
            wrapMode: Text.WordWrap
            text: "No modulation: " + root.mv.reason
            color: Theme.textOff
            font.family: Theme.fontFamily
            font.pixelSize: root.ts
        }

        Column {
            id: bindingsCol
            visible: root.mv.supported
            width: parent.width
            spacing: root.m
            Text {
                text: root.mv.bindings.length ? "Modulation" : "Modulation: tap a source to bind it"
                color: Theme.textOff
                font.family: Theme.fontFamily
                font.pixelSize: root.ts
            }
            Repeater {
                model: root.mv.bindings
                Rectangle {
                    id: brow
                    required property int index
                    required property var modelData
                    readonly property real depth: root.mv.bindingDepths[index] !== undefined ? root.mv.bindingDepths[index] : 0
                    readonly property bool selected: index === root.mv.selectedBinding
                    width: bindingsCol.width
                    height: root.rowH
                    color: Theme.panel
                    border.color: selected ? Theme.controlGridModulation : "transparent"
                    border.width: selected ? 2 : 0
                    radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 4) : 0

                    // source: name and live value
                    Item {
                        id: srcPart
                        x: root.m
                        width: Math.round(parent.width * 0.32)
                        height: parent.height
                        Text {
                            y: 2
                            width: parent.width
                            elide: Text.ElideRight
                            text: brow.modelData.name
                            color: brow.modelData.present ? Theme.text : Theme.textOff
                            font.family: Theme.fontFamily
                            font.pixelSize: Math.round(root.ts * 0.9)
                        }
                        ValueBar {
                            width: parent.width
                            height: Math.max(3, Math.round(parent.height * 0.12))
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 4
                            bipolar: brow.modelData.bipolar
                            value: root.mv.bindingValues[brow.index] !== undefined ? root.mv.bindingValues[brow.index] : 0
                        }
                        TapHandler { onTapped: { root.mv.selectBinding(brow.index); root.mv.sourceOptions(brow.index) } }
                    }
                    // depth: a bipolar fader (drag; the middle is 0)
                    Rectangle {
                        id: fader
                        x: srcPart.x + srcPart.width + root.m
                        width: parent.width - x - modeBtn.width - delBtn.width - 3 * root.m
                        height: parent.height - 8
                        anchors.verticalCenter: parent.verticalCenter
                        color: Theme.panelHighlight
                        Rectangle {
                            readonly property real pos: (brow.depth + 1) / 2
                            x: fader.width * Math.min(0.5, pos)
                            width: Math.max(2, fader.width * Math.abs(pos - 0.5))
                            height: parent.height
                            color: Theme.controlGridModulation
                            opacity: 0.8
                        }
                        Rectangle { x: fader.width / 2 - 1; width: 2; height: parent.height; color: Theme.textOff }
                        Text {
                            anchors.centerIn: parent
                            text: (brow.depth >= 0 ? "+" : "") + brow.depth.toFixed(2)
                            color: Theme.text
                            font.family: Theme.fontFamily
                            font.pixelSize: Math.round(root.ts * 0.9)
                        }
                        MouseArea {
                            anchors.fill: parent
                            preventStealing: true
                            function apply(x) {
                                let d = Math.max(-1, Math.min(1, 2 * x / width - 1))
                                if (Math.abs(d) < 0.03)
                                    d = 0
                                root.mv.setDepth(brow.index, d)
                            }
                            onPressed: mouse => apply(mouse.x)
                            onPositionChanged: mouse => apply(mouse.x)
                            onWheel: wheel => root.mv.nudgeDepth(brow.index, wheel.angleDelta.y > 0 ? 1 : -1)
                        }
                    }
                    Btn {
                        id: modeBtn
                        anchors.right: delBtn.left
                        anchors.rightMargin: root.m
                        anchors.verticalCenter: parent.verticalCenter
                        height: parent.height - 8
                        width: Math.round(root.rowH * 1.6)
                        text: brow.modelData.mode === "set" ? "Set" : "Mod"
                        lit: brow.modelData.mode === "set"
                        onTapped: root.mv.toggleMode(brow.index)
                    }
                    Btn {
                        id: delBtn
                        anchors.right: parent.right
                        anchors.rightMargin: root.m
                        anchors.verticalCenter: parent.verticalCenter
                        height: parent.height - 8
                        width: height
                        text: "✕"
                        onTapped: root.mv.removeBinding(brow.index)
                    }
                }
            }
        }

        // A new modulator (SELECT), learn: always shown, above the sources (a long list scrolls)
        Row {
            id: addRow
            visible: root.mv.supported
            y: bindingsCol.height + root.m
            width: parent.width
            spacing: root.m
            Btn { text: "Add Modulator"; lit: true; width: (addRow.width - root.m) / 2; onTapped: root.mv.addModulator() }
            Btn { text: "Learn source..."; width: (addRow.width - root.m) / 2; onTapped: root.mv.learnSource() }
        }

        // The sources to add
        Flickable {
            id: srcFlick
            visible: root.mv.supported
            y: addRow.y + addRow.height + root.m
            width: parent.width
            height: parent.height - y
            clip: true
            contentHeight: srcFlow.height
            boundsBehavior: Flickable.StopAtBounds
            Flow {
                id: srcFlow
                width: srcFlick.width
                spacing: root.m
                Repeater {
                    model: root.mv.sources
                    Item {
                        id: src
                        required property int index
                        required property var modelData
                        readonly property bool head: modelData.groupName !== ""
                        width: srcFlow.width
                        height: (head ? headText.height + 2 : 0) + tile.height
                        // (a group's first tile starts a line with its group's name)
                        Text {
                            id: headText
                            visible: src.head
                            text: src.modelData.groupName
                            color: Theme.textOff
                            font.family: Theme.fontFamily
                            font.pixelSize: Math.round(root.ts * 0.85)
                            height: visible ? implicitHeight : 0
                        }
                        Rectangle {
                            id: tile
                            y: src.head ? headText.height + 2 : 0
                            width: srcFlow.width
                            height: root.rowH
                            color: srcTap.pressed ? Theme.select : Theme.panel
                            border.color: root.mv.sourceMoving[src.index] ? Theme.controlGridModulation : "transparent"
                            border.width: 1
                            radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 4) : 0
                            Text {
                                x: root.m
                                anchors.verticalCenter: parent.verticalCenter
                                width: parent.width * 0.6 - root.m
                                elide: Text.ElideRight
                                text: src.modelData.name
                                color: Theme.text
                                font.family: Theme.fontFamily
                                font.pixelSize: root.ts
                            }
                            ValueBar {
                                x: parent.width * 0.6
                                width: parent.width * 0.4 - root.m
                                height: Math.max(4, Math.round(parent.height * 0.18))
                                anchors.verticalCenter: parent.verticalCenter
                                bipolar: src.modelData.bipolar
                                value: root.mv.sourceValues[src.index] !== undefined ? root.mv.sourceValues[src.index] : 0
                            }
                            TapHandler { id: srcTap; gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: root.mv.addSource(src.modelData.id) }
                        }
                    }
                }
            }
        }
    }
}
