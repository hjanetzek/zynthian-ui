// The theme playground's stand-in for the widget shim's TkWidgetArea.qml (zynwidgets): loaded by
// ChainControlScreen.qml's tkArea Loader with the same properties (contentWidth, areaY,
// areaHeight, tkShown, barColor, textColor, fontFamily, hostViewSwitch) and the same bars: one
// above the widget that collapses it, one at the bottom while collapsed that brings it back;
// neither with hostViewSwitch (the daw layout: the top bar's view button). The widget is made up:
// a row of pads and an envelope.
import QtQuick

Item {
    id: root
    property var view: null
    readonly property var area: parent
    readonly property bool hostSwitch: root.area.hostViewSwitch === true
    readonly property int barHeight: hostSwitch ? 0 : 24
    readonly property bool active: view !== null && view.active

    Rectangle {
        id: frame
        objectName: "fakeWidgetFrame"
        x: 0
        y: root.area.areaY
        width: root.area.contentWidth
        height: root.area.areaHeight
        visible: root.active && root.area.tkShown
        color: "#000000"
        MouseArea { anchors.fill: parent }

        Rectangle {
            id: bar
            objectName: "fakeWidgetBar"
            visible: !root.hostSwitch
            width: parent.width
            height: root.barHeight
            color: root.area.barColor
            Text {
                anchors.fill: parent
                anchors.leftMargin: 8
                verticalAlignment: Text.AlignVCenter
                color: root.area.textColor
                font.family: root.area.fontFamily
                font.pixelSize: 13
                text: root.view ? root.view.title : ""
            }
            Text {
                anchors.right: parent.right
                width: root.barHeight + 8
                height: parent.height
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                color: root.area.textColor
                font.pixelSize: 16
                text: "▾"
            }
            TapHandler { onTapped: root.view.toggleCollapsed() }
        }

        // The made-up widget: pads along the top, an envelope below
        Item {
            id: content
            objectName: "fakeWidgetContent"
            x: 0
            y: bar.visible ? bar.height : 0
            width: parent.width
            height: parent.height - y
            Row {
                id: pads
                x: Math.round(content.width * 0.03)
                y: Math.round(content.height * 0.05)
                spacing: Math.round(content.width * 0.015)
                Repeater {
                    model: 8
                    Rectangle {
                        required property int index
                        width: Math.floor((content.width * 0.94 - 7 * pads.spacing) / 8)
                        height: Math.round(content.height * 0.3)
                        radius: 6
                        color: Qt.hsla(0.08 + index * 0.07, 0.6, index === 1 ? 0.5 : 0.25, 1)
                        Text {
                            anchors.centerIn: parent
                            text: ["BD", "BD2", "TOM", "TOM2", "SN", "SN2", "CY", "HH"][parent.index]
                            color: "#ffffff"
                            font.family: root.area.fontFamily
                            font.pixelSize: Math.round(parent.height * 0.18)
                        }
                    }
                }
            }
            Canvas {
                x: pads.x
                y: pads.y + pads.height + Math.round(content.height * 0.08)
                width: content.width - 2 * pads.x
                height: content.height - y - Math.round(content.height * 0.06)
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onPaint: {
                    const c = getContext("2d")
                    c.reset()
                    c.strokeStyle = "#333333"
                    c.lineWidth = 1
                    for (let i = 1; i < 4; i++) {
                        c.beginPath(); c.moveTo(0, height * i / 4); c.lineTo(width, height * i / 4); c.stroke()
                    }
                    c.strokeStyle = "#e08a2b"
                    c.lineWidth = 3
                    c.beginPath()
                    c.moveTo(0, height)
                    c.lineTo(width * 0.05, height * 0.05)
                    c.bezierCurveTo(width * 0.2, height * 0.5, width * 0.4, height * 0.9, width, height * 0.98)
                    c.stroke()
                }
            }
        }
    }

    // Collapsed: a bar at the bottom of the content area brings it back (the keypad layout)
    Rectangle {
        objectName: "fakeWidgetRestoreBar"
        visible: root.active && root.view.collapsed && !root.hostSwitch
        x: 0
        y: root.area.height - height
        width: root.area.contentWidth
        height: root.barHeight
        color: root.area.barColor
        Text {
            anchors.fill: parent
            anchors.leftMargin: 8
            verticalAlignment: Text.AlignVCenter
            color: root.area.textColor
            font.family: root.area.fontFamily
            font.pixelSize: 13
            text: "▴ " + (root.view ? root.view.title : "")
        }
        TapHandler { onTapped: root.view.toggleCollapsed() }
    }
}
