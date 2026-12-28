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

In the app, choose `FaceFXWrapper.exe` ([download](https://github.com/Nukem9/FaceFXWrapper)), and
`FonixData.cdf`, `xWMAEncode.exe` and the game folder from your Fallout 4 and Creation Kit install.
**Lip generation has not been run against the real tools yet.**

## Game audio, sharing and automation

**Game Audio** lists `.fuz`, `.xwm` and `.wav` files in folders of extracted assets, plays them with their
mouth movement, and clones a voice from the ones you tick. **Sharing** turns on a web page and REST API.
See [docs/API.md](docs/API.md) for the API and the `scripts/voicesynth` command line tool.

The `.lip` reader follows [OpenFaceFX](https://github.com/OpenFaceFX/OpenFaceFX)'s reverse engineering (MIT).
It shows when and how far the face moves, not which mouth shape, and has not been tried on real Fallout files.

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
