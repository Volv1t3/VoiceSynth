"""The models. Each loads on first use and stays in memory."""

import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, baker, paths, store

CARAMEL_VOICES = ("caramel-2-female", "caramel-2-male")


class Models:
    def __init__(self):
        self._caramel = self._voxcpm = self._whisper = None

    # -- loading -----------------------------------------------------------

    @property
    def caramel(self):
        if self._caramel is None:
            if not paths.caramel_installed():
                raise RuntimeError("Caramel-2 isn't installed. Run scripts/setup.sh.")
            sys.path.insert(0, str(paths.CARAMEL_DIR))
            import mlx.core as mx
            from caramel import CaramelEngine

            # Caramel caps MLX at 6 GB for the whole process, which would starve VoxCPM2.
            before = mx.set_memory_limit(6 * 1024**3)
            self._caramel = CaramelEngine()
            mx.set_memory_limit(before)
            for profile in store.list_all():
                if profile["baked"]:
                    self._attach(profile["id"])
        return self._caramel

    @property
    def voxcpm(self):
        if self._voxcpm is None:
            if not paths.has_weights(paths.VOXCPM_DIR):
                raise RuntimeError("VoxCPM2 isn't installed. Run scripts/setup.sh.")
            from mlx_audio.tts.utils import load

            self._voxcpm = load(paths.VOXCPM_DIR)
        return self._voxcpm

    @property
    def whisper(self):
        if self._whisper is None:
            if not paths.has_weights(paths.WHISPER_DIR):
                raise RuntimeError("The speech checker (Whisper) isn't installed. Run scripts/setup.sh.")
            from mlx_audio.stt.utils import load

            self._whisper = load(paths.WHISPER_DIR)
        return self._whisper

    # -- speaking ----------------------------------------------------------

    def generate(self, voice: str, text: str, tone: str, direction: str, seed: int, best_of: int, output: Path) -> float:
        engine, _, name = voice.partition(":")
        if engine == "caramel":
            return self._caramel_generate(name, text, tone, seed, best_of, output)
        if engine == "voxcpm2":
            return self._voxcpm_generate(name, text, tone, direction, seed, output)
        raise ValueError(f"Unknown voice: {voice!r}")

    def _caramel_generate(self, name, text, tone, seed, best_of, output) -> float:
        engine = self.caramel
        if name not in engine.voices:
            raise ValueError(f"Caramel has no voice called {name!r}. Bake it first.")
        _, seconds, _ = engine.generate(text, voice=name, seed=seed, style=tone, best_of=best_of, output=output)
        return seconds

    def _voxcpm_generate(self, name, text, tone, direction, seed, output) -> float:
        import mlx.core as mx

        style = ", ".join(s for s in (tone_description(tone), direction.strip()) if s)
        mx.random.seed(seed)
        result = next(self.voxcpm.generate(text=pauses_as_punctuation(text), instruct=style or None,
                                           ref_audio=store.read(name)["reference_path"],
                                           inference_timesteps=16, cfg_value=2.0))
        rate = self.voxcpm.sample_rate
        y = audio.loudness(np.array(result.audio.astype(mx.float32)).reshape(-1), rate)
        sf.write(str(output), y, rate, subtype="PCM_24")
        return len(y) / rate

    def transcribe(self, path: str) -> str:
        return self.whisper.generate(audio.load(path, 16000), language="en", temperature=0.0,
                                     condition_on_previous_text=False).text.strip()

    # -- cloning into Caramel ----------------------------------------------

    def _attach(self, profile_id: str) -> None:
        import mlx.core as mx

        raw = mx.load(str(store.folder(profile_id) / "caramel.safetensors"))
        voice = {k: raw[k].astype(mx.bfloat16) for k in ("bk", "bv", "rk", "rv")}
        voice["vec"] = np.array(raw["vec"].astype(mx.float32))
        self._caramel.voices[profile_id] = voice

    def bake(self, profile_id: str) -> dict:
        import mlx.core as mx

        reference = store.read(profile_id)["reference_path"]
        engine, vox = self.caramel, self.voxcpm
        if (vox.patch_size, vox.feat_dim) != (engine.patch_size, engine.feat_dim):
            raise RuntimeError("This Caramel release no longer shares VoxCPM2's audio format, so baking can't work.")
        latents = vox._encode_wav(reference)
        mx.eval(latents)

        original = audio.load(reference)
        decoded = engine.vocoder.decode(latents.reshape(1, -1, engine.feat_dim))
        match = baker.spectral_match(original, decoded, audio.RATE)

        caches = baker.prefix_caches(engine.model, latents)
        caches["vec"] = mx.array(baker.speaker_vector(np.array(latents.astype(mx.float32))))
        mx.save_safetensors(str(store.folder(profile_id) / "caramel.safetensors"), caches)
        self._attach(profile_id)
        return store.write(profile_id, codec_match=round(match, 3))

    def forget(self, profile_id: str) -> None:
        if self._caramel is not None:
            self._caramel.voices.pop(profile_id, None)


class DemoModels:
    """Beeps instead of speech, to work on the app without downloading models."""

    def generate(self, voice, text, tone, direction, seed, best_of, output) -> float:
        words = len(re.sub(r"<p:\d+>", "", text).split())
        t = np.arange(int(audio.RATE * 0.3 * max(1, words))) / audio.RATE
        y = 0.2 * np.sin(2 * np.pi * (180 + seed % 60) * t) * (0.55 + 0.45 * np.sin(2 * np.pi * 3.3 * t))
        sf.write(str(output), y.astype(np.float32), audio.RATE, subtype="PCM_24")
        return len(y) / audio.RATE

    def transcribe(self, path: str) -> str:
        raise RuntimeError("The demo engine can't check speech.")

    def bake(self, profile_id: str) -> dict:
        raise RuntimeError("The demo engine can't bake voices.")

    def forget(self, profile_id: str) -> None:
        pass


def tone_description(tone: str) -> str:
    """The same wording Caramel uses, so tones mean the same thing in both engines."""
    if tone == "normal":
        return ""
    sys.path.insert(0, str(paths.CARAMEL_DIR))
    try:
        from caramel import STYLES

        return STYLES[tone]
    except ImportError:
        return tone


def pauses_as_punctuation(text: str) -> str:
    """VoxCPM2 doesn't know Caramel's <p:N> tokens and would read them out."""
    text = re.sub(r"(?<=[.!?,;:\u2014])\s*<p:\d+>\s*", " ", text)
    text = re.sub(r"\s*<p:200>\s*", ", ", text)
    return re.sub(r"\s*<p:\d+>\s*", "... ", text).strip()
