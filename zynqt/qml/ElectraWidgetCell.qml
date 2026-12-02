// A widget cell of chain control's electra layouts (ElectraLayout, docs/qt-electra-layout.md
// "Widget cells"): an Electra preset's Lua widget, drawn from the display lists the processor's
// engine hands over (ctrl.widgetFrame) by electra-one's ElectraWidget item, or by the Python
// fallback when that module can't be loaded (zynElectraWidget "python"). Electra's palette maps
// to the theme (Theme.electra*); the frame keeps its proportions when the cell's shape is far
// from the control's. Touch: every touch point goes to the widget's touch callback with its id
// (0-9) in the widget's logical coordinates, Down, Move, Up, then Click after a tap (released
// within 500 ms, moved under 12 px) or DoubleClick for a second tap; the first finger down also
// makes its row the active row (the encoders then turn the widget's knobs there).
import QtQuick

Item {
    id: cell
    property var ctrl: null           // ElectraCellProxy, kind "widget"
    property bool dimmed: false
    property color accent: Theme.select

    readonly property var theme: ({
        "0": Theme.electraWhite, "1": Theme.electraRed, "2": Theme.electraOrange,
        "3": Theme.electraBlue, "4": Theme.electraGreen, "5": Theme.electraPurple,
        "16": Theme.electraBackground
    })

    Rectangle {
        anchors.fill: parent
        color: Theme.electraBackground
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

    // Touch: each point with its id, in the widget's coordinates
    MultiPointTouchArea {
        id: touchArea
        anchors.fill: face
        enabled: cell.ctrl !== null && cell.ctrl.isWidget && !cell.dimmed
        mouseEnabled: true
        maximumTouchPoints: 10
        property var ids: ({})        // pointId -> touch id 0-9
        property var downs: ({})      // touch id -> {x, y, t, moved}
        property real lastTapTime: 0
        property point lastTap: Qt.point(-100, -100)

        function logical(p) {
            return face.item ? face.item.toLogical(p.x, p.y) : Qt.point(p.x, p.y)
        }
        function send(event, p, id) {
            const l = logical(p)
            cell.ctrl.widgetTouched(event, l.x, l.y, id)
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
                downs[id] = { x: p.x, y: p.y, t: Date.now(), moved: false }
                if (first && width > 0 && height > 0)
                    cell.ctrl.widgetPressed(p.x / width, p.y / height)
                send(1, p, id)      // DOWN
            }
        }
        onUpdated: (points) => {
            for (const p of points) {
                const id = ids[p.pointId]
                if (id === undefined || !p.pressed)
                    continue
                const d = downs[id]
                if (d && Math.hypot(p.x - d.x, p.y - d.y) >= 12)
                    d.moved = true
                send(2, p, id)      // MOVE
            }
        }
        function end(points, canceled) {
            for (const p of points) {
                const id = ids[p.pointId]
                if (id === undefined)
                    continue
                delete ids[p.pointId]
                send(3, p, id)      // UP
                const d = downs[id]
                delete downs[id]
                if (canceled || !d || d.moved || Date.now() - d.t > 500)
                    continue
                const now = Date.now()
                const second = now - lastTapTime < 400 && Math.hypot(p.x - lastTap.x, p.y - lastTap.y) < 24
                send(second ? 6 : 5, p, id)     // DOUBLECLICK / CLICK
                lastTapTime = second ? 0 : now
                lastTap = Qt.point(p.x, p.y)
            }
        }
        onReleased: (points) => end(points, false)
        onCanceled: (points) => end(points, true)
    }
}
