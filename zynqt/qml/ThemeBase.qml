import QtQuick

// The theme tokens with classic's values (zynthian's colours, as zynthian_gui_config). Theme.qml
// in this directory is the default theme, tk (ThemeBase with tk's values); +classic/Theme.qml is
// classic (ThemeBase as it is). Each other theme has its own directory, +<name>/, with a Theme.qml
// that sets only the tokens it changes, and the components it draws differently
// (QQmlFileSelector: zynthian_qt_main.py adds ZYNTHIAN_QT_THEME as an extra selector, so
// +<name>/X.qml replaces X.qml; galactica and enterprise also get "classic", so they build on
// +classic/). docs/qt-theming.md has the list.
QtObject {
    // Icons (white line art) tinted in the text colour
    property bool tintIcons: false
    // The top bar's title inverted (text colour behind it) for the pattern editor's edit modes
    // ("Select Block", "Paste") and the bar actions' hints, as Tk's set_edit_mode
    property bool titleInverted: true

    // Colours
    property color background: "#000000"
    property color panel: "#3a424d"
    property color panelHighlight: "#2a323d"
    property color text: "#ffffff"
    property color textOff: "#e0e0e0"
    property color disabled: "#808080"
    property color select: "#ff0000"
    property color selectText: "#ffffff"
    property color keyBackground: "#1e2631"
    property color keyText: "#2b7fff"
    property color keyBack: "#ff3030"
    property color keyYes: "#30e030"
    property color meterLow: "#00b000"
    property color meterMid: "#ffff00"
    property color meterHigh: "#ff0000"
    property color mute: "#ff4000"
    property color solo: "#00b0ff"
    property color overlay: "#e0202830"
    property color dialogNo: "#802020"
    property color dialogYes: "#208020"
    property color listBackground: "#3a424d"   // behind list rows, also below the last
    property color dim: "#d0000000"                         // behind dialogs (confirm, value editor)
    property color dimBusy: "#c0000000"                 // behind the busy message
    property color link: "#5ab4f0"                       // links in the help pages
    // Values and reading text (controller values, the info pane's and help's body text): text in
    // most themes; enterprise sets values apart from labels (pale blue-gray on orange labels)
    property color valueText: text
    property color helpHeading: "#c0c0c0"                // help pages: h2, h3
    property color helpNote: "#f0d080"                   // help pages: note blocks

    // Status colours: top bar flags and alerts, MIDI binding of controllers, launcher pads
    property color alert: "#ff0000"
    property color warning: "#ff9000"
    property color flagRecord: "#b00000"
    property color flagPlay: "#00c000"
    property color flagMidi: "#ff00ff"
    property color flagSeq: "#ff9000"
    property color midiActivity: "#19b1f7"
    property color bindChain: "#00c000"    // chain MIDI binding, learning
    property color bindGlobal: "#f0f000"  // global binding, learning globally
    property color bindXy: "#ff9000"          // X-Y touchpad axis
    property color marker: "#ffff00"          // selected launcher pad, what is being moved
    property color textBypassed: "#b0b0b0"

    // Chain manager: processor blocks by kind, the pinned chains' background, lines
    property color nodeMidi: "#805050"
    property color nodeSynth: "#32a893"
    property color nodeAudio: "#505080"
    property color nodeSpecial: "#708050"
    property color nodeModulation: "#7a4f94"  // a modulation chain's modulators, strip and column
    property color nodeOther: "#505050"
    property color pinnedBackground: "#333333"
    property color divider: "#666666"
    property color connector: "#aaaaaa"
    property color statusLine: "#f0f000"    // status text under a list (MIDI learn waiting)
    property color nodeText: text            // the label on a processor block
    property real nodeBypassedOpacity: 1     // a bypassed block (1: its label in textBypassed)
    // The chain manager's modulation layer (docs/modulation.md "The modulation layer"): an edge
    // per source processor -> target processor, coloured as its source (a modulation chain's or an
    // external one: modEdge; an instrument chain's: its node colour lightened by modEdgeLighter),
    // greyed when held or dormant, red when refused; as thick as its largest |depth| (min..max px),
    // solid for exact, dashed (modEdgeDash, in stroke widths) for +P, dotted (modEdgeDot) for tick;
    // its opacity pulses with its source's value (modEdgeOpacityMin..1); the nodes without an edge
    // dimmed (modNodeDimOpacity); the selected node's edges modEdgeHighlightWidth times as thick,
    // the others at modEdgeOtherOpacity. Stubs (an end out of view): a dot and a label (modStub*)
    property color modEdge: Qt.lighter(nodeModulation, 1.7)
    property real modEdgeLighter: 1.5
    property color modEdgeInactive: "#8a8a8a"
    property color modEdgeRefused: alert
    property real modEdgeWidthMin: 1.5
    property real modEdgeWidthMax: 6
    property var modEdgeDash: [4, 3]
    property var modEdgeDot: [1, 2]
    property real modEdgeOpacityMin: 0.45
    property real modEdgeHighlightWidth: 1.6
    property real modEdgeOtherOpacity: 0.3
    property real modNodeDimOpacity: 0.4
    property color modStubBackground: overlay
    property color modStubText: text
    property color modBadgeText: "#000000"

    // Pattern editor: grid rows (black keys darker) and lines, notes (hue; lighter with
    // velocity), the selected block, CC bars; toolbar buttons switched on, recording
    property color gridRow: "#323a45"
    property color gridRowDark: "#262c34"
    property color gridRowLine: "#1c2128"
    property color gridRowLineTonic: gridRowLine   // the row line of the scale's tonic
    property real gridBarWidth: 2                  // the step line at a bar
    property color gridBar: "#8090a0"
    property color gridBeat: "#566270"
    property color gridStep: "#2a3038"
    property real noteHue: 0.58
    property color noteFrame: "#e0f0ff"
    property color selectionFill: "#305a9ef0"
    property color selectionFrame: "#5a9ef0"
    property color ccBar: "#305070"
    property color ccBarCurrent: "#4080c0"
    property color buttonOn: "#206030"
    property color buttonOnText: text        // the label on a lit button
    property color buttonRecord: "#a02020"
    // Piano keys left of the grid (white / black, their note names), the velocity bar under them,
    // the ruler under the grid (its beat numbers), the CC view's value scale (Tk's colours)
    property color patternKeyWhite: "#ffffff"
    property color patternKeyBlack: "#000000"
    property color patternKeyWhiteText: background
    property color patternKeyBlackText: "#ffffff"
    property color velocityBar: "#ffff00"
    property color patternRuler: "#282828"
    property color patternRulerText: "#a0a0a0"
    property color ccLaneText: "#ffffff"
    // Pattern editor playhead: a vertical line across the grid (and the CC view) moving smoothly,
    // a gradient tail behind it (left, the direction of travel; plain Rectangle + Gradient, no
    // shaders: the software renderer draws it too), a marker in the ruler below. The tail's alpha
    // is playheadTailOpacity * t^playheadTailCurve (t = 0 at its end, 1 at the line): curve 1 a
    // straight fade, higher ones a short bright glow and a long faint afterglow (radar).
    // playheadFps: updates per second (0: every frame)
    property real playheadLineWidth: 2
    property color playheadColor: select
    property color playheadTailColor: playheadColor
    property real playheadTailSteps: 0.75          // tail length in steps (follows the zoom)
    property real playheadTailOpacity: 0.22
    property real playheadTailCurve: 1
    property bool playheadLineOnTop: true          // the line over the notes (the tail is behind them)
    property int playheadFps: 0

    // Controller page widgets (envelope, filter, waveform, plugin meters): background, curve
    // line and fill, grid, waveform fill and the part outside the crop range
    property color widgetBackground: "#101418"
    property color widgetLine: "#5a9ef0"
    property color widgetFill: "#203a58"
    property color widgetGrid: "#2e4a2e"
    property color widgetWave: "#4a90d0"
    property color widgetOutside: "#181e24"
    property color widgetBar: "#3a78c0"          // spectrum / graphic EQ level bars
    property color widgetPeak: "#5ad05a"         // spectrum peak ticks, graphic EQ gain ticks
    property real widgetBarInset: 2              // space left and right of each bar
    property color widgetZero: "#808080"         // graphic EQ 0 dB line
    property color widgetLabel: textOff          // band labels
    property color widgetAxis: "#606060"         // tuner scale
    property color widgetAxisCentre: "#a0a0a0"   // its centre line
    property color widgetHighlight: text         // the chord analyzer's chord
    property color widgetCursor: "#ff4040"       // waveform: play cursor
    property color widgetCrop: "#e0c000"         // crop markers
    property color widgetLoop: "#40c040"         // loop markers
    property color widgetBeat: "#707070"         // beat / cue markers
    property color widgetBeatStrong: "#e0e0e0"   // bar / selected cue markers
    property bool widgetGridOnTop: false         // filter grid drawn over the curve (Tk)
    // AIDA-X level meters: a bar in low / mid / high colour by the level, or (widgetMeterZones,
    // Tk) the three zones up to the level (low to 70 %, mid to 90 %) and widgetMeterOff beyond
    property bool widgetMeterZones: false
    property color widgetMeterLow: "#40b040"
    property color widgetMeterMid: "#e0c040"
    property color widgetMeterHigh: "#e04040"
    property color widgetMeterOff: "#202830"
    // Drawbars (zynthian_widget_drawbar's colours): the bars' faces, their outline, the slot
    // around each, the numbers (the drawbar's setting brighter)
    property color drawbarBrown: "#8b0000"
    property color drawbarWhite: "#ffffff"
    property color drawbarBlack: "#000000"
    property color drawbarOutline: "#f5deb3"
    property color drawbarTrack: "#333333"
    property color drawbarNumber: "#bebebe"
    property color drawbarNumberOn: "#ffffff"
    property color dialogText: "#ffffff"
    // List section headers ("> MIDI")
    property color separator: "#2a323d"
    property color separatorText: "#e0e0e0"
    // "pill": a row like the entries, filled in separator, its text as is; "bar": an LCARS header
    // (a short block in separator, the label in separator on the background after it, Tk's text
    // markers "> " and "XX> " left out): structure, not a button
    property string separatorStyle: "pill"
    // List outlines: around the entries (frame), around the section headers (none)
    property color listRowFrame: frame
    // the entries' fill when not selected (transparent: plain rows on listBackground)
    property color listRowFill: panel
    property color listHeaderFrame: "transparent"
    // The Grid layouts' page tabs that aren't selected: fill and a 1 px
    // outline (transparent: none)
    property color tabFill: separator
    property color tabFrame: "transparent"
    // The Grid layouts' frame: the tab bars' height and text size (0: the layout's, from its
    // height), their text's weight and caps, the row numbers plain text when not active (false: alternating tiles), the group titles centred
    // in caps in their section colour (false: left, textOff)
    property real gridPagesBarHeight: 0
    property real gridPagesBarTextSize: 0
    property int gridPagesBarWeight: Font.Normal
    property bool gridPagesBarCaps: false
    property bool gridPagesRowPlain: false
    property bool gridPagesGroupTitleCentred: false

    // Outlines: frame around panels, frameActive around the current/active one
    property color frame: "transparent"
    property color frameActive: "#ffffff"
    property real frameWidth: 0

    // Shapes: corner cut of panels (0: rectangles), of large panels, and their radius when uncut
    property real cut: 0
    property real cutLarge: 0
    property real radius: 3
    // Rounded themes: corner radius of plates (0: as each component draws it), buttons as pills
    property real panelRadius: 0
    property bool pillButtons: false
    // The keypad keys' corner radius, as a part of the smallest key side of the whole keypad (side
    // and bottom keys alike, so all keys get one radius whatever the screen's aspect ratio; 0.5:
    // the smallest key is a pill; enterprise 0.25). 0: as the theme's KeyPlate draws them.
    property real keyRadius: 0

    // Keypad: filled keys (keyFills by key, BACK in keyBack, SEL and CTRL in keyYes) with dark
    // labels (keyFilledText) at the bottom right; keyGroupFills (key index -> colour, the keys of
    // zynthian_gui_touchkeypad_v5) over all of these: keys coloured by function
    property bool keyFilled: false
    property var keyFills: []
    property var keyGroupFills: ({})
    property color keyFilledText: "#000000"

    // Frame: an elbow from the top bar down the left of the screens, bar colours of the top bar
    property bool elbow: false
    property real elbowBar: 0
    property color elbowColor: "transparent"
    property var barColors: []
    // The frame's colour by screen family and mode (keys: control, mixer, sequencer, menu,
    // learnChain, learnGlobal; a missing key: elbowColor). Learning pulses (with animate)
    property var elbowColors: ({})
    // The vertical bar below the elbow's corner in blocks with black gaps, the top one a number
    // block (the chain's MIDI channel on chain screens)
    property bool elbowBlocks: false
    property var elbowBlockColors: []
    // The top bar's segments (barColors) show status: tempo in the long one, MIDI activity, CPU
    // load / xruns, recording in the end cap (dim when idle)
    property bool barStatus: false
    // The heart's colour by CPU load (low, mid, high; empty: Tk's green to yellow to red)
    property var cpuColors: []
    // Optional LCARS touch column (Admin > Touch Column, ZYNTHIAN_QT_TOUCH_COLUMN): the
    // elbow's vertical bar as a column of screen keys this wide (themes with an elbow)
    property real touchColumnWidth: 64
    // its keys, top to bottom: label, CUIA, colour
    property var touchColumnKeys: []

    // Motion: the theme animates (frame colour changes, the learn pulse, press feedback, screen
    // cross-fades). Only colour / opacity animations, no shaders or layers. animationsEnabled is
    // the user's setting (Admin > Animations, ZYNTHIAN_QT_ANIMATIONS; Main.qml binds it); animate
    // is what components test
    property bool motion: false
    property bool animationsEnabled: true
    readonly property bool animate: motion && animationsEnabled
    property int motionMs: 200

    // Type: fontFamily for titles, list entries and keys; textFamily for small and body text
    // ("" in a palette: Qt's default font); caps puts titles and labels in upper case
    property string fontFamily: "Audiowide"
    property string textFamily: Qt.application.font.family
    property int fontWeight: Font.Normal
    property bool caps: false
    property real letterSpacing: 0
    property real fontScale: 1.0

    // The window (Main.qml sets it), and the Tk UI's font size F derived from it as
    // zynthian_gui_config does (ZYNTHIAN_UI_FONT_SIZE, times ZYNTHIAN_UI_SCALE; "auto": the screen
    // height / 600). Tk gives font sizes in points (96 dpi: 4/3 px); tkPx(n) converts.
    property real screenWidth: 800
    property real screenHeight: 480
    // Screen scaling (docs/qt-theming.md "Screen scaling"; Main.qml sets both): the user's factor
    // (Admin > Screen Scaling, Ctrl +/-) and the screen's own scale (device pixel ratio). Sizes
    // are in logical pixels as always: screenWidth / screenHeight are already divided by uiScale
    // and everything is drawn uiScale times larger. Sizes in pixels follow by themselves; sizes
    // that are a part of the screen (Tk's: the top bar H / 12, the keypad W / 5, the mixer's rows
    // as parts of its height) take it from refWidth / refHeight, the screen before scaling, so
    // they grow with the scaling too; counts that fill the screen (grid columns, visible strips
    // and pads) go through fitCount(n): fewer, larger ones when scaled up
    property real uiScale: 1.0
    property real screenPixelRatio: 1.0
    readonly property real refWidth: screenWidth * uiScale
    readonly property real refHeight: screenHeight * uiScale
    function fitCount(n) { return Math.max(1, Math.round(n / uiScale)) }
    property bool keypadShown: false        // the keypad docked beside / below the screens
    // The layout mode (zyn.layoutMode, zynqt/layout.py; Main.qml sets it): "keypad" or "daw"
    property string layoutMode: "keypad"
    readonly property var _cfg: typeof zynConfig !== "undefined" ? zynConfig : null
    // false: ZYNTHIAN_UI_SCALE=auto counts as 1 (v4: the font size is made for its small panel).
    // "auto" goes by the height before screen scaling (screenHeight x uiScale): by the scaled one
    // it would undo the screen scaling (F would shrink as much as everything is drawn larger)
    property bool tkAutoScale: true
    readonly property real _uiScale: {
        const s = _cfg ? _cfg.uiScale : ""
        if (s === "auto")
            return tkAutoScale ? refHeight / 600 : 1.0
        const f = parseFloat(s)
        return f > 0 ? f : 1.0
    }
    readonly property int tkFontSize: {
        const f = _cfg && _cfg.fontSize ? _cfg.fontSize : Math.floor(refWidth / 40)
        return _uiScale !== 1.0 ? Math.max(1, Math.round(f * _uiScale)) : f
    }
    function tkPx(points) { return Math.round(points * 4 / 3) }
    // Tk's colours (ZYNTHIAN_UI_COLOR_*, e.g. tkColor("panel_bg"))
    function tkColor(name, fallback) {
        return _cfg && _cfg.colors && _cfg.colors[name] ? _cfg.colors[name] : fallback
    }
    // zynthian_gui_config.color_variant: offset added to each channel of a "#rrggbb" colour
    function tkVariant(hex, offset) {
        const s = String(hex)
        if (s.length !== 7 || s[0] !== "#")
            return hex
        const c = i => Math.max(0, Math.min(255, parseInt(s.substr(i, 2), 16) + offset)) / 255
        return Qt.rgba(c(1), c(3), c(5), 1)
    }

    // Sizes (classic's values)
    property real topBarHeight: 50          // without the enterprise frame
    property real keypadWidth: 192          // the touch keypad's side columns
    property real keypadKeyHeight: 100      // its bottom row
    // The daw layout (LayoutDaw.qml, docs/qt-layout-modes.md): its bottom bar, the buttons in it
    // (BarButton.qml: the theme's KeyPlate with a label), the side sheet of the options list
    // (Sheet.qml). Button widths: at most barButtonWidth, narrower windows shrink them down to
    // barButtonMinWidth, then the bar leaves out its less needed buttons. barHeight goes by the
    // height before screen scaling (as Tk's "auto" font size): screen scaling makes the bar's
    // touch targets larger, and a narrower bar leaves buttons out
    property real barHeight: Math.max(44, Math.min(72, Math.round(refHeight / 12)))
    // The finger size (docs/qt-theming.md "Finger size"): touch targets in physical mm, from the
    // screen's pixels per mm (Main.qml: Screen.pixelDensity, logical pixels per mm) and the user's
    // factor (Admin > Touch Size, ZYNTHIAN_UI_TOUCH_SIZE: touchScale). Physical: screen scaling
    // (uiScale) doesn't change it, so it is fewer item pixels when the UI is drawn larger; what a
    // target holds (text in the scaled type) grows with the scaling, so components take
    // max(fingerPx, their content). fingerPx: the preferred size of a target (a row, a button),
    // fingerMinPx: the least, for dense places. Kept within a 20th and a quarter of the screen's
    // height (a screen reporting no or a wrong physical size)
    property real pixelsPerMm: 6
    property real touchScale: 1.0
    property real fingerMm: 9
    property real fingerMinMm: 7
    readonly property real mmPx: pixelsPerMm / Math.max(0.1, uiScale)
    function fingerSize(mm) {
        return Math.round(Math.max(screenHeight / 20, Math.min(screenHeight / 4, mm * touchScale * mmPx)))
    }
    readonly property int fingerPx: fingerSize(fingerMm)
    readonly property int fingerMinPx: fingerSize(fingerMinMm)
    // Multitouch (docs/qt-touch.md; Admin > Multitouch, ZYNTHIAN_UI_MULTITOUCH: zyn.multitouch):
    // several fingers at once. Off (a mouse, a single-touch screen): single-touch ways for what
    // needs two fingers
    property bool multitouch: true
    // the daw layout: the space between the screens and the bottom bar (Slate's gap between two bar
    // buttons: their plates' 3 px margins)
    property real barTopGap: 6
    property real barButtonWidth: Math.round(barHeight * 1.25)
    property real barButtonMinWidth: Math.round(barHeight * 0.9)
    // The bar behind the buttons: the buttons' plate colour dimmed (barDim of it over the
    // background), so the bar reads as one strip of keys; themes may set their own
    property real barDim: 0.6
    property color barBackground: mix(background, keyBackground, barDim)
    // A lit button (the panel shown, ALT, transport states): labels in barLit where the theme
    // colours them with the keypad's LEDs (barLedLabels: tk, v4), a strip in it on the others
    property color barLit: "#00fa00"
    property bool barLedLabels: false
    property real sheetWidth: Math.min(screenWidth, Math.max(360, Math.round(0.4 * refWidth)))
    property color sheetBackground: listBackground
    property color sheetEdge: keyText
    property real titleSize: 28             // the top bar's title
    property real listRowHeight: 44         // list entries
    property real listTextSize: 24
    property real listTextMargin: 10        // left of the entry's text
    property real listPadding: 0            // around the list, inside its background
    property real infoWidth: 0.28           // the selector's info pane, part of the width
    property real categoryWidth: 0.2        // the engine screen's category list, part of the width
    property real categoryInfoWidth: infoWidth   // the info pane beside a category list
    property real infoTextSize: 16
    // The configured main_menu_columns (ZYNTHIAN_UI_MAIN_MENU_COLUMNS) in every theme; 0: the
    // screen's (Python) columns
    property int mainMenuColumns: _cfg && _cfg.mainMenuColumns > 0 ? _cfg.mainMenuColumns : 0
    property int addChainColumns: 0
    property real gridSpacing: 0            // gaps between grid tiles (part of the width per column)
    property bool gridPlaceholders: true    // grids padded with empty placeholder cells
    // The preset list shows all banks, each under a section title, with their presets (engines
    // with cheap preset lists: sfizz, LV2); a knob moves from bank to bank (v4)
    property bool flatPresetList: false
    property color gridBackground: background

    // Spacing and outlines that differ per theme (values only; structural differences are
    // components in the theme's directory)
    property real listSpacing: 0                    // between list rows and controller pages
    // Chain control (ChainControlScreen): the controller column's part of the width, the gap
    // below each controller, the side chain's background (select mode)
    property real controllerColumn: 0.3
    property real controllerGap: 2
    // classic's controller slots without a controller: a plate (false) or negative space, the
    // background with a dim dash (true)
    property bool controllerEmptyOpen: false
    // their names shrink down to this size (classic size) before they are elided; 0: they don't
    property real controllerNameMinSize: 0
    property color sideChainBackground: background
    // The chain pane (ChainSidePane.qml, the daw layout's chain control side column; the keypad
    // layout keeps Tk's side chain, ChainNode.qml): its background, the gap between its items
    // (ChainPaneItem.qml: rows of at least fingerPx), their title size (a part of the height before
    // screen scaling, as Tk's node text; the subtitle 0.75 of it)
    property color chainPaneBackground: sideChainBackground
    property real chainPaneGap: Math.max(2, Math.round(refHeight * 0.006))
    property real chainPaneTextPx: Math.max(10, Math.round(refHeight * 0.026))
    // Chain control's layouts: the layout when the user chose none ("v5", "grid"),
    // whether the theme has the Grid layouts (v4: false); the cells (ControlCell: GridPages,
    // ModulationDetail): the gap between cells, the sections' colours (by section: the chain's
    // controllers, then each processor; empty: the selection colour), the bar of continuous
    // values in segments (0: one bar)
    property string controlLayout: "v5"
    property bool controlGrid: true
    property real controlGridGap: 3
    property var controlGridColors: ["#5a9ef0", "#f49500", "#03a598", "#c44795", "#f45c51"]
    // The chain controllers' section: a fixed colour of its own (the processors keep theirs)
    property color controlGridChainColor: "#d8d8d8"
    property int controlCellSegments: 0
    // classic's cells: the value's size (times the classic size), the name's lines (1: shrunk
    // to fit one line, then elided)
    property real controlCellValueScale: 1.0
    property int controlCellNameLines: 2
    // how long a page's widget shows over its cells after a change (ms)
    property int controlGridWidgetMs: 1800
    // the Grid layouts (GridPages.qml): the page's widget over the active row after a change.
    // Off since 2026-12-09 (irritating on the Duet); in the daw layout the chain pane shows the
    // widget in its lower half instead (ChainSidePane.qml)
    property bool gridPagesWidgetOverlay: false
    // Third-party widgets (Tk code on the widget shim, zynqt/widget_shim.py) on chain control, in
    // every layout (v5, grid): "overlay" (over the page list / grid, collapsible),
    // "lowerHalf" or "lowerThird" (that part of the screen; the list / grid above). The stock
    // widgets (envelope, filter, waveform, ...) keep their places. The setting
    // ZYNTHIAN_QT_THIRD_PARTY_WIDGET_PLACEMENT overrides it
    property string thirdPartyWidgetPlacement: "overlay"
    // the selected cell (the selected page's last touched or turned controller, shared with
    // controller drivers): a thin frame, subtle next to the page's frameActive
    property color controlGridCurrent: Qt.rgba(textOff.r, textOff.g, textOff.b, 0.5)
    property real controlGridCurrentWidth: 1
    // Modulation (docs/modulation.md "UX"): a modulated controller's marker (the effective value
    // on a strip at the cell's bottom, ModulationMarker), the depth faders and live source values
    // of the detail view; the theme's MIDI activity colour unless a theme sets its own
    property color controlGridModulation: midiActivity
    // Lua widgets of Electra presets (GridWidgetCell, docs/qt-grid-layout.md "Widget
    // cells"): the colours their scripts name by Electra's palette (WHITE the text, the five
    // named colours, the control's background the cell's) as the theme's; by default the
    // Electra's own named colours
    property color paletteWhite: text
    property color paletteRed: "#f45c51"
    property color paletteOrange: "#f49500"
    property color paletteBlue: "#529dec"
    property color paletteGreen: "#03a598"
    property color palettePurple: "#c44795"
    property color paletteBackground: panel
    // The active set of the Grid layouts (GridPages, docs/qt-grid-layout.md "Active
    // row"): what the active row's encoders drive as it is, the rest dimmed to gridPagesDimOpacity
    // ("dim", the Electra's default), or nothing dimmed and the active cells on
    // gridPagesActiveBackground ("background", the Electra's alternative style); the change
    // fades in gridPagesDimMs (animations on), else at once
    property string gridPagesActiveStyle: "dim"
    property real gridPagesDimOpacity: 0.45
    property color gridPagesActiveBackground: Qt.tint(panel, Qt.rgba(1, 1, 1, 0.12))
    property int gridPagesDimMs: 80
    // The colours of Electra sources' controls and groups on their native pages (GridPages,
    // docs/qt-grid-layout.md "Native placement"): the Electra's palette (the editor's six
    // colours, "RRGGBB" upper case) -> the tokens above; any other colour as it is. A theme
    // overrides the table (or the tokens) for its own look
    property var paletteColors: ({
        "FFFFFF": paletteWhite, "F45C51": paletteRed, "F49500": paletteOrange,
        "529DEC": paletteBlue, "03A598": paletteGreen, "C44795": palettePurple
    })
    function paletteColor(hex) {
        const k = String(hex || "").replace("#", "").toUpperCase()
        if (k === "")
            return paletteWhite
        const c = paletteColors[k]
        return c !== undefined ? c : "#" + k
    }
    property real tileMargin: 1                     // around grid tiles and list rows
    // Launcher pads (classic's): Tk's fixed pad colours mapped to the theme's ("#rrggbb" lower
    // case -> colour; empty: as Tk), their corner radius
    property var launcherColors: ({})
    // Launcher pads: no lower than this, nor than launcherPadAspect x the pad's width (fewer pads
    // shown than the admin's Visible Launchers then; the rest scroll)
    property real launcherPadMinHeight: 40
    // Launcher pads: idle pads dimmed towards the panel (0: the full group colour, as Tk), the
    // playing ones lit in the full colour with a frame; starting / stopping pulse (animations on)
    property real launcherPadDim: 0.55
    // The launcher groups' colours (16; the sequence's group: its pad colour and its mutually
    // exclusive play group); empty: Tk's (zynthian_gui_config.LAUNCHER_COLOUR), capped below
    property var launcherGroupColors: []
    // User colours (launcher groups, ...): saturation and lightness capped (1: unchanged)
    property real maxSaturation: 1
    property real maxLightness: 1
    // c with its saturation / lightness capped (maxSaturation, maxLightness)
    function tame(c) {
        const q = Qt.color(c)
        if (maxSaturation >= 1 && maxLightness >= 1) return q
        return Qt.hsla(q.hslHue < 0 ? 0 : q.hslHue, Math.min(q.hslSaturation, maxSaturation),
                       Math.min(q.hslLightness, maxLightness), q.a)
    }
    // a mixed towards b by t (0..1)
    function mix(a, b, t) {
        const p = Qt.color(a), q = Qt.color(b)
        return Qt.rgba(p.r + (q.r - p.r) * t, p.g + (q.g - p.g) * t, p.b + (q.b - p.b) * t, 1)
    }
    // black or the theme's text colour on a fill, whichever reads
    function textOnFill(c) {
        const q = Qt.color(c)
        return 0.299 * q.r + 0.587 * q.g + 0.114 * q.b > 0.55 ? "#000000" : text
    }
    property real launcherPadAspect: 0.35
    property real launcherPadRadius: 0
    property color infoBackground: background       // the selector's info pane
    property color infoBracket: "transparent"       // a bracket on its left and top (LCARS data panel)
    property color dialogFrame: "transparent"       // around dialog buttons and the keyboard
    property color xyFrame: panel                   // around the X-Y pad
    property color keyboardBackground: "#f0101418"  // the on-screen keyboard
    property color keyboardHighlight: "#205080"     // its highlighted key ...
    property color keyboardHighlightText: text      // ... and the label on it
    property real keyLineHeight: 1.0                // keypad labels on two lines
    // The smallest text plugin widgets (uniwidgets, PortTheme.minLabelPx) shrink labels to
    property real minLabelPx: 7
    property real dialogScale: 1.0                  // sizes of the dialogs over the screens (confirm, value editor, help, busy, info)

    // UI rotated by 90/270 in QML (Main.qml, ZYNTHIAN_UI_ROTATION): DragHandlers without a target
    // enable their "disabled" axis then (Qt measures them in window coordinates) and read the drag
    // through localDrag, the drag mapped into their item
    property bool uiSideways: false
    function localDrag(item, centroid) {
        const a = item.mapFromItem(null, centroid.scenePressPosition.x, centroid.scenePressPosition.y)
        const b = item.mapFromItem(null, centroid.scenePosition.x, centroid.scenePosition.y)
        return Qt.point(b.x - a.x, b.y - a.y)
    }
}
