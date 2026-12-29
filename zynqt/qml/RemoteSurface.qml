import QtQuick
import ZynRemote 1.0

// Remote mode (zynqt/remote.py): this kit controls another zynthian; its screen's list, a bar on top.
// A chain's special mode (S2, e.g. a norns chain): the "screen" page its screen maximized, "screen+arc"
// the screen with the arc's rings in the corners beside the encoders (ring n by encoder n: 0 top left
// (layer), 1 bottom left (back), 2 top right (learn), 3 bottom right (select), as the V4 kit's), "arc"
// the rings 2 x 2, large
Rectangle {
    id: surface
    color: "black"
    readonly property var link: zyn.remote
    readonly property real barH: Math.max(18, Math.round(height * 0.09))
    readonly property real ringSize: Math.min(width * 0.24, (height - barH) * 0.48)
    readonly property bool modeScreen: link.chainMode && link.screenShown
    readonly property bool arcPage: link.chainMode && link.page === "arc"
    readonly property bool arcShown: modeScreen && link.page === "screen+arc"

    // (taps don't fall through to the local screens)
    MouseArea { anchors.fill: parent }

    Rectangle {
        id: bar
        width: parent.width
        height: surface.barH
        color: link.local ? "#2d4d2d" : link.connected ? "#1f4d7a" : "#5a3a10"
        Text {
            id: barMode
            anchors.left: parent.left; anchors.leftMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            text: link.local ? "MODE · " + link.page.toUpperCase() + " · local"
                  : (link.connected ? (link.chainMode ? "MODE · " + link.page.toUpperCase() : "REMOTE")
                                    : "CONNECTING") + " · " + link.peer
            color: "white"; font.pixelSize: Math.round(surface.barH * 0.6); font.bold: true
        }
        Text {
            anchors.left: barMode.right; anchors.leftMargin: 12
            anchors.right: parent.right; anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideLeft
            text: link.local ? "" : link.title
            color: "white"; font.pixelSize: Math.round(surface.barH * 0.55)
        }
    }

    Item {
        id: body
        anchors.top: bar.bottom
        anchors.bottom: parent.bottom
        width: parent.width

        Repeater {
            model: 4
            ArcRingItem {
                visible: surface.arcShown && index < surface.link.rings
                link: surface.link
                ring: index
                width: surface.ringSize; height: surface.ringSize
                x: index < 2 ? 4 : body.width - width - 4
                y: index % 2 === 0 ? 4 : body.height - height - 4
            }
        }

        // the arc page: the rings 2 x 2, each in its encoder's quarter
        Grid {
            anchors.fill: parent
            anchors.margins: 4
            visible: surface.arcPage
            rows: 2
            flow: Grid.TopToBottom      // (ring 0 top left, 1 bottom left, 2 top right, 3 bottom right)
            spacing: 4
            Repeater {
                model: 4
                ArcRingItem {
                    link: surface.link
                    ring: index
                    width: (body.width - 12) / 2
                    height: (body.height - 12) / 2
                }
            }
        }

        Item {
            id: middle
            visible: !surface.arcPage
            anchors.fill: parent
            anchors.leftMargin: surface.arcShown ? surface.ringSize + 8 : 6
            anchors.rightMargin: surface.arcShown ? surface.ringSize + 8 : 6
            anchors.topMargin: 4; anchors.bottomMargin: 4

            ChainScreenItem {
                anchors.fill: parent
                visible: surface.modeScreen && !surface.arcPage
                link: surface.link
            }

            ListView {
                id: list
                anchors.fill: parent
                visible: !surface.link.chainMode
                clip: true
                model: surface.link.lines
                currentIndex: surface.link.selected
                highlightMoveDuration: 0
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: height * 0.3
                preferredHighlightEnd: height * 0.7
                delegate: Rectangle {
                    width: ListView.view.width
                    height: Math.max(16, Math.round(surface.height * 0.075))
                    readonly property bool section: String(modelData).indexOf("> ") === 0
                    color: index === surface.link.selected ? "#2f6aa3" : "transparent"
                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        x: 6
                        width: parent.width - 12
                        elide: Text.ElideRight
                        text: section ? String(modelData).substring(2) : modelData
                        color: section ? "#9ab" : "white"
                        font.pixelSize: Math.round(parent.height * 0.7)
                        font.bold: section
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: !surface.link.chainMode && surface.link.lines.length === 0
                text: surface.link.connected ? surface.link.screen : "connecting..."
                color: "#aaa"
                font.pixelSize: Math.round(surface.height * 0.07)
            }
        }
    }
}
