import Foundation

public struct Pronunciation: Codable, Hashable, Identifiable, Sendable {
    public var id: UUID
    public var written: String
    public var spoken: String
    public init(id: UUID = UUID(), written: String, spoken: String) {
        self.id = id; self.written = written; self.spoken = spoken
    }
}

/// Turns numbers, symbols and abbreviations into words. Caramel-2 gets about
/// one in ten wrong when it has to read them itself.
public struct TextNormalizer: Sendable {
    public var pronunciations: [Pronunciation]
    public init(pronunciations: [Pronunciation] = []) { self.pronunciations = pronunciations }

    public func normalize(_ input: String) -> String {
        var s = input
        for (from, to) in [("\u{2019}", "'"), ("\u{2018}", "'"), ("\u{201C}", "\""), ("\u{201D}", "\""),
                           ("\u{2026}", "..."), ("\u{00A0}", " "), ("\u{2212}", "-")] {
            s = s.replacingOccurrences(of: from, with: to)
        }
        // Longest entries first so "Sector 12" wins over "Sector".
        for p in pronunciations.sorted(by: { $0.written.count > $1.written.count }) where !p.written.isEmpty {
            let word = NSRegularExpression.escapedPattern(for: p.written)
            s = s.rewriting("(?<![A-Za-z0-9])\(word)(?![A-Za-z0-9])", ignoringCase: true) { _ in p.spoken }
        }
        s = abbreviations(s)
        s = maths(s)
        s = currency(s)
        s = timesAndUnits(s)
        s = codes(s)
        s = numbers(s)
        s = symbols(s)
        return s.rewriting("[ \t]{2,}") { _ in " " }.trimmingCharacters(in: .whitespaces)
    }

    // MARK: Rules, in the order they run

    private func abbreviations(_ s: String) -> String {
        let titles = ["Mr": "Mister", "Mrs": "Missus", "Ms": "Miz", "Dr": "Doctor", "Sgt": "Sergeant", "Lt": "Lieutenant",
                      "Col": "Colonel", "Gen": "General", "Capt": "Captain", "Cpl": "Corporal", "Pvt": "Private",
                      "Prof": "Professor", "Jr": "Junior", "Sr": "Senior"]
        var out = s.rewriting(#"\b(Mrs|Mr|Ms|Dr|Sgt|Lt|Col|Gen|Capt|Cpl|Pvt|Prof|Jr|Sr)\."#) { titles[$0[1]]! }
        out = out.rewriting(#"\bvs\.?(?=\s)"#) { _ in "versus" }
        out = out.rewriting(#"\betc\."#) { _ in "et cetera" }
        out = out.rewriting(#"\be\.g\.,?"#) { _ in "for example," }
        out = out.rewriting(#"\bi\.e\.,?"#) { _ in "that is," }
        // U.S.A. -> U S A
        return out.rewriting(#"\b(?:[A-Z]\.){2,}"#) { $0[0].filter { $0 != "." }.map(String.init).joined(separator: " ") }
    }

    private func maths(_ s: String) -> String {
        var out = s.rewriting(#"\b24/7\b"#) { _ in "twenty-four seven" }
        out = out.rewriting(#"\b([A-Za-z0-9])\^?(²|³|\^2|\^3)"#) { $0[1] + (($0[2] == "²" || $0[2] == "^2") ? " squared" : " cubed") }
        out = out.rewriting(#"√\s*"#) { _ in "the square root of " }
        out = out.rewriting(#"\b(\d{1,2})/(\d{1,2})\b(?!/)"#) { g in
            guard let n = Int(g[1]), let d = Int(g[2]), n > 0, d > 1 else { return g[0] }
            if d == 2 { return n == 1 ? "one half" : "\(NumberSpeller.cardinal(n)) halves" }
            let unit = d == 4 ? "quarter" : NumberSpeller.ordinal(d)
            return NumberSpeller.cardinal(n) + " " + unit + (n == 1 ? "" : "s")
        }
        let operators = ["+": "plus", "-": "minus", "×": "times", "*": "times", "÷": "divided by", "/": "divided by",
                         "=": "equals", "<": "is less than", ">": "is greater than", "≤": "is at most", "≥": "is at least",
                         "≠": "does not equal", "≈": "is about", "±": "plus or minus"]
        // Spaces are required around - and / so dashes, dates and codes are left alone.
        out = out.rewriting(#"(?<=[A-Za-z0-9)%])\s+([-/<>])\s+(?=[-(0-9]|[a-z]\b)"#) { " \(operators[$0[1]]!) " }
        return out.rewriting(#"\s*([+×*÷=≤≥≠≈±])\s*(?=\S)"#) { " \(operators[$0[1]]!) " }
    }

    private func currency(_ s: String) -> String {
        s.rewriting(#"([$£€])\s?(\d[\d,]*)(?:\.(\d{1,2}))?(?!\d)(?:\s(thousand|million|billion|trillion))?"#) { g in
            let names = ["$": ("dollar", "cent"), "£": ("pound", "penny"), "€": ("euro", "cent")][g[1]]!
            let whole = Int(g[2].filter(\.isNumber)) ?? 0
            if !g[4].isEmpty {
                let point = g[3].isEmpty ? "" : " point " + g[3].compactMap(\.wholeNumberValue).map { NumberSpeller.ones[$0] }.joined(separator: " ")
                return "\(NumberSpeller.cardinal(whole))\(point) \(g[4]) \(names.0)s"
            }
            let cents = (Int(g[3]) ?? 0) * (g[3].count == 1 ? 10 : 1)
            var parts: [String] = []
            if whole > 0 || cents == 0 { parts.append("\(NumberSpeller.cardinal(whole)) \(names.0)\(whole == 1 ? "" : "s")") }
            if cents > 0 {
                let unit = cents == 1 ? names.1 : (names.1 == "penny" ? "pence" : names.1 + "s")
                parts.append("\(NumberSpeller.cardinal(cents)) \(unit)")
            }
            // A sentence-final comma swallowed by "1,000," must survive.
            return parts.joined(separator: " and ") + (g[2].hasSuffix(",") ? "," : "")
        }
    }

    private func timesAndUnits(_ s: String) -> String {
        var out = s.rewriting(#"\b(\d{1,2}):([0-5]\d)(?!\d|:)"#) { g in
            guard let h = Int(g[1]), let m = Int(g[2]), h < 24 else { return g[0] }
            let hour = NumberSpeller.cardinal(h)
            if m == 0 { return h > 12 || h == 0 ? hour + " hundred hours" : hour + " o'clock" }
            return hour + " " + (m < 10 ? "oh " : "") + NumberSpeller.cardinal(m)
        }
        out = out.rewriting(#"(o'clock)?\s*\b([AaPp])\.?[Mm]\b\.?"#) { g in
            // Only touch it when it follows a spoken time; "I am" has no digits or o'clock before it.
            guard !g[1].isEmpty || g[2] == g[2].uppercased() else { return g[0] }
            return " \(g[2].uppercased()) M"
        }
        out = out.rewriting(#"(\d)\s?([ap])\.?m\b\.?"#) { "\($0[1]) \($0[2].uppercased()) M" }
        out = out.rewriting(#"([a-z])\s([ap])\.?m\b\.?(?=\s*(?:$|[.,;!?]))"#) { g in
            g[2] == "a" ? g[0] : "\(g[1]) P M"
        }
        let units = ["km": "kilometer", "m": "meter", "cm": "centimeter", "mm": "millimeter", "kg": "kilogram", "g": "gram",
                     "lb": "pound", "lbs": "pound", "ft": "foot", "mph": "mile per hour", "km/h": "kilometer per hour",
                     "ml": "milliliter", "°F": "degree Fahrenheit", "°C": "degree Celsius", "°": "degree"]
        return out.rewriting(#"\b(\d[\d,]*(?:\.\d+)?)(\s?)(km/h|km|cm|mm|kg|ml|mph|lbs|lb|ft|°F|°C|°|m|g)(?![A-Za-z0-9])"#) { g in
            let unit = units[g[3]]!
            // "10mm round" is an adjective, "10 mm" is a measurement.
            let attached = g[2].isEmpty && ["mm", "cm", "m", "ft", "lb", "g", "kg"].contains(g[3])
            if g[1] == "1" || attached { return "\(g[1]) \(unit)" }
            if unit == "foot" { return "\(g[1]) feet" }
            let words = unit.split(separator: " ", maxSplits: 1)
            return "\(g[1]) \(words[0])s" + (words.count > 1 ? " \(words[1])" : "")
        }
    }

    /// Letter-and-digit names: T-60 -> T sixty, X-01 -> X oh one, B2 -> B two
    private func codes(_ s: String) -> String {
        s.rewriting(#"\b([A-Z]{1,4})-?(\d{1,4})([a-z])?\b"#) { g in
            let letters = g[1].count <= 3 ? g[1].map(String.init).joined(separator: " ") : g[1]
            let number: String
            if g[2].hasPrefix("0") || g[2].count > 3 { number = NumberSpeller.digits(g[2]) }
            else if g[2].count == 3, !g[2].hasSuffix("00") {
                number = NumberSpeller.ones[Int(g[2].prefix(1))!] + " "
                    + (g[2].dropFirst().hasPrefix("0") ? NumberSpeller.digits(String(g[2].dropFirst())) : NumberSpeller.cardinal(Int(g[2].suffix(2))!))
            } else { number = NumberSpeller.cardinal(Int(g[2])!) }
            return "\(letters) \(number)" + (g[3].isEmpty ? "" : " " + g[3].uppercased())
        }
    }

    private func numbers(_ s: String) -> String {
        var out = s.rewriting(#"\b(\d{3})-(\d{4})\b"#) { "\(NumberSpeller.digits($0[1])), \(NumberSpeller.digits($0[2]))" }
        out = out.rewriting(#"\b(1[1-9]\d|20\d|21\d|22\d)0s\b"#) { NumberSpeller.plural(NumberSpeller.year(Int($0[1] + "0")!)) }
        out = out.rewriting(#"\b(\d[\d,]*)(st|nd|rd|th)\b"#) { g in
            Int(g[1].filter(\.isNumber)).map(NumberSpeller.ordinal) ?? g[0]
        }
        out = out.rewriting(#"(?<=\d)\s?[-–]\s?(?=\d)"#) { _ in " to " }
        out = out.rewriting(#"(?<![\w-])-(?=\d)"#) { _ in "minus " }
        return out.rewriting(#"\d+(?:,\d{3})*(?:\.\d+)?"#) { g in
            let parts = g[0].split(separator: ".")
            let raw = parts[0].filter(\.isNumber)
            let whole: String
            if let n = Int(raw), raw.count <= 15 {
                let looksLikeYear = parts.count == 1 && raw.count == 4 && !g[0].contains(",") && (1100...2299).contains(n)
                whole = raw.count > 1 && raw.hasPrefix("0") ? NumberSpeller.digits(raw)
                    : looksLikeYear ? NumberSpeller.year(n) : NumberSpeller.cardinal(n)
            } else { whole = NumberSpeller.digits(raw) }
            guard parts.count == 2 else { return whole }
            return whole + " point " + parts[1].compactMap(\.wholeNumberValue).map { NumberSpeller.ones[$0] }.joined(separator: " ")
        }
    }

    private func symbols(_ s: String) -> String {
        var out = s.rewriting(#"\s?%"#) { _ in " percent" }
        out = out.rewriting(#"\s*&\s*"#) { _ in " and " }
        out = out.rewriting(#"#\s?(?=[a-z])"#) { _ in "number " }
        return out.rewriting(#"\s*@\s*"#) { _ in " at " }
    }
}

extension String {
    /// Regex replace where the closure gets the capture groups ("" when a group didn't match).
    func rewriting(_ pattern: String, ignoringCase: Bool = false, with body: ([String]) -> String) -> String {
        let regex = try! NSRegularExpression(pattern: pattern, options: ignoringCase ? [.caseInsensitive] : [])
        let ns = self as NSString
        var out = "", cursor = 0
        for m in regex.matches(in: self, range: NSRange(location: 0, length: ns.length)) {
            out += ns.substring(with: NSRange(location: cursor, length: m.range.location - cursor))
            out += body((0..<m.numberOfRanges).map { i in
                let r = m.range(at: i)
                return r.location == NSNotFound ? "" : ns.substring(with: r)
            })
            cursor = m.range.location + m.range.length
        }
        return out + ns.substring(from: cursor)
    }
}
