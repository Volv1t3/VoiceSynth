import Foundation
import Observation

/// All app state and actions. Has no UI code, so it is tested without a window.
@MainActor @Observable
public final class AppModel {
    public enum EngineState: Equatable {
        case stopped, starting, ready(EngineHealth), failed(String)
    }

    public var project = Project()
    public var selectedLineID: UUID?
    public private(set) var voices: [Voice] = []
    public private(set) var profiles: [VoiceProfile] = []
    public private(set) var engineState: EngineState = .stopped
    /// Segments being generated or waiting for their turn.
    public private(set) var busySegments: Set<UUID> = []
    /// A long job that isn't tied to a segment, such as baking a voice.
    public private(set) var activity: String?
    public var errorMessage: String?

    @ObservationIgnored private var client: EngineClient?
    @ObservationIgnored private var saveTask: Task<Void, Never>?
    @ObservationIgnored private let configuration: EngineConfiguration
    /// Goes up whenever a library or saved file changes, so open lists can reload.
    public private(set) var libraryRevision = 0
    /// The name of the Windows PC linked to this Mac, or empty.
    public private(set) var linkedPC = ""
    /// Where exports are offered by default: the Audio folder beside Voices and Lips.
    public private(set) var audioFolder: URL?
    /// Set when project.json exists but can't be read, so it is never overwritten.
    @ObservationIgnored private var unreadableProject = false

    public init(configuration: EngineConfiguration) {
        self.configuration = configuration
        load()
    }

    public var dataDirectory: URL { configuration.dataDirectory }
    public var engineDirectory: URL { configuration.engineDirectory }
    private var projectURL: URL { dataDirectory.appendingPathComponent("project.json") }
    private var takesURL: URL { dataDirectory.appendingPathComponent("takes") }
    public var normalizer: TextNormalizer { TextNormalizer(pronunciations: project.pronunciations) }
    public var health: EngineHealth? { if case .ready(let h) = engineState { return h } else { return nil } }
    public var engineLog: String { client?.recentLog ?? "" }

    // MARK: Saving

    private func load() {
        guard let data = try? Data(contentsOf: projectURL) else { return }
        do {
            project = try JSONDecoder().decode(Project.self, from: data)
            selectedLineID = project.lines.first?.id
        } catch {
            unreadableProject = true
            errorMessage = "The saved project couldn't be read. It was left untouched, and changes made now won't be saved. (\(projectURL.path))"
        }
    }

    public func saveNow() {
        saveTask?.cancel()
        guard !unreadableProject else { return }
        do {
            try FileManager.default.createDirectory(at: dataDirectory, withIntermediateDirectories: true)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            try encoder.encode(project).write(to: projectURL, options: .atomic)
        } catch { errorMessage = "Couldn't save the project: \(error.localizedDescription)" }
    }

    /// Call after any edit; typing doesn't hit the disk on every key.
    public func scheduleSave() {
        saveTask?.cancel()
        saveTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 800_000_000)
            if !Task.isCancelled { self?.saveNow() }
        }
    }

    // MARK: Engine

    public func startEngine() async {
        guard engineState != .starting, health == nil else { return }
        engineState = .starting
        do {
            let client = try EngineClient(configuration, onChange: { [weak self] what in
                Task { @MainActor in await self?.engineChanged(what) }
            }, onExit: { [weak self] log in
                Task { @MainActor in self?.engineExited(log) }
            })
            self.client = client
            let health: EngineHealth = try await client.call("health", Empty())
            engineState = .ready(health)
            await refreshVoices()
            linkedPC = await linkStatus()
            if let output = await toolSettings()?.output {
                let folder = URL(fileURLWithPath: output).appendingPathComponent("Audio")
                try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                audioFolder = folder
            }
        } catch {
            engineState = .failed(error.localizedDescription)
        }
    }

    private func engineChanged(_ what: String) async {
        guard health != nil else { return }
        if what == "voices" { await refreshVoices() } else { libraryRevision += 1 }
        linkedPC = await linkStatus()
    }

    public func stopEngine() {
        client?.stop()
        client = nil
        engineState = .stopped
    }

    private func engineExited(_ log: String) {
        guard client != nil else { return } // stopped on purpose
        client = nil
        let reason = log.split(separator: "\n").last.map(String.init) ?? "no details"
        engineState = .failed("The speech engine stopped: \(reason)")
    }

    private func engine() throws -> EngineClient {
        guard let client, health != nil else { throw EngineError(message: "The speech engine isn't running.") }
        return client
    }

    public func refreshVoices() async {
        do {
            let list: VoiceList = try await engine().call("voices", Empty())
            voices = list.voices
            profiles = list.profiles
        } catch { errorMessage = error.localizedDescription }
    }

    // MARK: Lines and segments

    public var selectedLine: DialogueLine? { project.lines.first { $0.id == selectedLineID } }
    public func voice(_ id: String) -> Voice? { voices.first { $0.id == id } }

    public func addLine() {
        let line = DialogueLine(name: "Line \(project.lines.count + 1)",
                                voiceID: selectedLine?.voiceID ?? "caramel:caramel-2-female")
        project.lines.append(line)
        selectedLineID = line.id
        scheduleSave()
    }

    public func deleteLine(_ id: UUID) {
        guard let i = project.lines.firstIndex(where: { $0.id == id }) else { return }
        project.lines.remove(at: i)
        if selectedLineID == id { selectedLineID = project.lines.indices.contains(i) ? project.lines[i].id : project.lines.last?.id }
        scheduleSave()
    }

    public func updateLine(_ id: UUID, _ change: (inout DialogueLine) -> Void) {
        guard let i = project.lines.firstIndex(where: { $0.id == id }) else { return }
        change(&project.lines[i])
        scheduleSave()
    }

    public func updateSegment(_ id: UUID, _ change: (inout Segment) -> Void) {
        for i in project.lines.indices {
            if let j = project.lines[i].segments.firstIndex(where: { $0.id == id }) {
                change(&project.lines[i].segments[j])
                scheduleSave()
                return
            }
        }
    }

    public func breakDown(_ lineID: UUID) {
        let planner = SegmentPlanner(settings: project.planner, normalizer: normalizer)
        updateLine(lineID) { $0.apply(planner.plan($0.script, defaultTone: $0.tone)) }
    }

    // MARK: Generating

    /// Generates the segments of a line that have no up-to-date take.
    public func generateLine(_ lineID: UUID) async {
        guard let line = project.lines.first(where: { $0.id == lineID }) else { return }
        let todo = line.segments.filter { !$0.isCurrent(voiceID: line.voiceID) && !busySegments.contains($0.id) }.map(\.id)
        busySegments.formUnion(todo)
        defer { busySegments.subtract(todo) }
        for id in todo {
            guard await generate(id, in: lineID) else { break }
            busySegments.remove(id)
        }
    }

    public func generateSegment(_ id: UUID, in lineID: UUID) async {
        guard busySegments.insert(id).inserted else { return }
        _ = await generate(id, in: lineID)
        busySegments.remove(id)
    }

    /// Makes one new take. With word checking on, wrong words trigger another
    /// attempt with a new seed, and the most accurate attempt is kept.
    private func generate(_ id: UUID, in lineID: UUID) async -> Bool {
        guard let line = project.lines.first(where: { $0.id == lineID }),
              let segment = line.segments.first(where: { $0.id == id }) else { return true }
        let settings = project.generation
        let normalizer = normalizer
        var best: Take?
        var failed = false
        do {
            let client = try engine()
            let check = settings.checkWords && health?.whisper == true
            for _ in 0..<(check ? max(1, settings.maxAttempts) : 1) {
                let seed = Int.random(in: 1...999_999)
                let file: AudioFile = try await client.call("generate", GenerateParams(
                    voice: line.voiceID, text: segment.text, tone: segment.tone.rawValue, direction: segment.direction,
                    outputDir: takesURL.path, seed: seed, bestOf: settings.bestOf))
                var take = Take(path: file.path, duration: file.duration, seed: seed, voiceID: line.voiceID,
                                text: segment.text, tone: segment.tone, direction: segment.direction)
                if check {
                    let heard: Transcript = try await client.call("transcribe", PathParams(path: file.path))
                    take.heard = heard.text
                    take.errorRate = WordAccuracy.errorRate(expected: segment.text, heard: heard.text, normalizer: normalizer)
                }
                if best == nil || (take.errorRate ?? 0) < (best?.errorRate ?? 1) {
                    if let old = best { try? FileManager.default.removeItem(atPath: old.path) }
                    best = take
                } else { try? FileManager.default.removeItem(atPath: take.path) }
                if (best?.errorRate ?? 0) <= settings.acceptableErrorRate { break }
            }
        } catch {
            failed = true
            errorMessage = error.localizedDescription
        }
        guard let best else { return false }
        updateSegment(id) {
            $0.takes.append(best)
            $0.selectedTakeID = best.id
        }
        return !failed
    }

    public func deleteTake(_ takeID: UUID, from segmentID: UUID) {
        updateSegment(segmentID) { segment in
            guard let i = segment.takes.firstIndex(where: { $0.id == takeID }) else { return }
            try? FileManager.default.removeItem(atPath: segment.takes.remove(at: i).path)
            if segment.selectedTakeID == takeID { segment.selectedTakeID = segment.takes.last?.id }
        }
    }

    /// Joins the chosen takes with their exact pauses. Returns nil and sets
    /// `errorMessage` on failure.
    public func render(_ lineID: UUID, to url: URL? = nil, format: ExportFormat = .master) async -> URL? {
        guard let line = project.lines.first(where: { $0.id == lineID }) else { return nil }
        let parts = line.segments.compactMap { s in s.selectedTake.map { AssembleParams.Part(path: $0.path, pauseAfterMs: s.pauseAfterMs) } }
        guard !parts.isEmpty, parts.count == line.segments.count else {
            errorMessage = "Generate every segment of \(line.name) first."
            return nil
        }
        let output = url ?? dataDirectory.appendingPathComponent("previews/\(line.id.uuidString).wav")
        do {
            let file: AudioFile = try await engine().call("assemble", AssembleParams(
                segments: parts, output: output.path, subtype: format.subtype, sampleRate: format.sampleRate))
            return URL(fileURLWithPath: file.path)
        } catch {
            errorMessage = error.localizedDescription
            return nil
        }
    }

    /// Exports every finished line. Returns how many files were written.
    public func exportAll(to folder: URL, format: ExportFormat) async -> Int {
        var written = 0
        var names: Set<String> = []
        var manifest = "file,text\n"
        for line in project.lines where line.isReady {
            let base = Self.fileName(line.name)
            var name = base, n = 2
            while !names.insert(name.lowercased()).inserted { name = "\(base)_\(n)"; n += 1 }
            guard await render(line.id, to: folder.appendingPathComponent(name + ".wav"), format: format) != nil else { break }
            written += 1
            manifest += Self.manifestRow(file: name + ".wav", segments: line.segments)
        }
        // What the Windows finishing step needs to make lip files.
        if written > 0 {
            do { try manifest.write(to: folder.appendingPathComponent("lines.csv"), atomically: true, encoding: .utf8) }
            catch { errorMessage = "Couldn't write lines.csv: \(error.localizedDescription)" }
        }
        return written
    }

    /// The words actually spoken, without pause tags, as one CSV row.
    static func manifestRow(file: String, segments: [Segment]) -> String {
        let text = segments.map(\.text).joined(separator: " ")
            .replacingOccurrences(of: "<p:[0-9]+>", with: " ", options: .regularExpression)
            .split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return [file, text].map { "\"" + $0.replacingOccurrences(of: "\"", with: "\"\"") + "\"" }.joined(separator: ",") + "\n"
    }

    public static func fileName(_ name: String) -> String {
        let safe = name.map { $0.isLetter || $0.isNumber || "_-. ".contains($0) ? $0 : "_" }
        let trimmed = String(safe).trimmingCharacters(in: CharacterSet(charactersIn: ". "))
        return trimmed.isEmpty ? "line" : trimmed
    }

    // MARK: Voices

    public func analyze(_ clips: [URL]) async -> [ClipReport] {
        do {
            let reports: ClipReports = try await engine().call("analyze_clips", PathsParams(paths: clips.map(\.path)))
            return reports.clips
        } catch {
            errorMessage = error.localizedDescription
            return []
        }
    }

    public func createVoice(name: String, clips: [String], source: String) async -> VoiceProfile? {
        await job("Building the voice reference") {
            try await $0.call("create_voice", CreateVoiceParams(name: name, clips: clips, source: source))
        }
    }

    public func bake(_ profileID: String) async -> VoiceProfile? {
        await job("Baking the voice into Caramel") { try await $0.call("bake_voice", IDParams(id: profileID)) }
    }

    /// Speaks a test sentence so a voice can be judged without writing a line.
    /// Returns nil and sets `errorMessage` on failure.
    public func audition(_ voiceID: String, text: String) async -> Audition? {
        let spoken = normalizer.normalize(text)
        let checker = health?.whisper == true
        let normalizer = normalizer
        let folder = dataDirectory.appendingPathComponent("previews/auditions").path
        return await job("Trying the voice") { client in
            let file: AudioFile = try await client.call("generate", GenerateParams(
                voice: voiceID, text: spoken, tone: Tone.normal.rawValue, direction: "",
                outputDir: folder, seed: Int.random(in: 1...999_999), bestOf: project.generation.bestOf))
            var result = Audition(voiceID: voiceID, path: file.path)
            if checker {
                let heard: Transcript = try await client.call("transcribe", PathParams(path: file.path))
                result.heard = heard.text
                result.errorRate = WordAccuracy.errorRate(expected: spoken, heard: heard.text, normalizer: normalizer)
            }
            return result
        }
    }

    public func deleteVoice(_ profileID: String) async {
        let _: Empty? = await job("Deleting the voice") { try await $0.call("delete_voice", IDParams(id: profileID)) }
    }

    /// One engine call whose failure is shown to the user.
    func ask<P: Encodable & Sendable, R: Decodable & Sendable>(_ method: String, _ params: P) async -> R? {
        do { return try await engine().call(method, params) }
        catch {
            errorMessage = error.localizedDescription
            return nil
        }
    }

    private func job<R: Sendable>(_ name: String, _ work: (EngineClient) async throws -> R) async -> R? {
        activity = name
        defer { activity = nil }
        do {
            let result = try await work(engine())
            await refreshVoices()
            return result
        } catch {
            errorMessage = error.localizedDescription
            return nil
        }
    }
}
