import Foundation

/// Spells numbers in American English without NumberFormatter, so results are
/// the same on every OS and locale.
public enum NumberSpeller {
    static let ones = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                       "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
    static let tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
    static let scales = ["", " thousand", " million", " billion", " trillion", " quadrillion"]

    public static func cardinal(_ n: Int) -> String {
        if n < 0 { return "minus " + cardinal(n == Int.min ? Int.max : -n) }
        if n < 20 { return ones[n] }
        if n < 100 { return tens[n / 10] + (n % 10 == 0 ? "" : "-" + ones[n % 10]) }
        if n < 1000 { return ones[n / 100] + " hundred" + (n % 100 == 0 ? "" : " " + cardinal(n % 100)) }
        var parts: [String] = []
        var rest = n, scale = 0
        while rest > 0 {
            if rest % 1000 != 0 {
                parts.insert(cardinal(rest % 1000) + (scale < scales.count ? scales[scale] : ""), at: 0)
            }
            rest /= 1000
            scale += 1
        }
        return scale > scales.count ? digits(String(n)) : parts.joined(separator: " ")
    }

    public static func ordinal(_ n: Int) -> String {
        let irregular = ["one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                         "nine": "ninth", "twelve": "twelfth"]
        let words = cardinal(n)
        let cut = words.lastIndex(where: { $0 == " " || $0 == "-" }).map { words.index(after: $0) } ?? words.startIndex
        let last = String(words[cut...])
        let spoken: String
        if let special = irregular[last] { spoken = special }
        else if last.hasSuffix("y") { spoken = last.dropLast() + "ieth" }
        else { spoken = last + "th" }
        return words[..<cut] + spoken
    }

    /// 2077 -> twenty seventy-seven, 1905 -> nineteen oh five, 2005 -> two thousand five
    public static func year(_ n: Int) -> String {
        let high = n / 100, low = n % 100
        guard (1100...2999).contains(n), high % 10 != 0 || low >= 10 else { return cardinal(n) }
        if low == 0 { return cardinal(high) + " hundred" }
        return cardinal(high) + " " + (low < 10 ? "oh " + ones[low] : cardinal(low))
    }

    /// One digit at a time; zero is spoken "oh", as people read codes.
    public static func digits(_ s: String) -> String {
        s.compactMap(\.wholeNumberValue).map { $0 == 0 ? "oh" : ones[$0] }.joined(separator: " ")
    }

    static func plural(_ word: String) -> String {
        if word.hasSuffix("y") { return word.dropLast() + "ies" }
        if word.hasSuffix("x") { return word + "es" }
        return word + "s"
    }
}
