import AppKit
import SwiftUI
import UniformTypeIdentifiers
import VoiceSynthCore

/// Makes and checks lip files for any recording, whether or not it was generated here.
struct LipStudioView: View {
    @Environment(AppModel.self) private var model
    @ViewState private var items: [LipItem] = []
    @ViewState private var method = "facefx"
    @ViewState private var plugin = ""
    @ViewState private var voiceType = ""
    @ViewState private var job: LipJob?
    @ViewState private var previews: [String: Inspection] = [:]
    @ViewState private var working = false
    @ViewState private var settings: ToolSettings?
    @ViewState private var address = ""
    @ViewState private var token = ""
    @ViewState private var checked: (title: String, inspection: Inspection)?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                windowsPC
                recordings
                if let job { results(job) }
                VStack(alignment: .leading, spacing: 8) {
                    Text("Check an existing file").font(.headline)
                    Button("Open .fuz\u{2026}") { openForCheck() }.fixedSize()
                }
                .card()
                if let checked { LipPreview(title: checked.title, inspection: checked.inspection) }
            }
            .padding(16)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle("Lip Studio")
        .task(id: model.health != nil) {
            guard model.health != nil, let loaded = await model.toolSettings() else { return }
            apply(loaded)
        }
    }

    private var windowsPC: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Windows PC").font(.headline)
            Text("The lip tools are Windows programs. Run scripts\\start-windows.bat --network on your PC, then enter the address and token it prints. The tool paths are set on that PC.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                TextField("Address, e.g. 192.168.1.20:8765", text: $address)
                SecureField("Access token", text: $token)
                Button("Save") { Task { if let saved = await model.changeSettings(["lip_server": address.trimmingCharacters(in: .whitespaces), "lip_token": token.trimmingCharacters(in: .whitespaces)]) { apply(saved) } } }
                    .fixedSize()
            }
            .textFieldStyle(.roundedBorder)
            if !model.linkedPC.isEmpty {
                Label("Linked with \(model.linkedPC). Lip files are made there, with no address needed.", systemImage: "link")
                    .font(.caption).foregroundStyle(.green)
            } else if settings?.lipServer.isEmpty ?? true {
                Label("No PC set, so lip files can't be made on this Mac yet.", systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
        .card()
    }

    private var recordings: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Make lip files").font(.headline)
            Text("Drop recordings here and type the words spoken in each.").font(.caption).foregroundStyle(.secondary)
            ForEach($items) { $item in
                HStack {
                    Text((item.path as NSString).lastPathComponent).lineLimit(1).truncationMode(.middle).frame(width: 180, alignment: .leading)
                    TextField("Words spoken in this file", text: $item.text).textFieldStyle(.roundedBorder)
                    Button { items.removeAll { $0.id == item.id } } label: { Image(systemName: "minus.circle") }
                        .buttonStyle(.borderless).accessibilityLabel("Remove")
                }
            }
            HStack {
                Button("Add Audio\u{2026}") { choose() }.fixedSize()
                Button("Add Lines\u{2026}") { importLines() }.fixedSize()
                    .help("Read the lines.csv that Export All writes, with its audio and text")
                Picker("Method", selection: $method) {
                    Text("From the text (FaceFXWrapper or LipGenerator)").tag("facefx")
                    Text("Creation Kit (uses the plugin)").tag("creationkit")
                }
                .frame(maxWidth: 320)
                Spacer(minLength: 0)
                if working { ProgressView().controlSize(.small) }
                Button("Make Lip Files") { make() }
                    .buttonStyle(.borderedProminent).fixedSize()
                    .disabled(items.isEmpty || working || model.health == nil)
            }
            if method == "creationkit" {
                HStack {
                    TextField("Plugin, e.g. MyMod.esp", text: $plugin)
                    TextField("Voice type folder", text: $voiceType)
                }
                .textFieldStyle(.roundedBorder)
            }
        }
        .card()
        .dropDestination(for: URL.self) { urls, _ in add(urls); return true }
    }

    private func results(_ job: LipJob) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Results").font(.headline)
                Spacer()
                Button("Show in Finder") { NSWorkspace.shared.open(URL(fileURLWithPath: job.folder)) }.fixedSize()
            }
            ForEach(job.results) { result in
                if let preview = previews[result.id] {
                    LipPreview(title: result.name, inspection: preview)
                } else {
                    Label(result.error.isEmpty ? "\(result.name): \(result.files.map { ($0 as NSString).pathExtension }.joined(separator: ", "))" : "\(result.name): \(result.error)",
                          systemImage: result.error.isEmpty ? "checkmark.circle" : "xmark.octagon")
                        .foregroundStyle(result.error.isEmpty ? Color.secondary : Color.red)
                        .textSelection(.enabled)
                }
            }
        }
        .card()
    }

    private func apply(_ loaded: ToolSettings) {
        settings = loaded
        address = loaded.lipServer
        token = loaded.lipToken
    }

    private func add(_ urls: [URL]) {
        let allowed: Set = ["wav", "flac", "mp3", "ogg", "m4a", "aif", "aiff", "fuz", "xwm"]
        let known = Set(items.map(\.path))
        items += urls.filter { allowed.contains($0.pathExtension.lowercased()) && !known.contains($0.path) }.map { LipItem(path: $0.path) }
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        if panel.runModal() == .OK { add(panel.urls) }
    }

    private func importLines() {
        let panel = NSOpenPanel()
        panel.message = "Choose the lines.csv in an export folder."
        panel.allowedContentTypes = [.commaSeparatedText]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let known = Set(items.map(\.path))
            items += try LipItem.read(csv: url).filter { !known.contains($0.path) }
        } catch { model.errorMessage = "Couldn't read \(url.lastPathComponent): \(error.localizedDescription)" }
    }

    private func make() {
        working = true
        previews = [:]
        Task {
            job = await model.makeLips(items, method: method, plugin: plugin, voiceType: voiceType)
            for result in job?.results ?? [] {
                if let fuz = result.files.first(where: { $0.hasSuffix(".fuz") }), let inspection = await model.inspect(path: fuz) {
                    previews[result.id] = inspection
                }
            }
            working = false
        }
    }

    private func openForCheck() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = ["fuz", "xwm", "wav"].compactMap { UTType(filenameExtension: $0) }
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { if let inspection = await model.inspect(path: url.path) { checked = (url.lastPathComponent, inspection) } }
    }
}
