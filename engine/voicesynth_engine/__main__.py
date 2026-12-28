"""JSON-lines worker: one request per line on stdin, one reply per line on stdout.

    -> {"id": 1, "method": "voices", "params": {}}
    <- {"id": 1, "result": {...}}   or   {"id": 1, "error": "what went wrong"}
"""

import json
import os
import sys
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import audio, library, link, lips, outputs, paths, settings, store
from .backends import CARAMEL_VOICES, DemoModels, Models


class Service:
    def __init__(self, demo: bool = False):
        self.demo = demo
        self.models = DemoModels() if demo else Models()
        # MLX streams belong to the thread that made them, and the app and the
        # HTTP server share this process: every model call runs on this one.
        self._models_thread = ThreadPoolExecutor(max_workers=1)
        self.sharing = None

    def run(self, method: str, params: dict):
        if method not in METHODS:
            raise ValueError(f"Unknown method: {method}")
        if method in MODEL_METHODS:
            result = self._models_thread.submit(getattr(self, method), **params).result()
        else:
            result = getattr(self, method)(**params)
        if method in CHANGES:
            link.hub.emit(CHANGES[method])
        return result

    # -- game assets -------------------------------------------------------

    def get_settings(self):
        return {**settings.load(), "libraries": library.roots(), "tools": lips.tools(),
                "output": str(outputs.root())}

    def set_settings(self, changes: dict):
        settings.save(**changes)
        return self.get_settings()

    def library_add(self, folder):
        library.scan(folder, refresh=True)
        roots = settings.load()["libraries"]
        settings.save(libraries=roots if folder in roots else roots + [folder])
        return self.get_settings()

    def library_remove(self, folder):
        settings.save(libraries=[r for r in settings.load()["libraries"] if r != folder])
        return self.get_settings()

    def library_list(self, root, query="", voice_type="", offset=0, limit=100, refresh=False):
        return library.search(root, query, voice_type, offset, limit, refresh)

    def library_voice(self, root, voice_type, seconds=60):
        return library.voice_clips(root, voice_type, float(seconds))

    def library_audio(self, root, path):
        return {"path": str(library.preview(library.resolve(root, path)))}

    def library_file(self, root, path):
        """A local copy of a library file, wherever the library is."""
        return {"path": str(library.resolve(root, path))}

    def link_status(self):
        return link.hub.status()

    def inspect_file(self, path):
        return library.inspect(path)

    def make_lips(self, items, out_dir=None, method="facefx", plugin="", voice_type=""):
        return lips.make(items, out_dir, method, plugin, voice_type)

    # -- sharing -----------------------------------------------------------

    def share_start(self, port=8765, network=False):
        from .server import Server

        self.share_stop()
        self.sharing = Server(self, port=int(port), network=bool(network))
        self.sharing.start()
        return self.share_status()

    def share_stop(self):
        if self.sharing:
            self.sharing.stop()
            self.sharing = None
        return self.share_status()

    def share_status(self):
        s = self.sharing
        return {"running": s is not None, "network": bool(s and s.network), "urls": s.urls() if s else [],
                "token": s.token if s else ""}

    def health(self):
        return {
            "demo": self.demo,
            "caramel": self.demo or paths.caramel_installed(),
            "voxcpm": self.demo or paths.has_weights(paths.VOXCPM_DIR),
            "whisper": not self.demo and paths.has_weights(paths.WHISPER_DIR),
        }

    def voices(self):
        voices = [{"id": f"caramel:{v}", "name": v.replace("caramel-2-", "Caramel ").title(), "engine": "caramel",
                   "cloned": False} for v in CARAMEL_VOICES]
        profiles = store.list_all()
        for p in profiles:
            voices.append({"id": f"voxcpm2:{p['id']}", "name": p["name"], "engine": "voxcpm2", "cloned": True})
            if p["baked"]:
                voices.append({"id": f"caramel:{p['id']}", "name": p["name"], "engine": "caramel", "cloned": True})
        return {"voices": voices, "profiles": profiles}

    def generate(self, voice, text, output_dir, tone="normal", direction="", seed=697, best_of=4):
        if not text.strip():
            raise ValueError("There is no text to speak.")
        folder = Path(output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        output = folder / f"{uuid.uuid4().hex}.wav"
        seconds = self.models.generate(voice, text, tone, direction, int(seed), int(best_of), output)
        return {"path": str(output), "duration": seconds}

    def transcribe(self, path):
        return {"text": self.models.transcribe(path)}

    def assemble(self, segments, output, sample_rate=44100, subtype="PCM_16"):
        return {"path": str(output), "duration": audio.assemble(segments, output, sample_rate, subtype)}

    def analyze_clips(self, paths):
        clips = []
        for p in paths:
            try:
                m = audio.measure(audio.load(p), audio.RATE)
                clips.append({"path": p, "ok": True, **m, "notes": audio.advice(m)})
            except Exception as error:
                clips.append({"path": p, "ok": False, "duration": 0, "speech_seconds": 0, "snr_db": 0,
                              "notes": [str(error)]})
        return {"clips": clips}

    def create_voice(self, name, clips, source=""):
        made = store.create(name, clips, source)
        outputs.keep("Voices", made["reference_path"], name)
        return made

    def bake_voice(self, id):
        return self.models.bake(id)

    def delete_voice(self, id):
        store.delete(id)
        self.models.forget(id)
        return {}


CHANGES = {"create_voice": "voices", "bake_voice": "voices", "delete_voice": "voices",
           "library_add": "libraries", "library_remove": "libraries", "assemble": "files"}
METHODS = {m for m in vars(Service) if not m.startswith("_") and m != "run"}
MODEL_METHODS = {"generate", "transcribe", "bake_voice", "delete_voice"}


def serve(service, lines, out):
    writing = threading.Lock()

    def write(message):
        with writing:
            out.write(json.dumps(message, ensure_ascii=False) + "\n")
            out.flush()

    # The app hears about changes, including ones made on the other computer, without asking.
    heard = link.hub.listen()

    def forward():
        while (event := heard.get()) is not None:
            write(event)

    teller = threading.Thread(target=forward, daemon=True)
    teller.start()
    for line in lines:
        if not line.strip():
            continue
        request_id = None
        try:
            request = json.loads(line)
            request_id = request.get("id")
            method = request.get("method")
            reply = {"id": request_id, "result": service.run(method, request.get("params", {}))}
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            reply = {"id": request_id, "error": str(error) or type(error).__name__}
        write(reply)
    link.hub.unlisten(heard)
    heard.put(None)
    teller.join()


def main():
    # Libraries print progress to stdout, which would corrupt the protocol.
    # Keep the real stdout for replies and send everything else to stderr.
    replies = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    service = Service(demo=os.environ.get("VOICESYNTH_DEMO") == "1")
    saved = settings.load()
    if saved["share_on_start"]:
        try:
            service.share_start(network=saved["share_network"])
        except OSError as error:
            print(f"Sharing couldn't start: {error}", file=sys.stderr)
    serve(service, sys.stdin, replies)


if __name__ == "__main__":
    main()
