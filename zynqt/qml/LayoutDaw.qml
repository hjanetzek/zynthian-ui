// The touch DAW layout (zyn.layoutMode "daw"; docs/qt-layout-modes.md): for tablets and touch
// laptops, no keypad. The top bar as in the keypad layout (title, status: what Tk shows), and one
// bar along the bottom with everything the keypad's keys did that touch can't reach otherwise:
//
//   ← | MIXER CHAIN STEP ZS3 | (the screen's actions: later) | ⋯ ALT | TEMPO | ● ■ ▶ | ≡ ⓘ
//
// ← is BACK (shown when there is a screen to go back to); the panel switches show their screen and
// on it the second one (zyn.panelSwitch: Tk's custom switch rule, as the keypad's MIX and CTRL keys);
// ⋯ the screen's options (MENU, the OPT key); ALT, TEMPO (the METRO key) and the transport send the
// keypad keys' CUIAs, so the screens' own handling of them (pattern editor, audio player, widgets)
// is the same; ≡ the main menu, ⓘ the screen's help. Narrow windows (or screen scaling) shrink the
// buttons, then leave out the less needed ones (prio).
import QtQuick

Item {
    id: frame

    // Main.qml's window (LayoutKeypad.qml)
    property var shell

    readonly property real screensLeft: 0
    readonly property real screensTop: topBar.height
    readonly property real screensRight: 0
    readonly property real screensBottom: bar.height

    TopBar {
        id: topBar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: zyn.topBarShown ? (Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight) : 0
        visible: zyn.topBarShown
        barStart: 0
        frameColor: frame.shell.frameColor
        title: zyn.currentList ? zyn.currentList.title : frame.shell.screenTitle(zyn.currentScreen)
    }

    Rectangle {
        id: bar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Theme.barHeight
        color: Theme.barBackground

        // The buttons in bar order; key: the keypad key whose LED colours the label (transport,
        // ALT, OPT, BACK), fillKey: whose plate it takes (the panel switches: lit by the panel
        // shown, not by the keys' LEDs, which follow the V5's key functions); prio: 0 always, then
        // left out from the highest when the bar is too narrow for all at barButtonMinWidth
        readonly property var buttons: [
            { id: "back", glyph: "", key: 12, prio: 0 },
            { id: "mixer", label: "MIXER", key: -1, fillKey: 1, prio: 0 },
            { id: "chain", label: "CHAIN", key: -1, fillKey: 2, prio: 0 },
            { id: "step", label: "STEP", key: -1, fillKey: 6, prio: 1 },
            { id: "zs3", label: "ZS3", key: -1, fillKey: 3, prio: 1 },
            { id: "context", spacer: true, prio: 0 },
            { id: "options", glyph: "", key: 0, prio: 0 },
            { id: "alt", label: "ALT", key: 4, prio: 4 },
            { id: "tempo", label: "TEMPO", key: 5, prio: 3 },
            { id: "record", glyph: "", key: 8, prio: 2 },
            { id: "stop", glyph: "", key: 9, prio: 1 },
            { id: "play", glyph: "", key: 10, prio: 1 },
            { id: "menu", glyph: "", key: -1, fillKey: 0, prio: 0 },
            { id: "help", glyph: "", key: -1, fillKey: 4, prio: 3 }
        ]
        // The highest prio that fits, the buttons shown and their width
        readonly property int maxPrio: {
            for (let p = 4; p > 0; p--) {
                if (count(p) * Theme.barButtonMinWidth <= width)
                    return p
            }
            return 0
        }
        function count(p) {
            let n = 0
            for (const b of buttons)
                if (!b.spacer && b.prio <= p)
                    n++
            return n
        }
        readonly property real buttonWidth: Math.max(1, Math.min(Theme.barButtonWidth, Math.floor(width / count(maxPrio))))
        readonly property real spacerWidth: Math.max(0, width - count(maxPrio) * buttonWidth)

        Row {
            anchors.fill: parent
            Repeater {
                model: bar.buttons
                Item {
                    id: slot
                    required property var modelData
                    readonly property bool shown: modelData.prio <= bar.maxPrio
                    visible: shown
                    width: modelData.spacer ? bar.spacerWidth : bar.buttonWidth
                    height: bar.height
                    BarButton {
                        anchors.fill: parent
                        visible: !slot.modelData.spacer
                        key: slot.modelData.key !== undefined ? slot.modelData.key : -1
                        fillKey: slot.modelData.fillKey !== undefined ? slot.modelData.fillKey : key
                        glyph: slot.modelData.glyph || ""
                        label: frame.labelOf(slot.modelData)
                        lit: frame.isLit(slot.modelData.id)
                        // ← only with a screen to go back to (the slot stays: the panels don't move)
                        opacity: slot.modelData.id === "back" && !zyn.canGoBack ? 0 : 1
                        active: slot.modelData.id !== "back" || zyn.canGoBack
                        onTapped: frame.press(slot.modelData.id)
                        onHeld: frame.hold(slot.modelData.id)
                    }
                }
            }
        }
    }

    // Labels: the tempo with the bpm; a panel switch on its second screen names that one (PADS,
    // PRESET, SNAP: where the next tap goes back from)
    function labelOf(b) {
        const base = zyn.baseScreen
        if (b.id === "tempo")
            return "TEMPO\n" + (zyn.status.tempo || 0).toFixed(1)
        if (b.id === "mixer" && base === "launcher")
            return "PADS"
        if (b.id === "chain" && (base === "preset" || base === "bank"))
            return base === "bank" ? "BANK" : "PRESET"
        if (b.id === "zs3" && base === "snapshot")
            return "SNAP"
        return b.label || ""
    }

    function isLit(id) {
        if (id === "mixer" || id === "chain" || id === "step" || id === "zs3")
            return zyn.layoutPanel === id
        if (id === "alt")
            return zyn.altMode
        const keys = { record: 8, stop: 9, play: 10 }
        return keys[id] !== undefined && !!(zyn.keypadLeds.lit || [])[keys[id]]
    }

    // What each button sends: the CUIAs of the keypad's keys (the V5 wiring profile)
    function press(id) {
        switch (id) {
        case "back": zyn.cuia("BACK", ["S"]); break
        case "mixer": case "chain": case "step": case "zs3": zyn.panelSwitch(id); break
        case "options": zyn.cuia("MENU", []); break
        case "alt": zyn.cuia("TOGGLE_ALT_MODE", []); break
        case "tempo": zyn.cuia("TEMPO", []); break
        case "record": zyn.cuia("TOGGLE_RECORD", []); break
        case "stop": zyn.cuia("STOP", []); break
        case "play": zyn.cuia("TOGGLE_PLAY", []); break
        case "menu": zyn.cuia("MAIN_MENU", []); break
        case "help": zyn.cuia("HELP", []); break
        }
    }
    // Long presses: the keys' bold actions where they're needed on touch (BACK: to the root,
    // STOP: all notes off)
    function hold(id) {
        switch (id) {
        case "back": zyn.cuia("BACK", ["B"]); break
        case "stop": zyn.cuia("ALL_NOTES_OFF", []); break
        default: press(id)
        }
    }
}
