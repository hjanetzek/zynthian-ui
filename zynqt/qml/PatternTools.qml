// The pattern editor's toolbar buttons, shared by every theme (PatternToolbar.qml places them).
// touch (the daw layout, docs/qt-daw-actions.md "The toolbar"): left SELECT (held: all notes) and,
// while selecting, + ADD / − REMOVE (what a drag does), COPY, CUT, DEL, EDIT (the note edit
// overlay), CLEAR; right [new notes (the CC view: the CC lane; Lanes mode: SHAPE, the note lane menu)]
// [LANES] [CC / NOTES] [PATTERN] (the pattern
// options, as OPT); the title between them. Buttons of at least the finger size; play, record,
// undo / redo are the bar's.
// The keypad layout (classic's toolbar, transport): ▶ ●, undo, redo (held: all), CC / notes, the
// note-entry values, SELECT, COPY, CUT, DEL, Menu, the title, as before.
import QtQuick

Item {
    id: root

    property var pe: zyn.patternEditor
    property bool touch: false
    readonly property int toolHeight: touch ? Math.max(Theme.fingerMinPx, 40) : 48
    readonly property bool hasSelection: pe.selectedCount > 0 || pe.block.length === 4
    readonly property string titleText: pe.modeTitle !== "" ? pe.modeTitle : pe.title

    height: toolHeight
    enabled: !pe.noteEditOpen
    opacity: enabled ? 1 : 0.5
    // Narrower windows (800 px): the buttons shrink with the width (made for 960), down to the
    // finger size by touch
    readonly property real k: Math.min(1, width / 1000)
    readonly property real gap: 6 * k

    // The keypad layout (classic's toolbar)
    Row {
        visible: !root.touch
        width: root.width
        height: root.height
        spacing: root.gap
        ToolButton {
            text: root.pe.playing ? "■ Stop" : "▶ Play"; baseWidth: 120; on: root.pe.playing
            onTapped: root.pe.togglePlayback()
        }
        ToolButton {
            text: "● Rec"; baseWidth: 90; on: root.pe.recording; onColor: Theme.buttonRecord
            onTapped: root.pe.toggleRecording()
        }
        ToolButton { text: "Undo"; onTapped: root.pe.undo(); onHeld: root.pe.undoAll() }
        ToolButton { text: "Redo"; onTapped: root.pe.redo(); onHeld: root.pe.redoAll() }
        ToolButton { text: root.pe.ccMode ? "Notes" : "CC"; baseWidth: 80; onTapped: root.pe.toggleCcMode() }
        ToolButton {
            visible: !root.pe.ccMode
            text: "Lanes"; baseWidth: 80; on: root.pe.lanesMode; onTapped: root.pe.toggleLanesMode()
        }
        ToolButton {
            text: root.pe.ccMode ? root.pe.ccTitle : (root.pe.lanesMode ? "Shape" : root.pe.entryText)
            keepCase: true
            baseWidth: root.pe.lanesMode ? 90 : 230
            onTapped: root.pe.ccMode ? root.pe.pickCc() : (root.pe.lanesMode ? root.pe.lanesMenu() : root.pe.entryOptions())
        }
        ToolButton {
            visible: !root.pe.ccMode
            text: "Select"; baseWidth: 90; on: root.pe.selectMode
            onTapped: root.pe.toggleSelectMode(); onHeld: root.pe.selectAll()
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Copy"; baseWidth: 80; onTapped: root.pe.copyBlock(false)
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Cut"; baseWidth: 70; onTapped: root.pe.copyBlock(true)
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Del"; baseWidth: 70; onTapped: root.pe.deleteBlock()
        }
        ToolButton { text: "Menu"; onTapped: root.pe.menu() }
        Title { width: Math.max(0, root.width - x) }
    }

    // The daw layout: the selection's tools at the left, the pattern's at the right
    Row {
        id: selectTools
        visible: root.touch
        height: root.height
        spacing: root.gap
        ToolButton {
            visible: !root.pe.ccMode
            text: "Select"; baseWidth: 90; on: root.pe.selectMode
            onTapped: root.pe.toggleSelectMode(); onHeld: root.pe.selectAll()
        }
        ToolButton {
            visible: root.pe.selectMode && !root.pe.hasCopy
            text: root.pe.selectRemove ? "− Remove" : "+ Add"; baseWidth: 100; keepCase: true
            on: root.pe.selectRemove; onColor: Theme.buttonRecord
            onTapped: root.pe.toggleSelectRemove()
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Copy"; baseWidth: 80; onTapped: root.pe.copyBlock(false)
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Cut"; baseWidth: 70; onTapped: root.pe.copyBlock(true)
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Del"; baseWidth: 70; onTapped: root.pe.deleteBlock()
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: root.pe.selectedCount > 0 ? "Edit " + root.pe.selectedCount : "Edit"; baseWidth: 80
            onTapped: root.pe.editSelection()
        }
        ToolButton {
            visible: root.pe.selectMode; active: root.hasSelection
            text: "Clear"; baseWidth: 80; onTapped: root.pe.clearSelection()
        }
    }
    Title {
        visible: root.touch
        anchors.left: selectTools.right
        anchors.leftMargin: root.gap + 4
        anchors.right: patternTools.left
        anchors.rightMargin: root.gap
    }
    Row {
        id: patternTools
        visible: root.touch
        anchors.right: parent.right
        height: root.height
        spacing: root.gap
        ToolButton {
            // the new notes' values (the note edit overlay); the CC view: the CC lane (its list).
            // Narrower while selecting: the room goes to the selection's tools
            text: root.pe.ccMode ? root.pe.ccTitle : (root.pe.lanesMode ? "Shape" : root.pe.entryText)
            keepCase: true
            baseWidth: root.pe.lanesMode ? 90 : (root.pe.selectMode ? 130 : 230)
            onTapped: root.pe.ccMode ? root.pe.pickCc() : (root.pe.lanesMode ? root.pe.lanesMenu() : root.pe.entryOptions())
        }
        // While selecting, one of LANES / CC (the room goes to the selection's tools): LANES in the Lanes mode
        ToolButton {
            visible: !root.pe.ccMode && (!root.pe.selectMode || root.pe.lanesMode)
            text: "Lanes"; baseWidth: 80; on: root.pe.lanesMode; onTapped: root.pe.toggleLanesMode()
        }
        ToolButton {
            visible: !(root.pe.selectMode && root.pe.lanesMode)
            text: root.pe.ccMode ? "Notes" : "CC"; baseWidth: 80; onTapped: root.pe.toggleCcMode()
        }
        ToolButton { text: "Pattern"; baseWidth: 100; onTapped: root.pe.menu() }
    }

    component Title: Label {
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        text: root.titleText
        color: Theme.textOff
        body: true
        size: 16
    }

    component ToolButton: Panel {
        id: button
        property alias text: label.text
        property bool on: false
        property bool active: true
        property color onColor: Theme.buttonOn
        property real baseWidth: 100
        property bool keepCase: false   // the entry and CC titles keep their case (else Theme.caps)
        signal tapped
        signal held
        width: Math.max(root.touch ? Theme.fingerPx : 0, baseWidth * root.k)
        height: parent.height
        radius: 4
        button: true
        opacity: active ? 1 : 0.35
        color: tap.pressed ? Theme.keyText : (on ? onColor : Theme.keyBackground)
        Label {
            id: label
            anchors.centerIn: parent
            color: button.on && !tap.pressed ? Theme.buttonOnText : Theme.text
            body: button.keepCase
            size: 16 * Math.max(0.8, root.k)
            width: Math.min(implicitWidth, button.width - 6)
            elide: Text.ElideRight
        }
        TapHandler {
            id: tap
            enabled: button.active
            gesturePolicy: TapHandler.ReleaseWithinBounds
            longPressThreshold: 0.8
            onTapped: button.tapped()
            onLongPressed: button.held()
        }
    }
}
