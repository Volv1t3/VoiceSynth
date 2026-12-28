# Builds dist\VoiceSynth\VoiceSynth.exe. Run from anywhere:  powershell -File scripts\build-windows.ps1
# Needs Python 3.11 or 3.12, and ffmpeg.exe (pass -Ffmpeg, or have the real one on PATH).
param([string]$Ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source)
$ErrorActionPreference = "Stop"
Set-Location "$PSScriptRoot\..\engine"
if (-not (Test-Path .venv\Scripts\python.exe)) { py -3 -m venv .venv }
.venv\Scripts\python.exe -m pip install -q -r requirements-desktop.txt
if ($LASTEXITCODE) { throw "pip failed" }
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name VoiceSynth `
  --distpath ..\dist --workpath ..\build\pyinstaller --specpath ..\build\pyinstaller `
  --add-data "$PWD\voicesynth_engine\web;voicesynth_engine/web" `
  --add-binary "$Ffmpeg;." `
  --exclude-module mlx --exclude-module mlx_audio `
  desktop_main.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
Write-Host "Built dist\VoiceSynth\VoiceSynth.exe"
