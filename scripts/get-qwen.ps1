# Install Qwen3-TTS, the free open-source (Apache-2.0) voice, on Windows with an NVIDIA GPU, and download
# its two 0.6B models (bfloat16, about 2.4 GB for the preset speakers and 2 GB for cloning).
# It runs through Qwen's qwen-tts package on PyTorch's CUDA 12.8 build (RTX 50-series needs 12.8+).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Write-Error "Qwen3-TTS on Windows needs an NVIDIA GPU (nvidia-smi wasn't found)."
}
uv sync --inexact --extra qwen  # --inexact keeps the other voices' packages (Kokoro)
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run python -c @"
import torch
from huggingface_hub import snapshot_download
from engram.tts import QWEN_MODEL, QWEN_CLONE_MODEL
assert torch.cuda.is_available(), 'PyTorch was installed without CUDA, or the GPU driver is too old'
for repo in (QWEN_MODEL, QWEN_CLONE_MODEL):
    print('downloading', repo)
    snapshot_download(repo)
"@
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
New-Item -ItemType Directory -Force data\voices | Out-Null
Write-Host "Qwen3-TTS ready. Restart engram and pick `"Qwen3-TTS (free, local)`" in the Voice menu."
Write-Host "To clone a voice: put a 5-15 second clip in data\voices\<name>.wav and what it says in data\voices\<name>.txt."
