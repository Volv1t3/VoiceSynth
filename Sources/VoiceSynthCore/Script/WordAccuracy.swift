import Foundation

/// Compares what was asked for with what a speech recognizer heard.
public enum WordAccuracy {
    /// Both sides go through the normalizer, so "2077" and "twenty seventy-seven" match.
    public static func words(_ text: String, normalizer: TextNormalizer = .init()) -> [String] {
        let plain = text.rewriting(#"<p:\d+>"#) { _ in " " }
        return normalizer.normalize(plain).lowercased()
            .replacingOccurrences(of: "'", with: "")
            .split { !$0.isLetter && !$0.isNumber }
            .map(String.init)
            .filter { !["um", "uh", "uhm", "hmm", "mm", "ah", "er"].contains($0) }
    }

    /// Word error rate: edits needed / words expected.
    public static func errorRate(expected: String, heard: String, normalizer: TextNormalizer = .init()) -> Double {
        let a = words(expected, normalizer: normalizer), b = words(heard, normalizer: normalizer)
        guard !a.isEmpty else { return b.isEmpty ? 0 : 1 }
        var row = Array(0...b.count)
        for i in 1...a.count {
            var diagonal = row[0]
            row[0] = i
            for j in stride(from: 1, through: b.count, by: 1) {
                let substitute = diagonal + (a[i - 1] == b[j - 1] ? 0 : 1)
                diagonal = row[j]
                row[j] = min(substitute, row[j] + 1, row[j - 1] + 1)
            }
        }
        return Double(row[b.count]) / Double(a.count)
    }
}
