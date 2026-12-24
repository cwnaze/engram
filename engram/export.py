"""Export a lesson's video as an MP4 for YouTube, with captions (.srt) and chapter timestamps.

The video is the same motion graphics the player shows, rendered frame by frame in a headless
browser (web/film.html) on the voice's real word timings, with the narration mixed under it. A
scene's quick check becomes a pause-and-think card: the narrator reads the question, then the
choices stay on screen for a CHECK_HOLD-second countdown, then the answer is revealed and the narrator says why
it's right and, briefly, why each other choice isn't. Claude writes those reveal lines once per
lesson (cached next to the export).

Needs ffmpeg on the PATH (or ENGRAM_FFMPEG) to encode; `brew install ffmpeg` on a Mac.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import threading
import uuid
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from pathlib import Path

from . import covers, llm, tts
from . import delivery as directing
from .browser import GPU, launch
from .config import settings
from .lessons import _ask_json, store
from .schema import Lesson

EXPORTS = settings.data / "exports"
DRAFTS = settings.data / "drafts"
FPS = 30
RATE = 48000  # audio sample rate of the mixed track
# the themes web/util.js defines (THEMES there); an export renders in one of them
THEMES = ("atlas", "night", "paper", "chalkboard", "blueprint", "notebook", "studio", "warm")
CHECK_HOLD = 10.0  # seconds a quick check stays up before its answer is revealed
REVEAL_TAIL = 1.2  # seconds the revealed answer stays up after the narrator finishes
# An exported video plays this much faster than the film's own clock (picture, voice, captions and
# chapters together; the voice keeps its pitch). At 1.0 the YouTube render felt a hair slow.
SPEED = float(os.environ.get("ENGRAM_VIDEO_SPEED", "1.07"))
# ElevenLabs and Phonon already read at a natural pace; sped up 7% like the others, it sounded hurried
ELEVENLABS_SPEED = float(os.environ.get("ENGRAM_ELEVENLABS_SPEED", "1.0"))


def speed_for(provider: str) -> float:
    """How fast a video narrated by this voice plays (the player starts there too)."""
    return ELEVENLABS_SPEED if provider in ("elevenlabs", "phonon") else SPEED


class ExportError(RuntimeError):
    pass


def ffmpeg() -> str:
    exe = os.environ.get("ENGRAM_FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        raise ExportError("Exporting a video needs ffmpeg. Install it (on a Mac: brew install ffmpeg) and try again.")
    return exe


def pick_provider(provider: str | None = None) -> str:
    """The narration voice for an export: the one asked for, else VoiceStudio while it's running,
    else the default. The browser's own voice can't be recorded."""
    avail = tts.available()
    if provider:
        if provider not in avail or provider == "browser":
            raise ExportError(f"The {provider} voice isn't available for an export (available: {', '.join(p for p in avail if p != 'browser')}).")
        return provider
    if "voicestudio" in avail:
        return "voicestudio"
    choice = tts.default_provider()
    if choice == "browser":
        raise ExportError("No recordable voice is set up: start VoiceStudio, or install Kokoro (scripts/get-kokoro.sh).")
    return choice


# ---------------------------------------------------------------- quick-check reveals

REVEAL_SYSTEM = """\
You turn a lesson video's quick checks into a pause-and-think segment for a YouTube video. For
each check the viewer sees the question and the lettered choices for ten seconds, then the answer
is revealed. Write, for each check:
- "ask": what the narrator says when the card appears: the question, then "Pause the video and
  pick one." Read math the way a teacher says it aloud ("x squared", "the gradient of f",
  "P sub y"), never symbols or LaTeX. Don't read the choices out; they're on screen.
- "reveal": what the narrator says at the reveal, at most 3 short sentences: "The answer is
  <letter>." and why it's right, then why the others aren't, briefly, naming EVERY wrong letter
  ("A mixes up ...; B and D forget ..."). Always include that part. Plain spoken English, math said aloud, no symbols.
- "why": for each WRONG choice's letter, a reason shown on screen under it, at most 9 words, may
  use $...$ math ("forgets the minus sign").
Spell EVERY variable letter the way a voice must say it, the same way every time: "ex", "why",
"zee", "you", "vee", "Ay" for a matrix A, "ex one" for x1; never leave a bare x or y in "ask" or
"reveal". Say a vector by its components ("the vector four, one"), never "angle bracket"; a point
is "the point one, two"; f_x is "f sub ex".
Reply with one JSON object and nothing else: {"checks": [{"scene": <scene number>, "ask": str,
"reveal": str, "why": {"<letter>": str}}]}"""


# Added to the request, not to REVEAL_SYSTEM: that text is part of the cache's key, and a new key would
# write and record every finished lesson's reveals again.
REVEAL_MARKS = """

In "ask" and "reveal", write anything the voice must say differently from how it's written as
{on screen|spoken}, the spoken part one word joined with hyphens: "{x|ex} is less than {n|en}",
"the matrix {A|Ay}", "{f_x|f-sub-ex}", "{O(n)|O-of-n}". This replaces spelling letters out bare."""


def _marked(text: str) -> tuple[str, str] | None:
    """(spoken, on screen) of a line with {on screen|spoken} marks; None when it has none."""
    from .script import SAY

    if not SAY.search(text):
        return None
    return SAY.sub(lambda m: m[2].strip().replace(" ", "-"), text), SAY.sub(lambda m: m[1].strip().replace(" ", "\u00a0"), text)


# The reveals are written to be spoken: a variable is spelled the way the voice says it ("en minus
# one", "eye less than en"). On screen (captions, the reasons under wrong choices) it goes back to
# the letter. Word for word, so a caption still lines up with the voice's word timings.
SAID_LETTERS = {"en": "n", "ex": "x", "zee": "z", "vee": "v", "kay": "k", "jay": "j", "em": "m", "pee": "p", "cue": "q"}
# real words too ("why does...", "keep an eye on"): a letter only next to math
SAID_IF_MATH = {"eye": "i", "why": "y", "you": "u"}
MATH_WORDS = {"equals", "plus", "minus", "times", "over", "squared", "cubed", "sub", "less", "greater", "prime", "log",
              "divided", "zero", "one", "two", "three"} | set(SAID_LETTERS) | set(SAID_IF_MATH)


CAPTION_SYSTEM = """\
These lines were written for a text-to-speech voice, so single letters are spelled the way they're
said. Rewrite each line for the screen by changing ONLY those spelled letters back to the letter:
en -> n, ex -> x, why -> y, zee -> z, eye -> i, jay -> j, kay -> k, em -> m, pee -> p, cue -> q,
tee -> t, ess -> s, vee -> v, see -> c, you -> u, Ay -> A (a matrix), and "cap F" -> F (the word
cap before a capital letter goes). Change a word only when it IS a variable ("eye less than en" ->
"i less than n", "the constant see" -> "the constant c"); leave it when it's the ordinary word
("why does it work", "keep an eye on", "you can see"). Everything else stays word for word:
operations stay words ("x squared", "f sub x", "square root of", "plus"), nothing is rephrased,
added, dropped or turned into symbols like ^ _ sqrt. Lines marked "(math)" write each such letter
as $x$; the others write the plain letter.
Reply with one JSON object and nothing else: {"lines": {"<id>": "<the line for the screen>"}}"""

GAP = "\u2060"  # an invisible word: a spoken word that shows as nothing, keeping the caption aligned


def shown(text: str, math: bool = False) -> str:
    """Spoken text as it should read on screen: "eye less than en" -> "i less than n" (with `math`,
    each letter as $n$ for the card's KaTeX)."""
    words = text.split(" ")
    bare = [re.sub(r"^[^\w]+|[^\w]+$", "", w) for w in words]
    out = []
    for k, (w, b) in enumerate(zip(words, bare)):
        letter = "A" if b == "Ay" else SAID_LETTERS.get(b.lower())  # "Ay" is the matrix A
        if b.lower() == "cap" and k + 1 < len(bare) and re.fullmatch(r"[A-Z]", bare[k + 1]):
            out.append(GAP)  # "cap F" is how the voice says capital F: on screen just F (keeping its word slot)
            continue
        if letter is None and b.lower() in SAID_IF_MATH:
            # its neighbors in the same phrase (a comma or full stop ends the math: "eye plus plus,
            # why does..." is the word why), or "ex and why"
            said = set(SAID_LETTERS) | set(SAID_IF_MATH)
            # a comma ends the math, except in a list of variables ("ex, why")
            prev = bare[k - 1].lower() if k and (not re.search(r"[,.;:?!]$", words[k - 1]) or bare[k - 1].lower() in said) else ""
            nxt = bare[k + 1].lower() if k + 1 < len(bare) and not re.search(r"[,.;:?!]$", w) else ""
            pair = prev == "and" and k > 1 and bare[k - 2].lower() in said
            respect = prev == "to" and k > 1 and bare[k - 2].lower() == "respect"  # "with respect to why"
            # past a comma after math ("ex squared, why."): the variable, if the phrase ends or the math goes on
            listed = k and re.search(r",$", words[k - 1]) and bare[k - 1].lower() in MATH_WORDS and (not nxt or nxt in MATH_WORDS)
            if {prev, nxt} & MATH_WORDS or pair or respect or listed:
                letter = SAID_IF_MATH[b.lower()]
        if letter is None or "$" in w:
            out.append(w)
            continue
        out.append(w.replace(b, f"${letter}$" if math else letter, 1))
    text = " ".join(out)
    return text.replace(f"{GAP} ", "").replace(GAP, "") if math else text


def _order(lesson: Lesson, si: int, choices: list[str]) -> list[str]:
    """The checks' choices in a fixed shuffled order (the answer isn't always first), the same
    every export so the narration's letters match the card."""
    rng = random.Random(f"{lesson.id}:{si}")
    out = list(choices)
    rng.shuffle(out)
    return out


_REVEAL_LOCKS: dict[str, threading.Lock] = {}
_REVEAL_GUARD = threading.Lock()


def reveals(lesson: Lesson, log=print) -> dict[int, dict]:
    """{scene index: {order, answer, ask, reveal, why}} for every scene with a check, cached. One
    writer per lesson: a second caller (a reload, the export) waits and then reads the cache, instead
    of starting the same Claude calls again (reloads had six running at once)."""
    with _REVEAL_GUARD:
        lock = _REVEAL_LOCKS.setdefault(lesson.id, threading.Lock())
    with lock:
        out = _reveals(lesson, log)
    for si, c in out.items():  # not cached with them: a picture changes nothing that's said
        ck = lesson.video.scenes[si].check
        drawn = dict(zip(ck.choices, ck.pictures))
        if drawn and all(x in drawn for x in c["order"]):
            c["pictures"] = [drawn[x] for x in c["order"]]
    return out


def _reveals(lesson: Lesson, log=print) -> dict[int, dict]:
    checks = {si: sc.check for si, sc in enumerate(lesson.video.scenes) if sc.check}
    if not checks:
        return {}
    blocks = []
    for si, ck in checks.items():
        order = _order(lesson, si, ck.choices)
        lines = "\n".join(f"  {chr(65 + k)}. {c}" for k, c in enumerate(order))
        right = chr(65 + order.index(ck.answer)) if ck.answer in order else "?"
        blocks.append(f"Scene {si + 1} ({lesson.video.scenes[si].heading})\nQuestion: {ck.question}\n{lines}\n"
                      f"Correct: {right}\nWhy it's right: {ck.explanation}")
    prompt = "Quick checks:\n\n" + "\n\n".join(blocks)
    key = hashlib.sha256((REVEAL_SYSTEM + prompt).encode()).hexdigest()[:16]
    cache = EXPORTS / lesson.id / "reveals.json"
    if cache.exists():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("key") == key:
                checks_ = data["checks"]
                # reveals saved before screen versions existed get them once, saved with the rest
                if any("ask_shown" not in c for c in checks_.values()) and _captions(checks_):
                    cache.write_text(json.dumps({"key": key, "checks": checks_}, indent=2), encoding="utf-8")
                return {int(k): _for_screen(v) for k, v in checks_.items()}
        except (ValueError, KeyError):
            pass
    log("Writing the quick-check reveals")
    reply = _ask_json(REVEAL_SYSTEM + REVEAL_MARKS, prompt, effort="low", tier="light", step="reveal")
    by_scene = {int(c.get("scene", 0)) - 1: c for c in reply.get("checks") or [] if isinstance(c, dict)}
    out = {}
    for si, ck in checks.items():
        order = _order(lesson, si, ck.choices)
        got = by_scene.get(si, {})
        letter = chr(65 + order.index(ck.answer)) if ck.answer in order else "A"
        out[si] = {
            "order": order, "answer": ck.answer, "question": ck.question,
            "ask": str(got.get("ask") or f"{ck.question} Pause the video and pick one."),
            "reveal": str(got.get("reveal") or f"The answer is {letter}. {ck.explanation}"),
            "why": {str(k): str(v) for k, v in (got.get("why") or {}).items()},
        }
        for k in ("ask", "reveal"):  # the marks say both what's spoken and what's shown
            if marked := _marked(out[si][k]):
                out[si][k], out[si][f"{k}_shown"] = marked
            else:
                out[si][f"{k}_shown"] = out[si][k]
        out[si]["why_shown"] = dict(out[si]["why"])
    # a reply that spelled its letters out bare anyway ("ex") still gets screen versions written
    if any(shown(ck[k]) != ck[k] for ck in out.values() for k in ("ask", "reveal") if ck[f"{k}_shown"] == ck[k]):
        _captions(out)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"key": key, "checks": out}, indent=2), encoding="utf-8")
    return {si: _for_screen(v) for si, v in out.items()}


def _for_screen(ck: dict) -> dict:
    """A check's reveal with its on-screen text in letters, not spellings: captions for the spoken
    ask and reveal, and the reasons under the wrong choices. The AI's screen versions (_captions)
    when there are; the rule-based shown() when that step failed."""
    why = ck.get("why") or {}
    return {**ck, "ask_caption": ck.get("ask_shown") or shown(ck["ask"]),
            "reveal_caption": ck.get("reveal_shown") or shown(ck["reveal"]),
            "why": {k: (ck.get("why_shown") or {}).get(k) or shown(v, math=True) for k, v in why.items()}}


def _captions(checks: dict) -> bool:
    """Write each check's on-screen versions of its spoken lines (ask_shown, reveal_shown,
    why_shown) with one AI call; the voice keeps the spoken ones. Changes `checks` in place; False
    when the call failed (shown() covers the screen then)."""
    lines = {}
    for si, ck in checks.items():
        lines[f"{si}.ask"] = ck["ask"]
        lines[f"{si}.reveal"] = ck["reveal"]
        for k, v in (ck.get("why") or {}).items():
            lines[f"{si}.why.{k} (math)"] = v
    try:
        got = (_ask_json(CAPTION_SYSTEM, json.dumps(lines, ensure_ascii=False, indent=1), effort="low", tier="light",
                         step="reveal-captions").get("lines") or {})
    except Exception:
        return False
    def fits(spoken, screen):
        # word for word: the same count, less one for each "cap F" that became F; anything else was
        # rephrased, and shown() takes the line instead
        if not isinstance(screen, str) or not screen.strip():
            return None
        caps = len(re.findall(r"\bcap [A-Z]\b", spoken))
        return screen if len(screen.split()) == len(spoken.split()) - caps else None

    for si, ck in checks.items():
        ck["ask_shown"] = fits(ck["ask"], got.get(f"{si}.ask"))
        ck["reveal_shown"] = fits(ck["reveal"], got.get(f"{si}.reveal"))
        ck["why_shown"] = {k: v for k, w in (ck.get("why") or {}).items() if (v := fits(w, got.get(f"{si}.why.{k} (math)")))}
    return True


# ---------------------------------------------------------------- audio


def _decode(path: Path, tempo: float = 1.0):
    """A clip as mono float samples at RATE, slowed or sped by `tempo` (keeping its pitch)."""
    import numpy as np

    slow = ["-af", f"atempo={tempo}"] if tempo != 1.0 else []
    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), *slow, "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _voice(text: str, provider: str, gender: str, voicestudio_voice: str = "", how: str = "") -> dict:
    """One line's clip, said the way its beat asks (`how`: calm, curious, reveal ...) by a voice that can."""
    llm.check_stop()
    path, timing = tts.synthesize(text, provider, gender, voicestudio_voice, delivery=how or None)
    samples = _decode(path)
    if provider not in tts.DIRECTED:  # those come levelled; every other voice is levelled here
        samples = directing.master(samples, RATE)
    duration = len(samples) / RATE
    starts = (timing or {}).get("starts") or []
    return {"samples": samples, "duration": round(duration, 3), "starts": starts}


def _quietest(samples, lo: float, hi: float) -> float:
    """The quietest moment (seconds) between `lo` and `hi`: where a cut takes no one's word with it."""
    import numpy as np

    a, b, n = max(0, int(lo * RATE)), min(len(samples), int(hi * RATE)), int(0.03 * RATE)
    if b - a <= n:
        return (lo + hi) / 2
    power = np.concatenate([[0.0], np.cumsum(np.square(samples[a:b], dtype=np.float64))])
    loud = power[n:] - power[:-n]  # each 30 ms window's energy
    calm = np.flatnonzero(loud <= max(loud.min() * 2, 1e-9))  # a real pause is a run of these: its middle
    runs = np.split(calm, np.flatnonzero(np.diff(calm) > 1) + 1)
    run = max(runs, key=len)
    return (a + int(run[len(run) // 2]) + n // 2) / RATE


def _join(samples, end: float, start: float) -> float:
    """Where to cut between a line timed to end at `end` and the next, timed to start at `start`: the
    pause beside them, looking further out only when there's none that near."""
    import numpy as np

    level = lambda t: float(np.sqrt(np.mean(np.square(samples[max(0, int((t - 0.015) * RATE)):int((t + 0.015) * RATE)], dtype=np.float64)) or 0))
    near = _quietest(samples, min(end, start) - 0.12, max(end, start) + 0.12)
    if level(near) < 0.01:
        return near
    far = _quietest(samples, min(end, start) - 0.3, max(end, start) + 0.2)
    return far if level(far) < level(near) / 2 else near


def _soft_ends(clip, fade: float = 0.008):
    """The clip eased in and out over a few milliseconds, so a cut never clicks."""
    import numpy as np

    n = min(int(fade * RATE), len(clip) // 2)
    if n < 1:
        return clip
    clip, ramp = np.array(clip, dtype=np.float32), np.linspace(0, 1, n, dtype=np.float32)
    clip[:n] *= ramp
    clip[-n:] *= ramp[::-1]
    return clip


def _voice_passage(texts: list[str], gender: str, previous: str = "") -> list[dict]:
    """Several lines read by ElevenLabs as one passage, then cut back into one clip per line (each
    _voice's shape). A cut falls at the quietest moment around the join (the timings alone can sit inside a
    word when the voice barely pauses), so every clip keeps its own last sound, and each line's word starts are taken from the passage's character timings. The
    voice reads the passage with its natural pace and intonation; the lines still land on their
    beats, since each clip is placed on the film's clock like a single line."""
    path, info = tts.synthesize_passage(texts, gender, "", previous)
    samples = directing.master(_decode(path), RATE)
    total = len(samples) / RATE
    starts, ends, text = info["starts"], info["ends"], info["text"]
    if len(starts) != len(text) or len(ends) != len(text):
        raise tts.TTSError("the passage's timing doesn't match its text")
    first = [starts[a] for a, _ in info["spans"]]
    last = [ends[b - 1] for _, b in info["spans"]]
    cuts = [0.0, *(_join(samples, z, f) for z, f in zip(last, first[1:])), total]
    out = []
    for i, (a, b) in enumerate(info["spans"]):
        cut0, cut1 = cuts[i], cuts[i + 1]
        clip = _soft_ends(samples[int(cut0 * RATE):int(cut1 * RATE)])
        line = text[a:b]
        offsets = [0] + [k + 1 for k, ch in enumerate(line) if ch == " " and k + 1 < len(line)]
        out.append({"samples": clip, "duration": round(len(clip) / RATE, 3),
                    "starts": [round(max(0.0, starts[a + k] - cut0), 3) for k in offsets]})
    return out


def _passages(texts: list[str], limit: int = 0) -> list[list[int]]:
    """Indexes of `texts`, grouped into runs short enough for one request."""
    limit = limit or tts.PASSAGE_CHARS
    groups, cur, size = [], [], 0
    for i, t in enumerate(texts):
        if cur and size + len(t) + 1 > limit:
            groups.append(cur); cur, size = [], 0
        cur.append(i); size += len(t) + 1
    return groups + ([cur] if cur else [])


def _voice_scene(texts: list[str], provider: str, gender: str, voicestudio_voice: str, previous: str = "",
                 hows: list[str] | None = None) -> list[dict]:
    """A scene's lines: ElevenLabs reads them as passages (see _voice_passage); the other voices, and
    a passage ElevenLabs can't time, line by line."""
    if provider == "elevenlabs":
        try:
            out = []
            for group in _passages(texts):
                prev = texts[group[0] - 1] if group[0] else previous
                out += _voice_passage([texts[i] for i in group], gender, prev)
            return out
        except tts.TTSError:
            pass
    return [_voice(t, provider, gender, voicestudio_voice, h) for t, h in zip(texts, hows or [""] * len(texts))]


def _encoder(cmd: list[str]) -> subprocess.Popen:
    """ffmpeg, reading JPEG frames on stdin."""
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)


def spoken(beat) -> str:
    """What the voice reads for a beat: its pronunciation line when it keeps the caption's word
    count (the player's rule), else the caption."""
    if beat.say and len(beat.say.split()) == len(beat.narration.split()):
        return beat.say
    return beat.narration


def _mix_sfx(track, events: list[dict], checks: dict, seed: str) -> None:
    """Add the video's sound effects to the soundtrack in place (a take of each, chosen with a fixed
    seed so a re-export sounds the same)."""
    import wave

    import numpy as np

    from . import sfx

    folder = sfx.ensure()
    cache: dict[str, list] = {}

    def take(name: str, k: int):
        key = f"{name}-{k}"
        if key not in cache:
            with wave.open(str(folder / f"{key}.wav")) as w:
                cache[key] = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        return cache[key]

    rng = random.Random(seed)
    voice = track.copy()  # the narration alone: each sound ducks under it where it's speaking
    for at, name, glide in sfx.cues(events, checks):
        i = int(at * RATE)
        if not 0 <= i < len(track):
            continue
        around = voice[max(0, i - RATE // 20) : i + RATE // 6]
        level = float(np.sqrt(np.mean(around ** 2))) if len(around) else 0.0
        s = sfx.bend(take(name, rng.randrange(sfx.takes(name))), glide) * sfx.GAIN.get(name, 0.15) * directing.LIFT * sfx.ducked(level)
        track[i : i + len(s)] += s[: len(track) - i]


# ---------------------------------------------------------------- captions and chapters


def _clock(t: float, srt: bool = False) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    if srt:
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _cues(text: str, start: float, end: float, starts: list[float]) -> list[tuple[float, float, str]]:
    """A line split into captions of at most ~42 characters, timed on its word starts."""
    words = text.split()
    if not words:
        return []
    if len(starts) != len(words):
        starts = [start + (end - start) * i / len(words) for i in range(len(words))]
    else:
        starts = [start + s for s in starts]
    out, cur, first = [], [], 0
    for i, w in enumerate(words):
        if cur and len(" ".join(cur + [w])) > 42:
            out.append((starts[first], starts[i], " ".join(cur)))
            cur, first = [], i
        cur.append(w)
    out.append((starts[first], end, " ".join(cur)))
    return [(a, b, c.replace(f"{GAP} ", "").replace(GAP, "")) for a, b, c in out]


def srt(cues: list[tuple[float, float, str]]) -> str:
    return "".join(f"{n}\n{_clock(a, True)} --> {_clock(max(b, a + 0.3), True)}\n{text}\n\n"
                   for n, (a, b, text) in enumerate(cues, 1))


# Every description says what made the video, and where to find it.
REPO = "https://github.com/cwnaze/engram"
CREDIT = f"This video was generated with Engram: {REPO}"


def credited(desc: str) -> str:
    """A description with the Engram credit, once, ahead of a short's hashtag."""
    if REPO in desc:
        return desc
    if "#shorts" in desc:
        return desc.replace("#shorts", f"{CREDIT}\n\n#shorts", 1)
    return f"{desc.rstrip()}\n\n{CREDIT}\n"


def chapters(lesson: Lesson, scene_starts: list[float]) -> str:
    """YouTube chapter lines (the first at 0:00; YouTube needs at least three, 10 s apart)."""
    lines, last = [], -10.0
    for si, t in enumerate(scene_starts):
        t = 0.0 if si == 0 else t
        if t - last < 10:
            continue
        heading = lesson.video.scenes[si].heading.strip() or f"Part {si + 1}"
        lines.append(f"{_clock(t)} {heading}")
        last = t
    return "\n".join(lines) if len(lines) >= 3 else ""


# ---------------------------------------------------------------- the export


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "lesson"


def _tempo(samples, factor: float, exe: str):
    """Play samples `factor` times faster without changing their pitch (ffmpeg's atempo)."""
    import numpy as np

    if abs(factor - 1) < 0.002 or not len(samples):
        return samples
    chain = []
    while factor > 2.0:  # atempo takes 0.5..2 per stage
        chain.append(2.0); factor /= 2.0
    while factor < 0.5:
        chain.append(0.5); factor /= 0.5
    chain.append(factor)
    run = subprocess.run([exe, "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-",
                          "-af", ",".join(f"atempo={f:.5f}" for f in chain), "-f", "f32le", "-"],
                         input=np.asarray(samples, dtype="<f4").tobytes(), capture_output=True)
    if run.returncode != 0:
        raise ExportError(f"ffmpeg couldn't change the tempo: {run.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(run.stdout, dtype="<f4").copy()


def _soundtrack(lines: list[dict], duration: float, events: list, checks: dict, sound_effects: bool,
                seed: str, exe: str, wav: Path, speed: float = SPEED, music: bool = False, short: bool = False) -> None:
    """Mix the narration (each line's samples at its start on the film clock), the sound effects and
    the music bed (music.py), speed it all up by `speed`, and write it to `wav`."""
    import numpy as np
    import soundfile as sf

    track = np.zeros(int((duration + 1) * RATE), dtype=np.float32)
    for line in lines:
        s, i = line["samples"], int(line["start"] * RATE)
        track[i : i + len(s)] += s[: max(0, len(track) - i)]
    if sound_effects:  # the player's sounds, on the same events
        _mix_sfx(track, events or [], checks or {}, seed)
    if music:  # a quiet bed under it all
        from . import music as bed_music

        b = bed_music.bed(seed, len(track), RATE, lines, _decode, short=short)
        if b is not None:
            track += b * directing.LIFT
    peak = float(np.abs(track).max() or 1)
    if peak > 0.98:
        track *= 0.98 / peak
    sf.write(str(wav), _tempo(track, speed, exe), RATE, subtype="PCM_16")


def _plan_path(mp4: Path) -> Path:
    """Where an export keeps the timing plan its voice can be swapped by (see revoice)."""
    return mp4.with_suffix(".voice.json")


def music_on(short: bool, music: bool | None = None, music_shorts: bool | None = None) -> bool:
    """Whether a render gets the music bed: as asked for its kind, else on: a quiet bed (music.py)."""
    asked = music_shorts if short else music
    return True if asked is None else bool(asked)


def export(lesson_id: str, provider: str | None = None, gender: str = "female", log=print,
           progress=lambda pct: None, *, output_root: Path | None = None, theme: str = "atlas",
           sound_effects: bool = True, voicestudio_voice: str = "", music: bool | None = None, music_shorts: bool | None = None) -> dict:
    """Render the lesson to EXPORTS/<id>/<title>.mp4 (+ .srt captions, + a description with chapters)."""
    import numpy as np
    from playwright.sync_api import sync_playwright

    from .video import _server_url

    lesson = store.get(lesson_id)
    if lesson is None or not lesson.video:
        raise ExportError("That lesson has no video to export.")
    exe = ffmpeg()
    provider = pick_provider(provider)
    speed = speed_for(provider)
    short = bool(lesson.short_of)
    music = music_on(short, music, music_shorts)
    video = lesson.video
    checks = reveals(lesson, log)

    # 1. narration: every beat, and each check's question and reveal
    log(f"Recording the narration ({provider})")
    beats = [(si, bi, b) for si, sc in enumerate(video.scenes) for bi, b in enumerate(sc.beats)]
    beats_by = {f"{si}.{bi}": b for si, bi, b in beats}
    voiced = {}
    # scene by scene: ElevenLabs reads each scene as one passage (its natural pacing), the rest line by line
    done, previous = 0, ""
    for si, sc in enumerate(video.scenes):
        texts = [spoken(b) for b in sc.beats]
        for bi, got in enumerate(_voice_scene(texts, provider, gender, voicestudio_voice, previous, [b.delivery or "" for b in sc.beats])):
            voiced[f"{si}.{bi}"] = got
        previous = texts[-1] if texts else previous
        done += len(texts)
        progress(round(25 * done / len(beats)))
        log(f"Recording the narration ({provider}) · scene {si + 1} of {len(video.scenes)}")
    for si, ck in checks.items():
        voiced[f"ask.{si}"] = _voice(ck["ask"], provider, gender, voicestudio_voice, "curious")
        voiced[f"reveal.{si}"] = _voice(ck["reveal"], provider, gender, voicestudio_voice, "reveal")

    # 2. the film page lays the whole thing out on those timings
    timings = {k: {"starts": v["starts"], "duration": v["duration"]} for k, v in voiced.items() if not k.startswith(("ask", "reveal"))}
    film_checks = {str(si): {**ck, "hold": CHECK_HOLD, "ask_dur": voiced[f"ask.{si}"]["duration"],
                             "reveal_dur": voiced[f"reveal.{si}"]["duration"] + REVEAL_TAIL} for si, ck in checks.items()}
    token = uuid.uuid4().hex[:12]
    DRAFTS.mkdir(parents=True, exist_ok=True)
    draft = DRAFTS / f"{token}.json"
    draft.write_text(json.dumps({"id": f"draft-{token}", "title": lesson.title, "summary": "",
                                 "video": video.model_dump(exclude_none=True),
                                 "theme": theme if theme.split("-")[0] in THEMES and theme.split("-")[1:] in ([], ["light"], ["dark"]) else "atlas",
                                 "export": {"timings": timings, "checks": film_checks}}), encoding="utf-8")
    out_dir = (output_root or EXPORTS) / lesson.id
    out_dir.mkdir(parents=True, exist_ok=True)
    name = _slug(lesson.title)
    mp4, wav, part = out_dir / f"{name}.mp4", out_dir / f"{name}.wav", out_dir / f"{name}.part"
    base, server = _server_url(token)
    try:
        with sync_playwright() as pw:
            browser = launch(pw, args=GPU)
            fw, fh = video.frame
            page = browser.new_page(viewport={"width": fw, "height": fh})
            page.goto(f"{base}/film.html#draft-{token}")
            page.wait_for_function("window.__film?.ready || window.__filmError", timeout=120000)
            err = page.evaluate("window.__filmError")
            if err:
                raise ExportError(f"the film page failed: {err[:300]}")
            info = page.evaluate("({duration: __film.duration, beats: __film.beats, checks: __film.checks, events: __film.events, warnings: __film.warnings || []})")
            duration = info["duration"]
            # what the storyboard asked for that the engine couldn't show: listed in the job log and
            # kept next to the video, so a picture that doesn't match its narration is never silent
            warnings = info.get("warnings") or []
            if warnings:
                log(f"{len(warnings)} storyboard step{'s' if len(warnings) != 1 else ''} couldn't be shown: "
                    + "; ".join(f"scene {w['scene']} {w['do']} {w['id']}: {w['why']}" for w in warnings[:3])
                    + (" …" if len(warnings) > 3 else ""))

            # 3. the soundtrack: each clip at its moment on the film's clock. The plan of where every
            # line goes is kept next to the MP4, so the voice can be swapped later without
            # rendering the picture again (revoice).
            lines = []
            for b in info["beats"]:
                key = f"{b['scene']}.{b['beat']}"
                lines.append({"key": key, "text": spoken(beats_by[key]), "caption": b["narration"], "start": b["start"], "delivery": beats_by[key].delivery or ""})
            for si, c in (info["checks"] or {}).items():
                lines.append({"key": f"ask.{si}", "text": checks[int(si)]["ask"], "caption": checks[int(si)].get("ask_caption", checks[int(si)]["ask"]), "start": c.get("ask_at", c["start"] + 0.4)})
                lines.append({"key": f"reveal.{si}", "text": checks[int(si)]["reveal"], "caption": checks[int(si)].get("reveal_caption", checks[int(si)]["reveal"]), "start": c["reveal_at"]})
            for line in lines:
                line.update(samples=voiced[line["key"]]["samples"], duration=voiced[line["key"]]["duration"], starts=voiced[line["key"]]["starts"])
            cues = [cue for line in lines for cue in _cues(line["caption"], line["start"], line["start"] + line["duration"],
                                                            line["starts"] if "." in line["key"] and not line["key"].startswith(("ask", "reveal")) else [])]
            _soundtrack(lines, duration, info.get("events") or [], info["checks"] or {}, sound_effects, lesson.id, exe, wav, speed, music=music, short=short)
            plan = json.dumps({
                "duration": duration, "speed": speed, "sound_effects": sound_effects, "music": music, "short": short, "mix": _mix(music, short), "events": info.get("events") or [],
                "checks": info["checks"] or {}, "voice": {"provider": provider, "gender": gender, "id": voicestudio_voice}, "framing": SHORT_FRAMING if short else 0, "cuts": VOICE_CUTS,
                "lines": [{k: line[k] for k in ("key", "text", "caption", "start", "duration", "delivery") if k in line} for line in lines]})

            # the sound is on disk now: a long video's clips are hundreds of megabytes to hold while it renders
            voiced.clear()
            for line in lines:
                line.pop("samples", None)

            # 4. frames straight into the encoder, the film's clock sampled `speed` times faster
            frames = int(duration / speed * FPS) + 1
            log(f"Rendering {frames} frames")
            # into a file of its own: the last good MP4 stays until this one is whole (a cancel, a crash)
            enc = _encoder([exe, "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                            "-i", str(wav), "-c:v", "libx264", "-threads", "4", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", "-f", "mp4", str(part)])
            try:
                for f in range(frames):
                    page.evaluate(f"__film.seek({f / FPS * speed})")
                    enc.stdin.write(page.screenshot(type="jpeg", quality=92))
                    if f % FPS == 0:
                        progress(27 + round(72 * f / frames))
                    if f % (FPS * 30) == 0 and f:
                        log(f"Rendering · {f / FPS / 60:.1f} of {duration / 60:.1f} min")
                enc.stdin.close()
                if enc.wait() != 0:
                    raise ExportError(f"ffmpeg failed: {enc.stderr.read().decode(errors='replace')[-400:]}")
            finally:
                if enc.poll() is None:
                    enc.kill()
                    enc.wait()
            browser.close()
        part.replace(mp4)
        _plan_path(mp4).write_text(plan, encoding="utf-8")
    finally:
        draft.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
        if server is not None:
            server.should_exit = True

    # 5. captions and a description with chapters, for the upload (on the sped-up clock)
    cues = sorted((a / speed, b / speed, text) for a, b, text in cues)
    (out_dir / f"{name}.srt").write_text(srt(cues), encoding="utf-8")
    scene_starts = [min((b["start"] for b in info["beats"] if b["scene"] == si), default=0) / speed for si in range(len(video.scenes))]
    if lesson.short_of:
        # a short points at the video it promotes; in YouTube Studio set that video as the short's
        # Related Video too (the link that shows on the short itself, which is what carries viewers)
        parent = store.get(lesson.short_of)
        desc = f"{lesson.title}\n\n{lesson.summary}\n" + (f"\nThe full lesson: {parent.title}\n" if parent else "") + "\n#shorts\n"
    else:
        chap = chapters(lesson, scene_starts)
        desc = f"{lesson.title}\n\n{lesson.summary}\n" + (f"\nChapters\n{chap}\n" if chap else "")
    if music:  # the track's credit line, when credits.json gives one (ende.app's license makes it optional)
        from . import music as bed_music

        played = bed_music.pick(lesson.id)
        desc = _music_credit(desc, bed_music.credit(played) if played else "")
    (out_dir / f"{name}.txt").write_text(credited(desc), encoding="utf-8")
    skipped = out_dir / f"{name}.skipped.log"
    if warnings:
        skipped.write_text("Storyboard steps the video couldn't show:\n" + "\n".join(
            f"scene {w['scene']}: {w['do']} {w['id']}" + (f" (at \"{w['at']}\")" if w.get("at") else "") + f": {w['why']}"
            for w in warnings) + "\n", encoding="utf-8")
    else:
        skipped.unlink(missing_ok=True)
    log(f"Exported {mp4.name} ({duration / speed / 60:.1f} min)"
        + (f", {len(warnings)} storyboard steps not shown (see {skipped.name})" if warnings else ""))
    return {"mp4": str(mp4), "srt": str(out_dir / f"{name}.srt"), "description": str(out_dir / f"{name}.txt"),
            "duration": round(duration / speed, 1), "voice": provider}


# ---------------------------------------------------------------- everything YouTube needs

def bundle_path(lesson: Lesson) -> Path:
    return EXPORTS / lesson.id / f"{_slug(lesson.title)}.youtube.zip"


def _mix(music: bool = True, short: bool = True) -> str:
    """Which sound effects and music an export's soundtrack was mixed from: a render made with
    older ones isn't reused. (Music that isn't in it doesn't count.)"""
    from . import music as bed_music
    from . import sfx

    return f"sfx{sfx.VERSION}" + (f"-music{bed_music.VERSION if short else bed_music.VIDEO_VERSION}" if music else "")


# How a short's picture sits in its frame (web/direction.js _anchor). Raised when that changes, so the
# shorts already rendered count as changed. 1: centered (they used to sit up and to the left).
# 2: every word captioned, big, with the picture kept above it (only each line's last words used to show).
# 3: captions 40px lower, as low as YouTube's title allows.
SHORT_FRAMING = 3
# How an ElevenLabs passage is cut into lines (_voice_passage). 1: in the pauses (cuts used to clip words).
VOICE_CUTS = 1


def _fresh_render(lesson: Lesson, music: bool = False) -> dict | None:
    """The lesson's last export, if its MP4 is newer than the lesson (nothing changed since) and its
    soundtrack was mixed from today's sounds, with the music as asked (and a short is framed as today's are)."""
    d = EXPORTS / lesson.id
    name = _slug(lesson.title)
    mp4, srt_, txt = d / f"{name}.mp4", d / f"{name}.srt", d / f"{name}.txt"
    try:
        changed = store._path(lesson.id).stat().st_mtime
    except OSError:
        return None
    try:
        plan = json.loads(_plan_path(mp4).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    short = bool(lesson.short_of)
    made = str(plan.get("mix")) if music else str(plan.get("mix")).split("-music")[0]
    if made != _mix(music, short) or bool(plan.get("music")) != music:
        return None
    if lesson.short_of and plan.get("framing", 0) != SHORT_FRAMING:
        return None
    if (plan.get("voice") or {}).get("provider") == "elevenlabs" and plan.get("cuts", 0) != VOICE_CUTS:
        return None
    if all(p.is_file() for p in (mp4, srt_, txt)) and mp4.stat().st_mtime >= changed:
        desc = txt.read_text(encoding="utf-8")
        if credited(desc) != desc:  # rendered before descriptions carried the credit
            txt.write_text(credited(desc), encoding="utf-8")
        return {"mp4": str(mp4), "srt": str(srt_), "description": str(txt)}
    return None


def export_youtube(lesson_id: str, voice: str | None, gender: str, job: dict, theme: str = "atlas",
                   sound_effects: bool = True, voicestudio_voice: str = "", music: bool | None = None, music_shorts: bool | None = None) -> Path:
    """Everything YouTube needs for a video and its shorts, in one ZIP: each one's MP4, thumbnail,
    captions and description, and an upload checklist. Renders that are already up to date are reused."""
    main = store.get(lesson_id)
    if main is None or not main.video:
        raise ExportError("That lesson has no video to export.")
    shorts = [s for s in (store.get(i) for i in main.shorts) if s and s.video]
    items = [main, *shorts]
    thumbs = covers.make(items, lambda l: EXPORTS / l.id, log=lambda m: job.update(stage=m))
    archive = bundle_path(main)
    archive.parent.mkdir(parents=True, exist_ok=True)
    count = len(items)
    with TemporaryDirectory(dir=archive.parent) as directory:
        work = Path(directory)
        temporary = work / archive.name
        top = _slug(main.title)
        lines = [f"# Uploading \"{main.title}\"", "",
                 "## The video", "",
                 f"- Title: {main.title}",
                 "- Video: video/ (the MP4)",
                 "- Description: paste description.txt (its chapter timestamps become YouTube chapters)",
                 "- Thumbnail: thumbnail.jpg (Details > Thumbnail > Upload file)",
                 "- Captions: captions.srt (Subtitles > Add language > Upload file > With timing)"]
        with ZipFile(temporary, "w") as zf:
            for index, item in enumerate(items):
                label = "The video" if index == 0 else f"Short {index} of {count - 1}"
                folder = f"{top}/video" if index == 0 else f"{top}/shorts/{index:02d}-{_slug(item.title)}"
                job["pct"] = round(100 * index / count)
                job["stage"] = label
                result = _fresh_render(item, music_on(bool(item.short_of), music, music_shorts))
                if result is None:
                    result = export(item.id, voice, gender, theme=theme, sound_effects=sound_effects,
                                    voicestudio_voice=voicestudio_voice, music=music, music_shorts=music_shorts,
                                    log=lambda msg, label=label: job.update(stage=f"{label} · {msg}"),
                                    progress=lambda pct, index=index: job.update(pct=round((index * 100 + pct) / count)))
                else:
                    job["stage"] = f"{label} · already rendered"
                zf.write(result["mp4"], f"{folder}/{Path(result['mp4']).name}")
                for thumb in thumbs[item.id]:
                    zf.write(thumb, f"{folder}/{thumb.name}")
                zf.write(result["srt"], f"{folder}/captions.srt")
                zf.write(result["description"], f"{folder}/description.txt")
                if not index:
                    asked = covers.details(item)["problems"]
                    if asked:
                        zf.writestr(f"{folder}/problems.txt", asked + "\n")
                    lines += [*covers.checklist(item, asked), ""]
                else:
                    lines += [f"## Short {index}: {item.title}", "",
                              f"- Folder: shorts/{index:02d}-{_slug(item.title)}/",
                              f"- Title: {item.title}",
                              "- Description: paste description.txt",
                              f"- Related video: set \"{main.title}\" (this link, shown on the short, is what sends viewers to the full lesson)",
                              "- Captions: already burned into the video; captions.srt is there too if you want them selectable",
                              "- Thumbnail: thumbnail.jpg (Details > Thumbnail in YouTube Studio)",
                              "- AI use: Yes", "- Category: Education", ""]
            if len(items) > 1:
                lines += ["Upload the video first, so each short can link to it as its Related Video.", ""]
            zf.writestr(f"{top}/UPLOAD.md", "\n".join(lines))
        temporary.replace(archive)
    job["pct"] = 100
    return archive


def renders(lesson_id: str, music_shorts: bool | None = None) -> dict:
    """Which of a video's shorts have an up-to-date MP4 ("ready"), an old one ("changed") or none
    ("none"), and whether its ZIP holds today's renders of everything."""
    main = store.get(lesson_id)
    if main is None:
        raise ExportError("That lesson isn't here.")
    shorts, newest = {}, 0.0
    for item in [main, *(s for s in (store.get(i) for i in main.shorts) if s and s.video)]:
        mp4 = EXPORTS / item.id / f"{_slug(item.title)}.mp4"
        there = mp4.is_file()
        newest = max(newest, mp4.stat().st_mtime if there else float("inf"), store._path(item.id).stat().st_mtime)
        if item is not main:
            shorts[item.id] = "none" if not there else "ready" if _fresh_render(item, music_on(True, None, music_shorts)) else "changed"
    archive = bundle_path(main)
    return {"shorts": shorts, "zip": archive.is_file() and archive.stat().st_mtime >= newest and all(s == "ready" for s in shorts.values())}


def export_shorts(lesson_id: str, voice: str | None, gender: str, job: dict, theme: str = "atlas", sound_effects: bool = True,
                  voicestudio_voice: str = "", music: bool | None = None, music_shorts: bool | None = None, again: bool = False) -> list[str]:
    """Render a video's shorts that have no up-to-date MP4 (every one of them with `again`), and nothing
    else. Returns their ids."""
    main = store.get(lesson_id)
    states = renders(lesson_id, music_shorts)["shorts"]
    todo = [store.get(i) for i in main.shorts if i in states and (again or states[i] != "ready")]
    for index, item in enumerate(todo):
        label = f"Short {index + 1} of {len(todo)}"
        job.update(pct=round(100 * index / len(todo)), stage=label)
        export(item.id, voice, gender, theme=theme, sound_effects=sound_effects, voicestudio_voice=voicestudio_voice, music=music,
               music_shorts=music_shorts, log=lambda msg, label=label: job.update(stage=f"{label} · {msg}"),
               progress=lambda pct, index=index: job.update(pct=round((index * 100 + pct) / len(todo))))
    return [s.id for s in todo]


def publish_youtube(lesson_id: str, voice: str | None, gender: str, job: dict, theme: str = "atlas",
                    sound_effects: bool = True, voicestudio_voice: str = "", music: bool | None = None, music_shorts: bool | None = None) -> list[dict]:
    """Render a YouTube video and its shorts that aren't posted yet (or one short, from its own page),
    make each one's thumbnail, put them on the upload queue in the schedule's next free slots, and
    upload them (engram/youtube.py). Renders that are up to date are reused."""
    from . import youtube

    lesson = store.get(lesson_id)
    if lesson is None or not lesson.video:
        raise ExportError("That lesson has no video to publish.")
    main = store.get(lesson.short_of) if lesson.short_of else lesson
    if lesson.short_of:
        items = [lesson]
    else:
        items = [lesson, *(s for s in (store.get(i) for i in lesson.shorts) if s and s.video)]
    items = [i for i in items if not youtube.posted(i.id)]
    if not items:
        raise ExportError("Everything here is already on the YouTube queue.")
    thumbs = covers.make(items, lambda l: EXPORTS / l.id, log=lambda m: job.update(stage=m))
    count = len(items)
    posts = []
    for index, item in enumerate(items):
        label = "The video" if not item.short_of else f"Short: {item.title}"
        job["pct"] = round(80 * index / count)
        job["stage"] = label
        result = _fresh_render(item, music_on(bool(item.short_of), music, music_shorts))
        if result is None:
            result = export(item.id, voice, gender, theme=theme, sound_effects=sound_effects,
                            voicestudio_voice=voicestudio_voice, music=music, music_shorts=music_shorts,
                            log=lambda msg, label=label: job.update(stage=f"{label} · {msg}"),
                            progress=lambda pct, index=index: job.update(pct=round(80 * (index * 100 + pct) / (count * 100))))
        posts.append({"lesson_id": item.id, "kind": "short" if item.short_of else "video",
                      "parent": item.short_of or "", "title": item.title, "parent_title": main.title if main and item.short_of else "",
                      "description": Path(result["description"]).read_text(encoding="utf-8"),
                      "mp4": result["mp4"], "srt": result["srt"], "thumbnail": str(thumbs[item.id][0])})
    added = youtube.enqueue(posts)
    job["pct"] = 80
    job["stage"] = "Uploading"
    youtube.process(log=lambda m: job.update(stage=m), progress=lambda pct: job.update(pct=80 + round(pct / 5)))
    job["pct"] = 100
    ids = {e["id"] for e in added}
    return [e for e in youtube.queue() if e["id"] in ids]


def _music_credit(desc: str, credit: str) -> str:
    """The description with the track's credit line, in place of any earlier one, ahead of a short's hashtag."""
    desc = re.sub(r"\n+Music: [^\n]*", "", desc)
    if not credit:
        return desc
    body, tag, _ = desc.rstrip("\n").partition("\n\n#shorts")
    return f"{body}\n\nMusic: {credit}{tag}\n"


def revoice(lesson_id: str, name: str, provider: str | None = None, gender: str = "female", voice: str = "",
            log=print, progress=lambda pct: None, music: bool | None = None) -> dict:
    """Swap the voice of an exported MP4 (or, given the voice it already has, only its `music`)
    without rendering its picture again: record every line in the
    new voice, fit each one into the slot the old one had (its pace nudged, pitch kept), remix the
    sound effects on the same events and copy the video stream as it is."""
    out_dir = EXPORTS / lesson_id
    mp4 = out_dir / name
    plan_file = _plan_path(mp4)
    if not mp4.exists() or not plan_file.exists():
        raise ExportError("That video was exported before voices could be swapped: export it once more, "
                          "and its voice can be changed without re-rendering after that.")
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    exe = ffmpeg()
    provider = pick_provider(provider)
    music, short = bool(plan.get("music")) if music is None else music, bool(plan.get("short"))
    speed = float(plan.get("speed", 1.0))  # the picture's own speed
    # the new voice, scene by scene (ElevenLabs reads each scene as a passage); the checks' lines alone
    takes, scene, previous = {}, [], ""
    beat_lines = [ln for ln in plan["lines"] if not ln["key"].startswith(("ask", "reveal"))]
    for n, ln in enumerate(beat_lines):
        scene.append(ln)
        nxt = beat_lines[n + 1]["key"].split(".")[0] if n + 1 < len(beat_lines) else None
        if nxt != ln["key"].split(".")[0]:
            texts = [x["text"] for x in scene]
            for x, got in zip(scene, _voice_scene(texts, provider, gender, voice, previous, [x.get("delivery", "") for x in scene])):
                takes[x["key"]] = got
            previous, scene = texts[-1], []
            progress(round(60 * (n + 1) / max(1, len(beat_lines))))
            log(f"Recording the new voice ({provider}) · {n + 1} of {len(beat_lines)} lines")
    order = sorted(plan["lines"], key=lambda x: x["start"])
    lines, cues = [], []
    for n, line in enumerate(plan["lines"]):
        got = takes.get(line["key"]) or _voice(line["text"], provider, gender, voice, "curious" if line["key"].startswith("ask") else "reveal")
        # The new take keeps its own pace when it fits before the next line starts (slowing a short take
        # down to fill the old slot, or speeding it up to the old length, made the read sound
        # mechanical); only one that would run into the next line is sped up, at most 1.35 times.
        later = [x["start"] for x in order if x["start"] > line["start"]]
        room_s = (min(later) - line["start"] - 0.15) if later else (plan["duration"] - line["start"])
        room_s = max(room_s, line["duration"])
        fit = min(1.35, got["duration"] / room_s) if got["duration"] > room_s else 1.0
        samples = _tempo(got["samples"], fit, exe) if fit != 1.0 else got["samples"]
        room = int(room_s * RATE) + int(0.25 * RATE)  # up to a quarter second over
        samples = samples[:room]
        starts = [s / fit for s in got["starts"]] if got["starts"] else []
        lines.append({**line, "samples": samples, "duration": len(samples) / RATE})
        cues += _cues(line["caption"], line["start"], line["start"] + len(samples) / RATE,
                      starts if not line["key"].startswith(("ask", "reveal")) else [])
        progress(60 + round(20 * (n + 1) / len(plan["lines"])))
    log("Mixing the new soundtrack")
    wav, tmp = out_dir / f"{mp4.stem}.revoice.wav", out_dir / f"{mp4.stem}.revoice.mp4"
    try:
        _soundtrack(lines, plan["duration"], plan["events"], plan["checks"], plan["sound_effects"], lesson_id, exe, wav, speed,
                    music=music, short=short)
        run = subprocess.run([exe, "-y", "-v", "error", "-i", str(mp4), "-i", str(wav), "-map", "0:v", "-map", "1:a",
                              "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp)],
                             capture_output=True)
        if run.returncode != 0:
            raise ExportError(f"ffmpeg failed: {run.stderr.decode(errors='replace')[-400:]}")
        tmp.replace(mp4)
    finally:
        wav.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    cues = sorted((a / speed, b / speed, text) for a, b, text in cues)
    mp4.with_suffix(".srt").write_text(srt(cues), encoding="utf-8")
    from . import music as bed_music

    txt = mp4.with_suffix(".txt")
    if txt.exists():
        played = bed_music.pick(lesson_id) if music else None
        txt.write_text(_music_credit(txt.read_text(encoding="utf-8"), bed_music.credit(played) if played else ""), encoding="utf-8")
    plan.update(voice={"provider": provider, "gender": gender, "id": voice}, music=music, mix=_mix(music, short), cuts=VOICE_CUTS)
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    progress(100)
    log(f"New voice on {mp4.name}")
    return {"mp4": str(mp4), "voice": provider}


def unit_archive(plan_id: str) -> Path:
    return EXPORTS / "units" / f"{plan_id}.youtube.zip"


def export_unit_videos(plan, voice: str, gender: str, job: dict, theme: str = "atlas", sound_effects: bool = True,
                       voicestudio_voice: str = "", music: bool | None = None, music_shorts: bool | None = None) -> None:
    archive = unit_archive(plan.id)
    archive.parent.mkdir(parents=True, exist_ok=True)
    count = len(plan.lessons)
    with TemporaryDirectory(dir=archive.parent) as directory:
        work = Path(directory)
        temporary = work / archive.name
        with ZipFile(temporary, "w") as bundle:
            for index, entry in enumerate(plan.lessons):
                prefix = f"Lecture {index + 1} of {count}"
                job["stage"] = prefix
                job["pct"] = round(100 * index / count)
                result = export(entry.lesson_id, voice, gender, output_root=work, theme=theme, sound_effects=sound_effects,
                                voicestudio_voice=voicestudio_voice, music=music, music_shorts=music_shorts,
                                log=lambda msg: job.update(stage=f"{prefix} · {msg}"),
                                progress=lambda pct: job.update(pct=round((index * 100 + pct) / count)))
                for key in ("mp4", "srt", "description"):
                    path = Path(result[key])
                    bundle.write(path, f"{index + 1:02d}-{path.name}")
                    path.unlink()
        temporary.replace(archive)
