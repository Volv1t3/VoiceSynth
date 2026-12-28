import Foundation

/// The six tones Caramel-2 was trained with. A tone applies to a whole
/// generation, so changing tone always starts a new segment.
public enum Tone: String, Codable, CaseIterable, Sendable, Identifiable {
    case normal, thinking, happy, excited, serious, shout
    public var id: String { rawValue }
    public var label: String { rawValue.capitalized }
}

/// Pause *hints* that Caramel-2 performs inside a generation. Their length is
/// approximate. Exact pauses are made by ending the segment and adding silence.
public enum PauseHint: Int, Codable, CaseIterable, Sendable {
    case short = 200, medium = 500, long = 900
    public var tag: String { "<p:\(rawValue)>" }

    public static func nearest(to ms: Int) -> PauseHint {
        allCases.min { abs($0.rawValue - ms) < abs($1.rawValue - ms) }!
    }
}

/// Script markup understood by the editor:
///
///     <p:200> <p:500> <p:900>       pause performed by the voice (approximate)
///     [pause 750]                   exact silence in ms; splits here
///     [break]                       split here with the default pause
///     [tone:happy] ... [/tone]      tone for a passage
public enum ScriptElement: Equatable, Sendable {
    case text(String)
    case hint(PauseHint)
    case exactPause(ms: Int)
    case split
    case toneStart(Tone)
    case toneEnd
}

public struct MarkupIssue: Equatable, Sendable {
    public let message: String
    public let range: NSRange
}

public enum ScriptMarkup {
    static let tagRegex = try! NSRegularExpression(
        pattern: #"<p:\s*\d+\s*>|\[/?[A-Za-z][^\[\]\n]*\]"#)

    public enum HighlightKind: Sendable { case hint, exactPause, split, tone, unknown }
    public struct Highlight: Sendable {
        public let range: NSRange
        public let kind: HighlightKind
    }

    public static func parse(_ script: String) -> (elements: [ScriptElement], issues: [MarkupIssue]) {
        let ns = script as NSString
        var elements: [ScriptElement] = []
        var issues: [MarkupIssue] = []
        var cursor = 0
        for match in tagRegex.matches(in: script, range: NSRange(location: 0, length: ns.length)) {
            if match.range.location > cursor {
                elements.append(.text(ns.substring(with: NSRange(location: cursor, length: match.range.location - cursor))))
            }
            let raw = ns.substring(with: match.range)
            let (element, issue) = interpret(raw)
            if let element { elements.append(element) }
            if let issue { issues.append(MarkupIssue(message: issue, range: match.range)) }
            cursor = match.range.location + match.range.length
        }
        if cursor < ns.length { elements.append(.text(ns.substring(from: cursor))) }
        return (elements, issues)
    }

    public static func highlights(in script: String) -> [Highlight] {
        let ns = script as NSString
        return tagRegex.matches(in: script, range: NSRange(location: 0, length: ns.length)).map { match in
            let kind: HighlightKind
            switch interpret(ns.substring(with: match.range)).0 {
            case .hint: kind = .hint
            case .exactPause: kind = .exactPause
            case .split: kind = .split
            case .toneStart, .toneEnd: kind = .tone
            case .text, nil: kind = .unknown
            }
            return Highlight(range: match.range, kind: kind)
        }
    }

    /// Unknown tags are dropped, with an issue, so they are never read aloud.
    private static func interpret(_ raw: String) -> (ScriptElement?, String?) {
        let body = raw.dropFirst().dropLast().trimmingCharacters(in: .whitespaces).lowercased()
        if raw.hasPrefix("<") {
            let ms = Int(body.filter(\.isNumber)) ?? 500
            if let hint = PauseHint(rawValue: ms) { return (.hint(hint), nil) }
            let near = PauseHint.nearest(to: ms)
            return (.hint(near), "Caramel only knows 200, 500 and 900 ms hints; using \(near.rawValue). "
                + "For an exact length use [pause \(ms)].")
        }
        if body == "break" { return (.split, nil) }
        if body == "/tone" { return (.toneEnd, nil) }
        if body.hasPrefix("pause") {
            if let ms = Int(body.filter(\.isNumber)) { return (.exactPause(ms: min(ms, 10_000)), nil) }
            return (.split, "Write the length in milliseconds, for example [pause 750].")
        }
        if body.hasPrefix("tone") {
            let name = body.dropFirst(4).trimmingCharacters(in: CharacterSet(charactersIn: ": ="))
            if let tone = Tone(rawValue: name) { return (.toneStart(tone), nil) }
            return (nil, "Unknown tone \u{201C}\(name)\u{201D}. Use \(Tone.allCases.map(\.rawValue).joined(separator: ", ")).")
        }
        return (nil, "Unknown tag \(raw); it will be ignored.")
    }
}
