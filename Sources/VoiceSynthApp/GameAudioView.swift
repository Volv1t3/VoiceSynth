import AppKit
import SwiftUI
import VoiceSynthCore

/// A gallery of the voice files extracted from a game.
struct GameAudioView: View {
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    @ViewState private var libraries: [String] = []
    @ViewState private var root = ""
    @ViewState private var query = ""
    @ViewState private var voiceType = ""
    @ViewState private var offset = 0
    @ViewState private var page: GamePage?
    @ViewState private var picked: Set<String> = []
    @ViewState private var opened: (title: String, inspection: Inspection)?
    @ViewState private var loading = false
    @ViewState private var cloning: CloneRequest?

    private struct Search: Equatable { var root, query, voiceType: String; var offset: Int }

    var body: some View {
        VStack(spacing: 12) {
            if libraries.isEmpty {
                ContentUnavailableView {
                    Label("No game audio yet", systemImage: "square.grid.2x2")
                } description: {
                    Text("Choose a folder of extracted assets, such as a game's Sound/Voice folder. .fuz, .xwm and .wav files are listed.")
                } actions: {
                    Button("Add Folder\u{2026}") { addFolder() }.disabled(model.health == nil)
                }
            } else {
                filters
                if let opened { LipPreview(title: opened.title, inspection: opened.inspection) }
                gallery
                footer
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle("Game Audio")
        .toolbar { Button { addFolder() } label: { Label("Add Folder", systemImage: "folder.badge.plus") } }
        .task(id: model.health != nil) {
            guard model.health != nil, let settings = await model.toolSettings() else { return }
            libraries = settings.libraries
            if !libraries.contains(root) { root = libraries.first ?? "" }
        }
        .task(id: Search(root: root, query: query, voiceType: voiceType, offset: offset)) {
            try? await Task.sleep(nanoseconds: 250_000_000) // wait for typing to stop
            if !Task.isCancelled { await load() }
        }
        .sheet(item: $cloning) { request in
            NewVoiceSheet(files: request.files, suggestedName: request.name, suggestedSource: request.source)
        }
    }

    private var filters: some View {
        HStack {
            Picker("Library", selection: Binding(get: { root }, set: { root = $0; voiceType = ""; offset = 0; picked = [] })) {
                ForEach(libraries, id: \.self) { Text(($0 as NSString).lastPathComponent).tag($0) }
            }
            .labelsHidden().frame(maxWidth: 180).help(root)
            TextField("Search names and folders", text: Binding(get: { query }, set: { query = $0; offset = 0 }))
                .textFieldStyle(.roundedBorder)
            Picker("Voice type", selection: Binding(get: { voiceType }, set: { voiceType = $0; offset = 0 })) {
                Text("All voice types").tag("")
                ForEach(page?.voiceTypes ?? [], id: \.name) { Text("\($0.name.isEmpty ? "(top folder)" : $0.name) (\($0.count))").tag($0.name) }
            }
            .labelsHidden().frame(maxWidth: 220)
            Button { Task { await load(refresh: true) } } label: { Image(systemName: "arrow.clockwise") }
                .help("Read the folder again")
            Button(role: .destructive) { removeFolder() } label: { Image(systemName: "folder.badge.minus") }
                .help("Stop listing this folder. No files are deleted.")
        }
    }

    private var gallery: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 210), spacing: 8)], spacing: 8) {
                ForEach(page?.files ?? []) { file in tile(file) }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .overlay {
            if loading { ProgressView("Reading the folder\u{2026}") }
            else if page?.files.isEmpty == true { ContentUnavailableView.search }
        }
    }

    private func tile(_ file: GameFile) -> some View {
        let full = (root as NSString).appendingPathComponent(file.path)
        return HStack(spacing: 8) {
            Toggle("Use \(file.name)", isOn: Binding(
                get: { picked.contains(full) },
                set: { if $0 { picked.insert(full) } else { picked.remove(full) } }))
                .labelsHidden()
            Button { open(file, at: full) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(file.name).lineLimit(1).truncationMode(.middle)
                    Text(file.voiceType).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(file.path)
        }
        .card()
        .contextMenu {
            Button("Clone the Voice \(file.voiceType.isEmpty ? "(top folder)" : file.voiceType)\u{2026}") { cloneVoice(file.voiceType) }
            Button("Send This Clip to Voice Cloning\u{2026}") { cloning = CloneRequest(files: [URL(fileURLWithPath: full)]) }
            Divider()
            Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: full)]) }
        }
    }

    private var footer: some View {
        HStack {
            Button("Previous") { offset = max(0, offset - 120) }.disabled(offset == 0)
            Button("Next") { offset += 120 }.disabled(offset + (page?.files.count ?? 0) >= (page?.total ?? 0))
            if let page { Text("\(page.total) matching of \(page.indexed) files").font(.caption).foregroundStyle(.secondary) }
            Spacer()
            if !picked.isEmpty { Button("Clear") { picked = [] } }
            Button("Clone Voice From \(picked.count) Selected") {
                cloning = CloneRequest(files: picked.sorted().map { URL(fileURLWithPath: $0) })
            }
            .disabled(picked.isEmpty)
        }
    }

    private func load(refresh: Bool = false) async {
        guard !root.isEmpty, model.health != nil else { return }
        loading = page == nil || refresh
        page = await model.gameFiles(root: root, query: query, voiceType: voiceType, offset: offset, refresh: refresh)
        loading = false
    }

    private func open(_ file: GameFile, at full: String) {
        Task {
            guard let inspection = await model.inspect(path: full) else { return }
            opened = (file.path, inspection)
            player.play(inspection.audio)
        }
    }

    private func cloneVoice(_ voiceType: String) {
        Task {
            guard let voice = await model.gameVoiceClips(root: root, voiceType: voiceType) else { return }
            cloning = CloneRequest(files: voice.clips.map { URL(fileURLWithPath: $0.file) }, name: voiceType,
                                   source: "Game voice \(voiceType) from \((root as NSString).lastPathComponent)")
        }
    }

    private func addFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Add Folder"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        loading = true
        Task {
            if let settings = await model.addLibrary(url.path) {
                libraries = settings.libraries
                root = url.path
                voiceType = ""; offset = 0
                await load()
            }
            loading = false
        }
    }

    private func removeFolder() {
        Task {
            guard let settings = await model.removeLibrary(root) else { return }
            libraries = settings.libraries
            root = libraries.first ?? ""
            page = nil; opened = nil; picked = []
        }
    }
}
