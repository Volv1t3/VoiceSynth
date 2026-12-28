"""The tools themselves are Windows programs, so a stand-in plays their part here."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from voicesynth_engine import audio, gamefiles


def fake_tools(calls):
    def run(command, **_):
        calls.append(command)
        if command[0].endswith("FaceFXWrapper.exe"):
            Path(command[-2]).write_bytes(b"LIPDATA")
        else:
            Path(command[2]).write_bytes(b"RIFF" + b"\0" * 20)
        return SimpleNamespace(returncode=0, stdout="")

    return run


def test_lines_become_lip_xwm_and_fuz(tmp_path):
    (tmp_path / "000A_1.wav").write_bytes(b"wav")
    (tmp_path / "lines.csv").write_text('file,text\n000A_1.wav,"Halt, you."\n', encoding="utf-8")
    (wav, text), = gamefiles.read_lines(tmp_path)
    calls = []
    made = gamefiles.finish(wav, text, Path("FaceFXWrapper.exe"), Path("FonixData.cdf"), Path("xWMAEncode.exe"),
                            run=fake_tools(calls))
    assert [p.suffix for p in made] == [".lip", ".xwm", ".fuz"]
    assert calls[0][1:3] == ["Fallout4", "USEnglish"] and calls[0][-1] == "Halt, you."
    assert audio.unpack_fuz(made[2].read_bytes()) == made[1].read_bytes()


def test_a_stale_lip_is_not_reported_as_success(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"wav")
    wav.with_suffix(".lip").write_bytes(b"old")
    nothing = lambda command, **_: SimpleNamespace(returncode=1, stdout="boom")
    with pytest.raises(ValueError, match="no .lip"):
        gamefiles.finish(wav, "Hi.", Path("f"), Path("c"), None, run=nothing)


def test_creation_kit_lips_come_back_next_to_the_wavs(tmp_path):
    game, export = tmp_path / "game", tmp_path / "export"
    (game / "Data/Sound/Voice/Processing").mkdir(parents=True)
    export.mkdir()
    wav = export / "000A_1.wav"
    audio.sf.write(wav, [0.0] * 100, 44100, subtype="PCM_16")

    def kit(command, cwd):
        assert command[1] == "-GenerateLips:My.esp" and cwd == str(game)
        (game / "Data/Sound/Voice/My.esp/Guard/000A_1.lip").write_bytes(b"LIP")

    with pytest.raises(ValueError, match="LipGen"):
        gamefiles.creation_kit_lips([wav], game, "My.esp", "Guard", run=kit)
    for name in (*gamefiles.CK_FILES, "Data/My.esp", "Data/Sound/Voice/Processing/FonixData.cdf"):
        (game / name).write_bytes(b"x")
    assert gamefiles.creation_kit_lips([wav], game, "My.esp", "Guard", run=kit) == {wav: wav.with_suffix(".lip")}
    audio.sf.write(wav, [0.0] * 100, 48000, subtype="PCM_24")
    with pytest.raises(ValueError, match="44.1"):
        gamefiles.creation_kit_lips([wav], game, "My.esp", "Guard", run=kit)


def test_lipgenerator_makes_the_same_files(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"wav")

    def tool(command, **_):
        if command[0] == "LipGenerator.exe":
            assert command[1:] == [str(wav.resolve()), "Hi."]
            Path(command[1]).with_suffix(".lip").write_bytes(b"L" * 40)
        else:
            Path(command[2]).write_bytes(b"RIFF")
        return SimpleNamespace(returncode=0, stdout="")

    made = gamefiles.generate(wav, "Hi.", Path("LipGenerator.exe"), Path("xWMAEncode.exe"), run=tool)
    assert [p.suffix for p in made] == [".lip", ".xwm", ".fuz"]
    with pytest.raises(ValueError, match="no .lip"):
        gamefiles.generate(wav, "Hi.", Path("x"), None, run=lambda c, **_: SimpleNamespace(returncode=1, stdout=""))
