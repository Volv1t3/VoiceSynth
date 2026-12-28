# VoiceSynth

A local macOS app for writing, generating and exporting expressive voice lines with Caramel-2, plus voice cloning.

## Run it

Needs an Apple Silicon Mac, macOS 14+, Xcode or its Command Line Tools, and `brew install uv ffmpeg`.

    scripts/setup.sh           # Python environment, models, engine tests
    swift test                 # app logic and an end-to-end run with a beeping demo engine
    swift run VoiceSynthApp    # the app
    scripts/make-app.sh        # optional: build/VoiceSynth.app

`VOICESYNTH_DEMO=1 swift run VoiceSynthApp` runs with beeps, without the models (the Python environment is still needed).

## Cloning check

    engine/.venv/bin/python scripts/voice-check.py clip1.wav clip2.fuz ...

Builds a voice from the clips, speaks a line with it, and leaves the results in `build/voice-check/`.
With no clips it uses a macOS system voice as a stand-in.

## Windows app

Speech is generated on the Mac. The Windows app holds the game audio library and the lip tools, and
connects to the Mac for voices and speech.

**Get it:** on GitHub, open **Actions**, pick the newest *Windows app* run, download **VoiceSynth-Windows**,
unzip it and run `VoiceSynth.exe`. It needs the WebView2 runtime, which Windows 11 includes. Or build it:

    powershell -ExecutionPolicy Bypass -File scripts\build-windows.ps1

The app starts and stops its own server and manages its access token. To pair it with the Mac, enter
the Mac's address and token once, then press **Use this PC for the Mac's lip files**. Allow it through
Windows Firewall on private networks when asked.

In the app, choose the Fallout 4 folder. Lip files are made with the Creation Kit's `LipGenerator.exe`
and `xWMAEncode.exe` found there; [FaceFXWrapper](https://github.com/Nukem9/FaceFXWrapper) also works.
They have not been tried in the game.

**Clone from game voices on Windows:** connect to the Mac once, then open **This PC**. Right-click a line in
the Library, or choose a voice under **Voices**. The clips are uploaded to the Mac, which clones and speaks
(Sharing on the Mac must be on).

**Line studio:** the **Studio** tab has the Mac app's editor: base tone, tone for selected words, breaths,
exact pauses, splits, hesitations, takes and per-segment pauses. The Mac generates; **Save with lip files**
joins the line on the PC and makes its `.lip`, `.xwm` and `.fuz`.

**Linked computers:** once the PC is paired, it keeps a WebSocket open to the Mac while Mac Sharing is on
(tick **Start sharing when VoiceSynth opens** to keep it that way). Each side lists the other's game audio and
saved files, changes show up without refreshing, and the Mac has the PC make its lip files.

## Saved files

Finished work goes into one folder with `Voices`, `Audio` and `Lips` inside; a `.lip` has the same name as
its `.wav`. On Windows it is `C:\Program Files (x86)\EvolvLabs\VoiceSynth` if that folder exists and you may
write to it, otherwise `VoiceSynth Files` beside the app (or `Documents\VoiceSynth` when run from source).
On the Mac it is `Documents/VoiceSynth`. The Windows app can change it under **This PC**.

To use Program Files, run this once in an administrator PowerShell:

```powershell
$d = "${env:ProgramFiles(x86)}\EvolvLabs\VoiceSynth"; New-Item -ItemType Directory -Force $d; icacls $d /grant "${env:USERNAME}:(OI)(CI)M"
```

## Game audio, sharing and automation

**Game Audio** lists `.fuz`, `.xwm` and `.wav` files in folders of extracted assets (and `.ba2` voice
archives), plays them with their mouth movement, and clones a voice: right-click a line, or use **Game
Voices** when making a new voice. **Sharing** turns on a web page and REST API.
See [docs/API.md](docs/API.md) for the API and the `scripts/voicesynth` command line tool.

The `.lip` reader was checked against Fallout 4 and 76 files. Fallout 4's `TOM3` variant, used by some main
characters, is not drawn.

## How it works

1. Write a line. The toolbar adds tones, breath hints (`<p:200|500|900>`, approximate), exact pauses (`[pause 750]`),
   splits (`[break]`) and hesitations.
2. **Break Down** spells out numbers and symbols, then splits into segments of at most 32 words. Pauses between
   segments are real silence, so the sliders are exact.
3. **Generate** makes a take per segment. Whisper checks the words and retries with a new seed when some are wrong.
4. **Export** joins the takes as 44.1 kHz 16-bit mono WAV, or a 48 kHz master.

## Voices

Caramel-2 has two built-in voices and no cloning feature. Cloned voices work in two ways:

- **VoxCPM2**, the model Caramel was distilled from, clones natively and accepts free-form directions.
- **Bake Into Caramel** (experimental) builds a Caramel voice from the same reference. See `engine/voicesynth_engine/baker.py`.

If you publish cloned voices, check the host's AI disclosure rules and respect performers who object.

Caramel-2 is by Cloudy (https://cloudy.so), Apache 2.0. VoxCPM2 is by OpenBMB, Apache 2.0.
