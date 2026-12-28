import AppKit
import SwiftUI
import VoiceSynthCore

/// A gallery of the voice files extracted from a game.
struct GameAudioView: View {
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    @ViewState private var libraries: [String] = []
    @ViewState private var root = ""
    @ViewState private var output = ""
    @ViewState private var query = ""
    @ViewState private var voiceType = ""
    @ViewState private var offset = 0
    @ViewState private var page: GamePage?
    @ViewState private var picked: Set<String> = []
    @ViewState private var opened: (title: String, inspection: Inspection)?
    @ViewState private var loading = false
    @ViewState private var cloning: CloneRequest?

    private struct Search: Equatable { var root, query, voiceType: String; var offset, revision: Int }
    private struct Loaded: Equatable { var ready: Bool; var revision: Int }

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
        .task(id: Loaded(ready: model.health != nil, revision: model.libraryRevision)) {
            guard model.health != nil, let settings = await model.toolSettings() else { return }
            libraries = settings.libraries
            output = settings.output
            if !libraries.contains(root) { root = libraries.first ?? ""; voiceType = ""; offset = 0; picked = [] }
        }
        .task(id: Search(root: root, query: query, voiceType: voiceType, offset: offset, revision: model.libraryRevision)) {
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
                ForEach(libraries, id: \.self) { Text(model.libraryName($0, output: output)).tag($0) }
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
                .disabled(root == output || root.hasPrefix("peer://"))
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
        HStack(spacing: 8) {
            Toggle("Use \(file.name)", isOn: Binding(
                get: { picked.contains(file.path) },
                set: { if $0 { picked.insert(file.path) } else { picked.remove(file.path) } }))
                .labelsHidden()
            Button { open(file) } label: {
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
            Button("Send This Clip to Voice Cloning\u{2026}") { clone([file.path]) }
            Divider()
            Button("Show in Finder") {
                Task {
                    let urls = await local([file.path])
                    if !urls.isEmpty { NSWorkspace.shared.activateFileViewerSelecting(urls) }
                }
            }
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
                clone(picked.sorted())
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

    /// The engine finds each file, wherever its library lives.
    private func local(_ paths: [String]) async -> [URL] {
        var urls: [URL] = []
        for path in paths {
            guard let file = await model.libraryFile(root: root, path: path) else { return [] }
            urls.append(URL(fileURLWithPath: file))
        }
        return urls
    }

    private func clone(_ paths: [String]) {
        Task {
            let urls = await local(paths)
            if !urls.isEmpty { cloning = CloneRequest(files: urls) }
        }
    }

    private func open(_ file: GameFile) {
        Task {
            guard let full = await model.libraryFile(root: root, path: file.path),
                  let inspection = await model.inspect(path: full) else { return }
            opened = (file.path, inspection)
            player.play(inspection.audio)
        }
    }

    private func cloneVoice(_ voiceType: String) {
        Task {
            guard let voice = await model.gameVoiceClips(root: root, voiceType: voiceType) else { return }
            cloning = CloneRequest(files: voice.clips.map { URL(fileURLWithPath: $0.file) }, name: voiceType,
                                   source: "Game voice \(voiceType) from \(model.libraryName(root, output: output))")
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
