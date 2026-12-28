import Foundation
import Testing
@testable import VoiceSynthCore

@Suite struct NormalizerTests {
    @Test func numbersBecomeWords() {
        let n = TextNormalizer()
        let cases = [
            ("It's 2077.", "It's twenty seventy-seven."),
            ("Back in 1905 and 2005", "Back in nineteen oh five and two thousand five"),
            ("1,250 caps", "one thousand two hundred fifty caps"),
            ("$5.50 please", "five dollars and fifty cents please"),
            ("$3 million", "three million dollars"),
            ("It cost $1,000, sadly.", "It cost one thousand dollars, sadly."),
            ("the 21st floor", "the twenty-first floor"),
            ("about 3.14", "about three point one four"),
            ("50% off", "fifty percent off"),
            ("at 3:30 PM.", "at three thirty P M"),
            ("at 7:05", "at seven oh five"),
            ("a T-60 suit", "a T sixty suit"),
            ("the X-01", "the X oh one"),
            ("a 10mm round", "a ten millimeter round"),
            ("10 km away", "ten kilometers away"),
            ("10-20 people", "ten to twenty people"),
            ("call 555-0142", "call five five five, oh one four two"),
            ("2 + 2 = 4", "two plus two equals four"),
            ("x² + 1", "x squared plus one"),
            ("8 / 2", "eight divided by two"),
            ("3/4 of it", "three quarters of it"),
            ("the 1950s", "the nineteen fifties"),
            ("Mr. Smith & Dr. Jones", "Mister Smith and Doctor Jones"),
            ("it's -5 out", "it's minus five out"),
            ("I am here, well-known", "I am here, well-known"),
        ]
        for (input, expected) in cases { #expect(n.normalize(input) == expected, "input: \(input)") }
    }

    @Test func pronunciationDictionaryRunsFirst() {
        let n = TextNormalizer(pronunciations: [.init(written: "Sector 111", spoken: "Sector one eleven"),
                                                .init(written: "HQ", spoken: "headquarters")])
        #expect(n.normalize("Sector 111 to HQ, not HQs") == "Sector one eleven to headquarters, not HQs")
    }
}

@Suite struct PlannerTests {
    let planner = SegmentPlanner()
    let long = """
    When the storm finally rolled over the ridge we could see the lights of the settlement flicker, one after another, \
    until the whole valley went dark; and nobody said a word because everybody already knew what it meant for the people \
    who had stayed behind to keep the generators running through the night.
    """

    @Test func noSegmentExceedsLimitAndNoWordIsLost() {
        for limit in [8, 12, 20, 32] {
            var s = PlannerSettings(); s.maxWords = limit
            let script = long + " " + long + " Short one. Another? Yes!"
            let plan = SegmentPlanner(settings: s).plan(script)
            #expect(plan.allSatisfy { $0.wordCount <= limit }, "limit \(limit): \(plan.map(\.wordCount))")
            #expect(WordAccuracy.words(plan.map(\.text).joined(separator: " ")) == WordAccuracy.words(script))
        }
    }

    @Test func longSentenceBreaksAtPunctuation() {
        let plan = planner.plan(long)
        #expect(plan.count > 1)
        for piece in plan.dropLast() { #expect([.clause, .comma].contains(piece.reason), "\(piece)") }
    }

    @Test func sentencesPackAndOnePerSentence() {
        #expect(planner.plan("I did. I still can't believe it. Can you?").count == 1)
        var s = PlannerSettings(); s.onePerSentence = true
        let plan = SegmentPlanner(settings: s).plan("I did. I still can't believe it... Can you?")
        #expect(plan.map(\.text) == ["I did.", "I still can't believe it...", "Can you?"])
        #expect(plan.map(\.pauseAfterMs) == [350, 600, 0])
    }

    @Test func abbreviationsAndHesitationsDoNotEndSentences() {
        var s = PlannerSettings(); s.onePerSentence = true
        let plan = SegmentPlanner(settings: s).plan("Mr. Smith left. I... I think so.")
        #expect(plan.map(\.text) == ["Mister Smith left.", "I... I think so."])
    }

    @Test func explicitPauseBreakAndTone() {
        let plan = planner.plan("Stop. [pause 1250] Who's there? [tone:shout]Show yourself![/tone] Fine. [break] Goodbye.")
        #expect(plan.map(\.text) == ["Stop.", "Who's there?", "Show yourself!", "Fine.", "Goodbye."])
        #expect(plan.map(\.tone) == [.normal, .normal, .shout, .normal, .normal])
        #expect(plan[0].pauseAfterMs == 1250)
        #expect(plan[0].reason == .explicit)
    }

    @Test func hintsStayInsideButBecomeSilenceAtEdges() {
        #expect(planner.plan("I did. <p:500> I still can't believe it.").first?.text == "I did. <p:500> I still can't believe it.")
        let plan = planner.plan("Wait. <p:900> [break] Go.")
        #expect(plan.map(\.text) == ["Wait.", "Go."])
        #expect(plan[0].pauseAfterMs == 900)
    }

    @Test func paragraphsAndEmptyInput() {
        let plan = planner.plan("One.\n\n\nTwo.")
        #expect(plan.map(\.text) == ["One.", "Two."])
        #expect(plan[0].pauseAfterMs == 700)
        #expect(planner.plan("  \n [pause 300] <p:200> ").isEmpty)
    }

    @Test func unknownTagsAreReportedAndNeverSpoken() {
        let (_, issues) = ScriptMarkup.parse("[tone:angry]Hey[/tone] [laughs] <p:300>")
        #expect(issues.count == 3)
        #expect(planner.plan("[laughs] Hey.").map(\.text) == ["Hey."])
    }
}

@Suite struct AccuracyTests {
    @Test func digitsAndWordsMatch() {
        #expect(WordAccuracy.errorRate(expected: "It's twenty seventy-seven, um, friend. <p:500> Go.",
                                              heard: "It's 2077, friend. Go!") == 0)
        #expect(WordAccuracy.errorRate(expected: "one two three four", heard: "one two four") == 0.25)
        #expect(WordAccuracy.errorRate(expected: "hello", heard: "") == 1)
    }
}
