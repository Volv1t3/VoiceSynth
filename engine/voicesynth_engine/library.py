"""Browse extracted game voice assets (.fuz, .xwm, .wav) without loading them."""

import hashlib
import os
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, lip, paths

KINDS = (".fuz", ".xwm", ".wav")
_index = {}  # root -> [(relative path with /, size)]


def scan(root: str, refresh: bool = False) -> list:
    base = Path(root)
    if not base.is_dir():
        raise ValueError(f"Not a folder: {root}")
    if refresh or root not in _index:
        found = []
        for folder, _, names in os.walk(base):
            for name in names:
                if name.lower().endswith(KINDS):
                    full = os.path.join(folder, name)
                    found.append((Path(full).relative_to(base).as_posix(), os.path.getsize(full)))
        _index[root] = sorted(found)
    return _index[root]


def search(root: str, query: str = "", voice_type: str = "", offset: int = 0, limit: int = 100,
           refresh: bool = False) -> dict:
    """One page of files. Every word of `query` must appear somewhere in the path."""
    files = scan(root, refresh)
    words = query.lower().split()
    kinds = {}
    matches = []
    for rel, size in files:
        parts = rel.split("/")
        folder = parts[-2] if len(parts) > 1 else ""
        low = rel.lower()
        if not all(w in low for w in words):
            continue
        kinds[folder] = kinds.get(folder, 0) + 1
        if not voice_type or folder == voice_type:
            matches.append((rel, size, folder))
    limit = max(1, min(int(limit), 500))
    page = matches[int(offset): int(offset) + limit]
    return {"total": len(matches), "indexed": len(files),
            "voice_types": [{"name": k, "count": v} for k, v in sorted(kinds.items())],
            "files": [{"path": rel, "name": rel.rsplit("/", 1)[-1], "voice_type": folder, "size": size}
                      for rel, size, folder in page]}


def resolve(root: str, rel: str) -> Path:
    """A file inside `root`; anything that escapes it is refused."""
    base = Path(root).resolve()
    path = (base / rel).resolve()
    if base not in path.parents or path.suffix.lower() not in KINDS or not path.is_file():
        raise ValueError(f"No such voice file: {rel}")
    return path


def preview(path) -> Path:
    """A WAV copy a browser or AVFoundation can play, made once per version of the file."""
    path = Path(path)
    stamp = f"{path.resolve()}|{path.stat().st_mtime_ns}|{path.stat().st_size}"
    out = paths.DATA_DIR / "previews" / "library" / (hashlib.sha1(stamp.encode()).hexdigest()[:20] + ".wav")
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out), audio.load(path), audio.RATE, subtype="PCM_16")
    return out


def lip_bytes(path: Path) -> bytes:
    if path.suffix.lower() == ".fuz":
        data = path.read_bytes()
        audio.unpack_fuz(data)  # raises on anything that isn't a .fuz
        return data[12: 12 + int.from_bytes(data[8:12], "little")]
    sibling = path.with_suffix(".lip")
    return sibling.read_bytes() if sibling.is_file() else b""


def inspect(path, columns: int = 600) -> dict:
    """Waveform and mouth movement of one line, ready to draw."""
    path = Path(path)
    wav = preview(path)
    x, rate = sf.read(str(wav), dtype="float32")
    duration = len(x) / rate
    step = max(1, int(np.ceil(len(x) / columns)))
    peaks = [float(np.max(np.abs(x[i: i + step]))) for i in range(0, len(x), step)]
    result = {"audio": str(wav), "duration": duration, "waveform": peaks, "has_lip": False,
              "lip": None, "lip_error": "", "offset_ms": None, "match": None}
    data = lip_bytes(path)
    if not data:
        result["lip_error"] = "This file carries no lip data."
        return result
    result["has_lip"] = True
    try:
        decoded = lip.decode(data)
    except ValueError as error:
        result["lip_error"] = str(error)
        return result
    result["lip"] = decoded
    result["offset_ms"], result["match"] = lip.sync(decoded, x, rate)
    return result
