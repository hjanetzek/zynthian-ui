import QtQuick
import ".."

// A launcher pad (zynthian_gui_launcher_pad): sequence name, play state, repeat mode, length;
// the main strip's pads are the phrases (with tempo, time signature, loops)
Rectangle {
    id: pad

    property var launcher: zyn.launcherModel
    // Reloaded on a change while the launcher is shown, else when it is shown next
    property bool shown: true

    property int chainId
    property int phrase
    property bool isMain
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
    readonly property color textColor: litLook ? Theme.textOnFill(groupColor)
                                               : (info.text_color ? tc(info.text_color) : Theme.text)
    color: lit || Theme.launcherPadDim <= 0 ? groupColor : Theme.mix(groupColor, Theme.panel, Theme.launcherPadDim)
    Behavior on color { enabled: Theme.animate; ColorAnimation { duration: 150 } }
    radius: Theme.launcherPadRadius
    // Every text stays on the pad
    clip: true
    border.color: selected ? Theme.marker : (litLook ? Theme.text : Theme.panel)
    border.width: selected || litLook ? 2 : 1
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
            height: pad.height
            Rectangle {
                visible: modelData.part !== "bottom"
                width: parent.width; height: parent.height / 2; color: modelData.top
            }
            Rectangle {
                visible: modelData.part !== "top"
                y: parent.height / 2; width: parent.width; height: parent.height / 2; color: modelData.bottom
            }
            Text {
                visible: modelData.text !== ""
                x: 7; y: 2; text: modelData.text; color: Theme.text; font.pixelSize: 11
            }
        }
    }
    Text {
        id: stateIcon
        anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 3
        anchors.leftMargin: (pad.info.loops || []).length ? 3 + 7 * pad.info.loops.length : 3
        // ⏹ / ▶ as forkawesome glyphs (the text faces would take them from the colour emoji font)
        readonly property string st: pad.info.state_text || ""
        readonly property string glyph: st === "\u23f9" ? "\uf04d" : (st === "\u25b6" ? "\uf04b" : "")
        text: glyph || st; color: pad.info.state_color ? pad.tc(pad.info.state_color) : Theme.text; font.pixelSize: glyph ? 11 : 13
        font.family: glyph ? "forkawesome" : Qt.application.font.family
    }
    Text {
        id: tempoText
        anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 3
        visible: pad.isMain   // the phrases' tempo (as tk)
        text: pad.info.tempo_text || ""; color: pad.textColor; font.pixelSize: 11
    }
    // The title between the icons on the left (state, play mode; the main pads' loops) and the
    // numbers on the right (length, tempo): shrunk a little, then elided, as tk's (small font for
    // longer titles, elided to the pad)
    Text {
        readonly property real leftEdge: Math.max(stateIcon.x + (stateIcon.text ? stateIcon.width : 0),
                                                  modeIcon.x + (modeIcon.text ? modeIcon.width : 0)) + 2
        readonly property real rightEdge: Math.min(tempoText.visible && tempoText.text ? tempoText.x : pad.width,
                                                   timesigText.text ? timesigText.x : pad.width) - 2
        x: leftEdge
        width: Math.max(0, rightEdge - leftEdge)
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: 9
        text: pad.info.title || ""
        color: pad.textColor
        font.pixelSize: (pad.info.title || "").length > 3 ? 14 : 18
        font.family: Theme.fontFamily
    }
    Text {
        id: modeIcon
        anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 3
        text: pad.info.mode_text || ""; color: pad.litLook ? pad.textColor : (pad.info.mode_color ? pad.tc(pad.info.mode_color) : Theme.text); font.pixelSize: 12
    }
    Text {
        id: timesigText
        anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 3
        text: pad.info.timesig_text || ""; color: pad.textColor; font.pixelSize: 12
    }
    // a long press (0.5 s; Tk's bold press: 0.3 s, on release) opens the pad's sheet / editor at the
    // threshold, while held; the ring shows it filling up (PadHoldRing)
    TapHandler {
        id: padTap
        longPressThreshold: 0.5
        onTapped: pad.launcher.tapPad(pad.chainId, pad.phrase)
        onLongPressed: pad.launcher.longPressPad(pad.chainId, pad.phrase)
    }
    PadHoldRing {
        anchors.fill: parent
        z: 5
        active: padTap.pressed
        duration: padTap.longPressThreshold * 1000
    }
}
