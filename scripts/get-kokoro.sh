#!/usr/bin/env bash
# Install Kokoro, the free open-source (Apache-2.0) neural voice, and download its model files (~340 MB).
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${KOKORO_DIR:-data/models}"
BASE="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
mkdir -p "$DEST"
uv sync --inexact --extra kokoro  # --inexact keeps the other voices' packages (Qwen)
for f in kokoro-v1.0.onnx voices-v1.0.bin; do
  if [ -s "$DEST/$f" ]; then echo "have $f"; else echo "downloading $f"; curl -fL --progress-bar -o "$DEST/$f.part" "$BASE/$f" && mv "$DEST/$f.part" "$DEST/$f"; fi
done
echo "Kokoro ready. Restart engram and pick \"Kokoro (free, open source)\" in the Voice menu, then Female or Male."
