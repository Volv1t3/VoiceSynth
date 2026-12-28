#!/bin/bash
# Builds build/VoiceSynth.app. It uses the engine in this folder, so don't move the folder afterwards.
set -euo pipefail
cd "$(dirname "$0")/.."
swift build -c release --product VoiceSynthApp
app=build/VoiceSynth.app
mkdir -p "$app/Contents/MacOS"
cp "$(swift build -c release --show-bin-path)/VoiceSynthApp" "$app/Contents/MacOS/VoiceSynth"
plist="$app/Contents/Info.plist"
plutil -create xml1 "$plist"
plutil -insert CFBundleName -string VoiceSynth "$plist"
plutil -insert CFBundleExecutable -string VoiceSynth "$plist"
plutil -insert CFBundleIdentifier -string local.voicesynth "$plist"
plutil -insert CFBundlePackageType -string APPL "$plist"
plutil -insert CFBundleShortVersionString -string 0.1 "$plist"
plutil -insert LSMinimumSystemVersion -string 14.0 "$plist"
plutil -insert NSHighResolutionCapable -bool true "$plist"
plutil -insert VoiceSynthEngineDirectory -string "$PWD/engine" "$plist"
codesign --force --sign - "$app"
echo "Built $app"
