// The theme playground's selector screen (zynqt.screens.base.SelectorScreen) for SelectorScreen.qml:
// a list of entries by `name` (chain control's menus: chain_options, midi_in, audio_out, ...), the
// first selectable entry current. Taps select (activate does nothing else).
import QtQuick

QtObject {
    id: s

    property string name: "chain_options"
    property string chainName: "Chain"

    readonly property var menus: ({
        chain_options: ["> PROCESSORS", "Add MIDI-FX processor", "Add Audio-FX processor", "Remove all Audio-FX",
                        "Clean MIDI Learn", "> MANAGE", "Move chain", "Chain controller pages...", "Rename chain",
                        "Export chain as snapshot...", "Remove chain"],
        midi_in: ["> MIDI DEVICES", "☒ USB MIDI keyboard", "☐ Network MIDI", "☒ Touch keypad",
                  "☐ Sequencer", "> CHANNEL", "MIDI channel: 10", "Note range & transpose"],
        midi_out: ["☒ Chain 1", "☐ Chain 2", "☐ USB MIDI out"],
        audio_in: ["☒ Input 1", "☒ Input 2", "☐ Input 3", "☐ Input 4"],
        processor_options: ["> MANAGE THIS PROCESSOR", "Presets", "\u2610 Bypass", "Move", "Replace", "Remove",
                            "Randomize parameters", "Clean MIDI-learn", "Info", "> ADD TO CHAIN",
                            "Insert MIDI Processor", "Insert Audio Processor"],
        audio_out: ["☒ Main mixbus", "☐ Chain 2 (x42 EQ)", "☐ Chain 5 (Dragonfly Room)",
                    "> SYSTEM", "☐ Output 1+2", "☐ Output 3+4", "☐ Headphones"]
    })
    readonly property var titles: ({ chain_options: "Chain Options", processor_options: "Processor Options", midi_in: "MIDI Input", midi_out: "MIDI Output",
                                     audio_in: "Audio Input", audio_out: "Audio Output" })
    readonly property string title: chainName + "/" + (titles[name] || name)
    readonly property string screenName: name
    readonly property string viewKind: "list"
    property ListModel entryModel: ListModel { }
    property int index: 1
    readonly property var categories: []
    readonly property int categoryIndex: 0
    readonly property var knobHints: []
    readonly property string statusLine: ""
    readonly property string currentInfo: "What the entry does (the info pane)."
    readonly property string currentIcon: ""
    readonly property int currentQuality: 0
    readonly property int currentComplexity: 0
    readonly property int sectionIndex: -1
    readonly property int gridColumns: 0
    readonly property bool selectorShown: false
    readonly property string selectorCaption: ""
    readonly property int selectorValue: 0
    readonly property int selectorMax: 0
    readonly property bool selectorTiny: false
    function activate(i) { index = i }
    function setCategory(i) { }
    function setFlatPresetList(v) { }
    function setGridLayout(v) { }

    function fill() {
        entryModel.clear()
        const e = menus[name] || []
        for (const t of e)
            entryModel.append({ title: t, separator: t.startsWith("> "), entryEnabled: true, icon: "" })
        index = e.length > 1 && e[0].startsWith("> ") ? 1 : 0
    }
    onNameChanged: fill()
    Component.onCompleted: fill()
}
