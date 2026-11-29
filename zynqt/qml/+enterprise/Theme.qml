pragma Singleton
import QtQuick
import ".."

// enterprise: a starship console (LCARS): orange, blue-gray, mauve and violet pill keys with dark
// labels, pill rows, mauve section header bars, a curved frame (the elbow) around the screens whose
// colour tells the screen family and mode. Colour = group or state, LCARS families only (no
// green): orange / peach for controls, mauve / lilac / violet for structure, blue-gray for
// selection and data, sky blue for go / play / confirm, amber for warnings, coral for alerts,
// recording and destructive answers.
ThemeBase {
    tintIcons: true
    keyLineHeight: 0.85
    panel: "#16151b"           // dark, cool plates
    panelHighlight: "#000000"
    text: "#fe972c"            // orange
    textOff: "#9aa4a9"         // dim blue-gray
    disabled: "#5b5866"
    select: "#bbc6cb"          // blue-gray pill ...
    selectText: "#000000"      // ... with black type
    keyBackground: "#1f1d27"
    keyText: "#fe972c"
    keyBack: "#cf6660"         // coral red
    keyYes: "#99ccff"          // sky blue: go / confirm
    meterLow: "#99ccff"
    meterMid: "#e5af46"
    meterHigh: "#cf6660"
    mute: "#cf6660"
    solo: "#7e5edb"            // violet
    overlay: "#f0000000"
    dialogNo: "#bbc6cb"        // the safe answer neutral (never red; no destructive flag yet)
    dialogYes: "#99ccff"
    dialogText: "#000000"
    separator: "#8e6790"       // mauve header bar
    separatorText: "#000000"
    listBackground: "#000000"  // pills on black
    dim: "#d8000000"
    dimBusy: "#c8000000"
    link: "#99ccff"
    valueText: "#d9e0e3"       // values and reading text: pale blue-gray (labels stay orange)
    helpHeading: "#b08bb2"
    helpNote: "#e5af46"
    alert: "#cf6660"
    warning: "#e5af46"
    flagRecord: "#cf6660"
    flagPlay: "#99ccff"
    flagMidi: "#b08bb2"
    flagSeq: "#fe972c"
    midiActivity: "#a48ae6"
    bindChain: "#99ccff"
    bindGlobal: "#e5af46"
    bindXy: "#fe972c"
    marker: "#bbc6cb"
    statusLine: "#e5af46"
    textBypassed: "#5b5866"
    // Processor blocks: bright fills with black type (LCARS buttons), bypassed ones dimmed
    nodeMidi: "#b08bb2"
    nodeSynth: "#fe972c"
    nodeAudio: "#a48ae6"
    nodeSpecial: "#bbc6cb"
    nodeBypassedOpacity: 0.4
    nodeOther: "#16151b"
    nodeText: "#000000"
    pinnedBackground: "#0d0c10"
    divider: "#5b5866"
    connector: "#9aa4a9"
    gridRow: "#16151b"
    gridRowDark: "#0d0c10"
    gridRowLine: "#000000"
    gridBar: "#9aa4a9"
    gridBeat: "#5b5866"
    gridStep: "#24222c"
    noteHue: 0.085
    // playhead: a radar sweep in the console's blue-gray, a long afterglow
    playheadColor: "#d9e0e3"
    playheadTailColor: "#bbc6cb"
    playheadTailSteps: 3
    playheadTailOpacity: 0.45
    playheadTailCurve: 2.2
    noteFrame: "#ffe0c0"
    selectionFill: "#30bbc6cb"
    selectionFrame: "#bbc6cb"
    ccBar: "#5c4a8c"
    ccBarCurrent: "#7e5edb"
    buttonOn: "#ffb366"        // peach: lit
    buttonOnText: "#000000"
    buttonRecord: "#a84a45"
    widgetBackground: "#0d0c10"
    widgetLine: "#fe972c"
    widgetFill: "#40fe972c"    // 25 % orange: a bright line on a dark display
    widgetBar: "#7e5edb"       // violet: zynwidgets' lit selectors (accent "bar"), spectrum bars
    widgetPeak: "#bbc6cb"
    widgetZero: "#5b5866"
    widgetMeterLow: "#99ccff"
    widgetMeterMid: "#e5af46"
    widgetMeterHigh: "#cf6660"
    widgetLoop: "#99ccff"
    widgetCrop: "#e5af46"
    widgetCursor: "#cf6660"
    widgetGrid: "#24222c"
    widgetWave: "#bbc6cb"
    widgetOutside: "#16151b"
    frameActive: "#bbc6cb"
    radius: 0
    panelRadius: 14
    pillButtons: true
    keyRadius: 0.25
    keyFilled: true
    // Keys by function (zynthian_gui_touchkeypad_v5's indices): modes in orange / peach steps
    // (OPT MIX CTRL PAD METRO ZS3), ALT mauve, the arrows blue-gray, SEL sky blue, BACK coral;
    // transport REC coral, STOP amber, PLAY sky blue; F1-F4 lilac / lavender
    keyGroupFills: ({ 0: "#fe972c", 1: "#ffb366", 2: "#ffb366", 3: "#ffb366", 4: "#9a72a0",
                      5: "#fe972c", 6: "#fe972c", 7: "#b08bb2", 8: "#cf6660", 9: "#e5af46",
                      10: "#99ccff", 11: "#a48ae6", 12: "#cf6660", 13: "#bbc6cb", 14: "#99ccff",
                      15: "#b08bb2", 16: "#bbc6cb", 17: "#bbc6cb", 18: "#bbc6cb", 19: "#a48ae6" })
    elbow: true
    elbowBar: 14
    elbowColor: "#9a72a0"
    // The frame by screen family: chain control / presets / engines orange, mixer and launcher
    // blue-gray, sequencer violet, menus mauve; MIDI learn sky blue (chain) / amber (global), pulsing
    elbowColors: ({ control: "#fe972c", mixer: "#bbc6cb", sequencer: "#7e5edb", menu: "#9a72a0",
                    learnChain: "#99ccff", learnGlobal: "#e5af46" })
    elbowBlocks: true
    touchColumnKeys: [{ label: "MIX", cuia: "screen_mixer", color: "#bbc6cb" },
                      { label: "PADS", cuia: "screen_zynpad", color: "#ffb366" },
                      { label: "CTRL", cuia: "chain_control", color: "#fe972c" },
                      { label: "SEQ", cuia: "screen_pattern_editor", color: "#a48ae6" },
                      { label: "MENU", cuia: "main_menu", color: "#b08bb2" },
                      { label: "BACK", cuia: "back", color: "#cf6660" }]
    elbowBlockColors: ["#b08bb2", "#8e6790"]
    // The arm's segments: the long one in the frame's colour (tempo on the mixer / launcher),
    // MIDI activity violet, CPU amber (coral on xruns), recording coral (dim when idle)
    barColors: ["#bbc6cb", "#7e5edb", "#e5af46", "#cf6660"]
    barStatus: true
    cpuColors: ["#99ccff", "#e5af46", "#cf6660"]
    // Antonio (Vernon Adams, SIL OFL 1.1, fonts/Antonio): tall and narrow, the free face closest
    // to the LCARS type
    fontFamily: "Antonio"
    textFamily: "Antonio"
    fontWeight: Font.DemiBold
    caps: true
    letterSpacing: 0.6
    fontScale: 1.2
    motion: true
    minLabelPx: 10
    // Chain control's grid: pill headers filled in the sections' colours (the keys' palette)
    controlGridHeaderFilled: true
    controlGridColors: ["#fe972c", "#bbc6cb", "#8e6790", "#7e5edb", "#e5af46", "#b08bb2"]
    controlGridGap: 4
    // A single-processor chain's voices apart: orange, then peach, lilac, lavender
    controlGridGroupColors: ["#ffb366", "#b08bb2", "#a48ae6", "#fe972c"]
    // The encoders' cell: a blue-gray frame and cap; page headers numbered
    controlGridCurrent: "#bbc6cb"
    controlGridCurrentWidth: 2
    controlGridCurrentCap: 6
    controlGridPageTag: "number"
    // Values large and pale (the number read on stage), names on one line
    controlCellValueScale: 1.3
    controlCellNameLines: 1
    // The 4-encoder controller column narrower than classic's (0.3): the content gets the width
    controllerColumn: 0.24
    controllerEmptyOpen: true
    controllerNameMinSize: 12
    // Lists: rows apart (no scalloped edge), section headers as LCARS bars
    listSpacing: 3
    separatorStyle: "bar"
    infoBracket: "#bbc6cb"
    // Launcher pads: dark plates, the play states in the console's colours (playing sky blue,
    // starting amber, stopping coral), texts orange; the user's group colours stay
    launcherColors: ({ "#505050": "#0d0c10", "#707070": "#24222c", "#a0a0a0": "#5b5866",
                       "#ffbb00": "#e5af46", "#00ff00": "#99ccff", "#ff0000": "#cf6660",
                       "#e0e0e0": "#9aa4a9", "#ffffff": "#fe972c" })
    launcherPadRadius: 6
    // The launcher groups in the console's colours (Tk's order: group 1 blue, 2 yellow, ...
    // mapped to their nearest LCARS family); other user colours tamed: saturation and lightness
    // capped. Idle pads darker plates, the playing ones lit
    //  blue, yellow, magenta, lime, orange, deep purple, hot pink, cyan,
    //  grey, light brown, turquoise, pink, light purple, green-blue, teal, light orange
    launcherGroupColors: ["#9999ff", "#ffcc66", "#cc99cc", "#99ccff", "#ff9900", "#9977cc", "#cc6699", "#88bbdd",
                          "#bbc6cb", "#ccaa77", "#77aabb", "#dd8888", "#bbaaee", "#66aacc", "#6688aa", "#ffcc99"]
    maxSaturation: 0.6
    maxLightness: 0.68
    launcherPadDim: 0.65
    // The on-screen keyboard opaque, its OK key blue-gray with black text
    keyboardBackground: "#000000"
    keyboardHighlight: "#bbc6cb"
    keyboardHighlightText: "#000000"
    // Pattern editor: keys as plates in the console's colours, the velocity bar in the line colour
    patternKeyWhite: "#24222c"
    patternKeyBlack: "#000000"
    patternKeyWhiteText: "#fe972c"
    patternKeyBlackText: "#9aa4a9"
    velocityBar: "#fe972c"
    patternRuler: "#0d0c10"
    patternRulerText: "#9aa4a9"
    ccLaneText: "#9aa4a9"
}
