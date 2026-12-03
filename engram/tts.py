"""Narration audio. Providers, best first:

- elevenlabs  paid, best voices; needs ELEVENLABS_API_KEY
- voicestudio free, local; the separate VoiceStudio app (github.com/debpalash/VoiceStudio), reached
              over its OpenAI-compatible API (/v1/audio/speech). Word timings come from
              transcribing the clip with its speech recognizer (/v1/audio/transcriptions,
              word timestamps; WhisperX by default on a GPU).
- kokoro     free and open source (Apache-2.0), runs locally; scripts/get-kokoro.sh installs it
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
    _vs_probe = (time.monotonic(), up)
    return up


def _voicestudio_headers() -> dict:
    # no key needed on this computer; a remote VoiceStudio wants its API key as a bearer token
    return {"Authorization": f"Bearer {settings.voicestudio_key}"} if settings.voicestudio_key else {}


def available() -> list[str]:
    out = []
    if settings.elevenlabs_key:
        out.append("elevenlabs")
    if _voicestudio_up():
        out.append("voicestudio")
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
    ext = {"elevenlabs": "mp3", "voicestudio": "mp3", "kokoro": "wav", "say": "m4a"}[provider]
    # keyed on what's actually spoken: Kokoro's clips from before letter names were split are stale,
    # and so are its word timings from before they were matched on the phonemes ("k2")
    said = LETTER_JOIN.sub(r"\1 ", text) if provider == "kokoro" else text
    key = hashlib.sha256(json.dumps([provider, voice, said] + (["k2"] if provider == "kokoro" else [])).encode()).hexdigest()[:32]
    CACHE.mkdir(parents=True, exist_ok=True)
    out, side = CACHE / f"{key}.{ext}", CACHE / f"{key}.json"
    if out.exists() and out.stat().st_size > 0 and (side.exists() or provider == "say"):
        return out, json.loads(side.read_text(encoding="utf-8")) if side.exists() else None
    tmp = out.with_suffix(f".tmp.{ext}")
    timing = {"elevenlabs": _elevenlabs, "voicestudio": _voicestudio, "kokoro": _kokoro_tts, "say": _say}[provider](text, voice, tmp)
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


def _voicestudio(text: str, voice: str, out: Path) -> dict | None:
    audio = _vs_post("/v1/audio/speech", json.dumps({
        "model": settings.voicestudio_model, "input": text, "voice": voice,
        "response_format": "mp3", "language": "en"}).encode(), "application/json")
    out.write_bytes(audio)
    # time the words by transcribing the take (WhisperX aligns words to ±10-30 ms). It drops some
    # numbers and lone letters ("of Ay, which is three, three" came back "of , which is ."), even
    # with the script as a prompt; those words are interpolated between their timed neighbours.
    body, ctype = _multipart([("model", "whisper-1"), ("language", "en"), ("response_format", "verbose_json"),
                              ("timestamp_granularities[]", "word")], (out.name, audio, "audio/mpeg"))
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
