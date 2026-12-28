"""voicesynth: the whole pipeline from a terminal or a script.

Runs on this computer's engine by default. With --url and --token (or VOICESYNTH_URL and
VOICESYNTH_TOKEN) it uses another computer that has network sharing switched on.
Every command prints JSON; the exit status is 1 when something failed.
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import lips, settings
from .client import Client


class Local:
    def __init__(self):
        from .__main__ import Service

        self.service = Service(demo=os.environ.get("VOICESYNTH_DEMO") == "1")

    def call(self, method, **params):
        return self.service.run(method, params)

    def voices(self):
        return self.call("voices")

    def analyze(self, clips):
        return self.call("analyze_clips", paths=[str(c.resolve()) for c in clips])

    def clone(self, name, clips, source):
        return self.call("create_voice", name=name, clips=[str(c.resolve()) for c in clips], source=source)

    def bake(self, voice_id):
        return self.call("bake_voice", id=voice_id)

    def delete(self, voice_id):
        return self.call("delete_voice", id=voice_id)

    def say(self, args):
        made = self.call("generate", voice=args.voice, text=args.text, tone=args.tone, direction=args.direction,
                         seed=args.seed, output_dir=str(args.output.resolve().parent))
        shutil.move(made["path"], args.output)
        out = {"path": str(args.output), "duration": made["duration"]}
        if args.check:
            out["heard"] = self.call("transcribe", path=str(args.output))["text"]
        return out

    def check(self, file):
        return self.call("transcribe", path=str(file.resolve()))

    def lips(self, items, args):
        return self.call("make_lips", items=[{**i, "path": str(i["path"].resolve())} for i in items],
                         out_dir=str(args.out.resolve()), method=args.method, plugin=args.plugin,
                         voice_type=args.voice_type)


class Remote:
    def __init__(self, url, token):
        self.client = Client(url, token)

    def _refs(self, files):
        return [{"upload": self.client.upload(f)} for f in files]

    def voices(self):
        return self.client.call("GET", "/api/voices")

    def analyze(self, clips):
        return self.client.call("POST", "/api/analyze", {"clips": self._refs(clips)})

    def clone(self, name, clips, source):
        return self.client.call("POST", "/api/voices", {"name": name, "source": source, "clips": self._refs(clips)})

    def bake(self, voice_id):
        return self.client.call("POST", f"/api/voices/{voice_id}/bake", {})

    def delete(self, voice_id):
        return self.client.call("DELETE", f"/api/voices/{voice_id}")

    def say(self, args):
        made = self.client.call("POST", "/api/generate", {
            "voice": args.voice, "text": args.text, "tone": args.tone, "direction": args.direction,
            "seed": args.seed, "check": args.check})
        self.client.download(made.pop("file"), args.output)
        return {"path": str(args.output), **made}

    def check(self, file):
        return self.client.call("POST", "/api/transcribe", {"file": self._refs([file])[0]})

    def lips(self, items, args):
        body = {"items": [{"file": self._refs([i["path"]])[0], "text": i["text"], "name": i["name"]} for i in items],
                "method": args.method, "plugin": args.plugin, "voice_type": args.voice_type}
        results = self.client.call("POST", "/api/lips", body)["results"]
        for r in results:
            r["files"] = [str(self.client.download(f["id"], args.out / Path(f["name"]).name)) for f in r["files"]]
        return {"folder": str(args.out), "results": results}


def parser():
    p = argparse.ArgumentParser(prog="voicesynth", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("VOICESYNTH_URL"), help="use a computer that is sharing")
    p.add_argument("--token", default=os.environ.get("VOICESYNTH_TOKEN"))
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("voices", help="list voices")
    c = sub.add_parser("analyze", help="rate clips before cloning")
    c.add_argument("clips", nargs="+", type=Path)
    c = sub.add_parser("clone", help="make a voice from clips")
    c.add_argument("name")
    c.add_argument("clips", nargs="+", type=Path)
    c.add_argument("--source", default="")
    for name in ("bake", "delete"):
        sub.add_parser(name, help=f"{name} a cloned voice").add_argument("id")
    c = sub.add_parser("say", help="speak a line into a WAV")
    c.add_argument("voice")
    c.add_argument("text")
    c.add_argument("-o", "--output", type=Path, default=Path("line.wav"))
    c.add_argument("--tone", default="normal")
    c.add_argument("--direction", default="")
    c.add_argument("--seed", type=int, default=697)
    c.add_argument("--check", action="store_true", help="also report the words the checker hears")
    sub.add_parser("check", help="transcribe a file").add_argument("file", type=Path)
    c = sub.add_parser("lips", help="make .lip/.xwm/.fuz")
    c.add_argument("audio", nargs="*", type=Path)
    c.add_argument("--text", action="append", default=[], help="words in each file, in order")
    c.add_argument("--csv", type=Path, help="lines.csv (file,text) as written by Export All")
    c.add_argument("--out", type=Path, default=Path("lips"))
    c.add_argument("--method", choices=("facefx", "lipgenerator", "creationkit"), default="facefx")
    c.add_argument("--plugin", default="")
    c.add_argument("--voice-type", default="")
    c = sub.add_parser("library", help="game asset folders on this computer")
    c.add_argument("action", choices=("add", "remove", "list", "search", "extract"))
    c.add_argument("value", nargs="?", default="", help="folder, search words, or relative file path")
    c.add_argument("--root", type=int, default=0)
    c.add_argument("-o", "--output", type=Path)
    c = sub.add_parser("inspect", help="lip and sync report for a .fuz")
    c.add_argument("file", type=Path)
    c = sub.add_parser("config", help="tool paths and the Windows lip server, on this computer")
    c.add_argument("pairs", nargs="*", help="key=value, e.g. facefx=C:\\Tools\\FaceFXWrapper.exe")
    c = sub.add_parser("serve", help="run the web page and REST API")
    c.add_argument("--port", type=int, default=8765)
    c.add_argument("--network", action="store_true")
    return p


def lip_items(args) -> list:
    if args.csv:
        from .gamefiles import read_lines

        if args.csv.name != "lines.csv":
            raise ValueError("Name the file lines.csv, next to its WAV files.")
        return [{"path": wav, "text": text, "name": wav.stem} for wav, text in read_lines(args.csv.resolve().parent)]
    if args.text and len(args.text) != len(args.audio):
        raise ValueError("Give one --text per audio file.")
    return [{"path": f, "text": args.text[i] if args.text else "", "name": f.stem} for i, f in enumerate(args.audio)]


def run(args) -> dict:
    if args.command in ("library", "config", "inspect"):
        if args.url:
            raise ValueError(f"'{args.command}' works on this computer only.")
        return local_only(args)
    target = Remote(args.url, args.token or "") if args.url else Local()
    if args.command == "voices":
        return target.voices()
    if args.command == "analyze":
        return target.analyze(args.clips)
    if args.command == "clone":
        return target.clone(args.name, args.clips, args.source)
    if args.command in ("bake", "delete"):
        return getattr(target, args.command)(args.id)
    if args.command == "say":
        args.output = args.output.resolve()
        return target.say(args)
    if args.command == "check":
        return target.check(args.file)
    return target.lips(lip_items(args), args)


def local_only(args) -> dict:
    from . import library

    if args.command == "inspect":
        found = library.inspect(args.file.resolve())
        found.pop("waveform")
        if found["lip"]:
            found["lip"] = {"frames": len(found["lip"]["activity"]), "curves": len(found["lip"]["curves"])}
        return found
    if args.command == "config":
        changes = dict(pair.split("=", 1) for pair in args.pairs)
        if "libraries" in changes:
            raise ValueError("Use 'library add' and 'library remove'.")
        saved = settings.save(**changes) if changes else settings.load()
        hidden = {k: ("(set)" if v else "") for k, v in saved.items() if k.endswith("token")}
        return {**saved, **hidden, "tools": lips.tools()}
    roots = settings.load()["libraries"]
    if args.action in ("add", "remove"):
        folder = str(Path(args.value).resolve())
        if args.action == "add":
            library.scan(folder)
            roots = roots + [folder] if folder not in roots else roots
        else:
            roots = [r for r in roots if r != folder]
        return {"libraries": settings.save(libraries=roots)["libraries"]}
    if args.action == "list":
        return {"libraries": roots}
    if not 0 <= args.root < len(roots):
        raise ValueError("Add a folder first: voicesynth library add <folder>")
    if args.action == "search":
        return library.search(roots[args.root], args.value)
    source = library.resolve(roots[args.root], args.value)
    out = (args.output or Path(source.stem + ".wav")).resolve()
    shutil.copyfile(library.preview(source), out)
    return {"path": str(out)}


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    if args.command == "serve":
        from .server import main as serve

        serve(["--port", str(args.port)] + (["--network"] if args.network else []))
        return 0
    try:
        result = run(args)
    except (ValueError, RuntimeError, OSError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if any(r.get("error") for r in result.get("results", [])) else 0


if __name__ == "__main__":
    sys.exit(main())
