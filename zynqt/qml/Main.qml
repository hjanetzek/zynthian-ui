// zynthian Qt Quick UI: the window with the screens and their overlays, in logical pixels for
// 960x600 (the Duet's 1920x1200 at output scale 2), inside the layout's frame (zyn.layoutMode,
// docs/qt-layout-modes.md): LayoutKeypad.qml (the top bar, the docked touch keypad) or
// LayoutDaw.qml (the touch bar, the options list as a side sheet).
import QtQuick
import QtQuick.Layouts

Window {
    id: root

    // Screens with their own QML; tempo, alsa_mixer and audio2midi are chain control with a special processor
    readonly property var qmlScreens: ["mixer", "chain_control", "tempo", "alsa_mixer", "audio2midi", "audio_player",
                                       "midi_key_range"]
    readonly property var qmlTitles: ({ mixer: "Mixer", chain_control: "Chain", tempo: "Tempo",
                                        alsa_mixer: "Audio Levels", audio2midi: "Audio \u2794 MIDI",
                                        audio_player: "Audio Player",
                                        midi_key_range: "Note Range & Transpose",
                                        chain_manager: "Chain Manager", launcher: "Launcher",
                                        pattern_editor: "Pattern Editor", control_xy: "X-Y Touchpad",
                                        arranger: "Arranger", note_view: "Notes", modulation: "Modulation" })

    // Titles of the QML screens; the chain manager's as Tk's: "Chain: " and the selected node's chain
    function screenTitle(screen) {
        if (screen === "chain_manager") {
            const g = zyn.chainManager.graph, sel = zyn.chainManager.selection
            if (sel.length && g[sel[0]])
                return "Chain: " + g[sel[0]].rows[0][0].title
        }
        if (screen === "modulation" && zyn.modulationMatrix.chainFilter >= 0)
            return "Modulation: " + zyn.modulationMatrix.chainName
        if (screen === "note_view" && zyn.noteViewModel.hasSong)
            return "Notes: " + zyn.noteViewModel.title
        if (screen === "arranger" && zyn.arrangerModel.hasSong)
            return "Arranger: " + zyn.arrangerModel.title
        return root.qmlTitles[screen] || screen
    }

    // Rotation of the whole UI (zynthian_qt_main.py: ZYNTHIAN_UI_ROTATION), see the item ui below
    readonly property int uiRotation: typeof zynUiRotation !== "undefined" ? zynUiRotation : 0
    // Screen scaling (Admin > Screen Scaling, UI_SCALE_UP / DOWN / RESET, Ctrl +/-/0): a factor on
    // top of the screen's own (Screen.devicePixelRatio, fixed at start), see the item ui below
    readonly property real uiScale: zyn.uiScale > 0 ? zyn.uiScale : 1

    // full screen the screen's size, else 960x600 or ZYNTHIAN_QT_WINDOW_SIZE (zynthian_qt_main.py: window_size)
    width: typeof startSize !== "undefined" ? startSize[0] : 960
    height: typeof startSize !== "undefined" ? startSize[1] : 600
    visible: true
    visibility: startFullScreen ? Window.FullScreen : Window.Windowed
    color: Theme.background
    title: "zynthian"

    // Touch keypad: docked (the screens beside and above it) or not shown. A tap on the status
    // area (as Tk's) or Admin > Docked Touch Keypad shows / hides it (ZYNTHIAN_QT_KEYPAD).
    // The theme's sizes that follow the window (tk: as zynthian_gui_config)
    Binding { target: Theme; property: "screenWidth"; value: ui.width }
    Binding { target: Theme; property: "screenHeight"; value: ui.height }
    Binding { target: Theme; property: "keypadShown"; value: root.keypadDocked }
    Binding { target: Theme; property: "layoutMode"; value: root.layoutMode }
    // The user's animation setting (Admin > Animations, ZYNTHIAN_QT_ANIMATIONS)
    Binding { target: Theme; property: "animationsEnabled"; value: zyn.animations }

    // The layout mode (Admin > Layout, ZYNTHIAN_QT_LAYOUT): the frame loaded below. The keypad
    // belongs to the keypad layout
    readonly property string layoutMode: zyn.layoutMode
    readonly property bool keypadDocked: zyn.keypadDocked && layoutMode === "keypad"
    // In layouts with sheets (daw) the current screen may be drawn as a sheet over the screen
    // that opened it (zyn.baseScreen, zyn.baseList: the options list's opener). The keypad layout's
    // bindings stay as they were (zyn.currentScreen, zyn.currentList), in the same order
    readonly property bool sheetShown: layoutMode === "daw" && zyn.sheetShown
    // ... and a screen in the control pane of the screen drawn (zyn.paneList: chain control's
    // menus in ChainControlScreen's controlPane)
    readonly property bool paneShown: layoutMode === "daw" && zyn.paneShown
    readonly property bool presented: sheetShown || paneShown
    // For the layouts: the screens (their geometry) and the layer above them and their dialogs
    readonly property Item screensItem: screens
    readonly property Item topLayerItem: topLayer
    // The keypad on the right (ZYNTHIAN_UI_TOUCH_NAVIGATION v5_keypad_right)
    readonly property bool keypadRight: typeof zynConfig !== "undefined" && zynConfig.keypadRight === true
    readonly property real screensLeft: keypadDocked && !keypadRight ? Theme.keypadWidth : 0
    readonly property real screensRight: keypadDocked && keypadRight ? Theme.keypadWidth : 0

    readonly property real elbowArm: 180
    readonly property bool elbowShown: Theme.elbow && zyn.topBarShown && layoutMode === "keypad"
    // The optional LCARS touch column (Admin > Touch Column, ZYNTHIAN_QT_TOUCH_COLUMN): the
    // elbow's vertical bar as screen keys, in themes with the elbow
    readonly property bool touchColumnShown: elbowShown && zyn.touchColumn
    readonly property real elbowBarWidth: touchColumnShown ? Theme.touchColumnWidth : Theme.elbowBar * 1.6

    // The frame's colour (Theme.elbowColors) by the screen's family and the mode: MIDI learn
    // (chain control's) wins
    readonly property string screenFamily: {
        if (zyn.currentList) {
            const n = zyn.currentList.screenName || ""
            return ["bank", "preset", "engine", "processor_options", "anton_ports", "controller_settings", "midi_cc"].indexOf(n) >= 0
                   ? "control" : "menu"
        }
        const s = zyn.currentScreen
        if (s === "mixer" || s === "launcher")
            return "mixer"
        if (s === "pattern_editor" || s === "arranger" || s === "note_view")
            return "sequencer"
        if (s === "chain_manager" || s === "modulation")
            return "menu"
        return "control"
    }
    readonly property string learnMode: screens.currentIndex === 1 && zyn.chainControl ? zyn.chainControl.learnMode : ""
    readonly property string frameKey: learnMode === "chain" ? "learnChain" : (learnMode === "global" ? "learnGlobal" : screenFamily)
    readonly property color frameColor: Theme.elbowColors[frameKey] !== undefined ? Theme.elbowColors[frameKey] : Theme.elbowColor

    Binding { target: Theme; property: "uiSideways"; value: ui.sideways }
    // Screen scaling, for themes that need to know it (docs/qt-theming.md "Screen scaling"): the
    // runtime factor and the screen's own scale
    Binding { target: Theme; property: "uiScale"; value: root.uiScale }
    Binding { target: Theme; property: "screenPixelRatio"; value: Screen.devicePixelRatio }
    // Drags start after a distance on the screen (SnapParams.startDistanceMm)
    Binding { target: SnapParams; property: "pixelsPerMm"; value: Screen.pixelDensity > 0 ? Screen.pixelDensity : 6 }
    // The finger size (docs/qt-theming.md "Finger size"): the same pixels per mm, the user's factor
    Binding { target: Theme; property: "pixelsPerMm"; value: SnapParams.pixelsPerMm }
    Binding { target: Theme; property: "touchScale"; value: zyn.touchSize > 0 ? zyn.touchSize : 1 }
    Binding { target: Theme; property: "multitouch"; value: zyn.multitouch }

    // Chain control's layout: the theme's default and whether it has the grid layouts
    // (docs/qt-control-grid.md)
    Component.onCompleted: {
        zyn.chainControl.setThemeLayout(Theme.controlLayout, Theme.controlGrid)
        zyn.chainControl.setThemeGridColors(Theme.controlGridColors)
        zyn.chainControl.setThemeChainColor(Theme.controlGridChainColor)
        zyn.chainControl.setThemeChainColors(Theme.launcherGroupColors)
    }

    // The first frame is on screen: the deferred parts of the UI (Deferred.qml) are created now,
    // in the background. (frameSwapped comes from the render thread: queued to this one.)
    onFrameSwapped: if (!Startup.ready) Startup.ready = true
    Timer {
        // in case no frame comes (a window not exposed)
        interval: 5000
        running: !Startup.ready
        onTriggered: Startup.ready = true
    }

    // Everything visible, rotated by uiRotation (ZYNTHIAN_UI_ROTATION: 0, 90, 180, 270) for
    // displays without output rotation (Qt's eglfs on KMS: no compositor to rotate, and Qt Quick
    // ignores QT_QPA_EGLFS_ROTATION); the layout follows this item's size, not the window's.
    // Touch follows the item transform (raw panel coordinates: evdevtouch, no calibration matrix).
    // Screen scaling: the item is the window's size / uiScale and drawn uiScale times larger, so
    // the UI is laid out again as on a screen with that much larger (smaller) pixels: everything
    // follows (theme tokens, sizes in pixels, the keypad), as with a compositor's output scale.
    Item {
        id: ui
        readonly property bool sideways: root.uiRotation === 90 || root.uiRotation === 270
        anchors.centerIn: parent
        width: (sideways ? root.height : root.width) / root.uiScale
        height: (sideways ? root.width : root.height) / root.uiScale
        rotation: root.uiRotation
        scale: root.uiScale

        // The layout's frame (the bars around the screens): below the screens, which it places by
        // its screensLeft / Top / Right / Bottom; changed at run time (Admin > Layout) without a
        // new engine
        Loader {
            id: frame
            anchors.fill: parent
            sourceComponent: root.layoutMode === "daw" ? dawFrame : keypadFrame
        }
        Component { id: keypadFrame; LayoutKeypad { shell: root } }
        Component { id: dawFrame; LayoutDaw { shell: root } }

        StackLayout {
            id: screens

            anchors.fill: parent
            anchors.leftMargin: frame.item ? frame.item.screensLeft : 0
            anchors.topMargin: frame.item ? frame.item.screensTop : 0
            anchors.rightMargin: frame.item ? frame.item.screensRight : 0
            anchors.bottomMargin: frame.item ? frame.item.screensBottom : 0
            // Screen changes: a short fade-in (Theme.animate; the render thread animates opacity)
            readonly property var shownList: root.presented ? zyn.baseList : zyn.currentList
            onShownListChanged: if (Theme.animate) screenFade.restart()
            onCurrentIndexChanged: if (Theme.animate) screenFade.restart()
            OpacityAnimator { id: screenFade; target: screens; from: 0.3; to: 1; duration: 160 }
            // Under a sheet the screen keeps drawing (meters, playhead) but takes no input: Qt
            // still gives presses to pointer handlers below an item that accepted them (passive
            // grabs), so a tap on the sheet or its scrim would tap the screen too
            enabled: !root.sheetShown

            currentIndex: root.presented ? indexOf(zyn.baseList, zyn.baseScreen) : indexOf(zyn.currentList, zyn.currentScreen)
            function indexOf(list, screen) {
                return list ? 2
                       : (screen === "mixer" || screen === "launcher") ? 0
                       : screen === "chain_manager" ? 3
                       : screen === "pattern_editor" ? 4
                       : screen === "control_xy" ? 5
                       : screen === "arranger" ? 6
                       : screen === "note_view" ? 7
                       : screen === "modulation" ? 8 : 1
            }

            // Each screen created when first shown, or after the first frame (Deferred), then kept
            Deferred {
                needed: screens.currentIndex === 0
                sourceComponent: Component { MixerScreen { shown: screens.currentIndex === 0 } }
            }
            Deferred {
                id: chainControlView
                needed: screens.currentIndex === 1
                sourceComponent: Component { ChainControlScreen {} }
            }
            // One view per selector screen, kept: switching only changes which one is visible. The
            // current screen's view moves into the sheet when the layout shows it as one
            Item {
                id: selectorPage
                Repeater {
                    model: zyn.listScreenObjects
                    Deferred {
                        id: selector
                        required property var modelData
                        readonly property bool inSheet: root.sheetShown && modelData === zyn.currentList
                        // in chain control's control pane (daw: its menus)
                        readonly property Item paneBody: chainControlView.item ? chainControlView.item.controlPaneBody : null
                        readonly property bool inPane: root.paneShown && modelData === zyn.paneList && paneBody !== null
                        parent: inSheet ? sheet.body : inPane ? paneBody : selectorPage
                        anchors.fill: parent
                        visible: (root.presented ? modelData === zyn.baseList : modelData === zyn.currentList) || inSheet || inPane
                        needed: (root.presented ? modelData === zyn.baseList : modelData === zyn.currentList) || inSheet || inPane
                        sourceComponent: Component {
                            SelectorScreen {
                                screen: selector.modelData
                                // the info pane only where there is room for it
                                compact: selector.inSheet || (selector.inPane && width < Theme.fingerPx * 14)
                            }
                        }
                    }
                }
            }
            Deferred {
                needed: screens.currentIndex === 3
                sourceComponent: Component { ChainManagerScreen {} }
            }
            Deferred {
                needed: screens.currentIndex === 4
                sourceComponent: Component { PatternEditorScreen {} }
            }
            Deferred {
                needed: screens.currentIndex === 5
                sourceComponent: Component { ControlXYScreen {} }
            }
            Deferred {
                needed: screens.currentIndex === 6
                sourceComponent: Component { ArrangerScreen { shown: screens.currentIndex === 6 } }
            }
            Deferred {
                needed: screens.currentIndex === 7
                sourceComponent: Component { NoteViewScreen { shown: screens.currentIndex === 7 } }
            }
            Deferred {
                needed: screens.currentIndex === 8
                sourceComponent: Component { ModulationMatrixScreen { shown: screens.currentIndex === 8 } }
            }
        }

        // The active chain's ease-mpe surface (zyn.ease, zynqt/ease_view.py; the top bar's toggle):
        // an overlay over the screen, under the bars (the screen's top bar, the transport and
        // recording stay); on the sequencer screens its lower half, the pattern above. Daw layout,
        // with ease-mpe installed. With a remote surface (REMOTE_SURFACE) the whole window, over the bars
        Loader {
            id: easeOverlay
            objectName: "easeOverlay"
            readonly property bool full: zyn.ease.fullscreen
            readonly property real areaTop: full ? 0 : screens.y + (zyn.ease.lowerHalf ? Math.round(screens.height / 2) : 0)
            x: full ? 0 : screens.x
            y: areaTop
            z: full ? 100 : 0
            width: full ? ui.width : screens.width
            height: full ? ui.height - areaTop : screens.y + screens.height - areaTop
            // (kept loaded once the bridge exists, only hidden: creating ease-mpe's EaseView costs
            // 200-300 ms on the Duet; hidden, EaseChainView's EaseView is inactive: no play, no input)
            active: root.layoutMode === "daw" && zyn.ease.available && zyn.ease.bridge !== null
            visible: active && zyn.ease.shown
            enabled: !root.sheetShown
            source: "EaseChainView.qml"
        }

        // A DrivenByMoss touch controller (zyn.touch, zynqt/touch_controllers.py): over the whole window,
        // the bars included (the ease overlay hides meanwhile: one engine on the touchscreen)
        Loader {
            id: touchController
            objectName: "touchController"
            anchors.fill: parent
            z: 110
            active: zyn.touch.available && zyn.touch.shown
            visible: active
            source: "TouchControllerView.qml"
        }

        // The current screen as a side sheet over the screen that opened it (layouts with sheets:
        // the options list). Its scrim, close button and swipe are BACK
        Sheet {
            id: sheet
            anchors.fill: screens
            open: root.sheetShown
            title: open && zyn.currentList ? zyn.currentList.title : ""
            onDismissed: zyn.dismissSheet()
        }

        // Info message, as zynthian_gui.show_info
        Panel {
            anchors.horizontalCenter: screens.horizontalCenter
            anchors.bottom: screens.bottom
            anchors.bottomMargin: Math.round(16 * Theme.dialogScale)
            width: Math.min(screens.width - 40, infoText.implicitWidth + Math.round(40 * Theme.dialogScale))
            height: infoText.implicitHeight + Math.round(20 * Theme.dialogScale)
            radius: 6
            visible: zyn.info !== ""
            color: Theme.overlay
            borderColor: Theme.keyText
            borderWidth: Math.max(1, Theme.frameWidth)
            cut: Theme.cutLarge
            Label {
                id: infoText
                anchors.centerIn: parent
                width: Math.min(implicitWidth, screens.width - 80)
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                text: zyn.info
                color: Theme.text
                body: true
                size: Math.round(20 * Theme.dialogScale)
            }
        }

        // Confirmation (zynthian_gui_confirm): SEL/YES confirms, BACK/NO cancels
        Rectangle {
            anchors.fill: screens
            visible: zyn.confirmText !== ""
            color: Theme.dim
            MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = true }   // modal: keeps touches from the screen below

            Column {
                anchors.centerIn: parent
                spacing: Math.round(30 * Theme.dialogScale)
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: screens.width - 80
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: zyn.confirmText
                    color: Theme.text
                    body: true
                    size: Math.round(28 * Theme.dialogScale)
                    title: true
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: Math.round(40 * Theme.dialogScale)
                    DialogButton { text: "NO"; color: Theme.dialogNo; onTapped: zyn.confirmNo() }
                    DialogButton { text: "YES"; color: Theme.dialogYes; onTapped: zyn.confirmYes() }
                }
            }
        }

        Deferred {
            anchors.fill: screens
            needed: zyn.keyboardShown
            sourceComponent: Component { Keyboard {} }
        }

        // Help (zynthian_gui_help): the screen's zynthian-help page; links followed, arrows scroll,
        // BACK or the close button closes it
        Rectangle {
            id: help
            anchors.fill: screens
            visible: zyn.helpShown
            color: Theme.background
            MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = false }

            Flickable {
                id: helpFlick
                anchors.fill: parent
                anchors.margins: Math.round(16 * Theme.dialogScale)
                anchors.rightMargin: Math.round(80 * Theme.dialogScale)
                contentHeight: helpText.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                Label {
                    id: helpText
                    // The help pages' style sheet is for a browser; Qt's rich text gets the basics,
                    // in the theme's colours
                    readonly property string css: "<style>a { color: " + Theme.link + "; } h1 { font-size: x-large; }"
                                                  + " h2, h3 { color: " + Theme.helpHeading + "; }"
                                                  + " .note-block { color: " + Theme.helpNote + "; }</style>"
                    width: helpFlick.width
                    textFormat: Text.RichText
                    wrapMode: Text.WordWrap
                    baseUrl: zyn.helpBaseUrl
                    text: css + zyn.helpHtml
                    color: Theme.valueText
                    linkColor: Theme.link
                    body: true
                    size: Math.round(20 * Theme.dialogScale)
                    onLinkActivated: (link) => zyn.helpLink(link)
                    onTextChanged: helpFlick.contentY = 0
                }
            }
            Connections {
                target: zyn
                function onHelpScroll(steps) {
                    helpFlick.contentY = Math.max(0, Math.min(helpFlick.contentHeight - helpFlick.height,
                                                              helpFlick.contentY + steps * helpFlick.height * 0.8))
                }
            }
            DialogButton {
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: Math.round(8 * Theme.dialogScale)
                width: Math.round(64 * Theme.dialogScale)
                height: Math.round(64 * Theme.dialogScale)
                text: "✕"
                color: Theme.keyBackground
                textColor: Theme.text
                onTapped: zyn.helpClose()
            }
        }

        // Value editor (zynthian param editor): steps, OK applies; arrows step, SEL OK, BACK cancels
        Rectangle {
            anchors.fill: screens
            visible: zyn.valueEditorShown
            color: Theme.dim
            MouseArea { anchors.fill: parent; onWheel: (wheel) => zyn.valueEditorStep(wheel.angleDelta.y > 0 ? 1 : -1) }

            Column {
                anchors.centerIn: parent
                spacing: Math.round(24 * Theme.dialogScale)
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: zyn.valueEditorTitle
                    color: Theme.textOff
                    size: Math.round(24 * Theme.dialogScale)
                    title: true
                }
                Label {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: zyn.valueEditorText
                    color: Theme.text
                    body: true
                    size: Math.round(56 * Theme.dialogScale)
                    title: true
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: Math.round(16 * Theme.dialogScale)
                    DialogButton { text: "−10"; width: Math.round(110 * Theme.dialogScale); color: Theme.keyBackground; textColor: Theme.text; onTapped: zyn.valueEditorStep(-10) }
                    DialogButton { text: "−1"; width: Math.round(110 * Theme.dialogScale); color: Theme.keyBackground; textColor: Theme.text; onTapped: zyn.valueEditorStep(-1) }
                    DialogButton { text: "+1"; width: Math.round(110 * Theme.dialogScale); color: Theme.keyBackground; textColor: Theme.text; onTapped: zyn.valueEditorStep(1) }
                    DialogButton { text: "+10"; width: Math.round(110 * Theme.dialogScale); color: Theme.keyBackground; textColor: Theme.text; onTapped: zyn.valueEditorStep(10) }
                }
                Row {
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: Math.round(40 * Theme.dialogScale)
                    DialogButton { text: "Cancel"; color: Theme.dialogNo; onTapped: zyn.valueEditorCancel() }
                    DialogButton { text: "OK"; color: Theme.dialogYes; onTapped: zyn.valueEditorAccept() }
                }
            }
        }

        // Busy: loading snapshots, starting engines
        Rectangle {
            anchors.fill: screens
            visible: zyn.busy
            color: Theme.dimBusy
            Column {
                anchors.centerIn: parent
                width: parent.width - 80
                spacing: Math.round(16 * Theme.dialogScale)
                Label {
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    text: zyn.busyMessage || "Busy..."
                    color: Theme.text
                    body: true
                    size: Math.round(28 * Theme.dialogScale)
                    title: true
                }
                // Tasks with counted steps (snapshot loading): a progress bar and the current step
                Rectangle {
                    visible: zyn.busyProgress >= 0
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, Math.round(600 * Theme.dialogScale))
                    height: Math.round(14 * Theme.dialogScale)
                    radius: 7
                    color: Theme.panel
                    Rectangle {
                        width: parent.width * Math.max(0, zyn.busyProgress)
                        height: parent.height
                        radius: 7
                        color: Theme.keyText
                        Behavior on width { NumberAnimation { duration: 150 } }
                    }
                }
                Label {
                    visible: zyn.busyProgress >= 0
                    width: parent.width
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: zyn.busyDetails
                    color: Theme.textOff
                    body: true
                    size: Math.round(16 * Theme.dialogScale)
                }
            }
            MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = true }   // swallow taps while busy
        }

        // Above the screens and their dialogs: the keypad layout's docked keypad
        Item {
            id: topLayer
            anchors.fill: parent
            z: 20
        }

        // Power save (POWER_SAVE, or the configured time without input): the whole window black;
        // the next touch or key wakes it (ZynUI.user_activity drops that touch)
        Rectangle {
            anchors.fill: parent
            z: 100
            visible: !!zyn.status.powerSave
            color: "black"
            MouseArea { anchors.fill: parent; onWheel: (wheel) => wheel.accepted = true }
        }

        // Remote mode (zyn.remote, zynqt/remote.py): this kit controls another zynthian; what that one
        // shows covers the local screens (under the power save black). Also a local chain's special
        // mode (CHAIN_MODE): its screen and arc pages
        Loader {
            anchors.fill: parent
            z: 99
            active: zyn.remote.on || zyn.remote.chainMode
            visible: active
            source: "RemoteSurface.qml"
        }
    }

    // The touch column's key of the screen shown
    readonly property string touchKey: zyn.currentList ? (zyn.currentList.screenName === "main_menu" ? "main_menu" : "")
                                       : zyn.currentScreen === "mixer" ? "screen_mixer"
                                       : zyn.currentScreen === "launcher" ? "screen_zynpad"
                                       : zyn.currentScreen === "pattern_editor" ? "screen_pattern_editor"
                                       : screens.currentIndex === 1 ? "chain_control" : ""

    component PlaceholderScreen: Rectangle {
        property alias text: label.text
        color: Theme.panel
        Label {
            id: label
            anchors.centerIn: parent
            color: Theme.textOff
            size: 24
            title: true
        }
    }

    component DialogButton: Panel {
        id: button
        property alias text: label.text
        property color textColor: Theme.dialogText   // on dialogNo / dialogYes
        signal tapped
        width: Math.round(160 * Theme.dialogScale)
        height: Math.round(70 * Theme.dialogScale)
        radius: 4
        button: true
        borderColor: Theme.dialogFrame
        cut: Theme.cutLarge
        Label {
            id: label
            anchors.centerIn: parent
            color: button.textColor
            size: Math.round(26 * Theme.dialogScale)
            title: true
        }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: button.tapped() }
    }
}
