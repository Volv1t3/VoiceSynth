import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from voicesynth_engine import paths  # noqa: E402


def phrase(seconds, rate=48000, pitch=140, level=0.3, noise=0.0005, seed=0):
    """Speech-like test signal: harmonics with syllable-rate loudness, plus noise."""
    t = np.arange(int(seconds * rate)) / rate
    x = sum(np.sin(2 * np.pi * pitch * k * t) / k for k in range(1, 12))
    x *= 0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)
    return (level * x / np.abs(x).max() + np.random.default_rng(seed).normal(0, noise, len(t))).astype(np.float32)


def quiet(seconds, rate=48000, noise=0.0005):
    return np.random.default_rng(9).normal(0, noise, int(seconds * rate)).astype(np.float32)


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "VOICES_DIR", tmp_path / "voices")
    return tmp_path
