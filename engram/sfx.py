"""Sound effects for the videos, synthesized here (no recorded samples, so nothing to license):
a warm swell of air settling on a low bell for a new section, a quiet swoosh for the camera, soft
pentatonic bells for things that travel or rearrange, vault-dial clicks for each step (a piece
landing, a value flipping), a soft bell chord when a point lands, a chime on a revealed answer.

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
VERSION = "24"  # bump to regenerate the files after changing a sound
DIR = settings.data / "sfx"

# engine action -> sound. "do:kind" (the object it acts on) wins over "do"; actions not listed are
# silent (unfocus, set). "section" is a scene change.
MAP = {
    # a new section: a warm swell of air settling on one low bell; the camera: a subtle swoosh
    "section": "passage", "camera": "swoosh",
    # continuous motion rings a soft bell (rising pair up, falling pair down, one note level: see BELLS)
    "move": "bell", "relayout": "bell", "swap": "bell", "param": "bell",
    # an equation's next step is a change, not a journey: one detent
    "math": "blip",
    # A sound marks a change worth watching, nothing else: an empty name is silence. Text and captions
    # simply appearing, lines drawing in, pointers arriving, things leaving and the spotlight shifting
    # (it moved on nearly every beat, a rhythm rather than a signal) make none.
    "add": "pip", "add:text": "", "add:title": "", "add:caption": "", "add:code": "tap",
    "add:math": "", "add:arrow": "bell", "add:edge": "", "add:plot": "bell", "add:axes": "bell", "add:pointer": "",
    "pointer": "peg", "focus": "", "focus:item": "peg", "unfocus": "", "morph": "blip", "payoff": "resolve", "exit": "",
    # an array value flipping to a new one: the detent (counting up ticks a touch higher, down lower)
    "set": "tick",
    # a word of on-screen text appearing as the narrator says it: a very soft chime, each word of a
    # label a note higher up the key (the engine picks the note), well under the payoff chord
    "reveal:word": "word",
    # traversal (a pointer sliding on, the highlight landing on the next item of a list: "pointer",
    # "focus:item" above) ticks the same tik as a list building
    # one step of something built step by step (an array's boxes, a tree's nodes, a list of three or
    # more things added together): a small, crisp
    # watch tick each, every one the same
    "step:click": "peg",
}
# loudness of each sound, set from a target of how far under the voice it sits while the voice speaks
# (clicks 8 dB under, bells 8, the payoff chord 6, a new section 5, the camera swoosh 11: clear, never
# over the words). The short detent clicks need far more gain than a long sound to be heard at all;
# set by ear-level rather than peak, they had sunk 15-17 dB under the voice and went unheard.
GAIN = {"passage": 0.26, "swoosh": 0.17, "resolve": 0.2, "bell": 0.12, "bell-up": 0.15, "bell-down": 0.15, "pip": 0.42, "tap": 0.49, "tick": 0.55, "peg": 0.51, "tock": 0.41, "thump": 0.27, "blip": 0.52, "chime": 0.23, "word": 0.046}
# seconds before the same sound may play again: focus happens constantly, so its thump is spaced out
# Sounds tied to a specific visual event stay; the repetitive, loosely tied ones are thinned out, since
# those (not event sounds) are what cost learners in Moreno & Mayer 2000: the camera's swoosh at most
# every 4 s (not on every pan), a ratchet of ticks at most ~3 a second, bells under a second apart.
COOLDOWN = {"thump": 2.5, "bell": 0.8, "bell-up": 0.8, "bell-down": 0.8, "blip": 0.5, "swoosh": 4.0, "tick": 0.3}
# A bell shows direction with its notes, not by sliding in pitch (a slide sounded like a "pew"): the
# motion's pitch glide picks a rising pair, a falling pair or a single note, and the bell isn't bent.
BELLS = {"bell"}
# sounds the player keeps on their exact note (no random detune, no following the playback speed):
# a run's ticks are even, and the word chimes are notes of the key
STEADY = {"peg", "word"}


def bell_for(name: str, glide) -> tuple[str, tuple[float, float]]:
    """The sound to play for a cue and how to bend it: a bell turns its glide into a note order."""
    if name not in BELLS:
        return name, glide
    g0, g1 = glide
    return ("bell-up" if g1 > g0 * 1.02 else "bell-down" if g1 < g0 * 0.98 else "bell"), (1.0, 1.0)
# Two sounds at nearly the same moment blur into noise: within GAP seconds only the more important
# one plays (lower is more important).
GAP = 0.15
PRIORITY = {"passage": 0, "resolve": 1, "bell-up": 2, "bell-down": 2, "bell": 3, "tick": 4, "peg": 4, "pip": 5, "word": 6, "blip": 7,
            "tap": 8, "swoosh": 9, "tock": 1, "chime": 0, "thump": 9}
DUCK = 0.65  # most sounds land on a spoken word, so this is the level heard most: subtle, but there
# the export's pause-and-think card: a tick when it appears, soft tocks for the last seconds, a chime at the answer
CARD = {"appear": "tick", "count": "tock", "reveal": "chime"}


def sound_for(action: str, kind: str = "") -> str | None:
    key = f"{action}:{kind}"
    return (MAP[key] or None) if key in MAP else (MAP.get(action) or None)


# ---------------------------------------------------------------- key
# Every pitched sound is in one key, C major pentatonic (C D E G A), equal-tempered: the bells, the
# chimes and the ring inside each click, so any two sounds that meet sound like they belong together.
SCALE = (0, 2, 4, 7, 9)  # semitones above C
NAMES = {"C": 0, "D": 2, "E": 4, "G": 7, "A": 9}


def note(name: str) -> float:
    """A scale note's frequency: "E6" -> 1318.51 Hz (A4 = 440)."""
    return 440.0 * 2 ** ((NAMES[name[0]] + 12 * (int(name[1:]) + 1) - 69) / 12)


def step(f: float, steps: int) -> float:
    """The scale note `steps` scale degrees above (or below, negative) the scale note nearest f."""
    midi = round(69 + 12 * math.log2(f / 440))
    octave, semis = divmod(midi, 12)
    i = min(range(len(SCALE)), key=lambda k: abs(SCALE[k] - semis))
    o, k = divmod(i + steps, len(SCALE))
    return 440.0 * 2 ** ((12 * (octave + o) + SCALE[k] - 69) / 12)


def semis(n: float) -> float:
    """The ratio of an equal-tempered interval of n semitones."""
    return 2 ** (n / 12)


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


def _air(rng: random.Random, length: float, lo: float, hi: float, attack: float = 0.4) -> list[float]:
    """Soft moving air: noise through a gentle band that opens a little and closes, with a smooth
    swell (rising for `attack` of the length) and nothing sharp in it."""
    n = int(RATE * length * rng.uniform(0.95, 1.05))
    band = lambda i: lo + (hi - lo) * math.sin(math.pi * min(1.0, i / n)) ** 2
    shaped = _bandpass(_bandpass(_noise(n, rng), band, 0.7), band, 0.7)  # two passes: rounder, no hiss
    out = []
    for i, v in enumerate(shaped):
        u = i / n
        env = math.sin(0.5 * math.pi * u / attack) ** 2 if u < attack else math.cos(0.5 * math.pi * (u - attack) / (1 - attack)) ** 2
        out.append(v * env)
    return out


def swoosh(rng: random.Random) -> list[float]:
    """The camera moving: a short, quiet breath of air."""
    return _norm(_air(rng, 0.42, 260, 1100, 0.45), 0.8)


def passage(rng: random.Random) -> list[float]:
    """A new section: a slow, warm swell of air that settles on one soft low bell."""
    out = _air(rng, 1.0, 180, 760, 0.55)
    note = _bell(rng, PENTATONIC[0] / 2 * rng.uniform(0.998, 1.002), length=1.8)  # C4, an octave under the motion bells
    start = int(0.5 * RATE)
    out = [0.6 * v for v in out] + [0.0] * max(0, start + len(note) - len(out))
    for k, v in enumerate(note):
        out[start + k] += 0.55 * v
    return _norm(out, 0.85)


def resolve(rng: random.Random) -> list[float]:
    """Emphasis, the point landing: a soft bell chord, root then its major third and fifth just after."""
    root = rng.choice(PENTATONIC[:3])
    out: list[float] = []
    for k, ratio in enumerate((1.0, semis(4), semis(7))):  # root, major third, fifth
        note = _bell(rng, root * ratio * rng.uniform(0.998, 1.002), length=1.9)
        start = int(k * 0.045 * RATE)
        out += [0.0] * max(0, start + len(note) - len(out))
        for j, v in enumerate(note):
            out[start + j] += (1.0, 0.7, 0.55)[k] * v
    return _norm(out, 0.8)


# Two kinds of sound, by what's on screen. A step (something landing, a label appearing, an array
# building box by box, a value flipping) is a detent, somewhere between a vault dial and a prize
# wheel's flapper: a soft plastic snap, a short woody "tok" whose pitch drops a hair, a muffled weight
# under it, and a faint second catch as the pawl settles. Nothing in it hisses; a run of steps clicks
# once per step, like the wheel passing its pegs. Solid, not heavy: a steel overtone and a
# little weight make it sound machined rather than a toy, without thudding. Continuous motion (a move, a line drawing,
# something leaving) is a soft bell: a rising pair of notes for something going up, a falling pair
# going down, one note when it stays level.


def _lowpass(x: list[float], cutoff: float) -> list[float]:
    """A gentle one-pole low-pass: rounds off the top so nothing is sharp."""
    k = 1 - math.exp(-2 * math.pi * cutoff / RATE)
    y, v = [], 0.0
    for s in x:
        v += k * (s - v)
        y.append(v)
    return y


def _detent(rng: random.Random, snap: float = 0.6, tok: float = 1000, body: float = 1.0, weight: float = 210,
            catch: float = 0.3, length: float = 0.08, soft: float = 3600) -> list[float]:
    """One detent click, sturdy rather than plastic: a dull snap, a dense tok with a faint machined
    overtone, a heavy weight under it, then the pawl's quiet second catch."""
    n = int(RATE * length)
    below = step(tok, -1)  # the catch rings one scale note under the tok
    tok *= rng.uniform(0.994, 1.006)  # takes differ by a hair, never enough to leave the key
    below *= rng.uniform(0.994, 1.006)
    weight *= rng.uniform(0.994, 1.006)
    flap = _bandpass(_noise(n, rng), 1500 * rng.uniform(0.94, 1.06), 2.0)  # dull, close: no rattle, no hiss
    gap = rng.uniform(0.012, 0.018)
    out = []
    for i in range(n):
        t = i / RATE
        att = min(1.0, t * 2500)  # 0.4 ms: soft-edged, never a spike
        drop = 1 - 0.1 * min(1.0, t * 50)  # the tok sags a little as it dies, like a peg letting go
        v = (snap * 0.6 * flap[i] * math.exp(-t * 1300)
             + 0.6 * math.sin(2 * math.pi * tok * drop * t) * math.exp(-t * 170)
             + 0.2 * math.sin(2 * math.pi * tok * 2.43 * t) * math.exp(-t * 300)  # steel, not plastic
             + body * 0.5 * math.sin(2 * math.pi * weight * t) * math.exp(-t * 120)
             + body * 0.08 * math.sin(2 * math.pi * weight * 0.5 * t) * math.exp(-t * 110))  # a hint of the mass behind it
        tc = t - gap
        if tc > 0:
            v += catch * (0.45 * math.sin(2 * math.pi * below * tc) * math.exp(-tc * 260)
                          + 0.2 * body * math.sin(2 * math.pi * weight * tc) * math.exp(-tc * 180)
                          + 0.25 * flap[i] * math.exp(-tc * 1600))
        out.append(att * v)
    return _lowpass(out, soft)


# Soft bells for continuous motion: notes of a major pentatonic (any two sound calm together), a
# rounded strike and a long, gentle ring. Pitched in the middle of the voice's range above it, warm
# rather than glassy.
PENTATONIC = [note(n) for n in ("C5", "D5", "E5", "G5", "A5")]


def _bell(rng: random.Random, freq: float, length: float = 1.6) -> list[float]:
    n = int(RATE * length)
    out = []
    for i in range(n):
        t = i / RATE
        strike = math.sin(0.5 * math.pi * min(1.0, t * 160))  # a felt mallet: 6 ms in, no click
        out.append(strike * (math.sin(2 * math.pi * freq * t) * math.exp(-t * 2.4)
                             + 0.28 * math.sin(2 * math.pi * freq * 2.005 * t) * math.exp(-t * 4.5)
                             + 0.08 * math.sin(2 * math.pi * freq * 3.01 * t) * math.exp(-t * 8)
                             + 0.12 * math.sin(2 * math.pi * freq * 0.5 * t) * math.exp(-t * 3)))  # a little warmth under it
    return out


def _notes(rng: random.Random, steps: list[int], gap: float = 0.13) -> list[float]:
    """Bell notes `steps` scale-degrees apart, `gap` seconds after one another, from a random root."""
    root = rng.randrange(0, len(PENTATONIC) - max(0, max(steps)))
    out: list[float] = []
    for k, step in enumerate(steps):
        note = _bell(rng, PENTATONIC[root + step] * rng.uniform(0.998, 1.002))
        start = int(k * gap * RATE)
        out += [0.0] * max(0, start + len(note) - len(out))
        for j, v in enumerate(note):
            out[start + j] += (1.0 if k == len(steps) - 1 else 0.8) * v
    return out


def bell(rng: random.Random) -> list[float]:
    """Level motion (sideways, rearranging, a line drawing): one soft bell."""
    return _norm(_notes(rng, [0]), 0.8)


def bell_up(rng: random.Random) -> list[float]:
    """Something rising: two bells, the second a step or two higher."""
    return _norm(_notes(rng, [0, rng.choice([1, 2])]), 0.8)


def bell_down(rng: random.Random) -> list[float]:
    """Something falling or leaving: two bells, the second lower."""
    up = rng.choice([1, 2])
    root = rng.randrange(up, len(PENTATONIC))
    out = _bell(rng, PENTATONIC[root])
    low = _bell(rng, PENTATONIC[root - up])
    start = int(0.13 * RATE)
    out += [0.0] * max(0, start + len(low) - len(out))
    for j, v in enumerate(low):
        out[start + j] += v
    return _norm([0.8 * v for v in out], 0.8)


def tick(rng: random.Random) -> list[float]:
    """A pointer stepping, a value flipping, a box landing in a run: the wheel passing one peg."""
    return _norm(_detent(rng, snap=0.75, tok=note("E6"), body=0.6, weight=note("E4"), catch=0.3, length=0.055))


# The step tik (an array box, a tree node): a watch's tick, tuned by ear. A watch tick is not one click but the
# escapement's few tiny impacts a couple of milliseconds apart (unlock, impulse, lock): that is what
# makes it precise. Its ring sits on a note of the key and its overtone a few scale steps above;
# decays are per second, times in ms, jitter the % pitch difference between takes. Every tick in a
# run is the same note: steady, like a second hand.
PEG = {"note": "G8", "decay": 1400, "overtone": 0.6, "overtoneSteps": 2, "noise": 0.8, "noiseHz": 8500, "noiseDecay": 4500,
       "body": 0.0, "bodyNote": "G6", "clicks": 3, "escapeMs": 2.6, "later": 0.55, "attackMs": 1.65, "lowpass": 9000,
       "lengthMs": 18, "jitter": 0.3}  # a watch's tick, calm: the escapement's three impacts, each eased in, no bite on top


def _dial(rng: random.Random, p: dict) -> list[float]:
    """One watch tick from PEG-style parameters: `clicks` impacts `escapeMs` apart, the first full and
    the later ones at `later` (each a little softer again), each a grain of contact and a short ring
    with its overtone, and each eased in over `attackMs` (so none of them hits hard); a trace of body
    under the first."""
    n = int(round(RATE * p["lengthMs"] / 1000))
    f = note(p["note"]) * (1 + rng.uniform(-1, 1) * p["jitter"] / 100)
    over = step(note(p["note"]), int(p["overtoneSteps"])) / note(p["note"])
    body = note(p["bodyNote"])
    grain = _bandpass(_noise(n, rng), p["noiseHz"], 1.5)
    att = p["attackMs"] / 1000
    hits = [(k * p["escapeMs"] / 1000, 1.0 if k == 0 else p["later"] * 0.8 ** (k - 1)) for k in range(int(p["clicks"]))]
    out = []
    for i in range(n):
        t = i / RATE
        v = p["body"] * math.sin(2 * math.pi * body * t) * math.exp(-t * p["decay"] * 0.5)
        for t0, level in hits:
            tc = t - t0
            if tc >= 0:
                ease = min(1.0, tc / att) if att > 0 else 1.0
                v += ease * level * (p["noise"] * grain[i] * math.exp(-tc * p["noiseDecay"])
                              + math.sin(2 * math.pi * f * tc) * math.exp(-tc * p["decay"])
                              + p["overtone"] * math.sin(2 * math.pi * f * over * tc) * math.exp(-tc * p["decay"] * 1.6))
        out.append(v)
    out = _lowpass(out, p["lowpass"])
    tail = min(n, int(round(RATE * 0.002)))  # a 2 ms fade at the very end: no click from the cut
    for i in range(tail):
        out[n - 1 - i] *= i / tail
    return _norm(out)


def peg(rng: random.Random) -> list[float]:
    """One step of a run (an array box, a tree node): a watch's tick (PEG). The pitch varies only a hair
    between takes, so a run sounds even."""
    return _dial(rng, PEG)


def tock(rng: random.Random) -> list[float]:
    """A countdown second: a lower, rounder detent, the dial's heavy notch."""
    return _norm(_detent(rng, snap=0.4, tok=note("G5"), body=0.9, weight=note("A3"), catch=0.35, length=0.08, soft=3000))


def blip(rng: random.Random) -> list[float]:
    """Something changing into something else: a detent with a higher, clearer tok."""
    return _norm(_detent(rng, snap=0.55, tok=note("A6"), body=0.5, weight=note("E4"), catch=0.25, length=0.055))


def chime(rng: random.Random) -> list[float]:
    """A revealed answer: a soft major third on felt-mallet bells, the third just after the root."""
    base = PENTATONIC[0] * 2 * rng.uniform(0.998, 1.002)  # C6, an octave over the motion bells
    first, third = _bell(rng, base, 1.5), _bell(rng, base * semis(4), 1.4)
    start = int(0.07 * RATE)
    out = first + [0.0] * max(0, start + len(third) - len(first))
    for j, v in enumerate(third):
        out[start + j] += 0.65 * v
    return _norm(out)


def word_chime(rng: random.Random) -> list[float]:
    """A word appearing as it's said: one very soft bell note (C6), a felt mallet and a short, clean
    fade. Quieter and simpler than the payoff chord, so a payoff still lands as the bigger moment."""
    f = note("C6") * rng.uniform(0.999, 1.001)
    n = int(RATE * 0.9)
    out = []
    for i in range(n):
        t = i / RATE
        strike = math.sin(0.5 * math.pi * min(1.0, t * 90))  # 11 ms in: no edge at all
        out.append(strike * (math.sin(2 * math.pi * f * t) * math.exp(-t * 5.0)
                             + 0.16 * math.sin(2 * math.pi * f * 2.0 * t) * math.exp(-t * 9.0)
                             + 0.04 * math.sin(2 * math.pi * f * 3.0 * t) * math.exp(-t * 14.0)))
    tail = int(RATE * 0.05)
    for i in range(tail):
        out[n - 1 - i] *= i / tail
    return _norm(out, 0.8)


# One thing appearing: the step tik's family (PEG), one rounded tap a fourth lower and softer, airy
# rather than solid. It replaced a weighty detent (heard as too dense) after a side-by-side listen.
PIP = {**PEG, "note": "A6", "decay": 700, "overtone": 0.3, "overtoneSteps": 2, "noise": 0.35, "noiseHz": 5000,
       "noiseDecay": 3000, "clicks": 1, "attackMs": 2.6, "lowpass": 6500, "lengthMs": 38, "jitter": 0.4}


def pip(rng: random.Random) -> list[float]:
    """A shape landing: one soft, rounded tap (PIP)."""
    return _dial(rng, PIP)


def tap(rng: random.Random) -> list[float]:
    """A label appearing: a light detent, mostly the flapper's snap."""
    return _norm(_detent(rng, snap=0.75, tok=note("G6"), body=0.5, weight=note("E4"), catch=0.25, length=0.05))


def thump(rng: random.Random) -> list[float]:
    """Attention, quietly: a soft, low notch with no snap to it."""
    return _norm(_detent(rng, snap=0.15, tok=note("D5"), body=0.9, weight=note("G3"), catch=0.15, length=0.09, soft=2000))


SOUNDS = {"passage": passage, "swoosh": swoosh, "resolve": resolve, "bell": bell, "bell-up": bell_up, "bell-down": bell_down,
          "pip": pip, "tap": tap, "tick": tick, "peg": peg, "tock": tock, "thump": thump, "blip": blip, "chime": chime,
          "word": word_chime}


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
    return {"map": MAP, "gain": GAIN, "duck": DUCK, "cooldown": COOLDOWN, "card": CARD, "takes": TAKES, "bells": sorted(BELLS), "steady": sorted(STEADY),
            "gap": GAP, "priority": PRIORITY,
            # the version in the URL: a browser never mixes takes cached from an older version
            "sounds": {name: [f"/api/sfx/{name}-{k}.wav?v={VERSION}" for k in range(TAKES)] for name in SOUNDS}}


def ducked(voice_level: float) -> float:
    """The gain factor for a sound where the narration is at this RMS level: full in a pause, DUCK
    under speech (a subtle pointer, not a distraction)."""
    return DUCK if voice_level > 0.02 else 1.0


def cues(events: list[dict], checks: dict | None = None) -> list[tuple[float, str, tuple[float, float]]]:
    """(time, sound, pitch glide) for a film's events and its check cards, the same sounds the player
    plays, bent the same way (the engine's `glide`: rising for what goes up, falling for what goes
    down). The same sound twice within 60 ms plays once, so a burst of adds is one tick, not a rattle."""
    out: list[tuple[float, str, tuple[float, float]]] = []
    for e in events:
        if e.get("quiet"):  # a caption change, or an add whose text sounds phrase by phrase instead
            continue
        name = sound_for(e.get("do", ""), e.get("kind", ""))
        if name:
            g = e.get("glide") or (1, 1)
            out.append((float(e["at"]), *bell_for(name, (float(g[0]), float(g[1])))))
    for c in (checks or {}).values():
        out.append((c["start"] + 0.1, CARD["appear"], (1, 1)))
        for k in (3, 2, 1):
            out.append((c["reveal_at"] - k, CARD["count"], (1, 1)))
        out.append((c["reveal_at"], CARD["reveal"], (1, 1)))
    out.sort()
    kept: list[tuple[float, str, tuple[float, float]]] = []
    last: dict[str, float] = {}
    for t, name, glide in out:
        if t - last.get(name, -1e9) < COOLDOWN.get(name, 0.06):
            continue
        if kept and t - kept[-1][0] < GAP:  # too close to the last one: the more important wins
            if PRIORITY.get(name, 5) >= PRIORITY.get(kept[-1][1], 5):
                continue
            kept.pop()
        kept.append((t, name, glide))
        last[name] = t
    return kept


def bend(samples, glide):
    """Play samples with their pitch gliding from glide[0] to glide[1] (and the length following, like
    a tape sped up or slowed down): the export's match for the player's playbackRate ramp."""
    import numpy as np

    g0, g1 = glide
    if g0 == g1 == 1 or not len(samples):
        return samples
    n = int(len(samples) / ((g0 + g1) / 2))
    rate = np.linspace(g0, g1, max(2, n))
    pos = np.concatenate([[0.0], np.cumsum(rate[:-1])])
    pos = pos[pos < len(samples) - 1]
    return np.interp(pos, np.arange(len(samples)), samples).astype(np.float32)


if __name__ == "__main__":  # python -m engram.sfx: write the files and print the manifest
    ensure()
    print(json.dumps(manifest(), indent=2))
