"""The one folder where finished work is kept: Voices, Audio and Lips.

A line's .wav and its .lip/.xwm/.fuz share a name, so they are easy to match.
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

from . import settings

KINDS = ("Voices", "Audio", "Lips")
INSTALLED = ("EvolvLabs", "VoiceSynth")


def _writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def root() -> Path:
    """Chosen in settings; else Program Files (if set up for this user); else beside the app."""
    chosen = os.environ.get("VOICESYNTH_OUTPUT") or settings.load()["output_dir"]
    if chosen:
        return Path(chosen)
    if os.name == "nt":
        program_files = os.environ.get("ProgramFiles(x86)")
        # Ordinary programs may not write there, so only use it when someone has allowed it.
        if program_files and Path(program_files, *INSTALLED).is_dir() and _writable(Path(program_files, *INSTALLED)):
            return Path(program_files, *INSTALLED)
        if getattr(sys, "frozen", False):
            # Next to the app's folder, not in it: replacing the app must not delete your work.
            beside = Path(sys.executable).resolve().parent.parent / "VoiceSynth Files"
            if _writable(beside):
                return beside
    return Path.home() / "Documents" / "VoiceSynth"


def folder(kind: str) -> Path:
    if kind not in KINDS:
        raise ValueError(f"Unknown output folder: {kind}")
    path = root() / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_name(name: str) -> str:
    """A file name, never a path."""
    cleaned = "".join(c if c.isalnum() or c in "_-. " else "_" for c in str(name)).strip(". ")
    return cleaned[:120] or "line"


def keep(kind: str, source, name: str = "") -> Path:
    """Copy a result into the output folder, replacing an earlier one of the same name."""
    source = Path(source)
    target = folder(kind) / (safe_name(name or source.stem) + source.suffix.lower())
    if source.resolve() != target.resolve():
        shutil.copyfile(source, target)
    return target
