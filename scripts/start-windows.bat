@echo off
rem VoiceSynth on Windows: asset library and lip files, in your browser.
rem Needs Python 3.11+ and ffmpeg on PATH. Add --network to let the Mac reach this PC.
cd /d "%~dp0..\engine"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || exit /b 1
  .venv\Scripts\python.exe -m pip install -r requirements-windows.txt || exit /b 1
)
.venv\Scripts\python.exe -m voicesynth_engine.server %*
pause
