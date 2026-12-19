// tk: a launcher pad as zynthian_gui_launcher_pad draws it: a pad without outline (a 2 px yellow one
// when selected), the play mode at the top left, the play state at the top right, the title in
// the middle, the length at the bottom left (phrases: the tempo at the bottom right); the
// phrases' loop indicators in a column left of the pad. Unlike Tk every text stays on its pad and
// off the others (as slate's pads): the corner texts at most about a third of the pad's height, the
// title between their rows (shrunk to the pad's width, then elided), the loop numbers within their
// column.
import QtQuick

Item {
    id: pad

    property var launcher: zyn.launcherModel
    property bool shown: true
    property int chainId
    property int phrase
    property bool isMain
    property bool selected
    property int fontPt: 17          // the mixer's font size (Tk points)
    property var info: ({})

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

    readonly property int loopInfoWidth: isMain ? Math.floor(0.2 * width / 1.2) : 0
    readonly property int lineWidth: Math.floor(0.3 * loopInfoWidth)
    // Text sizes: Tk's (parts of the mixer's font), capped by the pad's height
    readonly property int statePx: Math.max(6, Math.min(Theme.tkPx(Math.floor(0.6 * fontPt)), Math.floor(0.32 * height)))
    readonly property int timebasePx: Math.max(6, Math.min(Theme.tkPx(Math.floor(0.5 * fontPt)), Math.floor(0.3 * height)))

    // Loop indicators (phrases)
    Repeater {
        model: pad.isMain ? (pad.info.loops || []) : []
        Item {
            required property var modelData
            required property int index
            x: index * Math.floor(pad.loopInfoWidth / 2)
            width: pad.lineWidth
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
                y: parent.height / 2 - 1
                // within the loop's column (half the loop info's width), shrunk to it; on a low
                // pad the column is 7 px and two Audiowide digits need 4 px (at 5 px they ran 1 px
                // over with hinted font metrics)
                width: Math.max(1, Math.floor(pad.loopInfoWidth / 2))
                height: parent.height / 2
                text: modelData.text
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: pad.statePx
                fontSizeMode: Text.Fit
                minimumPixelSize: 4
            }
        }
    }

    Rectangle {
        id: body
        // Tk: the rectangle (x, y) .. (x + w - 1, y + h - 1), no outline (outline=""): a 1 px line
        // of the canvas between the pads; the selected one a 2 px yellow outline centred on the edge
        x: pad.loopInfoWidth - (pad.selected ? 1 : 0)
        y: pad.selected ? -1 : 0
        z: pad.selected ? 1 : 0
        width: pad.width - pad.loopInfoWidth - 1 + (pad.selected ? 2 : 0)
        height: pad.height - 1 + (pad.selected ? 2 : 0)
        // Chains without a sequencer: no pads
        visible: pad.info.hasSequence !== false || pad.isMain
        color: pad.info.color || Theme.panel
        border.width: pad.selected ? 2 : 0
        border.color: "#ffff00"
        // Every text stays on the pad
        clip: true

        Text {     // play mode
            x: 4; y: -2
            text: pad.info.mode_text || ""
            color: (pad.isMain ? pad.info.mode_color : pad.info.text_color) || Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: pad.statePx
        }
        Text {     // play state
            anchors.right: parent.right; anchors.rightMargin: 3; y: -3
            // ⏹ would come from the colour emoji font: a plain square
            text: (pad.info.state_text || "").replace("\u23f9", "\u25a0")
            color: pad.info.state_color || Theme.text
            font.family: "DejaVu Sans"
            font.pixelSize: pad.statePx
        }
        Text {     // title: centred between the corner texts' rows, shrunk to the pad's width, then elided
            anchors.centerIn: parent
            width: Math.max(1, parent.width - 8)
            height: parent.height
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.min(pad.timebasePx, font.pixelSize)
            readonly property bool small: (pad.info.title || "").length > 3
            text: pad.info.title || ""
            color: pad.info.text_color || Theme.text
            font.family: small ? "sans-serif" : Theme.fontFamily
            // Tk's size, at most about 0.42 of the pad's height (clear of the corners' texts)
            font.pixelSize: Math.max(6, Math.min(Theme.tkPx(Math.floor((small ? 0.65 : 0.8) * pad.fontPt)), Math.floor(0.42 * pad.height)))
        }
        Text {     // length (time signature)
            id: timesigText
            x: 4; anchors.bottom: parent.bottom
            text: pad.info.timesig_text || ""
            color: pad.info.text_color || Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: pad.timebasePx
        }
        Text {     // tempo (phrases)
            id: tempoText
            visible: pad.isMain
            anchors.right: parent.right; anchors.rightMargin: 1; anchors.bottom: parent.bottom
            horizontalAlignment: Text.AlignRight
            text: pad.info.tempo_text || ""
            color: pad.info.text_color || Theme.text
            font.family: Theme.fontFamily
            font.pixelSize: pad.timebasePx
        }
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
        anchors.fill: body
        z: 5
        active: padTap.pressed
        duration: padTap.longPressThreshold * 1000
    }
}
