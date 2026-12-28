"""The Windows desktop client: a window of its own around the local engine or a sharing Mac.

Tool paths and library folders are chosen here with native dialogs. That power stays in the
launcher window, which only ever shows our local page; the app window, which may show
another computer's page, gets none of it.
"""

import os
import secrets
import sys
import traceback
import urllib.parse
from pathlib import Path

from . import library, link, lips, outputs, paths, settings
from .client import Client

LAUNCHER = Path(__file__).resolve().parent / "web" / "launcher.html"
TOOLS = {"facefx": ("FaceFXWrapper (*.exe)",), "fonix": ("FonixData (*.cdf)",),
         "xwmaencode": ("xWMAEncode (*.exe)",), "game": None}


def app_url(url: str, token: str) -> str:
    """The token travels in the fragment, which browsers never send to the server."""
    if "://" not in url:
        url = "http://" + url
    return url.rstrip("/") + "/#token=" + urllib.parse.quote(token)


class Launcher:
    """What the launcher page can call."""

    def __init__(self, service, webview=None):
        self._service, self._webview = service, webview
        self._server = self._window = self._app_window = None

    def state(self) -> dict:
        s = settings.load()
        return {"tools": lips.tools(), "libraries": s["libraries"], "remote": s["remote_url"],
                "output": str(outputs.root()), "link": link.hub.status(),
                "remote_token": s["remote_token"], "sharing": self._sharing()}

    def _sharing(self) -> dict:
        server = self._server
        if not server:
            return {"on": False, "running": False, "urls": [], "token": ""}
        return {"on": server.network, "running": True, "urls": server.urls(), "token": server.token}

    def _serve(self, network: bool):
        from .server import Server

        if self._server and self._server.network == network:
            return self._server
        self._stop()
        try:
            self._server = Server(self._service, port=8765, network=network)
        except OSError:  # the port is taken
            self._server = Server(self._service, port=0, network=network)
        self._server.start()
        return self._server

    def _stop(self):
        if self._server:
            self._server.stop()
            self._server = None

    # -- this PC's server ----------------------------------------------------

    def start_server(self, network: bool) -> dict:
        self._serve(bool(network))
        return self.state()

    def stop_server(self) -> dict:
        self._stop()
        return self.state()

    def new_token(self) -> dict:
        """Anything using the old token, the Mac included, is shut out."""
        network = self._server.network if self._server else None
        self._stop()
        settings.save(server_token=secrets.token_urlsafe(24))
        if network is not None:
            self._serve(network)
        return self.state()

    def open_local(self) -> dict:
        server = self._serve(bool(self._server and self._server.network))
        self._show(app_url(f"http://127.0.0.1:{server.port}", server.token), "VoiceSynth: this PC")
        return self.state()

    # -- the Mac ---------------------------------------------------------------

    def _check(self, url: str, token: str):
        """(client, "") when the Mac accepts the token, else (None, why not)."""
        if not url or not token:
            return None, "Enter the Mac's address and access token."
        client = Client(url, token)
        try:
            client.call("GET", "/api/health")
        except (RuntimeError, ValueError, OSError) as error:
            return None, str(error)
        settings.save(remote_url=url, remote_token=token)
        link.hub.connect(url, token)  # stays open, and dials again if it drops
        return client, ""

    def connect(self, url: str, token: str) -> dict:
        url, token = url.strip(), token.strip()
        client, error = self._check(url, token)
        if not client:
            return {"error": error}
        self._show(app_url(url, token), f"VoiceSynth: {url}")
        return {}

    def pair(self, url: str, token: str) -> dict:
        """Register this PC with the Mac as the place to make lip files."""
        client, error = self._check(url.strip(), token.strip())
        if not client:
            return {"error": error}
        server = self._serve(True)
        try:
            client.call("POST", "/api/lip-server", {"url": server.urls()[-1], "token": server.token})
        except (RuntimeError, ValueError, OSError) as error:
            return {**self.state(), "error": f"The Mac couldn't use this PC: {error}"}
        return {**self.state(), "paired": True}

    def forget(self) -> dict:
        link.hub.disconnect()
        settings.save(remote_url="", remote_token="")
        return self.state()

    def _show(self, url, title):
        if self._app_window is not None and self._app_window in self._webview.windows:
            self._app_window.destroy()
        self._app_window = self._webview.create_window(title, url, width=1200, height=820, min_size=(820, 560))

    def choose(self, key: str) -> dict:
        if key not in TOOLS:
            return self.state()
        chosen = self._dialog(folder=TOOLS[key] is None, types=TOOLS[key])
        if chosen:
            settings.save(**{key: chosen})
            link.hub.emit("libraries")
        return self.state()

    def add_library(self) -> dict:
        folder = self._dialog(folder=True)
        if folder:
            library.scan(folder, refresh=True)
            roots = settings.load()["libraries"]
            settings.save(libraries=roots if folder in roots else roots + [folder])
            link.hub.emit("libraries")
        return self.state()

    def add_game_voices(self) -> dict:
        """Add the installed game's voice archives, which are read without extracting them."""
        game = lips.tools()["game"]
        found = sorted(str(p) for p in Path(game, "Data").glob("*.ba2") if "voices" in p.name.lower()) if game else []
        if not found:
            return {**self.state(), "error": "No voice archives were found. Choose the Fallout 4 folder first."}
        roots = settings.load()["libraries"]
        settings.save(libraries=roots + [f for f in found if f not in roots])
        link.hub.emit("libraries")
        return self.state()

    def remove_library(self, folder: str) -> dict:
        settings.save(libraries=[r for r in settings.load()["libraries"] if r != folder])
        link.hub.emit("libraries")
        return self.state()

    def choose_output(self) -> dict:
        chosen = self._dialog(folder=True)
        if chosen:
            settings.save(output_dir=chosen)
            link.hub.emit("libraries")
        return self.state()

    def open_output(self) -> dict:
        outputs.root().mkdir(parents=True, exist_ok=True)
        os.startfile(outputs.root())
        return self.state()

    def _dialog(self, folder, types=None) -> str:
        kind = self._webview.FileDialog.FOLDER if folder else self._webview.FileDialog.OPEN
        picked = self._window.create_file_dialog(kind, file_types=types or ())
        return picked[0] if picked else ""


def smoke_test(service) -> int:
    """Proves a packaged build starts, serves and reads its own files. No window."""
    launcher = Launcher(service)
    server = launcher._serve(False)
    client = Client(f"127.0.0.1:{server.port}", server.token)
    health = client.call("GET", "/api/health")
    page = client._send("GET", "/")
    server.stop()
    from . import audio

    ok = "lip_tools" in health and b"VoiceSynth" in page and LAUNCHER.is_file() and bool(audio.ffmpeg())
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        try:  # loads .NET and pythonnet, which the window needs
            import webview.platforms.winforms  # noqa: F401
        except Exception:
            traceback.print_exc()
            ok = False
    print("smoke test", "passed" if ok else "failed")
    return 0 if ok else 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if sys.stderr is None or sys.stdout is None:  # a windowed .exe has no console
        paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = open(paths.DATA_DIR / "desktop.log", "a", encoding="utf-8", buffering=1)
        sys.stdout, sys.stderr = sys.stdout or log, sys.stderr or log
    from .__main__ import Service

    service = Service(demo=os.environ.get("VOICESYNTH_DEMO") == "1")
    if "--smoke-test" in argv:
        return smoke_test(service)

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    launcher = Launcher(service, webview)
    launcher._window = webview.create_window("VoiceSynth", str(LAUNCHER), js_api=launcher,
                                             width=760, height=720, min_size=(620, 520))
    saved = settings.load()
    if saved["remote_url"] and saved["remote_token"]:
        link.hub.connect(saved["remote_url"], saved["remote_token"])
    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
