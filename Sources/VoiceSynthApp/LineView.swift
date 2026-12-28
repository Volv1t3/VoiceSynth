import AppKit
import SwiftUI
import VoiceSynthCore

/// Script on top, the segments it breaks into below.
struct LineView: View {
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    let lineID: UUID
    @ViewState private var proxy = EditorProxy()

    var body: some View {
        // The line can disappear while the view is still on screen (Delete Line).
        if let line = model.project.lines.first(where: { $0.id == lineID }) {
            VSplitView {
                VStack(spacing: 0) {
                    header(line)
                    Divider()
                    ExpressionToolbar(proxy: proxy)
                    Divider()
                    ScriptEditor(text: bind(\.script, line.script), proxy: proxy)
                    ScriptFooter(line: line)
                }
                .frame(maxWidth: .infinity, minHeight: 240, idealHeight: 320)
                SegmentList(line: line).frame(maxWidth: .infinity, minHeight: 200)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .navigationTitle(line.name)
            .toolbar { actions(line) }
        }
    }

    private func bind<V>(_ path: WritableKeyPath<DialogueLine, V>, _ value: V) -> Binding<V> {
        Binding(get: { model.project.lines.first { $0.id == lineID }?[keyPath: path] ?? value },
                set: { new in model.updateLine(lineID) { $0[keyPath: path] = new } })
    }

    private func header(_ line: DialogueLine) -> some View {
        HStack(spacing: 16) {
            TextField("File name", text: bind(\.name, line.name))
                .textFieldStyle(.roundedBorder)
                .frame(minWidth: 100, maxWidth: .infinity)
                .help("Also the name of the exported WAV file")
            Picker("Voice", selection: bind(\.voiceID, line.voiceID)) {
                ForEach(model.voices) { Text($0.label).tag($0.id) }
                if model.voice(line.voiceID) == nil { Text("\(line.voiceID) (missing)").tag(line.voiceID) }
            }
            .frame(maxWidth: 300)
            Picker("Base tone", selection: bind(\.tone, line.tone)) {
                ForEach(Tone.allCases) { Text($0.label).tag($0) }
            }
            .frame(maxWidth: 180)
        }
        .padding(12)
    }

    @ToolbarContentBuilder
    private func actions(_ line: DialogueLine) -> some ToolbarContent {
        ToolbarItemGroup(placement: .primaryAction) {
            Button { model.breakDown(lineID) } label: { Label("Break Down", systemImage: "scissors") }
                .keyboardShortcut("b", modifiers: [.command, .shift])
                .help("Split the script into short generations with pauses between them")
                .disabled(line.script.isEmpty)
            Button { Task { await model.generateLine(lineID) } } label: { Label("Generate", systemImage: "waveform") }
                .keyboardShortcut(.return)
                .help("Generate every segment that is new or changed")
                .disabled(line.segments.isEmpty || line.isReady || model.health == nil)
            Button { preview() } label: { Label("Play Line", systemImage: "play.fill") }
                .help("Play the whole line with its pauses")
                .disabled(!line.isReady)
            Menu {
                ForEach(ExportFormat.allCases) { format in
                    Button("This Line: \(format.label)") { export(line, format) }.disabled(!line.isReady)
                }
                Divider()
                ForEach(ExportFormat.allCases) { format in
                    Button("All Finished Lines: \(format.label)") { exportAll(format) }
                }
            } label: { Label("Export", systemImage: "square.and.arrow.up") }
        }
    }

    private func preview() {
        Task { if let url = await model.render(lineID) { player.play(url.path) } }
    }

    private func export(_ line: DialogueLine, _ format: ExportFormat) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.wav]
        panel.nameFieldStringValue = AppModel.fileName(line.name) + ".wav"
        panel.directoryURL = model.audioFolder
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { if let file = await model.render(line.id, to: url, format: format) { NSWorkspace.shared.activateFileViewerSelecting([file]) } }
    }

    private func exportAll(_ format: ExportFormat) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Export Here"
        panel.directoryURL = model.audioFolder
        panel.message = "Files with the same names will be replaced."
        guard panel.runModal() == .OK, let folder = panel.url else { return }
        Task { if await model.exportAll(to: folder, format: format) > 0 { NSWorkspace.shared.open(folder) } }
    }
}

/// The formatting bar. It only offers things the models actually respond to.
struct ExpressionToolbar: View {
    let proxy: EditorProxy
    @ViewState private var exactPause = 750

    var body: some View {
        // Scrolls sideways in a narrow window instead of squashing the buttons.
        ScrollView(.horizontal, showsIndicators: false) {
        HStack(spacing: 14) {
            Menu {
                ForEach(Tone.allCases) { tone in
                    Button(tone.label) { proxy.wrap("[tone:\(tone.rawValue)]", "[/tone]") }
                }
            } label: { Label("Tone", systemImage: "theatermasks") }
                .help("Give the selected text its own tone. It becomes a separate generation.")

            Divider().frame(height: 18)

            HStack(spacing: 4) {
                Text("Breath").foregroundStyle(.secondary)
                Button("Short") { proxy.insert(PauseHint.short.tag) }
                Button("Medium") { proxy.insert(PauseHint.medium.tag) }
                Button("Long") { proxy.insert(PauseHint.long.tag) }
            }
            .help("A pause performed by the voice. The length is approximate.")

            Divider().frame(height: 18)

            HStack(spacing: 4) {
                TextField("ms", value: $exactPause, format: .number.grouping(.never))
                    .textFieldStyle(.roundedBorder).frame(width: 58)
                Text("ms").foregroundStyle(.secondary)
                Button("Exact Pause") { proxy.insert("[pause \(min(max(exactPause, 0), 10_000))]") }
            }
            .help("Silence of exactly this length. The script splits here.")
            Button("Split Here") { proxy.insert("[break]") }
                .help("Start a new generation at this point")

            Divider().frame(height: 18)

            Menu("Hesitate") {
                Button("\u{201C}um,\u{201D}") { proxy.insert("um,") }
                Button("\u{201C}uh,\u{201D}") { proxy.insert("uh,") }
                Button("Trail off\u{2026}") { proxy.insert("...") }
                Button("Stammer on this word") { proxy.stammer() }
            }
            .help("Caramel performs hesitations that are written out")
        }
        .controlSize(.small)
        .fixedSize()
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

private struct ScriptFooter: View {
    let line: DialogueLine

    var body: some View {
        let issues = ScriptMarkup.parse(line.script).issues
        HStack(spacing: 8) {
            if let first = issues.first {
                Label(first.message, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                if issues.count > 1 { Text("+\(issues.count - 1) more").foregroundStyle(.secondary) }
            }
            Spacer()
            if !line.segments.isEmpty {
                Text("\(line.segments.count) segments, about \(line.estimatedSeconds, format: .number.precision(.fractionLength(1))) s")
                    .foregroundStyle(.secondary)
            }
        }
        .font(.caption)
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }
}
