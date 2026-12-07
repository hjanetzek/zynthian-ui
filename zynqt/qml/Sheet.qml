// A side sheet over the screens (layouts with sheets: daw; Main.qml shows the options list in it):
// the screen under it stays visible behind a scrim. A tap on the scrim, the close button or a swipe
// towards the edge closes it: each emits dismissed(), which Main.qml turns into BACK
// (zyn.dismissSheet), so closing a sheet is what closing its screen always was. body: where the
// sheet's content goes. Themes may override this file (+<theme>/Sheet.qml).
import QtQuick

Item {
    id: sheet

    property bool open: false
    property string title: ""
    readonly property alias body: body
    signal dismissed

    visible: open
    // A swipe of 30 % of the sheet's width, or a fling, closes it
    readonly property real dragOffset: drag.active ? Math.max(0, drag.activeTranslation.x) : 0

    Rectangle {
        id: scrim
        anchors.fill: parent
        color: Theme.dim
        opacity: 0.6 * (1 - sheet.dragOffset / Math.max(1, panel.width))
        // modal: touches and wheel events stay here (not the screen below); a tap closes the sheet
        MouseArea {
            anchors.fill: parent
            onClicked: sheet.dismissed()
            onWheel: (wheel) => wheel.accepted = true
        }
    }

    Rectangle {
        id: panel
        width: Math.min(sheet.width, Theme.sheetWidth)
        height: sheet.height
        x: sheet.width - width + sheet.dragOffset
        color: Theme.sheetBackground
        // touches on the sheet stay on it (not the scrim)
        MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = false }

        Rectangle {
            // the edge towards the screen
            width: Math.max(1, Theme.frameWidth)
            height: parent.height
            color: Theme.sheetEdge
        }

        Item {
            id: header
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: Math.max(1, Theme.frameWidth)
            height: Math.round(Theme.barHeight * 0.85)
            Rectangle { anchors.fill: parent; color: Theme.background }
            Label {
                anchors.left: parent.left
                anchors.leftMargin: Theme.listTextMargin
                anchors.right: close.left
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight
                text: sheet.title
                color: Theme.text
                size: Theme.listTextSize
                title: true
            }
            BarButton {
                id: close
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: height
                key: 12          // BACK's plate and LED
                glyph: ""
                onTapped: sheet.dismissed()
            }
        }

        Item {
            id: body
            anchors.left: parent.left
            anchors.leftMargin: Math.max(1, Theme.frameWidth)
            anchors.right: parent.right
            anchors.top: header.bottom
            anchors.bottom: parent.bottom
        }
    }

    // The swipe: over the whole sheet, on top so it sees every touch (a passive grab: taps and the
    // list's vertical flicks still reach the content), taking over once the touch moves sideways
    Item {
        x: sheet.width - panel.width   // where the sheet rests (not following the drag)
        width: panel.width
        height: panel.height
        DragHandler {
            id: drag
            target: null
            yAxis.enabled: false
            // the last movement (the translation is reset when the drag ends)
            property real lastDx: 0
            property real lastVx: 0
            onActiveTranslationChanged: if (active) lastDx = activeTranslation.x
            onCentroidChanged: if (active) lastVx = centroid.velocity.x
            onActiveChanged: {
                if (active) {
                    lastDx = 0
                    lastVx = 0
                } else if (lastDx > 0.3 * panel.width || (lastDx > 20 && lastVx > 1000)) {
                    sheet.dismissed()
                }
            }
        }
    }
}
