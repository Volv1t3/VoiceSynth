"""Reading, cleaning, joining and exporting audio. No ML in here."""

import shutil
import struct
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

RATE = 48000


def ffmpeg() -> str:
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "ffmpeg.exe" if hasattr(sys, "_MEIPASS") else None
    for candidate in (bundled, shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if candidate and Path(candidate).exists():
            return candidate
    raise RuntimeError("ffmpeg is missing. Install it with: brew install ffmpeg")


def unpack_fuz(data: bytes) -> bytes:
    """A .fuz is a header, lip-sync data, then an xWMA file. Returns the xWMA part."""
    if data[:4] != b"FUZE" or len(data) < 12:
        raise ValueError("Not a valid .fuz file")
    lip_size = struct.unpack_from("<I", data, 8)[0]
    audio = data[12 + lip_size:]
    if audio[:4] != b"RIFF":
        raise ValueError("This .fuz file has no audio in it")
    return audio


def load(path, rate: int = RATE) -> np.ndarray:
    """Any clip as mono float32 at `rate`, including game .fuz and .xwm files."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Clip not found: {path}")
    suffix = path.suffix.lower()
    if suffix in (".wav", ".flac", ".ogg", ".mp3", ".aif", ".aiff"):
        try:
            x, sr = sf.read(str(path), dtype="float32", always_2d=True)
            return resample(x.mean(axis=1), sr, rate)
        except sf.LibsndfileError:
            pass  # odd codec inside the container; let ffmpeg try
    with tempfile.TemporaryDirectory() as tmp:
        source = path
        if suffix == ".fuz":
            source = Path(tmp) / "voice.xwm"
            source.write_bytes(unpack_fuz(path.read_bytes()))
        run = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-i", str(source), "-vn", "-ac", "1",
                              "-ar", str(rate), "-f", "f32le", "-"], capture_output=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if run.returncode or not run.stdout:
        raise ValueError(f"Could not read {path.name}: {run.stderr.decode(errors='replace').strip()[:200]}")
    return np.frombuffer(run.stdout, "<f4").copy()


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(x) == 0:
        return np.asarray(x, dtype=np.float32)
    f = Fraction(dst, src)
    return signal.resample_poly(x, f.numerator, f.denominator).astype(np.float32)


def frame_db(x: np.ndarray, rate: int, ms: int = 10) -> np.ndarray:
    size = rate * ms // 1000
    n = len(x) // size
    if n == 0:
        return np.array([-120.0])
    rms = np.sqrt(np.mean(x[: n * size].reshape(n, size).astype(np.float64) ** 2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-6))


def speech_mask(x: np.ndarray, rate: int, ms: int = 10) -> np.ndarray:
    """Frames that hold speech: clearly above the noise floor and near the speech level."""
    db = frame_db(x, rate, ms)
    floor, level = np.percentile(db, 10), np.percentile(db, 95)
    return (db > max(level - 32, min(floor + 8, level - 12))) & (db > -60)


def speech_regions(x: np.ndarray, rate: int, max_gap: float = 0.35, max_len: float = 12.0) -> list:
    """(start, end) sample ranges of phrases, joining gaps shorter than `max_gap`."""
    idx = np.flatnonzero(speech_mask(x, rate))
    if len(idx) == 0:
        return []
    frame = rate // 100
    regions, begin, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        long_enough = (i - begin) / 100 > max_len and i - prev > 8
        if (i - prev) / 100 > max_gap or long_enough:
            regions.append((begin, prev + 1))
            begin = i
        prev = i
    regions.append((begin, prev + 1))
    pad = 5
    return [(max(0, (a - pad) * frame), min(len(x), (b + pad) * frame)) for a, b in regions if b - a >= 15]


def trim(x: np.ndarray, rate: int, pad: float = 0.03) -> np.ndarray:
    """Remove silence at both ends so inserted pauses have the length they claim."""
    idx = np.flatnonzero(speech_mask(x, rate))
    if len(idx) == 0:
        return x
    frame = rate // 100
    a = max(0, idx[0] * frame - int(pad * rate))
    b = min(len(x), (idx[-1] + 1) * frame + int(pad * 2 * rate))
    y = np.array(x[a:b], dtype=np.float32)
    n = min(len(y) // 2, int(0.008 * rate))
    if n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)
        y[:n] *= ramp
        y[-n:] *= ramp[::-1]
    return y


def loudness(x: np.ndarray, rate: int, target: float = -16.0, ceiling_db: float = -1.35) -> np.ndarray:
    """Bring a take to Caramel-2's own output loudness so mixed engines match."""
    import pyloudnorm

    padded = np.pad(x, (0, max(0, int(rate * 0.45) - len(x)))).astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        now = pyloudnorm.Meter(rate).integrated_loudness(padded)
    gain = 10 ** (min(24.0, target - now) / 20) if np.isfinite(now) else 1.0
    y = x * gain
    peak, ceiling = float(np.max(np.abs(y), initial=0)), 10 ** (ceiling_db / 20)
    return (y * min(1.0, ceiling / peak) if peak > 0 else y).astype(np.float32)


def measure(x: np.ndarray, rate: int) -> dict:
    """What decides whether a clip is a good cloning reference."""
    db, mask = frame_db(x, rate), speech_mask(x, rate)
    speech = float(np.median(db[mask])) if mask.any() else -120.0
    quiet = db[~mask]
    noise = float(np.percentile(quiet, 50)) if len(quiet) >= 5 else float(np.percentile(db, 2))
    peak = float(np.max(np.abs(x), initial=0))
    clipped = float(np.mean(np.abs(x) >= max(0.985, peak * 0.999))) if peak > 0.9 else 0.0
    # Energy above 7 kHz says whether the source was wideband or a telephone-like recording.
    f, p = signal.welch(x, rate, nperseg=min(2048, max(16, len(x))))
    high = float(p[f > 7000].sum() / max(p.sum(), 1e-12))
    return {
        "duration": len(x) / rate,
        "speech_seconds": float(mask.sum()) / 100,
        "snr_db": max(0.0, speech - noise),
        "clipped": clipped,
        "high_band": high,
    }


def advice(m: dict) -> list:
    notes = []
    if m["speech_seconds"] < 1.0:
        notes.append("Under a second of speech")
    if m["snr_db"] < 15:
        notes.append("Noisy, or has music or effects behind the voice")
    if m["clipped"] > 0.001:
        notes.append("Distorted: peaks are clipped")
    return notes


def build_reference(clips: list, rate: int, target: float = 24.0, limit: float = 30.0):
    """Best phrases from many clips, joined into one reference.

    VoxCPM2 wants 5-30 s of clean speech. More input than that helps because there
    is more to choose from, not because the model listens to all of it.
    """
    phrases = []
    for clip_index, x in enumerate(clips):
        for a, b in speech_regions(x, rate):
            piece = x[a:b]
            m = measure(piece, rate)
            seconds = len(piece) / rate
            whole = measure(x, rate)["snr_db"]
            score = min(whole, 40) / 40 - 40 * min(m["clipped"], 0.02) + min(seconds, 6) / 6
            phrases.append((score, clip_index, a, piece, seconds))
    if not phrases:
        raise ValueError("No speech was found in these clips.")
    chosen, total = [], 0.0
    for p in sorted(phrases, key=lambda p: -p[0]):
        if total >= target:
            break
        if total + p[4] <= limit:
            chosen.append(p)
            total += p[4]
    if not chosen:  # a single phrase longer than the limit
        p = max(phrases, key=lambda p: p[0])
        chosen, total = [(*p[:3], p[3][: int(limit * rate)], limit)], limit
    chosen.sort(key=lambda p: (p[1], p[2]))
    gap = np.zeros(int(0.15 * rate), dtype=np.float32)
    parts = []
    for p in chosen:
        level = np.sqrt(np.mean(p[3].astype(np.float64) ** 2)) + 1e-9
        gain = min(0.08 / level, 0.95 / (np.max(np.abs(p[3])) + 1e-9))
        parts += [(p[3] * gain).astype(np.float32), gap]
    return np.concatenate(parts[:-1]), total, sorted({p[1] for p in chosen})


def assemble(segments: list, output, rate: int = 44100, subtype: str = "PCM_16") -> float:
    """Join takes with exact pauses. The default format is what game voice tools expect."""
    if subtype not in ("PCM_16", "PCM_24"):
        raise ValueError(f"Unsupported sample format: {subtype}")
    if not segments:
        raise ValueError("There is nothing to join yet.")
    parts = []
    for i, s in enumerate(segments):
        parts.append(trim(load(s["path"], RATE), RATE))
        if i < len(segments) - 1:
            parts.append(np.zeros(int(RATE * max(0, s.get("pause_after_ms", 0)) / 1000), dtype=np.float32))
    y = np.clip(resample(np.concatenate(parts), RATE, rate), -1, 1)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output), y, rate, subtype=subtype)
    return len(y) / rate
