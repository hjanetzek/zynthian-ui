// slate: an item of the chain pane (ChainPaneItem.qml has the properties) as an Electra list card:
// g1, radius 4, a strip at the left in the palette colour of its kind (MIDI purple, synth blue,
// audio green, special orange, the others white; a chain its group colour, as the launcher's
// columns), the selected one in select (red x 0.5). Title in the name style (semibold caps), the
// subtitle in micro type below; bypassed: the text in g4. No lines between the items (the unit
// marks structure by fills). A sub item (a processor's modulation, "LFO 1 → Cutoff"): indented,
// a smaller row in micro type without caps, its strip in the modulation colour (nodeModulation);
// not active (held, dormant, refused): the strip and text in g4.
import QtQuick
import ".."

Item {
    id: item

    property string title: ""
    property string subtitle: ""
    property string kind: "other"
    property bool sub: false
    property int colorIndex: 0
    property bool bypassed: false
    property bool selected: false
    property string link: ""
    property real gap: Theme.chainPaneGap

    readonly property real textPx: sub ? Math.max(8, Math.round(Theme.chainPaneTextPx * 0.75)) : Theme.chainPaneTextPx
    readonly property real subPx: Math.max(8, Math.round(textPx * 0.75))
    readonly property real pad: Math.round(textPx * 0.35)
    readonly property int strip: Math.max(3, Math.round(Theme.chainPaneTextPx * 0.2))
    readonly property real indent: sub ? Math.round(Theme.chainPaneTextPx * 0.9) : 0
    readonly property color accent: {
        switch (item.kind) {
        case "midi": return Theme.palettePurple
        case "synth": return Theme.paletteBlue
        case "audio": return Theme.paletteGreen
        case "special": return Theme.paletteOrange
        case "modulation": return Theme.nodeModulation
        case "chain": {
            const c = Theme.launcherGroupColors
            return c.length ? c[item.colorIndex % c.length] : Theme.paletteWhite
        }
        }
        return Theme.paletteWhite
    }
    // (a sub item's title wraps to two lines: "AMS LFO: Sine → Frequency Mod" in a narrow pane)
    implicitHeight: sub ? Math.max(Math.round(Theme.fingerPx * 0.7), Math.ceil(titleText.implicitHeight + pad))
                        : Math.max(Theme.fingerPx, Math.ceil(textPx * 1.25 + (subtitle ? subPx * 1.25 : 0) + 2 * pad))

    Rectangle {
        x: item.indent
        width: parent.width - item.indent
        height: parent.height
        color: item.selected ? Theme.select : Theme.g1
        radius: Theme.radius
        clip: true
        Rectangle {
            width: item.strip + Theme.radius
            x: -Theme.radius
            height: parent.height
            radius: Theme.radius
            color: item.bypassed ? Theme.g4 : item.accent
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            x: item.strip + 2 * item.pad
            width: parent.width - x - item.pad
            Text {
                id: titleText
                width: parent.width
                text: item.title
                wrapMode: item.sub ? Text.Wrap : Text.NoWrap
                maximumLineCount: item.sub ? 2 : 1
                // a long title shrinks a little before it is elided
                fontSizeMode: item.sub ? Text.FixedSize : Text.HorizontalFit
                minimumPixelSize: Math.round(item.textPx * 0.75)
                elide: Text.ElideRight
                color: item.bypassed ? Theme.g4 : Theme.text
                font.family: Theme.fontFamily
                font.weight: item.sub ? Font.Normal : Theme.fontWeight
                font.capitalization: item.sub ? Font.MixedCase : Font.AllUppercase
                font.pixelSize: item.textPx
            }
            Text {
                width: parent.width
                visible: item.subtitle !== ""
                text: item.subtitle
                elide: Text.ElideRight
                color: item.bypassed ? Theme.g4 : Theme.textOff
                font.family: Theme.fontFamily
                font.pixelSize: item.subPx
            }
        }
    }
}
