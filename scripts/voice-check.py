#!/usr/bin/env python3
"""Clone a voice from clips and listen to the result, without the app.

    python3 scripts/voice-check.py clip1.wav clip2.fuz ...     your own clips
    python3 scripts/voice-check.py                             a macOS system voice as a stand-in

It talks to the engine exactly as the app does, and leaves everything in build/voice-check/
so you can compare by ear. Your voice library in the app is not touched, unless you pass --keep.
"""

import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
PYTHON = ENGINE / ".venv" / "bin" / "python"
LINE = "You shouldn't be out here after dark. Turn around, and go back the way you came."
STAND_IN = [
    "The water purifier broke down again last night, so we have been carrying buckets up from the river.",
    "I used to run a little shop near the old highway, back when traders still came through here.",
    "If you're heading north, keep your head down and stay well away from the overpass.",
]


class Engine:
    def __init__(self, data: Path):
        env = dict(os.environ, HF_HUB_OFFLINE="1", PYTHONUNBUFFERED="1", VOICESYNTH_DATA=str(data))
        env.pop("VOICESYNTH_DEMO", None)
        self.log = open(data / "engine.log", "w")
        self.process = subprocess.Popen([str(PYTHON), "-m", "voicesynth_engine"], cwd=ENGINE, env=env, text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)
        self.count = 0

    def call(self, method, **params):
        self.count += 1
        started = time.monotonic()
        self.process.stdin.write(json.dumps({"id": self.count, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise SystemExit(f"The engine stopped. See {self.log.name}")
        reply = json.loads(line)
        if "error" in reply:
            raise SystemExit(f"{method} failed: {reply['error']}\nDetails: {self.log.name}")
        self.seconds = time.monotonic() - started
        return reply["result"]


def stand_in_clips(folder: Path) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, text in enumerate(STAND_IN):
        clip = folder / f"stand-in-{i + 1}.wav"
        subprocess.run(["say", "-o", str(clip), "--data-format=LEI16@48000", text], check=True)
        clips.append(clip)
    return clips


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="*", type=Path)
    parser.add_argument("--name", default="Voice check")
    parser.add_argument("--text", default=LINE, help="the line the cloned voice should say")
    parser.add_argument("--no-bake", action="store_true", help="skip the experimental Caramel version")
    parser.add_argument("--keep", action="store_true", help="save the voice in the app's library")
    args = parser.parse_args()
    if not PYTHON.exists():
        raise SystemExit("Run scripts/setup.sh first.")

    out = ROOT / "build" / "voice-check"
    shutil.rmtree(out, ignore_errors=True)
    data = (Path.home() / "Library/Application Support/VoiceSynth") if args.keep else out / "data"
    data.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    clips = [c.resolve() for c in args.clips] or stand_in_clips(out / "clips")
    engine = Engine(data)

    health = engine.call("health")
    print("Installed:", ", ".join(k for k in ("caramel", "voxcpm", "whisper") if health[k]) or "nothing")

    print("\n1. Checking the clips")
    for clip in engine.call("analyze_clips", paths=[str(c) for c in clips])["clips"]:
        notes = "; ".join(clip["notes"]) or "ok"
        print(f"   {Path(clip['path']).name}: {clip['speech_seconds']:.1f} s speech, SNR {clip['snr_db']:.0f} dB, {notes}")

    print("\n2. Building the voice")
    voice = engine.call("create_voice", name=args.name, clips=[str(c) for c in clips], source="voice-check")
    reference = shutil.copy(voice["reference_path"], out / "1-reference.wav")
    print(f"   {voice['reference_seconds']:.1f} s reference from {voice['clips_used']} of {voice['clip_count']} clips")
    print(f"   {reference}")

    def speak(label, voice_id, filename):
        take = engine.call("generate", voice=voice_id, text=args.text, output_dir=str(out / "takes"), seed=697)
        seconds = engine.seconds
        path = shutil.move(take["path"], out / filename)
        print(f"   {label}: {take['duration']:.1f} s of audio in {seconds:.1f} s")
        if health["whisper"]:
            print(f"   Whisper heard: {engine.call('transcribe', path=str(path))['text']}")
        print(f"   {path}")

    print(f"\n3. Speaking with VoxCPM2\n   Line: {args.text}")
    speak("VoxCPM2", f"voxcpm2:{voice['id']}", "2-voxcpm2.wav")

    if not args.no_bake:
        print("\n4. Baking into Caramel (experimental)")
        baked = engine.call("bake_voice", id=voice["id"])
        print(f"   Codec match {baked['codec_match']} (near 1.0 is good), {engine.seconds:.1f} s")
        speak("Caramel", f"caramel:{voice['id']}", "3-caramel.wav")

    print(f"\nListen and compare:  open {out}")


if __name__ == "__main__":
    main()
