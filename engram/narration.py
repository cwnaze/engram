"""VoiceStudio narration, rendered ahead of time.

VoiceStudio takes 20-45 s a line (minutes when it has to load a model), far too slow to speak a
lesson live. So the voice is chosen when a lesson is made, and every line is rendered once in the
background, then served from tts's cache. Playback asks tts for cached lines only
(synthesize(cached_only=True)) and never waits on VoiceStudio; until a line is rendered, the player
speaks it with a fast voice instead.

One worker renders one lesson at a time in two passes, all the speech and then all the word timings,
so VoiceStudio keeps one model loaded per pass instead of swapping its speech and transcription
models on every line.

State per lesson, in data/narration/<lesson id>.json:
{voice id: {"status": "queued|speaking|timing|ready|failed", "total", "spoken", "timed", "error"}}
"""

from __future__ import annotations

import json
import queue
import threading
import traceback

from . import tts
from .config import settings
from .lessons import store
from .schema import Lesson

STATE = settings.data / "narration"
PLAN_VOICE: dict[str, str] = {}  # unit plan id -> the narrator picked when its lessons were asked for

_jobs: queue.Queue = queue.Queue()
_pending: dict[tuple[str, str], set[str]] = {}  # (lesson, voice) queued -> extra lines from the player
_lock = threading.Lock()
_worker: threading.Thread | None = None


def lesson_lines(lesson: Lesson) -> list[str]:
    """The lines the player speaks that the server can name: every video beat (as the player reads
    it), each older lesson's scene narration, and the quick-check reveals of a YouTube video once
    written. The player adds the lines it rewrites for speech (questions, guided steps)."""
    from .export import EXPORTS, spoken

    lines = []
    if lesson.video:
        lines += [spoken(b) for sc in lesson.video.scenes for b in sc.beats]
        cache = EXPORTS / lesson.id / "reveals.json"
        if lesson.youtube and cache.exists():
            try:
                for ck in json.loads(cache.read_text(encoding="utf-8"))["checks"].values():
                    lines += [ck["ask"], ck["reveal"]]
            except (ValueError, KeyError):
                pass
    lines += [b.narration for sc in lesson.visualize for b in sc.beats]
    return [t for t in dict.fromkeys(lines) if t.strip()]


def directed_lines(lesson: Lesson) -> list[tuple[str, str]]:
    """lesson_lines with each beat's delivery ("" where none is named), for a voice that follows it."""
    from .export import spoken

    how = {}
    for sc in lesson.video.scenes if lesson.video else []:
        for b in sc.beats:
            how.setdefault(spoken(b), []).append(getattr(b, "delivery", "") or "")
    # a line said twice with two deliveries is two clips
    return [(t, d) for t in lesson_lines(lesson) for d in dict.fromkeys(how.get(t, [""]))]


def _path(lesson_id: str):
    return STATE / f"{lesson_id}.json"


def status(lesson_id: str) -> dict:
    try:
        return json.loads(_path(lesson_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _set(lesson_id: str, voice: str, **fields) -> None:
    with _lock:
        data = status(lesson_id)
        data[voice] = {**data.get(voice, {}), **fields}
        STATE.mkdir(parents=True, exist_ok=True)
        _path(lesson_id).write_text(json.dumps(data, indent=1), encoding="utf-8")


def enqueue(lesson_id: str, voice: str, extra: list[str] | tuple = ()) -> None:
    """Render this lesson in this VoiceStudio voice in the background. Lines already rendered are
    skipped, so asking again only fills gaps (or retries after a failure)."""
    global _worker
    if not voice:
        return
    with _lock:
        key = (lesson_id, voice)
        if key in _pending:  # already queued: just add the player's lines to it
            _pending[key].update(t for t in extra if t.strip())
            return
        _pending[key] = {t for t in extra if t.strip()}
    _set(lesson_id, voice, status="queued", error="")
    _jobs.put(key)
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, daemon=True)
            _worker.start()


def after_generate(lesson: Lesson, voice: str | None) -> None:
    """A lesson was just made: start rendering it in the narrator picked for it, if any."""
    if voice and (lesson.video or lesson.visualize):
        enqueue(lesson.id, voice)


def _work() -> None:
    while True:
        lesson_id, voice = _jobs.get()
        with _lock:
            extra = _pending.pop((lesson_id, voice), set())
        try:
            _render(lesson_id, voice, extra)
        except Exception as e:  # VoiceStudio stopped, a model failed: shown on the lesson, retried when asked
            traceback.print_exc()
            _set(lesson_id, voice, status="failed", error=str(e) or e.__class__.__name__)


def _render(lesson_id: str, voice: str, extra: set[str]) -> None:
    lesson = store.get(lesson_id)
    if lesson is None:
        return
    if "voicestudio" not in tts.available():
        raise tts.TTSError("VoiceStudio isn't running. Open it, then pick the voice again.")
    lines = list(dict.fromkeys(lesson_lines(lesson) + sorted(extra)))
    _set(lesson_id, voice, status="speaking", total=len(lines), spoken=0, timed=0)
    for n, text in enumerate(lines):
        tts.render_speech(text, voice)
        _set(lesson_id, voice, spoken=n + 1)
    _set(lesson_id, voice, status="timing")
    for n, text in enumerate(lines):
        tts.render_timing(text, voice)
        _set(lesson_id, voice, timed=n + 1)
    _set(lesson_id, voice, status="ready")
