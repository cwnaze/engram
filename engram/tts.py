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
KOKORO_SPELLING = [(re.compile(r"\bAy\b"), "Eigh"), (re.compile(r"\bay\b"), "eigh"),
                   # differentials espeak reads as words: "dr" was "doctor", "dy" "die", "du" "do"
                   (re.compile(r"\bdr\b"), "dee-ar"), (re.compile(r"\bdy\b"), "dee-why"), (re.compile(r"\bdu\b"), "dee-you"),
                   # stressed on the first syllable ("PARE-uh-metrize", "PARE-uh-boloid"); said puh-RAM, puh-RAB
                   (re.compile(r"\b([Pp])arametriz(e|es|ed|ing)\b"), r"\1uh-ramma-triz\2"),
                   (re.compile(r"\b([Pp])araboloid"), r"\1uh-rabba-loid"),
                   (re.compile(r"\bClairaut\b"), "Clair-oh")]

# Letter names as espeak says them, for a matrix glued to a vector in a caption the pronunciation
# pass left alone: "Ax" alone is "axe", "Av" is one syllable.
LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", "eigh bee see dee ee ef gee aitch eye jay kay el em en oh pee cue ar ess tee you vee double-you ex why zee".split()))
GLUED = re.compile(r"\b([A-Z])([bcpquvwxyz])\b")
GLUED_WORDS = {"By", "My", "Ex", "Ox", "Oy", "Aw", "Ow", "Up", "Uh"}  # real words, not a product
# A hyphen between letter names ("Eigh-ex", "ex-one", "Bee-vee") is no word break to espeak: the
# names fuse into one syllable ("Ay-ex" came out "axe"). They're spoken as separate words.
LETTER_JOIN = re.compile(r"(?i)\b(eigh|bee|see|dee|ef|gee|aitch|eye|jay|kay|el|em|en|pee|cue|ar|ess|tee|you|vee|ex|why|zee)-(?=\w)")


def _unglue(m: re.Match) -> str:
    if m.group(0) in GLUED_WORDS:
        return m.group(0)
    return f"{LETTER_NAMES[m.group(1).lower()].capitalize()}-{LETTER_NAMES[m.group(2)]}"


# Words espeak says with the noun or adjective sound when a lesson means the verb: "eigenvectors
# live on two lines" came out "laiv". Respelled (one word for one word) only where they're verbs.
VERB_SPELLING = {"project": "pruh-ject", "use": "yooz", "record": "ree-cord", "separate": "sepper-ate",
                 "estimate": "estim-ate", "present": "pree-zent", "close": "cloze"}
# before one of these, the word is a noun or adjective ("a live demo", "a separate case", "the project")
DETERMINERS = {"a", "an", "the", "this", "that", "these", "those", "its", "their", "our", "your", "my", "his", "her",
               "each", "every", "no", "some", "any", "one", "first", "rough", "good", "best", "is", "are", "was", "were", "be", "go"}
# after one of these, the word is a verb acting on it ("use the formula", "project y onto u")
OBJECTS = {"the", "a", "an", "it", "them", "this", "that", "these", "those", "each", "every", "both", "all", "its",
           "your", "our", "their", "out", "off", "up", "onto", "into"}


def _respell_verbs(text: str) -> str:
    words = text.split(" ")
    for i, w in enumerate(words):
        m = re.fullmatch(r"([(\"'“]*)([A-Za-z]+)([^A-Za-z]*)", w)
        if not m:
            continue
        lead, core, tail = m.groups()
        low = core.lower()
        prev = re.sub(r"[^a-z]", "", words[i - 1].lower()) if i else ""
        nxt = re.sub(r"[^a-z]", "", words[i + 1].lower()) if i + 1 < len(words) else ""
        if prev in DETERMINERS or tail.strip(" ,.;:!?)\"'”") != "":
            continue
        if low in ("live", "lives"):  # a verb wherever no determiner comes first: "they live", "the field lives on"
            new = "liv" + low[4:]
        elif low == "close" and nxt == "in" and not tail.strip():
            new = "cloze"  # "the paths close in on p"
        elif low in VERB_SPELLING and (nxt in OBJECTS or (len(nxt) == 1 and nxt.isalpha())) and not tail.strip():
            new = VERB_SPELLING[low]
        else:
            continue
        words[i] = lead + (new.capitalize() if core[0].isupper() else new) + tail
    return " ".join(words)


def speakable(text: str, provider: str) -> str:
    """The text as this provider's engine needs it spelled to pronounce it right."""
    if provider == "kokoro":
        for rx, sub in KOKORO_SPELLING:
            text = rx.sub(sub, text)
        text = GLUED.sub(_unglue, text)
        text = _respell_verbs(text)
    return text


def synthesize(text: str, provider: str, gender: str = "female") -> tuple[Path, dict | None]:
    """Audio for one line, plus word timings when the provider reports them:
    {"starts": [seconds per word of text.split()], "duration": seconds}."""
    if provider not in available() or provider == "browser":
        raise TTSError(f"TTS provider '{provider}' isn't available")
    voice = settings.voices[provider].get(gender) or settings.voices[provider]["female"]
    text = speakable(text, provider)
    ext = {"elevenlabs": "mp3", "kokoro": "wav", "say": "m4a"}[provider]
    # keyed on what's actually spoken: Kokoro's clips from before letter names were split are stale,
    # and so are its word timings from before they were matched on the phonemes ("k2")
    said = LETTER_JOIN.sub(r"\1 ", text) if provider == "kokoro" else text
    key = hashlib.sha256(json.dumps([provider, voice, said] + (["k2"] if provider == "kokoro" else [])).encode()).hexdigest()[:32]
    CACHE.mkdir(parents=True, exist_ok=True)
    out, side = CACHE / f"{key}.{ext}", CACHE / f"{key}.json"
    if out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say"):
        return out, json.loads(side.read_text(encoding="utf-8")) if side.exists() else None
    tmp = out.with_suffix(f".tmp.{ext}")
    timing = {"elevenlabs": _elevenlabs, "kokoro": _kokoro_tts, "say": _say}[provider](text, voice, tmp)
    tmp.replace(out)
    if timing:
        side.write_text(json.dumps(timing), encoding="utf-8")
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
    # letter names joined by hyphens are spoken as separate words; each caption word's timing is
    # its first piece's
    pieces = [LETTER_JOIN.sub(r"\1 ", w).split() or [w] for w in text.split()]
    firsts = [sum(len(p) for p in pieces[:i]) for i in range(len(pieces))]
    spoken = " ".join(" ".join(p) for p in pieces)
    with _kokoro_lock:
        samples, rate, timings = kokoro.create_timed(spoken, voice=voice, speed=1.0, lang="en-us")
    sf.write(str(out), samples, rate, format="WAV")
    if not timings:
        return None
    starts = _word_starts(kokoro, spoken.split(), timings)
    return {"starts": [starts[k] for k in firsts], "duration": round(len(samples) / rate, 3)}


def _word_starts(kokoro, words: list[str], timings) -> list[float]:
    """Each word's start, found on the phoneme timeline. espeak runs short words together ("on
    the" is one group, "ɔnðə"), so counting space-separated groups put every later word a group
    early and the animation drifted off the voice. Each word is phonemized alone and matched into
    the spoken phonemes instead."""
    import difflib

    seq = [t for t in timings if t.phoneme.strip()]
    spoken = "".join(t.phoneme for t in seq)
    marks, flat = [], ""
    for w in words:
        marks.append(len(flat))
        flat += re.sub(r"\s+", "", kokoro.tokenizer.phonemize(w, "en-us"))
    marks.append(len(flat))
    to_spoken = {}
    for a, b, n in difflib.SequenceMatcher(None, flat, spoken, autojunk=False).get_matching_blocks():
        for i in range(n):
            to_spoken[a + i] = b + i
    starts: list[float | None] = []
    for i in range(len(words)):
        hit = next((to_spoken[j] for j in range(marks[i], marks[i + 1]) if j in to_spoken), None)
        starts.append(seq[hit].start if hit is not None else None)
    # a word with no match sits between its neighbors; never before the word ahead of it
    known = [(i, s) for i, s in enumerate(starts) if s is not None]
    if not known:
        groups, word = [], False
        for t in timings:
            if t.phoneme == " ":
                word = False
            elif not word:
                groups.append(t.start)
                word = True
        return _align(" ".join(words), groups)
    out, prev = [], 0.0
    for i, s in enumerate(starts):
        if s is None:
            lo = max((k, v) for k, v in known if k < i) if any(k < i for k, _ in known) else (-1, seq[0].start)
            hi = min((k, v) for k, v in known if k > i) if any(k > i for k, _ in known) else (len(words), seq[-1].start)
            s = lo[1] + (hi[1] - lo[1]) * (i - lo[0]) / (hi[0] - lo[0])
        prev = max(prev, s)
        out.append(round(prev, 3))
    return out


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
