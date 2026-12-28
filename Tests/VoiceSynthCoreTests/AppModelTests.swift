import Foundation
import Testing
@testable import VoiceSynthCore

@Suite struct LineTests {
    @Test func breakingDownAgainKeepsTakesAndCustomPauses() {
        var settings = PlannerSettings(); settings.onePerSentence = true
        let planner = SegmentPlanner(settings: settings)
        var line = DialogueLine(name: "a", voiceID: "v")
        line.apply(planner.plan("Hold on. Listen. Go."))
        let take = Take(path: "/x.wav", duration: 1, seed: 1, voiceID: "v", text: "Listen.", tone: .normal, direction: "")
        line.segments[1].takes = [take]
        line.segments[1].selectedTakeID = take.id
        line.segments[1].pauseAfterMs = 1111
        let keptID = line.segments[1].id

        line.apply(planner.plan("Wait. Listen. Go now."))
        #expect(line.segments.map(\.text) == ["Wait.", "Listen.", "Go now."])
        #expect(line.segments[1].id == keptID)
        #expect(line.segments[1].pauseAfterMs == 1111)
        #expect(line.segments[1].isCurrent(voiceID: "v"))
        #expect(!(line.segments[1].isCurrent(voiceID: "other")))

        // Writing an explicit pause in the script overrides the slider.
        line.apply(planner.plan("Wait. Listen. [pause 300] Go now."))
        #expect(line.segments[1].pauseAfterMs == 300)
    }

    @Test func merge() {
        var line = DialogueLine(name: "a", voiceID: "v")
        line.apply(SegmentPlanner().plan("One. [pause 900] Two. [pause 100] Three."))
        line.mergeWithNext(line.segments[0].id)
        #expect(line.segments.map(\.text) == ["One. Two.", "Three."])
        #expect(line.segments[0].pauseAfterMs == 100)
    }
}

/// Keeps the engine's output folder inside the test's own folder, not ~/Documents.
private func isolateOutput(_ data: URL) throws {
    try FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
    let settings = ["output_dir": data.appendingPathComponent("output").path]
    try JSONSerialization.data(withJSONObject: settings).write(to: data.appendingPathComponent("settings.json"))
}

/// Runs the real Python worker in demo mode (beeps), end to end.
@MainActor @Suite struct EngineIntegrationTests {
    private func makeModel(_ data: URL) throws -> AppModel {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        let engine = root.appendingPathComponent("engine")
        let candidates: [String?] = [ProcessInfo.processInfo.environment["VOICESYNTH_PYTHON"], engine.appendingPathComponent(".venv/bin/python").path]
        guard let python = candidates.compactMap({ $0 }).first(where: FileManager.default.isExecutableFile(atPath:)) else {
            Issue.record("Run scripts/setup.sh first")
            throw CancellationError()
        }
        try isolateOutput(data)
        return AppModel(configuration: .init(engineDirectory: engine, dataDirectory: data, python: URL(fileURLWithPath: python), demo: true))
    }

    @Test func writeGenerateRenderExportAndReload() async throws {
        let data = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: data) }
        let model = try makeModel(data)
        await model.startEngine()
        #expect(model.health?.demo == true, "\(model.engineState)")
        #expect(model.voices.count == 2)

        model.addLine()
        let id = try #require(model.selectedLineID)
        model.updateLine(id) { $0.name = "Guard / hello"; $0.script = "Halt! [pause 1000] State your business." }
        model.breakDown(id)
        #expect(model.selectedLine?.segments.count == 2)
        let early = await model.render(id)
        #expect(early == nil)
        #expect(model.errorMessage != nil)
        model.errorMessage = nil

        await model.generateLine(id)
        #expect(model.errorMessage == nil)
        #expect(model.selectedLine!.isReady)
        #expect(model.busySegments.isEmpty)

        let out = data.appendingPathComponent("export")
        let count = await model.exportAll(to: out, format: .game)
        #expect(count == 1, "\(model.errorMessage ?? "")")
        let file = out.appendingPathComponent("Guard _ hello.wav")
        // 44.1 kHz 16-bit mono: 88,200 bytes a second. 0.3 + 1.0 + 0.9 s expected.
        let bytes = try Data(contentsOf: file).count
        #expect(abs((Double(bytes) / 88_200) - (2.2)) <= 0.2)

        let manifest = try String(contentsOf: out.appendingPathComponent("lines.csv"), encoding: .utf8)
        #expect(manifest == "file,text\n\"Guard _ hello.wav\",\"Halt! State your business.\"\n")

        // A test sentence for a voice doesn't touch any line.
        let before = model.project
        let audition = await model.audition("caramel:caramel-2-male", text: "Sector 7 is closed.")
        #expect(audition.map { FileManager.default.fileExists(atPath: $0.path) } == true)
        #expect(model.project == before)

        // Voice from a clip, then remove it.
        let clip = model.selectedLine!.segments[1].selectedTake!.path
        let reports = await model.analyze([URL(fileURLWithPath: clip), URL(fileURLWithPath: "/nope.wav")])
        #expect(reports.map(\.ok) == [true, false])
        let tooShort = await model.createVoice(name: "Tiny", clips: [clip], source: "")
        #expect(tooShort == nil)
        model.errorMessage = nil

        model.saveNow()
        model.stopEngine()
        let reopened = try makeModel(data)
        #expect(reopened.project == model.project)
    }

    @Test func unreadableProjectIsNeverOverwritten() async throws {
        let data = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: data) }
        let file = data.appendingPathComponent("project.json")
        try "not json".write(to: file, atomically: true, encoding: .utf8)
        let model = AppModel(configuration: .init(engineDirectory: data, dataDirectory: data))
        #expect(model.errorMessage != nil)
        model.addLine()
        model.saveNow()
        #expect(try String(contentsOf: file, encoding: .utf8) == "not json")
    }

    @Test func missingEngineExplainsItself() async {
        let model = AppModel(configuration: .init(engineDirectory: URL(fileURLWithPath: "/nowhere"),
                                                  dataDirectory: FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)))
        await model.startEngine()
        guard case .failed(let why) = model.engineState else { Issue.record("unexpected state")
            return }
        #expect(why.contains("setup.sh"))
    }
}

@MainActor @Suite struct ToolTests {
    private let engine = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appendingPathComponent("engine")

    @Test func librarySharingAndLinesFile() async throws {
        let data = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let assets = data.appendingPathComponent("assets/NPCMPreston")
        try FileManager.default.createDirectory(at: assets, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: data) }
        try Data("x".utf8).write(to: assets.appendingPathComponent("0001_1.fuz"))
        try isolateOutput(data)
        let model = AppModel(configuration: .init(engineDirectory: engine, dataDirectory: data, demo: true))
        await model.startEngine()
        defer { model.stopEngine() }

        let root = data.appendingPathComponent("assets").path
        let settings = await model.addLibrary(root)
        // The app's own output folder is listed too, once it exists.
        let output = data.appendingPathComponent("output").path
        #expect(settings?.libraries.filter { $0 != output } == [root], "\(model.errorMessage ?? "")")
        let page = await model.gameFiles(root: root)
        #expect(page?.files.map(\.voiceType) == ["NPCMPreston"])

        let started = await model.startSharing(port: 0, network: false)
        #expect(started?.running == true)
        #expect(started?.urls.first?.hasPrefix("http://127.0.0.1:") == true)
        let stopped = await model.stopSharing()
        #expect(stopped?.running == false)
        #expect(model.errorMessage == nil)

        let csv = data.appendingPathComponent("lines.csv")
        try "file,text\n\"a.wav\",\"Say \"\"hi\"\", friend.\"\n".write(to: csv, atomically: true, encoding: .utf8)
        #expect(try LipItem.read(csv: csv) == [LipItem(path: data.appendingPathComponent("a.wav").path, text: "Say \"hi\", friend.")])
    }
}
