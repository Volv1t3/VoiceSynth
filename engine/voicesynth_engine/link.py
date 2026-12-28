"""The standing connection between two VoiceSynths, usually a Windows PC and a Mac.

The PC dials the Mac (which has Sharing on), so the PC needs no open port. Both ends can
then ask the other for its game libraries, voice files and lip files, and each tells the
other the moment something changes. Messages are JSON:

    {"type": "request", "id": 1, "method": "search", "params": {...}}
    {"type": "reply", "id": 1, "result": ...}          or "error": "why"
    {"type": "changed", "what": "files", "about": {...}}

Only the methods in `answer` can be asked for, and they name files by library and
relative path, never by a path on this computer.
"""

import base64
import json
import queue
import socket
import sys
import tempfile
import threading
import traceback
from pathlib import Path

from . import ws

PATH = "/api/link"


def about() -> dict:
    """What this computer offers the other one."""
    from . import library, lips

    return {"name": socket.gethostname(), "libraries": [library.label(r) for r in library.local_roots()],
            "lips": lips.can_make()}


def answer(method: str, params: dict):
    from . import library, lips

    if method == "make_lips":
        with tempfile.TemporaryDirectory() as tmp:
            items = []
            for i, item in enumerate(params["items"]):
                path = Path(tmp) / f"{i}.wav"
                path.write_bytes(base64.b64decode(item["wav"]))
                items.append({"path": str(path), "text": item.get("text", ""), "name": item.get("name")})
            made = lips.make(items, None, params.get("method", "facefx"), params.get("plugin", ""),
                             params.get("voice_type", ""), here=True)
        return {"results": [{"name": r["name"], "error": r["error"],
                             "files": [{"suffix": Path(f).suffix, "data": _encode(f)} for f in r["files"]]}
                            for r in made["results"]]}
    roots = library.local_roots()
    index = int(params.get("library", 0))
    if not 0 <= index < len(roots):
        raise ValueError("No such library on that computer.")
    root = roots[index]
    if method == "search":
        return library.search(root, params.get("query", ""), params.get("voice_type", ""),
                              params.get("offset", 0), params.get("limit", 100), bool(params.get("refresh")))
    if method == "file":
        path = library.resolve(root, params["path"])
        return {"data": _encode(path), "lip": base64.b64encode(library.lip_bytes(path)).decode()
                if path.suffix.lower() != ".fuz" else ""}
    if method == "voice_clips":
        found = library.voice_clips(root, params["voice_type"], float(params.get("target", 60)))
        for clip in found["clips"]:
            clip.pop("file")
        return found
    raise ValueError(f"Unknown request: {method}")


def _encode(path) -> str:
    return base64.b64encode(Path(path).read_bytes()).decode()


class Hub:
    def __init__(self):
        self._socket = None
        self._lock = threading.Lock()
        self._waiting = {}  # request id -> queue for its reply
        self._next = 0
        self._listeners = set()
        self._dialing = None  # set to stop the dialing thread
        self.peer = {}
        self.error = ""

    # -- what this computer hears -------------------------------------------

    def listen(self) -> queue.Queue:
        heard = queue.Queue()
        with self._lock:
            self._listeners.add(heard)
        return heard

    def unlisten(self, heard):
        with self._lock:
            self._listeners.discard(heard)

    def _tell_here(self, what):
        with self._lock:
            listeners = list(self._listeners)
        for heard in listeners:
            heard.put({"event": "changed", "what": what})

    def emit(self, what: str):
        """Something changed here: "voices", "libraries" or "files"."""
        self._tell_here(what)
        if self._socket:
            try:
                self._send({"type": "changed", "what": what, "about": about()})
            except OSError:
                pass

    # -- the other computer -----------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def status(self) -> dict:
        return {"connected": self.connected, "peer": self.peer.get("name", ""), "error": self.error}

    def _send(self, message):
        link = self._socket
        if not link:
            raise OSError("The other computer isn't connected.")
        link.send(json.dumps(message))

    def request(self, method: str, params: dict, timeout: float = 600):
        reply = queue.Queue()
        with self._lock:
            self._next += 1
            number = self._next
            self._waiting[number] = reply
        try:
            self._send({"type": "request", "id": number, "method": method, "params": params})
            got = reply.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("The other computer didn't answer in time.") from None
        except OSError as error:
            raise RuntimeError(str(error)) from None
        finally:
            with self._lock:
                self._waiting.pop(number, None)
        if "error" in got:
            raise RuntimeError(f"{self.peer.get('name', 'The other computer')}: {got['error']}")
        return got["result"]

    def _serve(self, link, message):
        reply = {"type": "reply", "id": message.get("id")}
        try:
            reply["result"] = answer(message["method"], message.get("params", {}))
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            reply["error"] = str(error) or type(error).__name__
        try:
            link.send(json.dumps(reply))
        except OSError:
            pass

    def run(self, link):
        """Use an open socket until it closes. A newer link replaces an older one."""
        old, self._socket = self._socket, link
        if old:
            old.close()
        self.peer, self.error = {}, ""
        try:
            link.send(json.dumps({"type": "changed", "what": "libraries", "about": about()}))
            while (text := link.receive()) is not None:
                try:
                    message = json.loads(text)
                    kind = message["type"]
                    if kind == "request":
                        threading.Thread(target=self._serve, args=(link, message), daemon=True).start()
                    elif kind == "reply":
                        waiting = self._waiting.get(message.get("id"))
                        if waiting:
                            waiting.put(message)
                    elif kind == "changed":
                        self.peer = message.get("about") or self.peer
                        self._tell_here(message.get("what", "files"))
                except (ValueError, KeyError, TypeError):
                    traceback.print_exc(file=sys.stderr)
        except OSError:
            pass
        finally:
            link.close()
            if self._socket is link:
                self._socket, self.peer = None, {}
                with self._lock:
                    waiting = list(self._waiting.values())
                for reply in waiting:
                    reply.put({"error": "The link to the other computer was lost."})
                self._tell_here("libraries")

    # -- dialing -----------------------------------------------------------------

    def connect(self, url: str, token: str):
        """Stay linked to the computer at `url`, dialing again whenever the link drops."""
        self.disconnect()
        stop = self._dialing = threading.Event()

        def dial():
            wait = 1
            while not stop.is_set():
                try:
                    link = ws.connect(url, token, PATH)
                    if stop.is_set():
                        link.close()
                        break
                    wait = 1
                    self.run(link)
                except OSError as error:
                    self.error = str(error)
                stop.wait(wait)
                wait = min(wait * 2, 30)

        threading.Thread(target=dial, daemon=True).start()

    def disconnect(self):
        if self._dialing:
            self._dialing.set()
            self._dialing = None
        if self._socket:
            self._socket.close()


hub = Hub()
