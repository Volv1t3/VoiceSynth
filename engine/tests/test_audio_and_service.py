import io
import json
import struct

import numpy as np
import pytest
import soundfile as sf
from conftest import phrase, quiet

from voicesynth_engine import audio, store
from voicesynth_engine.__main__ import Service, serve
from voicesynth_engine.backends import pauses_as_punctuation

R = 48000


def test_pauses_are_exact(tmp_path):
    for i in range(2):
        sf.write(tmp_path / f"{i}.wav", np.concatenate([quiet(0.4), phrase(1.0), quiet(0.7)]), R)
    segs = lambda ms: [{"path": str(tmp_path / f"{i}.wav"), "pause_after_ms": ms} for i in range(2)]
    short = audio.assemble(segs(0), tmp_path / "a.wav")
    long = audio.assemble(segs(750), tmp_path / "b.wav")
    assert long - short == pytest.approx(0.75, abs=0.001)
    assert short == pytest.approx(2.0, abs=0.25)  # the silence around each take is gone
    info = sf.info(tmp_path / "b.wav")
    assert (info.samplerate, info.subtype, info.channels) == (44100, "PCM_16", 1)


def test_reference_prefers_clean_clips_and_respects_limit():
    noisy = np.concatenate([phrase(8, noise=0.08, seed=1), quiet(1, noise=0.08)])
    clean = [np.concatenate([quiet(0.5), phrase(5, seed=i), quiet(0.6), phrase(6, seed=i), quiet(0.5)]) for i in range(4)]
    ref, seconds, used = audio.build_reference([noisy, *clean], R)
    assert 0 not in used
    assert 20 <= seconds <= 30
    assert len(ref) / R < 33
    ref, seconds, _ = audio.build_reference([phrase(70)], R)
    assert seconds <= 30


def test_measure_flags_problems():
    assert audio.advice(audio.measure(np.concatenate([quiet(0.5), phrase(4), quiet(0.5)]), R)) == []
    loud = np.clip(phrase(4, level=3), -1, 1)
    assert any("clipped" in n for n in audio.advice(audio.measure(loud, R)))
    assert any("Noisy" in n for n in audio.advice(audio.measure(np.concatenate([phrase(4, noise=0.1), quiet(2, noise=0.1)]), R)))


def test_fuz_unpacks():
    xwm = b"RIFF" + b"\0" * 20
    assert audio.unpack_fuz(b"FUZE" + struct.pack("<II", 1, 5) + b"lipsy" + xwm) == xwm
    with pytest.raises(ValueError):
        audio.unpack_fuz(b"nope")


def test_xwm_and_fuz_clips_load(tmp_path):
    """xWMA is WMA v2 in a RIFF container; build one with ffmpeg if it can."""
    import subprocess

    sf.write(tmp_path / "a.wav", phrase(2, 44100), 44100)
    asf = tmp_path / "a.wma"
    run = subprocess.run([audio.ffmpeg(), "-v", "error", "-i", tmp_path / "a.wav", "-c:a", "wmav2", "-b:a", "48k", asf])
    if run.returncode:
        pytest.skip("ffmpeg has no WMA encoder")
    assert len(audio.load(asf)) / R == pytest.approx(2, abs=0.2)


def test_hint_tags_never_reach_voxcpm():
    assert pauses_as_punctuation("I did. <p:500> I still <p:200> can't <p:900> say") == "I did. I still, can't... say"


def test_voice_lifecycle(data, tmp_path):
    clip = tmp_path / "clip.wav"
    sf.write(clip, np.concatenate([quiet(0.5), phrase(6), quiet(1), phrase(6), quiet(0.5)]), R)
    s = Service(demo=True)
    p = s.create_voice("Old Radio Host", [str(clip)], source="test")
    assert p["id"] == "old-radio-host" and not p["baked"] and p["reference_seconds"] > 10
    assert s.create_voice("Old Radio Host", [str(clip)])["id"] == "old-radio-host-2"
    assert {"voxcpm2:old-radio-host", "caramel:caramel-2-male"} <= {v["id"] for v in s.voices()["voices"]}
    s.delete_voice("old-radio-host")
    assert len(store.list_all()) == 1
    for bad in ("../x", "", ".."):
        with pytest.raises(ValueError):
            s.delete_voice(bad)
    with pytest.raises(ValueError):
        s.create_voice("Silent", [str(_silence(tmp_path))])


def _silence(tmp_path):
    sf.write(tmp_path / "s.wav", np.zeros(R * 5), R)
    return tmp_path / "s.wav"


def test_protocol_survives_bad_requests(data):
    out = io.StringIO()
    serve(Service(demo=True), ['{"id":1,"method":"health"}\n', "garbage\n", '{"id":2,"method":"__init__"}\n',
                               '{"id":3,"method":"generate","params":{}}\n', '{"id":4,"method":"voices"}\n'], out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, None, 2, 3, 4]
    assert ["error" in r for r in replies] == [False, True, True, True, False]
