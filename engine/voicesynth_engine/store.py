"""Cloned voices on disk: voices/<id>/{profile.json, reference.wav, clips/, caramel.safetensors}."""

import json
import re
import shutil
import time
import unicodedata
from pathlib import Path

import soundfile as sf

from . import audio, paths


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "voice"


def folder(profile_id: str) -> Path:
    if slug(profile_id) != profile_id:
        raise ValueError(f"Bad voice id: {profile_id!r}")
    return paths.VOICES_DIR / profile_id


def read(profile_id: str) -> dict:
    path = folder(profile_id) / "profile.json"
    if not path.exists():
        raise ValueError(f"No voice called {profile_id!r}")
    profile = json.loads(path.read_text())
    profile["id"] = profile_id
    profile["reference_path"] = str(folder(profile_id) / "reference.wav")
    profile["baked"] = (folder(profile_id) / "caramel.safetensors").exists()
    return profile


def list_all() -> list:
    if not paths.VOICES_DIR.exists():
        return []
    return [read(p.parent.name) for p in sorted(paths.VOICES_DIR.glob("*/profile.json"))]


def write(profile_id: str, **changes) -> dict:
    path = folder(profile_id) / "profile.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data.update(changes)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    return read(profile_id)


def create(name: str, clips: list, source: str = "") -> dict:
    if not name.strip():
        raise ValueError("Give the voice a name.")
    if not clips:
        raise ValueError("Add at least one clip.")
    loaded = [audio.load(c) for c in clips]
    reference, seconds, used = audio.build_reference(loaded, audio.RATE)
    if seconds < 3:
        raise ValueError(f"Only {seconds:.1f} s of usable speech. Aim for 10 s or more.")

    base, n = slug(name), 2
    profile_id = base
    while folder(profile_id).exists():
        profile_id, n = f"{base}-{n}", n + 1
    home = folder(profile_id)
    try:
        (home / "clips").mkdir(parents=True)
        for i, x in enumerate(loaded):
            sf.write(str(home / "clips" / f"{i + 1:03d}.wav"), x, audio.RATE, subtype="PCM_16")
        sf.write(str(home / "reference.wav"), reference, audio.RATE, subtype="PCM_24")
        return write(profile_id, name=name.strip(), source=source, created=time.strftime("%Y-%m-%dT%H:%M:%S"),
                     clip_count=len(clips), clips_used=len(used), reference_seconds=round(seconds, 2))
    except Exception:
        shutil.rmtree(home, ignore_errors=True)
        raise


def delete(profile_id: str) -> None:
    read(profile_id)  # raises if it isn't a voice
    shutil.rmtree(folder(profile_id))
