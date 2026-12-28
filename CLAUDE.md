# VoiceSynth: notes for the next session

Goal: a SwiftUI desktop app to (1) generate expressive voice lines with Caramel-2 from a script with a rich
toolbar, split into ~32-word generations with adjustable pauses, and (2) clone voices from clips, to replace flaky
AI lines in a Fallout 4 mod. User's machine: M4 Max, 64 GB. See README.md for commands and behaviour.

## Layout
- `Sources/VoiceSynthCore`: no UI. `Script/` (markup, normalizer, planner, word error rate), `Engine/EngineClient`
  (JSON lines to the Python worker), `Model/AppModel` (all state and actions).
- `Sources/VoiceSynthApp`: SwiftUI views.
- `engine/voicesynth_engine`: the worker. `backends.py` (models), `baker.py` (cloning into Caramel), `audio.py`, `store.py`.
- User data: `~/Library/Application Support/VoiceSynth`.

## Status
Run on the M4 Max (Command Line Tools only, no Xcode): app builds and opens; Swift and Python tests pass;
cloning, VoxCPM2, Caramel baking and Whisper work with real weights (`scripts/voice-check.py`).
NOT tested:
- Anything on Windows: `start-windows.bat`, FaceFXWrapper, Creation Kit, xWMAEncode.
- The `TOM3` face format (some Fallout 4 lines, mostly main characters): channels unknown, not drawn.
- Swift written on Windows and never compiled: mouth preview, clone menu, game voice picker, linked libraries.
- Sharing across two machines (localhost only so far). Nobody has judged sound quality.

## Next steps
1. Build the Mac app and check the mouth preview.
2. Run the Windows side on the PC.
3. Listen to cloned voices made from game clips.

## Build notes
- Use `@ViewState`, not `@State`: the SwiftUI macro plugin ships only with Xcode. Tests use Swift Testing.
- All model calls run on `Service`'s single model thread (MLX streams are per thread).
- Web/API: `server.py`, `web/index.html`; CLI: `cli.py`; game files: `library.py`, `lip.py`, `lips.py`, `gamefiles.py`.

## Facts worth keeping
- Caramel's built-in voices are saved attention caches (bk/bv/rk/rv) of VoxCPM2's reference prefix
  `[103] audio [104]`. `tests/test_baker.py` proves baked caches equal VoxCPM2's cloning state, using tiny random
  weights. Whether the distilled weights generalise to new speakers is unknown.
- `[pause N]` is exact because it is silence between segments. `<p:N>` is only a hint, and only Caramel knows it.
- Tone applies to a whole generation, so tone changes always split.
- VoxCPM2 wants 5-30 s of clean reference; `audio.build_reference` picks the best phrases. The reference's mood
  carries over, so make one voice per mood.
- Constructing `CaramelEngine` caps MLX memory at 6 GB process-wide; `backends.py` restores the limit.
- The worker's stdout is the protocol. Never print to it.
- `.lip` = version, unpacked size, flags; flag 1 packs zero runs as `00` + uint16 count. Targets 0-15 are
  the mouth shapes (table in `lip.py`, confirmed with `LipGenerator.exe`). Checked on real FO4/FO76 files.
- `script.py` ports `Sources/VoiceSynthCore/Script` for the web line studio (`web/studio.js`). Change both together.
- `link.py`: the PC dials the Mac's sharing server; each side's libraries appear to the other as `peer://N/name`.
  The Mac worker pushes `{"event": "changed", "what"}` lines. Output folders are in `outputs.py`.
- `.ba2` voice archives are read in place (`ba2.py`). Lips can be made with the Creation Kit's
  `Tools/LipGen/LipGenerator/LipGenerator.exe`, so FaceFXWrapper is optional.
- Real game data on the Windows PC: `D:\Fallout76Extracted`, Fallout 4 on `E:\SteamLibrary`.
