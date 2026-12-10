"""Background music for the videos: solo jazz piano, very quiet and steady under the whole video
(it doesn't duck or swell around the narration), fading in at the start and out at the end.

The tracks are the audio files in data/music (drop them in; nothing is bundled). One is picked per
lesson, the same one every time, so the preview and the MP4 match. An optional data/music/credits.json
maps a file name to the credit line the YouTube description should carry, e.g.
{"silken-notes.mp3": "Silken Notes by Sascha Ende (ende.app), CC BY 4.0"}.
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import settings

DIR = settings.data / "music"
KINDS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}

LEVEL = 0.03  # the whole video through (about -30 dB): barely there under the voice
TEMPO = 0.9  # played a little slower (same pitch): more relaxed
FADE_IN, FADE_OUT = 3.0, 5.0  # seconds, at the start and end of the video
TARGET_RMS = 0.1  # every track is brought to the same loudness before the levels above apply


def tracks() -> list[Path]:
    if not DIR.is_dir():
        return []
    return sorted(p for p in DIR.iterdir() if p.is_file() and p.suffix.lower() in KINDS and not p.name.startswith("."))


def pick(seed: str) -> Path | None:
    """The track for a lesson: the same one every time for the same lesson (web/video.js picks it
    the same way, so the preview plays what the export mixes)."""
    ts = tracks()
    return ts[sum(seed.encode("utf-8")) % len(ts)] if ts else None


def credit(track: Path) -> str:
    try:
        return json.loads((DIR / "credits.json").read_text(encoding="utf-8")).get(track.name, "")
    except (OSError, ValueError):
        return ""


def _ease(x):
    """An S-curve for a fade: it eases in from nothing and settles gently, where a straight line
    starts and stops abruptly."""
    import numpy as np

    return ((1 - np.cos(np.pi * x)) / 2).astype(np.float32)


def envelope(n: int, rate: int, lines: list[dict] | None = None):
    """The music's gain over `n` samples: LEVEL throughout, easing in over FADE_IN and out over
    FADE_OUT. (`lines`, the narration, doesn't change it: the music stays put under the voice.)"""
    import numpy as np

    g = np.full(n, LEVEL, dtype=np.float32)
    fi, fo = min(n, int(FADE_IN * rate)), min(n, int(FADE_OUT * rate))
    g[:fi] *= _ease(np.linspace(0, 1, fi, dtype=np.float32))
    g[n - fo :] *= _ease(np.linspace(1, 0, fo, dtype=np.float32))
    return g


def bed(seed: str, n: int, rate: int, lines: list[dict], decode) -> "object | None":
    """The music for `n` samples, levelled and faded, or None with no tracks.
    `decode(path, tempo)` gives a file's mono samples at `rate`, slowed by `tempo` (same pitch). A
    track shorter than the video loops with a 2-second crossfade."""
    import numpy as np

    track = pick(seed)
    if track is None:
        return None
    s = decode(track, TEMPO).astype(np.float32)
    if not len(s):
        return None
    rms = float(np.sqrt(np.mean(s ** 2))) or 1.0
    s = s * (TARGET_RMS / rms)
    x = int(2 * rate) if len(s) > 4 * rate else 0  # a very short track just repeats
    out = np.zeros(n, dtype=np.float32)
    i = 0
    while i < n:
        take = s[: n - i].copy()
        if i and x and len(take) > x:  # crossfade into the loop: the tail fades out as the top fades in
            take[:x] *= np.linspace(0, 1, x, dtype=np.float32)
            out[i : i + x] *= np.linspace(1, 0, x, dtype=np.float32)
        out[i : i + len(take)] += take
        i += len(s) - x
    return out * envelope(n, rate, lines)
