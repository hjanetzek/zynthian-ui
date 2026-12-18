// The theme playground's window (zynqt/playground/playground.py): a sidebar with the parameters,
// the stage with a screen of the real theme QML at the chosen window size and scale (shrunk to
// fit the window if it is larger). Screens: the mixer / launcher, chain control (with
// FakeChainControl.qml); add more to the stage's Loader below (and the models they need to fakes.py
// or a Fake*.qml).
import QtQuick
import QtQuick.Controls as QC
import QtQuick.Layouts
import "../qml"
import "../qml/+v4" as V4

QC.ApplicationWindow {
    id: win
    width: pg.shotMode ? 360 + logicalW : 1500
    height: pg.shotMode ? 40 + logicalH : 900
    visible: true
    title: "zynthian theme playground: " + pg.params.theme

    readonly property var p: pg.params
    readonly property real logicalW: p.width / p.dpr
    readonly property real logicalH: p.height / p.dpr
    // for the smoke test
    readonly property int snapMsNow: SnapParams.snapMs
    function setSnapParam(name, value) {
        SnapParams[name] = value
        pg.setSnap(name, value)
    }

    // The feel parameters (SnapParams.qml) in the sidebar: name, kind, range, step
    readonly property var snapSpec: [
        { name: "startDistanceMm", kind: "real", from: 0, to: 10, step: 0.25 },
        { name: "pixelsPerMm", kind: "real", from: 2, to: 15, step: 0.25 },
        { name: "axisLock", kind: "bool" },
        { name: "lockAngle", kind: "real", from: 0, to: 45, step: 1 },
        { name: "snapMs", kind: "int", from: 0, to: 600, step: 10 },
        { name: "snapCurve", kind: "enum", values: ["matched", "outcubic", "outquad", "outexpo", "linear"] },
        { name: "snapFraction", kind: "real", from: 0.05, to: 0.95, step: 0.05 },
        { name: "flickSpeed", kind: "real", from: 0.05, to: 2, step: 0.05 },
        { name: "flickDecel", kind: "real", from: 0.0005, to: 0.02, step: 0.0005 },
        { name: "maxFlickItems", kind: "int", from: 0, to: 20, step: 1 },
        { name: "flickMaxMs", kind: "int", from: 100, to: 1500, step: 25 },
        { name: "velocityWindowMs", kind: "int", from: 16, to: 300, step: 4 },
        { name: "holdMs", kind: "int", from: 16, to: 300, step: 4 },
        { name: "overshoot", kind: "real", from: 0, to: 1, step: 0.05 },
        { name: "overshootResistance", kind: "real", from: 0.05, to: 1, step: 0.05 },
        { name: "animate", kind: "bool" }
    ]
    function snapValues() {
        const o = {}
        for (const s of snapSpec)
            o[s.name] = SnapParams[s.name]
        return o
    }
    Binding { target: Theme; property: "screenWidth"; value: stage.width }
    Binding { target: Theme; property: "screenHeight"; value: stage.height }
    Binding { target: Theme; property: "uiScale"; value: win.p.uiScale }
    Binding { target: Theme; property: "layoutMode"; value: win.p.layout }
    Binding { target: Theme; property: "animationsEnabled"; value: win.p.animations }
    // the screen's pixels per mm in logical pixels (Main.qml: Screen.pixelDensity)
    Binding { target: SnapParams; property: "pixelsPerMm"; value: win.p.ppmm / win.p.dpr }
    Binding { target: Theme; property: "pixelsPerMm"; value: win.p.ppmm / win.p.dpr }
    // Admin > Touch Size
    Binding { target: Theme; property: "touchScale"; value: win.p.touchSize }
    // Admin > Multitouch (off: a mouse, a single-touch screen)
    Binding { target: Theme; property: "multitouch"; value: win.p.multitouch }

    // Chain control's model
    FakeChainControl {
        id: fakeCc
        objectName: "fakeCc"
        chainCount: win.p.chains
        midiOnly: Math.min(win.p.midiOnly, win.p.chains)
        items: win.p.ccItems
        controlLayout: win.p.controlLayout
        selectMode: win.p.selectMode
        activeChain: Math.min(win.p.ccChain, win.p.chains)
        longNames: win.p.longNames
        widget: win.p.ccWidget
        qtWidget: win.p.ccQtWidget
        chainPaneShown: win.p.ccPane
        onChainPaneToggled: (shown) => pg.set("ccPane", shown)
        onChainSelected: (i) => pg.set("ccChain", i)
    }
    // The daw bar's actions as the top bar reads them (zynqt.bar_actions: only the view button,
    // only in the daw layout, as BarActions)
    QtObject {
        id: fakeBarActions
        readonly property var items: []
        readonly property string hint: ""
        readonly property bool on: win.p.layout === "daw" && win.p.screen === "chain_control"
        readonly property var viewButtons: on ? fakeCc.viewButtons : []
        readonly property var viewButton: viewButtons.length ? viewButtons[0] : ({})
        function triggerView(id) { fakeCc.triggerViewId(id || "pane") }
    }
    Component.onCompleted: {
        for (const k in pg.snap)
            SnapParams[k] = pg.snap[k]
        zyn.chainControl = fakeCc
        zyn.barActions = fakeBarActions
    }

    // -- the sidebar --------------------------------------------------------------------------------
    QC.ScrollView {
        id: sidebar
        width: 340
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        contentWidth: availableWidth
        ColumnLayout {
            width: sidebar.availableWidth - 12
            x: 6
            spacing: 4

            Heading { text: "View" }
            Field {
                label: "Theme"
                QC.ComboBox {
                    objectName: "themeBox"
                    Layout.fillWidth: true
                    model: pg.themeNames
                    currentIndex: pg.themes.indexOf(win.p.theme)
                    onActivated: (i) => pg.set("theme", pg.themes[i])
                }
            }
            Field {
                label: "Layout"
                QC.ComboBox {
                    Layout.fillWidth: true
                    model: ["keypad", "daw"]
                    currentIndex: model.indexOf(win.p.layout)
                    onActivated: (i) => pg.set("layout", model[i])
                }
            }
            Field {
                label: "Screen"
                QC.ComboBox {
                    Layout.fillWidth: true
                    model: pg.screens
                    currentIndex: pg.screens.indexOf(win.p.screen)
                    onActivated: (i) => pg.set("screen", pg.screens[i])
                }
            }
            Field {
                label: "Window"
                QC.ComboBox {
                    Layout.fillWidth: true
                    model: pg.presets
                    currentIndex: win.p.preset
                    onActivated: (i) => pg.set("preset", i)
                }
            }
            IntField { label: "Width"; name: "width"; from: 200; to: 4000; stepSize: 10 }
            IntField { label: "Height"; name: "height"; from: 200; to: 3000; stepSize: 10 }
            RealField { label: "Pixel ratio"; name: "dpr"; from: 1; to: 4; stepSize: 0.25; target: pg.params }
            RealField { label: "UI scale"; name: "uiScale"; from: 0.5; to: 3; stepSize: 0.05; target: pg.params }
            Field {
                label: "Animations"
                QC.Switch { checked: win.p.animations; onToggled: pg.set("animations", checked) }
            }

            Heading { text: "Content" }
            IntField { label: "Chains"; name: "chains"; from: 0; to: 64 }
            IntField { label: "MIDI only"; name: "midiOnly"; from: 0; to: 64 }
            IntField { label: "Visible chains (0 auto)"; name: "visibleChains"; from: 0; to: 32 }
            IntField { label: "Phrases"; name: "phrases"; from: 1; to: 64 }
            IntField { label: "Visible pads (0: 6)"; name: "visiblePads"; from: 0; to: 32 }
            IntField { label: "Clip name length (0 short)"; name: "titleLength"; from: 0; to: 40 }
            IntField { label: "Selected chain (-1 none)"; name: "activeChain"; from: -1; to: 63 }
            IntField { label: "Selected phrase"; name: "phrase"; from: 0; to: 63 }

            Heading { text: "Chain control" }
            Field {
                label: "Control layout"
                QC.ComboBox {
                    Layout.fillWidth: true
                    model: pg.controlLayouts
                    currentIndex: pg.controlLayouts.indexOf(win.p.controlLayout)
                    onActivated: (i) => pg.set("controlLayout", pg.controlLayouts[i])
                }
            }
            IntField { label: "Current chain"; name: "ccChain"; from: 0; to: 64 }
            IntField { label: "Processors"; name: "ccItems"; from: 1; to: 12 }
            Field {
                label: "Select mode"
                QC.Switch { checked: win.p.selectMode; onToggled: pg.set("selectMode", checked) }
            }
            Field {
                label: "Long names"
                QC.Switch { checked: win.p.longNames; onToggled: pg.set("longNames", checked) }
            }
            Field {
                label: "Synth widget"
                QC.Switch { checked: win.p.ccWidget; onToggled: pg.set("ccWidget", checked) }
            }
            Field {
                label: "Qt widget (filter)"
                QC.Switch { checked: win.p.ccQtWidget; onToggled: pg.set("ccQtWidget", checked) }
            }
            Field {
                label: "Chain pane (daw)"
                QC.Switch { checked: win.p.ccPane; onToggled: pg.set("ccPane", checked) }
            }
            RealField { label: "Screen px/mm"; name: "ppmm"; from: 2; to: 20; stepSize: 0.1; target: pg.params }
            RealField { label: "Touch size"; name: "touchSize"; from: 0.7; to: 2; stepSize: 0.05; target: pg.params }
            Field {
                label: "Multitouch"
                QC.Switch { checked: win.p.multitouch; onToggled: pg.set("multitouch", checked) }
            }
            QC.Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: 11
                text: "opened: " + (fakeCc.openedScreen || "-") + "\nlogical " + (win.p.ppmm / win.p.dpr).toFixed(2)
                      + " px/mm; finger " + Theme.fingerPx + " px (" + Theme.fingerMm + " mm), min " + Theme.fingerMinPx + " px"
            }

            Heading { text: "Scroll feel (SnapParams)" }
            Repeater {
                model: win.snapSpec
                Field {
                    id: sf
                    required property var modelData
                    label: modelData.name
                    property var value: SnapParams[modelData.name]
                    QC.Switch {
                        visible: sf.modelData.kind === "bool"
                        checked: !!sf.value
                        onToggled: win.setSnapParam(sf.modelData.name, checked)
                    }
                    QC.ComboBox {
                        visible: sf.modelData.kind === "enum"
                        Layout.fillWidth: true
                        model: sf.modelData.values || []
                        currentIndex: model.indexOf(sf.value)
                        onActivated: (i) => win.setSnapParam(sf.modelData.name, model[i])
                    }
                    QC.Slider {
                        visible: sf.modelData.kind === "real" || sf.modelData.kind === "int"
                        Layout.fillWidth: true
                        from: sf.modelData.from || 0
                        to: sf.modelData.to || 1
                        stepSize: sf.modelData.step || 0
                        value: typeof sf.value === "number" ? sf.value : 0
                        onMoved: win.setSnapParam(sf.modelData.name, sf.modelData.kind === "int" ? Math.round(value) : Number(value.toFixed(4)))
                    }
                    QC.Label {
                        visible: sf.modelData.kind === "real" || sf.modelData.kind === "int"
                        text: typeof sf.value === "number" ? String(Number(sf.value.toFixed(4))) : ""
                        Layout.preferredWidth: 52
                    }
                }
            }
            Heading { text: "Arranger / notes"; visible: win.p.screen === "arranger" || win.p.screen === "notes" }
            IntField { label: "Bars"; name: "arBars"; from: 10; to: 400; visible: win.p.screen === "arranger" || win.p.screen === "notes" }
            IntField { label: "Tracks"; name: "arTracks"; from: 1; to: 12; visible: win.p.screen === "arranger" || win.p.screen === "notes" }
            RowLayout {
                visible: win.p.screen === "notes" && zyn.noteViewModel !== null
                QC.Button { text: "Look-ahead -"; onClicked: zyn.noteViewModel.zoomBy(1.4) }
                QC.Button { text: "Look-ahead +"; onClicked: zyn.noteViewModel.zoomBy(1 / 1.4) }
            }
            QC.Label {
                visible: win.p.screen === "notes" || win.p.screen === "arranger"
                objectName: "frameStats"
                text: "frames: avg " + win.frameAvgMs.toFixed(1) + " ms, max " + win.frameMaxMs.toFixed(1) + " ms"
                      + (zyn.noteViewModel ? ", notes in view " + zyn.noteViewModel.notes.count + ", look-ahead "
                         + zyn.noteViewModel.lookAhead.toFixed(1) + " s" : "")
            }
            RowLayout {
                visible: (win.p.screen === "arranger" || win.p.screen === "notes") && zyn.arrangerModel !== null
                QC.Button { text: zyn.arrangerModel && zyn.arrangerModel.playing ? "Stop" : "Play"
                            onClicked: zyn.arrangerModel.togglePlay() }
                QC.Button { text: "Rewind"; onClicked: zyn.arrangerModel.stop() }
                QC.Button { text: "Zoom -"; onClicked: zyn.arrangerModel.zoomBy(1 / 1.5) }
                QC.Button { text: "Zoom +"; onClicked: zyn.arrangerModel.zoomBy(1.5) }
            }
            QC.Button {
                text: "Copy params"
                Layout.fillWidth: true
                onClicked: copied.text = "Copied (and printed):\n" + pg.copyParams(JSON.stringify(win.snapValues()))
            }
            QC.Label { id: copied; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 10 }
        }
    }

    // -- the stage ----------------------------------------------------------------------------------
    Rectangle {
        id: stageArea
        anchors.left: sidebar.right
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        color: "#202020"
        clip: true
        // a window larger than this area: shrunk to fit (the label says so)
        readonly property real fit: Math.min(1, (width - 16) / win.logicalW, (height - 40) / win.logicalH)
        QC.Label {
            x: 8; y: 6
            color: "#cccccc"
            text: win.p.width + "x" + win.p.height + " @" + win.p.dpr + " = " + Math.round(win.logicalW) + "x"
                  + Math.round(win.logicalH) + " logical, UI scale " + win.p.uiScale + " (items "
                  + Math.round(stage.width) + "x" + Math.round(stage.height) + ")"
                  + (stageArea.fit < 1 ? ", shown at " + Math.round(stageArea.fit * 100) + " %" : "")
        }
        Item {
            id: stage
            objectName: "stage"
            x: 8; y: 32
            width: win.logicalW / win.p.uiScale
            height: win.logicalH / win.p.uiScale
            scale: win.p.uiScale * stageArea.fit
            transformOrigin: Item.TopLeft
            clip: true
            Rectangle { anchors.fill: parent; color: Theme.background }
            // The top bar (the theme's TopBar.qml on the fake zyn: status, chain control, the view
            // button of fakeBarActions)
            TopBar {
                id: topBar
                objectName: "topBar"
                visible: win.p.screen === "chain_control"
                width: parent.width
                height: !visible ? 0 : Theme.elbow ? Theme.topBarHeight + Theme.elbowBar - 4 : Theme.topBarHeight
                title: fakeCc.chain.name
            }
            Loader {
                id: screen
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: topBar.bottom
                anchors.bottom: bar.visible ? bar.top : parent.bottom
                sourceComponent: win.p.screen === "chain_control" ? chainControl
                                 : win.p.screen === "arranger" ? arrangerScreen
                                 : win.p.screen === "notes" ? notesScreen
                                 : win.p.theme === "v4" ? v4Mixer : mixerScreen
            }
            // The daw layout's bar (a stand-in: its height, LayoutDaw.qml needs the whole UI)
            Rectangle {
                id: bar
                visible: win.p.layout === "daw"
                anchors.bottom: parent.bottom
                width: parent.width
                height: Theme.barHeight
                color: "#1b2330"
                Text {
                    anchors.centerIn: parent
                    text: "daw bar (stand-in)"
                    color: "#6a7c99"
                    font.pixelSize: Math.round(parent.height * 0.35)
                }
            }
        }
    }

    // The screens (the theme's file of each name: MixerScreen is tk's, slate's or classic's)
    Component { id: mixerScreen; MixerScreen {} }
    Component { id: arrangerScreen; ArrangerScreen { objectName: "arrangerScreen" } }
    Component { id: notesScreen; NoteViewScreen { objectName: "notesScreen" } }

    // Frame times (the note view's performance): over the last 2 s, while the window draws
    property real frameAvgMs: 0
    property real frameMaxMs: 0
    property int frames: 0
    property var _frameTimes: []
    property real _lastFrame: 0
    Connections {
        target: win
        function onFrameSwapped() {
            const t = Date.now()
            if (win._lastFrame > 0) {
                const ft = win._frameTimes
                ft.push([t, t - win._lastFrame])
                while (ft.length && t - ft[0][0] > 2000)
                    ft.shift()
                let sum = 0, max = 0
                for (const f of ft) { sum += f[1]; max = Math.max(max, f[1]) }
                win.frameAvgMs = ft.length ? sum / ft.length : 0
                win.frameMaxMs = max
            }
            win._lastFrame = t
            win.frames++
        }
    }
    Component { id: v4Mixer; V4.V4Mixer {} }
    // Chain control: the daw layout's control pane bound to the fakes when the screen has one
    // (v4's own screen has not: the properties set at load, not declared here)
    Component { id: chainControl; ChainControlScreen { cc: fakeCc } }
    Connections {
        target: screen
        function onLoaded() {
            const it = screen.item
            if (!it || it.controlPaneBody === undefined)
                return
            it.controlPaneShown = Qt.binding(() => it.touchPane && fakeCc.paneOpen)
            it.controlPaneTitle = Qt.binding(() => fakeMenu.title)
            it.controlPaneScreen = Qt.binding(() => fakeCc.paneOpen ? fakeCc.openedScreen : "")
            it.closeControlPane = function () { fakeCc.closePane() }
            menuView.parent = it.controlPaneBody
        }
    }
    SelectorScreen {
        id: menuView
        anchors.fill: parent
        visible: parent !== null && fakeCc.paneOpen && win.p.layout === "daw" && win.p.screen === "chain_control"
        screen: fakeMenu
        compact: width < Theme.fingerPx * 14
    }
    FakeSelectorScreen {
        id: fakeMenu
        name: fakeCc.paneOpen ? fakeCc.openedScreen : "chain_options"
        chainName: fakeCc.chain.name
    }

    component Heading: QC.Label {
        Layout.topMargin: 10
        font.bold: true
        font.pixelSize: 15
    }
    component Field: RowLayout {
        property alias label: lbl.text
        Layout.fillWidth: true
        QC.Label { id: lbl; Layout.preferredWidth: 150; elide: Text.ElideRight }
    }
    component IntField: Field {
        id: f
        property string name
        property alias from: sb.from
        property alias to: sb.to
        property alias stepSize: sb.stepSize
        QC.SpinBox {
            id: sb
            Layout.fillWidth: true
            editable: true
            textFromValue: (v) => String(v)
            valueFromText: (t) => parseInt(t)
            value: win.p[f.name]
            onValueModified: pg.set(f.name, value)
        }
    }
    component RealField: Field {
        id: rf
        property string name
        property var target
        property alias from: sl.from
        property alias to: sl.to
        property alias stepSize: sl.stepSize
        QC.Slider {
            id: sl
            Layout.fillWidth: true
            value: win.p[rf.name]
            onMoved: pg.set(rf.name, Number(value.toFixed(3)))
        }
        QC.Label { text: String(win.p[rf.name]); Layout.preferredWidth: 40 }
    }
}
