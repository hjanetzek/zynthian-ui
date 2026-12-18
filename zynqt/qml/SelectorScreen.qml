// A selector screen (zynqt.screens): a list with an info pane (and a category list on the left
// if the screen has categories), or a grid of tiles. Tap selects and activates, long press is a bold press.
import QtQuick
import QtQuick.Effects

Item {
    id: root

    property var screen: null
    // Shown in a narrow sheet (Main.qml, layouts with sheets): the list without the info pane
    property bool compact: false
    readonly property bool isGrid: screen !== null && screen.viewKind === "grid"
    readonly property var entries: screen ? screen.entryModel : null

    // Theme options the screens' Python side needs (the content of the list depends on them)
    readonly property bool flatPresetList: Theme.flatPresetList
    function reportTheme() { if (screen && screen.setFlatPresetList) screen.setFlatPresetList(flatPresetList) }
    onFlatPresetListChanged: reportTheme()
    onScreenChanged: reportTheme()
    Component.onCompleted: reportTheme()

    // What the knobs do, beside the list (+<theme>/SelectorHints.qml; none by default)
    SelectorHints {
        id: hints
        anchors.fill: parent
        z: 1
        texts: !root.isGrid && root.screen && root.screen.knobHints ? root.screen.knobHints : []
    }

    // Categories (engine groups) as a second list on the left (+<theme>/SelectorCategories.qml)
    SelectorCategories {
        id: cats

        anchors.left: parent.left
        anchors.leftMargin: hints.leftInset
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: visible ? Math.round(parent.width * Theme.categoryWidth) : 0
        visible: !root.isGrid && root.screen !== null && root.screen.categories.length > 1
        screen: visible ? root.screen : null
    }

    // List background: grey also below the last entry
    Rectangle {
        anchors.left: list.left
        anchors.right: list.right
        anchors.top: list.top
        anchors.bottom: parent.bottom
        anchors.leftMargin: -Theme.listPadding
        anchors.rightMargin: -Theme.listPadding
        anchors.topMargin: -Theme.listPadding
        visible: list.visible
        color: Theme.listBackground
    }

    ListView {
        id: list

        anchors.left: cats.right
        anchors.leftMargin: (cats.visible ? 2 : 0) + Theme.listPadding
        anchors.top: parent.top
        anchors.topMargin: Theme.listPadding
        anchors.bottom: statusLine.visible ? statusLine.top : parent.bottom
        anchors.right: info.left
        anchors.rightMargin: 2 + Theme.listPadding
        visible: !root.isGrid
        clip: true
        model: root.isGrid ? null : root.entries
        currentIndex: root.screen ? root.screen.index : -1
        spacing: Theme.listSpacing
        boundsBehavior: Flickable.StopAtBounds
        highlightMoveDuration: 0
        // Screens with groups to browse (sectionIndex >= 0: the flat preset list): the section
        // title of the selection in view with it where it fits
        readonly property int sectionIndex: root.screen && root.screen.sectionIndex !== undefined
                                            ? root.screen.sectionIndex : -1
        onCurrentIndexChanged: {
            if (sectionIndex >= 0 && sectionIndex === currentIndex - 1)
                positionViewAtIndex(sectionIndex, ListView.Contain)
            positionViewAtIndex(currentIndex, ListView.Contain)
        }
        // also once the list has its size (a view created with a selection further down: at
        // start, after a theme switch)
        function showCurrent() {
            if (currentIndex >= 0 && count > 0 && height > 0) {
                if (sectionIndex >= 0)
                    positionViewAtIndex(sectionIndex, ListView.Beginning)
                positionViewAtIndex(currentIndex, ListView.Contain)
            }
        }
        // new entries (the list filled again): from its section title
        onCountChanged: if (sectionIndex >= 0) Qt.callLater(showCurrent)
        onVisibleChanged: if (visible && sectionIndex >= 0) Qt.callLater(showCurrent)
        Connections {
            target: root.screen
            ignoreUnknownSignals: true
            function onShowSection(index) {
                list.positionViewAtIndex(index, ListView.Beginning)
                list.positionViewAtIndex(list.currentIndex, ListView.Contain)
            }
        }
        Component.onCompleted: Qt.callLater(showCurrent)
        onHeightChanged: Qt.callLater(showCurrent)

        delegate: Panel {
            id: row

            required property int index
            required property string title
            required property bool separator
            required property bool entryEnabled
            readonly property bool current: index === list.currentIndex
            // Section headers as LCARS bars (Theme.separatorStyle "bar"): a short block, the label
            // on the background after it, without Tk's text markers ("> MIDI", "SD> ...")
            readonly property bool headerBar: separator && Theme.separatorStyle === "bar"

            width: list.width
            height: Theme.listRowHeight
            color: headerBar ? "transparent" : (separator ? Theme.separator : (current ? Theme.select : Theme.listRowFill))
            borderColor: separator ? (headerBar ? "transparent" : Theme.listHeaderFrame) : Theme.listRowFrame
            borderWidth: Math.max(Theme.frameWidth, separator && !headerBar && Theme.listHeaderFrame.a > 0 ? 1 : 0)
            button: true
            Behavior on color { enabled: Theme.animate; ColorAnimation { duration: Theme.motionMs / 2 } }

            Rectangle {
                id: headerBlock
                visible: row.headerBar
                anchors.verticalCenter: parent.verticalCenter
                width: Math.round(Theme.listRowHeight * 1.1)
                height: Math.round(parent.height * 0.62)
                topRightRadius: height / 2
                bottomRightRadius: height / 2
                color: Theme.separator
            }

            Label {
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: row.headerBar ? headerBlock.right : parent.left
                anchors.right: parent.right
                anchors.leftMargin: row.headerBar ? 8 : Theme.listTextMargin
                elide: Text.ElideRight
                text: row.headerBar ? row.title.replace(/^\S{0,4}>\s*/, "") : row.title
                color: row.headerBar ? Theme.separator
                                     : row.separator ? Theme.separatorText : (row.current ? Theme.selectText
                                                        : (row.entryEnabled ? Theme.text : Theme.disabled))
                size: Theme.listTextSize * (row.headerBar ? 0.85 : 1)
                title: true
            }

            TapHandler {
                enabled: !row.separator
                onTapped: root.screen.activate(row.index, "S")
                onLongPressed: root.screen.activate(row.index, "B")
            }
        }
    }

    // Status under the list (zynthian_gui_zs3's waiting label: centred, 0.85 F, color_ml)
    Label {
        id: statusLine
        anchors.left: list.left
        anchors.right: list.right
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 2
        visible: !root.isGrid && text !== ""
        text: root.screen && root.screen.statusLine !== undefined ? root.screen.statusLine : ""
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        title: true
        size: Theme.listTextSize * 0.85
        color: Theme.statusLine
    }

    // Info pane: text and icon of the selected entry (+<theme>/InfoPane.qml)
    InfoPane {
        id: info

        anchors.right: parent.right
        anchors.rightMargin: hints.rightInset
        anchors.top: parent.top
        anchors.bottom: controls.top
        width: root.isGrid || root.compact ? 0 : parent.width * (cats.visible ? Theme.categoryInfoWidth : Theme.infoWidth)
        visible: !root.isGrid && !root.compact && !sideList.shown
        icon: root.screen ? root.screen.currentIcon : ""
        info: root.screen ? root.screen.currentInfo : ""
        // Engines: quality stars and complexity gears (-1: none)
        quality: root.screen && root.screen.currentQuality !== undefined ? root.screen.currentQuality : -1
        complexity: root.screen && root.screen.currentComplexity !== undefined ? root.screen.currentComplexity : -1
    }
    // The screen's side list in the info pane's place (the presets' banks in the daw layout)
    SelectorSide {
        id: sideList
        readonly property bool shown: !root.isGrid && !root.compact && entries.length > 0
        visible: shown
        screen: root.isGrid ? null : root.screen
        x: info.x
        anchors.top: parent.top
        anchors.bottom: controls.top
        width: info.width
    }
    // Controller widgets under the info pane (+<theme>/SelectorControls.qml; none by default)
    SelectorControls {
        id: controls
        screen: root.isGrid ? null : root.screen
        anchors.right: parent.right
        anchors.rightMargin: hints.rightInset
        anchors.bottom: parent.bottom
        width: info.width
        height: implicitHeight
    }

    Rectangle {
        anchors.fill: parent
        visible: root.isGrid
        color: Theme.gridBackground
    }

    GridView {
        id: grid

        // gridSpacing: tiles with gaps, as zynthian_gui_selector_grid.update_geometry (the
        // spacing on the left and top, the cells tile + spacing); 0: cells fill the screen
        readonly property real sp: Theme.gridSpacing > 0 ? 2 * Math.floor(root.width * Theme.gridSpacing / columns) : 0
        // The daw layout (2026-12-18): at most 4 columns, tiles of at most ~4.4 x 2.6 finger sizes (tk: the title beside the icon); a
        // grid smaller than the screen is a box, centred
        readonly property bool dawBox: Theme.layoutMode === "daw"
        readonly property real boxCellW: Math.floor(Math.min((root.width - sp) / columns, Theme.fingerPx * 4.4))
        readonly property real boxCellH: Math.floor(Math.min((root.height - sp) / Math.max(1, Math.ceil(count / columns)),
                                                             Theme.fingerPx * 2.6))
        anchors.fill: dawBox ? undefined : parent
        anchors.leftMargin: dawBox ? 0 : sp
        width: dawBox ? Math.min(root.width, columns * boxCellW + sp) : undefined
        height: dawBox ? Math.min(root.height, Math.ceil(count / Math.max(1, columns)) * boxCellH + sp) : undefined
        x: dawBox ? Math.round((root.width - width) / 2) : 0
        y: dawBox ? Math.round((root.height - height) / 2) : 0
        leftMargin: dawBox ? sp : 0
        topMargin: sp
        visible: root.isGrid
        clip: true
        model: root.isGrid ? root.entries : null
        readonly property int baseColumns: {
            const name = root.screen ? (root.screen.screenName || "") : ""
            const c = name === "main_menu" ? Theme.mainMenuColumns : (name === "add_chain" ? Theme.addChainColumns : 0)
            return c > 0 ? c : (root.screen ? root.screen.gridColumns : 4)
        }
        // fewer, larger tiles when the screen is scaled up (Theme.fitCount); the daw layout: 4 at most
        readonly property int columns: dawBox ? Math.min(4, Theme.fitCount(baseColumns)) : Theme.fitCount(baseColumns)
        function reportLayout() { if (root.isGrid) root.screen.setGridLayout(columns, Theme.gridPlaceholders) }
        onColumnsChanged: reportLayout()
        Connections {
            target: root
            function onScreenChanged() { grid.reportLayout() }
        }
        Component.onCompleted: { reportLayout(); Qt.callLater(showCurrent) }
        cellWidth: dawBox ? boxCellW : sp > 0 ? 2 * Math.floor((root.width - sp) / (columns * 2)) : Math.floor(width / columns)
        cellHeight: dawBox ? boxCellH : sp > 0 ? 2 * Math.floor((root.height - sp) / (columns * 2))
                           // the rows fill the height; scaled up, as high as before scaling (the
                           // grid scrolls) rather than squeezed into more rows
                           : Math.floor(Math.min(height, Math.max(height / Math.max(1, Math.ceil(count / columns)),
                                                                  height * Theme.uiScale / Math.max(1, Math.ceil(count / baseColumns)))))
        currentIndex: root.screen ? root.screen.index : -1
        // More rows than fit (tk: as many rows shown as columns, as Tk; other aspect ratios than
        // 5:3): the grid scrolls as Tk's canvas (drag, wheel) and keeps the selection in view
        interactive: contentHeight + topMargin > height
        boundsBehavior: Flickable.StopAtBounds
        // the selected tile into view (Tk's _draw_selection), the top spacing shown on the first row
        function showCurrent() {
            if (currentIndex < 0 || count === 0 || cellHeight <= 0)
                return
            forceLayout()
            if (currentIndex < columns)
                contentY = -topMargin
            else
                positionViewAtIndex(currentIndex, GridView.Contain)
        }
        onCurrentIndexChanged: showCurrent()
        // also once the cells have their size and the entries are there (a screen shown again
        // with a selection further down)
        onCountChanged: Qt.callLater(showCurrent)
        onCellHeightChanged: Qt.callLater(showCurrent)

        delegate: GridTile {
            required property int index
            required property string title
            required property string icon
            required property bool entryEnabled
            required property bool separator   // a placeholder cell: darkened, empty

            width: grid.cellWidth
            height: grid.cellHeight
            tileIndex: index
            tileTitle: title
            tileIcon: icon
            enabledEntry: entryEnabled
            placeholder: separator
            selected: index === grid.currentIndex
            spacing: grid.sp
            onActivated: (t) => root.screen.activate(index, t)
        }
    }
}
