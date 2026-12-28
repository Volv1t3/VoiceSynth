# Builds dist\VoiceSynth\VoiceSynth.exe. Run from anywhere:  powershell -File scripts\build-windows.ps1
# Needs Python 3.11 or 3.12, and ffmpeg.exe (pass -Ffmpeg, or have the real one on PATH).
param([string]$Ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\engine"
if (-not (Test-Path .venv\Scripts\python.exe)) {
  # `py -3` would pick the newest Python, which may be newer than the ones we build with.
  py -3.12 -m venv .venv
  if ($LASTEXITCODE) { py -3.11 -m venv .venv }
  if ($LASTEXITCODE) { throw "Python 3.11 or 3.12 is needed" }
}
.venv\Scripts\python.exe -m pip install -q -r requirements-desktop.txt
if ($LASTEXITCODE) { throw "pip failed" }
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name VoiceSynth `
  --distpath ..\dist --workpath ..\build\pyinstaller --specpath ..\build\pyinstaller `
  --add-data "$PWD\voicesynth_engine\web;voicesynth_engine/web" `
  --add-binary "$Ffmpeg;." `
  --exclude-module mlx --exclude-module mlx_audio `
  desktop_main.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
# Without this a downloaded copy cannot open its window. It must sit next to the exe.
Copy-Item VoiceSynth.exe.config ..\dist\VoiceSynth\
Write-Host "Built dist\VoiceSynth\VoiceSynth.exe"
