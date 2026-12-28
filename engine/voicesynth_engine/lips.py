"""Make .lip/.xwm/.fuz for any audio, here (Windows) or on a Windows PC running the server."""

import base64
import shutil
import subprocess
import threading
from pathlib import Path

import soundfile as sf

from . import audio, gamefiles, link, outputs, settings

_one_at_a_time = threading.Lock()  # the tools, and above all the Creation Kit, don't share well


def game_wav(source, out: Path) -> Path:
    """Any clip as the 44.1 kHz 16-bit mono the game tools want."""
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), audio.load(source, 44100), 44100, subtype="PCM_16")
    return out


def tools() -> dict:
    """What this computer can do by itself."""
    s = settings.load()
    games = ([s["game"]] if s["game"] else []) + list(gamefiles.GAME_FOLDERS)
    found = {
        "facefx": gamefiles.find(s["facefx"] or None, [], "") if s["facefx"] else None,
        "fonix": gamefiles.find(s["fonix"] or None, games, "Data/Sound/Voice/Processing/FonixData.cdf"),
        "xwmaencode": gamefiles.find(s["xwmaencode"] or None, games, "Tools/Audio/xWMAEncode.exe",
                                     gamefiles.LIPGEN + "xWMAEncode.exe"),
        "lipgenerator": gamefiles.find(None, games, gamefiles.LIPGEN + "LipGenerator.exe"),
    }
    return {**{k: str(v or "") for k, v in found.items()},
            "game": next((g for g in games if (Path(g) / "Data").is_dir()), ""), "remote": s["lip_server"]}


def can_make(method: str = "facefx") -> bool:
    """Whether this computer has the tools itself."""
    found = tools()
    if method == "creationkit":
        return bool(found["game"])
    return bool(found["lipgenerator"] or (found["facefx"] and found["fonix"]))


def make(items: list, out_dir=None, method: str = "facefx", plugin: str = "", voice_type: str = "",
         here: bool = False) -> dict:
    """items: [{"path": audio, "text": words, "name": output stem}].

    `here` keeps the work on this computer, for requests that came from another one.
    """
    if not items:
        raise ValueError("Add at least one audio file.")
    folder = Path(out_dir) if out_dir else outputs.folder("Lips")
    folder.mkdir(parents=True, exist_ok=True)
    jobs, names = [], set()
    for item in items:
        stem = Path(item.get("name") or item["path"]).stem or "line"
        name, n = stem, 2
        while name.lower() in names:
            name, n = f"{stem}_{n}", n + 1
        names.add(name.lower())
        jobs.append((game_wav(item["path"], folder / f"{name}.wav"), (item.get("text") or "").strip()))
    if not here and link.hub.peer.get("lips") and not can_make(method):
        results = _linked(jobs, method, plugin, voice_type)
    elif not here and settings.load()["lip_server"]:
        results = _remote(jobs, method, plugin, voice_type)
    else:
        with _one_at_a_time:
            results = _local(jobs, method, plugin, voice_type)
    link.hub.emit("files")
    return {"folder": str(folder), "results": results}


def _result(wav: Path, error: str = "") -> dict:
    files = [] if error else [str(p) for e in (".lip", ".xwm", ".fuz") if (p := wav.with_suffix(e)).is_file()]
    return {"name": wav.stem, "wav": str(wav), "files": files, "error": error}


def _local(jobs, method, plugin, voice_type) -> list:
    found = tools()
    encoder = found["xwmaencode"] or None
    for wav, _ in jobs:  # never report an earlier run's output as this one's
        for extension in (".lip", ".xwm", ".fuz"):
            wav.with_suffix(extension).unlink(missing_ok=True)
    if method == "creationkit":
        if not found["game"]:
            raise ValueError("Fallout 4 wasn't found. Set the game folder.")
        made = gamefiles.creation_kit_lips([w for w, _ in jobs], Path(found["game"]), plugin, voice_type)
        results = []
        for wav, _ in jobs:
            try:
                if wav not in made:
                    raise ValueError("The Creation Kit made no .lip. Is the file named after a line in the plugin?")
                gamefiles.encode(wav, made[wav], encoder)
                results.append(_result(wav))
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                results.append(_result(wav, str(error)))
        return results
    if method not in ("facefx", "lipgenerator"):
        raise ValueError(f"Unknown lip method: {method}")
    # "facefx" is the default everywhere, so without the wrapper it falls back to LipGenerator.
    own = bool(found["lipgenerator"]) and (method == "lipgenerator" or not found["facefx"])
    if method == "lipgenerator" and not own:
        raise ValueError("LipGenerator.exe wasn't found. Set the Fallout 4 folder.")
    if not own and not (found["facefx"] and found["fonix"]):
        raise ValueError("Lip files are made on Windows. Install the Creation Kit (it has LipGenerator.exe) "
                         "or set FaceFXWrapper.exe and FonixData.cdf, or use a Windows PC running VoiceSynth.")
    results = []
    for wav, text in jobs:
        try:
            if own:
                gamefiles.generate(wav, text, Path(found["lipgenerator"]), encoder)
            else:
                gamefiles.finish(wav, text, Path(found["facefx"]), Path(found["fonix"]), encoder)
            results.append(_result(wav))
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            results.append(_result(wav, str(error)))
    return results


def _linked(jobs, method, plugin, voice_type) -> list:
    """Have the computer at the other end of the link make them."""
    items = [{"name": wav.stem, "text": text, "wav": base64.b64encode(wav.read_bytes()).decode()}
             for wav, text in jobs]
    reply = link.hub.request("make_lips", {"items": items, "method": method, "plugin": plugin,
                                           "voice_type": voice_type}, timeout=1800)
    by_name = {r["name"]: r for r in reply["results"]}
    results = []
    for wav, _ in jobs:
        theirs = by_name.get(wav.stem, {"error": "The other computer returned nothing for this line.", "files": []})
        for f in theirs["files"]:
            if f["suffix"].lower() in (".lip", ".xwm", ".fuz"):  # the name is ours, never theirs
                wav.with_suffix(f["suffix"].lower()).write_bytes(base64.b64decode(f["data"]))
        results.append(_result(wav, theirs["error"]))
    return results


def _remote(jobs, method, plugin, voice_type) -> list:
    from .client import Client

    s = settings.load()
    client = Client(s["lip_server"], s["lip_token"])
    items = [{"file": {"upload": client.upload(wav)}, "text": text, "name": wav.stem} for wav, text in jobs]
    reply = client.call("POST", "/api/lips", {"items": items, "method": method, "plugin": plugin,
                                              "voice_type": voice_type})
    by_name = {r["name"]: r for r in reply["results"]}
    results = []
    for wav, _ in jobs:
        remote = by_name.get(wav.stem, {"error": "The Windows PC returned nothing for this line.", "files": []})
        for f in remote["files"]:
            suffix = Path(f["name"]).suffix.lower()
            if suffix in (".lip", ".xwm", ".fuz"):  # the name is ours, never the server's
                client.download(f["id"], wav.with_suffix(suffix))
        results.append(_result(wav, remote["error"]))
    return results
