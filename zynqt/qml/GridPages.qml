// Chain control's Grid layout, modelled on the Electra One (ZYNTHIAN_QT_CONTROL_LAYOUT grid,
// docs/qt-grid-layout.md), shared by every theme with the grid (looks: ControlCell,
// GridEnvelopeCell and the controlGrid* tokens). At the top the page tabs of the current slot
// (the chain and its slot, processor or mixer strip, are chosen in the chain options side bar);
// below them the page: rows x columns cells, a label band over each
// row (its groups), the row numbers at the right (rows in control sets of two, the active row's
// lit). As on the Electra, what the active row's encoders drive is the active set: the other
// cells and the groups not framing an active cell are dimmed (Theme.gridPagesActiveStyle "dim"), or
// the active cells get a lighter background ("background"). Cells are created once per layout:
// only their content changes. An Electra One Mini preset's page has its own 4 x 2 grid (in either
// layout) and its four context buttons in a lower row below it (em.buttons, pressButton).
import QtQuick

Item {
    id: root

    property var cc: zyn.chainControl
    readonly property var em: cc.gridPagesModel
    readonly property int columns: em.columns
    readonly property int rows: em.rows
    // a Mini page's context buttons: a row below the grid, this part of a row high
    readonly property bool buttonRow: !!em.buttons && em.buttons.length > 0
    readonly property real buttonRowShare: 0.5
    // an Anton source's detail page shows over the page ("Detail pages")
    readonly property bool detailShown: em.detailShown === true
    readonly property real gap: Theme.controlGridGap
    readonly property real barHeight: Theme.gridPagesBarHeight > 0 ? Theme.gridPagesBarHeight
                                                                 : Math.max(18, Math.min(40, Math.round(height * 0.075)))
    readonly property real textSize: Theme.gridPagesBarTextSize > 0 ? Theme.gridPagesBarTextSize
                                                                  : Math.max(Theme.tkPx(7), Math.round(barHeight * 0.5))
    // The active set shown (a page with cells, not in select mode); dimming, or the background
    readonly property bool showActive: !em.pageEmpty && !cc.selectMode && em.pageKind !== "lanes"
    readonly property bool dimStyle: Theme.gridPagesActiveStyle !== "background"

    // A colour index's colour (sections, groups): the theme's controlGridColors; -1 (the chain's
    // own controllers: chain controller pages, mixer strip) the chain's colour
    function accent(colorIndex) {
        if (colorIndex < 0 && em.chainColor)
            return em.chainColor
        const c = Theme.controlGridColors
        return c.length ? c[Math.max(0, colorIndex) % c.length] : Theme.select
    }
    // A cell's accent: an Electra source's control colour on its native pages (the theme's
    // mapping of the Electra palette), else its section's
    function cellAccent(ctrl) {
        if (!ctrl)
            return accent(0)
        return ctrl.paletteColor !== "" ? Theme.paletteColor(ctrl.paletteColor) : accent(ctrl.colorIndex)
    }

    // A bar of tabs: the group bar, the slot tiles, the page tabs
    component TabBar: ListView {
        id: bar
        property var tapAction: null
        property real fill: 0       // >0: the tabs share the width, else as wide as their text
        property bool colored: false
        orientation: ListView.Horizontal
        spacing: root.gap
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        height: root.barHeight
        onCountChanged: Qt.callLater(scrollToCurrent)
        onModelChanged: Qt.callLater(scrollToCurrent)
        function scrollToCurrent() {
            for (let i = 0; i < count; i++)
                if (model[i] && model[i].current) { positionViewAtIndex(i, ListView.Contain); return }
        }
        delegate: Rectangle {
            id: tab
            required property int index
            required property var modelData
            readonly property bool current: modelData.current === true
            readonly property color tint: bar.colored ? root.accent(modelData.colorIndex || 0) : Theme.select
            width: bar.fill > 0 ? Math.max(tabText.implicitWidth + 16, (bar.width - (bar.count - 1) * bar.spacing) / Math.max(1, bar.count))
                                : tabText.implicitWidth + 20
            height: bar.height
            color: current ? Theme.select : Theme.tabFill
            border.color: current ? "transparent" : Theme.tabFrame
            border.width: !current && Theme.tabFrame.a > 0 ? 1 : 0
            radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 2) : 0
            Rectangle {
                visible: bar.colored
                width: parent.width
                height: Math.max(2, Math.round(parent.height / 8))
                anchors.bottom: parent.bottom
                color: tab.tint
            }
            Text {
                id: tabText
                anchors.centerIn: parent
                width: Math.min(implicitWidth, tab.width - 8)
                elide: Text.ElideRight
                text: tab.modelData.name + (tab.modelData.midi ? "  " + tab.modelData.midi : "")
                color: tab.current ? Theme.selectText : Theme.text
                font.family: Theme.fontFamily
                font.weight: Theme.gridPagesBarWeight
                font.capitalization: Theme.gridPagesBarCaps ? Font.AllUppercase : Font.MixedCase
                font.pixelSize: root.textSize
            }
            TapHandler { onTapped: if (bar.tapAction) bar.tapAction(tab.index) }
        }
    }

    // A place of the grid (a cell starting there): the page's, or a detail page's in its panel
    component CellItem: Item {
        id: slot
        required property int index
        property var cellList: root.em.cellList
        readonly property var ctrl: cellList[index]
        readonly property int row: Math.floor(index / root.columns)
        readonly property int column: index % root.columns
        readonly property bool isWidget: ctrl !== null && ctrl.isWidget
        // in the active set (the active row's encoders drive it)
        readonly property bool lit: ctrl !== null && ctrl.selected
        readonly property bool litBackground: !root.dimStyle && root.showActive && lit
        opacity: root.dimStyle && root.showActive && !lit ? Theme.gridPagesDimOpacity : 1
        Behavior on opacity { enabled: Theme.animationsEnabled; NumberAnimation { duration: Theme.gridPagesDimMs } }
        x: page.gridX + column * page.cellWidth
        y: row * page.rowHeight + page.labelHeight + 1
        width: (ctrl ? ctrl.span : 1) * page.cellWidth - root.gap
        // (a widget may span rows: its label band is the first row's)
        height: (ctrl ? ctrl.rowSpan : 1) * page.rowHeight - root.gap - page.labelHeight - 1
        visible: ctrl !== null && ctrl.valid
        z: 1

        ControlCell {
            anchors.fill: parent
            visible: slot.ctrl !== null && slot.ctrl.valid && slot.ctrl.kind !== "envelope" && !slot.isWidget
            ctrl: slot.ctrl
            dimmed: root.cc.selectMode
            accent: root.cellAccent(slot.ctrl)
            color: slot.litBackground ? Theme.gridPagesActiveBackground
                                      : slot.ctrl !== null && slot.ctrl.active ? Theme.panel : Theme.panelHighlight
        }
        GridEnvelopeCell {
            anchors.fill: parent
            visible: slot.ctrl !== null && slot.ctrl.kind === "envelope"
            ctrl: slot.ctrl
            dimmed: root.cc.selectMode
            accent: root.cellAccent(slot.ctrl)
            color: slot.litBackground ? Theme.gridPagesActiveBackground : Theme.panel
        }
        // An Electra preset's Lua widget (its own touch and knobs)
        Loader {
            anchors.fill: parent
            active: slot.isWidget
            sourceComponent: Component {
                GridWidgetCell {
                    ctrl: slot.ctrl
                    dimmed: root.cc.selectMode
                    accent: root.cellAccent(slot.ctrl)
                    background: slot.litBackground ? Theme.gridPagesActiveBackground : Theme.paletteBackground
                }
            }
        }
        ModulationMarker {
            ctrl: slot.ctrl
            width: slot.ctrl && slot.ctrl.kind === "envelope" ? parent.width / Math.max(1, slot.ctrl.span) : parent.width
            anchors.fill: undefined
            height: parent.height
        }
        // The selected cell
        Rectangle {
            anchors.fill: parent
            visible: slot.ctrl !== null && slot.ctrl.current && !root.cc.selectMode
            color: "transparent"
            radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, width / 2, height / 2) : 0
            border.color: Theme.controlGridCurrent
            border.width: Theme.controlGridCurrentWidth
        }
        GridCellTouch { ctrl: slot.ctrl; enabled: !slot.isWidget }
    }

    Column {
        id: header
        width: parent.width
        spacing: root.gap
        // (no bars for the chain and its slot: the chain options side bar chooses them, the grid
        // gets the height; the model still has them: em.groups / em.slots, tapGroup / tapSlot)
        TabBar {
            width: parent.width
            height: Math.round(root.barHeight * 0.8)
            model: root.em.pages
            visible: count > 1
            tapAction: i => root.em.tapPage(i)
        }
    }

    // The page
    Item {
        id: page
        y: header.height + root.gap
        width: parent.width
        height: parent.height - y

        readonly property real indexWidth: Math.max(14, Math.round(root.barHeight * 0.7))
        readonly property real cellWidth: Math.floor((width - indexWidth - root.gap + root.gap) / root.columns)
        readonly property real rowHeight: Math.floor((height + root.gap) / (root.rows + (root.buttonRow ? root.buttonRowShare : 0)))
        readonly property real labelHeight: Math.max(10, Math.min(20, Math.round(rowHeight * 0.17)))
        readonly property real gridX: 0
        // the row numbers right of the cells
        readonly property real indexX: root.columns * cellWidth

        Text {
            visible: root.em.pageEmpty
            anchors.centerIn: parent
            text: "No controllers"
            color: Theme.textOff
            font.family: Theme.fontFamily
            font.pixelSize: root.textSize
        }

        // A source processor's lanes page (pageKind "lanes"): a tile per lane with its live value
        // (a bar from the middle for a bipolar lane), its bindings; a tap: "bind to..."
        Grid {
            id: lanes
            visible: root.em.pageKind === "lanes"
            x: page.gridX
            columns: Math.max(1, Math.floor(root.columns / 2))
            spacing: root.gap
            Text {
                visible: root.em.lanes.length === 0
                text: "No lanes yet (a preset's data pipes show here once they send)"
                color: Theme.textOff
                font.family: Theme.fontFamily
                font.pixelSize: root.textSize
            }
            Repeater {
                model: root.em.lanes
                Rectangle {
                    id: lane
                    required property int index
                    required property var modelData
                    readonly property real v: root.em.lanesValues[index] !== undefined ? root.em.lanesValues[index] : 0
                    readonly property bool bip: modelData.bipolar
                    width: 2 * page.cellWidth - root.gap
                    height: 2 * page.rowHeight - root.gap
                    color: Theme.panel
                    radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 4) : 0
                    Text {
                        x: 6; y: 4
                        width: parent.width - 12
                        text: lane.modelData.name
                        elide: Text.ElideRight
                        color: Theme.text
                        font.family: Theme.fontFamily
                        font.pixelSize: root.textSize
                    }
                    Text {
                        x: 6
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 12
                        text: (lane.modelData.bindings ? lane.modelData.bindings + " bound · " : "") + "bind to..."
                        color: Theme.textOff
                        font.family: Theme.fontFamily
                        font.pixelSize: Math.round(root.textSize * 0.8)
                    }
                    Rectangle {
                        id: bar
                        x: 6
                        width: parent.width - 12
                        height: Math.max(4, Math.round(parent.height * 0.12))
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 6
                        color: Theme.panelHighlight
                        Rectangle {
                            readonly property real zero: lane.bip ? 0.5 : 0
                            readonly property real pos: lane.bip ? (lane.v + 1) / 2 : lane.v
                            x: parent.width * Math.min(zero, pos)
                            width: Math.max(2, parent.width * Math.abs(pos - zero))
                            height: parent.height
                            color: Theme.controlGridModulation
                        }
                    }
                    TapHandler { onTapped: root.em.tapLane(lane.index) }
                }
            }
        }

        // The row numbers: the active row lit, control sets (two rows) as alternating shades
        Repeater {
            model: root.rows
            Rectangle {
                id: rowIndex
                required property int index
                // (the active set's rows: the paging window of 8 lights two)
                readonly property bool active: root.em.activeRows.indexOf(index) >= 0 && !root.em.pageEmpty
                x: page.indexX
                y: index * page.rowHeight
                width: page.indexWidth
                height: page.rowHeight - root.gap
                visible: index < root.em.pageRows
                color: active ? Theme.select : Theme.gridPagesRowPlain ? "transparent"
                     : (Math.floor(index / 2) % 2 ? Theme.panelHighlight : Theme.separator)
                Text {
                    anchors.centerIn: parent
                    text: rowIndex.index + 1
                    color: rowIndex.active ? Theme.selectText : Theme.textOff
                    font.family: Theme.fontFamily
                    font.pixelSize: root.textSize
                }
                TapHandler { onTapped: root.em.tapRow(rowIndex.index) }
            }
        }

        // The labels over the rows: a group's run of cells. On an Electra source's native page its
        // groups, in their colours: a label over its columns, or a frame around its rows (rows > 1);
        // highlighted / buttonlike: the label as a filled bar
        Repeater {
            model: root.em.labels
            Item {
                id: label
                required property var modelData
                required property int index
                readonly property bool ownGroup: modelData.color !== undefined   // a group of the source's own page (its colour)
                readonly property color tint: ownGroup ? Theme.paletteColor(modelData.color) : root.accent(modelData.colorIndex)
                readonly property int frameRows: ownGroup && modelData.rows > 1 ? modelData.rows : 0
                readonly property bool filled: ownGroup && (modelData.variant === "highlighted" || modelData.variant === "buttonlike")
                x: page.gridX + modelData.first * page.cellWidth
                y: modelData.row * page.rowHeight
                width: (modelData.last - modelData.first + 1) * page.cellWidth - root.gap
                height: page.labelHeight
                opacity: root.dimStyle && root.showActive && root.em.labelsActive[index] !== true ? Theme.gridPagesDimOpacity : 1
                Behavior on opacity { enabled: Theme.animationsEnabled; NumberAnimation { duration: Theme.gridPagesDimMs } }
                Rectangle {
                    visible: label.frameRows === 0
                    width: parent.width
                    height: label.ownGroup ? 1 : Math.max(2, Math.round(page.labelHeight / 6))
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: label.ownGroup ? Math.round(page.labelHeight / 2) - 1 : 0
                    color: label.tint
                    opacity: label.ownGroup ? 0.6 : 1
                }
                // a frame: around the rows it spans, its text on the top edge
                Rectangle {
                    visible: label.frameRows > 0
                    y: Math.round(page.labelHeight / 2)
                    x: -Math.round(root.gap / 2) - 1
                    width: parent.width + 2 * (Math.round(root.gap / 2) + 1)
                    height: label.frameRows * page.rowHeight - root.gap / 2 - y
                    color: "transparent"
                    border.color: label.tint
                    border.width: 1
                    opacity: 0.6
                }
                Rectangle {
                    // (the text's background over the line or the frame's top edge; a highlighted
                    // or buttonlike group: a bar filled in its colour, buttonlike rounded)
                    visible: label.ownGroup
                    anchors.horizontalCenter: labelText.horizontalCenter
                    anchors.verticalCenter: labelText.verticalCenter
                    width: label.filled ? label.width : labelText.paintedWidth + 8
                    height: labelText.paintedHeight
                    color: label.filled ? label.tint : Theme.background
                    radius: label.modelData.variant === "buttonlike" ? height / 2 : 0
                }
                Text {
                    id: labelText
                    width: parent.width
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: label.ownGroup ? 0 : Math.max(2, Math.round(page.labelHeight / 6)) + 1
                    horizontalAlignment: label.ownGroup || Theme.gridPagesGroupTitleCentred ? Text.AlignHCenter : Text.AlignLeft
                    text: label.modelData.text
                    elide: Text.ElideRight
                    color: label.filled ? Theme.paletteBackground
                         : label.ownGroup || Theme.gridPagesGroupTitleCentred ? label.tint : Theme.textOff
                    font.family: Theme.fontFamily
                    font.weight: Theme.gridPagesGroupTitleCentred ? Theme.fontWeight : Font.Normal
                    font.capitalization: Theme.gridPagesGroupTitleCentred ? Font.AllUppercase : Font.MixedCase
                    font.pixelSize: Math.max(Theme.tkPx(6), Math.round(page.labelHeight * 0.75))
                }
            }
        }

        // The cells: one item a place, a wide cell (an envelope) from its first place
        Repeater {
            model: root.columns * root.rows
            CellItem {}
        }

        // A detail page shown over the page (an Anton source's, docs/qt-grid-layout.md "Detail
        // pages"): the page dimmed under it, a touch outside its panel closes it (and on the page
        // tabs above), its controls in their cells inside a framed panel; the encoders' row is in
        // the panel while it shows (back closes it too)
        Rectangle {
            id: detailCatcher
            objectName: "gridPagesDetailCatcher"
            visible: root.detailShown
            x: -page.x
            y: -page.y
            width: root.width
            height: root.height
            z: 8
            color: Theme.background
            opacity: 0.55
            MouseArea {
                anchors.fill: parent
                onPressed: root.em.closeDetail()
            }
        }
        Item {
            id: detailLayer
            objectName: "gridPagesDetail"
            visible: root.detailShown
            anchors.fill: parent
            z: 9
            readonly property var d: root.em.detail || ({})
            Rectangle {
                // the panel: its cells' rows, their label bands included
                readonly property real m: Math.max(2, Math.round(root.gap / 2))
                x: page.gridX + (detailLayer.d.column || 0) * page.cellWidth - m
                y: (detailLayer.d.row || 0) * page.rowHeight - m
                width: (detailLayer.d.columns || 1) * page.cellWidth - root.gap + 2 * m
                height: (detailLayer.d.rows || 1) * page.rowHeight - root.gap + 2 * m
                color: Theme.background
                border.color: Theme.select
                border.width: 2
                radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, 8) : 0
                // (a touch on the panel between its cells: not outside it)
                MouseArea { anchors.fill: parent }
                Rectangle {
                    x: 10
                    y: -Math.round(height / 2) + 1
                    width: detailTitle.paintedWidth + 12
                    height: detailTitle.paintedHeight
                    color: Theme.background
                    Text {
                        id: detailTitle
                        anchors.centerIn: parent
                        text: detailLayer.d.name || ""
                        color: Theme.select
                        font.family: Theme.fontFamily
                        font.weight: Theme.gridPagesBarWeight
                        font.pixelSize: Math.max(Theme.tkPx(6), Math.round(page.labelHeight * 0.8))
                    }
                }
            }
            Repeater {
                model: root.detailShown ? root.columns * root.rows : 0
                CellItem { cellList: root.em.detailCellList }
            }
        }

        // A Mini page's context buttons, below its grid (a column each): held while pressed (its
        // script's switch callback hears the press and the release; a pad is held, a toggle
        // switches, a list steps); the V5's F1-F4 press them too
        Repeater {
            model: root.buttonRow ? root.em.buttons : []
            Rectangle {
                id: button
                required property int index
                required property var modelData
                readonly property bool valid: modelData.valid === true
                readonly property color tint: modelData.color !== "" ? Theme.paletteColor(modelData.color) : root.accent(0)
                readonly property real inset: Math.round(page.rowHeight * 0.08)
                objectName: "gridPagesButton" + index
                x: page.gridX + index * Math.max(1, root.columns / 4) * page.cellWidth
                y: root.rows * page.rowHeight + inset
                width: Math.max(1, root.columns / 4) * page.cellWidth - root.gap
                height: Math.round(page.rowHeight * root.buttonRowShare) - root.gap - inset
                visible: valid
                z: root.detailShown ? 10 : 1
                radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, height / 2) : 0
                color: modelData.on ? tint : Theme.panel
                border.color: tint
                border.width: 1
                opacity: root.cc.selectMode ? Theme.gridPagesDimOpacity : 1
                Column {
                    anchors.centerIn: parent
                    width: parent.width - 8
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: button.modelData.name
                        elide: Text.ElideRight
                        color: button.modelData.on ? Theme.paletteBackground : Theme.text
                        font.family: Theme.fontFamily
                        font.weight: Theme.gridPagesBarWeight
                        font.pixelSize: root.textSize
                    }
                    Text {
                        width: parent.width
                        visible: text !== ""
                        horizontalAlignment: Text.AlignHCenter
                        text: button.modelData.valueText
                        elide: Text.ElideRight
                        color: button.modelData.on ? Theme.paletteBackground : Theme.textOff
                        font.family: Theme.fontFamily
                        font.pixelSize: Math.round(root.textSize * 0.85)
                    }
                }
                TapHandler {
                    enabled: button.valid
                    onPressedChanged: root.em.pressButton(button.index, pressed)
                }
            }
        }

        // The page's widget (envelope, filter, plugin widgets, ...) over the active row for
        // controlGridWidgetMs after a change of its values or the screen (gridWidgetPoke), as the
        // grid layouts, where the theme switches it on (Theme.gridPagesWidgetOverlay, off by
        // default: the daw layout's chain pane shows the widget); not interactive (touch goes to
        // the cells beneath)
        Item {
            id: widgetOverlay
            objectName: "gridPagesWidgetOverlay"
            property bool used: false
            x: page.gridX
            y: root.em.activeRow * page.rowHeight
            width: root.columns * page.cellWidth - root.gap
            height: page.rowHeight - root.gap
            z: 5
            enabled: false
            opacity: 0
            visible: opacity > 0 && root.cc.widgetType !== "" && root.cc.widgetType !== "tk"
            Behavior on opacity { NumberAnimation { duration: 200 } }
            Timer {
                id: hideTimer
                interval: Theme.controlGridWidgetMs
                onTriggered: widgetOverlay.opacity = 0
            }
            Connections {
                target: root.cc
                function onGridWidgetPoke(n, v) {
                    // (an envelope's own cell shows it: no overlay for the envelope widget)
                    if (!Theme.gridPagesWidgetOverlay || root.cc.widgetType === "envelope")
                        return
                    widgetOverlay.used = true
                    widgetOverlay.opacity = 1
                    hideTimer.restart()
                }
            }
            Rectangle {
                anchors.fill: parent
                color: Theme.widgetBackground
                border.color: Theme.frameActive
                border.width: 2
            }
            Loader {
                anchors.fill: parent
                anchors.margins: 2
                active: widgetOverlay.used
                sourceComponent: Component { ControlWidget { cc: root.cc; lazy: true } }
            }
        }
    }
}
