import AppKit
import SwiftUI
import UniformTypeIdentifiers
import VoiceSynthCore

struct VoicesView: View {
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    @ViewState private var creating = false
    @ViewState private var deleting: VoiceProfile?
    @ViewState private var testText = "You shouldn't be out here after dark. Turn around, and go back the way you came."
    @ViewState private var heard: [String: Audition] = [:]

    var body: some View {
        Group {
            if model.profiles.isEmpty {
                ContentUnavailableView {
                    Label("No cloned voices", systemImage: "person.wave.2")
                } description: {
                    Text("Add clips of one person speaking. The best 24 seconds or so become the voice.")
                } actions: {
                    Button("New Voice") { creating = true }.disabled(model.health == nil)
                }
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Test sentence").font(.headline)
                            TextField("Test sentence", text: $testText, axis: .vertical)
                                .textFieldStyle(.roundedBorder).labelsHidden().lineLimit(2...4)
                            Text("Each \u{201C}Hear\u{201D} button below speaks this sentence in that voice.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        .card()
                        ForEach(model.profiles) { profile in
                            VStack(alignment: .leading, spacing: 10) {
                                row(profile)
                                Divider()
                                auditionRow(profile)
                            }
                            .card()
                        }
                    }
                    .padding(16)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle("Voices")
        .toolbar {
            Button { creating = true } label: { Label("New Voice", systemImage: "plus") }.disabled(model.health == nil)
        }
        .sheet(isPresented: $creating) { NewVoiceSheet() }
        .confirmationDialog("Delete \(deleting?.name ?? "this voice")?", isPresented: Binding(
            get: { deleting != nil }, set: { if !$0 { deleting = nil } }), presenting: deleting) { profile in
            Button("Delete", role: .destructive) { Task { await model.deleteVoice(profile.id) } }
        } message: { _ in
            Text("Takes you already generated are kept. Your original clips aren't touched.")
        }
    }

    private func auditionRow(_ profile: VoiceProfile) -> some View {
        let engines = profile.baked ? ["voxcpm2", "caramel"] : ["voxcpm2"]
        return VStack(alignment: .leading, spacing: 4) {
            ForEach(engines, id: \.self) { engine in
                let voiceID = "\(engine):\(profile.id)"
                HStack(spacing: 8) {
                    Button { audition(voiceID) } label: {
                        Text(engine == "caramel" ? "Hear Caramel" : "Hear VoxCPM2").frame(width: 100)
                    }
                    .fixedSize()
                        .disabled(model.activity != nil || model.health == nil
                                  || testText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    if let result = heard[voiceID] {
                        Button { player.toggle(result.path) } label: {
                            Image(systemName: player.playingPath == result.path ? "stop.fill" : "play.fill")
                        }
                        .accessibilityLabel("Replay")
                        if let text = result.heard {
                            Text("The checker heard: \(text)").font(.caption).textSelection(.enabled)
                                .foregroundStyle((result.errorRate ?? 0) > model.project.generation.acceptableErrorRate
                                                 ? .orange : .secondary)
                        }
                    }
                    Spacer(minLength: 0)
                }
            }
        }
    }

    private func audition(_ voiceID: String) {
        player.stop()
        Task {
            guard let result = await model.audition(voiceID, text: testText) else { return }
            heard[voiceID] = result
            player.play(result.path)
        }
    }

    private func row(_ profile: VoiceProfile) -> some View {
        HStack(spacing: 14) {
            Button { player.toggle(profile.referencePath) } label: {
                Image(systemName: player.playingPath == profile.referencePath ? "stop.circle.fill" : "play.circle.fill").font(.title)
            }
            .buttonStyle(.plain)
            .help("Play the reference the voice is built from")
            VStack(alignment: .leading, spacing: 3) {
                Text(profile.name).font(.headline)
                Text("\(profile.referenceSeconds, format: .number.precision(.fractionLength(0))) s reference, from \(profile.clipsUsed) of \(profile.clipCount) clips")
                    .font(.caption).foregroundStyle(.secondary)
                if let match = profile.codecMatch, match < 0.8 {
                    Label("Caramel's decoder reproduces this voice poorly. Expect VoxCPM2 to sound better.",
                          systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(.orange)
                }
            }
            Spacer()
            Label("VoxCPM2", systemImage: "checkmark").font(.caption).foregroundStyle(.secondary).fixedSize()
            if profile.baked {
                Label("Caramel", systemImage: "checkmark").font(.caption).foregroundStyle(.secondary).fixedSize()
            } else {
                Button("Bake Into Caramel") { Task { _ = await model.bake(profile.id) } }
                    .help("Experimental: makes this voice available in Caramel-2, with its tones and pause hints")
                    .disabled(model.activity != nil)
                    .fixedSize()
            }
            Button(role: .destructive) { deleting = profile } label: { Image(systemName: "trash") }
                .buttonStyle(.borderless)
                .accessibilityLabel("Delete \(profile.name)")
        }
    }
}

/// Clips chosen somewhere else, on their way to the New Voice sheet.
struct CloneRequest: Identifiable {
    let id = UUID()
    var files: [URL]
    var name = ""
    var source = ""
}

struct NewVoiceSheet: View {
    /// Files already chosen elsewhere, such as in the game audio library.
    var files: [URL] = []
    var suggestedName = ""
    var suggestedSource = ""
    @ViewState private var browsing = false
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    @Environment(\.dismiss) private var dismiss
    @ViewState private var name = ""
    @ViewState private var source = ""
    @ViewState private var reports: [ClipReport] = []
    @ViewState private var excluded: Set<String> = []
    @ViewState private var working = false

    private var included: [ClipReport] { reports.filter { $0.ok && !excluded.contains($0.path) } }
    private var speech: Double { included.reduce(0) { $0 + $1.speechSeconds } }

    private var advice: String {
        if speech < 3 { return "Add at least 3 seconds of speech." }
        if speech < 12 { return "Enough to try. 30 seconds or more gives a closer match." }
        return "Plenty. The cleanest phrases will be chosen automatically."
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("New Voice").font(.title2.bold())
            Form {
                TextField("Name", text: $name, prompt: Text("e.g. Radio host, angry"))
                TextField("Source and permission notes", text: $source, prompt: Text("Optional"))
            }
            Text("The voice copies the mood of its clips. For a character with range, make one voice per mood.")
                .font(.caption).foregroundStyle(.secondary)
            clipList
            HStack {
                Button("Add Clips\u{2026}") { choose() }
                Button("Game Voices\u{2026}") { browsing = true }
                Text("\(speech, format: .number.precision(.fractionLength(0))) s of speech. \(advice)")
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                if working { ProgressView().controlSize(.small) }
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Create Voice") { create() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(working || name.trimmingCharacters(in: .whitespaces).isEmpty || speech < 3)
            }
        }
        .padding(20)
        .frame(width: 680, height: 520)
        .onAppear {
            if name.isEmpty { name = suggestedName }
            if source.isEmpty { source = suggestedSource }
            add(files)
        }
        .sheet(isPresented: $browsing) {
            GameVoicePicker { urls, voiceName, voiceSource in
                // One voice at a time: picking another replaces the clips of the last.
                reports = []
                excluded = []
                name = voiceName
                source = voiceSource
                add(urls)
            }
        }
        .onDisappear { player.stop() }
    }

    private var clipList: some View {
        List(reports) { clip in
            HStack(spacing: 10) {
                Toggle("Use \(clip.name)", isOn: Binding(
                    get: { clip.ok && !excluded.contains(clip.path) },
                    set: { if $0 { excluded.remove(clip.path) } else { excluded.insert(clip.path) } }))
                    .labelsHidden().disabled(!clip.ok)
                VStack(alignment: .leading, spacing: 2) {
                    Text(clip.name).lineLimit(1)
                    if !clip.notes.isEmpty {
                        Text(clip.notes.joined(separator: ". ")).font(.caption).foregroundStyle(.orange)
                    }
                }
                Spacer()
                if clip.ok {
                    Text("\(clip.duration, format: .number.precision(.fractionLength(1))) s")
                    Text("SNR \(clip.snrDb, format: .number.precision(.fractionLength(0))) dB").foregroundStyle(.secondary)
                }
            }
            .font(.callout.monospacedDigit())
        }
        .overlay {
            if reports.isEmpty {
                ContentUnavailableView("Drop clips here", systemImage: "waveform.badge.plus",
                                       description: Text("WAV, FLAC, MP3, OGG, M4A, or game .fuz and .xwm files"))
            }
        }
        .dropDestination(for: URL.self) { urls, _ in
            add(urls)
            return true
        }
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.allowedContentTypes = [.audio, .folder] + ["fuz", "xwm"].compactMap { UTType(filenameExtension: $0) }
        if panel.runModal() == .OK { add(panel.urls) }
    }

    private func add(_ urls: [URL]) {
        let extensions: Set = ["wav", "flac", "mp3", "ogg", "m4a", "aif", "aiff", "fuz", "xwm"]
        var files: [URL] = []
        for url in urls {
            if (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true {
                let inside = FileManager.default.enumerator(at: url, includingPropertiesForKeys: nil)?.allObjects as? [URL] ?? []
                files += inside.filter { extensions.contains($0.pathExtension.lowercased()) }.sorted { $0.path < $1.path }
            } else { files.append(url) }
        }
        let known = Set(reports.map(\.path))
        files = files.filter { !known.contains($0.path) }
        guard !files.isEmpty else { return }
        working = true
        Task {
            let new = await model.analyze(files)
            reports += new
            // Start with poor clips switched off; they can be switched back on.
            excluded.formUnion(new.filter { $0.notes.contains { !$0.hasPrefix("Under a second") } }.map(\.path))
            working = false
        }
    }

    private func create() {
        working = true
        Task {
            if await model.createVoice(name: name, clips: included.map(\.path), source: source) != nil { dismiss() }
            working = false
        }
    }
}

/// Every voice in the game libraries. Choosing one hands back its longest lines.
struct GameVoicePicker: View {
    let choose: ([URL], String, String) -> Void
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @ViewState private var libraries: [String] = []
    @ViewState private var root = ""
    @ViewState private var output = ""
    @ViewState private var filter = ""
    @ViewState private var voices: [VoiceTypeCount] = []
    @ViewState private var selected: String?
    @ViewState private var working = false

    private var shown: [VoiceTypeCount] {
        filter.isEmpty ? voices : voices.filter { $0.name.localizedCaseInsensitiveContains(filter) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Game Voices").font(.title2.bold())
            if libraries.isEmpty && !working {
                ContentUnavailableView("No game audio yet", systemImage: "square.grid.2x2",
                                       description: Text("Add a folder on the Game Audio screen first."))
            } else {
                Picker("Library", selection: $root) {
                    ForEach(libraries, id: \.self) { Text(model.libraryName($0, output: output)).tag($0) }
                }
                TextField("Filter voices, e.g. preston", text: $filter).textFieldStyle(.roundedBorder)
                List(shown, id: \.name, selection: $selected) { voice in
                    HStack {
                        Text(voice.name.isEmpty ? "(top folder)" : voice.name)
                        Spacer()
                        Text("\(voice.count) lines").foregroundStyle(.secondary)
                    }
                    .tag(voice.name)
                }
            }
            HStack {
                Text("Its longest lines are picked for you.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                if working { ProgressView().controlSize(.small) }
                Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Use Voice") { use() }.keyboardShortcut(.defaultAction).disabled(selected == nil || working)
            }
        }
        .padding(20)
        .frame(width: 460, height: 520)
        .task {
            working = true
            let settings = await model.toolSettings()
            libraries = settings?.libraries ?? []
            output = settings?.output ?? ""
            root = libraries.first ?? ""
            working = false
        }
        .task(id: root) {
            guard !root.isEmpty else { return }
            working = true
            selected = nil
            voices = (await model.gameFiles(root: root))?.voiceTypes ?? []
            working = false
        }
    }

    private func use() {
        guard let voiceType = selected else { return }
        working = true
        Task {
            if let voice = await model.gameVoiceClips(root: root, voiceType: voiceType) {
                choose(voice.clips.map { URL(fileURLWithPath: $0.file) }, voiceType,
                       "Game voice \(voiceType) from \(model.libraryName(root, output: output))")
                dismiss()
            }
            working = false
        }
    }
}
