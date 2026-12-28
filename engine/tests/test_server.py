import json
import struct
import threading
import urllib.request

import numpy as np
import pytest
import soundfile as sf
from conftest import phrase, quiet

from voicesynth_engine import cli, library, lip, paths, settings
from voicesynth_engine.__main__ import Service
from voicesynth_engine.client import Client
from voicesynth_engine.gamefiles import pack_fuz
from voicesynth_engine.server import Server

R = 48000


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(paths, "VOICES_DIR", tmp_path / "data/voices")
    return tmp_path


def lip_data(values, stride=60, targets=43):
    """Frames of one curve, written the way the decoder expects."""
    out = bytearray(struct.pack("<IIIHHiHH", 1, 240 * len(values) + 28, 1, len(values), 3, 0, targets, 0))
    for v in values:
        out += struct.pack("<f", v) + bytes([0, 4 * (stride - 1), 0])
    return bytes(out)


def game_library(home):
    """One .fuz whose mouth moves exactly when the voice does."""
    voice = np.concatenate([quiet(0.5), phrase(1.0), quiet(0.5)])
    folder = home / "assets/Sound/Voice/Fallout4.esm/NPCMPreston"
    folder.mkdir(parents=True)
    sf.write(home / "a.wav", voice, R)
    mouth = [0.8 if 15 <= i < 45 else 0.0 for i in range(60)]
    # ffmpeg reads a WAV inside the container as happily as xWMA.
    (folder / "0001_1.fuz").write_bytes(pack_fuz(lip_data(mouth), (home / "a.wav").read_bytes()))
    return home / "assets"


def test_library_search_and_lip_sync(home):
    root = str(game_library(home))
    found = library.search(root, "preston 0001")
    assert found["total"] == 1 and found["files"][0]["voice_type"] == "NPCMPreston"
    report = library.inspect(library.resolve(root, found["files"][0]["path"]))
    assert report["has_lip"] and not report["lip_error"]
    assert abs(report["offset_ms"]) <= 70 and report["match"] > 0.7
    with pytest.raises(ValueError):
        library.resolve(root, "../a.wav")
    with pytest.raises(ValueError, match="layout"):
        lip.decode(lip_data([0.5], targets=7))


def test_rest_api_needs_a_token_and_stays_inside_its_folders(home):
    settings.save(libraries=[str(game_library(home))])
    server = Server(Service(demo=True), port=0)
    server.start()
    try:
        url = f"http://127.0.0.1:{server.port}"
        with pytest.raises(RuntimeError, match="token"):
            Client(url, "wrong").call("GET", "/api/health")
        client = Client(url, server.token)
        assert client.call("GET", "/api/health")["demo"]
        assert client.call("GET", "/api/library", library=0)["total"] == 1
        for bad in ({"library": 0, "path": "../../a.wav"}, {"upload": "../settings.json"}):
            with pytest.raises(RuntimeError, match="No such"):
                client.call("POST", "/api/inspect", {"file": bad})

        clip = home / "clip.wav"
        sf.write(clip, np.concatenate([quiet(0.5), phrase(6), quiet(1), phrase(6)]), R)
        made = client.call("POST", "/api/voices", {"name": "Net Voice", "clips": [{"upload": client.upload(clip)}]})
        assert made["id"] == "net-voice" and "reference_path" not in made
        spoken = client.call("POST", "/api/generate", {"voice": "voxcpm2:net-voice", "text": "Hello there."})
        assert client.download(spoken["file"], home / "out.wav").stat().st_size > 1000

        # A browser page on another site can't use the cookie to change anything.
        request = urllib.request.Request(url + "/api/voices/net-voice", method="DELETE", headers={
            "Cookie": f"voicesynth={server.token}", "Origin": "http://evil.example"})
        with pytest.raises(urllib.error.HTTPError, match="403"):
            urllib.request.urlopen(request)
    finally:
        server.stop()


def test_cli_drives_a_shared_computer(home, capsys):
    server = Server(Service(demo=True), port=0)
    server.start()
    try:
        remote = ["--url", f"127.0.0.1:{server.port}", "--token", server.token]
        assert cli.main(remote + ["say", "caramel:caramel-2-male", "Halt.", "-o", str(home / "halt.wav")]) == 0
        assert (home / "halt.wav").is_file()
        capsys.readouterr()
        assert cli.main(remote + ["voices"]) == 0
        assert len(json.loads(capsys.readouterr().out)["voices"]) == 2
    finally:
        server.stop()
