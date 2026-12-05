#!/usr/bin/env bash
# Install Qwen3-TTS, the free open-source (Apache-2.0) voice, on an Apple Silicon Mac, and download its
# two 0.6B models (8-bit, about 1 GB each): preset speakers, and cloning from a reference clip.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname -s)-$(uname -m)" != "Darwin-arm64" ]; then echo "Qwen3-TTS here runs on MLX, which needs an Apple Silicon Mac." >&2; exit 1; fi
uv sync --inexact --extra qwen  # --inexact keeps the other voices' packages (Kokoro)
uv run python - <<'PY'
from huggingface_hub import snapshot_download
from engram.tts import QWEN_MODEL, QWEN_CLONE_MODEL
for repo in (QWEN_MODEL, QWEN_CLONE_MODEL):
    print("downloading", repo)
    snapshot_download(repo)
PY
mkdir -p data/voices
echo "Qwen3-TTS ready. Restart engram and pick \"Qwen3-TTS (free, local)\" in the Voice menu."
echo "To clone a voice: put a 5-15 second clip in data/voices/<name>.wav and what it says in data/voices/<name>.txt."
