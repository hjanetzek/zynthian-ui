pragma Singleton
import QtQuick
import ".."

// slate: modelled on the Electra One mk2's screen (docs/qt-theme-slate.md). Black, flat
// controls without plates: a value in large type over a fader bar (a dim shade of the control's
// colour as the track, the colour as the value), the name in small caps below; pads as dark
// shades of their colour with a lit strip on the left; menus and lists as dark tiles with thin
// rounded frames; the top bar as the Electra's page bar (a dark rounded strip, the title in bold).
// The Electra's six named colours (paletteWhite ... palettePurple, ThemeBase) are the palette, so
// Electra pages (the Grid layout) and the rest of the UI match. Open Sans, the mk2's face
// (fonts/Open_Sans, OFL). Built on the base theme, tk (its components and its sizes from the
// font size F; Slate's own components where tk's draw Tk's colours: docs/qt-theme-slate.md).
ThemeBase {
    id: t

    // ---- The design system (docs/qt-theme-slate.md, "Design system") ----
    // Palette roles (ThemeBase's palette* colours, the Electra Editor's named colours):
    //   red    selection (select = red x 0.5), back, record, mute, destructive
    //   green  confirm, play, meter low
    //   orange toggle on, warning, meter mid, playhead
    //   blue   the default control accent, solo, links
    //   purple MIDI, modulation
    //   white  main / chain, text
    // The edit modes' titles plain, not inverted (Tk's white bar)
    titleInverted: false
    // A pad: its colour x padIdle when idle, x padOn with the lit strip when on.
    readonly property real padIdle: 0.35
    readonly property real padOn: 0.55
    // Greys, only these
    readonly property color g0: "#000000"          // ground
    readonly property color g1: "#1c1c1c"          // card: tiles, cells, strips, keys, status bar
    readonly property color g2: "#2b2b2b"          // control in a card: buttons, legends, list header band, fader track
    readonly property color g3: "#4a4a4a"          // outline: unselected tabs and empty slots only
    readonly property color g4: "#5a5a5a"          // neutral fader, disabled text
    readonly property color g4Selected: "#7c7c7c"  // the selected strip's fader
    // the old names (components of the first rounds)
    readonly property color e1Grey: g2
    readonly property color e1Bar: g1
    readonly property color e1Outline: g3
    // Shapes: radius 4 for cards, pads, keys, buttons; 2 for bars; dots and the top bar round.
    // One gap between cards (6 px at 480); list rows have none
    readonly property real barRadius: 2
    readonly property int cardGap: Math.max(3, Math.round(refHeight * 0.0125))
    // Type (Open Sans, from the font size F): value 1.6F Regular; title and list F SemiBold caps;
    // name 0.75F SemiBold caps, at least 11 px at 480; micro 0.6F (pad corners, dB scale). Caps
    // everywhere but values, body text and names the user gave
    readonly property int valuePx: tkPx(1.6 * tkFontSize)
    readonly property int namePx: Math.max(Math.round(11 * refHeight / 480), tkPx(0.75 * tkFontSize))
    readonly property int microPx: Math.max(8, tkPx(0.6 * tkFontSize))
    // States: selected the select fill; an active container whose fill can't change (strip, pad,
    // node) a 2 px frameActive frame and nothing else; on / playing colour x padOn with the lit
    // strip; idle colour x padIdle or g1; empty g0 with a 1 px g3 outline; disabled the content
    // in g4 on an unchanged card; an inactive set gridPagesDimOpacity
    readonly property int activeFrame: 2
    // c dimmed as the firmware's Colours565::darker(c, k): each channel times k
    function shade(c, k) {
        const q = Qt.color(c)
        return Qt.rgba(q.r * k, q.g * k, q.b * k, q.a)
    }

    tintIcons: true

    // Colours
    background: "#000000"
    panel: g1
    panelHighlight: g0
    text: "#ffffff"
    textOff: "#a0a0a0"
    disabled: g4
    select: shade(paletteRed, 0.5)          // a pad that is on: the colour at half
    selectText: "#ffffff"
    keyBackground: g1
    keyText: "#ffffff"
    keyBack: paletteRed
    keyYes: paletteGreen
    meterLow: paletteGreen
    meterMid: paletteOrange
    meterHigh: paletteRed
    mute: paletteRed
    solo: paletteBlue
    overlay: "#f0000000"
    dialogNo: shade(paletteRed, 0.5)
    dialogYes: shade(paletteGreen, 0.6)
    listBackground: background
    dim: "#d8000000"
    dimBusy: "#c8000000"
    link: paletteBlue
    helpHeading: "#d0d0d0"
    helpNote: paletteOrange
    valueText: "#ffffff"

    alert: paletteRed
    warning: paletteOrange
    flagRecord: paletteRed
    flagPlay: paletteGreen
    flagMidi: palettePurple
    flagSeq: paletteOrange
    midiActivity: paletteBlue
    bindChain: paletteGreen
    bindGlobal: paletteOrange
    bindXy: palettePurple
    marker: paletteOrange
    textBypassed: g4
    statusLine: paletteOrange

    // Chain manager: processor blocks as Electra pads (dark shades of the palette)
    nodeMidi: shade(palettePurple, 0.45)
    nodeSynth: shade(paletteBlue, 0.45)
    nodeAudio: shade(paletteGreen, 0.5)
    nodeSpecial: shade(paletteOrange, 0.45)
    nodeModulation: shade(paletteRed, 0.45)
    nodeOther: g2
    pinnedBackground: g1
    divider: "transparent"      // no column lines in the chain manager
    connector: g4
    // the modulation layer: edges in the palette's purple (the modulation colour of the controls),
    // an instrument chain's in its pad colour at full strength, red refused
    modEdge: palettePurple
    modEdgeLighter: 2.2
    modEdgeInactive: g4Selected
    modEdgeRefused: paletteRed
    modStubBackground: g1

    // Pattern editor
    gridRow: "#161616"
    gridRowDark: "#0c0c0c"
    gridRowLine: "#000000"
    gridBar: "#808080"
    gridBeat: "#404040"
    gridStep: "#202020"
    noteHue: 0.59                       // the Electra's blue
    noteFrame: "#d8e8ff"
    selectionFill: "#30529dec"
    selectionFrame: paletteBlue
    ccBar: shade(paletteBlue, 0.35)
    ccBarCurrent: paletteBlue
    buttonOn: shade(paletteGreen, 0.6)
    buttonRecord: shade(paletteRed, 0.6)
    playheadColor: paletteOrange
    patternRuler: "#101010"

    // Controller widgets as the Electra's scope / envelope panels: a dark navy ground, the curve
    // in blue over a translucent fill (send-lfo's LFO view)
    widgetBackground: "#08121c"
    widgetLine: paletteBlue
    widgetFill: Qt.rgba(0.32, 0.62, 0.93, 0.22)
    widgetGrid: "#1a2a3a"
    widgetWave: paletteBlue
    widgetOutside: "#0c0c0c"
    widgetBar: paletteBlue
    widgetPeak: paletteOrange
    widgetCursor: paletteRed
    widgetCrop: paletteOrange
    widgetLoop: paletteGreen
    widgetMeterLow: paletteGreen
    widgetMeterMid: paletteOrange
    widgetMeterHigh: paletteRed
    widgetMeterOff: g1
    dialogText: "#ffffff"

    // Lists: plain rows on the ground (no card, no gap), the selected one in select; section
    // headers g2 bands; no outlines
    listRowFill: "transparent"
    separator: g2
    separatorText: "#ffffff"
    listRowFrame: "transparent"
    listHeaderFrame: "transparent"
    // The Grid layouts' unselected tabs: outlined on black (the unit's page buttons)
    tabFill: g0
    tabFrame: g3

    // No outlines on cards, tiles, pads, strips, buttons, dialogs (the unit marks structure by
    // fills); frameActive the red frame of the active marker where one is drawn
    frame: "transparent"
    frameActive: paletteRed
    frameWidth: 0
    radius: 4                // LookAndFeel::padRadius / standardRadius
    panelRadius: 4
    keyRadius: 0

    // Type: Open Sans (the mk2's face), semibold caps for names and titles
    fontFamily: "Open Sans"
    textFamily: "Open Sans"
    fontWeight: Font.DemiBold
    caps: true
    letterSpacing: 0
    fontScale: 1.0

    // Sizes: tk's, from its font size F (Theme.qml: zynthian_gui_config's), the top bar 0.75x
    readonly property int f: tkFontSize
    topBarHeight: Math.round(0.75 * (refWidth >= 800 ? Math.floor(refHeight / 12) : Math.floor(refHeight / 10)))
    titleSize: Math.round(topBarHeight * 0.55)
    keypadWidth: Math.floor(Math.min(refWidth / 5, 0.4 * screenWidth))
    keypadKeyHeight: Math.min(refHeight - Math.floor(5 * refHeight / 6), Math.floor(0.3 * screenHeight))
    // The daw layout's bar buttons: white labels as the keys, lit ones with a green strip
    barLit: paletteGreen
    listRowHeight: Math.ceil(1.8 * f)
    listTextSize: tkPx(f)
    listTextMargin: Math.round(f / 2)
    listPadding: Math.round(f / 2)
    infoWidth: 0.25
    categoryWidth: 0.21
    categoryInfoWidth: 0.29
    // Main menu and add chain: classic's 4x4 grids (the screens' 4 columns unless configured,
    // tiles filling the screen, padded with placeholder cells; +slate/GridTile.qml)
    mainMenuColumns: _cfg && _cfg.mainMenuColumns > 0 ? _cfg.mainMenuColumns : 0
    addChainColumns: 0
    gridBackground: background
    readonly property int _infoSideWidth: Math.floor(infoWidth * (refWidth - (keypadShown ? keypadWidth * uiScale : 0)))
    infoTextSize: tkPx(Math.min(Math.max(Math.floor(0.7 * f), Math.floor(_infoSideWidth / 16)), f))
    controllerColumn: 0.25

    // Spacing: dark tiles on black, apart
    listSpacing: 0
    tileMargin: Math.round(cardGap / 2)
    gridSpacing: 0
    gridPlaceholders: true
    controllerGap: 4
    infoBackground: background
    dialogFrame: "transparent"
    // (dialogScale as tk's: its dialog, help and keyboard sizes follow the screen already; a
    // scale of its own here, from Slate's time on classic, made them huge)
    xyFrame: panel
    keyboardBackground: g0
    keyboardHighlight: shade(paletteGreen, 0.6)     // as the dialogs' YES
    keyLineHeight: 0.9

    // Chain control's grid: sections in the Electra's colours, the chain's own white
    controlGridColors: [paletteBlue, paletteOrange, paletteGreen, palettePurple, paletteRed]
    controlGridChainColor: paletteWhite
    controlGridGap: cardGap
    // the selected cell: no outline
    controlGridCurrent: frameActive
    controlGridCurrentWidth: 0
    controlGridModulation: palettePurple

    // The Grid layouts' frame: tabs in the name style (semibold caps 0.85F) as high as the top
    // bar, row numbers plain text (the active one select), group titles
    // centred in caps in their section colour
    gridPagesBarHeight: topBarHeight
    gridPagesBarTextSize: tkPx(0.85 * tkFontSize)
    gridPagesBarWeight: Font.DemiBold
    gridPagesBarCaps: true
    gridPagesRowPlain: true
    gridPagesGroupTitleCentred: true

    // Electra pages: black controls, the inactive sets dimmed (the unit's default)
    paletteBackground: background
    gridPagesActiveStyle: "dim"
    gridPagesActiveBackground: g2

    // Keypad: Electra pads; BACK and REC red, SEL and PLAY green, the others g2, the cursor keys
    // g1 (KeyPlate shows each fill at padIdle, so these are g2 / g1 divided by it; LEDs as the
    // lit strip)
    readonly property color keyGrey: Qt.rgba(g2.r / padIdle, g2.g / padIdle, g2.b / padIdle, 1)
    readonly property color keyCursorGrey: Qt.rgba(g1.r / padIdle, g1.g / padIdle, g1.b / padIdle, 1)
    keyGroupFills: ({ 0: keyGrey, 1: keyGrey, 2: keyGrey, 3: keyGrey, 4: keyGrey, 5: keyGrey,
                      6: keyGrey, 7: keyGrey, 8: paletteRed, 9: keyGrey, 10: paletteGreen, 11: keyGrey,
                      12: paletteRed, 13: keyCursorGrey, 14: paletteGreen, 15: keyGrey,
                      16: keyCursorGrey, 17: keyCursorGrey, 18: keyCursorGrey, 19: keyGrey })

    // Launcher pads (+slate/LauncherPad.qml): the Electra's six colours,
    // idle pads dark shades, playing ones lit with the strip; Tk's fixed pad greys and state
    // colours as the Electra's (empty pads the inactive grey, playing green, starting orange,
    // stopping red, texts white)
    launcherColors: ({ "#505050": g1, "#707070": g2, "#a0a0a0": g4,
                       "#ffbb00": paletteOrange, "#00ff00": paletteGreen, "#ff0000": paletteRed,
                       "#e0e0e0": textOff, "#ffffff": text })
    launcherPadRadius: 0     // square pads on the chain's dark grey column, black lines between chains
    // The column's grey between the pads of a chain (2 px at 800 high)
    readonly property int launcherDivider: Math.max(1, Math.round(refHeight * 0.0025))
    launcherPadDim: 1 - padIdle
    launcherGroupColors: [paletteRed, paletteOrange, paletteBlue, paletteGreen, palettePurple, paletteWhite,
                          paletteRed, paletteOrange, paletteBlue, paletteGreen, palettePurple, paletteWhite,
                          paletteRed, paletteOrange, paletteBlue, paletteGreen]
}
