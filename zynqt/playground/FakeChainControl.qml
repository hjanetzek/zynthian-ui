// The theme playground's chain control (zyn.chainControl, zynqt/screens/control.py) for
// ChainControlScreen.qml without zynthian: fake chains (the playground's chain count, the current
// chain's processors), the side chain's nodes, the page list and four controllers (v5 layout), the
// Grid layout's model (gridPagesModel: groups, slots, page tabs, cells) and the chain switching
// the side pane does (chains, chainStep, selectChain). The values are made up but stable.
import QtQuick

QtObject {
    id: cc

    // From the playground's sidebar
    property int chainCount: 9          // chains besides Main
    property int midiOnly: 0            // the last chains MIDI only
    property int items: 3               // processors in the current chain (a synth and effects)
    property string controlLayout: "v5" // v5, grid, grid4x2
    property bool selectMode: true
    property int activeChain: 0         // index in chains
    property bool longNames: false
    // the synth (the chain's first processor) has a third-party widget (the widget shim's
    // TkWidgetView: FakeTkWidgetArea.qml stands in for its QML)
    property bool widget: false
    property bool widgetCollapsed: false   // (--prop fakeCc.widgetCollapsed=true)

    signal gridWidgetPoke(string name, string value)
    // selectChain: the playground sets activeChain (its parameter ccChain) from this
    signal chainSelected(int index)

    readonly property var engines: ["eDrumSynth", "ZynAddSubFX", "Pianoteq", "setBfree", "FluidSynth", "Surge XT",
                                    "Dexed", "OB-Xd", "Vitalium", "Helm", "JV-880", "Sfizz"]
    readonly property var effects: ["Mixer", "Dragonfly Room", "x42 EQ", "Calf Compressor", "TAP Chorus",
                                    "Guitarix", "ZamDelay", "Calf Reverb"]
    readonly property var midiTools: ["Arpeggiator", "Chord", "Velocity"]

    // The chains in zynthian's order (Main last): name, chan (from 1, 0 none), midi, audio
    readonly property var chains: {
        const out = []
        for (let i = 0; i < chainCount; i++) {
            const midiOnlyChain = i >= chainCount - midiOnly
            const eng = midiOnlyChain ? "MIDI " + (i + 1) : engines[i % engines.length]
            out.push({ name: (longNames ? "A long chain name " : "") + eng, chan: i < 16 ? i + 1 : 0,
                       midi: true, audio: !midiOnlyChain, current: i === activeChain, colorIndex: i })
        }
        out.push({ name: "Main", chan: 0, midi: false, audio: true, current: activeChain === chainCount,
                   colorIndex: chainCount })
        return out
    }
    readonly property var chain: chains[Math.max(0, Math.min(activeChain, chains.length - 1))]
    readonly property bool isChain: true
    readonly property bool isMidi: chain.midi
    readonly property bool isAudio: chain.audio

    // The current chain's processors: name, kind (midi, synth, audio)
    readonly property var processors: {
        const out = []
        if (!chain.audio) {
            out.push({ name: midiTools[activeChain % midiTools.length], kind: "midi", type: "MIDI Tool" })
            return out
        }
        if (chain.midi)
            out.push({ name: engines[activeChain % engines.length], kind: "synth", type: "MIDI Synth" })
        const nfx = Math.max(0, items - out.length)
        for (let i = 0; i < nfx; i++)
            out.push({ name: effects[i % effects.length], kind: "audio", type: "Audio Effect" })
        return out
    }
    property int processor: 0

    // The side chain (zynthian_side_chain): title, kind, link, bypassed, isProcessor, proc
    readonly property var chainNodes: {
        const n = []
        n.push({ title: "Chain Options" + (longNames ? "\n" + chain.name : ""), kind: "other", link: "",
                 bypassed: false, isProcessor: false, proc: -1, screen: "chain_options" })
        if (chain.midi)
            n.push({ title: "MIDI Input\nCH#" + (chain.chan < 10 ? "0" : "") + chain.chan, kind: "midi", link: "half",
                     bypassed: false, isProcessor: false, proc: -1, screen: "midi_in" })
        for (let i = 0; i < processors.length; i++) {
            const p = processors[i]
            n.push({ title: p.name, kind: p.kind, link: "half", bypassed: i === 2, isProcessor: true, proc: i,
                     screen: "" })
        }
        if (!chain.audio)
            n.push({ title: "MIDI Output", kind: "midi", link: "", bypassed: false, isProcessor: false, proc: -1,
                     screen: "midi_out" })
        else
            n.push({ title: "Audio Output", kind: "audio", link: "", bypassed: false, isProcessor: false, proc: -1,
                     screen: "audio_out" })
        for (let i = 0; i < n.length - 1; i++)
            if (n[i].link === "half")
                n[i].link = "full"
        return n
    }
    readonly property int chainNode: {
        for (let i = 0; i < chainNodes.length; i++)
            if (chainNodes[i].proc === processor)
                return i
        return -1
    }
    // The screen a node opened last (the playground shows it in its label)
    property string openedScreen: ""

    // The control pane's menus (zynqt.layout.PANE_SCREENS); a menu open in it: openedScreen
    readonly property var paneScreens: ["chain_options", "processor_options", "midi_in", "midi_out", "audio_in", "audio_out"]
    readonly property bool paneOpen: paneScreens.indexOf(openedScreen) >= 0
    function closePane() {
        const was = paneOpen
        if (was)
            openedScreen = ""
        return was
    }

    // As control.py's nodeTapped with ui.openChainScreen in the daw layout
    function nodeTapped(i) {
        const node = chainNodes[i]
        if (!node)
            return
        if (node.isProcessor) {
            if (closePane() && node.proc === processor)
                return
            if (node.proc === processor)
                openedScreen = "processor_options"
            else
                processor = node.proc
        } else {
            openedScreen = openedScreen === node.screen ? "" : node.screen
        }
    }
    // the daw layout: a processor's options in the control pane
    function nodeLongPressed(i) {
        const node = chainNodes[i]
        if (!node || !node.isProcessor)
            return
        if (node.proc !== processor) {
            closePane()
            processor = node.proc
        }
        openedScreen = "processor_options"
    }

    // The side pane's chain switching (control.py: chains, chainStep, selectChain)
    function chainStep(step) { selectChain(Math.max(0, Math.min(chains.length - 1, activeChain + step))) }
    function selectChain(i) {
        if (i < 0 || i >= chains.length)
            return
        closePane()
        if (i === activeChain)
            return
        chainSelected(i)
        processor = 0
        page = 1
    }

    // ---- v5 layout: the page list and four controllers ----
    readonly property bool gridLayout: false
    readonly property bool gridPagesLayout: controlLayout === "grid" || controlLayout === "grid4x2"
    readonly property bool gridShown: controlLayout !== "v5"
    readonly property bool sidebarShown: true
    // The widget shim (uniwidgets' TkWidgetView): the synth's widget over the content area
    // (placement overlay), collapsed: the controllers
    readonly property bool hasWidget: widget && processors.length > 0 && processors[0].kind === "synth" && processor === 0
    // a Qt widget on the page instead (the filter: control.py's FilterView), playground ccQtWidget
    property bool qtWidget: false
    readonly property string widgetType: hasWidget ? "tk" : qtWidget ? "filter" : ""
    readonly property QtObject filterView: QtObject {
        property real w: 400
        property real h: 200
        property real cutoff: 0.55
        property real resonance: 0.5
        readonly property var gridY: [0.2, 0.4, 0.6, 0.8].map((f) => Math.round(10 + f * (h - 20)))
        readonly property var shape: {
            // a low pass with a resonance peak at the cutoff
            const pts = [], n = 64
            for (let i = 0; i <= n; i++) {
                const x = i / n, d = (x - cutoff) / 0.08
                const g = x < cutoff ? 0.35 - resonance * 0.3 * Math.exp(-d * d) : 0.35 + (x - cutoff) * 2.2
                pts.push(Qt.point(10 + x * (w - 20), Math.min(h - 10, 10 + g * (h - 20))))
            }
            pts.push(Qt.point(w - 10, h - 10), Qt.point(10, h - 10))
            return pts
        }
        property real px: 0
        property real py: 0
        function setSize(a, b) { w = a; h = b }
        function press(x, y) { px = x; py = y }
        function drag(x, y) {
            cutoff = Math.max(0.05, Math.min(0.95, cutoff + (x - px) / w)); px = x
            resonance = Math.max(0, Math.min(1, resonance - (y - py) / h)); py = y
        }
        function release() { }
    }
    readonly property var tkView: fakeTkView   // (the shim: constant, its active says whether it shows)
    readonly property QtObject fakeTkView: QtObject {
        readonly property bool active: cc.hasWidget
        readonly property bool collapsed: cc.widgetCollapsed
        readonly property bool hideOnSelect: false
        readonly property string placement: ""
        readonly property url qmlUrl: Qt.resolvedUrl("FakeTkWidgetArea.qml")
        readonly property string title: cc.processors.length ? cc.processors[0].name : ""
        function toggleCollapsed() { cc.widgetCollapsed = !cc.widgetCollapsed }
    }
    // The top bar's text (Tk's select path) and view button (ChainControl.view_button)
    readonly property string selectPath: (chain.chan || "") + "#" + (processors.length ? processors[Math.min(processor, processors.length - 1)].name : chain.name) + " > Kits/10 Preset"
    // the chain pane's toggle (ChainControl.chainPaneShown / toggleChainPane; the playground keeps
    // it as its parameter ccPane: chainPaneToggled)
    property bool chainPaneShown: true
    signal chainPaneToggled(bool shown)
    function toggleChainPane() { chainPaneToggled(!chainPaneShown) }
    readonly property var paneButton: ({ id: "pane", glyph: "\uf0db", label: "", lit: chainPaneShown, toggle: true, active: true,
                                         title: chainPaneShown ? "Hide the chain pane" : "Show the chain pane" })
    readonly property var viewButtons: [paneButton].concat(viewButton.id ? [viewButton] : [])
    function triggerViewId(id) { if (id === "pane") toggleChainPane(); else triggerView() }
    readonly property var viewButton: !hasWidget ? ({})
        : fakeTkView.collapsed ? { id: "view", glyph: "\uf1fe", label: "", title: "Show widget", lit: false, toggle: false, active: true }
        : { id: "view", glyph: "\uf1de", label: "", title: "Show controllers", lit: false, toggle: false, active: true }
    function triggerView() { if (hasWidget) fakeTkView.toggleCollapsed() }
    readonly property string learnMode: ""
    readonly property string learnText: ""
    readonly property bool learnModulation: false
    function stopLearn() { }

    readonly property var pageNames: ["Main", "Envelope", "Filter", "LFO", "Effects", "Voice"]
    property ListModel pageModel: ListModel { }
    property int page: 1
    function pageTapped(i) { page = i }
    function fillPages() {
        pageModel.clear()
        for (let p = 0; p < processors.length; p++) {
            pageModel.append({ title: processors[p].name, separator: true, header: false })
            for (let i = 0; i < (p === 0 ? 4 : 2); i++)
                pageModel.append({ title: pageNames[i], separator: false, header: false })
        }
    }
    onProcessorsChanged: fillPages()
    Component.onCompleted: {
        fillPages()
        const out = []
        for (let i = 0; i < 36; i++)
            out.push(cellComponent.createObject(cc, { index: i }))
        em.cellList = out
    }

    // A controller (zynqt.screens.control.Controller)
    component FakeCtrl: QtObject {
        property int index: 0
        readonly property real fraction: ((cc.activeChain * 7 + cc.page * 3 + index * 5) % 11) / 10
        readonly property string name: ["Volume", "Cutoff", "Resonance", "Drive"][index]
        readonly property bool active: true
        readonly property string bindKind: index === 1 ? "chain" : ""
        readonly property string bindText: index === 1 ? "CC#74" : ""
        readonly property bool isPath: false
        readonly property bool isToggle: false
        readonly property bool readonly: false
        readonly property string tkValueText: String(Math.round(fraction * 127))
        readonly property real tkArcStart: 120
        readonly property real tkArcSweep: 300 * fraction
        readonly property string tkValueSample: "000"
        readonly property bool modBound: false
        readonly property real modFraction: -1
        // (as a cell: the modulation view shows it as one)
        readonly property bool valid: true
        readonly property bool enabled: true
        readonly property string kind: "integer"
        readonly property string gridName: name
        readonly property string valueText: tkValueText
        readonly property real origin: 0
        readonly property int listIndex: 0
        readonly property int listCount: 0
        function options() { }
    }
    readonly property QtObject c0: FakeCtrl { index: 0 }
    readonly property QtObject c1: FakeCtrl { index: 1 }
    readonly property QtObject c2: FakeCtrl { index: 2 }
    readonly property QtObject c3: FakeCtrl { index: 3 }

    // Modulation (chain control's ModulationView): never shown here
    readonly property QtObject modulation: QtObject {
        readonly property bool shown: false
        readonly property bool learning: false
        readonly property string learnState: ""
        readonly property bool supported: false
        readonly property bool canLearn: false
        readonly property var sources: []
        readonly property var sourceValues: []
        readonly property var bindings: []
        readonly property var bindingDepths: []
        readonly property var bindingValues: []
        readonly property int selectedBinding: -1
        readonly property var ctrl: cc.c0
        readonly property string title: ""
        readonly property string processorName: ""
        readonly property string reason: ""
        readonly property string learnSource: ""
        readonly property bool sourceMoving: false
        readonly property bool midiLearn: false
        function close() { }
        function options() { }
    }

    // ---- The Grid layouts (control_grid_pages.GridPagesModel) ----
    readonly property QtObject gridPagesModel: QtObject {
        id: em
        readonly property int columns: cc.controlLayout === "grid4x2" ? 4 : 6
        readonly property int rows: cc.controlLayout === "grid4x2" ? 2 : 6
        readonly property var groups: cc.chains.map((c, i) => ({ name: c.name, colorIndex: i, current: c.current,
                                                                 midi: c.chan }))
        readonly property var slots: cc.processors.map((p, i) => ({ name: p.name, kind: "proc",
                                                                    current: i === cc.processor, pages: 3 }))
        property int pageIndex: 0
        readonly property var pages: ["MIDI Controllers", "Bass Drum", "Bass Drum 2", "Tom", "Snare", "Cymbal"]
                                     .slice(0, cc.processor === 0 ? 6 : 2)
                                     .map((n, i) => ({ name: n, current: i === pageIndex }))
        readonly property string pageName: pages.length ? pages[Math.min(pageIndex, pages.length - 1)].name : ""
        readonly property bool pageEmpty: false
        readonly property string pageKind: "controls"
        readonly property var lanes: []
        readonly property var lanesValues: []
        readonly property int pageRows: rows
        property int activeRow: 0
        readonly property var labels: {
            const out = []
            for (let r = 0; r < rows; r++)
                out.push({ row: r, first: 0, last: columns - 1, text: pageName + " " + (["Mix", "Osc", "Amp EG", "Filter", "FM", "Noise"][r % 6]),
                           colorIndex: 1 })
            return out
        }
        readonly property var labelsActive: labels.map((l) => l.row === activeRow)
        property var cellList: Array(36).fill(null)
        readonly property int windowFirst: 0
        readonly property int windowCount: 4
        function tapGroup(i) { cc.selectChain(i) }
        function tapSlot(i) { cc.processor = i }
        function tapPage(i) { pageIndex = i }
        function tapRow(r) { activeRow = r }
        function tapLane(i) { }
    }

    // A Grid cell (control_grid_pages.CellProxy)
    component FakeCell: QtObject {
        property int index: 0
        readonly property int row: Math.floor(index / em.columns)
        readonly property int column: index % em.columns
        readonly property bool valid: row < em.rows
        readonly property bool covered: false
        readonly property int span: 1
        readonly property int rowSpan: 1
        readonly property bool isWidget: false
        readonly property var widgetFrame: null
        readonly property int colorIndex: 1
        readonly property string paletteColor: ""
        readonly property bool selected: row === em.activeRow && column < 4
        readonly property bool current: row === em.activeRow && column === 0
        readonly property int seed: (cc.activeChain * 13 + cc.processor * 7 + em.pageIndex * 5 + index * 3) % 17
        readonly property string kind: seed % 5 === 0 ? "list" : seed % 7 === 0 ? "toggle" : "integer"
        readonly property string envelope: ""
        readonly property var fractions: []
        readonly property var stageTexts: []
        readonly property bool enabled: true
        readonly property real origin: seed % 4 === 0 ? 0.5 : 0
        readonly property real fraction: seed / 16
        readonly property int listIndex: seed % 4
        readonly property int listCount: 4
        readonly property string gridName: ["Volume", "Pan", "Coarse", "Fine", "Decay", "Drive"][column % 6]
        readonly property string valueText: kind === "list" ? ["Sin", "Tri", "Saw", "Sqr"][listIndex]
                                            : kind === "toggle" ? (seed % 2 ? "On" : "Off") : String(Math.round(fraction * 127))
        readonly property bool active: true
        readonly property string bindKind: ""
        readonly property string bindText: ""
        readonly property bool modBound: false
        readonly property real modFraction: -1
        function tappedAt(dx) { em.activeRow = row }
        function nudgeAt(steps, dx) { }
        function optionsAt(dx) { }
        function touchedAt(dx) { em.activeRow = row }
        function tapped() { tappedAt(0) }
        function nudge(s) { }
        function options() { }
        function touched() { }
    }
    readonly property Component cellComponent: Component { FakeCell { } }
}
