#!/usr/bin/env bash
# Install Qwen3-TTS, the free open-source (Apache-2.0) voice, on an Apple Silicon Mac (MLX, 8-bit, about
# 1 GB a model) or Linux with an NVIDIA GPU (qwen-tts on CUDA), and download its two 0.6B models: preset
# speakers, and cloning from a reference clip. On Windows, run scripts/get-qwen.ps1.
set -euo pipefail
cd "$(dirname "$0")/.."
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) ;;  # MLX
  Linux-*) command -v nvidia-smi >/dev/null || { echo "Qwen3-TTS on Linux needs an NVIDIA GPU (nvidia-smi wasn't found)." >&2; exit 1; } ;;
  *) echo "Qwen3-TTS here runs on an Apple Silicon Mac (MLX) or an NVIDIA GPU (on Windows: scripts/get-qwen.ps1)." >&2; exit 1 ;;
esac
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
