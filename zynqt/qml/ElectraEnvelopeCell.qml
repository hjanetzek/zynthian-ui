// An envelope cell of chain control's electra layouts (ElectraLayout, docs/qt-electra-layout.md):
// one cell over a column per stage (attack, decay, sustain, release; or attack, decay, release),
// so each stage is under its own encoder. The curve across the top in the section colour (each
// stage's width from its value, the sustain level as its height), the stages' names and values
// below it in their columns. Read-only stages and select mode are dimmed.
import QtQuick
import QtQuick.Shapes

Rectangle {
    id: root

    property var ctrl: null           // ElectraCellProxy (kind "envelope")
    property bool dimmed: false
    property color accent: Theme.select

    readonly property var f: ctrl && ctrl.valid ? ctrl.fractions : []
    readonly property var texts: ctrl && ctrl.valid ? ctrl.stageTexts : []
    readonly property bool adsr: ctrl !== null && ctrl.envelope === "adsr"
    readonly property var names: adsr ? ["A", "D", "S", "R"] : ["A", "D", "R"]
    readonly property int stages: names.length
    readonly property int pad: Math.max(2, Math.round(Math.min(width / stages, height) * 0.05))
    readonly property int textSize: Math.max(Theme.tkPx(7), Math.min(Theme.tkPx(Theme.tkFontSize), Math.round(height * 0.14)))

    color: Theme.panel
    opacity: dimmed || (ctrl && !ctrl.enabled) ? 0.45 : 1

    // the curve
    Shape {
        id: curve
        x: root.pad
        y: root.pad
        width: root.width - 2 * root.pad
        height: root.height - 3 * root.pad - root.textSize * 1.3
        preferredRendererType: Shape.CurveRenderer
        // stage widths: a quarter of the width each at most, from the values (min 4 %)
        readonly property real seg: width / (root.adsr ? 4 : 3)
        function v(i) { return root.f.length > i ? root.f[i] : 0 }
        readonly property real wa: seg * Math.max(0.04, v(0))
        readonly property real wd: seg * Math.max(0.04, v(1))
        readonly property real sus: root.adsr ? v(2) : 0
        readonly property real wr: seg * Math.max(0.04, v(root.adsr ? 3 : 2))
        readonly property real ws: root.adsr ? seg : 0
        ShapePath {
            strokeColor: root.accent
            strokeWidth: Math.max(2, Math.round(curve.height / 20))
            fillColor: Qt.rgba(root.accent.r, root.accent.g, root.accent.b, 0.18)
            joinStyle: ShapePath.RoundJoin
            startX: 0; startY: curve.height
            PathLine { x: curve.wa; y: 0 }
            PathLine { x: curve.wa + curve.wd; y: curve.height * (1 - curve.sus) }
            PathLine { x: curve.wa + curve.wd + curve.ws; y: curve.height * (1 - curve.sus) }
            PathLine { x: curve.wa + curve.wd + curve.ws + curve.wr; y: curve.height }
        }
    }

    // the stages, a column each (the encoders' columns): name and value on one line
    Row {
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.pad
        Repeater {
            model: root.stages
            Item {
                id: stage
                required property int index
                width: root.width / root.stages
                height: root.textSize * 1.3
                Text {
                    id: stageName
                    x: root.pad
                    anchors.baseline: stageValue.baseline
                    text: root.names[stage.index]
                    color: Theme.textOff
                    font.family: Theme.fontFamily
                    font.pixelSize: Math.round(root.textSize * 0.85)
                }
                Text {
                    id: stageValue
                    anchors.left: stageName.right
                    anchors.leftMargin: root.pad
                    anchors.bottom: parent.bottom
                    width: parent.width - stageName.width - 3 * root.pad
                    text: root.texts.length > stage.index ? root.texts[stage.index] : ""
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: root.textSize
                    minimumPixelSize: Theme.tkPx(6)
                    fontSizeMode: Text.HorizontalFit
                    elide: Text.ElideRight
                }
                Rectangle {
                    visible: stage.index > 0
                    width: 1
                    y: stage.height + root.pad - root.height
                    height: root.height
                    color: Theme.panelHighlight
                }
            }
        }
    }
}
