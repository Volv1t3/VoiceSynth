import json
import struct
import zlib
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


def pack(body):
    """Zero runs packed as the game does: 00, then how many."""
    out, at = bytearray(), 0
    while at < len(body):
        end = at
        while end < len(body) and body[end] == 0:
            end += 1
        if end > at:
            out += b"\0" + struct.pack("<H", end - at)
            at = end
        else:
            out.append(body[at])
            at += 1
    return bytes(out)


def lip_data(values, columns=60, targets=43, first=0, flags=13):
    """Frames with one mouth shape (channel 0) at the given weights."""
    body = struct.pack("<IiI", len(values), first, targets)
    for v in values:
        body += struct.pack(f"<{columns}f", v, *[0.0] * (columns - 1))
    return struct.pack("<III", 1, len(body), flags) + (pack(body) if flags & 1 else body)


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
        lip.decode(lip_data([0.5], columns=6, targets=7))


def test_lip_weights_and_mouth_survive_packing():
    values = [0.0, 0.5, 1.0, 0.0]
    packed, plain = lip.decode(lip_data(values, first=-1)), lip.decode(lip_data(values, first=-1, flags=8))
    assert packed == plain and packed["activity"] == values and packed["start"] == pytest.approx(-1 / 30)
    assert packed["curves"][0]["name"] == "Aah" and packed["mouth"][2] == [0.7, 0.0]
    robot = lip.decode(lip_data(values, columns=1, targets=1, flags=8))
    assert robot["mouth"][1] == [0.5, 0.0]


def test_the_other_fallout_4_format_is_named():
    with pytest.raises(ValueError, match="TOM3"):
        lip.decode(b"TOM3" + bytes(40))


def ba2_bytes(files):
    """A general-type archive with every other entry compressed."""
    offset, records, data, names = 24 + 36 * len(files), b"", b"", b""
    for i, (name, content) in enumerate(files.items()):
        stored = zlib.compress(content) if i % 2 else content
        records += struct.pack("<I4sIIQIII", 0, b"fuz", 0, 0, offset + len(data), len(stored) if i % 2 else 0,
                               len(content), 0xBAADF00D)
        data += stored
        names += struct.pack("<H", len(name)) + name.encode()
    return struct.pack("<4sI4sIQ", b"BTDX", 1, b"GNRL", len(files), offset + len(data)) + records + data + names


def test_voices_are_read_from_a_ba2_archive(home):
    archive = home / "Fallout4 - Voices.ba2"
    archive.write_bytes(ba2_bytes({r"Sound\Voice\A.esm\Guard\1.xwm": b"RIFFone",
                                   r"Sound\Voice\A.esm\Guard\1.lip": b"lips" * 50,
                                   r"..\..\escape.fuz": b"no"}))
    root = str(archive)
    found = library.search(root, "guard")
    assert [f["path"] for f in found["files"]] == ["Sound/Voice/A.esm/Guard/1.xwm"]
    path = library.resolve(root, found["files"][0]["path"])
    assert path.read_bytes() == b"RIFFone" and library.lip_bytes(path) == b"lips" * 50
    with pytest.raises(ValueError):
        library.resolve(root, "../../escape.fuz")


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


def test_a_game_voice_gets_its_longest_lines(home):
    folder = home / "assets/voice/a.esm/guard"
    folder.mkdir(parents=True)
    for name, length in (("1", 1.0), ("2", 3.0), ("3", 2.0)):
        sf.write(home / "a.wav", quiet(length), R)
        (folder / f"{name}.fuz").write_bytes(pack_fuz(b"", (home / "a.wav").read_bytes()))
    (folder / "4.xwm").write_bytes(b"damaged")
    found = library.voice_clips(str(home / "assets"), "guard", target=4)
    assert [c["name"] for c in found["clips"]] == ["2.fuz", "3.fuz"]
    assert found["seconds"] == pytest.approx(5.0, abs=0.1)
    with pytest.raises(ValueError, match="No readable"):
        library.voice_clips(str(home / "assets"), "nobody")


def test_a_pc_that_cannot_clone_hands_local_clips_to_the_mac(home, monkeypatch):
    mac = Server(Service(demo=True), port=0)
    mac.start()
    pc_service = Service(demo=True)
    monkeypatch.setattr(pc_service, "health", lambda: {"voxcpm": False, "caramel": False, "whisper": False})
    monkeypatch.setattr(pc_service, "create_voice", lambda **_: pytest.fail("the PC must not clone"))
    pc = Server(pc_service, port=0)
    pc.start()
    try:
        folder = home / "assets/voice/a.esm/guard"
        folder.mkdir(parents=True)
        sf.write(home / "a.wav", np.concatenate([quiet(0.3), phrase(4.0), quiet(0.3)]), R)
        (folder / "1.fuz").write_bytes(pack_fuz(b"", (home / "a.wav").read_bytes()))
        settings.save(libraries=[str(home / "assets")], remote_url=f"127.0.0.1:{mac.port}", remote_token=mac.token)
        client = Client(f"127.0.0.1:{pc.port}", pc.token)
        assert client.call("GET", "/api/health")["mac"].endswith(str(mac.port))
        picked = client.call("GET", "/api/library/voice", library=0, voice_type="guard")
        assert "file" not in picked["clips"][0]
        made = client.call("POST", "/api/voices", {"name": "Guard", "clips": [{"library": 0, "path": picked["clips"][0]["path"]}]})
        assert [p["name"] for p in client.call("GET", "/api/voices")["profiles"]] == ["Guard"]
        assert client.download(made["reference"], home / "ref.wav").stat().st_size > 1000
        spoken = client.call("POST", "/api/generate", {"voice": f"voxcpm2:{made['id']}", "text": "Halt right there."})
        assert client.download(spoken["file"], home / "line.wav").is_file()
    finally:
        pc.stop()
        mac.stop()
