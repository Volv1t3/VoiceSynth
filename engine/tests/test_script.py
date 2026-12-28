"""The Mac app's script tests, against the Python port."""

from voicesynth_engine import script

CASES = [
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
    ("x\u00b2 + 1", "x squared plus one"),
    ("8 / 2", "eight divided by two"),
    ("3/4 of it", "three quarters of it"),
    ("the 1950s", "the nineteen fifties"),
    ("Mr. Smith & Dr. Jones", "Mister Smith and Doctor Jones"),
    ("it's -5 out", "it's minus five out"),
    ("I am here, well-known", "I am here, well-known"),
]
LONG = ("When the storm finally rolled over the ridge we could see the lights of the settlement flicker, one after "
        "another, until the whole valley went dark; and nobody said a word because everybody already knew what it "
        "meant for the people who had stayed behind to keep the generators running through the night.")


def texts(plan):
    return [p["text"] for p in plan]


def test_numbers_become_words():
    for given, expected in CASES:
        assert script.normalize(given) == expected, given


def test_pronunciations_run_first():
    said = [("Sector 111", "Sector one eleven"), ("HQ", "headquarters")]
    assert script.normalize("Sector 111 to HQ, not HQs", said) == "Sector one eleven to headquarters, not HQs"


def test_no_segment_exceeds_the_limit_and_no_word_is_lost():
    for limit in (8, 12, 20, 32):
        source = f"{LONG} {LONG} Short one. Another? Yes!"
        plan = script.plan(source, settings={"max_words": limit})
        assert all(p["words"] <= limit for p in plan)
        assert script.words(" ".join(texts(plan))) == script.words(source)


def test_long_sentences_break_at_punctuation():
    plan = script.plan(LONG)
    assert len(plan) > 1 and all(p["reason"] in ("clause", "comma") for p in plan[:-1])


def test_packing_and_one_per_sentence():
    assert len(script.plan("I did. I still can't believe it. Can you?")) == 1
    plan = script.plan("I did. I still can't believe it... Can you?", settings={"one_per_sentence": True})
    assert texts(plan) == ["I did.", "I still can't believe it...", "Can you?"]
    assert [p["pause_after_ms"] for p in plan] == [350, 600, 0]
    plan = script.plan("Mr. Smith left. I... I think so.", settings={"one_per_sentence": True})
    assert texts(plan) == ["Mister Smith left.", "I... I think so."]


def test_tags_pauses_and_tones():
    plan = script.plan("Stop. [pause 1250] Who's there? [tone:shout]Show yourself![/tone] Fine. [break] Goodbye.")
    assert texts(plan) == ["Stop.", "Who's there?", "Show yourself!", "Fine.", "Goodbye."]
    assert [p["tone"] for p in plan] == ["normal", "normal", "shout", "normal", "normal"]
    assert plan[0]["pause_after_ms"] == 1250 and plan[0]["reason"] == "explicit"
    kept = "I did. <p:500> I still can't believe it."
    assert script.plan(kept)[0]["text"] == kept
    plan = script.plan("Wait. <p:900> [break] Go.")
    assert texts(plan) == ["Wait.", "Go."] and plan[0]["pause_after_ms"] == 900
    plan = script.plan("One.\n\n\nTwo.")
    assert texts(plan) == ["One.", "Two."] and plan[0]["pause_after_ms"] == 700
    assert script.plan("  \n [pause 300] <p:200> ") == []
    assert len(script.parse("[tone:angry]Hey[/tone] [laughs] <p:300>")[1]) == 3
    assert texts(script.plan("[laughs] Hey.")) == ["Hey."]


def test_accuracy():
    heard = "It's 2077, friend. Go!"
    assert script.error_rate("It's twenty seventy-seven, um, friend. <p:500> Go.", heard) == 0
    assert script.error_rate("one two three four", "one two four") == 0.25
    assert script.error_rate("hello", "") == 1
