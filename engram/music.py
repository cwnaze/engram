"""Background music for the videos: calm CC0 ambient tracks (assets/music, listed in its
SOURCES.md), each with a gentle dip in the voice's range so it doesn't crowd the narration.

Music under an explanation costs learning (Moreno & Mayer 2000, the coherence principle), so the two
kinds of video use it differently:
- a video: music only where no one is speaking (the opening, a quick check's thinking time, the end).
  It swells slowly into a long quiet and is gone before the voice comes back. A pause too short for
  that stays silent: music that came and went in four seconds sounded like a mistake.
- a short: a quiet, steady bed under the whole thing, about 20 dB below the voice. Viewers expect one,
  and a short has little explaining in it. On by default; videos have it off unless turned on.

One track is picked per lesson, the same one every time, so the preview and the MP4 match.
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT

DIR = ROOT / "assets" / "music"
KINDS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}
VERSION = "2"  # bump when the tracks or a short's bed change: older renders aren't reused
VIDEO_VERSION = "3"  # the same for how a video's music is mixed (only videos with music on count)

TARGET_RMS = 0.1  # every track is prepared at this loudness (and brought to it again when mixed)
SHORT = 0.07  # a short's bed: ~0.007 RMS against a voice around 0.07, about 20 dB under it
GAP = 0.11  # a video's quiet stretches: a little fuller, ~16 dB under the voice, since nothing competes with it
QUIET = 6.0  # a quiet shorter than this (seconds) stays silent in a video: there's no room to come and go gently
RISE, FALL = 3.5, 3.0  # seconds to swell in after the quiet starts; to fade out, ending as the voice begins
TEMPO = 1.0  # played as recorded
FADE_IN, FADE_OUT = 3.0, 5.0  # seconds, at the start and end of the video
# kept for the player: the same numbers drive web/video.js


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


def _swell(x):
    """A video's fade: the S-curve squared. Loudness is heard by ratio, so a plain S-curve is most of
    the way up in its first moments; this one stays faint at the quiet end, where a fade is noticed."""
    return _ease(x) ** 2


def _speech(n: int, rate: int, lines: list[dict]):
    """A 0/1 mask over `n` samples: 1 where someone is speaking, with pauses under QUIET filled in."""
    import numpy as np

    spans = sorted((float(l["start"]), float(l["start"]) + float(l.get("duration") or len(l.get("samples", ())) / rate))
                   for l in lines)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a - merged[-1][1] < QUIET:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    mask = np.zeros(n, dtype=np.float32)
    for a, b in merged:
        mask[max(0, int(a * rate)) : max(0, int(b * rate))] = 1
    return mask, merged


def envelope(n: int, rate: int, lines: list[dict] | None = None, short: bool = False):
    """The music's gain over `n` samples. A short: SHORT throughout. A video: GAP where no one has
    spoken for QUIET seconds, easing up over RISE once the voice stops and down over FALL so it is
    gone when the voice starts, silent under speech. Both ease in over FADE_IN and out over FADE_OUT."""
    import numpy as np

    if short or not lines:
        g = np.full(n, SHORT if short else GAP, dtype=np.float32)
    else:
        _, spans = _speech(n, rate, lines)
        g = np.full(n, GAP, dtype=np.float32)
        fall, rise = int(FALL * rate), int(RISE * rate)
        for a, b in spans:
            i, j = max(0, int(a * rate)), min(n, int(b * rate))
            g[i:j] = 0
            k = max(0, i - fall)  # out before the voice
            if i > k:
                g[k:i] = np.minimum(g[k:i], GAP * _swell(np.linspace(1, 0, i - k, dtype=np.float32)))
            e = min(n, j + rise)  # back up after it
            if e > j:
                g[j:e] = np.minimum(g[j:e], GAP * _swell(np.linspace(0, 1, e - j, dtype=np.float32)))
    fi, fo = min(n, int(FADE_IN * rate)), min(n, int(FADE_OUT * rate))
    g[:fi] *= _ease(np.linspace(0, 1, fi, dtype=np.float32))
    g[n - fo :] *= _ease(np.linspace(1, 0, fo, dtype=np.float32))
    return g


def bed(seed: str, n: int, rate: int, lines: list[dict], decode, short: bool = False) -> "object | None":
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
    return out * envelope(n, rate, lines, short)
