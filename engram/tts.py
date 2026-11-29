"""Narration audio. Providers, best first:

- elevenlabs  paid, best voices; needs ELEVENLABS_API_KEY
- kokoro      free and open source (Apache-2.0), runs locally; scripts/get-kokoro.sh installs it
- say         free, built into macOS, no setup
- browser     free, the browser's own speechSynthesis; handled entirely in the frontend

Each provider has a female and a male voice (Settings.voices). Audio is cached by a hash of
(provider, voice, text), so each sentence is synthesized once per voice.
"""

from __future__ import annotations

import hashlib
import json
import re
import platform
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from .config import settings

CACHE = settings.data / "audio"
_kokoro = None
_kokoro_lock = threading.Lock()


class TTSError(RuntimeError):
    pass


def _kokoro_files() -> tuple[Path, Path]:
    return settings.kokoro_dir / "kokoro-v1.0.onnx", settings.kokoro_dir / "voices-v1.0.bin"


def available() -> list[str]:
    out = []
    if settings.elevenlabs_key:
        out.append("elevenlabs")
    model, voices = _kokoro_files()
    if model.exists() and voices.exists():
        try:
            import kokoro_onnx  # noqa: F401

            out.append("kokoro")
        except ImportError:
            pass
    if platform.system() == "Darwin" and shutil.which("say"):
        out.append("say")
    out.append("browser")
    return out


def default_provider() -> str:
    avail = available()
    return settings.tts if settings.tts in avail else avail[0]


def voices() -> dict:
    return {p: settings.voices[p] for p in available() if p in settings.voices}


def warm() -> None:
    """Load the Kokoro model in the background so the first line doesn't wait for it."""
    if "kokoro" in available():
        threading.Thread(target=lambda: _load_kokoro(), daemon=True).start()


def _load_kokoro():
    global _kokoro
    with _kokoro_lock:
        if _kokoro is None:
            from kokoro_onnx import Kokoro

            model, voices_bin = _kokoro_files()
            _kokoro = Kokoro(str(model), str(voices_bin))
    return _kokoro


# Kokoro reads text through espeak, which says "Ay" (our spoken spelling of the letter A, used so a
# variable A isn't read as the article "uh") as "eye". "Eigh" comes out as "ay" in every position
# (checked with the tokenizer: "Eigh reflects", "Eigh's", "Eigh-transpose", "the matrix Eigh.").
# One word for one word, so word timings still line up with the caption.
KOKORO_SPELLING = [(re.compile(r"\bAy\b"), "Eigh"), (re.compile(r"\bay\b"), "eigh")]


def speakable(text: str, provider: str) -> str:
    """The text as this provider's engine needs it spelled to pronounce it right."""
    if provider == "kokoro":
        for rx, sub in KOKORO_SPELLING:
            text = rx.sub(sub, text)
    return text


def synthesize(text: str, provider: str, gender: str = "female") -> tuple[Path, dict | None]:
    """Audio for one line, plus word timings when the provider reports them:
    {"starts": [seconds per word of text.split()], "duration": seconds}."""
    if provider not in available() or provider == "browser":
        raise TTSError(f"TTS provider '{provider}' isn't available")
    voice = settings.voices[provider].get(gender) or settings.voices[provider]["female"]
    text = speakable(text, provider)
    ext = {"elevenlabs": "mp3", "kokoro": "wav", "say": "m4a"}[provider]
    key = hashlib.sha256(json.dumps([provider, voice, text]).encode()).hexdigest()[:32]
    CACHE.mkdir(parents=True, exist_ok=True)
    out, side = CACHE / f"{key}.{ext}", CACHE / f"{key}.json"
    if out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say"):
        return out, json.loads(side.read_text()) if side.exists() else None
    tmp = out.with_suffix(f".tmp.{ext}")
    timing = {"elevenlabs": _elevenlabs, "kokoro": _kokoro_tts, "say": _say}[provider](text, voice, tmp)
    tmp.replace(out)
    if timing:
        side.write_text(json.dumps(timing))
    return out, timing


def _align(text: str, group_starts: list[float]) -> list[float]:
    """Map the engine's word groups onto the text's words (counts can differ around numbers
    and punctuation; then spread proportionally)."""
    n = len(text.split())
    if not group_starts or n == 0:
        return []
    if len(group_starts) == n:
        return [round(x, 3) for x in group_starts]
    m = len(group_starts)
    return [round(group_starts[min(m - 1, round(i * (m - 1) / max(1, n - 1)))], 3) for i in range(n)]


def _elevenlabs(text: str, voice: str, out: Path) -> dict | None:
    import base64

    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128",
        data=json.dumps({"text": text, "model_id": settings.elevenlabs_model}).encode(),
        headers={"xi-api-key": settings.elevenlabs_key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        out.write_bytes(base64.b64decode(data["audio_base64"]))
        al = data.get("alignment") or {}
        chars, starts = al.get("characters", []), al.get("character_start_times_seconds", [])
        ends = al.get("character_end_times_seconds", [])
        word_starts, prev_space = [], True
        for ch, st in zip(chars, starts):
            if not ch.isspace() and prev_space:
                word_starts.append(st)
            prev_space = ch.isspace()
        return {"starts": _align(text, word_starts), "duration": round(ends[-1], 3) if ends else None}
    except urllib.error.HTTPError as e:
        raise TTSError(f"ElevenLabs error {e.code}: {e.read()[:300].decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach ElevenLabs: {e.reason}") from e


def _kokoro_tts(text: str, voice: str, out: Path) -> None:
    import soundfile as sf

    kokoro = _load_kokoro()
    with _kokoro_lock:
        samples, rate, timings = kokoro.create_timed(text, voice=voice, speed=1.0, lang="en-us")
    sf.write(str(out), samples, rate, format="WAV")
    # phoneme timings, grouped into words on the space phonemes
    groups, word = [], False
    for t in timings or []:
        if t.phoneme == " ":
            word = False
        elif not word:
            groups.append(t.start)
            word = True
    return {"starts": _align(text, groups), "duration": round(len(samples) / rate, 3)} if groups else None


def _say(text: str, voice: str, out: Path) -> None:
    # `say` writes AIFF; afconvert (also built in) turns it into AAC, which every browser plays.
    aiff = out.with_suffix(".aiff")
    try:
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True, capture_output=True, timeout=120)
        subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(aiff), str(out)], check=True, capture_output=True, timeout=120)
    except subprocess.CalledProcessError as e:
        raise TTSError(f"macOS say failed: {e.stderr.decode(errors='replace')[:300]}") from e
    finally:
        aiff.unlink(missing_ok=True)
