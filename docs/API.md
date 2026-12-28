# REST API and CLI

Sharing is off until you turn it on: **Sharing** in the Mac app, or `scripts/voicesynth serve`.
It listens on this computer only unless you allow the network. Traffic is plain HTTP.

Every `/api` call needs `Authorization: Bearer <token>`. Replies are JSON; errors are `{"error": "..."}`.

A **file reference** is `{"upload": "<id>"}` or `{"library": 0, "path": "Sound/Voice/.../x.fuz"}`.

| Method and path | Body or query | Result |
| --- | --- | --- |
| `GET /api/health` | | installed models and lip tools |
| `POST /api/lip-server` | `{"url": "http://host:port", "token"}` | registers a Windows PC for lip files |
| `GET /api/voices` | | `voices`, `profiles` |
| `POST /api/uploads?name=a.wav` | raw file bytes | `{"id"}` |
| `POST /api/analyze` | `{"clips": [ref]}` | quality report per clip |
| `POST /api/voices` | `{"name", "clips": [ref], "source"}` | the new voice |
| `POST /api/voices/{id}/bake` | | the voice, baked into Caramel |
| `DELETE /api/voices/{id}` | | |
| `POST /api/generate` | `{"voice", "text", "tone", "direction", "seed", "check"}` | `{"file", "duration", "heard"}` |
| `POST /api/transcribe` | `{"file": ref}` | `{"text"}` |
| `GET /api/files/{id}` | | the file |
| `GET /api/libraries` | | folders added on the serving computer |
| `GET /api/library` | `library, q, voice_type, offset, limit, refresh` | one page of files |
| `POST /api/inspect` | `{"file": ref}` | waveform, mouth movement, sync |
| `POST /api/lips` | `{"items": [{"file": ref, "text", "name"}], "method", "plugin", "voice_type"}` | files per line |

`/api/generate` speaks one segment (about 30 words). Splitting long scripts and exact pauses are
done by the Mac app's line editor, not by the API.

## CLI

    scripts/voicesynth clone "Preston" clip1.fuz clip2.fuz
    scripts/voicesynth say voxcpm2:preston "Another settlement needs our help." -o line.wav --check
    scripts/voicesynth library add ~/Extracted/Fallout4
    scripts/voicesynth library search "preston 0001"
    scripts/voicesynth inspect file.fuz
    scripts/voicesynth lips line.wav --text "Another settlement needs our help." --out out

From another computer add `--url mac.local:8765 --token <token>` (or set `VOICESYNTH_URL` and
`VOICESYNTH_TOKEN`). `library`, `config` and `inspect` work on the local computer only.
`serve --network` shares without the app. On Windows use
`engine\.venv\Scripts\python -m voicesynth_engine.cli` from the `engine` folder.
