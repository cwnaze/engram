"""Export a lesson's video as an MP4 for YouTube, with captions (.srt) and chapter timestamps.

The video is the same motion graphics the player shows, rendered frame by frame in a headless
browser (web/film.html) on the voice's real word timings, with the narration mixed under it. A
scene's quick check becomes a pause-and-think card: the question and its choices stay on screen
for CHECK_HOLD seconds with a countdown, then the answer is revealed and the narrator says why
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
import uuid
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from pathlib import Path

from . import tts
from .config import settings
from .lessons import _ask_json, store
from .schema import Lesson

EXPORTS = settings.data / "exports"
DRAFTS = settings.data / "drafts"
FPS = 30
RATE = 48000  # audio sample rate of the mixed track
CHECK_HOLD = 10.0  # seconds a quick check stays up before its answer is revealed
REVEAL_TAIL = 1.2  # seconds the revealed answer stays up after the narrator finishes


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


def _order(lesson: Lesson, si: int, choices: list[str]) -> list[str]:
    """The checks' choices in a fixed shuffled order (the answer isn't always first), the same
    every export so the narration's letters match the card."""
    rng = random.Random(f"{lesson.id}:{si}")
    out = list(choices)
    rng.shuffle(out)
    return out


def reveals(lesson: Lesson, log=print) -> dict[int, dict]:
    """{scene index: {order, answer, ask, reveal, why}} for every scene with a check, cached."""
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
                return {int(k): v for k, v in data["checks"].items()}
        except (ValueError, KeyError):
            pass
    log("Writing the quick-check reveals")
    reply = _ask_json(REVEAL_SYSTEM, prompt, effort="low", tier="light")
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
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"key": key, "checks": out}, indent=2), encoding="utf-8")
    return out


# ---------------------------------------------------------------- audio


def _decode(path: Path):
    """A clip as mono float samples at RATE."""
    import numpy as np

    raw = subprocess.run([ffmpeg(), "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _voice(text: str, provider: str, gender: str, voicestudio_voice: str = "") -> dict:
    path, timing = tts.synthesize(text, provider, gender, voicestudio_voice)
    samples = _decode(path)
    duration = len(samples) / RATE
    starts = (timing or {}).get("starts") or []
    return {"samples": samples, "duration": round(duration, 3), "starts": starts}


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
    for at, name in sfx.cues(events, checks):
        i = int(at * RATE)
        if not 0 <= i < len(track):
            continue
        around = voice[max(0, i - RATE // 20) : i + RATE // 6]
        level = float(np.sqrt(np.mean(around ** 2))) if len(around) else 0.0
        s = take(name, rng.randrange(sfx.TAKES)) * sfx.GAIN.get(name, 0.15) * sfx.ducked(level)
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
    return out


def srt(cues: list[tuple[float, float, str]]) -> str:
    return "".join(f"{n}\n{_clock(a, True)} --> {_clock(max(b, a + 0.3), True)}\n{text}\n\n"
                   for n, (a, b, text) in enumerate(cues, 1))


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


def export(lesson_id: str, provider: str | None = None, gender: str = "female", log=print,
           progress=lambda pct: None, *, output_root: Path | None = None, theme: str = "night",
           sound_effects: bool = True, voicestudio_voice: str = "") -> dict:
    """Render the lesson to EXPORTS/<id>/<title>.mp4 (+ .srt captions, + a description with chapters)."""
    import numpy as np
    from playwright.sync_api import sync_playwright

    from .video import _server_url

    lesson = store.get(lesson_id)
    if lesson is None or not lesson.video:
        raise ExportError("That lesson has no video to export.")
    exe = ffmpeg()
    provider = pick_provider(provider)
    video = lesson.video
    checks = reveals(lesson, log)

    # 1. narration: every beat, and each check's question and reveal
    log(f"Recording the narration ({provider})")
    beats = [(si, bi, b) for si, sc in enumerate(video.scenes) for bi, b in enumerate(sc.beats)]
    voiced = {}
    for n, (si, bi, b) in enumerate(beats):
        voiced[f"{si}.{bi}"] = _voice(spoken(b), provider, gender, voicestudio_voice)
        progress(round(25 * (n + 1) / len(beats)))
        if n % 10 == 9:
            log(f"Recording the narration ({provider}) · {n + 1} of {len(beats)} lines")
    for si, ck in checks.items():
        voiced[f"ask.{si}"] = _voice(ck["ask"], provider, gender, voicestudio_voice)
        voiced[f"reveal.{si}"] = _voice(ck["reveal"], provider, gender, voicestudio_voice)

    # 2. the film page lays the whole thing out on those timings
    timings = {k: {"starts": v["starts"], "duration": v["duration"]} for k, v in voiced.items() if not k.startswith(("ask", "reveal"))}
    film_checks = {str(si): {**ck, "hold": CHECK_HOLD, "ask_dur": voiced[f"ask.{si}"]["duration"],
                             "reveal_dur": voiced[f"reveal.{si}"]["duration"] + REVEAL_TAIL} for si, ck in checks.items()}
    token = uuid.uuid4().hex[:12]
    DRAFTS.mkdir(parents=True, exist_ok=True)
    draft = DRAFTS / f"{token}.json"
    draft.write_text(json.dumps({"id": f"draft-{token}", "title": lesson.title, "summary": "",
                                 "video": video.model_dump(exclude_none=True),
                                 "theme": theme if theme in ("night", "paper") else "night",
                                 "export": {"timings": timings, "checks": film_checks}}), encoding="utf-8")
    out_dir = (output_root or EXPORTS) / lesson.id
    out_dir.mkdir(parents=True, exist_ok=True)
    name = _slug(lesson.title)
    mp4, wav = out_dir / f"{name}.mp4", out_dir / f"{name}.wav"
    base, server = _server_url()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/film.html#draft-{token}")
            page.wait_for_function("window.__film?.ready || window.__filmError", timeout=120000)
            err = page.evaluate("window.__filmError")
            if err:
                raise ExportError(f"the film page failed: {err[:300]}")
            info = page.evaluate("({duration: __film.duration, beats: __film.beats, checks: __film.checks, events: __film.events})")
            duration = info["duration"]

            # 3. the soundtrack: each clip at its moment on the film's clock
            track = np.zeros(int((duration + 1) * RATE), dtype=np.float32)

            def place(key: str, at: float):
                s = voiced[key]["samples"]
                i = int(at * RATE)
                track[i : i + len(s)] += s[: max(0, len(track) - i)]

            cues = []
            for b in info["beats"]:
                key = f"{b['scene']}.{b['beat']}"
                place(key, b["start"])
                cues += _cues(b["narration"], b["start"], b["start"] + voiced[key]["duration"], voiced[key]["starts"])
            for si, c in (info["checks"] or {}).items():
                place(f"ask.{si}", c["start"] + 0.4)
                place(f"reveal.{si}", c["reveal_at"])
                cues += _cues(checks[int(si)]["ask"], c["start"] + 0.4, c["start"] + 0.4 + voiced[f"ask.{si}"]["duration"], [])
                cues += _cues(checks[int(si)]["reveal"], c["reveal_at"], c["reveal_at"] + voiced[f"reveal.{si}"]["duration"], [])
            if sound_effects:  # the player's sounds, on the same events
                _mix_sfx(track, info.get("events") or [], info["checks"] or {}, lesson.id)
            peak = float(np.abs(track).max() or 1)
            if peak > 0.98:
                track *= 0.98 / peak
            import soundfile as sf

            sf.write(str(wav), track, RATE, subtype="PCM_16")

            # 4. frames straight into the encoder
            frames = int(duration * FPS) + 1
            log(f"Rendering {frames} frames")
            enc = _encoder([exe, "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                            "-i", str(wav), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(mp4)])
            try:
                for f in range(frames):
                    page.evaluate(f"__film.seek({f / FPS})")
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
            browser.close()
    finally:
        draft.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
        if server is not None:
            server.should_exit = True

    # 5. captions and a description with chapters, for the upload
    cues.sort()
    (out_dir / f"{name}.srt").write_text(srt(cues), encoding="utf-8")
    scene_starts = [min((b["start"] for b in info["beats"] if b["scene"] == si), default=0) for si in range(len(video.scenes))]
    chap = chapters(lesson, scene_starts)
    desc = f"{lesson.title}\n\n{lesson.summary}\n" + (f"\nChapters\n{chap}\n" if chap else "")
    (out_dir / f"{name}.txt").write_text(desc, encoding="utf-8")
    log(f"Exported {mp4.name} ({duration / 60:.1f} min)")
    return {"mp4": str(mp4), "srt": str(out_dir / f"{name}.srt"), "description": str(out_dir / f"{name}.txt"),
            "duration": round(duration, 1), "voice": provider}


def unit_archive(plan_id: str) -> Path:
    return EXPORTS / "units" / f"{plan_id}.youtube.zip"


def export_unit_videos(plan, voice: str, gender: str, job: dict, theme: str = "night", sound_effects: bool = True,
                       voicestudio_voice: str = "") -> None:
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
                                voicestudio_voice=voicestudio_voice,
                                log=lambda msg: job.update(stage=f"{prefix} · {msg}"),
                                progress=lambda pct: job.update(pct=round((index * 100 + pct) / count)))
                for key in ("mp4", "srt", "description"):
                    path = Path(result[key])
                    bundle.write(path, f"{index + 1:02d}-{path.name}")
                    path.unlink()
        temporary.replace(archive)
