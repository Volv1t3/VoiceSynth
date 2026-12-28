import Foundation

public struct PlannerSettings: Codable, Equatable, Sendable {
    /// 32 words is the longest line in Caramel-2's published timings; errors climb on long text.
    public var maxWords = 32
    /// false: fill segments up to maxWords. true: one sentence per segment, for full pause control.
    public var onePerSentence = false
    public var sentencePause = 350
    public var ellipsisPause = 600
    public var clausePause = 220
    public var commaPause = 140
    public var midPhrasePause = 60
    public var paragraphPause = 700
    public init() {}
}

/// Why a pause got its default length. Shown next to the pause control.
public enum PauseReason: String, Codable, Sendable {
    case sentence, ellipsis, clause, comma, midPhrase, paragraph, explicit, toneChange, end
}

public struct PlannedSegment: Equatable, Sendable {
    public var text: String
    public var tone: Tone
    public var pauseAfterMs: Int
    public var reason: PauseReason
    public var wordCount: Int { SegmentPlanner.wordCount(text) }
}

/// Breaks a script into generations the model handles well.
///
/// Hard boundaries (tags, tone changes, paragraphs) always split. Between them,
/// whole sentences are packed up to `maxWords`. A sentence that is too long on its
/// own is cut where a speaker would breathe.
public struct SegmentPlanner: Sendable {
    public var settings: PlannerSettings
    public var normalizer: TextNormalizer

    public init(settings: PlannerSettings = .init(), normalizer: TextNormalizer = .init()) {
        self.settings = settings
        self.normalizer = normalizer
    }

    public static func wordCount(_ text: String) -> Int { tokens(text).reduce(0) { $0 + $1.count } }

    public func plan(_ script: String, defaultTone: Tone = .normal) -> [PlannedSegment] {
        var out: [PlannedSegment] = []
        var buffer = ""
        var tones = [defaultTone]

        func flush(_ pause: Int?, _ reason: PauseReason) {
            var pieces = segments(from: buffer, tone: tones.last!)
            buffer = ""
            if pieces.isEmpty {
                // Two boundaries in a row: the longer pause wins.
                if let pause, !out.isEmpty, reason == .explicit || pause > out[out.count - 1].pauseAfterMs {
                    out[out.count - 1].pauseAfterMs = pause
                    out[out.count - 1].reason = reason
                }
                return
            }
            if let pause {
                pieces[pieces.count - 1].pauseAfterMs = pause
                pieces[pieces.count - 1].reason = reason
            }
            out += pieces
        }

        for element in ScriptMarkup.parse(script).elements {
            switch element {
            case .text(let raw):
                let paragraphs = raw.components(separatedBy: .newlines)
                for (i, paragraph) in paragraphs.enumerated() {
                    if i > 0 { flush(settings.paragraphPause, .paragraph) }
                    let text = normalizer.normalize(paragraph)
                    // Rejoin text around an inline tag without inventing or losing a space.
                    if paragraph.first?.isWhitespace == true, !buffer.isEmpty, !buffer.hasSuffix(" ") { buffer += " " }
                    buffer += text
                    if paragraph.last?.isWhitespace == true, !text.isEmpty { buffer += " " }
                }
            case .hint(let hint):
                buffer += " \(hint.tag) "
            case .exactPause(let ms):
                flush(ms, .explicit)
            case .split:
                flush(nil, .sentence)
            case .toneStart(let tone):
                flush(nil, .toneChange)
                tones.append(tone)
            case .toneEnd:
                flush(nil, .toneChange)
                if tones.count > 1 { tones.removeLast() }
            }
        }
        flush(nil, .end)
        if !out.isEmpty, out[out.count - 1].reason != .explicit {
            out[out.count - 1].pauseAfterMs = 0
            out[out.count - 1].reason = .end
        }
        return out
    }

    // MARK: Tokens

    struct Token {
        var text: String
        var count: Int          // spoken words; 0 for hints and loose punctuation
        var hint: PauseHint?
    }

    static func tokens(_ text: String) -> [Token] {
        var out: [Token] = []
        let spaced = text.rewriting(#"\s*(—|–|--)\s*"#) { _ in " \u{2014} " }
        for word in spaced.split(whereSeparator: \.isWhitespace).map(String.init) {
            if word.hasPrefix("<p:"), let ms = Int(word.filter(\.isNumber)), let hint = PauseHint(rawValue: ms) {
                out.append(Token(text: word, count: 0, hint: hint))
            } else if !word.contains(where: { $0.isLetter || $0.isNumber }) {
                if out.last?.hint == nil, !out.isEmpty {
                    out[out.count - 1].text += (word == "\u{2014}" ? " " : "") + word
                } else if word != "\u{2014}" { out.append(Token(text: word, count: 0, hint: nil)) }
            } else {
                // "twenty-four" is two spoken words.
                out.append(Token(text: word, count: word.split(separator: "-").count, hint: nil))
            }
        }
        return out
    }

    static let closers = CharacterSet(charactersIn: "\"')]")

    /// The strongest boundary after token `i`.
    func boundary(_ t: [Token], after i: Int) -> (cost: Double, pause: Int, reason: PauseReason) {
        let bare = t[i].text.trimmingCharacters(in: Self.closers)
        let next = i + 1 < t.count ? t[i + 1] : nil
        if let hint = t[i].hint { return (0, hint.rawValue, .explicit) }
        if let hint = next?.hint { return (0.2, hint.rawValue, .explicit) }
        let nextLower = next?.text.first(where: { $0.isLetter })?.isLowercase ?? false
        if bare.hasSuffix("...") { return (nextLower ? 2 : 0, settings.ellipsisPause, .ellipsis) }
        if bare.hasSuffix("!") || bare.hasSuffix("?") { return (nextLower ? 1 : 0, settings.sentencePause, .sentence) }
        if bare.hasSuffix(".") {
            let isInitial = bare.count == 2 && bare.first!.isUppercase
            return isInitial ? (12, settings.midPhrasePause, .midPhrase) : (0, settings.sentencePause, .sentence)
        }
        if bare.hasSuffix(";") || bare.hasSuffix(":") || bare.hasSuffix("\u{2014}") { return (1, settings.clausePause, .clause) }
        if bare.hasSuffix(",") { return (2, settings.commaPause, .comma) }
        let openers: Set = ["and", "but", "or", "so", "because", "although", "while", "when", "where", "if", "unless",
                            "until", "before", "after", "which", "who", "that", "then", "since", "though"]
        if let next, openers.contains(next.text.lowercased()) { return (4, settings.midPhrasePause, .midPhrase) }
        return (12, settings.midPhrasePause, .midPhrase)
    }

    func isSentenceEnd(_ t: [Token], after i: Int) -> Bool {
        guard t[i].hint == nil else { return false }
        let bare = t[i].text.trimmingCharacters(in: Self.closers)
        guard let last = bare.last, ".!?".contains(last) else { return false }
        if bare.count == 2, last == ".", bare.first!.isUppercase { return false }
        let next = t[(i + 1)...].first { $0.hint == nil }
        // "I... I think so" is a stammer, not two sentences.
        if bare.hasSuffix("..."), let next, next.text.lowercased().hasPrefix(bare.dropLast(3).lowercased()) { return false }
        return next?.text.first(where: { $0.isLetter })?.isLowercase != true
    }

    // MARK: Packing

    private func segments(from text: String, tone: Tone) -> [PlannedSegment] {
        let t = Self.tokens(text)
        guard t.contains(where: { $0.count > 0 }) else { return [] }

        var sentences: [Range<Int>] = []
        var start = 0
        for i in t.indices where isSentenceEnd(t, after: i) {
            // A hint right after a sentence belongs to that sentence.
            sentences.append(start..<(i + 1))
            start = i + 1
        }
        if start < t.count {
            if t[start...].allSatisfy({ $0.count == 0 }), !sentences.isEmpty {
                sentences[sentences.count - 1] = sentences.last!.lowerBound..<t.count
            } else { sentences.append(start..<t.count) }
        }

        func words(_ r: Range<Int>) -> Int { t[r].reduce(0) { $0 + $1.count } }
        var pieces: [Range<Int>] = []
        for sentence in sentences {
            if words(sentence) > settings.maxWords {
                pieces += cut(t, sentence)
            } else if !settings.onePerSentence, let last = pieces.last, isSentenceEnd(t, after: lastSpoken(t, last)),
                      words(last) + words(sentence) <= settings.maxWords {
                pieces[pieces.count - 1] = last.lowerBound..<sentence.upperBound
            } else {
                pieces.append(sentence)
            }
        }
        return pieces.compactMap { render(t, $0, tone: tone) }
    }

    private func lastSpoken(_ t: [Token], _ r: Range<Int>) -> Int { r.last { t[$0].hint == nil } ?? r.upperBound - 1 }

    /// Cheapest set of cuts for one long sentence (dynamic programming): prefers
    /// punctuation, then conjunctions, and avoids lopsided or tiny pieces.
    private func cut(_ t: [Token], _ r: Range<Int>) -> [Range<Int>] {
        let limit = max(4, settings.maxWords)
        let n = r.count
        let total = t[r].reduce(0) { $0 + $1.count }
        let ideal = Double(total) / (Double(total) / Double(limit)).rounded(.up)
        var best = [Double](repeating: .infinity, count: n + 1)
        var from = [Int](repeating: 0, count: n + 1)
        best[0] = 0
        for end in 1...n {
            var count = 0
            for begin in stride(from: end - 1, through: 0, by: -1) {
                count += t[r.lowerBound + begin].count
                if count > limit, begin < end - 1 { break }
                guard best[begin].isFinite else { continue }
                let off = (Double(count) - ideal) / ideal
                var cost = best[begin] + 3 * off * off + (count < 4 ? 6 : 0) + 0.5
                if end < n { cost += boundary(t, after: r.lowerBound + end - 1).cost }
                if cost < best[end] { best[end] = cost; from[end] = begin }
            }
        }
        var out: [Range<Int>] = []
        var end = n
        while end > 0 {
            out.insert((r.lowerBound + from[end])..<(r.lowerBound + end), at: 0)
            end = from[end]
        }
        return out
    }

    private func render(_ t: [Token], _ r: Range<Int>, tone: Tone) -> PlannedSegment? {
        var tokens = Array(t[r])
        guard tokens.contains(where: { $0.count > 0 }) else { return nil }
        var (_, pause, reason) = boundary(t, after: r.upperBound - 1)
        // A hint at the edge of a segment becomes real silence, which is exact.
        while let hint = tokens.last?.hint { pause = hint.rawValue; reason = .explicit; tokens.removeLast() }
        while tokens.first?.hint != nil { tokens.removeFirst() }
        var text = tokens.map(\.text).joined(separator: " ")
        // Without a comma the voice drops its pitch as if the sentence were over.
        if reason == .midPhrase, r.upperBound < t.count, text.last?.isLetter == true { text += "," }
        return PlannedSegment(text: text, tone: tone, pauseAfterMs: pause, reason: reason)
    }
}
