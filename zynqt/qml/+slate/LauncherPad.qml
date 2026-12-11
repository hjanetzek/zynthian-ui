import QtQuick
import ".."

// slate: classic's launcher pad (+classic/LauncherPad.qml, enterprise's layout: sequence name,
// play state, repeat mode, length; the main strip's pads are the phrases) as an Electra pad: a
// dark shade of the group colour (Theme.launcherPadDim), playing / starting ones lighter with
// the lit strip in the full colour down the left; the selected pad framed in white; texts white.
Rectangle {
    id: pad

    property var launcher: zyn.launcherModel
    // Reloaded on a change while the launcher is shown, else when it is shown next
    property bool shown: true

    property int chainId
    property int phrase
    property bool isMain
    // the chain's playing clip's (main: the phrase's) position, 0..100 (the strip's clipProgress)
    property real progress: 0
    property bool selected
    property int fontPt: 17     // the mixer's font size (tk)
    property var info: ({})

    // The pad colours (zynthian_launcher_data: Tk's PAD_COLOUR_*, the text colour) in the theme's
    // (Theme.launcherColors: "#rrggbb" lower case -> colour; the user's group colours stay)
    function tc(c) {
        const m = Theme.launcherColors[String(c).toLowerCase()]
        return m !== undefined ? m : c
    }

    property bool stale: true
    function reload() { info = pad.launcher.padInfo(chainId, phrase); stale = false }
    function changed() { if (shown) reload(); else stale = true }
    onShownChanged: if (shown && stale) reload()
    onChainIdChanged: changed()
    onPhraseChanged: changed()
    Component.onCompleted: if (shown) reload()
    Connections {
        target: pad.launcher
        function onPadChanged(c, p) { if (c === pad.chainId && p === pad.phrase) pad.changed() }
        function onPadsChanged() { pad.changed() }
    }

    // Chains without a sequencer: no pads (as tk)
    visible: info.hasSequence !== false || isMain
    // The group colour (capped by the theme: Theme.tame); idle pads dimmed towards the panel
    // (Theme.launcherPadDim), playing / starting ones lit in the full colour
    readonly property string play: info.play || ""
    readonly property bool lit: play === "playing" || play === "starting"
    readonly property int group: info.group !== undefined ? info.group : -1
    readonly property color groupColor: group >= 0 && group < Theme.launcherGroupColors.length
                                        ? Theme.launcherGroupColors[group]
                                        : (info.color ? Theme.tame(tc(info.color)) : Theme.panelHighlight)
    readonly property bool litLook: lit && Theme.launcherPadDim > 0
    readonly property color textColor: empty && !isMain ? Theme.textOff : Theme.text
    function shade(c, k) { const q = Qt.color(c); return Qt.rgba(q.r * k, q.g * k, q.b * k, 1) }
    // The pad as a card of the control view's grid: the gap around it (controlGridGap), an
    // empty slot (no group) the panel's card with a 1 px outline (the unit's empty slot), a pad
    // with a sequence a dark shade of its group colour, lighter with the lit strip when playing;
    // the selected one framed in frameActive
    color: "transparent"
    readonly property bool empty: group < 0
    Rectangle {
        id: face
        // the strip's card width; the chain's dark grey column shows between its pads (launcherDivider,
        // half of it above and below each), the black line between chains beside it
        anchors.fill: parent
        anchors.topMargin: Math.floor(Theme.launcherDivider / 2)
        anchors.bottomMargin: Math.ceil(Theme.launcherDivider / 2)
        // an empty slot a step lighter than the column (g2), no outline; a sequence: its group colour
        color: pad.empty ? Theme.g2 : pad.shade(pad.groupColor, pad.lit ? 0.55 : 1 - Theme.launcherPadDim)
        Behavior on color { enabled: Theme.animate; ColorAnimation { duration: 150 } }
        radius: Theme.launcherPadRadius
        // Every text stays on the pad
        clip: true
        // (the selected pad's white frame: a rectangle over the content, below)

        // a pad that is on: a bar along its top in the group colour, filled with the clip's progress
        // (nothing before the position is known); the icons keep the left side
        readonly property int iconLeft: 3
        Rectangle {
            visible: pad.lit && pad.progress > 0
            width: Math.round(face.width * Math.min(1, pad.progress / 100))
            // about 0.6 of the play state glyph's depth (low pads: 0.07 of the pad)
            height: face.lowPad ? Math.max(3, Math.round(face.height * 0.07))
                                : Math.max(3, Math.round((3 + stateIcon.implicitHeight) * 0.6))
            color: pad.groupColor
        }
        // Starting / stopping: the frame pulses (animations on)
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            border.color: pad.play === "stopping" ? Theme.textOff : Theme.text
            border.width: 2
            visible: pad.play === "starting" || pad.play === "stopping"
            SequentialAnimation on opacity {
                running: parent.visible && Theme.animate
                loops: Animation.Infinite
                NumberAnimation { from: 1; to: 0.15; duration: 300 }
                NumberAnimation { from: 0.15; to: 1; duration: 300 }
            }
        }

        // Phrase loops (main strip)
        Repeater {
            model: pad.info.loops || []
            Item {
                required property var modelData
                required property int index
                x: 2 + index * 7
                width: 5
                height: face.height
                Rectangle {
                    visible: modelData.part !== "bottom"
                    width: parent.width; height: parent.height / 2; color: modelData.top
                }
                Rectangle {
                    visible: modelData.part !== "top"
                    y: parent.height / 2; width: parent.width; height: parent.height / 2; color: modelData.bottom
                }
                Text {
                    visible: modelData.text !== "" && !face.lowPad
                    x: 7; y: 2; text: modelData.text; color: Theme.text; font.pixelSize: Theme.microPx
                }
            }
        }
        Text {
            id: stateIcon
            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 3
            anchors.topMargin: face.lowPad ? Math.round((face.height - height) / 2) : 3
            anchors.leftMargin: (pad.info.loops || []).length ? 3 + 7 * pad.info.loops.length : face.iconLeft
            // ⏹ / ▶ as forkawesome glyphs (the text faces would take them from the colour emoji font)
            readonly property string st: pad.info.state_text || ""
            readonly property string glyph: st === "\u23f9" ? "\uf04d" : (st === "\u25b6" ? "\uf04b" : "")
            // stopped: nothing (the pad's fill says it); else the glyph in the text colour
            visible: st !== "\u23f9" && st !== "\u25a0"
            text: glyph || st; color: Theme.text; font.pixelSize: Theme.microPx
            font.family: glyph ? "forkawesome" : Theme.textFamily
        }
        Text {
            id: tempoText
            anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 3
            visible: pad.isMain && !face.lowPad   // the phrases' tempo (as tk)
            text: pad.info.tempo_text || ""; color: Theme.textOff; font.pixelSize: Theme.microPx
        }
        // The title between the icons on the left (state, play mode; the main pads' loops) and the
        // numbers on the right (length, tempo): shrunk a little, then elided, as tk's (small font for
        // longer titles, elided to the pad)
        // The title: the name size x 1.2, centred, shrunk to the pad's width, and to the band between
        // the corner texts' rows; too low for that band: no corner texts, the title centred on the
        // pad, only the play state's glyph beside it at the left
        readonly property real cornerRow: Theme.microPx + 4
        readonly property bool lowPad: face.height - 2 * cornerRow < Theme.microPx * 1.2
        Text {
            readonly property real side: face.lowPad && stateIcon.visible && stateIcon.text ? stateIcon.x + stateIcon.width + 4 : 6
            x: side
            width: face.width - 2 * side
            y: face.lowPad ? 0 : face.cornerRow
            height: face.height - (face.lowPad ? 0 : 2 * face.cornerRow)
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.microPx
            text: pad.info.title || ""
            color: pad.textColor
            font.pixelSize: Math.round(Theme.namePx * 1.2)
            font.family: Theme.fontFamily
            font.weight: Theme.fontWeight
        }
        Text {
            id: modeIcon
            visible: !face.lowPad
            anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 3
            anchors.leftMargin: face.iconLeft
            text: pad.info.mode_text || ""; color: Theme.textOff; font.pixelSize: Theme.microPx
        }
        Text {
            id: timesigText
            visible: !face.lowPad
            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3
            text: pad.info.timesig_text || ""; color: Theme.textOff; font.pixelSize: Theme.microPx
        }
        // a long press (0.5 s; Tk's bold press: 0.3 s, on release) opens the pad's sheet / editor at the
        // threshold, while held; the ring shows it filling up (PadHoldRing)
        TapHandler {
            id: padTap
            longPressThreshold: 0.5
            onTapped: pad.launcher.tapPad(pad.chainId, pad.phrase)
            onLongPressed: pad.launcher.longPressPad(pad.chainId, pad.phrase)
        }
        // the selected pad: a white frame over everything on it (the progress bar included; no red:
        // the strip isn't framed in launcher mode)
        Rectangle {
            anchors.fill: parent
            visible: pad.selected
            color: "transparent"
            border.color: Theme.text
            border.width: 2
            z: 5
        }
        PadHoldRing {
            anchors.fill: parent
            z: 5
            active: padTap.pressed
            duration: padTap.longPressThreshold * 1000
        }
    }
}
