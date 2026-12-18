// The pattern editor's toolbar buttons, shared by every theme (PatternToolbar.qml places them):
// undo, redo (held: all), CC / notes, the note-entry values (the CC view: the CC number), SELECT
// (held: all notes) and, while selecting, COPY, CUT, DEL, EDIT (the note edit overlay), CLEAR;
// then the pattern's title (the edit mode's while one is on).
// touch (the daw layout, docs/qt-daw-actions.md): buttons of at least the finger size, the
// selection's ± (a drag adds / removes) and CLEAR, the entry values hidden while selecting; play,
// record and the menu are the bar's (transport, OPT). transport: ▶ ● and Menu (the keypad
// layout's classic toolbar, as before).
import QtQuick

Row {
    id: root

    property var pe: zyn.patternEditor
    property bool touch: false
    property bool transport: !touch
    readonly property int toolHeight: touch ? Math.max(Theme.fingerMinPx, 40) : 48
    readonly property bool hasSelection: pe.selectedCount > 0 || pe.block.length === 4

    height: toolHeight
    spacing: 6 * k
    enabled: !pe.noteEditOpen
    opacity: enabled ? 1 : 0.5
    // Narrower windows (800 px): the buttons shrink with the width (made for 960), down to the
    // finger size by touch
    readonly property real k: Math.min(1, width / 1000)

    ToolButton {
        visible: root.transport
        text: root.pe.playing ? "■ Stop" : "▶ Play"; baseWidth: 120; on: root.pe.playing
        onTapped: root.pe.togglePlayback()
    }
    ToolButton {
        visible: root.transport
        text: "● Rec"; baseWidth: 90; on: root.pe.recording; onColor: Theme.buttonRecord
        onTapped: root.pe.toggleRecording()
    }
    ToolButton { text: "Undo"; onTapped: root.pe.undo(); onHeld: root.pe.undoAll() }
    ToolButton { text: "Redo"; onTapped: root.pe.redo(); onHeld: root.pe.redoAll() }
    ToolButton { text: root.pe.ccMode ? "Notes" : "CC"; baseWidth: 80; onTapped: root.pe.toggleCcMode() }
    ToolButton {
        // while selecting by touch the room goes to the selection's tools
        visible: !(root.touch && root.pe.selectMode)
        text: root.pe.ccMode ? root.pe.ccTitle : root.pe.entryText
        keepCase: true
        baseWidth: 230
        onTapped: root.pe.ccMode ? root.pe.pickCc() : root.pe.entryOptions()
    }
    ToolButton {
        visible: !root.pe.ccMode
        text: "Select"; baseWidth: 90; on: root.pe.selectMode
        onTapped: root.pe.toggleSelectMode(); onHeld: root.pe.selectAll()
    }
    ToolButton {
        visible: root.touch && root.pe.selectMode && !root.pe.hasCopy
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
        visible: root.touch && root.pe.selectMode; active: root.hasSelection
        text: root.pe.selectedCount > 0 ? "Edit " + root.pe.selectedCount : "Edit"; baseWidth: 80
        onTapped: root.pe.editSelection()
    }
    ToolButton {
        visible: root.touch && root.pe.selectMode; active: root.hasSelection
        text: "Clear"; baseWidth: 80; onTapped: root.pe.clearSelection()
    }
    ToolButton { visible: root.transport; text: "Menu"; onTapped: root.pe.menu() }
    Label {
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, root.width - x)
        elide: Text.ElideRight
        text: root.pe.modeTitle !== "" ? root.pe.modeTitle : root.pe.title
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
