import QtQuick

// tk: the Tk mixer (zynthian_gui_mixer): fixed-width strips (W / (visible + 0.2)), from the top a
// toggle button, a mute button (speaker icon), a flags row, the balance bar, the fader (a fill
// from the bottom, no handle) with two peak meters and a vertical two-line label, and the legend
// (chain kind and MIDI channel; red when selected, dark red main, dark blue mixbus). The main
// strip on the right, the others scroll. Launcher mode (zynthian_gui_mixer.set_launcher_mode):
// the same strips, the fader replaced by the level as a horizontal bar and a column of pads (the
// main strip: the phrases).
Item {
    id: root

    property bool shown: true
    readonly property bool launcherMode: zyn.baseScreen === "launcher"   // (under a sheet too)

    readonly property var launcher: zyn.launcherModel
    // The view (Tk: the left chain and the top phrase): the first strip and the first pad row
    // shown, whole ones, clamped to [0, count - shown] so the last chain and phrase can be
    // reached and the view never goes past the start or the end. The ListView is placed from
    // its originX (strips.applyOffset): contentX alone drifted by a part of a strip when the
    // strips changed width or rows came and went (snapshot loads, screen scaling).
    // A drag moves them freely and they settle on whole ones when it ends (SnapAxis: a flick
    // glides on first, animated unless Admin > Animations is off).
    SnapAxis {
        id: hAxis
        step: root.stripWidth
        maxOffset: Math.max(0, strips.count - root.pageChains)
    }
    SnapAxis {
        id: vAxis
        step: root.padHeight
        maxOffset: root.launcher ? Math.max(0, root.launcher.phrases - root.shownPads) : 0
    }
    property alias chainOffset: hAxis.offset
    property alias phraseOffset: vAxis.offset
    readonly property real stripsScroll: hAxis.position
    readonly property real launcherScroll: vAxis.position

    // Geometry as zynthian_gui_mixer.update_layout
    // Screen scaling (docs/qt-theming.md): parts of the height and the strip count go by the
    // size before scaling (refWidth / refHeight), then fewer, larger strips (Theme.fitCount)
    readonly property real refWidth: width * Theme.uiScale
    readonly property real refHeight: height * Theme.uiScale
    readonly property int visibleChains: Theme.fitCount(zyn.visibleChains > 0 ? zyn.visibleChains
        : (refWidth <= 400 ? 6 : refWidth <= 600 ? 8 : refWidth <= 800 ? 10 : refWidth <= 1024 ? 12 : refWidth <= 1280 ? 14 : 16))
    // Tk's visible chains count the main strip (pinned, 1.2 strips wide): the others shown at once
    readonly property int pageChains: Math.max(1, visibleChains - 1)
    readonly property int stripWidth: Math.floor(width / (visibleChains + 0.2))
    readonly property int mainWidth: stripWidth + Math.floor(0.2 * stripWidth)
    readonly property int buttonHeight: Math.floor(refHeight * 0.07)
    readonly property int legendHeight: Math.floor(refHeight * 0.08)
    readonly property int balanceHeight: Math.floor(refHeight * 0.03)
    readonly property int flagsHeight: Math.floor(refHeight * 0.015)
    readonly property int balanceY: 2 * buttonHeight + flagsHeight
    readonly property int faderY: balanceY + balanceHeight
    readonly property int legendY: height - legendHeight
    readonly property int faderHeight: legendY - faderY
    readonly property int launcherY: faderY + balanceHeight
    // Admin's Visible Launchers pads as high as before screen scaling (the rows above and the
    // legend are in those units), as many of them as fit
    readonly property real refPadHeight: (refHeight - legendHeight - launcherY) / (launcher.visiblePads + 0.2)
    readonly property int shownPads: Math.max(1, Math.round((legendY - launcherY) / refPadHeight - 0.2))
    readonly property int padHeight: Math.floor((legendY - launcherY) / (shownPads + 0.2))
    readonly property real padAreaHeight: padHeight * launcher.phrases
    // An offset that shows item sel of n with page items shown: unchanged while sel is in view,
    // else the nearest one that shows it; clamped (as v4's V4Mixer.qml)
    function follow(offset, sel, n, page) {
        if (sel >= 0 && sel < n && (sel < offset || sel >= offset + page))
            offset = sel < offset ? sel : sel - page + 1
        return Math.max(0, Math.min(offset, n - page))
    }
    // The view to the selection (the active chain, the selected phrase)
    function syncView() {
        const row = typeof mixerStrips.activeRow === "number" ? mixerStrips.activeRow : -1
        // glided there (SnapAxis.moveTo: the snap's animation; not during a drag)
        hAxis.moveTo(follow(hAxis.target, row, strips.count, pageChains))
        if (launcher)
            vAxis.moveTo(follow(vAxis.target, launcher.phrase, launcher.phrases, shownPads))
        strips.applyOffset()
    }
    onPageChainsChanged: syncView()
    onStripWidthChanged: syncView()
    onShownPadsChanged: syncView()
    onStripsScrollChanged: strips.applyOffset()
    Connections {
        target: root.launcher
        function onPhraseChanged() { root.syncView() }
        function onPadsChanged() { root.syncView() }
    }
    Connections {
        target: mixerStrips
        function onActiveRowChanged() { root.syncView() }
        function onCountChanged() { root.syncView() }
    }
    Component.onCompleted: syncView()
    // Fonts in Tk points: min(legend / 2, W / 4); labels 0.9, icons 1.2 of it
    readonly property int fontPt: Math.min(Math.floor(0.5 * legendHeight), Math.floor(0.25 * width))

    readonly property color panelBg: Theme.tkColor("panel_bg", "#3a424d")
    readonly property color faderColor: Theme.tkColor("off", "#5a626d")
    readonly property color faderColorHl: "#6a727d"
    readonly property color legendHl: Theme.tkColor("on", "#ff0000")
    // The strips' meters run while the mixer is shown (MixerView does the same)
    Binding { target: mixerMeters; property: "active"; value: root.visible }
    readonly property var stripLevels: mixerMeters.levels
    readonly property var mainLevels: mainMeters.levels

    visible: true
    Rectangle {
        anchors.fill: parent
        color: root.panelBg
    }

    ListView {
        id: strips
        objectName: "strips"
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        // Left of the main strip (it covered the last one shown, which was then out of reach)
        width: Math.min(count, root.pageChains) * root.stripWidth
        orientation: ListView.Horizontal
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: false   // Tk: swipe on the legend scrolls (below)
        highlightMoveDuration: 0
        // No current item: the view only moves with root.stripsScroll
        currentIndex: -1
        highlightFollowsCurrentItem: false
        model: mixerStrips
        delegate: TkStrip {
            width: root.stripWidth
            height: strips.height
            stripModel: mixerStrips
            levels: root.stripLevels
            meters: mixerMeters
        }
        // The view at root.stripsScroll (chainOffset and a drag), from originX (which moves when rows are inserted or
        // removed or the strips change width)
        function applyOffset() {
            const x = originX + root.stripsScroll
            if (Math.abs(contentX - x) > 0.01)
                contentX = x
        }
        onOriginXChanged: applyOffset()
        onCountChanged: Qt.callLater(root.syncView)
        onWidthChanged: applyOffset()
        // The ListView moves contentX itself too (back into its bounds when its size or the
        // strips' width change, before the new origin is known): back to the offset after it
        onContentXChanged: Qt.callLater(applyOffset)
        onContentWidthChanged: Qt.callLater(applyOffset)
        // A sideways swipe (Tk: on the legend row) scrolls the strips (they settle on whole ones)
        DragHandler {
            target: null
            yAxis.enabled: false
            // starts after SnapParams.startDistance, the content from there on (no jump)
            dragThreshold: SnapParams.startDistance
            property real origin: NaN
            onActiveChanged: {
                origin = NaN
                active ? hAxis.begin() : hAxis.end()
            }
            onTranslationChanged: if (active) {
                const x = Theme.localDrag(parent, centroid).x
                if (isNaN(origin))
                    origin = Math.sign(x) * Math.min(Math.abs(x), dragThreshold)
                hAxis.move(x - origin)
            }
        }
    }

    // Black gap left of the main strip, down to the bottom (Tk: the window background between
    // the strips' canvas and the main strip's, also beside the legend row)
    Rectangle {
        anchors.right: mainView.left
        width: 4
        height: parent.height
        color: "#000000"
    }

    ListView {
        id: mainView
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: root.mainWidth
        interactive: false
        model: mainStrip
        delegate: TkStrip {
            width: root.mainWidth
            height: mainView.height
            stripModel: mainStrip
            levels: root.mainLevels
            meters: mainMeters
            isMain: true
        }
    }

    component TkStrip: Item {
        id: strip

        required property int index
        required property int chainId
        required property string description
        required property string descriptionShort
        required property string legend
        required property real level
        required property real balance
        required property bool mute
        required property bool toggle
        required property string toggleLabel
        required property bool isMixbus
        required property bool active
        required property bool hasMixer
        required property bool hasMute      // MIDI-only chains too (their MIDI input)
        required property bool hasToggle
        // A modulation chain's strip (docs/modulation.md): fader = amount, mute = hold, the meter
        // its activity; no balance, no 0 dB line
        required property bool isModulation
        required property int meterIndex
        required property bool activeMidi
        property var stripModel
        property var levels: []
        property var meters: null
        // Tk refresh_status: the clip progress (0..100) and the ZMOP's MIDI activity
        readonly property real clipProgress: meters && meters.progress ? (meters.progress[meterIndex] || 0) : 0
        readonly property bool midiActive: meters && meters.midiActivity ? !!meters.midiActivity[meterIndex] : false
        property bool isMain: false
        readonly property bool isActive: active
        readonly property int sepWidth: 1
        readonly property int wwidth: width - sepWidth
        readonly property int dpmWidth: Math.floor(width / 13)
        readonly property int faderWidth: width - 2 * dpmWidth - 4

        function lvl(i) { return levels[4 * meterIndex + i] || 0 }
        function nudge(symbol, steps) {
            if (symbol === "level")
                stripModel.setLevel(index, Math.max(0, Math.min(1, level + steps * 0.01)))
            else
                stripModel.setBalance(index, Math.max(-1, Math.min(1, balance + steps * 0.02)))
        }

        // Toggle button
        Rectangle {
            visible: strip.hasToggle
            width: strip.wwidth; height: root.buttonHeight
            color: strip.toggle ? "#d0d000" : root.panelBg
            Text {
                anchors.centerIn: parent
                text: strip.toggleLabel
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.tkPx(root.fontPt)
            }
            TapHandler { onTapped: strip.stripModel.toggleControl(strip.index) }
        }
        // Mute button
        Rectangle {
            visible: strip.hasMute
            y: root.buttonHeight
            width: strip.wwidth; height: root.buttonHeight
            color: strip.mute ? "#cc0000" : root.panelBg
            Text {
                anchors.centerIn: parent
                text: strip.mute ? "" : ""
                color: Theme.text
                font.family: "forkawesome"
                font.pixelSize: Theme.tkPx(Math.floor(1.2 * root.fontPt))
            }
            TapHandler { onTapped: strip.stripModel.toggleMute(strip.index) }
        }
        // Separator between strips (black), over the buttons and the balance (launcher mode:
        // also the level bar)
        Rectangle {
            x: strip.wwidth; width: strip.sepWidth
            height: root.launcherMode ? root.launcherY : root.faderY
            color: "#000000"
        }
        // Balance
        Rectangle {
            id: balanceBar
            visible: strip.hasMixer && !strip.isModulation
            x: 1; y: root.balanceY
            width: strip.width - 2; height: root.balanceHeight
            color: "#888888"
            readonly property real centre: strip.width / 2 - 1
            readonly property real bw: strip.width / 2
            Rectangle {
                x: strip.balance >= 0 ? balanceBar.centre - 1 : balanceBar.centre + strip.balance * balanceBar.bw - 1
                width: Math.abs(strip.balance) * balanceBar.bw + 2
                height: parent.height
                color: "#00ee00"
            }
            WheelHandler {
                onWheel: (ev) => strip.nudge("balance", ev.angleDelta.y > 0 ? 1 : -1)
            }
        }
        // Launcher mode: the level as a horizontal bar, the pads
        Rectangle {
            visible: root.launcherMode && strip.hasMixer
            y: root.faderY
            width: strip.wwidth * strip.level
            height: root.balanceHeight
            color: strip.active ? root.faderColorHl : root.faderColor
        }
        Item {
            visible: root.launcherMode
            y: root.launcherY
            width: strip.width
            height: root.legendY - root.launcherY
            clip: true
            Rectangle { anchors.fill: parent; color: root.panelBg }   // the canvas between the pads
            // The pads (created when the launcher is first shown, or after the first frame)
            Deferred {
                y: -root.launcherScroll
                needed: root.launcherMode
                sourceComponent: Component {
                    Column {
                        Repeater {
                            model: root.launcher.phrases
                            LauncherPad {
                                required property int index
                                launcher: root.launcher
                                shown: root.launcherMode
                                chainId: strip.chainId
                                phrase: index
                                isMain: strip.isMain
                                selected: strip.active && index === root.launcher.phrase
                                fontPt: root.fontPt
                                width: strip.width
                                height: root.padHeight
                            }
                        }
                    }
                }
            }
            // A drag on the pads scrolls them both ways (settling on whole strips and pads), the
            // wheel by one pad
            DragHandler {
                target: null
                // starts after SnapParams.startDistance, then keeps to the axis it started along
                // (SnapParams.lockAxes); the content from there on (no jump)
                dragThreshold: SnapParams.startDistance
                // the pads' drag, not the strips' sideways one around it (both start together)
                grabPermissions: PointerHandler.CanTakeOverFromAnything
                property var axes: null
                property point origin
                onActiveChanged: {
                    axes = null
                    if (active) { hAxis.begin(); vAxis.begin() }
                    else { hAxis.end(); vAxis.end() }
                }
                onTranslationChanged: if (active) {
                    const d = Theme.localDrag(parent, centroid)
                    if (!axes) {
                        axes = SnapParams.lockAxes(d.x, d.y)
                        // the threshold's part of the travel (the content starts from there)
                        const k = Math.min(1, dragThreshold / Math.max(1, Math.hypot(d.x, d.y)))
                        origin = Qt.point(d.x * k, d.y * k)
                    }
                    if (axes.x)
                        hAxis.move(d.x - origin.x)
                    if (axes.y)
                        vAxis.move(d.y - origin.y)
                }
            }
            WheelHandler {
                onWheel: (event) => vAxis.stepBy(event.angleDelta.y > 0 ? -1 : 1)
            }
        }
        // Launcher mode: the peak meters over the buttons' right side (set_launcher_mode: dpm_bg,
        // dpm_a, dpm_b from the top to balance_y, the scale gap between them), vertical
        // zynthian_gui_dpm: #222222 above the level, the tri-colour scale below, the -10 dB line
        Item {
            visible: root.launcherMode && strip.hasMixer
            readonly property int scaleWidth: Math.floor(strip.dpmWidth * 0.7)
            x: strip.width - 2 * strip.dpmWidth - scaleWidth
            width: strip.width - x
            height: root.balanceY
            z: 1
            Rectangle { anchors.fill: parent; color: root.panelBg }
            Repeater {
                model: 2
                Item {
                    id: ldpm
                    required property int index
                    readonly property real v: strip.lvl(index)
                    readonly property real h: strip.lvl(2 + index)
                    x: index * (strip.dpmWidth + parent.scaleWidth)
                    width: strip.dpmWidth
                    height: parent.height
                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: "#c80000" }
                            GradientStop { position: 0.03; color: "#c80000" }
                            GradientStop { position: 0.10; color: "#ffff00" }
                            GradientStop { position: 0.20; color: "#ffff00" }
                            GradientStop { position: 0.27; color: "#00ff00" }
                            GradientStop { position: 1.0; color: "#009600" }
                        }
                    }
                    Rectangle {
                        width: parent.width
                        height: Math.ceil(parent.height * (1 - ldpm.v))
                        color: "#222222"
                    }
                    Rectangle {
                        visible: ldpm.h > 0
                        y: Math.floor(parent.height * (1 - ldpm.h))
                        width: parent.width; height: 1
                        color: ldpm.h >= 0.94 ? "#ff0000" : (ldpm.h >= 0.8 ? "#ffff00" : "#00ff00")
                    }
                    Rectangle {
                        y: Math.floor(parent.height * 0.2)
                        width: parent.width; height: 1
                        color: "#999999"
                    }
                }
            }
        }
        // Tk midi_indicator: MIDI activity, a blue block in the flags row over the meters' column
        Rectangle {
            visible: strip.midiActive
            readonly property int tkFaderWidth: strip.width - 2 * strip.dpmWidth
                - Math.floor(strip.dpmWidth * 0.7) - (strip.isMain ? Math.floor(0.2 * strip.width) : 0)
            x: tkFaderWidth
            y: 2 * root.buttonHeight
            width: strip.wwidth - tkFaderWidth
            height: root.flagsHeight
            z: 2
            color: Theme.tkColor("status_midi", "#19b1f7")
        }
        // Fader
        Item {
            id: fader
            visible: !root.launcherMode
            y: root.faderY
            width: strip.width
            height: root.faderHeight
            Rectangle {
                visible: strip.hasMixer
                y: parent.height * (1 - strip.level)
                width: strip.faderWidth
                height: parent.height - y
                color: strip.active ? root.faderColorHl : root.faderColor
            }
            // Peak meters (A, B) on the right
            Repeater {
                model: strip.hasMixer ? 2 : 0
                Rectangle {
                    required property int index
                    x: strip.wwidth - (2 - index) * strip.dpmWidth - (1 - index) * 2
                    width: strip.dpmWidth
                    height: fader.height
                    color: "#1a1a1a"
                    Rectangle {
                        readonly property real v: strip.lvl(parent.index)
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: parent.height * v
                        // (a modulation chain's activity: not a level in dB, its own colour)
                        color: strip.isModulation ? Qt.lighter(Theme.nodeModulation, 1.6)
                             : v > 0.95 ? "#f00000" : (v > 0.8 ? "#c8c800" : "#00c800")
                    }
                }
            }
            // 0 dB line
            Rectangle {
                visible: strip.hasMixer && !strip.isModulation
                x: strip.faderWidth; y: Math.round(fader.height * 0.2)
                width: strip.wwidth - strip.faderWidth; height: 1
                color: "#c8c8c8"
            }
            // dB scale on the main strip (0 dB at 80 % of the fader, 2 % per dB)
            Repeater {
                model: strip.isMain ? [9, 6, 3, 0, -3, -6, -10, -20, -30] : []
                Text {
                    required property int modelData
                    anchors.right: parent.right
                    anchors.rightMargin: 2 * strip.dpmWidth + 6
                    y: fader.height * (1 - (0.8 + modelData * 0.02)) - height / 2
                    text: (modelData > 0 ? "+" : "") + modelData
                    color: modelData > 6 ? "#f00000" : (modelData > 0 ? "#c8c800" : (modelData === 0 ? "#c8c8c8" : "#00c800"))
                    font.family: "DejaVu Sans"
                    font.pixelSize: Math.max(8, Math.round(root.fontPt * 0.55))
                }
            }
            // Label: title and bank/preset (or preset), vertical, bottom to top; the preset alone when
            // "bank/preset" doesn't fit (as Tk's draw_fader_text)
            Text {
                id: faderLabel
                readonly property var lines: strip.description.split("\n")
                x: 0
                y: fader.height - 6
                width: fader.height * 0.95
                transformOrigin: Item.TopLeft
                rotation: -90
                text: lines.length > 1 && strip.descriptionShort && line2Metrics.advanceWidth > width
                      ? lines[0] + "\n" + strip.descriptionShort : strip.description
                TextMetrics {
                    id: line2Metrics
                    font: faderLabel.font
                    text: faderLabel.lines.length > 1 ? faderLabel.lines[1] : ""
                }
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.tkPx(Math.floor(0.9 * root.fontPt))
                lineHeight: 0.95
                elide: Text.ElideRight
                maximumLineCount: 2
            }
            property real pressY: 0
            property real pressLevel: 0
            DragHandler {
                target: null
                xAxis.enabled: false
                onActiveChanged: if (active) {
                    zyn.selectChain(strip.chainId)
                    fader.pressLevel = strip.level
                }
                onTranslationChanged: if (active && strip.hasMixer)
                    strip.stripModel.setLevel(strip.index, Math.max(0, Math.min(1, fader.pressLevel - Theme.localDrag(parent, centroid).y / root.faderHeight)))
            }
            TapHandler { onTapped: zyn.selectChain(strip.chainId) }
            WheelHandler {
                onWheel: (ev) => strip.nudge("level", ev.angleDelta.y > 0 ? 1 : -1)
            }
        }
        // Separator on the fader: black between strips
        Rectangle {
            x: strip.wwidth; y: root.faderY; width: strip.sepWidth
            height: root.faderHeight
            color: "#000000"
            visible: strip.isMain
        }
        // Legend
        Rectangle {
            y: root.legendY
            width: strip.width
            height: root.legendHeight
            color: strip.active ? root.legendHl
                                : (strip.chainId === 0 ? "#550000" : (strip.isMixbus ? "#000055"
                                   : (strip.isModulation ? Theme.nodeModulation : root.panelBg)))
            Text {
                anchors.centerIn: parent
                anchors.verticalCenterOffset: 2
                textFormat: Text.RichText
                text: {
                    // Tk: the chain being moved shows arrows
                    if (zyn.movingChain && strip.active && strip.chainId !== 0)
                        return "⇦⇨"
                    let out = ""
                    for (const ch of strip.legend) {
                        const c = ch.codePointAt(0)
                        out += c >= 0xf000 ? "<span style=\"font-family:'forkawesome'\">" + ch + "</span>" : ch
                    }
                    return out
                }
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.tkPx(root.fontPt)
            }
            // Tk legend_strip_midi_bg: the bottom 2 px, in the highlight colour on the chain
            // that gets the MIDI input
            Rectangle {
                visible: strip.activeMidi
                y: parent.height - 2
                width: parent.width
                height: 2
                color: root.legendHl
            }
            // Tk clip_progress: the clip's (main: the phrase's) position, a bar on top
            Rectangle {
                visible: width > 0
                width: Math.floor(strip.clipProgress * strip.width / 100)
                height: Math.floor(root.legendHeight * 0.15)
                color: Theme.text
            }
            // Tap: chain control; long press (Tk: > 400 ms): the chain manager at its options
            TapHandler {
                longPressThreshold: 0.4
                onTapped: zyn.openChain(strip.chainId)
                onLongPressed: zyn.openChainManagerOptions(strip.chainId)
            }
            WheelHandler {
                onWheel: (ev) => zyn.cuia(ev.angleDelta.y > 0 ? "arrow_right" : "arrow_left", [])
            }
        }
    }
}
