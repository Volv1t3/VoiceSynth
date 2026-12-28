"""Read Bethesda .lip animation: what the face does on each frame of a voice line.

A .lip is three uint32 (version, unpacked size, flags) and a body. When flag 1 is set the
body has its zero bytes packed: a 00 is followed by a uint16 saying how many zeros it
stands for. Unpacked, the body is the frame count, the start frame (zero or negative: the
face starts moving before the audio), the target count, and then one row of float32 per
frame on a 30 fps grid. Checked against Fallout 76's own files.

Rows are wider than the target count (43 speech targets have 60 columns; the rest are not
mouth shapes). Robots have one column, creatures 16.
"""

import math
import struct

import numpy as np

FPS = 30
# The first 16 targets are the mouth shapes, confirmed by running spoken test words through
# the Creation Kit's LipGenerator. For each: how open the mouth is (0..1), and how wide
# (1, lips spread) or rounded (-1, puckered) it is.
SHAPES = (("Aah", .7, 0), ("BigAah", 1, 0), ("BMP", 0, 0), ("ChJSh", .25, -.5), ("DST", .2, .3),
          ("Eee", .25, 1), ("Eh", .5, .5), ("FV", .1, .2), ("I", .4, .4), ("K", .35, 0),
          ("N", .25, .1), ("Oh", .65, -.7), ("OohQ", .3, -1), ("R", .3, -.5), ("Th", .25, 0),
          ("W", .2, -.9))
LARGEST = 8_000_000  # no real line unpacks to more; refuse rather than fill memory


def _unpack(body: bytes) -> bytes:
    out, at = bytearray(), 0
    while at < len(body):
        zero = body.find(0, at)
        if zero < 0:
            out += body[at:]
            break
        out += body[at:zero]
        if zero + 3 > len(body):  # a cut-off run at the very end
            break
        out += bytes(int.from_bytes(body[zero + 1: zero + 3], "little"))
        if len(out) > LARGEST:
            raise ValueError("The lip data is implausibly large.")
        at = zero + 3
    return bytes(out)


def grid(data: bytes):
    """(start frame, target count, rows of values: frames x columns)."""
    if len(data) < 12:
        raise ValueError("The lip data is too short to read.")
    if data[:4] == b"TOM3":  # some Fallout 4 lines, mostly main characters
        raise ValueError("This line uses Fallout 4's TOM3 face animation, whose channels aren't known yet, "
                         "so its mouth can't be drawn. The audio still plays.")
    version, _, flags = struct.unpack_from("<III", data, 0)
    body = _unpack(data[12:]) if flags & 1 else data[12:]
    if version != 1 or len(body) < 16:
        raise ValueError(f"Unknown .lip layout (version {version}), so it can't be drawn.")
    frames, first, targets = struct.unpack_from("<IiI", body, 0)
    values = (len(body) - 12) // 4
    columns = values // frames if frames else 0
    if not columns or values != frames * columns or columns < targets or not -900 <= first <= 0:
        raise ValueError("This .lip layout isn't recognised, so it can't be drawn.")
    rows = np.frombuffer(body, "<f4", offset=12, count=values).reshape(frames, columns)
    return first, targets, rows


def decode(data: bytes) -> dict:
    first, targets, rows = grid(data)
    # Weights run from 0 to 1. Targets past the 16 mouth shapes aren't speech, so leave them out.
    weights = np.nan_to_num(rows[:, :min(targets, len(SHAPES))].astype(np.float64))
    weights = np.where((weights >= 0) & (weights <= 1.0001), weights, 0.0)
    drawn = [s for s in range(weights.shape[1]) if weights[:, s].max() > 0.01]
    activity = weights[:, drawn].max(axis=1) if drawn else np.zeros(len(weights))
    if targets == 1:  # robots: one value, how loud the face is
        mouth = np.stack([activity, np.zeros(len(activity))], axis=1)
    else:
        poses = np.array([(o, w) for _, o, w in SHAPES])[: weights.shape[1]]
        # Overlapping shapes blend; a lone weak one only moves the mouth part of the way.
        mouth = (weights @ poses) / np.maximum(1.0, weights.sum(axis=1))[:, None]
    return {"fps": FPS, "start": first / FPS, "targets": targets,
            "activity": [round(float(v), 3) for v in activity],
            "mouth": [[round(float(o), 3), round(float(w), 3)] for o, w in mouth],
            "curves": [{"slot": s, "name": SHAPES[s][0] if targets > 1 else "Voice",
                        "values": [round(float(v), 3) for v in weights[:, s]]} for s in drawn]}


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
