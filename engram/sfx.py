"""Sound effects for the videos: recordings from the Wyzowl SFX Kit (CC0), each chosen for the
moment it marks. A soft whoosh for a new section or the camera, swishes for things that travel or
rearrange, a pop for something appearing, ticks for each step, a marimba chord when a point lands,
a two-bell chime on a revealed answer.

Each sound has a couple of takes (different recordings of the same kind) so a run of it doesn't
repeat one file. The player loads these files and plays them on the engine's events; the YouTube
export mixes the same files at the same events, so the preview and the MP4 sound alike. MAP and
GAIN are the one place that says which event makes which sound; LIBRARY says which recording.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT

RATE = 48000
VERSION = "27"  # in the files' URLs: bump after changing a sound, so browsers don't keep the old one
DIR = ROOT / "assets" / "sfx"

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
    # the 3D stage: the camera going somewhere, a thing changing into another, a count running, a trace
    # being drawn; a thing lifted, opened or cut makes the swish of something moving
    "shot": "swoosh", "dive": "passage", "become": "blip", "count": "tick", "trace": "bell", "aim": "bell",
    "lift": "bell", "stretch": "bell", "lower": "bell", "raise": "bell", "flatten": "bell", "explode": "bell", "assemble": "bell", "cut": "snip", "form": "bell",
    "add:prop": "pip", "add:solid": "pip", "add:blocks": "pip", "add:bars3": "pip", "add:counter": "",
    "add:surface": "bell", "add:curve3": "bell", "add:vector3": "bell", "add:swarm": "bell", "add:space": "bell",
    # an array value flipping to a new one: the detent (counting up ticks a touch higher, down lower)
    "set": "tick",
    # a value sliding over a slot (a shift) ticks like a step; an insert or remove clicks once per
    # value that moves (the engine's steps) and pops as the new value lands or the old one leaves
    "set:slide": "tick", "insert": "pip", "remove": "pip",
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
# each sound's level, set against the narration: while the voice speaks (DUCK) a sound peaks about
# 12-13 dB under it (heard, never competing), a scene change or the payoff a little more, a word's note less
GAIN = {"passage": 0.111, "swoosh": 0.09, "resolve": 0.119, "bell": 0.08, "bell-up": 0.076, "bell-down": 0.076, "pip": 0.201, "tap": 0.209, "tick": 0.209, "peg": 0.187, "tock": 0.156, "thump": 0.115, "blip": 0.235, "chime": 0.108, "word": 0.037,
        # a picture's sound sits with the pop it replaces (about 12 dB under the voice), the long ones a little lower
        **{name: 0.09 for name in ("timer", "coin", "register", "lock", "page", "message", "shutter", "ding", "spark", "drip",
                                    "snip", "glitch", "buzz", "latch", "unbox", "pen", "check", "nope", "clip", "pin", "zoom",
                                    "note", "heartbeat", "splash")},
        **{name: 0.07 for name in ("clock", "typing", "power", "process", "scan", "ratchet")}}
# seconds before the same sound may play again: focus happens constantly, so its thump is spaced out
# Sounds tied to a specific visual event stay; the repetitive, loosely tied ones are thinned out, since
# those (not event sounds) are what cost learners in Moreno & Mayer 2000: the camera's swoosh at most
# every 4 s (not on every pan), a ratchet of ticks at most ~3 a second, bells under a second apart.
COOLDOWN = {**{name: 1.5 for name in ("clock", "typing", "power", "process", "scan", "ratchet")},
            "thump": 2.5, "bell": 0.8, "bell-up": 0.8, "bell-down": 0.8, "blip": 0.5, "swoosh": 4.0, "tick": 0.3}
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
            "tap": 8, "swoosh": 9, "tock": 1, "chime": 0, "thump": 9,
            # a picture's own sound outranks the generic ones: it carries what the thing is
            **{name: 3 for name in ("clock", "timer", "coin", "register", "lock", "page", "typing", "message", "shutter", "ding",
                                    "spark", "drip", "snip", "power", "process", "scan", "glitch", "buzz", "latch", "unbox",
                                    "pen", "check", "nope", "clip", "pin", "ratchet", "zoom", "note", "heartbeat", "splash")}}
DUCK = 0.65  # most sounds land on a spoken word, so this is the level heard most: subtle, but there
# the export's pause-and-think card: a tick when it appears, soft tocks for the last seconds, a chime at the answer
CARD = {"appear": "tick", "count": "tock", "reveal": "chime"}

# A picture drawn on screen (an "icon": engram/icons.py) plays what the thing sounds like, so the
# eye and the ear get the same idea at once: a clock ticks as its hands sweep, a coin drops, a lock
# clicks shut. Icons not listed make the ordinary sound of something appearing.
ICON_SOUNDS = {
    "clock": ["clock", "clock-1", "clock-3", "clock-9", "alarm-clock", "watch", "calendar-clock"],
    "timer": ["timer", "hourglass", "timer-reset"],
    "coin": ["coins", "circle-dollar-sign", "piggy-bank", "bitcoin", "circle-euro", "circle-pound-sterling", "hand-coins"],
    "register": ["dollar-sign", "banknote", "wallet", "credit-card", "receipt", "store", "shopping-cart", "shopping-bag"],
    "lock": ["lock", "lock-open", "key", "key-round", "shield", "shield-check", "fingerprint-pattern", "vault"],
    "page": ["book", "book-open", "notebook", "scroll", "newspaper", "library", "file", "file-text", "folder", "calendar", "clipboard"],
    "typing": ["keyboard", "terminal", "code", "laptop", "square-terminal"],
    "message": ["mail", "message-circle", "message-square", "send", "inbox", "at-sign"],
    "shutter": ["camera", "image", "scan-eye", "aperture"],
    "ding": ["bell", "bell-ring", "megaphone", "graduation-cap", "school"],
    "spark": ["lightbulb", "sparkles", "star", "trophy", "award", "gem", "brain", "wand-sparkles", "medal", "crown"],
    "drip": ["droplet", "droplets", "glass-water", "cloud-rain", "cup-soda", "flask-conical", "test-tube"],
    "snip": ["scissors"],
    "power": ["zap", "power", "plug", "battery", "battery-charging", "flame", "rocket"],
    "process": ["cpu", "server", "database", "hard-drive", "memory-stick", "cloud", "network", "router", "monitor", "smartphone", "calculator"],
    "scan": ["search", "radar", "wifi", "telescope", "microscope", "eye", "satellite-dish", "list-filter"],
    "glitch": ["bug", "skull", "link-broken", "triangle-exclamation-point", "octagon-exclamation-point"],
    "buzz": ["phone", "phone-call", "vibrate"],
    "latch": ["door-open", "door-closed", "package", "box", "archive", "warehouse"],
    "unbox": ["gift", "package-open"],
    "pen": ["pencil", "pen", "pen-line", "notebook-pen", "highlighter", "brush", "palette"],
    "check": ["check", "circle-check", "square-check", "badge-check", "thumbs-up", "list-checks"],
    "nope": ["x", "circle-x", "ban", "thumbs-down", "octagon-x"],
    "clip": ["link", "paperclip", "link-horizontal", "link-interlocked"],
    "pin": ["map-pin", "flag", "pin", "map", "target", "crosshair", "landmark"],
    "ratchet": ["wrench", "hammer", "settings", "cog", "gauge", "drill", "construction"],
    "zoom": ["plane", "car", "truck", "ship", "train-front", "wind", "send-horizontal", "fast-forward"],
    "note": ["keyboard-music", "file-music", "list-music", "eighth-note", "eighth-notes", "half-note", "guitar", "piano", "headphones", "mic"],
    "heartbeat": ["heart", "heart-pulse", "activity", "stethoscope"],
    "splash": ["waves-horizontal", "fish", "sailboat", "anchor"],
}
for _sound, _icons in ICON_SOUNDS.items():  # the engine names a picture's sound kind "icon:<name>"
    for _icon in _icons:
        MAP[f"add:icon:{_icon}"] = MAP[f"morph:icon:{_icon}"] = _sound


def sound_for(action: str, kind: str = "") -> str | None:
    key = f"{action}:{kind}"
    return (MAP[key] or None) if key in MAP else (MAP.get(action) or None)


# ---------------------------------------------------------------- the library
# Every sound is a recording from the Wyzowl SFX Kit (github.com/wyzowl/sfx-kit, CC0: no license
# to keep, no credit required), chosen by what it's for. Each name's files are its takes, played in
# turn so a run of the same sound doesn't repeat one recording. `python -m engram.sfx build <kit>`
# prepares them into assets/sfx/: mono, 48 kHz, 16-bit, each matched to LEVEL (the loudness the
# mix was set for, measured over its loudest 50 ms), so GAIN and DUCK hold.
LIBRARY = {
    "passage": ["whoosh-medium-soft", "whoosh-medium-medium"],  # a new scene: a standard transition
    "swoosh": ["whoosh-slow-soft", "whoosh-medium-soft"],  # the camera drifting to a detail and back
    "resolve": ["notification-success-warm", "notification-success-soft"],  # the payoff: a rolled marimba chord
    "bell": ["swish-soft", "swish-medium"],  # something moving or rearranging
    "bell-up": ["zip-in-soft", "zip-in-medium"],  # moving up or arriving
    "bell-down": ["zip-out-soft", "zip-out-medium"],  # moving down or away
    "pip": ["pop-small-in", "pop-medium-in"],  # one thing appearing
    "tap": ["keyboard-letter-soft", "keyboard-letter-medium"],  # a line of code appearing
    "tick": ["data-tick"],  # a value stepping to a new one
    "peg": ["click-hover-medium", "click-tap-soft"],  # each step of something built step by step
    "tock": ["click-latch-soft"],  # the last three seconds of a quick check
    "thump": ["impact-light-soft"],  # a soft landing
    "blip": ["digital-blip-subtle"],  # an equation's next step, a shape morphing
    "chime": ["notification-success-chime"],  # a quick check's answer revealed
    "word": ["tone-step-1"],  # a word appearing as it's said: a marimba C the engine tunes up the key
    # a picture's own sound (ICON_SOUNDS): what the thing itself sounds like. "id@from-to" is a cut
    # of a longer recording, in seconds.
    "clock": ["time-clock@0-1.25"],  # tick, tock
    "timer": ["time-timer"],  # a click and a bright ting-ting
    "coin": ["money-coin-drop"],  # a coin rings, bounces and rattles flat
    "register": ["money-register"],  # a key, the bell's ching
    "lock": ["mechanical-lock-light"],  # pins turning, a light bolt
    "page": ["props-page-turn"],  # lifted, swung over, falling flat
    "typing": ["keyboard-typing-quick-short"],  # a quick burst of keys
    "message": ["notification-message-in-soft"],  # a bubble and a warm note
    "shutter": ["mechanical-shutter-light"],  # ka-chik
    "ding": ["tone-ding-mid"],  # a small bell
    "spark": ["shimmer-short-soft"],  # a few soft glassy glints: an idea, a prize
    "drip": ["props-drip@0-0.7"],  # plink
    "snip": ["props-scissors"],
    "power": ["digital-power-up"],  # a click, a hum rising, a ping
    "process": ["digital-process-subtle"],  # a soft run of tiny pips: a machine at work
    "scan": ["digital-scan-subtle"],  # a soft tone gliding up: searching
    "glitch": ["digital-glitch-subtle"],
    "buzz": ["phone-vibrate-hand"],
    "latch": ["mechanical-latch-light"],  # a door or lid clicking shut
    "unbox": ["props-box-open"],
    "pen": ["writing-pen-tick"],  # a pen ticking a box
    "check": ["writing-marker-tick"],  # a tick mark drawn
    "nope": ["notification-failure-knock"],  # two wooden knocks, the second lower
    "clip": ["click-clip-medium"],  # a link, a paperclip
    "pin": ["impact-light-firm"],  # set down: a pin, a flag
    "ratchet": ["mechanical-ratchet-light"],  # a tool turning
    "zoom": ["whoosh-fast-soft"],  # something going fast: a rocket, a plane
    "note": ["tone-step-3"],  # music
    "heartbeat": ["impact-medium-soft@0-0.21"],
    "splash": ["props-splash"],
}
LEVEL = {**{name: 0.3 for name in ("clock", "timer", "coin", "register", "lock", "page", "typing", "message", "shutter", "ding",
                                    "spark", "drip", "snip", "power", "process", "scan", "glitch", "buzz", "latch", "unbox",
                                    "pen", "check", "nope", "clip", "pin", "ratchet", "zoom", "note", "heartbeat", "splash")},
         "passage": 0.42, "swoosh": 0.25, "resolve": 0.3, "bell": 0.44, "bell-up": 0.33, "bell-down": 0.35, "pip": 0.14,
         "tap": 0.12, "tick": 0.12, "peg": 0.16, "tock": 0.14, "thump": 0.18, "blip": 0.12, "chime": 0.37, "word": 0.49}
SOUNDS = tuple(LIBRARY)


def takes(name: str) -> int:
    return len(LIBRARY[name])


def ensure() -> Path:
    """The folder of prepared sounds (assets/sfx, shipped with engram)."""
    missing = [f"{n}-{k}.wav" for n in SOUNDS for k in range(takes(n)) if not (DIR / f"{n}-{k}.wav").is_file()]
    if missing:
        raise FileNotFoundError(f"sound effects missing from {DIR}: {', '.join(missing[:4])}; "
                                f"run `python -m engram.sfx build <path to wyzowl sfx-kit>`")
    return DIR


def build(kit: Path) -> None:
    """Prepare LIBRARY's sounds from a checkout of the Wyzowl SFX Kit into assets/sfx."""
    import numpy as np
    import soundfile as sf

    files = {p.stem: p for p in (kit / "sounds").rglob("*.wav")}

    def loudest(x, win=int(RATE * 0.05)):
        return max(float(np.sqrt((x[i : i + win] ** 2).mean())) for i in range(0, max(1, len(x) - win + 1), win // 2))

    DIR.mkdir(parents=True, exist_ok=True)
    for name, ids in LIBRARY.items():
        for k, entry in enumerate(ids):
            sid, _, cut = entry.partition("@")
            if sid not in files:
                raise FileNotFoundError(f"{sid} isn't in {kit}")
            x, sr = sf.read(files[sid], always_2d=True)
            x = x.mean(axis=1)
            if cut:  # "from-to" seconds of a longer recording
                a, b = (float(v) for v in cut.split("-"))
                x = x[int(a * sr) : int(b * sr)]
            if sr != RATE:
                x = np.interp(np.arange(int(len(x) * RATE / sr)) * sr / RATE, np.arange(len(x)), x)
            # trailing silence off, a 10 ms fade at the end so a trimmed tail doesn't click
            loud = np.nonzero(np.abs(x) > 1e-4)[0]
            x = x[: (loud[-1] + 1) if len(loud) else len(x)]
            fade = min(len(x), int(RATE * (0.06 if cut else 0.01)))  # a cut ends on a longer fade
            x[len(x) - fade :] *= np.linspace(1, 0, fade)
            x = x * (LEVEL[name] / max(loudest(x), 1e-6))
            x = x * min(1.0, 0.98 / max(float(np.abs(x).max()), 1e-6))
            sf.write(DIR / f"{name}-{k}.wav", x.astype(np.float32), RATE, subtype="PCM_16")
    (DIR / "SOURCES.md").write_text(
        "# Sound effects\n\nFrom the Wyzowl SFX Kit (https://github.com/wyzowl/sfx-kit), CC0 1.0: free to use for "
        "anything, no credit required. Prepared by `python -m engram.sfx build` (mono, 48 kHz, level-matched).\n\n"
        + "\n".join(f"- `{n}-{k}.wav`: `{sid}`" for n, ids in LIBRARY.items() for k, sid in enumerate(ids)) + "\n",
        encoding="utf-8")


def manifest() -> dict:
    """What the player needs: the event map, each sound's gain and takes, and the card cues."""
    from .delivery import LIFT
    from .tts import DIRECTED

    return {"map": MAP, "gain": GAIN, "duck": DUCK, "cooldown": COOLDOWN, "card": CARD, "bells": sorted(BELLS), "steady": sorted(STEADY),
            "gap": GAP, "priority": PRIORITY, "lift": LIFT, "levelled": list(DIRECTED),
            # the version in the URL: a browser never mixes takes cached from an older version
            "sounds": {name: [f"/api/sfx/{name}-{k}.wav?v={VERSION}" for k in range(takes(name))] for name in SOUNDS}}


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


if __name__ == "__main__":  # python -m engram.sfx [build <kit>]: prepare the sounds, or print the manifest
    import sys

    if sys.argv[1:2] == ["build"] and len(sys.argv) == 3:
        build(Path(sys.argv[2]).expanduser())
    ensure()
    print(json.dumps(manifest(), indent=2))
