// Chain control as zynthian_gui_chain_control + zynthian_gui_control, for every theme (shared:
// layout, content and touch; themes give its parts their look: ChainNode, ControlPageRow,
// Controller, and the tokens sideChainBackground, controllerColumn, controllerGap). The page list
// (a Tk selector list) and the four controllers in a column of controllerColumn (tk: a quarter)
// of the screen width at the right; the side chain (zynthian_side_chain, a fifth of the width)
// only in select mode. The page's widget below the list (audio file, envelope, filter: half of
// it) or instead of it (the other widgets). The side chain's nodes other than processors open
// their screens (Tk shows them as subscreens in place). In a Grid layout
// (ZYNTHIAN_QT_CONTROL_LAYOUT grid: GridPages, docs/qt-grid-layout.md) the Grid pages
// take the page list's and the controllers' place. A controller's detail view (ModulationDetail:
// its modulation bindings and MIDI learn) covers it all while shown.
import QtQuick

Rectangle {
    id: root

    // (set by the theme playground: its fake chain control)
    property var cc: zyn.chainControl
    // The side column: Tk's side chain in select mode (keypad layout); the daw layout's chain pane
    // by its own toggle (cc.chainPaneShown: the top bar's view button), non-modal: the
    // controllers, the widget and the top bar stay chain control's beside it
    readonly property bool chainShown: cc.isChain && (touchPane ? cc.chainPaneShown === true : cc.selectMode)
    // The daw layout: the chain pane (ChainSidePane: slim items, previous / next chain, the chains
    // list) instead of Tk's side chain
    readonly property bool touchPane: Theme.layoutMode === "daw"
    readonly property real sideWidth: !chainShown ? 0
                                      : touchPane ? Math.round(Math.max(3.2 * Theme.fingerPx, Math.min(5 * Theme.fingerPx, 0.2 * width)))
                                      : Math.floor(0.2 * width)
    readonly property bool gridShown: cc.gridShown
    // (the processor's own widget set to fullscreen, cc.widgetFullscreen: the whole list's place)
    readonly property bool widgetHalf: cc.widgetFullscreen !== true
                                       && ["audio_file", "envelope", "filter", "drawbar", "unsupported"].indexOf(cc.widgetType) >= 0
    // A third-party widget on the widget shim (widgetType "tk", zynqt/widget_shim.py): placed by
    // Theme.thirdPartyWidgetPlacement (or the setting), the page list / grid keeps the rest
    readonly property var tkView: cc.tkView
    readonly property bool tkWidget: tkView !== null && cc.widgetType === "tk"
    readonly property bool tkShown: tkWidget && !tkView.collapsed && !(cc.selectMode && tkView.hideOnSelect)
    // (fullscreen, cc.widgetFullscreen: over the whole content area, as placement "overlay")
    readonly property string tkPlacement: cc.widgetFullscreen === true ? "overlay"
                                          : tkView && tkView.placement !== "" ? tkView.placement : Theme.thirdPartyWidgetPlacement
    readonly property real tkReserve: !tkShown ? 0 : tkPlacement === "lowerHalf" ? 0.5 : tkPlacement === "lowerThird" ? 1 / 3 : 0
    // The widget over the whole content area (placement "overlay"): the page list and the grid
    // below get no input. Stacking isn't enough: Qt delivers a press to the pointer handlers of
    // the items below too (passive grabs), and the grid's DragHandlers take a drag over from
    // the widget's touch area past the drag threshold (the widget's slider stops, the controller
    // under the finger moves); the list's TapHandlers select a page on a tap between controls
    readonly property bool tkCovers: tkShown && tkReserve === 0

    // The daw layout: a menu (Chain Options, MIDI input, audio output: zyn.paneList, the current
    // screen or the one under its sheet) in the control pane, right of the chain pane, instead of
    // full screen; Main.qml puts its view into controlPaneBody. Its header: a back button (the
    // kits' back switch: zyn.paneBack; the presets back to the banks), the breadcrumbs of where
    // one is (Options > Bank > Preset: a tap jumps back there) and a close button (the whole
    // pane: zyn.closePane); no title (the top bar has it). The playground sets these to its fakes
    property bool controlPaneShown: touchPane && zyn.paneShown === true
    property string controlPaneTitle: zyn.paneList ? zyn.paneList.title : ""
    // the pane screen the menu's stack started with (its node is marked in the chain pane)
    property string controlPaneScreen: controlPaneShown ? (zyn.paneRoot || zyn.paneScreen) : ""
    property var backControlPane: function () { zyn.paneBack() }
    // the breadcrumbs: [{label, current}] of the pane's stack, a tap jumps back to that one
    property var controlPaneCrumbs: zyn.paneCrumbs || []
    property var jumpControlPane: function (i) { zyn.paneJump(i) }
    property var closeControlPane: function () { zyn.closePane() }
    readonly property alias controlPaneBody: controlPaneBody

    color: Theme.background

    // Side chain (zynthian_side_chain): blocks coloured by kind, lines between them
    Rectangle {
        id: side
        x: 0
        width: root.sideWidth
        height: root.height
        visible: root.chainShown && !root.touchPane
        color: Theme.sideChainBackground

        readonly property int blockWidth: 2 * Math.floor(0.45 * width)
        readonly property int blockHeight: Math.floor(0.12 * height)
        readonly property int vSpacing: 2 * Math.floor(blockHeight / 10)

        ListView {
            id: nodes
            anchors.fill: parent
            anchors.topMargin: Math.floor(side.vSpacing / 2)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: root.cc.chainNodes
            currentIndex: root.cc.chainNode
            highlightMoveDuration: 0
            // Tk scrolls only to bring the selected node into view
            highlightFollowsCurrentItem: false
            onCurrentIndexChanged: Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain))
            onModelChanged: { positionViewAtBeginning(); Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain)) }

            delegate: Item {
                id: node
                required property int index
                required property var modelData
                readonly property bool selected: index === nodes.currentIndex
                width: nodes.width
                height: side.blockHeight + side.vSpacing

                ChainNode {
                    node: parent.modelData
                    selected: parent.selected
                    sideWidth: side.width
                    sideHeight: side.height
                    blockWidth: side.blockWidth
                    blockHeight: side.blockHeight
                    vSpacing: side.vSpacing
                }
                TapHandler {
                    longPressThreshold: 0.3
                    onTapped: root.cc.nodeTapped(node.index)
                    onLongPressed: root.cc.nodeLongPressed(node.index)
                }
            }
        }
    }

    ChainSidePane {
        id: pane
        objectName: "chainPane"
        width: root.sideWidth
        height: root.height
        visible: root.chainShown && root.touchPane
        cc: root.cc
        openScreen: root.controlPaneScreen
        // the page's Qt widget where the control area shows none: the Grid layouts (their
        // envelope cells show the envelope; a third-party widget has its own area and switch)
        widgetShown: root.cc.gridPagesLayout === true && root.gridShown
                     && ["", "tk", "envelope", "unsupported"].indexOf(root.cc.widgetType) < 0
    }

    // The control subscreen
    Item {
        id: sub
        x: side.visible || pane.visible ? root.sideWidth + 2 : 0
        width: root.width - x
        height: root.height
        // (covered by the control pane: its controllers and grid take no input)
        enabled: !root.controlPaneShown

        // Controllers (zynthian_gui_control's sidebar: SHOW/HIDE_SIDEBAR)
        Column {
            id: controllers
            anchors.right: parent.right
            width: root.cc.sidebarShown && !root.gridShown ? Math.floor(Theme.controllerColumn * root.width) : 0
            visible: root.cc.sidebarShown && !root.gridShown
            height: parent.height
            spacing: 0
            Repeater {
                model: [root.cc.c0, root.cc.c1, root.cc.c2, root.cc.c3]
                Item {
                    required property var modelData
                    width: controllers.width
                    height: Math.floor(controllers.height / 4)
                    Controller {
                        id: controller
                        width: parent.width
                        height: parent.height - Theme.controllerGap
                        ctrl: parent.modelData
                        dimmed: root.cc.selectMode
                    }
                    ModulationMarker { ctrl: parent.modelData; anchors.fill: controller }
                }
            }
        }

        // Page list (a Tk selector list)
        Rectangle {
            id: listArea
            x: 0
            width: parent.width - controllers.width - (controllers.visible ? 1 : 0)
            height: root.widgetHalf ? Math.floor(parent.height / 2) : Math.floor(parent.height * (1 - root.tkReserve))
            visible: (root.cc.widgetType === "" || root.widgetHalf || root.tkWidget) && !root.gridShown
            enabled: !root.tkCovers
            color: Theme.listBackground

            ListView {
                id: pages
                anchors.fill: parent
                anchors.margins: Theme.listPadding
                clip: true
                model: root.cc.pageModel
                currentIndex: root.cc.page
                boundsBehavior: Flickable.StopAtBounds
                highlightFollowsCurrentItem: false
                onCurrentIndexChanged: Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain))
                onCountChanged: { positionViewAtBeginning(); Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain)) }

                spacing: Theme.listSpacing

                delegate: Item {
                    id: row
                    required property int index
                    required property string title
                    required property bool separator
                    required property bool header   // a processor without pages: selectable
                    width: pages.width
                    height: rowLook.height
                    ControlPageRow {
                        id: rowLook
                        width: parent.width
                        current: row.index === pages.currentIndex
                        separator: row.separator
                        header: row.header
                        // Tk's section rows: "> Mixer"
                        text: row.separator || row.header ? "> " + row.title : row.title
                    }
                    // The paging window of 8 (two pages a control surface turns): a bar at the left
                    Rectangle {
                        visible: root.cc.windowRows.indexOf(row.index) >= 0
                        width: Math.max(3, Math.round(Theme.listRowHeight / 10))
                        height: parent.height + pages.spacing
                        color: Theme.select
                    }
                    TapHandler {
                        enabled: !row.separator
                        onTapped: root.cc.pageTapped(row.index)
                    }
                }
            }
        }

        ControlWidget {
            id: widget
            cc: root.cc
            // Tk grids the widget's canvas over the list's full width (the curve's grid 10 px in)
            x: 0
            y: root.widgetHalf ? listArea.height : 0
            width: listArea.width
            height: parent.height - y
            // (the grid shows no widget: "unsupported" says so in the v5 layout only)
            visible: root.cc.widgetType !== "" && root.cc.widgetType !== "tk" && !root.gridShown
        }

        // The Grid layouts: created when chosen
        Loader {
            id: gridPagesView
            width: parent.width
            height: Math.floor(parent.height * (1 - root.tkReserve))
            active: root.cc.gridPagesLayout
            enabled: !root.tkCovers && !root.cc.modulation.shown
            visible: root.gridShown && root.cc.gridPagesLayout
            sourceComponent: Component { GridPages { cc: root.cc } }
        }

        // The widget shim's area (its QML: the widget, in the keypad layout with a bar to collapse
        // it); created when a third-party widget is first shown
        Loader {
            id: tkArea
            anchors.fill: parent
            property bool seen: false
            readonly property int contentWidth: root.gridShown ? width : listArea.width
            readonly property int areaY: root.tkReserve > 0 ? Math.floor(height * (1 - root.tkReserve)) : 0
            readonly property int areaHeight: height - areaY
            readonly property bool tkShown: root.tkShown
            readonly property color barColor: Theme.listBackground
            readonly property color textColor: Theme.text
            readonly property string fontFamily: Theme.fontFamily
            // The daw layout switches widget / controllers with the top bar's view button
            // (ChainControl.view_button): the shim leaves out its own bars (the one above the
            // widget, the one at the bottom while collapsed), their height goes to the widget and
            // the controllers. The keypad layout keeps them
            readonly property bool hostViewSwitch: root.touchPane
            // the whole theme, for the shim's manual QML ports of third-party widgets
            readonly property var theme: Theme
            Connections {
                target: root
                function onTkWidgetChanged() { if (root.tkWidget) tkArea.seen = true }
            }
            active: root.tkView !== null && (seen || root.tkWidget)
            visible: root.tkWidget
            source: root.tkView ? root.tkView.qmlUrl : ""
            onLoaded: item.view = root.tkView
        }

        // The chain's ease-mpe view (zyn.ease, zynqt/ease_view.py; the top bar's view button): over
        // the controllers and the widget, in the daw layout
        Loader {
            id: easeArea
            objectName: "easeArea"
            anchors.fill: parent
            active: root.touchPane && zyn.ease.available && zyn.ease.shown && zyn.ease.surface !== null
            visible: active
            source: "EaseSurfaceView.qml"
        }

        ControlOverlays {
            anchors.fill: parent
            cc: root.cc
            area: root.cc.gridPagesLayout ? gridPagesView : listArea
        }

        // A controller's detail view (its modulation and MIDI learn): over everything here
        ModulationDetail {
            anchors.fill: parent
            cc: root.cc
        }
    }

    // The control pane: a menu over the control subscreen (the daw layout), a header with the back
    // and the close buttons (BACK's plate, as the sheet's), the menu's view below
    Rectangle {
        id: controlPane
        objectName: "controlPane"
        x: sub.x
        width: sub.width
        height: root.height
        visible: root.controlPaneShown
        color: Theme.listBackground
        // touches stay here
        MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = false }

        Item {
            id: paneHeader
            width: parent.width
            height: Math.max(Theme.fingerMinPx, Math.round(Theme.barHeight * 0.85))
            Rectangle { anchors.fill: parent; color: Theme.background }
            BarButton {
                id: paneBack
                objectName: "controlPaneBack"
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: Math.max(height, Theme.fingerPx)
                key: 12          // BACK's plate and LED
                glyph: "\uf060"
                onTapped: root.backControlPane()
            }
            // the breadcrumbs: the pane's stack, the current one lit
            Row {
                id: paneCrumbs
                objectName: "controlPaneCrumbs"
                anchors.left: paneBack.right
                anchors.leftMargin: 2
                anchors.right: paneClose.left
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                spacing: 2
                clip: true
                Repeater {
                    model: root.controlPaneCrumbs
                    BarButton {
                        required property int index
                        required property var modelData
                        objectName: "controlPaneCrumb" + index
                        height: paneCrumbs.height
                        width: Math.max(Theme.fingerPx * 1.5, crumbMetrics.advanceWidth + 2 * Theme.listTextMargin)
                        key: -1
                        fillKey: 2       // CHAIN's plate
                        label: modelData.label.toUpperCase()
                        lit: modelData.current
                        onTapped: if (!modelData.current) root.jumpControlPane(index)
                        TextMetrics {
                            id: crumbMetrics
                            font.pixelSize: Math.round(paneCrumbs.height * 0.42)
                            text: modelData.label.toUpperCase()
                        }
                    }
                }
            }
            BarButton {
                id: paneClose
                objectName: "controlPaneClose"
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.bottom: parent.bottom
                width: Math.max(height, Theme.fingerPx)
                key: 12          // BACK's plate and LED
                glyph: "\uf00d"
                onTapped: root.closeControlPane()
            }
        }
        Item {
            id: controlPaneBody
            objectName: "controlPaneBody"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: paneHeader.bottom
            anchors.bottom: parent.bottom
        }
    }
}
