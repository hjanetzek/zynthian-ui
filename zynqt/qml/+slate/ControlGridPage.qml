// slate: a page of chain control's grid (ControlGrid, docs/qt-control-grid.md) under a title
// band (no frame, no outline): a g2 band with the title centred in caps in the section colour and
// the section small at the right in the secondary text colour; the selected page (the encoders
// turn it) has the band in select, its texts white. A processor without pages says so. Same
// properties as tk's ControlGridPage.
import QtQuick
import ".."

Item {
    id: root

    property string title
    property string section
    property int sectionIndex: 0
    property bool selected: false
    property bool first: false
    property bool empty: false
    property color accent: Theme.select
    property real headerHeight: 16
    readonly property real textSize: Math.max(8, headerHeight * 0.66) / Theme.fontScale

    function shade(c, k) { return Qt.rgba(c.r * k, c.g * k, c.b * k, 1) }

    // the title band
    Rectangle {
        width: parent.width
        height: root.headerHeight
        radius: Theme.barRadius
        color: root.selected ? Theme.select : Theme.g2
    }
    Label {
        id: titleText
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(implicitWidth, parent.width - 2 * sectionText.width - 24)
        height: root.headerHeight
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
        text: root.title
        elide: Text.ElideRight
        color: root.selected ? Theme.selectText : root.accent
        size: root.textSize
        title: true
    }
    Label {
        id: sectionText
        anchors.right: parent.right
        anchors.rightMargin: 6
        height: root.headerHeight
        verticalAlignment: Text.AlignVCenter
        width: Math.min(implicitWidth, parent.width * 0.25)
        text: root.section
        elide: Text.ElideRight
        color: root.selected ? Theme.selectText : Theme.textOff
        size: root.textSize * 0.8
    }

    Label {
        visible: root.empty
        anchors.centerIn: parent
        anchors.verticalCenterOffset: root.headerHeight / 2
        width: parent.width - 8
        horizontalAlignment: Text.AlignHCenter
        text: "No controllers"
        elide: Text.ElideRight
        color: Theme.textOff
        size: root.textSize
    }
}
