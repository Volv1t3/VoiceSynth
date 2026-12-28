import Foundation

/// One recorded attempt at a segment, with the inputs that produced it.
public struct Take: Codable, Identifiable, Equatable, Sendable {
    public var id = UUID()
    public var path: String
    public var duration: Double
    public var seed: Int
    public var voiceID: String
    public var text: String
    public var tone: Tone
    public var direction: String
    /// What the speech checker heard, and the share of words that were wrong.
    public var heard: String?
    public var errorRate: Double?
}

public struct Segment: Codable, Identifiable, Equatable, Sendable {
    public var id = UUID()
    public var text: String
    public var tone: Tone
    public var direction = ""
    public var pauseAfterMs: Int
    public var plannedPauseMs: Int
    public var pauseReason: PauseReason
    public var takes: [Take] = []
    public var selectedTakeID: UUID?

    public init(_ plan: PlannedSegment) {
        text = plan.text
        tone = plan.tone
        pauseAfterMs = plan.pauseAfterMs
        plannedPauseMs = plan.pauseAfterMs
        pauseReason = plan.reason
    }

    public var wordCount: Int { SegmentPlanner.wordCount(text) }
    public var pauseIsCustom: Bool { pauseAfterMs != plannedPauseMs }
    public var selectedTake: Take? { takes.first { $0.id == selectedTakeID } }

    /// True when the chosen take still matches the text, tone, direction and voice.
    public func isCurrent(voiceID: String) -> Bool {
        guard let t = selectedTake else { return false }
        return t.voiceID == voiceID && t.text == text && t.tone == tone && t.direction == direction
    }
}

/// One line of dialogue: usually one voice file in the game.
public struct DialogueLine: Codable, Identifiable, Equatable, Sendable {
    public var id = UUID()
    public var name: String
    public var script: String
    public var voiceID: String
    public var tone: Tone = .normal
    public var segments: [Segment] = []

    public init(name: String, script: String = "", voiceID: String) {
        self.name = name; self.script = script; self.voiceID = voiceID
    }

    public var isReady: Bool { !segments.isEmpty && segments.allSatisfy { $0.isCurrent(voiceID: voiceID) } }
    public var estimatedSeconds: Double {
        segments.reduce(0) { $0 + ($1.selectedTake?.duration ?? Double($1.wordCount) / 206 * 60) + Double($1.pauseAfterMs) / 1000 }
    }

    /// Replaces the segments with a new plan, keeping takes, directions and
    /// hand-set pauses for every segment whose text and tone didn't change.
    public mutating func apply(_ plan: [PlannedSegment]) {
        var old = segments
        segments = plan.map { planned in
            guard let i = old.firstIndex(where: { $0.text == planned.text && $0.tone == planned.tone }) else { return Segment(planned) }
            var kept = old.remove(at: i)
            // An unchanged default means the user's own pause still applies.
            if !(kept.pauseIsCustom && kept.plannedPauseMs == planned.pauseAfterMs) { kept.pauseAfterMs = planned.pauseAfterMs }
            kept.plannedPauseMs = planned.pauseAfterMs
            kept.pauseReason = planned.reason
            return kept
        }
    }

    public mutating func mergeWithNext(_ id: UUID) {
        guard let i = segments.firstIndex(where: { $0.id == id }), i + 1 < segments.count else { return }
        let next = segments.remove(at: i + 1)
        segments[i].text += " " + next.text
        segments[i].pauseAfterMs = next.pauseAfterMs
        segments[i].plannedPauseMs = next.plannedPauseMs
        segments[i].pauseReason = next.pauseReason
    }
}

public struct Project: Codable, Equatable, Sendable {
    public var lines: [DialogueLine] = []
    public var pronunciations: [Pronunciation] = []
    public var planner = PlannerSettings()
    public var generation = GenerationSettings()
    public init() {}
}

public struct GenerationSettings: Codable, Equatable, Sendable {
    /// Caramel renders this many candidates at once and keeps the cleanest sounding.
    public var bestOf = 4
    /// Transcribe every take and try again when words are wrong.
    public var checkWords = true
    public var maxAttempts = 3
    public var acceptableErrorRate = 0.05
    public init() {}
}

public enum ExportFormat: String, CaseIterable, Identifiable, Sendable {
    case game, master
    public var id: String { rawValue }
    public var label: String { self == .game ? "Game voice (44.1 kHz, 16-bit mono)" : "Master (48 kHz, 24-bit mono)" }
    public var sampleRate: Int { self == .game ? 44_100 : 48_000 }
    public var subtype: String { self == .game ? "PCM_16" : "PCM_24" }
}
