"""Browse game voice assets (.fuz, .xwm, .wav) without loading them.

A library is a folder of extracted files, or a .ba2 archive read in place.
"""

import base64
import hashlib
import os
import struct
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, ba2, link, lip, outputs, paths, settings

KINDS = (".fuz", ".xwm", ".wav")
_index = {}  # root -> [(relative path with /, size)]
_archives = {}  # .ba2 root -> its entries


def is_archive(root) -> bool:
    return str(root).lower().endswith(".ba2") and Path(root).is_file()


PEER = "peer://"


def local_roots() -> list:
    """This computer's libraries: the added folders, then our own output folder."""
    roots = list(settings.load()["libraries"])
    mine = outputs.root()
    if mine.is_dir() and str(mine) not in roots:
        roots.append(str(mine))
    return roots


def roots() -> list:
    """Everything browsable: ours, then the linked computer's as peer://<number>/<name>."""
    theirs = link.hub.peer.get("libraries", []) if link.hub.connected else []
    return local_roots() + [f"{PEER}{i}/{str(n).replace('/', '_')}" for i, n in enumerate(theirs)]


def label(root: str) -> str:
    if root == str(outputs.root()):
        return "VoiceSynth Files"
    return Path(root).name or root


def is_peer(root) -> bool:
    return str(root).startswith(PEER)


def _theirs(root: str) -> int:
    return int(root[len(PEER):].split("/", 1)[0])


def _fetch(root: str, rel: str) -> Path:
    """Bring one of the linked computer's files here."""
    base = (paths.DATA_DIR / "peer" / hashlib.sha1(root.encode()).hexdigest()[:20]).resolve()
    out = (base / rel).resolve()
    if base not in out.parents or out.suffix.lower() not in KINDS:
        raise ValueError(f"No such voice file: {rel}")
    got = link.hub.request("file", {"library": _theirs(root), "path": rel})
    out.parent.mkdir(parents=True, exist_ok=True)
    for path, data in ((out, got["data"]), (out.with_suffix(".lip"), got.get("lip"))):
        if data:
            content = base64.b64decode(data)
            # Leave an unchanged file alone, so its preview is not made again.
            if not path.is_file() or path.read_bytes() != content:
                path.write_bytes(content)
    return out


def scan(root: str, refresh: bool = False) -> list:
    base = Path(root)
    if is_archive(root):
        if refresh or root not in _index:
            _archives[root] = ba2.entries(root)
            _index[root] = sorted((name, e[2]) for name, e in _archives[root].items()
                                  if name.lower().endswith(KINDS))
        return _index[root]
    if not base.is_dir():
        raise ValueError(f"Not a folder or .ba2 archive: {root}")
    if refresh or root not in _index or root == str(outputs.root()):  # ours changes as we work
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
    if is_peer(root):
        return link.hub.request("search", {"library": _theirs(root), "query": query, "voice_type": voice_type,
                                           "offset": offset, "limit": limit, "refresh": refresh})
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


def _unpack(root: str, rel: str) -> Path:
    """Copy one archive entry, and the .lip beside it, to a cache folder. Returns that folder."""
    scan(root)
    stamp = f"{Path(root).resolve()}|{Path(root).stat().st_mtime_ns}"
    base = (paths.DATA_DIR / "ba2" / hashlib.sha1(stamp.encode()).hexdigest()[:20]).resolve()
    for name in (rel, rel.rsplit(".", 1)[0] + ".lip"):
        entry = _archives[root].get(name)
        out = (base / name).resolve()
        if entry and base in out.parents and not out.exists():
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(ba2.read(root, entry))
    return base


def resolve(root: str, rel: str) -> Path:
    """A file inside `root`; anything that escapes it is refused."""
    if is_peer(root):
        return _fetch(root, rel)
    base = _unpack(root, rel) if is_archive(root) else Path(root).resolve()
    path = (base / rel).resolve()
    if base not in path.parents or path.suffix.lower() not in KINDS or not path.is_file():
        raise ValueError(f"No such voice file: {rel}")
    return path


def seconds(path) -> float:
    """A clip's length, read from its header without decoding it."""
    path = Path(path)
    if path.suffix.lower() == ".wav":
        return sf.info(str(path)).duration
    data = path.read_bytes()
    if path.suffix.lower() == ".fuz":
        data = audio.unpack_fuz(data)
    chunks, at = {}, 12
    while at + 8 <= len(data):
        name, size = data[at: at + 4], int.from_bytes(data[at + 4: at + 8], "little")
        chunks[name] = data[at + 8: at + 8 + size]
        at += 8 + size + size % 2
    if len(chunks.get(b"fmt ", b"")) < 16 or b"data" not in chunks:
        raise ValueError(f"Unreadable audio header: {path.name}")
    _, channels, rate, per_second = struct.unpack_from("<HHII", chunks[b"fmt "])
    if len(chunks.get(b"dpds", b"")) >= 4:  # xWMA: total decoded bytes of 16-bit audio
        return int.from_bytes(chunks[b"dpds"][-4:], "little") / max(1, 2 * channels * rate)
    return len(chunks[b"data"]) / max(1, per_second)


def voice_clips(root: str, voice_type: str, target: float = 60.0, limit: int = 40) -> dict:
    """The longest lines of one game voice: enough material to clone it from.

    Game lines are short, so a voice is built from many. Cloning then picks the best
    phrases out of these.
    """
    if is_peer(root):
        found = link.hub.request("voice_clips", {"library": _theirs(root), "voice_type": voice_type,
                                                 "target": target})
        for clip in found["clips"]:
            clip["file"] = str(resolve(root, clip["path"]))
        return found
    lines = {}
    for rel, size in scan(root):
        parts = rel.split("/")
        if (parts[-2] if len(parts) > 1 else "") == voice_type:
            lines.setdefault(rel.rsplit(".", 1)[0].lower(), (size, rel))  # one copy of each line
    found = []
    # Size stands in for length, to avoid opening tens of thousands of files.
    for _, rel in sorted(lines.values(), reverse=True)[: limit * 3]:
        try:
            path = resolve(root, rel)
            found.append((seconds(path), rel, str(path)))
        except (ValueError, OSError, RuntimeError):
            continue  # one damaged file shouldn't hide the voice
    clips, total = [], 0.0
    for length, rel, file in sorted(found, reverse=True):
        if total >= target or len(clips) >= limit:
            break
        clips.append({"path": rel, "name": rel.rsplit("/", 1)[-1], "file": file, "seconds": round(length, 2)})
        total += length
    if not clips:
        raise ValueError(f"No readable clips for the voice {voice_type!r}.")
    return {"voice_type": voice_type, "clips": clips, "seconds": round(total, 1)}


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
