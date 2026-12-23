#!/usr/bin/env bash
# Install Phonon, engram's free narrator on an Apple Silicon Mac: Gradium's open-source (Apache-2.0) 31M
# English voice model, through mlx-audio (the package Qwen3-TTS uses), and ten of its voices (~200 MB).
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -s)-$(uname -m)" = "Darwin-arm64" ] || { echo "Phonon here runs on an Apple Silicon Mac. Elsewhere, use Kokoro (scripts/get-kokoro.sh)." >&2; exit 1; }
uv sync --inexact --extra qwen  # --inexact keeps the other voices' packages (Kokoro)
.venv/bin/python - <<'PY'
from huggingface_hub import snapshot_download
from engram.tts import PHONON_MODEL, PHONON_VOICES, PHONON_VOICES_REPO
print("downloading", PHONON_MODEL)
snapshot_download(PHONON_MODEL, allow_patterns=["*.json", "*.safetensors", "tokenizer.model", "LICENSE"])
snapshot_download(PHONON_VOICES_REPO, allow_patterns=[f"voices/{file}.safetensors" for _, _, file in PHONON_VOICES.values()])
PY
echo "Phonon ready. Restart engram and pick \"Phonon (free, local)\" in the Voice menu, then Female or Male."
