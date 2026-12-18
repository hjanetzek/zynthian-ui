// The pattern editor's note edit overlay (docs/qt-daw-actions.md "Editing notes"): the parameters of
// the notes it edits (EDIT: the selected notes; a long press in the daw layout: that note), applied
// live to all of them. A row per control (pe.noteEditRows): its name, − / ‹, the value (a slider
// for numbers: the common value, or the notes' range while they differ, "mixed lo–hi"), + / ›.
// A slider sets every note to its value; − + nudge each note (transpose: a semitone); options step
// every note. Cancel (BACK) restores the pattern as it was when the overlay opened, OK, Done or a
// tap outside keep the changes (one undo step). The knobs: 3 the row (lit), 2 its value; SELECT OK.
// Shared by every theme: colours and sizes from the theme (panel, frame, selection, finger size).
import QtQuick

Item {
    id: root

    property var pe: zyn.patternEditor
    readonly property int rowH: Math.max(Theme.fingerMinPx, 30)
    readonly property int buttonW: Math.max(Theme.fingerMinPx, 36)

    visible: pe.noteEditOpen

    // Outside the sheet: a tap keeps the changes and closes it
    Rectangle {
        anchors.fill: parent
        color: Qt.rgba(0, 0, 0, 0.45)
        MouseArea {
            anchors.fill: parent
            onClicked: root.pe.noteEditClose(true)
        }
    }

    Panel {
        id: sheet
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.margins: 4
        width: Math.min(parent.width - 8, Math.max(parent.width * 0.6, 420))
        color: Theme.sheetBackground
        borderColor: Theme.sheetEdge
        // takes the presses (the outside's tap is below)
        MouseArea { anchors.fill: parent }

        Item {
            id: header
            x: 6
            width: parent.width - 12
            height: root.rowH + 8
            Label {
                anchors.left: parent.left
                anchors.right: cancel.left
                anchors.rightMargin: 6
                anchors.verticalCenter: parent.verticalCenter
                text: root.pe.noteEditTitle
                elide: Text.ElideRight
                body: true
                size: 18
                title: true
            }
            SheetButton {
                id: cancel
                anchors.right: ok.left
                anchors.rightMargin: 6
                anchors.verticalCenter: parent.verticalCenter
                text: "Cancel"
                width: Math.max(root.buttonW * 2, 90)
                onTapped: root.pe.noteEditClose(false)
            }
            SheetButton {
                id: ok
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: "OK"
                lit: true
                width: Math.max(root.buttonW * 2, 70)
                onTapped: root.pe.noteEditClose(true)
            }
        }

        ListView {
            id: list
            x: 6
            y: header.height
            width: parent.width - 12
            height: parent.height - y - 6
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            model: root.pe.noteEditRows
            currentIndex: root.pe.noteEditRow
            onCurrentIndexChanged: positionViewAtIndex(currentIndex, ListView.Contain)
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                readonly property var r: modelData
                readonly property bool num: r.kind === "num"
                width: list.width
                height: root.rowH
                radius: 3
                color: index === root.pe.noteEditRow ? Theme.selectionFill : "transparent"

                Label {
                    id: name
                    x: 4
                    width: Math.floor(row.width * 0.3)
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.r.name
                    elide: Text.ElideRight
                    body: true
                    size: 15
                }
                SheetButton {
                    id: minus
                    anchors.left: name.right
                    anchors.verticalCenter: parent.verticalCenter
                    width: root.buttonW
                    height: root.rowH - 4
                    text: row.r.kind === "options" ? "‹" : "−"
                    repeat: row.r.kind !== "options"
                    onTapped: { root.pe.setNoteEditRow(row.index); root.pe.noteEditNudge(row.r.key, -1) }
                }
                // The value: a slider for numbers (the common value, or the range when mixed)
                Item {
                    id: value
                    anchors.left: minus.right
                    anchors.right: plus.left
                    anchors.leftMargin: 4
                    anchors.rightMargin: 4
                    height: parent.height - 6
                    anchors.verticalCenter: parent.verticalCenter
                    readonly property real span: Math.max(1e-6, row.r.max - row.r.min)
                    function frac(v) { return Math.max(0, Math.min(1, (v - row.r.min) / span)) }
                    Rectangle {
                        visible: row.num
                        anchors.fill: parent
                        radius: 3
                        color: Theme.keyBackground
                        border.color: Theme.frame
                        border.width: 1
                        Rectangle {
                            // common: filled up to the value; mixed: a band from lowest to highest
                            x: row.r.mixed ? value.frac(row.r.lo) * parent.width : 0
                            width: Math.max(row.r.mixed ? 3 : 0,
                                            (value.frac(row.r.hi) - (row.r.mixed ? value.frac(row.r.lo) : 0)) * parent.width)
                            height: parent.height
                            radius: 3
                            color: row.r.mixed ? Theme.selectionFill : Theme.buttonOn
                            border.color: row.r.mixed ? Theme.selectionFrame : "transparent"
                            border.width: row.r.mixed ? 1 : 0
                        }
                    }
                    Label {
                        anchors.centerIn: parent
                        width: Math.min(implicitWidth, parent.width - 4)
                        elide: Text.ElideRight
                        text: row.r.text
                        color: row.r.mixed ? Theme.textOff : Theme.text
                        font.italic: row.r.mixed
                        body: true
                        size: 15
                    }
                    MouseArea {
                        enabled: row.num
                        anchors.fill: parent
                        preventStealing: true
                        function set(x) {
                            const f = Math.max(0, Math.min(1, x / width))
                            const step = row.r.step || 1
                            const v = row.r.min + Math.round(f * value.span / step) * step
                            root.pe.noteEditSet(row.r.key, v)
                        }
                        onPressed: (mouse) => { root.pe.setNoteEditRow(row.index); set(mouse.x) }
                        onPositionChanged: (mouse) => set(mouse.x)
                    }
                }
                SheetButton {
                    id: plus
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    width: root.buttonW
                    height: root.rowH - 4
                    text: row.r.kind === "options" ? "›" : "+"
                    repeat: row.r.kind !== "options"
                    onTapped: { root.pe.setNoteEditRow(row.index); root.pe.noteEditNudge(row.r.key, 1) }
                }
            }
        }
    }

    // A button of the sheet (themed plate); repeat: held, it repeats (the nudges)
    component SheetButton: Panel {
        id: b
        property alias text: label.text
        property bool lit: false
        property bool repeat: false
        signal tapped
        height: root.rowH
        button: true
        radius: 4
        color: area.pressed ? Theme.keyText : (lit ? Theme.buttonOn : Theme.keyBackground)
        Label {
            id: label
            anchors.centerIn: parent
            color: b.lit && !area.pressed ? Theme.buttonOnText : Theme.text
            size: 16
        }
        MouseArea {
            id: area
            anchors.fill: parent
            preventStealing: true
            // nudges act on the press and repeat while held; the others on the click
            onPressed: if (b.repeat) { b.tapped(); repeater.interval = 450; repeater.start() }
            onClicked: if (!b.repeat) b.tapped()
            onReleased: repeater.stop()
            onCanceled: repeater.stop()
        }
        Timer {
            id: repeater
            repeat: true
            onTriggered: { interval = 90; b.tapped() }
        }
    }
}
