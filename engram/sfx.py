"""Sound effects for the videos, synthesized here (no recorded samples, so nothing to license):
whooshes for scene changes and camera moves, swishes for things that travel or rearrange, ticks
for pieces that build in, a pop on the payoff, a chime on a revealed answer.

Each sound is written as a few slightly different takes (pitch and timing vary a little) so a
run of the same sound doesn't feel mechanical. The player loads these files and plays them on the
engine's events; the YouTube export mixes the same files at the same events, so the preview and
the MP4 sound alike. MAP and GAIN are the one place that says which event makes which sound.
"""

from __future__ import annotations

import json
import math
import random
import wave
from pathlib import Path

from .config import settings

RATE = 48000
TAKES = 6
VERSION = "5"  # bump to regenerate the files after changing a sound
DIR = settings.data / "sfx"

# engine action -> sound. "do:kind" (the object it acts on) wins over "do"; actions not listed are
# silent (unfocus, set). "section" is a scene change.
MAP = {
    "section": "whoosh", "camera": "whoosh-soft",
    "move": "swish", "relayout": "swish", "math": "shuffle", "swap": "swap", "param": "ratchet",
    "add": "knock", "add:text": "tap", "add:title": "tap", "add:caption": "tap", "add:code": "tap",
    "add:math": "tap", "add:arrow": "draw", "add:edge": "draw", "add:plot": "draw", "add:axes": "draw",
    "pointer": "tick", "focus": "thump", "morph": "blip", "payoff": "pop", "exit": "fall",
}
# loudness of each sound against the narration (which peaks near 1.0), at full level; while the
# voice is speaking they play at DUCK of this, a subtle pointer at the visual the words are about
GAIN = {"whoosh": 0.50, "whoosh-soft": 0.32, "swish": 0.34, "shuffle": 0.30, "swap": 0.34, "ratchet": 0.30,
        "knock": 0.40, "tap": 0.30, "draw": 0.30, "tick": 0.34, "tock": 0.34, "thump": 0.20, "blip": 0.26,
        "pop": 0.50, "fall": 0.22, "chime": 0.42}
# seconds before the same sound may play again: focus happens constantly, so its thump is spaced out
COOLDOWN = {"thump": 2.5}
DUCK = 0.65  # most sounds land on a spoken word, so this is the level heard most: subtle, but there
# the export's pause-and-think card: a tick when it appears, soft tocks for the last seconds, a chime at the answer
CARD = {"appear": "tick", "count": "tock", "reveal": "chime"}


def sound_for(action: str, kind: str = "") -> str | None:
    return MAP.get(f"{action}:{kind}") or MAP.get(action)


# ---------------------------------------------------------------- synthesis


def _env(n: int, attack: float, release: float, curve: float = 3.0) -> list[float]:
    """An attack/decay envelope over n samples (fractions of the length)."""
    a, r = max(1, int(n * attack)), max(1, int(n * release))
    out = []
    for i in range(n):
        if i < a:
            out.append((i / a) ** 2)
        elif i >= n - r:
            out.append(((n - i) / r) ** curve)
        else:
            out.append(1.0)
    return out


def _bandpass(x: list[float], center, q: float = 1.2) -> list[float]:
    """A biquad band-pass whose center (Hz) may change over time (a function of the sample index)."""
    y, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
    for i, s in enumerate(x):
        f = center(i) if callable(center) else center
        w = 2 * math.pi * min(f, RATE * 0.45) / RATE
        alpha = math.sin(w) / (2 * q)
        b0, b2, a0, a1, a2 = alpha, -alpha, 1 + alpha, -2 * math.cos(w), 1 - alpha
        v = (b0 * s + b2 * x2 - a1 * y1 - a2 * y2) / a0
        x2, x1, y2, y1 = x1, s, y1, v
        y.append(v)
    return y


def _noise(n: int, rng: random.Random) -> list[float]:
    return [rng.uniform(-1, 1) for _ in range(n)]


def _norm(x: list[float], peak: float = 0.9) -> list[float]:
    m = max((abs(v) for v in x), default=0) or 1
    return [v * peak / m for v in x]


def whoosh(rng: random.Random, length: float = 0.72) -> list[float]:
    """Air moving past: noise through a band that sweeps up and back down, swelling then fading."""
    dur = length * rng.uniform(0.92, 1.08)
    n = int(RATE * dur)
    lo, hi = 280 * rng.uniform(0.9, 1.1), 2400 * rng.uniform(0.9, 1.1)
    sweep = lambda i: lo + (hi - lo) * math.sin(math.pi * min(1, i / n)) ** 1.5
    env = _env(n, 0.45, 0.5, 2.2)
    return _norm([s * e for s, e in zip(_bandpass(_noise(n, rng), sweep, 0.9), env)])


def swish(rng: random.Random, soft: bool = False) -> list[float]:
    """A quick swipe: a short rising band of noise."""
    dur = (0.22 if soft else 0.28) * rng.uniform(0.9, 1.1)
    n = int(RATE * dur)
    lo, hi = 700 * rng.uniform(0.85, 1.15), 4200 * rng.uniform(0.85, 1.15)
    sweep = lambda i: lo * (hi / lo) ** (i / n)
    env = _env(n, 0.35, 0.6, 2.5)
    return _norm([s * e for s, e in zip(_bandpass(_noise(n, rng), sweep, 1.4), env)])


def tick(rng: random.Random) -> list[float]:
    """A tiny, clean click: a high sine blip with a breath of noise, gone in a few hundredths."""
    n = int(RATE * 0.05)
    f = 2300 * rng.uniform(0.9, 1.12)
    noise = _bandpass(_noise(n, rng), 5200, 2.0)
    out = []
    for i in range(n):
        t = i / RATE
        out.append(math.sin(2 * math.pi * f * t) * math.exp(-t * 140) + 0.35 * noise[i] * math.exp(-t * 400))
    return _norm(out)


def tock(rng: random.Random) -> list[float]:
    """A soft wood block: a low partial and a hollow overtone, damped fast."""
    n = int(RATE * 0.12)
    f = 720 * rng.uniform(0.94, 1.06)
    out = []
    for i in range(n):
        t = i / RATE
        out.append((math.sin(2 * math.pi * f * t) + 0.45 * math.sin(2 * math.pi * f * 2.76 * t) * math.exp(-t * 60)) * math.exp(-t * 38))
    return _norm(out)


def blip(rng: random.Random) -> list[float]:
    """A short upward glide, for something that changes into something else."""
    n = int(RATE * 0.09)
    f0 = 760 * rng.uniform(0.93, 1.07)
    out, ph = [], 0.0
    for i in range(n):
        t = i / n
        ph += 2 * math.pi * f0 * (1 + 0.5 * t) / RATE
        out.append(math.sin(ph) * math.sin(math.pi * t) ** 0.6)
    return _norm(out)


def pop(rng: random.Random) -> list[float]:
    """The payoff: a round bubble pop (a falling sine) with a faint bright ring after it."""
    n = int(RATE * 0.5)
    f0 = 520 * rng.uniform(0.95, 1.05)
    out, ph = [], 0.0
    for i in range(n):
        t = i / RATE
        ph += 2 * math.pi * f0 * (0.55 + 0.45 * math.exp(-t * 30)) / RATE
        body = math.sin(ph) * math.exp(-t * 22)
        ring = 0.22 * (math.sin(2 * math.pi * f0 * 2 * t) + 0.5 * math.sin(2 * math.pi * f0 * 3 * t)) * math.exp(-t * 7) * min(1, t * 200)
        out.append(body + ring)
    return _norm(out)


def chime(rng: random.Random) -> list[float]:
    """A revealed answer: a soft major-third bell, a little slow to fade."""
    n = int(RATE * 1.3)
    base = 1046.5 * rng.uniform(0.99, 1.01)  # C6
    out = []
    for i in range(n):
        t = i / RATE
        att = min(1, t * 120)
        s = (math.sin(2 * math.pi * base * t) * math.exp(-t * 3.2)
             + 0.6 * math.sin(2 * math.pi * base * 1.26 * t) * math.exp(-t * 3.8) * min(1, max(0, (t - 0.07) * 120))
             + 0.18 * math.sin(2 * math.pi * base * 2.01 * t) * math.exp(-t * 7))
        out.append(s * att)
    return _norm(out)


def knock(rng: random.Random) -> list[float]:
    """A shape landing: a soft marimba-like knock (a round low tone, quickly damped)."""
    n = int(RATE * 0.22)
    f = rng.choice([392, 440, 494, 523, 587]) * rng.uniform(0.99, 1.01)  # a few notes, so landings vary
    out = []
    for i in range(n):
        t = i / RATE
        out.append((math.sin(2 * math.pi * f * t) + 0.25 * math.sin(2 * math.pi * f * 4 * t) * math.exp(-t * 80)) * math.exp(-t * 18) * min(1, t * 900))
    return _norm(out)


def tap(rng: random.Random) -> list[float]:
    """A label appearing: a light, dry tap (a high damped tone with a soft transient)."""
    n = int(RATE * 0.06)
    f = 1500 * rng.uniform(0.85, 1.2)
    noise = _bandpass(_noise(n, rng), 3500, 1.5)
    out = [(0.7 * math.sin(2 * math.pi * f * (i / RATE)) * math.exp(-(i / RATE) * 90) + 0.5 * noise[i] * math.exp(-(i / RATE) * 260)) for i in range(n)]
    return _norm(out)


def draw(rng: random.Random) -> list[float]:
    """A line drawing itself: a short zip, a narrow band of noise rising in pitch."""
    dur = 0.32 * rng.uniform(0.85, 1.15)
    n = int(RATE * dur)
    lo, hi = 900 * rng.uniform(0.85, 1.15), 3800 * rng.uniform(0.85, 1.15)
    sweep = lambda i: lo * (hi / lo) ** (i / n)
    env = _env(n, 0.15, 0.35, 2.0)
    return _norm([s * e for s, e in zip(_bandpass(_noise(n, rng), sweep, 4.0), env)])


def ratchet(rng: random.Random) -> list[float]:
    """Something turning: a run of tiny clicks that speeds up and slows down, like a dial."""
    dur = 0.5 * rng.uniform(0.9, 1.1)
    n = int(RATE * dur)
    clicks, t = [], 0.02
    while t < dur - 0.02:
        clicks.append(t)
        gap = 0.055 - 0.035 * math.sin(math.pi * t / dur)  # closer together in the middle of the turn
        t += gap * rng.uniform(0.9, 1.1)
    out = [0.0] * n
    f = 3000 * rng.uniform(0.9, 1.1)
    for c in clicks:
        start, amp = int(c * RATE), 0.6 + 0.4 * math.sin(math.pi * c / dur)
        for k in range(int(RATE * 0.012)):
            if start + k < n:
                tt = k / RATE
                out[start + k] += amp * math.sin(2 * math.pi * f * tt) * math.exp(-tt * 500)
    return _norm(out)


def shuffle(rng: random.Random) -> list[float]:
    """Pieces rearranging: two quick soft taps riding on a light swish."""
    base = swish(rng, soft=True)
    out = [0.6 * v for v in base]
    for at in (0.03, 0.11):
        t = tap(rng)
        start = int(at * RATE)
        for k, v in enumerate(t):
            if start + k < len(out):
                out[start + k] += 0.55 * v
    return _norm(out)


def swap(rng: random.Random) -> list[float]:
    """Two things trading places: a swish up, then one down."""
    up, down = swish(rng), swish(rng)
    down = down[::-1]
    gap = int(RATE * 0.05)
    out = [0.0] * (len(up) // 2 + gap + len(down))
    for k, v in enumerate(up):
        out[k] += 0.8 * v
    for k, v in enumerate(down):
        out[len(up) // 2 + gap + k] += 0.7 * v
    return _norm(out)


def thump(rng: random.Random) -> list[float]:
    """Attention, quietly: a low, soft, unpitched-feeling wood thump (no ring, so it never reads as a ding)."""
    n = int(RATE * 0.1)
    f = 260 * rng.uniform(0.92, 1.08)
    out = [(math.sin(2 * math.pi * f * (i / RATE)) + 0.3 * math.sin(2 * math.pi * f * 1.9 * (i / RATE)) * math.exp(-(i / RATE) * 90))
           * math.exp(-(i / RATE) * 45) * min(1, (i / RATE) * 400) for i in range(n)]
    return _norm(out)


def fall(rng: random.Random) -> list[float]:
    """Something leaving: a soft swish falling in pitch."""
    return swish(rng, soft=True)[::-1]


SOUNDS = {"whoosh": whoosh, "whoosh-soft": lambda r: whoosh(r, 0.45), "swish": swish,
          "shuffle": shuffle, "swap": swap, "ratchet": ratchet, "knock": knock, "tap": tap, "draw": draw,
          "tick": tick, "tock": tock, "thump": thump, "blip": blip, "pop": pop, "fall": fall, "chime": chime}


# ---------------------------------------------------------------- files


def _write(path: Path, samples: list[float]) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(int(max(-1, min(1, s)) * 32767).to_bytes(2, "little", signed=True) for s in samples))


def ensure() -> Path:
    """Write every take of every sound once (again when VERSION changes). Returns the folder."""
    stamp = DIR / "version.txt"
    if stamp.exists() and stamp.read_text(encoding="utf-8").strip() == VERSION and all(
            (DIR / f"{name}-{k}.wav").exists() for name in SOUNDS for k in range(TAKES)):
        return DIR
    DIR.mkdir(parents=True, exist_ok=True)
    for old in DIR.glob("*.wav"):  # sounds renamed or dropped since the last version
        old.unlink()
    for name, make in SOUNDS.items():
        for k in range(TAKES):
            _write(DIR / f"{name}-{k}.wav", make(random.Random(f"{name}:{k}")))
    stamp.write_text(VERSION, encoding="utf-8")
    return DIR


def manifest() -> dict:
    """What the player needs: the event map, each sound's gain and takes, and the card cues."""
    return {"map": MAP, "gain": GAIN, "duck": DUCK, "cooldown": COOLDOWN, "card": CARD, "takes": TAKES,
            # the version in the URL: a browser never mixes takes cached from an older version
            "sounds": {name: [f"/api/sfx/{name}-{k}.wav?v={VERSION}" for k in range(TAKES)] for name in SOUNDS}}


def ducked(voice_level: float) -> float:
    """The gain factor for a sound where the narration is at this RMS level: full in a pause, DUCK
    under speech (a subtle pointer, not a distraction)."""
    return DUCK if voice_level > 0.02 else 1.0


def cues(events: list[dict], checks: dict | None = None) -> list[tuple[float, str]]:
    """(time, sound) for a film's events and its check cards, the same sounds the player plays.
    The same sound twice within 60 ms plays once, so a burst of adds is one tick, not a rattle."""
    out: list[tuple[float, str]] = []
    for e in events:
        name = sound_for(e.get("do", ""), e.get("kind", ""))
        if name:
            out.append((float(e["at"]), name))
    for c in (checks or {}).values():
        out.append((c["start"] + 0.1, CARD["appear"]))
        for k in (3, 2, 1):
            out.append((c["reveal_at"] - k, CARD["count"]))
        out.append((c["reveal_at"], CARD["reveal"]))
    out.sort()
    kept: list[tuple[float, str]] = []
    last: dict[str, float] = {}
    for t, name in out:
        if t - last.get(name, -1e9) >= COOLDOWN.get(name, 0.06):
            kept.append((t, name))
            last[name] = t
    return kept


if __name__ == "__main__":  # python -m engram.sfx: write the files and print the manifest
    ensure()
    print(json.dumps(manifest(), indent=2))
