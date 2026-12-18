// A selector screen's side list in place of the info pane (screen.sideEntries: the daw layout's
// preset options beside the presets, docs/qt-daw-actions.md "Presets and banks"): a header with
// the title, rows as the list's (Panel, Label, the theme's list tokens; header entries as section
// titles), a current one selected; a tap: screen.sideSelect(index). Themes may override it
// (+<theme>/SelectorSide.qml)
import QtQuick

Item {
    id: side
    property var screen: null
    readonly property var entries: screen && screen.sideEntries !== undefined ? screen.sideEntries : []
    readonly property real rowHeight: Math.max(Theme.listRowHeight, Theme.fingerMinPx || 0)

    Panel {
        id: header
        width: parent.width
        height: side.rowHeight
        color: Theme.separator
        borderColor: Theme.listHeaderFrame
        borderWidth: Math.max(Theme.frameWidth, Theme.listHeaderFrame.a > 0 ? 1 : 0)
        Label {
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: Theme.listTextMargin
            elide: Text.ElideRight
            text: side.screen ? side.screen.sideTitle : ""
            color: Theme.separatorText
            size: Theme.listTextSize * 0.85
            title: true
        }
    }

    ListView {
        id: list
        anchors.top: header.bottom
        anchors.topMargin: Theme.listSpacing
        width: parent.width
        anchors.bottom: parent.bottom
        clip: true
        spacing: Theme.listSpacing
        boundsBehavior: Flickable.StopAtBounds
        model: side.entries
        // the current bank in view when the list changes
        onCountChanged: Qt.callLater(showCurrent)
        function showCurrent() {
            for (let i = 0; i < side.entries.length; i++)
                if (side.entries[i].current) {
                    positionViewAtIndex(i, ListView.Contain)
                    return
                }
        }
        Connections {
            target: side.screen
            ignoreUnknownSignals: true
            function onSideChanged() { Qt.callLater(list.showCurrent) }
        }

        delegate: Panel {
            id: row
            required property int index
            required property var modelData
            readonly property bool current: !!modelData.current
            readonly property bool header: !!modelData.header
            width: list.width
            height: header ? Math.round(side.rowHeight * 0.7) : side.rowHeight
            color: header ? Theme.separator : (current ? Theme.select : Theme.listRowFill)
            borderColor: header ? Theme.listHeaderFrame : Theme.listRowFrame
            borderWidth: header ? Math.max(Theme.frameWidth, Theme.listHeaderFrame.a > 0 ? 1 : 0) : Theme.frameWidth
            button: !header
            Label {
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: Theme.listTextMargin
                elide: Text.ElideRight
                text: row.modelData.title
                color: row.header ? Theme.separatorText : (row.current ? Theme.selectText : Theme.text)
                size: Theme.listTextSize * (row.header ? 0.85 : 1)
                title: true
            }
            TapHandler {
                enabled: !row.header
                onTapped: if (side.screen) side.screen.sideSelect(row.index)
            }
        }
    }
}
