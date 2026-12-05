"""Narration audio. Providers, best first:

- elevenlabs  paid, best voices; needs ELEVENLABS_API_KEY
- voicestudio free, local; the separate VoiceStudio app (github.com/debpalash/VoiceStudio), reached
              over its OpenAI-compatible API (/v1/audio/speech). Word timings come from
              transcribing the clip with its speech recognizer (/v1/audio/transcriptions,
              word timestamps; WhisperX by default on a GPU).
- qwen        free and open source (Apache-2.0), runs locally on Apple Silicon through MLX
              (mlx-audio); scripts/get-qwen.sh installs it. Alibaba's Qwen3-TTS: preset speakers,
              plus voices cloned from a short reference clip. Fast enough to speak live.
- kokoro     free and open source (Apache-2.0), runs locally; scripts/get-kokoro.sh installs it
- say         free, built into macOS, no setup
- browser     free, the browser's own speechSynthesis; handled entirely in the frontend

Each provider has a female and a male voice (Settings.voices). Audio is cached by a hash of
(provider, voice, text), so each sentence is synthesized once per voice.
"""

from __future__ import annotations

import hashlib
import json
import os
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
VOICES_DIR = settings.data / "voices"  # <name>.wav (+ <name>.txt, what it says) to clone with Qwen3-TTS
_kokoro = None
_kokoro_lock = threading.Lock()


class TTSError(RuntimeError):
    pass


def _kokoro_files() -> tuple[Path, Path]:
    return settings.kokoro_dir / "kokoro-v1.0.onnx", settings.kokoro_dir / "voices-v1.0.bin"


_vs_probe: tuple[float, bool] = (0.0, False)


def _voicestudio_up() -> bool:
    """Whether the VoiceStudio app is answering; re-checked at most every 30 s."""
    global _vs_probe
    import time

    checked, up = _vs_probe
    if time.monotonic() - checked < 30:
        return up
    # its capabilities document: instant, where the voice list takes ~2 s
    req = urllib.request.Request(f"{settings.voicestudio_url}/.well-known/voicestudio-speech", headers=_voicestudio_headers())
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            up = resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        up = False
    if up and not _vs_probe[1]:
        _vs_broken.clear()  # VoiceStudio (re)started: give every engine another try
    _vs_probe = (time.monotonic(), up)
    return up


# Narrators designed from a description by VoiceStudio's OmniVoice engine (its "personalities").
# Each is spoken with a fixed seed: the same description with a new seed is a different speaker.
VOICESTUDIO_NARRATORS = [
    ("librarian", "The Librarian", "female, middle-aged, low pitch, british accent"),
    ("documentarian", "The Documentarian", "male, middle-aged, low pitch, american accent"),
    ("calm-guide", "The Calm Guide", "female, middle-aged, low pitch, whisper"),
    ("storyteller", "The Storyteller", "male, elderly, low pitch, british accent"),
]
_vs_list: tuple[float, list] = (0.0, [])
_vs_broken: set[str] = set()  # engines whose model failed to load; their preset voices are hidden


def _vs_engine(voice_id: str) -> str:
    """The engine a voice choice is spoken through ("" for the active one)."""
    prefix = voice_id.split(":", 1)[0] if ":" in voice_id else ""
    return "omnivoice" if prefix == "design" else prefix


def voicestudio_voices() -> list[dict]:
    """The voices VoiceStudio can narrate with here, as {"id", "name", "group"}: the designed
    narrators (VOICESTUDIO_NARRATORS, id "design:<id>") while OmniVoice is ready, the active engine's
    own voice, your voice profiles, and each ready engine's preset voices (id "engine:preset", spoken
    through that engine). The OpenAI names it also accepts all play the default voice, so they're
    left out. Re-read at most every 30 s."""
    global _vs_list
    import time

    checked, voices = _vs_list
    if time.monotonic() - checked < 30:
        return [v for v in voices if _vs_engine(v["id"]) not in _vs_broken]
    req = urllib.request.Request(f"{settings.voicestudio_url}/v1/audio/voices", headers=_voicestudio_headers())
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError):
        data = {}
    voices = []
    if any(e.get("id") == "omnivoice" and e.get("available") for e in data.get("engines") or []):
        voices += [{"id": f"design:{k}", "name": name, "group": "Narrators"} for k, name, _ in VOICESTUDIO_NARRATORS]
    voices.append({"id": "default", "name": "Default voice", "group": "VoiceStudio"})
    voices += [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"], "group": "Your voices"}
               for v in data.get("voices") or [] if v.get("type") == "profile" and v.get("voice_id")]
    for e in data.get("engines") or []:
        if e.get("available") and e.get("id"):
            group = str(e.get("display_name") or e["id"]).split(" (")[0]
            voices += [{"id": f"{e['id']}:{p}", "name": p, "group": group} for p in e.get("preset_voices") or []]
    _vs_list = (time.monotonic(), voices)
    return [v for v in voices if _vs_engine(v["id"]) not in _vs_broken]


def _voicestudio_headers() -> dict:
    # no key needed on this computer; a remote VoiceStudio wants its API key as a bearer token
    return {"Authorization": f"Bearer {settings.voicestudio_key}"} if settings.voicestudio_key else {}


# Qwen3-TTS through MLX: the 0.6B CustomVoice model speaks the preset voices and the 0.6B Base model
# clones; 8-bit, about a gigabyte each. Measured on an M2: a line takes ~0.6x its own length to make.
QWEN_MODEL = os.environ.get("QWEN_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit")
QWEN_CLONE_MODEL = os.environ.get("QWEN_CLONE_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit")
# Its default sampling temperature (0.9) skipped words: a cloned voice dropped "steps that turn inputs
# into outputs" in 3 of 4 takes of one line. At 0.5 all 4 takes were word for word.
QWEN_TEMPERATURE = float(os.environ.get("QWEN_TEMPERATURE", "0.5"))
QWEN_PRESETS = [  # (id, name, group): its two native English speakers first
    ("ryan", "Ryan", "English"), ("aiden", "Aiden", "English"),
    ("serena", "Serena", "Other accents"), ("vivian", "Vivian", "Other accents"), ("uncle_fu", "Uncle Fu", "Other accents"),
    ("eric", "Eric", "Other accents"), ("dylan", "Dylan", "Other accents"), ("ono_anna", "Ono Anna", "Other accents"),
    ("sohee", "Sohee", "Other accents"),
]
_qwen: dict = {"repo": None, "model": None}
_qwen_lock = threading.Lock()


def _qwen_ok() -> bool:
    import importlib.util

    return platform.system() == "Darwin" and platform.machine() == "arm64" and importlib.util.find_spec("mlx_audio") is not None


def qwen_voices() -> list[dict]:
    """Qwen3-TTS voices, as {"id", "name", "group"}: the preset speakers, and a cloned voice for each
    data/voices/<name>.wav (its .txt beside it says what the clip says; cloning is better with it)."""
    out = [{"id": k, "name": n, "group": g} for k, n, g in QWEN_PRESETS]
    if VOICES_DIR.is_dir():
        out += [{"id": f"clone:{w.stem}", "name": w.stem.replace("-", " ").replace("_", " ").title(), "group": "Cloned voices"}
                for w in sorted(VOICES_DIR.glob("*.wav"))]
    return out


def voice_options(provider: str) -> list[dict]:
    """The voices to pick from, for a provider with more than a female and a male one."""
    return voicestudio_voices() if provider == "voicestudio" else qwen_voices() if provider == "qwen" else []


def available() -> list[str]:
    out = []
    if settings.elevenlabs_key:
        out.append("elevenlabs")
    if _voicestudio_up():
        out.append("voicestudio")
    if _qwen_ok():
        out.append("qwen")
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
    """Load the local models in the background so the first line doesn't wait for them."""
    avail = available()
    if "kokoro" in avail:
        threading.Thread(target=lambda: _load_kokoro(), daemon=True).start()
    if settings.tts == "qwen":
        warm_qwen()


def warm_qwen(voice: str = "") -> None:
    """Load the Qwen3-TTS model a voice needs, in the background (the player asks when it's picked)."""
    if "qwen" not in available():
        return

    def load():
        with _qwen_lock:
            if not voice.startswith("clone:") and voice:
                _qwen_anchor(voice)  # made once per speaker (loads the preset model for it)
            _load_qwen(QWEN_CLONE_MODEL)

    threading.Thread(target=load, daemon=True).start()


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


class NotRendered(TTSError):
    """A VoiceStudio line that hasn't been rendered yet (see narration.py); playback never waits for one."""


def _entry(text: str, provider: str, gender: str, voice: str) -> tuple[str, str, Path, Path]:
    """(voice, spoken text, audio path, timing sidecar) of a line's cache entry."""
    if not (voice and any(v["id"] == voice for v in voice_options(provider))):
        voice = settings.voices[provider].get(gender) or settings.voices[provider]["female"]
    text = speakable(text, provider)
    ext = {"elevenlabs": "mp3", "voicestudio": "mp3", "qwen": "wav", "kokoro": "wav", "say": "m4a"}[provider]
    # keyed on what's actually spoken: Kokoro's clips from before letter names were split are stale,
    # and so are its word timings from before they were matched on the phonemes ("k2")
    said = LETTER_JOIN.sub(r"\1 ", text) if provider == "kokoro" else text
    # a version tag where how a provider's clips are made changed, so older clips aren't served:
    # Kokoro's word timings matched on phonemes ("k2"); Qwen's anchored, evened-out voice ("q2")
    tag = {"kokoro": ["k2"], "qwen": ["q2"]}.get(provider, [])
    key = hashlib.sha256(json.dumps([provider, voice, said] + tag).encode()).hexdigest()[:32]
    return voice, text, CACHE / f"{key}.{ext}", CACHE / f"{key}.json"


def cached(text: str, provider: str, gender: str = "female", voice: str = "") -> bool:
    """Whether this line's audio is already made."""
    _, _, out, side = _entry(text, provider, gender, voice)
    return out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say")


def synthesize(text: str, provider: str, gender: str = "female", voice: str = "",
               cached_only: bool = False) -> tuple[Path, dict | None]:
    """Audio for one line, plus word timings when the provider reports them:
    {"starts": [seconds per word of text.split()], "duration": seconds}. `voice` picks one of
    VoiceStudio's voices by id (see voicestudio_voices); one it no longer has falls back to `gender`.
    `cached_only` raises NotRendered instead of making a line that isn't cached yet."""
    if provider not in available() or provider == "browser":
        raise TTSError(f"TTS provider '{provider}' isn't available")
    voice, text, out, side = _entry(text, provider, gender, voice)
    CACHE.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say"):
        timing = json.loads(side.read_text(encoding="utf-8")) if side.exists() else None
        if timing and timing.get("untimed") and provider == "voicestudio" and not cached_only:
            timing = _time_cached(text, out, side)  # rendered ahead, its words not timed yet
        return out, timing
    if cached_only:
        raise NotRendered("This line hasn't been rendered in that voice yet.")
    tmp = out.with_suffix(f".tmp.{out.suffix[1:]}")
    timing = {"elevenlabs": _elevenlabs, "voicestudio": _voicestudio, "qwen": _qwen_tts, "kokoro": _kokoro_tts, "say": _say}[provider](text, voice, tmp)
    tmp.replace(out)
    if timing:
        side.write_text(json.dumps(timing), encoding="utf-8")
    return out, timing


def render_speech(text: str, voice: str) -> bool:
    """Make a VoiceStudio line's audio without timing its words (render_timing does that later), so
    a batch keeps one model loaded. False when it was already made."""
    voice, text, out, side = _entry(text, "voicestudio", "female", voice)
    if out.exists() and out.stat().st_size > 0 and side.exists():
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    audio = _vs_speak(text, voice)
    tmp = out.with_suffix(".tmp.mp3")
    tmp.write_bytes(audio)
    tmp.replace(out)
    side.write_text(json.dumps({"starts": [], "duration": _mp3_duration(audio), "untimed": True}), encoding="utf-8")
    return True


def render_timing(text: str, voice: str) -> None:
    """Time the words of a VoiceStudio line made by render_speech."""
    voice, text, out, side = _entry(text, "voicestudio", "female", voice)
    if side.exists() and json.loads(side.read_text(encoding="utf-8")).get("untimed"):
        _time_cached(text, out, side)


def _time_cached(text: str, out: Path, side: Path) -> dict:
    timing = _vs_time(text, out.read_bytes(), out.name)
    if timing and timing.get("starts"):  # a failed transcription keeps it untimed, to retry later
        side.write_text(json.dumps(timing), encoding="utf-8")
    return timing or json.loads(side.read_text(encoding="utf-8"))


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


def _with_timestamps(base: str, headers: dict, model: str, name: str, text: str, voice: str, out: Path,
                     timeout: int = 60) -> tuple[dict, dict]:
    """POST an ElevenLabs-style /with-timestamps request; write the audio, return (timing, response headers)."""
    import base64

    body = {"text": text}
    if model:
        body["model_id"] = model
    req = urllib.request.Request(
        f"{base}/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128",
        data=json.dumps(body).encode(), headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
            resp_headers = dict(resp.headers)
    except urllib.error.HTTPError as e:
        raise TTSError(f"{name} error {e.code}: {e.read()[:300].decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach {name}: {e.reason}") from e
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment") or {}
    chars, starts = al.get("characters", []), al.get("character_start_times_seconds", [])
    ends = al.get("character_end_times_seconds", [])
    word_starts, prev_space = [], True
    for ch, st in zip(chars, starts):
        if not ch.isspace() and prev_space:
            word_starts.append(st)
        prev_space = ch.isspace()
    return {"starts": _align(text, word_starts), "duration": round(ends[-1], 3) if ends else None}, resp_headers


def _elevenlabs(text: str, voice: str, out: Path) -> dict | None:
    headers = {"xi-api-key": settings.elevenlabs_key, "Content-Type": "application/json"}
    timing, _ = _with_timestamps("https://api.elevenlabs.io", headers, settings.elevenlabs_model, "ElevenLabs",
                                 text, voice, out)
    return timing


def _vs_post(path: str, data: bytes, content_type: str, timeout: int = 300) -> bytes:
    req = urllib.request.Request(f"{settings.voicestudio_url}{path}", data=data,
                                 headers={**_voicestudio_headers(), "Content-Type": content_type})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        raise TTSError(f"VoiceStudio error {e.code} on {path}: {e.read()[:300].decode(errors='replace')}") from e
    except urllib.error.URLError as e:
        raise TTSError(f"Could not reach VoiceStudio: {e.reason}") from e
    except (TimeoutError, OSError) as e:
        raise TTSError(f"VoiceStudio didn't answer {path} within {timeout} s: {e}") from e


def _multipart(fields: list[tuple[str, str]], file: tuple[str, bytes, str]) -> tuple[bytes, str]:
    import uuid

    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields]
    name, payload, mime = file
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 f"Content-Type: {mime}\r\n\r\n".encode() + payload + b"\r\n")
    return b"".join(parts) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


# The recognizer writes "x1", "3" and "A" where the narration says "ex-one", "three" and "Ay".
# Letter names that are also common words ("you", "eye", "see", "why") aren't mapped.
_SPOKEN = {**dict(zip("zero one two three four five six seven eight nine ten eleven twelve".split(),
                      map(str, range(13)))),
           **{n: l for n, l in zip("ay eigh bee dee ef gee aitch jay kay el em en pee cue ar ess tee vee ve ex zee".split(),
                                   "a a b d f g h j k l m n p q r s t v v x z".split())}}


def _match_key(word: str) -> str:
    parts = re.sub(r"[^a-z0-9-]", "", word.lower()).replace("double-you", "w").split("-")
    return "".join(_SPOKEN.get(p, p) for p in parts)


def _heard_starts(text: str, heard: list[dict]) -> list[float]:
    """Start time for each word of `text`, from the recognizer's word timestamps. Words the
    recognizer heard differently (math spoken aloud, numbers as digits) get times interpolated
    between their matched neighbours."""
    import difflib

    words = text.split()
    n = len(words)
    if not heard or not n:
        return []
    starts: list[float | None] = [None] * n
    a = [_match_key(w) for w in words]
    b = [_match_key(str(h.get("word", ""))) for h in heard]
    used = set()
    for blk in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            starts[blk.a + k] = float(heard[blk.b + k]["start"])
            used.add(blk.b + k)
    # one heard word for two spoken ones: "x1" for "x one", "R2" for "R two"
    for j, key in enumerate(b):
        if j in used or not key:
            continue
        for i in range(n - 1):
            if starts[i] is None and starts[i + 1] is None and a[i] + a[i + 1] == key:
                starts[i] = float(heard[j]["start"])
                break
    if starts[0] is None:
        starts[0] = float(heard[0]["start"])
    end = float(heard[-1].get("end") or heard[-1]["start"])
    i = 0
    while i < n:  # fill each run of unmatched words evenly up to the next known start
        if starts[i] is None:
            j = i
            while j < n and starts[j] is None:
                j += 1
            lo, hi = starts[i - 1], (starts[j] if j < n else end)
            for k in range(i, j):
                starts[k] = lo + (hi - lo) * (k - i + 1) / (j - i + 1)
            i = j
        i += 1
    for k in range(1, n):  # never step backwards
        starts[k] = max(starts[k], starts[k - 1])
    return [round(s, 3) for s in starts]


_MP3_KBPS = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],  # MPEG-1 layer III
             2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}   # MPEG-2 and 2.5
_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def _mp3_duration(data: bytes) -> float | None:
    """Length of an MP3 in seconds, from its frame headers (no audio library needed). Counts
    every frame, so it's right for VBR too; a Xing/Info header frame holds no audio and is skipped."""
    i = 0
    if data[:3] == b"ID3" and len(data) >= 10:  # skip an ID3v2 tag (its size is syncsafe)
        i = 10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9]) + (10 if data[5] & 0x10 else 0)
    samples = rate = 0
    while i + 4 <= len(data):
        b1, b2 = data[i + 1], data[i + 2]
        ver, layer, kbps_i, rate_i = b1 >> 3 & 3, b1 >> 1 & 3, b2 >> 4, b2 >> 2 & 3
        if data[i] != 0xFF or b1 & 0xE0 != 0xE0 or ver == 1 or layer != 1 or kbps_i in (0, 15) or rate_i == 3:
            if samples:
                break  # trailing ID3v1 tag or junk after the last frame
            i += 1  # still looking for the first frame
            continue
        rate = _MP3_RATES[ver][rate_i]
        per_frame = 1152 if ver == 3 else 576
        size = per_frame // 8 * _MP3_KBPS[1 if ver == 3 else 2][kbps_i] * 1000 // rate + (b2 >> 1 & 1)
        if not (samples == 0 and (b"Xing" in data[i + 4:i + 48] or b"Info" in data[i + 4:i + 48])):
            samples += per_frame
        i += size
    return round(samples / rate, 3) if samples else None


def _vs_speak(text: str, voice: str) -> bytes:
    model, extra = settings.voicestudio_model, {}
    if voice.startswith("design:"):  # a designed narrator: OmniVoice's own voice shaped by the description
        import zlib

        key = voice.split(":", 1)[1]
        instruct = next((d for k, _, d in VOICESTUDIO_NARRATORS if k == key), "")
        model, voice, extra = "omnivoice", "default", {"instruct": instruct, "seed": zlib.crc32(key.encode()) % 100_000}
    elif ":" in voice:  # an engine's preset voice, spoken through that engine
        model, voice = voice.split(":", 1)
    try:
        return _vs_post("/v1/audio/speech", json.dumps({
            "model": model, "input": text, "voice": voice,
            "response_format": "mp3", "language": "en", **extra}).encode(), "application/json")
    except TTSError as e:
        # an engine listed as available whose weights never downloaded: stop offering its voices
        if model != settings.voicestudio_model and "error 503" in str(e) and "could not load" in str(e):
            _vs_broken.add(model)
        raise


def _vs_time(text: str, audio: bytes, name: str) -> dict | None:
    # time the words by transcribing the take (WhisperX aligns words to ±10-30 ms). It drops some
    # numbers and lone letters ("of Ay, which is three, three" came back "of , which is ."), even
    # with the script as a prompt; those words are interpolated between their timed neighbours.
    body, ctype = _multipart([("model", "whisper-1"), ("language", "en"), ("response_format", "verbose_json"),
                              ("timestamp_granularities[]", "word")], (name, audio, "audio/mpeg"))
    try:
        data = json.loads(_vs_post("/v1/audio/transcriptions", body, ctype))
    except (TTSError, ValueError):
        # the audio is fine. Still return its length, so synthesize writes the sidecar and the cache
        # serves this take next time instead of making a new one; empty starts make the frontend and
        # export spread the words over the clip.
        duration = _mp3_duration(audio)
        return {"starts": [], "duration": duration} if duration else None
    heard = [w for w in data.get("words") or [] if "start" in w]
    duration = data.get("duration") or (heard[-1].get("end") if heard else None)
    return {"starts": _heard_starts(text, heard), "duration": round(float(duration), 3) if duration else None,
            "heard": data.get("text", "")}


def _voicestudio(text: str, voice: str, out: Path) -> dict | None:
    audio = _vs_speak(text, voice)
    out.write_bytes(audio)
    return _vs_time(text, audio, out.name)


def _load_qwen(repo: str):
    """The Qwen3-TTS model for presets or for cloning; only one is kept loaded (8 GB Macs)."""
    if _qwen["repo"] != repo:
        import gc

        import mlx.core as mx
        from mlx_audio.tts.utils import load_model

        _qwen.update(repo=None, model=None)
        gc.collect()
        mx.clear_cache()
        _qwen.update(model=load_model(repo), repo=repo)
    return _qwen["model"]


# For a YouTube video the narrator has to sound like one person, so lines aren't independent takes.
# A preset speaker gets one anchor clip, made once (the best of a few takes), and every line is then
# cloned from it with a fixed seed: in a test of five lines, the speaker's pitch varied by 12 Hz this
# way against 76 Hz for separate takes (one line came out a noticeably higher voice). Then each line
# is evened out: pace pulled toward a brisk ~160 words a minute (keeping some natural variation),
# one loudness, and the same short lead-in and tail.
QWEN_SEED = 7
QWEN_ANCHOR_TEXT = ("Here is a steady, clear explanation, one idea at a time, "
                    "so every step makes sense before we move on to the next.")
QWEN_PACE = 160  # words a minute
QWEN_PACE_KEEP = 0.4  # how much of a line's own pace difference survives
ANCHORS = VOICES_DIR / ".anchors"


def _qwen_generate(model, text: str, seed: int = QWEN_SEED, **kw):
    import mlx.core as mx
    import numpy as np

    mx.random.seed(seed)
    parts = [np.array(r.audio, dtype=np.float32).reshape(-1)
             for r in model.generate(text=" ".join(text.split()), lang_code="english", temperature=QWEN_TEMPERATURE, **kw)]
    return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)


def _pitch(audio, rate: int) -> float:
    """The median pitch of the voiced parts, in Hz (autocorrelation; 0 when none is found)."""
    import numpy as np

    n, found = 1024, []
    for at in range(0, len(audio) - n, 512):
        f = audio[at:at + n]
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        f = f - f.mean()
        ac = np.correlate(f, f, "full")[n - 1:]
        lo, hi = rate // 300, rate // 60
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.4 * ac[0]:
            found.append(rate / k)
    return float(np.median(found)) if found else 0.0


def _speech_span(audio, rate: int) -> tuple[int, int]:
    """First and last sample above a speech level (its leading and trailing silence excluded)."""
    import numpy as np

    env = np.convolve(np.abs(audio), np.ones(rate // 50) / (rate // 50), mode="same")
    on = np.where(env > 0.01)[0]
    return (int(on[0]), int(on[-1])) if len(on) else (0, len(audio))


def _words_a_minute(text: str, audio, rate: int) -> float:
    lo, hi = _speech_span(audio, rate)
    return 60 * len(re.findall(r"[\w'’-]+", text)) / max(0.2, (hi - lo) / rate)


def _qwen_anchor(speaker: str) -> Path:
    """The preset speaker's reference clip, made once: of three takes, the one closest to the pace."""
    path = ANCHORS / f"{speaker}.wav"
    if path.exists():
        return path
    import mlx.core as mx
    import numpy as np

    model = _load_qwen(QWEN_MODEL)
    takes = []
    for seed in (QWEN_SEED, QWEN_SEED + 1, QWEN_SEED + 2):
        mx.random.seed(seed)
        audio = np.concatenate([np.array(r.audio, dtype=np.float32).reshape(-1) for r in model.generate(
            text=QWEN_ANCHOR_TEXT, voice=speaker, lang_code="english", temperature=QWEN_TEMPERATURE)])
        takes.append((abs(_words_a_minute(QWEN_ANCHOR_TEXT, audio, model.sample_rate) - QWEN_PACE), audio))
    ANCHORS.mkdir(parents=True, exist_ok=True)
    _write_wav(path, min(takes, key=lambda t: t[0])[1], model.sample_rate)
    path.with_suffix(".txt").write_text(QWEN_ANCHOR_TEXT, encoding="utf-8")
    return path


def _write_wav(path: Path, audio, rate: int) -> None:
    import wave

    import numpy as np

    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())


def _even_out(text: str, audio, rate: int):
    """One loudness, the same lead-in and tail, and the pace pulled toward QWEN_PACE (pitch kept)."""
    import numpy as np

    lo, hi = _speech_span(audio, rate)
    audio = audio[max(0, lo - int(0.05 * rate)):min(len(audio), hi + int(0.15 * rate))]
    voiced = audio[np.abs(audio) > 0.01]
    if len(voiced):
        audio = audio * min(4.0, 10 ** (-20 / 20) / np.sqrt(np.mean(voiced ** 2)))  # -20 dB RMS of speech
    pace = _words_a_minute(text, audio, rate)
    want = QWEN_PACE + (pace - QWEN_PACE) * QWEN_PACE_KEEP
    tempo = min(1.3, max(0.8, want / pace))
    exe = os.environ.get("ENGRAM_FFMPEG") or shutil.which("ffmpeg")
    if exe and abs(tempo - 1) > 0.03:  # atempo changes speed and keeps the pitch
        raw = subprocess.run([exe, "-v", "error", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
                              "-af", f"atempo={tempo:.4f}", "-f", "f32le", "-"],
                             input=audio.astype("<f4").tobytes(), capture_output=True)
        if raw.returncode == 0 and raw.stdout:
            audio = np.frombuffer(raw.stdout, dtype="<f4")
    return np.clip(audio, -1, 1)


_ref_pitch: dict = {}


def _voice_pitch(ref: Path, rate: int) -> float:
    """The reference clip's pitch, measured once per clip."""
    import wave

    import numpy as np

    key = (str(ref), ref.stat().st_mtime)
    if key not in _ref_pitch:
        with wave.open(str(ref)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        _ref_pitch[key] = _pitch(pcm, rate) if w.getframerate() == rate else 0.0
    return _ref_pitch[key]


def _qwen_tts(text: str, voice: str, out: Path) -> dict:
    if voice.startswith("clone:"):
        ref = VOICES_DIR / f"{voice.split(':', 1)[1]}.wav"
        if not ref.exists():
            raise TTSError(f"No reference clip for the cloned voice {voice} ({ref})")
    with _qwen_lock:
        if not voice.startswith("clone:"):
            ref = _qwen_anchor(voice)  # a preset speaker: cloned from its anchor, so every line is the same voice
        said = ref.with_suffix(".txt")
        model = _load_qwen(QWEN_CLONE_MODEL)
        rate = model.sample_rate
        kw = {"ref_audio": str(ref), "ref_text": said.read_text(encoding="utf-8").strip() if said.exists() else None}
        audio = _qwen_generate(model, text, **kw)
        # a take whose pitch drifted from the voice's own (a short punchy line came out 25% higher,
        # like a different speaker) gets up to two more tries; the closest one is kept
        target = _voice_pitch(ref, rate)
        if target:
            off = lambda a: abs(_pitch(a, rate) - target) / target if len(a) else 9
            for seed in (QWEN_SEED + 1, QWEN_SEED + 2):
                if off(audio) <= 0.15:
                    break
                again = _qwen_generate(model, text, seed=seed, **kw)
                if off(again) < off(audio):
                    audio = again
    if not len(audio):
        raise TTSError("Qwen3-TTS returned no audio")
    audio = _even_out(text, audio, rate)
    _write_wav(out, audio, rate)
    # no word timings from this model: the player and the export spread the words over the clip
    return {"starts": [], "duration": round(len(audio) / rate, 3)}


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
