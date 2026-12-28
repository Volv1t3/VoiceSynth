"""Read Bethesda .lip animation, for checking that mouths move when the voice does.

Layout from OpenFaceFX's reverse engineering (MIT, https://github.com/OpenFaceFX/OpenFaceFX,
tools/lip_codec_research.py): a 24-byte header, then curve values on a 30 fps grid of
fixed "slots", with `00 nn 00` markers that skip nn/4 empty slots. It was checked there on
Skyrim files. Which slot drives which mouth shape is unknown, so only *when* and *how much*
the face moves is reported.
"""

import math
import struct

import numpy as np

FPS = 30
STRIDE = {16: 33, 43: 60}  # header target count -> slots per frame: Skyrim, Fallout 4


def decode(data: bytes) -> dict:
    if len(data) < 28:
        raise ValueError("The lip data is too short to read.")
    version, _, _, frames, _, first, targets, _ = struct.unpack_from("<IIIHHiHH", data, 0)
    stride = STRIDE.get(targets)
    if version != 1 or stride is None or not 0 < frames or not -90 <= first <= 0:
        raise ValueError(f"Unknown .lip layout (version {version}, {targets} targets), so it can't be drawn.")
    curves, at, position = {}, 24, 0
    while at + 4 <= len(data):
        raw = data[at: at + 4]
        value = struct.unpack("<f", raw)[0]
        at, width = at + 4, 1
        if data[at: at + 4] == raw:  # a value stored with an equal tangent
            at, width = at + 4, 2
        skip = 0
        if at + 3 <= len(data) and data[at] == 0 and data[at + 2] == 0 and data[at + 1] and data[at + 1] % 4 == 0:
            skip, at = data[at + 1] // 4, at + 3
        row, slot = divmod(position, stride)
        if row >= frames + 1 or not math.isfinite(value):
            raise ValueError("The lip data doesn't follow the expected grid, so it can't be drawn.")
        curves.setdefault(slot, {})[row] = value
        position += width + skip
    activity = np.zeros(frames)
    drawn = {}
    for slot, keys in curves.items():
        series = np.zeros(frames)
        for row, value in keys.items():
            if row < frames and 0.0 <= value <= 1.0001:
                series[row] = value
        if series.max() > 0.01:
            drawn[slot] = series
            activity = np.maximum(activity, series)
    busiest = sorted(drawn, key=lambda s: -drawn[s].sum())[:8]
    return {"fps": FPS, "start": first / FPS, "activity": [round(float(v), 3) for v in activity],
            "curves": [{"slot": s, "values": [round(float(v), 3) for v in drawn[s]]} for s in sorted(busiest)]}


def sync(decoded: dict, audio: np.ndarray, rate: int):
    """(milliseconds the mouth lags the voice, correlation at that lag). None if either is flat."""
    hop = rate / FPS
    loud = np.array([np.sqrt(np.mean(audio[int(i * hop): int((i + 1) * hop)] ** 2) + 1e-12)
                     for i in range(int(len(audio) / hop))])
    first = round(decoded["start"] * FPS)
    mouth = np.array(decoded["activity"])
    mouth = mouth[-first:] if first < 0 else mouth
    n = max(len(loud), len(mouth))
    loud, mouth = np.pad(loud, (0, n - len(loud))), np.pad(mouth, (0, n - len(mouth)))
    if n < 10 or loud.std() < 1e-6 or mouth.std() < 1e-6:
        return None, None
    scores = {}
    for lag in range(-15, 16):
        a, b = (loud[: n - lag], mouth[lag:]) if lag >= 0 else (loud[-lag:], mouth[: n + lag])
        if len(a) >= 10 and a.std() > 1e-6 and b.std() > 1e-6:
            scores[lag] = float(np.corrcoef(a, b)[0, 1])
    if not scores:
        return None, None
    lag = max(scores, key=scores.get)
    return round(lag * 1000 / FPS), round(scores[lag], 3)
