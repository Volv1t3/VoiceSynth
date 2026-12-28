"""Script markup, text cleanup and splitting, the same rules as the Mac app.

A port of Sources/VoiceSynthCore/Script (ScriptMarkup, SegmentPlanner, TextNormalizer,
NumberSpeller, WordAccuracy). Change both together.

    <p:200> <p:500> <p:900>       pause performed by the voice (approximate)
    [pause 750]                   exact silence in ms; splits here
    [break]                       split here with the default pause
    [tone:happy] ... [/tone]      tone for a passage
"""

import math
import re

TONES = ("normal", "thinking", "happy", "excited", "serious", "shout")
HINTS = (200, 500, 900)
DEFAULTS = {"max_words": 32, "one_per_sentence": False, "sentence_pause": 350, "ellipsis_pause": 600,
            "clause_pause": 220, "comma_pause": 140, "mid_phrase_pause": 60, "paragraph_pause": 700}
_TAG = re.compile(r"<p:\s*\d+\s*>|\[/?[A-Za-z][^\[\]\n]*\]")


# -- markup --------------------------------------------------------------------

def _interpret(raw):
    """((kind, value) or None, problem or None). Unknown tags are never read aloud."""
    body = raw[1:-1].strip().lower()
    digits = "".join(c for c in body if c.isdigit())
    if raw.startswith("<"):
        ms = int(digits or 500)
        if ms in HINTS:
            return ("hint", ms), None
        near = min(HINTS, key=lambda h: abs(h - ms))
        return ("hint", near), (f"Caramel only knows 200, 500 and 900 ms hints; using {near}. "
                                f"For an exact length use [pause {ms}].")
    if body == "break":
        return ("split", None), None
    if body == "/tone":
        return ("tone_end", None), None
    if body.startswith("pause"):
        if digits:
            return ("pause", min(int(digits), 10_000)), None
        return ("split", None), "Write the length in milliseconds, for example [pause 750]."
    if body.startswith("tone"):
        name = body[4:].strip(": =")
        if name in TONES:
            return ("tone_start", name), None
        return None, f"Unknown tone \u201c{name}\u201d. Use {', '.join(TONES)}."
    return None, f"Unknown tag {raw}; it will be ignored."


def parse(script):
    elements, issues, cursor = [], [], 0
    for match in _TAG.finditer(script):
        if match.start() > cursor:
            elements.append(("text", script[cursor:match.start()]))
        element, issue = _interpret(match.group())
        if element:
            elements.append(element)
        if issue:
            issues.append(issue)
        cursor = match.end()
    if cursor < len(script):
        elements.append(("text", script[cursor:]))
    return elements, issues


# -- numbers -------------------------------------------------------------------

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = ["", " thousand", " million", " billion", " trillion", " quadrillion"]


def cardinal(n):
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + cardinal(n % 100))
    parts, rest, scale = [], n, 0
    while rest > 0:
        if rest % 1000:
            parts.insert(0, cardinal(rest % 1000) + (_SCALES[scale] if scale < len(_SCALES) else ""))
        rest //= 1000
        scale += 1
    return digits(str(n)) if scale > len(_SCALES) else " ".join(parts)


def ordinal(n):
    irregular = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                 "nine": "ninth", "twelve": "twelfth"}
    words = cardinal(n)
    cut = max(words.rfind(" "), words.rfind("-")) + 1
    last = words[cut:]
    spoken = irregular.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return words[:cut] + spoken


def year(n):
    high, low = n // 100, n % 100
    if not (1100 <= n <= 2999) or (high % 10 == 0 and low < 10):
        return cardinal(n)
    if low == 0:
        return cardinal(high) + " hundred"
    return cardinal(high) + " " + ("oh " + _ONES[low] if low < 10 else cardinal(low))


def digits(text):
    return " ".join("oh" if c == "0" else _ONES[int(c)] for c in text if c.isdigit())


def _plural(word):
    if word.endswith("y"):
        return word[:-1] + "ies"
    return word + ("es" if word.endswith("x") else "s")


# -- cleanup -------------------------------------------------------------------

def _sub(pattern, repl, text):
    return re.sub(pattern, lambda m: repl([g or "" for g in (m.group(0), *m.groups())]), text)


def _abbreviations(s):
    titles = {"Mr": "Mister", "Mrs": "Missus", "Ms": "Miz", "Dr": "Doctor", "Sgt": "Sergeant", "Lt": "Lieutenant",
              "Col": "Colonel", "Gen": "General", "Capt": "Captain", "Cpl": "Corporal", "Pvt": "Private",
              "Prof": "Professor", "Jr": "Junior", "Sr": "Senior"}
    s = _sub(r"\b(Mrs|Mr|Ms|Dr|Sgt|Lt|Col|Gen|Capt|Cpl|Pvt|Prof|Jr|Sr)\.", lambda g: titles[g[1]], s)
    s = re.sub(r"\bvs\.?(?=\s)", "versus", s)
    s = re.sub(r"\betc\.", "et cetera", s)
    s = re.sub(r"\be\.g\.,?", "for example,", s)
    s = re.sub(r"\bi\.e\.,?", "that is,", s)
    return _sub(r"\b(?:[A-Z]\.){2,}", lambda g: " ".join(g[0].replace(".", "")), s)


def _maths(s):
    s = re.sub(r"\b24/7\b", "twenty-four seven", s)
    s = _sub(r"\b([A-Za-z0-9])\^?(\u00b2|\u00b3|\^2|\^3)",
             lambda g: g[1] + (" squared" if g[2] in ("\u00b2", "^2") else " cubed"), s)
    s = re.sub("\u221a\\s*", "the square root of ", s)

    def fraction(g):
        n, d = int(g[1]), int(g[2])
        if n <= 0 or d <= 1:
            return g[0]
        if d == 2:
            return "one half" if n == 1 else f"{cardinal(n)} halves"
        return f"{cardinal(n)} {'quarter' if d == 4 else ordinal(d)}{'' if n == 1 else 's'}"

    s = _sub(r"\b(\d{1,2})/(\d{1,2})\b(?!/)", fraction, s)
    ops = {"+": "plus", "-": "minus", "\u00d7": "times", "*": "times", "\u00f7": "divided by", "/": "divided by",
           "=": "equals", "<": "is less than", ">": "is greater than", "\u2264": "is at most",
           "\u2265": "is at least", "\u2260": "does not equal", "\u2248": "is about", "\u00b1": "plus or minus"}
    s = _sub(r"(?<=[A-Za-z0-9)%])\s+([-/<>])\s+(?=[-(0-9]|[a-z]\b)", lambda g: f" {ops[g[1]]} ", s)
    return _sub("\\s*([+\u00d7*\u00f7=\u2264\u2265\u2260\u2248\u00b1])\\s*(?=\\S)", lambda g: f" {ops[g[1]]} ", s)


def _currency(s):
    def money(g):
        unit, cent_unit = {"$": ("dollar", "cent"), "\u00a3": ("pound", "penny"), "\u20ac": ("euro", "cent")}[g[1]]
        whole = int("".join(c for c in g[2] if c.isdigit()) or 0)
        if g[4]:
            point = " point " + " ".join(_ONES[int(c)] for c in g[3]) if g[3] else ""
            return f"{cardinal(whole)}{point} {g[4]} {unit}s"
        cents = int(g[3] or 0) * (10 if len(g[3]) == 1 else 1)
        parts = []
        if whole > 0 or cents == 0:
            parts.append(f"{cardinal(whole)} {unit}{'' if whole == 1 else 's'}")
        if cents > 0:
            name = cent_unit if cents == 1 else ("pence" if cent_unit == "penny" else cent_unit + "s")
            parts.append(f"{cardinal(cents)} {name}")
        return " and ".join(parts) + ("," if g[2].endswith(",") else "")

    return _sub("([$\u00a3\u20ac])\\s?(\\d[\\d,]*)(?:\\.(\\d{1,2}))?(?!\\d)(?:\\s(thousand|million|billion|trillion))?",
                money, s)


def _times_and_units(s):
    def clock(g):
        h, m = int(g[1]), int(g[2])
        if h >= 24:
            return g[0]
        hour = cardinal(h)
        if m == 0:
            return hour + (" hundred hours" if h > 12 or h == 0 else " o'clock")
        return f"{hour} {'oh ' if m < 10 else ''}{cardinal(m)}"

    s = _sub(r"\b(\d{1,2}):([0-5]\d)(?!\d|:)", clock, s)

    def meridiem(g):
        if not g[1] and g[2] != g[2].upper():
            return g[0]
        return f" {g[2].upper()} M"

    s = _sub(r"(o'clock)?\s*\b([AaPp])\.?[Mm]\b\.?", meridiem, s)
    s = _sub(r"(\d)\s?([ap])\.?m\b\.?", lambda g: f"{g[1]} {g[2].upper()} M", s)
    s = _sub(r"([a-z])\s([ap])\.?m\b\.?(?=\s*(?:$|[.,;!?]))", lambda g: g[0] if g[2] == "a" else f"{g[1]} P M", s)
    units = {"km": "kilometer", "m": "meter", "cm": "centimeter", "mm": "millimeter", "kg": "kilogram", "g": "gram",
             "lb": "pound", "lbs": "pound", "ft": "foot", "mph": "mile per hour", "km/h": "kilometer per hour",
             "ml": "milliliter", "\u00b0F": "degree Fahrenheit", "\u00b0C": "degree Celsius", "\u00b0": "degree"}

    def measure(g):
        unit = units[g[3]]
        attached = not g[2] and g[3] in ("mm", "cm", "m", "ft", "lb", "g", "kg")
        if g[1] == "1" or attached:
            return f"{g[1]} {unit}"
        if unit == "foot":
            return f"{g[1]} feet"
        first, _, rest = unit.partition(" ")
        return f"{g[1]} {first}s" + (f" {rest}" if rest else "")

    return _sub("\\b(\\d[\\d,]*(?:\\.\\d+)?)(\\s?)(km/h|km|cm|mm|kg|ml|mph|lbs|lb|ft|\u00b0F|\u00b0C|\u00b0|m|g)"
                "(?![A-Za-z0-9])", measure, s)


def _codes(s):
    def code(g):
        letters = " ".join(g[1]) if len(g[1]) <= 3 else g[1]
        n = g[2]
        if n.startswith("0") or len(n) > 3:
            number = digits(n)
        elif len(n) == 3 and not n.endswith("00"):
            number = _ONES[int(n[0])] + " " + (digits(n[1:]) if n[1] == "0" else cardinal(int(n[1:])))
        else:
            number = cardinal(int(n))
        return f"{letters} {number}" + (f" {g[3].upper()}" if g[3] else "")

    return _sub(r"\b([A-Z]{1,4})-?(\d{1,4})([a-z])?\b", code, s)


def _numbers(s):
    s = _sub(r"\b(\d{3})-(\d{4})\b", lambda g: f"{digits(g[1])}, {digits(g[2])}", s)
    s = _sub(r"\b(1[1-9]\d|20\d|21\d|22\d)0s\b", lambda g: _plural(year(int(g[1] + "0"))), s)
    s = _sub(r"\b(\d[\d,]*)(st|nd|rd|th)\b", lambda g: ordinal(int(g[1].replace(",", ""))), s)
    s = re.sub("(?<=\\d)\\s?[-\u2013]\\s?(?=\\d)", " to ", s)
    s = re.sub(r"(?<![\w-])-(?=\d)", "minus ", s)

    def number(g):
        whole_part, _, fraction = g[0].partition(".")
        raw = whole_part.replace(",", "")
        if len(raw) <= 15:
            n = int(raw)
            like_year = not fraction and len(raw) == 4 and "," not in g[0] and 1100 <= n <= 2299
            whole = digits(raw) if len(raw) > 1 and raw.startswith("0") else year(n) if like_year else cardinal(n)
        else:
            whole = digits(raw)
        return whole + (" point " + " ".join(_ONES[int(c)] for c in fraction) if fraction else "")

    return _sub(r"\d+(?:,\d{3})*(?:\.\d+)?", number, s)


def _symbols(s):
    s = re.sub(r"\s?%", " percent", s)
    s = re.sub(r"\s*&\s*", " and ", s)
    s = re.sub(r"#\s?(?=[a-z])", "number ", s)
    return re.sub(r"\s*@\s*", " at ", s)


def normalize(text, pronunciations=()):
    """Numbers, symbols and abbreviations as words. `pronunciations` is [(written, spoken)]."""
    s = text
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2026", "..."),
                 ("\u00a0", " "), ("\u2212", "-")):
        s = s.replace(a, b)
    for written, spoken in sorted(pronunciations, key=lambda p: -len(p[0])):
        if written:
            s = re.sub(f"(?<![A-Za-z0-9]){re.escape(written)}(?![A-Za-z0-9])", lambda _: spoken, s, flags=re.I)
    for step in (_abbreviations, _maths, _currency, _times_and_units, _codes, _numbers, _symbols):
        s = step(s)
    return re.sub(r"[ \t]{2,}", " ", s).strip(" \t")


# -- splitting -------------------------------------------------------------------

def tokens(text):
    """[text, spoken words, hint ms or None]"""
    out = []
    spaced = re.sub("\\s*(\u2014|\u2013|--)\\s*", " \u2014 ", text)
    for word in spaced.split():
        ms = int("".join(c for c in word if c.isdigit()) or 0) if word.startswith("<p:") else 0
        if ms in HINTS:
            out.append([word, 0, ms])
        elif not any(c.isalnum() for c in word):
            if out and out[-1][2] is None:
                out[-1][0] += (" " if word == "\u2014" else "") + word
            elif word != "\u2014":
                out.append([word, 0, None])
        else:
            out.append([word, len([p for p in word.split("-") if p]), None])
    return out


def word_count(text):
    return sum(t[1] for t in tokens(text))


def _bare(token):
    return token[0].strip("\"')]")


def _first_letter_lower(token):
    letter = next((c for c in token[0] if c.isalpha()), "") if token else ""
    return letter.islower()


def _boundary(t, i, s):
    """(cost, pause, reason) of the strongest boundary after token i."""
    bare = _bare(t[i])
    nxt = t[i + 1] if i + 1 < len(t) else None
    if t[i][2]:
        return 0, t[i][2], "explicit"
    if nxt and nxt[2]:
        return 0.2, nxt[2], "explicit"
    lower = _first_letter_lower(nxt)
    if bare.endswith("..."):
        return 2 if lower else 0, s["ellipsis_pause"], "ellipsis"
    if bare.endswith(("!", "?")):
        return 1 if lower else 0, s["sentence_pause"], "sentence"
    if bare.endswith("."):
        if len(bare) == 2 and bare[0].isupper():
            return 12, s["mid_phrase_pause"], "midPhrase"
        return 0, s["sentence_pause"], "sentence"
    if bare.endswith((";", ":", "\u2014")):
        return 1, s["clause_pause"], "clause"
    if bare.endswith(","):
        return 2, s["comma_pause"], "comma"
    openers = {"and", "but", "or", "so", "because", "although", "while", "when", "where", "if", "unless", "until",
               "before", "after", "which", "who", "that", "then", "since", "though"}
    return (4 if nxt and nxt[0].lower() in openers else 12), s["mid_phrase_pause"], "midPhrase"


def _sentence_end(t, i):
    if t[i][2]:
        return False
    bare = _bare(t[i])
    if not bare or bare[-1] not in ".!?":
        return False
    if len(bare) == 2 and bare[1] == "." and bare[0].isupper():
        return False
    nxt = next((x for x in t[i + 1:] if not x[2]), None)
    # "I... I think so" is a stammer, not two sentences.
    if bare.endswith("...") and nxt and nxt[0].lower().startswith(bare[:-3].lower()):
        return False
    return not _first_letter_lower(nxt)


def _words(t, a, b):
    return sum(x[1] for x in t[a:b])


def _cut(t, a, b, s):
    """Cheapest set of cuts for one long sentence (dynamic programming)."""
    limit = max(4, s["max_words"])
    n, total = b - a, _words(t, a, b)
    ideal = total / math.ceil(total / limit)
    best, came = [math.inf] * (n + 1), [0] * (n + 1)
    best[0] = 0
    for end in range(1, n + 1):
        count = 0
        for begin in range(end - 1, -1, -1):
            count += t[a + begin][1]
            if count > limit and begin < end - 1:
                break
            if math.isinf(best[begin]):
                continue
            off = (count - ideal) / ideal
            cost = best[begin] + 3 * off * off + (6 if count < 4 else 0) + 0.5
            if end < n:
                cost += _boundary(t, a + end - 1, s)[0]
            if cost < best[end]:
                best[end], came[end] = cost, begin
    out, end = [], n
    while end > 0:
        out.insert(0, (a + came[end], a + end))
        end = came[end]
    return out


def _render(t, a, b, tone, s):
    piece = t[a:b]
    if not any(x[1] for x in piece):
        return None
    _, pause, reason = _boundary(t, b - 1, s)
    # A hint at the edge of a segment becomes real silence, which is exact.
    while piece and piece[-1][2]:
        pause, reason = piece.pop()[2], "explicit"
    while piece and piece[0][2]:
        piece.pop(0)
    text = " ".join(x[0] for x in piece)
    # Without a comma the voice drops its pitch as if the sentence were over.
    if reason == "midPhrase" and b < len(t) and text[-1:].isalpha():
        text += ","
    return {"text": text, "tone": tone, "pause_after_ms": pause, "reason": reason}


def _segments(text, tone, s):
    t = tokens(text)
    if not any(x[1] for x in t):
        return []
    sentences, start = [], 0
    for i in range(len(t)):
        if _sentence_end(t, i):
            sentences.append((start, i + 1))
            start = i + 1
    if start < len(t):
        if sentences and not any(x[1] for x in t[start:]):
            sentences[-1] = (sentences[-1][0], len(t))
        else:
            sentences.append((start, len(t)))
    pieces = []
    for a, b in sentences:
        if _words(t, a, b) > s["max_words"]:
            pieces += _cut(t, a, b, s)
            continue
        if not s["one_per_sentence"] and pieces:
            first, last = pieces[-1]
            spoken = next((i for i in range(last - 1, first - 1, -1) if not t[i][2]), last - 1)
            if _sentence_end(t, spoken) and _words(t, first, last) + _words(t, a, b) <= s["max_words"]:
                pieces[-1] = (first, b)
                continue
        pieces.append((a, b))
    return [p for p in (_render(t, a, b, tone, s) for a, b in pieces) if p]


def plan(script, tone="normal", settings=None, pronunciations=()):
    s = {**DEFAULTS, **(settings or {})}
    out, buffer, tones = [], "", [tone]

    def flush(pause, reason):
        nonlocal buffer
        pieces = _segments(buffer, tones[-1], s)
        buffer = ""
        if not pieces:
            # Two boundaries in a row: the longer pause wins.
            if pause is not None and out and (reason == "explicit" or pause > out[-1]["pause_after_ms"]):
                out[-1].update(pause_after_ms=pause, reason=reason)
            return
        if pause is not None:
            pieces[-1].update(pause_after_ms=pause, reason=reason)
        out.extend(pieces)

    for kind, value in parse(script)[0]:
        if kind == "text":
            for i, paragraph in enumerate(re.split("\r\n|[\n\r\u2028\u2029]", value)):
                if i:
                    flush(s["paragraph_pause"], "paragraph")
                text = normalize(paragraph, pronunciations)
                if paragraph[:1].isspace() and buffer and not buffer.endswith(" "):
                    buffer += " "
                buffer += text
                if paragraph[-1:].isspace() and text:
                    buffer += " "
        elif kind == "hint":
            buffer += f" <p:{value}> "
        elif kind == "pause":
            flush(value, "explicit")
        elif kind == "split":
            flush(None, "sentence")
        elif kind == "tone_start":
            flush(None, "toneChange")
            tones.append(value)
        else:
            flush(None, "toneChange")
            if len(tones) > 1:
                tones.pop()
    flush(None, "end")
    if out and out[-1]["reason"] != "explicit":
        out[-1].update(pause_after_ms=0, reason="end")
    for segment in out:
        segment["words"] = word_count(segment["text"])
    return out


# -- checking ----------------------------------------------------------------------

def words(text, pronunciations=()):
    plain = normalize(re.sub(r"<p:\d+>", " ", text), pronunciations).lower().replace("'", "")
    return [w for w in re.split(r"[\W_]+", plain) if w and w not in ("um", "uh", "uhm", "hmm", "mm", "ah", "er")]


def error_rate(expected, heard, pronunciations=()):
    """Edits needed / words expected."""
    a, b = words(expected, pronunciations), words(heard, pronunciations)
    if not a:
        return 1.0 if b else 0.0
    row = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        diagonal, row[0] = row[0], i
        for j, other in enumerate(b, 1):
            substitute = diagonal + (word != other)
            diagonal, row[j] = row[j], min(substitute, row[j] + 1, row[j - 1] + 1)
    return row[-1] / len(a)
