import Foundation

public struct EngineHealth: Codable, Equatable, Sendable {
    public var demo, caramel, voxcpm, whisper: Bool
}

public struct Voice: Codable, Identifiable, Hashable, Sendable {
    public var id: String
    public var name: String
    public var engine: String
    public var cloned: Bool
    public var isCaramel: Bool { engine == "caramel" }
    public var label: String {
        guard cloned else { return name }
        return name + (isCaramel ? " (Caramel, experimental)" : " (VoxCPM2)")
    }
}

public struct VoiceProfile: Codable, Identifiable, Hashable, Sendable {
    public var id: String
    public var name: String
    public var source: String?
    public var clipCount: Int
    public var clipsUsed: Int
    public var referenceSeconds: Double
    public var referencePath: String
    public var baked: Bool
    /// How well Caramel's decoder reproduces audio from VoxCPM2's encoder; near 1 is good.
    public var codecMatch: Double?
}

public struct VoiceList: Codable, Sendable {
    public var voices: [Voice]
    public var profiles: [VoiceProfile]
}

public struct ClipReport: Codable, Identifiable, Hashable, Sendable {
    public var path: String
    public var ok: Bool
    public var duration, speechSeconds, snrDb: Double
    public var notes: [String]
    public var id: String { path }
    public var name: String { (path as NSString).lastPathComponent }
}

public struct Audition: Equatable, Sendable {
    public var voiceID: String
    public var path: String
    public var heard: String?
    public var errorRate: Double?
}

struct Empty: Codable, Sendable {}
struct ClipReports: Codable, Sendable { var clips: [ClipReport] }
struct AudioFile: Codable, Sendable { var path: String; var duration: Double }
struct Transcript: Codable, Sendable { var text: String }
struct IDParams: Encodable, Sendable { var id: String }
struct PathParams: Encodable, Sendable { var path: String }
struct PathsParams: Encodable, Sendable { var paths: [String] }
struct CreateVoiceParams: Encodable, Sendable { var name: String; var clips: [String]; var source: String }
struct GenerateParams: Encodable, Sendable {
    var voice, text, tone, direction, outputDir: String
    var seed, bestOf: Int
}
struct AssembleParams: Encodable, Sendable {
    struct Part: Encodable, Sendable { var path: String; var pauseAfterMs: Int }
    var segments: [Part]
    var output, subtype: String
    var sampleRate: Int
}
