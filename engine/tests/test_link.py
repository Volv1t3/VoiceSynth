"""The standing link between two computers, and the studio's endpoints."""

import json
import threading
import time

import numpy as np
import pytest
import soundfile as sf
from conftest import phrase, quiet

from voicesynth_engine import library, link, lips, outputs, settings, ws
from voicesynth_engine.__main__ import Service
from voicesynth_engine.client import Client
from voicesynth_engine.gamefiles import pack_fuz
from voicesynth_engine.server import Server

R = 48000


def wait_for(condition, seconds=5):
    end = time.time() + seconds
    while not condition():
        assert time.time() < end, "it never happened"
        time.sleep(0.02)


@pytest.fixture
def mac():
    server = Server(Service(demo=True), port=0)
    server.start()
    yield server
    server.stop()


@pytest.fixture
def pc(mac):
    """A second hub dialing the server, as the Windows app does."""
    other = link.Hub()
    other.connect(f"127.0.0.1:{mac.port}", mac.token)
    wait_for(lambda: link.hub.connected and link.hub.peer and other.peer)
    yield other
    other.disconnect()
    wait_for(lambda: not link.hub.connected)


def game(tmp_path):
    folder = tmp_path / "assets/voice/a.esm/guard"
    folder.mkdir(parents=True)
    sf.write(tmp_path / "a.wav", np.concatenate([quiet(0.3), phrase(3.0), quiet(0.3)]), R)
    (folder / "1.fuz").write_bytes(pack_fuz(b"", (tmp_path / "a.wav").read_bytes()))
    settings.save(libraries=[str(tmp_path / "assets")])


def test_the_other_computers_library_is_one_of_ours(tmp_path, pc):
    game(tmp_path)
    link.hub.peer = {"name": "PC", "libraries": ["assets"]}
    theirs = [r for r in library.roots() if library.is_peer(r)]
    assert theirs == ["peer://0/assets"]
    found = library.search(theirs[0], "guard")
    assert [f["path"] for f in found["files"]] == ["voice/a.esm/guard/1.fuz"]
    local = library.resolve(theirs[0], found["files"][0]["path"])
    assert local.read_bytes() == (tmp_path / "assets" / found["files"][0]["path"]).read_bytes()
    clips = library.voice_clips(theirs[0], "guard")
    assert clips["clips"][0]["file"] == str(local)
    with pytest.raises(ValueError):
        library.resolve(theirs[0], "../../escape.fuz")
    with pytest.raises(RuntimeError, match="No such voice file"):
        link.hub.request("file", {"library": 0, "path": "../../a.wav"})


def test_changes_are_pushed_to_the_other_computer_and_to_pages(mac, pc):
    heard = pc.listen()
    page = ws.connect(f"127.0.0.1:{mac.port}", mac.token, "/api/events")
    time.sleep(0.2)
    link.hub.emit("voices")
    assert heard.get(timeout=5) == {"event": "changed", "what": "voices"}
    assert json.loads(page.receive()) == {"event": "changed", "what": "voices"}
    page.close()


def test_a_linked_pc_makes_the_lip_files(tmp_path, pc, monkeypatch):
    def fake(jobs, *_):
        for wav, _text in jobs:
            wav.with_suffix(".lip").write_bytes(b"LIP")
        return [lips._result(wav) for wav, _text in jobs]

    sf.write(tmp_path / "line.wav", phrase(1.0), R)
    monkeypatch.setattr(lips, "can_make", lambda method="facefx": False)
    monkeypatch.setattr(lips, "_local", fake)
    link.hub.peer = {"name": "PC", "libraries": [], "lips": True}
    made = lips.make([{"path": str(tmp_path / "line.wav"), "text": "Halt.", "name": "guard01"}])
    assert made["folder"] == str(outputs.root() / "Lips")
    assert (outputs.root() / "Lips/guard01.lip").read_bytes() == b"LIP"
    assert (outputs.root() / "Lips/guard01.wav").is_file()


def test_only_the_token_opens_the_link(mac):
    with pytest.raises(OSError, match="refused"):
        ws.connect(f"127.0.0.1:{mac.port}", "wrong", link.PATH)


def test_a_dropped_link_is_dialed_again(mac, pc):
    link.hub._socket.close()
    time.sleep(0.3)
    wait_for(lambda: link.hub.connected and pc.connected, seconds=10)


def test_the_studio_splits_exports_and_names_lips_like_the_wav(mac, monkeypatch):
    client = Client(f"127.0.0.1:{mac.port}", mac.token)
    plan = client.call("POST", "/api/plan", {"script": "Halt. [pause 500] Who goes there? [laughs]", "tone": "serious"})
    assert [(s["text"], s["pause_after_ms"], s["tone"]) for s in plan["segments"]] == [
        ("Halt.", 500, "serious"), ("Who goes there?", 0, "serious")]
    assert plan["issues"]
    takes = [client.call("POST", "/api/generate", {"voice": "caramel:caramel-2-male", "text": s["text"]})["file"]
             for s in plan["segments"]]

    def fake(jobs, *_):
        for wav, _text in jobs:
            wav.with_suffix(".lip").write_bytes(b"LIP")
        return [lips._result(wav) for wav, _text in jobs]

    monkeypatch.setattr(lips, "_local", fake)
    made = client.call("POST", "/api/export", {"name": "../Guard 01", "lips": True, "segments": [
        {"file": t, "pause_after_ms": 200, "text": "Halt."} for t in takes]})
    assert made["name"] == "_Guard 01"
    assert (outputs.root() / "Audio/_Guard 01.wav").is_file()
    assert (outputs.root() / "Lips/_Guard 01.lip").is_file() and not made["lips"]["error"]
    assert sf.info(outputs.root() / "Audio/_Guard 01.wav").samplerate == 44100
    assert str(outputs.root()) in library.roots()
