import pytest

from voicesynth_engine import desktop, paths, settings
from voicesynth_engine.__main__ import Service


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setattr(paths, "VOICES_DIR", tmp_path / "voices")


def test_launcher_shares_only_when_asked_and_checks_the_token(home):
    launcher = desktop.Launcher(Service(demo=True))
    assert not launcher.state()["sharing"]["on"]
    server = launcher._serve(False)
    try:
        assert server.httpd.server_address[0] == "127.0.0.1"
        assert "token" in launcher.connect(f"127.0.0.1:{server.port}", "wrong")["error"]
        assert not settings.load()["remote_url"]
    finally:
        server.stop()
    assert desktop.app_url("mac.local:8765/", "a b") == "http://mac.local:8765/#token=a%20b"


def test_smoke(home):
    assert desktop.smoke_test(Service(demo=True)) == 0


def test_pairing_registers_this_pc_and_a_new_token_shuts_out_the_old(home, monkeypatch):
    from voicesynth_engine.client import Client
    from voicesynth_engine.server import Server

    mac = Server(Service(demo=True), port=0)
    mac.start()
    launcher = desktop.Launcher(Service(demo=True))
    monkeypatch.setattr(Server, "urls", lambda self: [f"http://127.0.0.1:{self.port}"])
    try:
        url = f"127.0.0.1:{mac.port}"
        assert "error" in launcher.pair(url, "wrong")
        assert launcher.pair(url, mac.token)["paired"]
        assert settings.load()["lip_server"].startswith("http://127.0.0.1:")
        port, old = launcher._server.port, launcher._server.token
        assert launcher.new_token()["sharing"]["token"] != old
        with pytest.raises(RuntimeError, match="token"):
            Client(f"127.0.0.1:{launcher._server.port}", old).call("GET", "/api/health")
        assert not launcher.stop_server()["sharing"]["running"]
    finally:
        mac.stop()
        launcher._stop()
