import QtQuick
import ".."

// slate: tk's mixer (MixerScreen.qml, zynthian_gui_mixer: its geometry, content and touch) in
// the Electra's look: each strip a dark card without outline on black (the selected one
// framed in red), the track's colour (the Electra's palette by chain, main white) as a line along
// its top; the toggle and mute buttons Electra pads (lit: the colour at half with the lit strip),
// the balance an Electra bar from the centre, the fader a wide Electra fader in mid grey (the
// selected strip's lighter) beside two peak meters in green / orange / red with peak hold and a
// clip lamp, the label over the bar in small caps, the legend a pad. Kept in step with tk's
// MixerScreen.qml for behaviour. The launcher (the PAD key) is tk's too, with larger strips and
// Electra pads (+slate/LauncherPad.qml).
Item {
    id: root

    property bool shown: true
    readonly property bool launcherMode: zyn.baseScreen === "launcher"   // (under a sheet too)

    readonly property var launcher: zyn.launcherModel
    // The view: the first strip and pad row shown, whole ones, clamped to [0, count - shown], the
    // ListView placed from its originX (as tk's MixerScreen.qml)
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
        maxOffset: root.launcher ? Math.max(0, root.launcher.phrases - root.padRows) : 0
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
    // Launcher mode: pads about 0.135 x the screen height wide and 0.085 x high (2026-12-08: 0.75 x
    // 0.5 of the earlier 0.18 x 0.17); the rest scroll as in tk (the strips by a swipe on the
    // legend, the pads vertically)
    readonly property int launcherChains: Math.max(3, Math.round(width / (Theme.refHeight * 0.135)))
    readonly property int shownChains: launcherMode ? launcherChains : visibleChains
    // the main strip is one of them (Tk's count): the others shown at once
    readonly property int pageChains: Math.max(1, shownChains - 1)
    readonly property int stripWidth: Math.floor(width / (shownChains + 0.2))
    readonly property int mainWidth: stripWidth + Math.floor(0.2 * stripWidth)
    readonly property int buttonHeight: Math.floor(refHeight * 0.07)
    readonly property int legendHeight: Math.floor(refHeight * 0.08)
    readonly property int balanceHeight: Math.floor(refHeight * 0.03)
    readonly property int flagsHeight: Math.floor(refHeight * 0.015)
    // launcher mode: no flags row (the MIDI activity at the meters' foot): the bars right below
    // the buttons
    readonly property int balanceY: 2 * buttonHeight + (launcherMode ? 0 : flagsHeight)
    readonly property int faderY: balanceY + balanceHeight
    readonly property int legendY: height - legendHeight
    readonly property int faderHeight: legendY - faderY
    // launcher mode: a gap between the level bar and the pads
    readonly property int launcherY: faderY + balanceHeight + Math.max(3, Math.round(refHeight * 0.006))
    readonly property int padRows: Math.max(2, Math.round((legendY - launcherY) / (Theme.refHeight * 0.085)))
    readonly property int padHeight: Math.floor((legendY - launcherY) / (padRows + 0.2))
    readonly property real padAreaHeight: padHeight * launcher.phrases
    function follow(offset, sel, n, page) {
        if (sel >= 0 && sel < n && (sel < offset || sel >= offset + page))
            offset = sel < offset ? sel : sel - page + 1
        return Math.max(0, Math.min(offset, n - page))
    }
    function syncView() {
        const row = typeof mixerStrips.activeRow === "number" ? mixerStrips.activeRow : -1
        // glided there (SnapAxis.moveTo: the snap's animation; not during a drag)
        hAxis.moveTo(follow(hAxis.target, row, strips.count, pageChains))
        if (launcher)
            vAxis.moveTo(follow(vAxis.target, launcher.phrase, launcher.phrases, padRows))
        strips.applyOffset()
    }
    onPageChainsChanged: syncView()
    onStripWidthChanged: syncView()
    onPadRowsChanged: syncView()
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

    readonly property color panelBg: Theme.panel
    readonly property color legendHl: Theme.select
    readonly property real gap: Math.max(2, Math.round(stripWidth * 0.04))
    function shade(c, k) { return Qt.rgba(c.r * k, c.g * k, c.b * k, 1) }
    // a strip's colour: the Electra's palette by chain, main white
    function stripColour(chainId) {
        const c = Theme.controlGridColors
        return chainId === 0 || !c.length ? Theme.paletteWhite : c[(chainId - 1) % c.length]
    }
    // The strips' meters (levels, clip progress) run while the mixer or the launcher is shown
    Binding { target: mixerMeters; property: "active"; value: root.visible }
    readonly property var stripLevels: mixerMeters.levels
    readonly property var mainLevels: mainMeters.levels

    visible: true
    Rectangle {
        anchors.fill: parent
        color: Theme.background
    }

    ListView {
        id: strips
        objectName: "strips"
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        // left of the main strip
        width: Math.min(count, root.pageChains) * root.stripWidth
        orientation: ListView.Horizontal
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: false   // Tk: swipe on the legend scrolls (below)
        highlightMoveDuration: 0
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
        // A sideways swipe scrolls the strips by whole strips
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
        color: Theme.background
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
        readonly property int sepWidth: root.gap
        readonly property int wwidth: width - sepWidth
        readonly property int pad: Math.max(2, Math.round(width * 0.06))
        readonly property int dpmWidth: Math.max(3, Math.floor(width / 11))
        // the fader bar: the card's width less the meters (and the main strip's dB scale)
        readonly property int faderWidth: wwidth - 2 * pad - 2 * dpmWidth - 6 - (isMain ? Math.floor(0.2 * width) : 0)
        readonly property color colour: root.stripColour(chainId)
        // launcher mode: two slim meters right of the buttons (tk lays them over the buttons)
        readonly property int lmeterWidth: Math.max(3, Math.round(dpmWidth * 0.6))
        readonly property int lmeterRoom: hasMixer ? 2 * lmeterWidth + 6 : 0

        // The card behind the strip, the track's colour as a line along its top; square in launcher
        // mode, as the pads below (a rounded rectangle is antialiased along its straight edges too:
        // at a fractional pixel ratio its edge would sit half a pixel inside the pads')
        Rectangle {
            width: strip.wwidth
            height: strip.height
            radius: 4
            color: root.panelBg
            // no outline; the selected strip framed in red (the active marker; launcher mode: the
            // selected pad's white frame instead, a frame broken by the pads looked wrong)
            border.width: strip.active && !root.launcherMode ? 2 : 0
            border.color: Theme.frameActive
        }
        // launcher mode: the card's straight edges crisp, in line with the square pads (a rounded
        // rectangle is antialiased along them too: half a pixel inside at a fractional pixel
        // ratio); the rounded corners stay at the top and the bottom
        Rectangle {
            visible: root.launcherMode
            y: 4
            width: strip.wwidth
            height: strip.height - 8
            color: root.panelBg
        }
        readonly property int lineBottom: 2 + Math.max(3, Math.round(pad * 0.8))
        // the buttons and meters start below the colour line
        readonly property int headTop: Math.max(pad, lineBottom + Math.max(2, Math.round(pad / 2)))
        Rectangle {
            x: 3
            y: 2
            width: strip.wwidth - 6
            height: Math.max(3, Math.round(strip.pad * 0.8))
            radius: height / 2
            color: strip.colour
        }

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
            x: strip.pad; y: strip.headTop
            width: strip.wwidth - 2 * strip.pad - (root.launcherMode ? strip.lmeterRoom : 0); height: root.buttonHeight - strip.headTop
            radius: 4
            color: strip.toggle ? root.shade(Theme.paletteOrange, 0.55) : Theme.e1Grey
            Rectangle {
                visible: strip.toggle
                width: Math.max(4, Math.round(parent.width * 0.1)); height: parent.height
                radius: 4
                color: Theme.paletteOrange
            }
            Text {
                anchors.centerIn: parent
                text: strip.toggleLabel
                color: Theme.text
                font.family: Theme.fontFamily
                font.weight: Font.DemiBold
                font.capitalization: Font.AllUppercase
                font.pixelSize: Theme.tkPx(Math.floor(0.85 * root.fontPt))
            }
            TapHandler { onTapped: strip.stripModel.toggleControl(strip.index) }
        }
        // Mute button
        Rectangle {
            visible: strip.hasMute
            x: strip.pad; y: root.buttonHeight + strip.pad / 2
            width: strip.wwidth - 2 * strip.pad - (root.launcherMode ? strip.lmeterRoom : 0); height: root.buttonHeight - strip.pad
            radius: 4
            color: strip.mute ? root.shade(Theme.paletteRed, 0.55) : Theme.e1Grey
            Rectangle {
                visible: strip.mute
                width: Math.max(4, Math.round(parent.width * 0.1)); height: parent.height
                radius: 4
                color: Theme.paletteRed
            }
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
            color: Theme.background
        }
        // Balance
        Rectangle {
            id: balanceBar
            visible: strip.hasMixer && !strip.isModulation
            x: strip.pad; y: root.balanceY + 1
            width: strip.wwidth - 2 * strip.pad; height: Math.max(3, root.balanceHeight - 2)
            radius: 2
            color: Theme.e1Grey
            readonly property real centre: width / 2
            readonly property real bw: width / 2
            Rectangle {
                x: strip.balance >= 0 ? balanceBar.centre - 1 : balanceBar.centre + strip.balance * balanceBar.bw - 1
                width: Math.abs(strip.balance) * balanceBar.bw + 2
                height: parent.height
                radius: 2
                color: Theme.g4
            }
            WheelHandler {
                onWheel: (ev) => strip.nudge("balance", ev.angleDelta.y > 0 ? 1 : -1)
            }
        }
        // Launcher mode: the level as a horizontal bar, the pads
        Rectangle {
            visible: root.launcherMode && strip.hasMixer
            y: root.faderY
            x: strip.pad
            width: (strip.wwidth - 2 * strip.pad) * strip.level
            height: root.balanceHeight
            radius: 2
            color: Theme.g4
        }
        Item {
            visible: root.launcherMode
            y: root.launcherY
            width: strip.width
            height: root.legendY - root.launcherY
            clip: true
            Rectangle { anchors.fill: parent; color: Theme.background }   // black: the divider to the next chain
            Rectangle { width: strip.wwidth; height: parent.height; color: root.panelBg }   // the chain's dark grey column, between its pads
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
                                progress: strip.clipProgress
                                selected: strip.active && index === root.launcher.phrase
                                fontPt: root.fontPt
                                width: strip.wwidth       // the strip's card: the column runs straight down
                                height: root.padHeight
                            }
                        }
                    }
                }
            }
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
        // Launcher mode: the peak meters right of the buttons (tk's set_launcher_mode lays them
        // over the buttons' right side), slim: the zones up to the level, the peak hold, the
        // -10 dB line
        Item {
            visible: root.launcherMode && strip.hasMixer
            readonly property int scaleWidth: 2
            x: strip.wwidth - strip.pad - 2 * strip.lmeterWidth - scaleWidth
            // from below the colour line down to the mute button's bottom edge
            y: strip.headTop
            width: 2 * strip.lmeterWidth + scaleWidth
            height: 2 * root.buttonHeight - strip.pad / 2 - y
            z: 1
            Repeater {
                model: 2
                Item {
                    id: ldpm
                    required property int index
                    readonly property real v: strip.lvl(index)
                    readonly property real h: strip.lvl(2 + index)
                    x: index * (strip.lmeterWidth + parent.scaleWidth)
                    width: strip.lmeterWidth
                    height: parent.height
                    Rectangle {
                        anchors.fill: parent
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: Theme.meterHigh }
                            GradientStop { position: 0.03; color: Theme.meterHigh }
                            GradientStop { position: 0.10; color: Theme.meterMid }
                            GradientStop { position: 0.20; color: Theme.meterMid }
                            GradientStop { position: 0.27; color: Theme.meterLow }
                            GradientStop { position: 1.0; color: Theme.meterLow }
                        }
                    }
                    Rectangle {
                        width: parent.width
                        height: Math.ceil(parent.height * (1 - ldpm.v))
                        color: Theme.e1Grey
                    }
                    Rectangle {
                        visible: ldpm.h > 0
                        y: Math.floor(parent.height * (1 - ldpm.h))
                        width: parent.width; height: 1
                        color: ldpm.h >= 0.94 ? Theme.meterHigh : (ldpm.h >= 0.8 ? Theme.meterMid : Theme.meterLow)
                    }
                    Rectangle {
                        y: Math.floor(parent.height * 0.2)
                        width: parent.width; height: 1
                        color: Theme.g4
                    }
                }
            }
        }
        // Tk midi_indicator: MIDI activity, a blue block in the flags row over the meters' column
        Rectangle {
            visible: strip.midiActive
            readonly property int tkFaderWidth: strip.width - 2 * strip.dpmWidth
                - Math.floor(strip.dpmWidth * 0.7) - (strip.isMain ? Math.floor(0.2 * strip.width) : 0)
            x: root.launcherMode ? strip.wwidth - strip.pad - strip.lmeterRoom + 4 : tkFaderWidth
            y: root.launcherMode ? 2 * root.buttonHeight - strip.pad / 2 - root.flagsHeight : 2 * root.buttonHeight
            width: root.launcherMode ? strip.lmeterRoom - 4 : strip.wwidth - tkFaderWidth
            height: root.flagsHeight
            z: 2
            color: Theme.midiActivity
        }
        // Fader
        Item {
            id: fader
            visible: !root.launcherMode
            y: root.faderY
            width: strip.width
            height: root.faderHeight
            Rectangle {   // the track
                visible: strip.hasMixer
                x: strip.pad
                y: strip.pad
                width: strip.faderWidth
                height: parent.height - 2 * strip.pad
                radius: 3
                color: Theme.e1Grey
                Rectangle {   // the level: a mid grey, so the meters' colours and the white label read
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: parent.height * strip.level
                    radius: 3
                    color: strip.active ? Theme.g4Selected : Theme.g4
                }
            }
            // Peak meters (A, B) on the right: the zones (green to 0 dB at 80 %, orange, red from
            // 97 %) up to the level, the peak hold as a line in its zone's colour, a clip lamp on
            // top (the hold at 94 % or more)
            Repeater {
                model: strip.hasMixer ? 2 : 0
                Rectangle {
                    id: dpm
                    required property int index
                    readonly property real v: strip.lvl(index)
                    readonly property real h: strip.lvl(2 + index)
                    readonly property int lamp: Math.max(3, Math.round(strip.dpmWidth * 0.6))
                    x: strip.wwidth - strip.pad - (2 - index) * strip.dpmWidth - (1 - index) * 2
                    y: strip.pad + lamp + 2
                    width: strip.dpmWidth
                    height: fader.height - 2 * strip.pad - lamp - 2
                    radius: 2
                    color: Theme.e1Grey
                    Item {
                        anchors.bottom: parent.bottom
                        width: parent.width
                        height: Math.round(parent.height * dpm.v)
                        clip: true
                        Rectangle {   // a modulation chain's activity: not a level in dB
                            visible: strip.isModulation
                            anchors.bottom: parent.bottom
                            width: dpm.width
                            height: dpm.height
                            radius: 2
                            color: Qt.lighter(Theme.nodeModulation, 1.6)
                        }
                        Rectangle {
                            visible: !strip.isModulation
                            anchors.bottom: parent.bottom
                            width: dpm.width
                            height: dpm.height
                            radius: 2
                            gradient: Gradient {
                                GradientStop { position: 0.0; color: Theme.meterHigh }
                                GradientStop { position: 0.03; color: Theme.meterHigh }
                                GradientStop { position: 0.04; color: Theme.meterMid }
                                GradientStop { position: 0.2; color: Theme.meterMid }
                                GradientStop { position: 0.21; color: Theme.meterLow }
                                GradientStop { position: 1.0; color: Theme.meterLow }
                            }
                        }
                    }
                    Rectangle {   // peak hold
                        visible: dpm.h > 0
                        y: Math.round(parent.height * (1 - dpm.h))
                        width: parent.width
                        height: 2
                        color: dpm.h >= 0.97 ? Theme.meterHigh : (dpm.h >= 0.8 ? Theme.meterMid : Theme.meterLow)
                    }
                    Rectangle {   // clip lamp
                        visible: !strip.isModulation
                        y: -dpm.lamp - 2
                        width: parent.width
                        height: dpm.lamp
                        radius: 2
                        color: dpm.h >= 0.94 ? Theme.meterHigh : root.shade(Theme.meterHigh, 0.25)
                    }
                }
            }
            // 0 dB line
            Rectangle {
                visible: strip.hasMixer && !strip.isModulation
                x: strip.pad; y: strip.pad + Math.round((fader.height - 2 * strip.pad) * 0.2)
                width: strip.wwidth - 2 * strip.pad; height: 1
                color: Theme.textOff
                opacity: 0.6
            }
            // dB scale on the main strip (0 dB at 80 % of the fader, 2 % per dB)
            Repeater {
                model: strip.isMain ? [9, 6, 3, 0, -3, -6, -10, -20, -30] : []
                Text {
                    required property int modelData
                    anchors.right: parent.right
                    anchors.rightMargin: strip.sepWidth + strip.pad + 2 * strip.dpmWidth + 6
                    y: fader.height * (1 - (0.8 + modelData * 0.02)) - height / 2
                    text: (modelData > 0 ? "+" : "") + modelData
                    color: modelData > 6 ? Theme.meterHigh : (modelData > 0 ? Theme.meterMid : (modelData === 0 ? Theme.text : Theme.meterLow))
                    font.family: Theme.textFamily
                    font.pixelSize: Theme.microPx
                }
            }
            // Label: title and bank/preset (or preset), vertical, bottom to top; the preset alone when
            // "bank/preset" doesn't fit (as Tk's draw_fader_text)
            Text {
                id: faderLabel
                readonly property var lines: strip.description.split("\n")
                x: strip.pad + 3
                y: fader.height - strip.pad - 4
                width: (fader.height - 2 * strip.pad) * 0.95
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
                font.weight: Font.DemiBold
                font.capitalization: Font.AllUppercase
                // over the fader bar (as tk), outlined to read on the bar's colour; two lines left
                // of the meters
                style: Text.Outline
                styleColor: Theme.background
                font.pixelSize: Math.max(7, Math.min(Theme.tkPx(Math.floor(0.8 * root.fontPt)),
                                                     Math.floor((strip.wwidth - 2 * strip.pad - 2 * strip.dpmWidth - 8) / 2.4)))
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
            color: Theme.background
            visible: strip.isMain
        }
        // Legend (launcher mode: the strip's margin above it too, apart from the pads, and that much
        // lower)
        Rectangle {
            readonly property int gapAbove: root.launcherMode ? strip.pad : 0
            x: strip.pad
            y: root.legendY + gapAbove
            width: strip.wwidth - 2 * strip.pad
            height: root.legendHeight - strip.pad - gapAbove
            radius: 4
            // g2 on every strip (main too: its white top line marks it); the selection is the
            // strip's red frame, not a second mark here; a mixbus a dark blue
            color: strip.isMixbus && strip.chainId !== 0 ? root.shade(Theme.paletteBlue, Theme.padIdle)
                 : strip.isModulation ? Theme.nodeModulation : Theme.g2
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
                font.weight: Font.DemiBold
                font.capitalization: Font.AllUppercase
                font.pixelSize: Theme.tkPx(Math.floor(0.75 * root.fontPt))
            }
            // Tk legend_strip_midi_bg: the chain that gets the MIDI input, a bar at the bottom in
            // the MIDI colour (purple)
            Rectangle {
                visible: strip.activeMidi
                x: 4
                y: parent.height - 3
                width: parent.width - 8
                height: 2
                radius: Theme.barRadius
                color: Theme.palettePurple
            }
            // Tk clip_progress: the clip's (main: the phrase's) position, a bar on top in the
            // playhead's orange
            Rectangle {
                visible: width > 0 && !root.launcherMode   // launcher mode: on the playing pad
                width: Math.floor(strip.clipProgress * parent.width / 100)
                height: Math.max(2, Math.floor(root.legendHeight * 0.12))
                radius: Theme.barRadius
                color: Theme.playheadColor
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
