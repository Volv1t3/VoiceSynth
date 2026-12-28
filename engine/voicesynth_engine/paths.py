import os
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent.parent
CARAMEL_DIR = Path(os.environ.get("CARAMEL_DIR", ENGINE_DIR / "vendor" / "caramel-2"))
MODELS_DIR = Path(os.environ.get("VOICESYNTH_MODELS", ENGINE_DIR / "models"))
VOXCPM_DIR = MODELS_DIR / "VoxCPM2"
WHISPER_DIR = MODELS_DIR / "whisper"
_HOME_DATA = (Path(os.environ["APPDATA"]) / "VoiceSynth" if os.name == "nt" and "APPDATA" in os.environ
              else Path.home() / "Library/Application Support/VoiceSynth")
DATA_DIR = Path(os.environ.get("VOICESYNTH_DATA", _HOME_DATA))
VOICES_DIR = DATA_DIR / "voices"


def has_weights(folder: Path) -> bool:
    return any(folder.glob("*.safetensors")) or any(folder.glob("*.npz"))


def caramel_installed() -> bool:
    return (CARAMEL_DIR / "caramel.py").exists() and (CARAMEL_DIR / "weights" / "model.safetensors").exists()
