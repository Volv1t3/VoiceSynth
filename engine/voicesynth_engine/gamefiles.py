"""Turn exported WAV lines into Fallout 4 game files: .lip, .xwm and .fuz. Runs on Windows.

    cd engine
    py -m voicesynth_engine.gamefiles C:\\path\\to\\export --facefx C:\\Tools\\FaceFXWrapper.exe

The folder is what "Export All Finished Lines" writes: WAV files and lines.csv (file, spoken text).
Needs only Python, plus two things that can't be shipped here:

- FaceFXWrapper.exe by Nukem9: https://github.com/Nukem9/FaceFXWrapper
- FonixData.cdf and xWMAEncode.exe, which come with the Fallout 4 Creation Kit.

Without xWMAEncode you still get .lip files. A .fuz needs both.

The other way to make lips is the Creation Kit itself, which takes the words from your plugin:

    py -m voicesynth_engine.gamefiles C:\\path\\to\\export --plugin MyMod.esp --voice-type MyVoiceType

For that, the WAV files must be named after dialogue lines in the plugin, and CreationKit32.exe,
GFSDK_GodraysLib.Win32.dll and ssce5532.dll must be copied from Tools\\LipGen next to Fallout4.exe.
"""

import argparse
import csv
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

GAME_FOLDERS = (r"C:\Program Files (x86)\Steam\steamapps\common\Fallout 4",
                r"D:\SteamLibrary\steamapps\common\Fallout 4",
                r"E:\SteamLibrary\steamapps\common\Fallout 4")


def read_lines(folder: Path) -> list:
    """(wav path, spoken text) for every row of lines.csv."""
    manifest = folder / "lines.csv"
    if not manifest.is_file():
        raise ValueError(f"No lines.csv in {folder}. Use Export All Finished Lines, or write one with columns file,text.")
    with manifest.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or not {"file", "text"} <= set(rows[0]):
        raise ValueError("lines.csv needs the columns file,text and at least one row.")
    return [(folder / row["file"], (row["text"] or "").strip()) for row in rows]


def pack_fuz(lip: bytes, xwm: bytes) -> bytes:
    """The layout audio.unpack_fuz reads: magic, version 1, lip size, lip, audio."""
    return b"FUZE" + struct.pack("<II", 1, len(lip)) + lip + xwm


def find(explicit, game_folders, *relative) -> Path:
    if explicit:
        path = Path(explicit)
        return path if path.is_file() else None
    for game in game_folders:
        for r in relative:
            if (Path(game) / r).is_file():
                return Path(game) / r
    return None


LIPGEN = "Tools/LipGen/LipGenerator/"


def generate(wav: Path, text: str, lipgenerator: Path, xwmaencode, run=subprocess.run) -> list:
    """The same files as `finish`, made with the Creation Kit's own LipGenerator.exe."""
    if not wav.is_file():
        raise ValueError("the WAV file is missing")
    if not text:
        raise ValueError("there is no dialogue text, and lip sync needs it")
    lip = wav.with_suffix(".lip")
    lip.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:  # it leaves a tmp16khz.wav where it runs
        result = run([str(lipgenerator), str(wav.resolve()), text], cwd=tmp, capture_output=True,
                     text=True, timeout=300)
    if not lip.is_file() or lip.stat().st_size < 28:
        raise ValueError(f"LipGenerator made no .lip (exit {result.returncode}). {(result.stdout or '').strip()[-300:]}")
    return [lip] + encode(wav, lip, xwmaencode, run)


def finish(wav: Path, text: str, facefx: Path, fonix: Path, xwmaencode, run=subprocess.run) -> list:
    """Make the game files next to `wav`. Returns their paths."""
    if not wav.is_file():
        raise ValueError("the WAV file is missing")
    if not text:
        raise ValueError("there is no dialogue text, and lip sync needs it")
    lip = wav.with_suffix(".lip")
    lip.unlink(missing_ok=True)  # so a stale file can't pass for success
    with tempfile.TemporaryDirectory() as tmp:
        result = run([str(facefx), "Fallout4", "USEnglish", str(fonix), str(wav), str(Path(tmp) / "resampled.wav"),
                      str(lip), text], capture_output=True, text=True, timeout=300)
    if not lip.is_file() or lip.stat().st_size == 0:
        raise ValueError(f"FaceFXWrapper made no .lip (exit {result.returncode}). {(result.stdout or '').strip()[-300:]}")
    return [lip] + encode(wav, lip, xwmaencode, run)


def encode(wav: Path, lip: Path, xwmaencode, run=subprocess.run) -> list:
    """The .xwm and .fuz for a WAV that has its .lip."""
    made = []
    if xwmaencode:
        xwm, fuz = wav.with_suffix(".xwm"), wav.with_suffix(".fuz")
        xwm.unlink(missing_ok=True)
        result = run([str(xwmaencode), str(wav), str(xwm)], capture_output=True, text=True, timeout=300)
        if result.returncode or not xwm.is_file():
            raise ValueError(f"xWMAEncode failed. {(result.stdout or '').strip()[-300:]}")
        fuz.write_bytes(pack_fuz(lip.read_bytes(), xwm.read_bytes()))
        made += [xwm, fuz]
    return made


CK_FILES = ("CreationKit32.exe", "GFSDK_GodraysLib.Win32.dll", "ssce5532.dll")


def game_format(wav: Path) -> bool:
    """44.1 kHz, mono, 16-bit. The Creation Kit silently skips anything else."""
    try:
        with wave.open(str(wav), "rb") as f:
            return (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (44100, 1, 2)
    except (wave.Error, EOFError):
        return False


def creation_kit_lips(wavs: list, game: Path, plugin: str, voice_type: str, run=subprocess.run) -> dict:
    """Run the Creation Kit over the plugin's voice folder. Returns {wav: lip} for the lips it made."""
    for part in (plugin, voice_type):
        if not part or Path(part).name != part:
            raise ValueError(f"Expected a plain name, not a path: {part!r}")
    missing = [n for n in CK_FILES if not (game / n).is_file()]
    if missing:
        raise ValueError(f"Copy {', '.join(missing)} from Tools\\LipGen into {game}")
    for needed in (game / "Data" / plugin, game / "Data/Sound/Voice/Processing/FonixData.cdf"):
        if not needed.is_file():
            raise ValueError(f"Missing: {needed}")
    wrong = [w.name for w in wavs if not game_format(w)]
    if wrong:
        raise ValueError(f"Not 44.1 kHz 16-bit mono (export as Game voice): {', '.join(wrong[:5])}")

    folder = game / "Data/Sound/Voice" / plugin / voice_type
    folder.mkdir(parents=True, exist_ok=True)
    for wav in wavs:
        shutil.copyfile(wav, folder / wav.name)
        (folder / wav.name).with_suffix(".lip").unlink(missing_ok=True)
    run([str(game / CK_FILES[0]), f"-GenerateLips:{plugin}"], cwd=str(game))

    made = {}
    for wav in wavs:
        lip = (folder / wav.name).with_suffix(".lip")
        if lip.is_file() and lip.stat().st_size:
            made[wav] = Path(shutil.copyfile(lip, wav.with_suffix(".lip")))
    return made


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Make .lip, .xwm and .fuz files from exported voice lines.")
    parser.add_argument("folder", type=Path, help="folder with the WAV files and lines.csv")
    parser.add_argument("--facefx", help="FaceFXWrapper.exe (or set FACEFXWRAPPER)", default=os.environ.get("FACEFXWRAPPER"))
    parser.add_argument("--fonix", help="FonixData.cdf, if not in the game folder")
    parser.add_argument("--xwmaencode", help="xWMAEncode.exe, if not in the game folder")
    parser.add_argument("--game", action="append", help="Fallout 4 folder, if not in a usual Steam place")
    parser.add_argument("--plugin", help="use the Creation Kit, with the words from this .esp")
    parser.add_argument("--voice-type", help="the voice type folder, with --plugin")
    args = parser.parse_args(argv)

    games = (args.game or []) + list(GAME_FOLDERS)
    if args.plugin:
        return with_creation_kit(parser, args, games)
    facefx = find(args.facefx, [], "")
    fonix = find(args.fonix, games, r"Data\Sound\Voice\Processing\FonixData.cdf")
    encoder = find(args.xwmaencode, games, r"Tools\Audio\xWMAEncode.exe")
    if facefx is None:
        parser.error("point --facefx at FaceFXWrapper.exe")
    if fonix is None:
        parser.error("FonixData.cdf wasn't found. Install the Creation Kit, or pass --fonix.")
    if encoder is None:
        print("xWMAEncode.exe wasn't found, so only .lip files are made. Pass --xwmaencode for .xwm and .fuz.")

    try:
        lines = read_lines(args.folder.resolve())
    except ValueError as error:
        parser.error(str(error))
    failed = 0
    for wav, text in lines:
        try:
            made = finish(wav, text, facefx.resolve(), fonix.resolve(), encoder)
            print(f"ok    {wav.name}: {', '.join(p.suffix for p in made)}")
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            failed += 1
            print(f"FAIL  {wav.name}: {error}")
    print(f"{len(lines) - failed} of {len(lines)} lines finished.")
    return 1 if failed else 0


def with_creation_kit(parser, args, games) -> int:
    game = next((Path(g) for g in games if (Path(g) / "Data").is_dir()), None)
    if game is None:
        parser.error("Fallout 4 wasn't found. Pass --game.")
    if not args.voice_type:
        parser.error("--plugin needs --voice-type")
    wavs = sorted(args.folder.resolve().glob("*.wav"))
    if not wavs:
        parser.error(f"No WAV files in {args.folder}")
    encoder = find(args.xwmaencode, games, r"Tools\Audio\xWMAEncode.exe")
    print("The Creation Kit is starting. Leave the computer alone until it has finished, then close it.")
    try:
        lips = creation_kit_lips(wavs, game, args.plugin, args.voice_type)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    finished = 0
    for wav in wavs:
        if wav not in lips:
            print(f"FAIL  {wav.name}: the Creation Kit made no .lip. Is it named after a line in the plugin?")
            continue
        try:
            made = [lips[wav]] + encode(wav, lips[wav], encoder)
            finished += 1
            print(f"ok    {wav.name}: {', '.join(p.suffix for p in made)}")
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            print(f"FAIL  {wav.name}: {error}")
    print(f"{finished} of {len(wavs)} lines finished.")
    return 0 if finished == len(wavs) else 1


if __name__ == "__main__":
    sys.exit(main())
