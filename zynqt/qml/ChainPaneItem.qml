// tk: an item of the chain pane (ChainSidePane.qml, the daw layout's chain control side column):
// a node of the chain (Chain Options, MIDI Input, a processor, Audio Output) or, in the chains
// list, a chain. A slim block in Tk's chain-manager colour of its kind (nodeMidi, ...; chains:
// nodeOther), the title and a smaller subtitle (the channel, the chain's name; in nodeText, or
// white / black where the block is too close to it), the selected one outlined (yellow while a processor is moved), the 2 px line to the next node in the gap. At
// least fingerPx high, more when the text needs it. The pane places it and handles its touch;
// themes replace this file (+<theme>/ChainPaneItem.qml, same properties).
import QtQuick

Item {
    id: item

    property string title: ""
    property string subtitle: ""
    property string kind: "other"     // midi, synth, audio, special, other; chain (the chains list)
    property int colorIndex: 0        // a chain's index (its colour where the theme has chain colours)
    property bool bypassed: false
    property bool selected: false
    property string link: ""          // a line to the next item: "full", "half", "parallel", ""
    property real gap: Theme.chainPaneGap

    readonly property real textPx: Theme.chainPaneTextPx
    readonly property real subPx: Math.round(textPx * 0.75)
    readonly property real pad: Math.round(textPx * 0.35)
    implicitHeight: Math.max(Theme.fingerPx, Math.ceil(textPx * 1.25 + (subtitle ? subPx * 1.25 : 0) + 2 * pad))

    Rectangle {
        id: block
        width: parent.width
        height: item.height
        color: {
            switch (item.kind) {
            case "midi": return Theme.nodeMidi
            case "synth": return Theme.nodeSynth
            case "audio": return Theme.nodeAudio
            case "special": return Theme.nodeSpecial
            }
            return Theme.nodeOther
        }
        radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 4) : 0
        border.width: item.selected ? 2 : 0
        border.color: zyn.movingProcessor ? Theme.marker : Theme.frameActive
        // a bypassed block faded where the theme says so (enterprise), else its text grey
        opacity: item.bypassed && Theme.nodeBypassedOpacity < 1 ? Theme.nodeBypassedOpacity : 1
        // the text: the theme's node text, or white on a block too dark for it (enterprise's
        // dark text on its dark "other" blocks)
        readonly property real lum: 0.299 * color.r + 0.587 * color.g + 0.114 * color.b
        readonly property real textLum: 0.299 * Theme.nodeText.r + 0.587 * Theme.nodeText.g + 0.114 * Theme.nodeText.b
        readonly property color ink: Math.abs(lum - textLum) < 0.35 ? (lum < 0.5 ? Theme.text : "#000000") : Theme.nodeText
        readonly property bool greyText: item.bypassed && Theme.nodeBypassedOpacity >= 1

        Column {
            anchors.verticalCenter: parent.verticalCenter
            x: item.pad * 2
            width: parent.width - 4 * item.pad
            Text {
                width: parent.width
                text: item.title
                // a long title shrinks a little before it is elided
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(item.textPx * 0.75)
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                color: block.greyText ? Theme.textBypassed : block.ink
                font.family: Theme.fontFamily
                font.pixelSize: item.textPx
            }
            Text {
                width: parent.width
                visible: item.subtitle !== ""
                text: item.subtitle
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                color: block.greyText ? Theme.textBypassed : block.ink
                opacity: 0.75
                font.family: Theme.fontFamily
                font.pixelSize: item.subPx
            }
        }
    }
    // The line to the next node, in the gap
    Repeater {
        model: item.link === "parallel" ? [1 / 8, 7 / 8] : item.link ? [1 / 2] : []
        Rectangle {
            required property real modelData
            x: Math.floor(item.width * modelData) - 1
            y: item.height
            width: 2
            height: item.link === "half" ? Math.ceil(item.gap / 2) : item.gap
            color: Theme.connector
        }
    }
}
