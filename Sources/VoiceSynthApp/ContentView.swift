import SwiftUI
import VoiceSynthCore

struct ContentView: View {
    enum Section: Hashable { case line(UUID), voices, gameAudio, lips, sharing }

    @Environment(AppModel.self) private var model
    /// The library screen being shown; nil while editing a line.
    @ViewState private var tool: Section?
    @ViewState private var cloning = false

    private var selection: Binding<Section?> {
        Binding(
            get: { tool ?? model.selectedLineID.map { .line($0) } },
            set: { new in
                switch new {
                case .line(let id): tool = nil; model.selectedLineID = id
                case nil: break
                default: tool = new
                }
            })
    }

    private var errorShown: Binding<Bool> {
        Binding(get: { model.errorMessage != nil }, set: { if !$0 { model.errorMessage = nil } })
    }

    var body: some View {
        NavigationSplitView {
            List(selection: selection) {
                SwiftUI.Section("Lines") {
                    ForEach(model.project.lines) { line in
                        LineRow(line: line)
                            .tag(Section.line(line.id))
                            .contextMenu { Button("Delete Line", role: .destructive) { model.deleteLine(line.id) } }
                    }
                }
                SwiftUI.Section("Library") {
                    Label("Voices", systemImage: "person.wave.2").tag(Section.voices)
                    Label("Game Audio", systemImage: "square.grid.2x2").tag(Section.gameAudio)
                    Label("Lip Studio", systemImage: "mouth").tag(Section.lips)
                    Label("Sharing", systemImage: "network").tag(Section.sharing)
                }
            }
            .navigationSplitViewColumnWidth(min: 200, ideal: 240)
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 0) {
                    Button { cloning = true } label: {
                        Label("Clone a Voice", systemImage: "person.badge.plus").frame(maxWidth: .infinity)
                    }
                    .controlSize(.large)
                    .disabled(model.health == nil)
                    .padding(.horizontal, 12)
                    EngineStatusView()
                }
            }
            .toolbar {
                ToolbarItem {
                    Button { tool = nil; model.addLine() } label: { Label("New Line", systemImage: "plus") }
                        .help("Add a line of dialogue")
                }
            }
        } detail: {
            if tool == .voices {
                VoicesView()
            } else if tool == .gameAudio {
                GameAudioView()
            } else if tool == .lips {
                LipStudioView()
            } else if tool == .sharing {
                SharingView()
            } else if let id = model.selectedLineID, model.selectedLine != nil {
                LineView(lineID: id).id(id)
            } else {
                ContentUnavailableView {
                    Label("No line selected", systemImage: "text.bubble")
                } description: {
                    Text("Each line becomes one voice file.")
                } actions: {
                    Button("New Line") { model.addLine() }
                }
            }
        }
        .sheet(isPresented: $cloning, onDismiss: { if !model.profiles.isEmpty { tool = .voices } }) { NewVoiceSheet() }
        .alert("Something went wrong", isPresented: errorShown) {
            Button("OK") { model.errorMessage = nil }
        } message: {
            Text(model.errorMessage ?? "")
        }
    }
}

private struct LineRow: View {
    @Environment(AppModel.self) private var model
    let line: DialogueLine

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(line.name).lineLimit(1)
                Text(model.voice(line.voiceID)?.label ?? line.voiceID)
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer()
            if line.segments.contains(where: { model.busySegments.contains($0.id) }) {
                ProgressView().controlSize(.small)
            } else if line.isReady {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green).accessibilityLabel("Ready")
            }
        }
    }
}

private struct EngineStatusView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            switch model.engineState {
            case .stopped:
                status("Engine stopped", .gray)
                Button("Start Engine") { Task { await model.startEngine() } }
            case .starting:
                status("Starting engine\u{2026}", .yellow)
            case .ready(let health):
                if health.demo { status("Demo engine: beeps, not speech", .orange) }
                else if !health.caramel { status("Caramel-2 isn't installed. Run scripts/setup.sh", .orange) }
                else { status(model.activity ?? "Engine ready", .green) }
            case .failed(let why):
                status(why, .red)
                Button("Try Again") { Task { await model.startEngine() } }
            }
        }
        .font(.caption)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
    }

    private func status(_ text: String, _ color: Color) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Circle().fill(color).frame(width: 7, height: 7)
            Text(text).foregroundStyle(.secondary).textSelection(.enabled)
            if model.activity != nil { ProgressView().controlSize(.mini) }
        }
    }
}
