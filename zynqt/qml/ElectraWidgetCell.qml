// A widget cell of chain control's electra layouts (ElectraLayout, docs/qt-electra-layout.md
// "Widget cells"): an Electra preset's Lua widget, drawn from the display lists the processor's
// engine hands over (ctrl.widgetFrame) by electra-one's ElectraWidget item, or by the Python
// fallback when that module can't be loaded (zynElectraWidget "python"). Electra's palette maps
// to the theme (Theme.electra*); the frame keeps its proportions when the cell's shape is far
// from the control's. Touch (ElectraCellProxy.widgetPoint, WidgetGestures): every touch point goes
// to the widget's touch callback with its id (0-9) in the widget's logical coordinates, Down,
// Move, Up, then Click after a tap (released within 500 ms, moved under 8 px) or DoubleClick for a
// second tap; a drag past 8 px on a widget with knob callbacks turns the knob of the place it
// started at (a virtual knob; fine while another finger rests on the cell), marked by a grip; the
// first finger down also makes its row the active row (the encoders then turn its knobs there).
import QtQuick

Item {
    id: cell
    property var ctrl: null           // ElectraCellProxy, kind "widget"
    property bool dimmed: false
    property color accent: Theme.select
    // the cell's background (the active set's in the "background" style); palette 16
    // (BACKGROUND, also a widget's literal black fill) is exactly this colour
    property color background: Theme.electraBackground

    readonly property var theme: ({
        "0": Theme.electraWhite, "1": Theme.electraRed, "2": Theme.electraOrange,
        "3": Theme.electraBlue, "4": Theme.electraGreen, "5": Theme.electraPurple,
        "16": cell.background
    })

    Rectangle {
        anchors.fill: parent
        color: cell.background
        radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, width / 2, height / 2) : 0
    }

    Loader {
        id: face
        anchors.fill: parent
        anchors.margins: 1
        opacity: cell.dimmed ? 0.5 : 1
        active: cell.ctrl !== null
        source: zynElectraWidget === "native" ? "ElectraWidgetNative.qml" : "ElectraWidgetPython.qml"
        onLoaded: {
            item.frame = Qt.binding(() => cell.ctrl.widgetFrame)
            item.generation = Qt.binding(() => cell.ctrl.widgetGeneration)
            item.theme = Qt.binding(() => cell.theme)
            // the frame stretched to the cell unless their proportions differ by more than 30 %
            item.preserveAspect = Qt.binding(() => {
                const lw = item.logicalWidth, lh = item.logicalHeight
                if (lw <= 0 || lh <= 0 || face.width <= 0 || face.height <= 0)
                    return false
                return Math.abs(Math.log((face.width / face.height) / (lw / lh))) > Math.log(1.3)
            })
        }
    }

    // A drag turns a knob here (hasPotCallback): a small grip in the bottom right corner
    Canvas {
        id: grip
        visible: cell.ctrl !== null && cell.ctrl.widgetKnob
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 3
        width: Math.max(6, Math.round(Theme.tkFontSize * 0.5))
        height: width * 1.6
        opacity: cell.dimmed ? 0.2 : 0.45
        property color color: Theme.electraWhite
        onColorChanged: requestPaint()
        onWidthChanged: requestPaint()
        onPaint: {
            const ctx = getContext("2d")
            ctx.reset()
            ctx.fillStyle = color
            const w = width, h = height, g = h * 0.12
            ctx.beginPath()     // up and down triangles
            ctx.moveTo(w / 2, 0); ctx.lineTo(w, h / 2 - g); ctx.lineTo(0, h / 2 - g); ctx.closePath()
            ctx.moveTo(w / 2, h); ctx.lineTo(w, h / 2 + g); ctx.lineTo(0, h / 2 + g); ctx.closePath()
            ctx.fill()
        }
    }

    // Touch: each point with its id to ElectraCellProxy.widgetPoint (WidgetGestures: taps,
    // drags as a virtual knob, the Down / Move / Up stream in the widget's coordinates)
    MultiPointTouchArea {
        id: touchArea
        anchors.fill: face
        enabled: cell.ctrl !== null && cell.ctrl.isWidget && !cell.dimmed
        mouseEnabled: true
        maximumTouchPoints: 10
        property var ids: ({})        // pointId -> touch id 0-9

        function send(event, p, id) {
            const l = face.item ? face.item.toLogical(p.x, p.y) : Qt.point(p.x, p.y)
            cell.ctrl.widgetPoint(event, id, p.x, p.y, l.x, l.y, width, height)
        }
        function allocate(pointId) {
            const used = Object.values(ids)
            for (let i = 0; i < 10; i++)
                if (used.indexOf(i) < 0) {
                    ids[pointId] = i
                    return i
                }
            return -1
        }
        onPressed: (points) => {
            for (const p of points) {
                const first = Object.keys(ids).length === 0
                const id = allocate(p.pointId)
                if (id < 0)
                    continue
                if (first && width > 0 && height > 0)
                    cell.ctrl.widgetPressed(p.x / width, p.y / height)
                send(1, p, id)      // DOWN
            }
        }
        onUpdated: (points) => {
            for (const p of points) {
                const id = ids[p.pointId]
                if (id !== undefined && p.pressed)
                    send(2, p, id)  // MOVE
            }
        }
        function end(points, canceled) {
            for (const p of points) {
                const id = ids[p.pointId]
                if (id === undefined)
                    continue
                delete ids[p.pointId]
                send(canceled ? 103 : 3, p, id)     // UP (103: canceled, no Click)
            }
        }
        onReleased: (points) => end(points, false)
        onCanceled: (points) => end(points, true)
    }
}
