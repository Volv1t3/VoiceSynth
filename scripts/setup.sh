#!/bin/bash
# Installs the local speech engine. Safe to run again; finished steps are skipped.
#   scripts/setup.sh                 everything
#   scripts/setup.sh --caramel-only  skip VoxCPM2 (cloning) and Whisper (word checking)
set -euo pipefail
cd "$(dirname "$0")/../engine"

# Hugging Face's Xet transfer can stall at zero bytes; plain HTTPS resumes reliably.
export HF_HUB_DISABLE_XET="${HF_HUB_DISABLE_XET:-1}"

CARAMEL_COMMIT=f44268ee688ffb1d857c65905e0e35a5e5dd30f8

[[ "$(uname -s)-$(uname -m)" == Darwin-arm64 ]] || { echo "This needs a Mac with Apple Silicon."; exit 1; }
missing=()
for tool in uv ffmpeg git; do command -v $tool >/dev/null || missing+=("$tool"); done
if (( ${#missing[@]} )); then echo "Install these first:  brew install ${missing[*]}"; exit 1; fi

echo "== Python environment"
[[ -x .venv/bin/python ]] || uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt pytest

echo "== Caramel-2 source"
if [[ ! -d vendor/caramel-2/.git ]]; then
  mkdir -p vendor
  git clone https://github.com/naklecha/caramel-2 vendor/caramel-2
fi
git -C vendor/caramel-2 checkout -q "$CARAMEL_COMMIT"

echo "== Caramel-2 weights (about 2.4 GB)"
.venv/bin/hf download naklecha/caramel-2 config.json tokenizer.json model.safetensors vocoder.safetensors \
  voices.safetensors --local-dir vendor/caramel-2/weights

if [[ "${1:-}" != --caramel-only ]]; then
  echo "== VoxCPM2 (voice cloning)"
  .venv/bin/hf download mlx-community/VoxCPM2-8bit --local-dir models/VoxCPM2
  echo "== Whisper (word checking)"
  .venv/bin/hf download mlx-community/whisper-large-v3-turbo-asr-fp16 --local-dir models/whisper
fi

echo "== Checking the engine"
.venv/bin/python -m pytest -q tests
echo "Done. Start the app with:  swift run VoiceSynthApp"
