"""The REST API and the browser interface. Off until someone turns it on.

Listens on this computer only unless `network` is set. Every API call needs the access
token. Plain HTTP: use it on a network you trust, or through a VPN or SSH tunnel.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import sys
import threading
import traceback
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import audio, library, link, lips, outputs, paths, script, settings, ws
from .client import Client

WEB = Path(__file__).resolve().parent / "web" / "index.html"
STUDIO = WEB.with_name("studio.js")
MAX_BODY = 200 * 1024 * 1024
FILE_ID = re.compile(r"^[0-9a-f]{32}\.[a-z0-9]{1,5}$")
UPLOAD_TYPES = {".wav", ".flac", ".ogg", ".mp3", ".m4a", ".aif", ".aiff", ".fuz", ".xwm"}


class Refused(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Listener(ThreadingHTTPServer):
    # On Windows, "reuse address" lets a second program take a port that is already being
    # served, so a second VoiceSynth would start without error and never be reached.
    allow_reuse_address = os.name != "nt"


class Server:
    def __init__(self, service, port: int = 8765, network: bool = False):
        self.service, self.network = service, network
        self.token = settings.load()["server_token"]
        if len(self.token) < 20:
            self.token = secrets.token_urlsafe(24)
            settings.save(server_token=self.token)
        self.httpd = Listener(("0.0.0.0" if network else "127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.httpd.app = self
        self.port = self.httpd.server_address[1]
        self.sockets = set()  # open WebSockets, closed when the server stops

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        for open_socket in list(self.sockets):
            open_socket.close()
        self.httpd.shutdown()
        self.httpd.server_close()

    def urls(self) -> list:
        urls = [f"http://127.0.0.1:{self.port}"]
        if self.network:
            name = socket.gethostname()
            if "." not in name:
                name += ".local"
            urls.append(f"http://{name}:{self.port}")
            try:  # no packet is sent; this only picks the outgoing interface
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("10.255.255.255", 1))
                    urls.append(f"http://{s.getsockname()[0]}:{self.port}")
            except OSError:
                pass
        return urls


def web_dir(kind: str) -> Path:
    folder = paths.DATA_DIR / "web" / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def publish(source) -> str:
    """Copy a result where /api/files/<id> can serve it, and nothing else can be reached."""
    source = Path(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:32]  # same content, same file
    file_id = digest + source.suffix.lower()
    target = web_dir("outputs") / file_id
    if not target.exists():
        shutil.copyfile(source, target)
    return file_id


def stored(file_id: str) -> Path:
    if FILE_ID.match(file_id or ""):
        for kind in ("uploads", "outputs"):
            path = web_dir(kind) / file_id
            if path.is_file():
                return path
    raise Refused(404, "No such file.")


def library_root(index) -> str:
    roots = library.roots()
    if not str(index).isdigit() or int(index) >= len(roots):
        raise Refused(404, "No such library. Add its folder on the computer running VoiceSynth.")
    return roots[int(index)]


def file_of(ref) -> Path:
    """Remote callers name files only by what they uploaded, got back, or what a library holds."""
    if not isinstance(ref, dict):
        raise Refused(400, "A file is {\"upload\": id} or {\"library\": n, \"path\": relative}.")
    if "upload" in ref:
        return stored(ref["upload"])
    return library.resolve(library_root(ref.get("library", 0)), ref.get("path", ""))


def register_lip_server(body: dict) -> dict:
    """A Windows PC offering to make lip files. Saved only if this computer can reach it."""
    url, token = str(body.get("url", "")), str(body.get("token", ""))
    if not re.match(r"^http://[A-Za-z0-9.\-]+:\d{1,5}$", url) or len(token) < 20:
        raise Refused(400, "Send the PC's address as http://host:port, and its access token.")
    Client(url, token).call("GET", "/api/health")
    settings.save(lip_server=url, lip_token=token)
    return {"lip_server": url}


def fetched(mac: Client, file_id: str) -> str:
    """Bring a file the Mac made to this computer, so our page can play it."""
    if not FILE_ID.match(file_id or ""):
        raise Refused(502, "The Mac sent a file name that isn't one of ours.")
    target = web_dir("outputs") / file_id
    if not target.is_file():
        mac.download(file_id, target)
    return file_id


def pronunciations() -> list:
    return [(p.get("written", ""), p.get("spoken", "")) for p in studio_project().get("pronunciations", [])]


def studio_project() -> dict:
    try:
        return json.loads((paths.DATA_DIR / "studio.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_studio_project(project: dict):
    if not isinstance(project, dict):
        raise Refused(400, "A project is an object.")
    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = paths.DATA_DIR / f"studio.{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
    temporary.replace(paths.DATA_DIR / "studio.json")


def checked(made: dict, text: str) -> dict:
    """Add the share of words the checker heard wrong."""
    if "heard" in made:
        made["error_rate"] = round(script.error_rate(text, made["heard"], pronunciations()), 3)
    return made


def export(service, body: dict) -> dict:
    """Join a line's takes with their pauses into Audio/<name>.wav, and make its lip files."""
    segments = body["segments"]
    parts = [{"path": str(stored(s["file"])), "pause_after_ms": s.get("pause_after_ms", 0)} for s in segments]
    game = body.get("format", "game") == "game"
    rate, subtype = (44100, "PCM_16") if game else (48000, "PCM_24")
    if body.get("preview"):
        temporary = web_dir("outputs") / f"{uuid.uuid4().hex}.wav"
        audio.assemble(parts, temporary, 48000, "PCM_16")
        return {"file": temporary.name}
    name = outputs.safe_name(body.get("name", "line"))
    wav = outputs.folder("Audio") / f"{name}.wav"
    service.run("assemble", {"segments": parts, "output": str(wav), "sample_rate": rate, "subtype": subtype})
    result = {"name": name, "file": publish(wav), "path": str(wav), "lips": None}
    if body.get("lips"):
        words = " ".join(re.sub(r"<p:\d+>", " ", str(s.get("text", ""))) for s in segments)
        try:
            made = service.run("make_lips", {"items": [{"path": str(wav), "text": " ".join(words.split()),
                                                        "name": name}]})["results"][0]
            result["lips"] = {"error": made["error"], "files": [{"id": publish(f), "name": Path(f).name, "path": f}
                                                                for f in made["files"]]}
        except (ValueError, RuntimeError, OSError) as error:
            result["lips"] = {"error": str(error), "files": []}  # the WAV is still good
    return result


def describe_voice(profile: dict) -> dict:
    out = {k: v for k, v in profile.items() if k != "reference_path"}
    out["reference"] = publish(profile["reference_path"])
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "VoiceSynth"

    def log_message(self, *args):  # stderr is the app's log; don't record every request
        pass

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_DELETE(self):
        self._handle("DELETE")

    def do_PUT(self):
        self._handle("PUT")

    def _link(self):
        """Another VoiceSynth dialing in. Only a token in a header will do, never a cookie."""
        bearer = self.headers.get("Authorization", "")
        if not (bearer.startswith("Bearer ") and self._matches(bearer[7:])):
            raise Refused(401, "An access token is needed.")
        link_socket = ws.accept(self)
        self.server.app.sockets.add(link_socket)
        try:
            link.hub.run(link_socket)
        finally:
            self.server.app.sockets.discard(link_socket)

    def _events(self):
        """Tell our page about changes as they happen, so it never has to ask."""
        self._authorize("GET")
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            raise Refused(403, "Cross-site request refused.")
        page = ws.accept(self)
        self.server.app.sockets.add(page)
        heard = link.hub.listen()

        def tell():
            while (event := heard.get()) is not None:
                try:
                    page.send(json.dumps(event))
                except OSError:
                    page.close()

        teller = threading.Thread(target=tell, daemon=True)
        teller.start()
        try:
            while page.receive() is not None:
                pass
        finally:
            link.hub.unlisten(heard)
            heard.put(None)
            self.server.app.sockets.discard(page)

    def _handle(self, method):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        try:
            if method == "GET" and url.path == "/":
                return self._send(200, WEB.read_bytes(), "text/html; charset=utf-8")
            if method == "GET" and url.path == "/studio.js":
                return self._send(200, STUDIO.read_bytes(), "text/javascript; charset=utf-8")
            if method == "GET" and url.path == link.PATH:
                return self._link()
            if method == "GET" and url.path == "/api/events":
                return self._events()
            if method == "POST" and url.path == "/api/login":
                return self._login(self._json())
            self._authorize(method)
            if method == "GET" and url.path.startswith("/api/files/"):
                path = stored(url.path.rsplit("/", 1)[-1])
                kind = "audio/wav" if path.suffix == ".wav" else "application/octet-stream"
                return self._send(200, path.read_bytes(), kind)
            self._send(200, json.dumps(self._route(method, url.path, query)).encode(), "application/json")
        except Refused as error:
            self._fail(error.status, str(error))
        except (ValueError, KeyError, TypeError, FileNotFoundError, RuntimeError) as error:
            self._fail(400, str(error))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            self._fail(500, str(error) or type(error).__name__)

    def _send(self, status, body, kind, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _fail(self, status, message):
        self.close_connection = True  # an unread request body would corrupt the next one
        self._send(status, json.dumps({"error": message}).encode(), "application/json")

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= MAX_BODY:
            raise Refused(413, "That file is too large.")
        return self.rfile.read(length)

    def _json(self) -> dict:
        data = self._body()
        return json.loads(data) if data else {}

    def _matches(self, token) -> bool:
        return bool(token) and hmac.compare_digest(token.encode(), self.server.app.token.encode())

    def _login(self, body):
        if not self._matches(body.get("token", "")):
            raise Refused(401, "Wrong access token.")
        cookie = f"voicesynth={self.server.app.token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000"
        self._send(200, b"{}", "application/json", [("Set-Cookie", cookie)])

    def _authorize(self, method):
        bearer = self.headers.get("Authorization", "")
        if bearer.startswith("Bearer ") and self._matches(bearer[7:]):
            return
        cookies = dict(p.strip().split("=", 1) for p in self.headers.get("Cookie", "").split(";") if "=" in p)
        if not self._matches(cookies.get("voicesynth", "")):
            raise Refused(401, "An access token is needed.")
        # A cookie is sent by the browser on its own, so writes must come from our page.
        origin = self.headers.get("Origin")
        if method != "GET" and origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            raise Refused(403, "Cross-site request refused.")

    def _mac(self):
        """The Mac to hand voice work to: only for our own window, on a computer that can't clone."""
        s = settings.load()
        if (self.client_address[0] != "127.0.0.1" or not s["remote_url"] or not s["remote_token"]
                or self.server.app.service.run("health", {})["voxcpm"]):
            return None
        return Client(s["remote_url"], s["remote_token"])

    def _forward(self, mac, method, path):
        """Voices and speech from the Mac, using clips that are on this computer."""
        if (method, path) == ("GET", "/api/voices"):
            found = mac.call("GET", "/api/voices")
            for profile in found["profiles"]:
                fetched(mac, profile["reference"])
            return found
        if (method, path) == ("POST", "/api/voices"):
            body = self._json()
            clips = [{"upload": mac.upload(file_of(c))} for c in body["clips"]]
            made = mac.call("POST", "/api/voices", {**body, "clips": clips})
            fetched(mac, made["reference"])
            outputs.keep("Voices", stored(made["reference"]), made["name"])
            link.hub.emit("voices")
            return made
        if (method, path) == ("POST", "/api/generate"):
            body = self._json()
            made = mac.call("POST", "/api/generate", body)
            fetched(mac, made["file"])
            return checked(made, body["text"])
        match = re.match(r"^/api/voices/([a-z0-9-]+)(/bake)?$", path)
        if match and method == "POST" and match[2]:
            made = mac.call("POST", path, {})
            fetched(mac, made["reference"])
            return made
        if match and method == "DELETE" and not match[2]:
            return mac.call("DELETE", path)
        return None

    def _route(self, method, path, query):
        service = self.server.app.service
        route = (method, path)
        if route == ("GET", "/api/health"):
            health = {**service.run("health", {}), "lip_tools": {k: bool(v) for k, v in lips.tools().items()},
                      "can_lip": lips.can_make() or bool(link.hub.peer.get("lips")) or bool(settings.load()["lip_server"]),
                      "link": link.hub.status()}
            mac = self._mac()
            if mac:
                mac.timeout = 8
                try:
                    theirs = mac.call("GET", "/api/health")
                    health.update({k: theirs[k] for k in ("caramel", "voxcpm", "whisper")}, mac=mac.url)
                except (RuntimeError, ValueError, OSError) as error:
                    health["mac_error"] = str(error)
            return health
        if path.startswith(("/api/voices", "/api/generate")):
            mac = self._mac()
            if mac:
                made = self._forward(mac, method, path)
                if made is not None:
                    return made
        if route == ("GET", "/api/project"):
            return studio_project()
        if route == ("PUT", "/api/project"):
            save_studio_project(self._json())
            return {}
        if route == ("POST", "/api/plan"):
            body = self._json()
            text = str(body.get("script", ""))
            options = {k: v for k, v in body.get("settings", {}).items() if k in script.DEFAULTS}
            return {"segments": script.plan(text, body.get("tone", "normal"), options, pronunciations()),
                    "issues": script.parse(text)[1]}
        if route == ("POST", "/api/export"):
            return export(service, self._json())
        if route == ("POST", "/api/save"):
            body = self._json()
            kept = outputs.keep("Audio", stored(body["file"]), body.get("name", "line"))
            link.hub.emit("files")
            return {"path": str(kept)}
        if route == ("POST", "/api/open-folder"):
            if self.client_address[0] != "127.0.0.1" or os.name != "nt":
                raise Refused(403, "Only the computer running VoiceSynth can open its folders.")
            outputs.root().mkdir(parents=True, exist_ok=True)
            os.startfile(outputs.root())
            return {}
        if route == ("POST", "/api/lip-server"):
            return register_lip_server(self._json())
        if route == ("GET", "/api/voices"):
            found = service.run("voices", {})
            return {"voices": found["voices"], "profiles": [describe_voice(p) for p in found["profiles"]]}
        if route == ("POST", "/api/uploads"):
            suffix = Path(query.get("name", "")).suffix.lower()
            if suffix not in UPLOAD_TYPES:
                raise Refused(400, "Upload an audio file: " + " ".join(sorted(UPLOAD_TYPES)))
            file_id = uuid.uuid4().hex + suffix
            (web_dir("uploads") / file_id).write_bytes(self._body())
            return {"id": file_id}
        if route == ("POST", "/api/analyze"):
            clips = [str(file_of(c)) for c in self._json()["clips"]]
            reports = service.run("analyze_clips", {"paths": clips})["clips"]
            return {"clips": [{**r, "path": Path(r["path"]).name} for r in reports]}
        if route == ("POST", "/api/voices"):
            body = self._json()
            return describe_voice(service.run("create_voice", {
                "name": body["name"], "source": body.get("source", ""),
                "clips": [str(file_of(c)) for c in body["clips"]]}))
        match = re.match(r"^/api/voices/([a-z0-9-]+)(/bake)?$", path)
        if match and method == "POST" and match[2]:
            return describe_voice(service.run("bake_voice", {"id": match[1]}))
        if match and method == "DELETE" and not match[2]:
            return service.run("delete_voice", {"id": match[1]})
        if route == ("POST", "/api/generate"):
            return self._generate(service, self._json())
        if route == ("POST", "/api/transcribe"):
            return service.run("transcribe", {"path": str(file_of(self._json()["file"]))})
        if route == ("GET", "/api/libraries"):
            theirs = link.hub.peer.get("name", "")
            return {"libraries": [{"id": i, "name": library.label(r) + (f" (on {theirs})" if library.is_peer(r) else "")}
                                  for i, r in enumerate(library.roots())]}
        if route == ("GET", "/api/library"):
            return library.search(library_root(query.get("library", 0)), query.get("q", ""),
                                  query.get("voice_type", ""), int(query.get("offset", 0)),
                                  int(query.get("limit", 100)), query.get("refresh") == "1")
        if route == ("GET", "/api/library/voice"):
            found = library.voice_clips(library_root(query.get("library", 0)), query.get("voice_type", ""))
            for clip in found["clips"]:
                clip.pop("file")  # remote callers name files by library and path only
            return found
        if route == ("POST", "/api/inspect"):
            result = library.inspect(file_of(self._json()["file"]))
            return {**result, "audio": publish(result["audio"])}
        if route == ("POST", "/api/lips"):
            body = self._json()
            items = [{"path": str(file_of(i["file"])), "text": i.get("text", ""), "name": i.get("name")}
                     for i in body["items"]]
            made = service.run("make_lips", {"items": items, "method": body.get("method", "facefx"),
                                             "plugin": body.get("plugin", ""),
                                             "voice_type": body.get("voice_type", "")})
            return {"results": [{"name": r["name"], "error": r["error"],
                                 "files": [{"id": publish(f), "name": Path(f).name}
                                           for f in [r["wav"], *r["files"]]]} for r in made["results"]]}
        raise Refused(404, "No such endpoint.")

    def _generate(self, service, body):
        made = service.run("generate", {
            "voice": body["voice"], "text": body["text"], "output_dir": str(web_dir("outputs") / "takes"),
            "tone": body.get("tone", "normal"), "direction": body.get("direction", ""),
            "seed": int(body.get("seed", 697)), "best_of": max(1, min(int(body.get("best_of", 4)), 4))})
        result = {"file": publish(made["path"]), "duration": made["duration"]}
        Path(made["path"]).unlink(missing_ok=True)
        if body.get("check") and service.run("health", {})["whisper"]:
            result["heard"] = service.run("transcribe", {"path": str(stored(result["file"]))})["text"]
        return checked(result, body["text"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Serve VoiceSynth's web page and REST API.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--network", action="store_true", help="let other computers connect (default: this one only)")
    args = parser.parse_args(argv)
    from .__main__ import Service

    server = Server(Service(), port=args.port, network=args.network)
    saved = settings.load()
    if saved["remote_url"] and saved["remote_token"]:
        link.hub.connect(saved["remote_url"], saved["remote_token"])
    for url in server.urls():
        print(url)
    print(f"Access token: {server.token}", flush=True)
    try:
        server.httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
