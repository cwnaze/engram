"""Listen back to a recorded line: transcribe it locally and compare it with what was meant.

ElevenLabs now and then adds or garbles a word ("on the same computer stunt, can take", a variable
"en" read as "ean"), and a cached line keeps its mistake for good. A transcription that differs from
the text sends the line back for another take (see tts._elevenlabs_checked). The comparison ignores
what a recognizer writes its own way: numbers ("31" for "thirty-one"), punctuation, and letter names
("en" is "n", "ex-one" is "x1", "Eigh" is "a").

The recognizer is NVIDIA's Parakeet through mlx-audio (Apple Silicon), loaded on first use. Where it
can't run, lines aren't checked.
"""

from __future__ import annotations

import re
import threading

MODEL = "mlx-community/parakeet-tdt-0.6b-v2"

NUMBERS = set("zero oh one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
              "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand million "
              "billion point first second third half halves quarter quarters".split())
# a letter as engram spells it for a voice, and as a recognizer writes it
LETTERS = {"ay": "a", "eigh": "a", "bee": "b", "see": "c", "dee": "d", "ee": "e", "ef": "f", "gee": "g", "aitch": "h",
           "eye": "i", "jay": "j", "kay": "k", "el": "l", "em": "m", "en": "n", "pee": "p", "cue": "q", "ar": "r",
           "ess": "s", "tee": "t", "you": "u", "vee": "v", "double": "w", "ex": "x", "why": "y", "zee": "z"}
# what a recognizer writes for a spoken letter or word that reads the same
SAME = {"it's": "its", "okay": "ok", "versus": "vs"}


def words(text: str) -> list[str]:
    """The words a line says, in a form a transcription of it can be compared with."""
    t = text.lower().replace("double-you", "double").replace("’", "'")
    t = re.sub(r"([a-z])(\d)", r"\1 \2", t)  # "x1", "r2": a letter and its number
    t = re.sub(r"[-–—/]", " ", t)
    out = []
    for w in re.sub(r"[^a-z0-9' ]", " ", t).split():
        w = w.strip("'")
        if not w or w in NUMBERS or re.fullmatch(r"\d+(st|nd|rd|th|s)?", w):
            continue
        out.append(SAME.get(w, LETTERS.get(w, w)))
    return out


def differences(meant: str, heard: str) -> list[str]:
    """Words added ("+stunt") or dropped ("-en") between what was meant and what was heard."""
    want, got = words(meant), words(heard)
    extra = [f"+{w}" for w in got if w not in want]
    missing = [f"-{w}" for w in want if w not in got]
    return extra + missing


_asr: dict = {"model": None, "failed": False}
_lock = threading.Lock()


def _model():
    if _asr["model"] is None and not _asr["failed"]:
        try:
            from mlx_audio.stt.utils import load_model

            _asr["model"] = load_model(MODEL)
        except Exception:  # no mlx (not Apple Silicon), or the model can't be fetched: don't check
            _asr["failed"] = True
    return _asr["model"]


def check(meant: str, audio) -> list[str] | None:
    """What a recorded line got wrong ([] if nothing), or None when it can't be checked here."""
    with _lock:
        model = _model()
        if model is None:
            return None
        try:
            heard = model.generate(str(audio)).text
        except Exception:
            return None
    return differences(meant, heard)
