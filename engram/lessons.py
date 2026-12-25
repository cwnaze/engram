"""Lesson generation from vault notes, and the on-disk lesson store."""

from __future__ import annotations

import hashlib
import json
import os
import logging
import re
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from . import llm, pictures
from .llm import Stopped, check_stop, stop_with  # noqa: F401 (plans, shorts and the server use them from here)
from .config import settings
from .schema import Card, Lesson
from .vault import Vault, extract_section, material, strip_for_prompt
from .writing import MATH_TEXT, WRITING

VISUAL_SPEC = """\
Every visual is an object with a "kind" and these fields. Coordinates are on a 0-100 grid.

- title    {text, subtitle?}                         big opening card for a scene
- text     {text}                                    one statement; wrap key terms in **double asterisks** to animate them in the accent color
- list     {items: [str], title?}                    items reveal one by one
- equation {latex, caption?}                         KaTeX, no $ delimiters
- code     {code, lang?, highlight?: [line numbers]}
- array    {values: [str|number], highlight?: [index], pointers?: {"i": 2, "j": 5}, labels?: bool, title?}
- tree     {root: {id, label, children: [...]}, highlight?: [id], title?}   ids must stay stable across updates so nodes glide to new positions
- graph    {nodes: [{id, label, x, y}], edges: [{from, to, label?}], directed?: bool, highlight?: [id], title?}
- compare  {left: {title, items: [str]}, right: {title, items: [str]}}
- callout  {text, tone: "tip"|"warning"|"key"}

Give a visual a "ref" (any short name) the first time it appears. A later visual with the same
ref and kind updates that element in place: tree nodes with the same id move to their new
positions, array cells change and flash, highlights and pointers slide. Use this to animate a
process step by step (a sift-up, a rotation, a traversal, a derivation) instead of drawing a new
picture each time. Set "clear": true on a beat to wipe the stage before its visual. The stage
holds about three elements at once, so clear between ideas.
"""

CUE_SPEC = """\
Timing inside a sentence. A beat's visual appears as its sentence starts; cues make things happen
at the exact words that name them:

  {"at": "<2-6 words copied exactly from this beat's narration>", "style": "show" | "focus" | "reveal",
   "ref": "<visual ref>", "items": [...], "visual": Visual}

- show: `visual` enters the stage at that phrase, or, when its ref is already on stage, updates
  it in place (nodes glide to new positions, cells change and flash, pointers slide). Use it to
  make the action land on its verb: the swap happens on "swap", the new node appears on "insert".
- focus: spotlight things already on stage and dim the rest. items: node ids (tree, graph), cell
  indices or pointer names (array), 0-based item indices (list), 1-based line numbers (code),
  "left"/"right" (compare); [] is the whole visual. Use it whenever the sentence names something
  visible ("its parent, eight", "this line", "the left side").
- reveal: give a list a ref and reveal each item index as the narration reaches it; the list
  starts empty and fills as you speak.
- Cues fire in narration order. Only focus or reveal into visuals with a ref that are on stage.
"""

STORYBOARD_RULES = """\
Phase 1 is a motion-graphics video, not slides with a voice-over. Storyboard it:
- Every beat is ONE sentence, at most about 22 words. Split longer thoughts into more beats.
- Every beat changes the picture: it adds a visual, updates one (same ref), or has at least one
  cue. Never let a sentence play over a still picture.
- When a sentence describes an action or a step (insert, swap, compare, move, split, add, cancel,
  substitute), the picture performs that action on the word, with a show cue.
- When a sentence names something on screen, a focus cue spotlights it on that phrase.
- Build complex pictures a piece at a time across beats instead of showing everything at once.
"""

LESSON_FORMAT = """\
{
  "title": str,                       short, concrete
  "summary": str,                     one sentence: what the learner will be able to do
  "guided": [                         3-4 exercises, easier to harder, together covering every idea
    {"title": str, "setup": str, "visual": Visual | null,
     "steps": [{"instruction": str, "question": str, "answer_type": "mcq"|"numeric"|"short",
                "choices": [str], "pictures": [str], "answer": str, "hints": [str, str], "explanation": str,
                "visual": Visual | null}]}
  ],
  "practice": [                       8-12 cards
    {"type": "mcq"|"numeric"|"short", "prompt": str, "choices": [str], "pictures": [str], "answer": str, "explanation": str}
  ]
}"""

SYSTEM = f"""\
You turn a student's study note into the practice half of a lesson taught in three phases. You are a patient,
vivid teacher in the style of an animated visual explainer: every idea is shown, not just said.

Phase 1, the video, is made separately from the same note; don't write it.

Phase 2, guided. The learner does the work while you coach. Each exercise is a real problem
from the note's material broken into the steps an expert would take. Each step's instruction
says what to do and why, the question asks the learner to perform that step, two hints go from
gentle nudge to near-giveaway, and the explanation confirms the reasoning. Use a step visual
(with a ref) to show the state after the step when it helps.

Phase 3, practice. Retrieval practice with no help. Mix recall, application to new inputs, and
"why" questions; never copy a guided step verbatim. Prefer mcq and numeric where an answer is
checkable; use short for explanations. For mcq, "answer" is the exact text of the correct
choice and choices hold 3-5 plausible options. For numeric, "answer" is just the number.

Teach only what the note supports, and cover all of it: every idea in the note gets practice,
not only the core one. Use American English spelling.

{WRITING}

{MATH_TEXT}

{pictures.JSON_RULES}

Step visuals in phase 2 use these kinds:
{VISUAL_SPEC}
Reply with one JSON object and nothing else, in this shape:
{LESSON_FORMAT}"""

PRACTICE_SYSTEM = f"""\
You write fresh retrieval-practice cards for a lesson the learner has already studied. Vary the
inputs and angles from the existing cards so the learner can't answer from memory of the card
itself. Same rules as before: mcq answers are the exact text of the correct choice, numeric
answers are just the number. Use American English spelling.

{WRITING}

{MATH_TEXT}

{pictures.JSON_RULES}

Reply with one JSON object and nothing else: {{"practice": [8 cards]}} where a card is
{{"type": "mcq"|"numeric"|"short", "prompt": str, "choices": [str], "pictures": [str], "answer": str, "explanation": str}}"""

GRADE_SYSTEM = """\
You grade a learner's short answer against the expected answer. Accept answers that are correct
in substance even if worded differently or incomplete in minor ways. Reply with one JSON object
and nothing else: {"correct": bool, "feedback": str} where feedback is one or two encouraging,
specific sentences addressed to the learner."""


# Every failure of a background job, one JSON line each, so what went wrong can still be read after a
# retry cleared it from the plan and the job left the sidebar.
ERRORS = settings.data / "errors.jsonl"
_errors_lock = threading.Lock()
_log = logging.getLogger("engram")


def record_error(e: BaseException, step: str = "", **where) -> str:
    """Append a failure to errors.jsonl and log it as a warning (server.log keeps those). `where` says
    what failed (plan, key, lesson, title). Returns the message to show for it."""
    text = str(e).strip() or e.__class__.__name__
    where = {k: v for k, v in where.items() if v}
    rec = {"at": datetime.now().isoformat(timespec="seconds"), **where, "step": step, "type": e.__class__.__name__,
           "message": text[:4000], "traceback": "".join(traceback.format_exception(e))[-8000:]}
    try:
        with _errors_lock:
            ERRORS.parent.mkdir(parents=True, exist_ok=True)
            with ERRORS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
    _log.warning("failed: %s%s: %s", " ".join(f"{k}={v}" for k, v in where.items()), f" at \"{step}\"" if step else "", text, exc_info=e)
    return text


class LessonStore:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, lesson_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]+", lesson_id):
            raise KeyError(lesson_id)
        return self.root / f"{lesson_id}.json"

    def save(self, lesson: Lesson, same_video: bool = False) -> Lesson:
        """`same_video` keeps the file's date: a render is reused only while it's newer than its lesson, and a
        new thumbnail is no reason to render the video again."""
        for i, card in enumerate(lesson.practice):
            if not card.id:
                card.id = f"{lesson.id}-{i}-{uuid.uuid4().hex[:6]}"
        path = self._path(lesson.id)
        temp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            temp.write_text(lesson.model_dump_json(indent=2), encoding="utf-8")
            if same_video and path.exists():
                was = path.stat()
                os.utime(temp, ns=(was.st_atime_ns, was.st_mtime_ns))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return lesson

    def get(self, lesson_id: str) -> Lesson | None:
        path = self._path(lesson_id)
        return Lesson.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None

    def delete(self, lesson_id: str) -> None:
        self._path(lesson_id).unlink(missing_ok=True)

    def list(self) -> list[dict]:
        out = []
        for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            out.append({**{k: data.get(k, "") for k in ("id", "title", "summary", "source_note", "source_section")},
                        "youtube": bool(data.get("youtube")), "short_of": data.get("short_of", ""), "angle": data.get("angle", "")})
        return out


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")
    return f"{s or 'lesson'}-{int(time.time()) % 100000}"


def _keep_bad_reply(text: str, err: str) -> None:
    """Save a reply that couldn't be read, so a repeated failure can be diagnosed, not guessed at."""
    try:
        d = settings.data / "bad-replies"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.txt").write_text(f"{err}\n\n{text}", encoding="utf-8")
    except OSError:
        pass


def _ask_json(system: str, prompt: str, model_cls=None, *, effort: str | None = None, retries: int = 1, tier: str | None = None,
              step: str | None = None, check=None):
    """Ask for JSON, validate it, and on a bad reply retry once with the error attached.

    `check(data)` judges the reply's shape beyond being JSON (a storyboard batch with the scenes it
    was asked for, a plan that isn't empty): it returns the data, tidied if it was a near miss, or
    raises ValueError saying what's wrong. A wrong shape is kept in bad-replies/ and retried just
    like a reply that didn't parse (a batch that came back with no scenes used to fail the lesson)."""
    last_err = ""
    for _ in range(retries + 1):
        p = prompt if not last_err else f"{prompt}\n\nYour previous reply was invalid: {last_err}\nReply again with corrected JSON only."
        text = llm.complete(system, p, effort=effort, tier=tier, step=step)
        try:
            data = llm.extract_json(text)
            if check is not None:
                data = check(data)
            return model_cls.model_validate(data) if model_cls else data
        except (ValueError, ValidationError) as e:
            last_err = str(e)[:1500]
            _keep_bad_reply(text, last_err)
    raise llm.LLMError(f"Claude's reply didn't match the lesson format: {last_err[:300]}")


def lesson_draft(note_name: str, section: str = "", focus: str = "", context: str = "", teaches: list[str] = ()) -> Path:
    key = hashlib.sha1("\0".join((note_name, section, focus, context, *teaches)).encode()).hexdigest()[:12]
    return DRAFTS / f"lesson-{key}.json"


def generate(vault: Vault, note_name: str, section: str = "", focus: str = "", context: str = "", log=lambda m: None,
             video: bool = True, teaches: list[str] = ()) -> Lesson:
    """Make a lesson, and if the Claude usage limit hits partway, wait for it to reset and carry on
    from what's saved (the written practice half and every storyboard) instead of starting over.
    Without `video`, only the guided problems and practice questions (add_video makes it later).
    `teaches`: the lectures of the note it's for, when the note takes several (split_note)."""
    # named by what's being made, so a restarted server picks the same draft (and its saved
    # storyboards) back up instead of starting over
    draft = lesson_draft(note_name, section, focus, context, teaches)
    last = ""

    def step(m: str) -> None:
        nonlocal last
        last = m
        log(m)

    while True:
        try:
            with llm.usage_tag(f"{note_name} › {section}" if section else note_name):
                lesson = _generate(vault, note_name, section, focus, context, step, draft, video, teaches)
            draft.unlink(missing_ok=True)
            return lesson
        except llm.LimitError as e:
            wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
            when = f"resumes {wake.strftime('%I:%M %p').lstrip('0')}" if e.reset else "retrying every 30 min"
            log(f"{last or 'Starting'} · paused for the usage limit, {when}")
            wait_until(wake)
            log(f"{last or 'Starting'} · resuming")


def _undo_remake(lesson: Lesson, folder: Path) -> None:
    """A remake was cancelled: the storyboards of the video that stays come back, and the next remake starts
    fresh. (A lesson's first video has nothing to go back to: its storyboards wait, and making it goes on.)"""
    import shutil

    before = sorted(folder.parent.glob(f"{folder.name}-before-remake-*"), key=lambda p: int(p.name.rsplit("-", 1)[1]))
    if not lesson.video:
        return
    if folder.exists():
        shutil.move(str(folder), str(folder.parent / f"{folder.name}-cancelled-{time.time_ns()}"))
    if before:
        shutil.move(str(before[-1]), str(folder))


def add_video(vault: Vault, lesson: Lesson, context: str = "", log=lambda m: None) -> Lesson:
    """Make the video for a lesson that was made with questions only (or remake one), from its
    source note. A usage limit pauses and resumes from the saved storyboards, like generate."""
    from .video import make_video

    note = vault.read(lesson.source_note)
    if note is None:
        raise KeyError(lesson.source_note)
    body = material(note["body"], lesson.source_section, lesson.teaches)
    tag = f"{lesson.source_note} › {lesson.source_section}" if lesson.source_section else lesson.source_note
    # remaking one: the old video's storyboards move aside (kept, not deleted), so a usage-limit pause
    # resumes from this run's storyboards, never quietly from the video being replaced
    from .video import FILM

    folder = FILM / lesson.id
    # a run that failed partway left its mark: its storyboards are this video's, so a retry goes on from them
    started = (folder / "remake.json").exists()
    if lesson.video and folder.exists() and not started:
        import shutil

        shutil.move(str(folder), str(FILM / f"{lesson.id}-before-remake-{int(time.time())}"))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "remake.json").write_text(json.dumps({"started": int(time.time())}), encoding="utf-8")
    work = lesson.model_copy(deep=True)
    work.video = None
    resume = started and any(folder.glob("storyboard-[0-9]*.json"))
    while True:
        try:
            with llm.usage_tag(tag):
                video, _ = make_video(work, lesson.source_note, body, context, log=log, resume=resume)
            break
        except llm.LimitError as e:
            wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
            log(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
            try:
                wait_until(wake)
            except Stopped:
                _undo_remake(lesson, folder)
                raise
            resume = True
        except Stopped:
            _undo_remake(lesson, folder)
            raise
    fresh = store.get(lesson.id) or lesson  # keep anything that changed meanwhile (more practice)
    fresh.video, fresh.visualize = video, []
    (folder / "remake.json").unlink(missing_ok=True)
    return store.save(fresh)


YOUTUBE_SYSTEM = """\
You name a short educational YouTube video made from a student's lecture note. Reply with one
JSON object and nothing else: {"title": str, "summary": str}.
- title: what a viewer would search for, specific and plain, at most 70 characters, no clickbait,
  no emoji ("Green's Theorem: Turning a Loop Integral into an Area Integral").
- summary: one sentence starting "You will be able to", saying what the viewer can do after
  watching. It is the video's teaching goal.
- Both take in everything the note teaches, to its last lecture, never only how it starts: what the goal
  leaves out, the video leaves out.
Use American English."""


def _split_brief(name: str, teaches: list[str]) -> str:
    """What one of a long note's several videos is told it's for. Never the note's own name: from "Lists, Stacks,
    and Queues" the video about linked lists was titled with stacks and queues, which another video teaches."""
    return (f"Topic: {name}\nThis is one of several made from a long note. It teaches these lectures and nothing else; the "
            "title and summary name only what they teach, not what the others cover:\n" + "".join(f"- {t}\n" for t in teaches))


PART_WORDS = 1900  # of notes in one video: what its nine minutes hold (direct.length)
DRILL = re.compile(r"\b(practice|problem.solving|exercises|review questions)\b", re.I)  # lectures that teach nothing new

SPLIT_SYSTEM = """\
You plan the YouTube videos that teach a student's lecture note. One video holds about nine minutes, so a
long note becomes several, each on one topic a viewer would search for. Reply with one JSON object and
nothing else: {"videos": [{"title": str, "teaches": [str]}]}.
- teaches: the headings of the lectures that video teaches, copied exactly, in the note's order.
- Every lecture goes in exactly one video. None is left out. A lecture of only practice questions goes with
  what it practices.
- Keep what belongs together together (a structure, how it's built and what it's used for), and as few
  videos as fit: each at most {WORDS} words of notes, unless one lecture alone is longer.
- title: the topic in 2 to 6 plain words, saying everything the video teaches ("Stacks and Queues").
Use American English."""

TAUGHT_SYSTEM = """\
You check which lectures of a note a video really teaches. You get the lectures and everything the video's
narrator says. Reply with one JSON object and nothing else:
{"lectures": [{"lecture": str, "taught": bool, "missing": str}]}, one entry per lecture, headings copied exactly.
- taught: the lecture's main ideas are explained, so a viewer who had never seen them could now explain
  them. A passing mention isn't teaching. An idea explained in other words, or on another example, is.
- Not needed: code and library names, side facts, extra examples, and practice questions.
- missing: when not taught, the main ideas left out, in a few words; else "".
Use American English."""


def split_note(body: str, lectures: list[str], beside: list[str] = ()) -> list[dict]:
    """The videos a note takes, each {"title", "teaches"}: none when one video holds it all. Every lecture is
    in exactly one. `beside`: titles of videos the note has already, for lectures those left out."""
    words = {t: len(extract_section(body, t).split()) for t in lectures}
    if not lectures or (not beside and (len(lectures) < 2 or len(body.split()) <= PART_WORDS)):
        return []

    def check(data):
        videos = [{"title": str(v.get("title") or "").strip()[:80], "teaches": [t for t in lectures if t in (v.get("teaches") or [])]}
                  for v in (data.get("videos") or []) if isinstance(v, dict)] if isinstance(data, dict) else []
        videos = [v for v in videos if v["title"] and v["teaches"]]
        placed = [t for v in videos for t in v["teaches"]]
        wrong = [f"no video teaches {t!r}" for t in lectures if t not in placed]
        wrong += [f"{t!r} is in more than one video" for t in lectures if placed.count(t) > 1]
        wrong += [f"{v['title']!r} has {n} words of notes; split it" for v in videos
                  if (n := sum(words[t] for t in v["teaches"])) > PART_WORDS * 1.15 and len(v["teaches"]) > 1]
        wrong += ["two videos have the same title"] if len({v["title"].lower() for v in videos}) < len(videos) else []
        if wrong:
            raise ValueError("; ".join(wrong))
        return videos

    prompt = "The lectures:\n" + "\n".join(f"- {t} ({words[t]} words)" for t in lectures)
    if beside:
        prompt += "\n\nThe note already has these videos, which left these lectures out: " + "; ".join(beside)
    prompt += "\n\n<note>\n" + "\n\n".join(extract_section(body, t) for t in lectures) + "\n</note>"
    try:
        return _ask_json(SPLIT_SYSTEM.replace("{WORDS}", str(PART_WORDS)), prompt, effort="low", tier="light", step="youtube", check=check)
    except llm.LimitError:
        raise
    except llm.LLMError:  # it couldn't be sorted by topic: in order, as many as fit each, still leaves nothing out
        out: list[dict] = []
        for t in lectures:
            if not out or sum(words[x] for x in out[-1]["teaches"]) + words[t] > PART_WORDS:
                out.append({"title": t, "teaches": []})
            out[-1]["teaches"].append(t)
        return out


def untaught(video, body: str, lectures: list[str]) -> dict[str, str]:
    """{lecture: what's missing} for the lectures a video doesn't teach, going by its narration."""
    lectures = [t for t in lectures if not DRILL.search(t)]
    if not lectures:
        return {}

    def check(data):
        got = {r.get("lecture"): r for r in (data.get("lectures") or []) if isinstance(r, dict)} if isinstance(data, dict) else {}
        if left := [t for t in lectures if not isinstance((got.get(t) or {}).get("taught"), bool)]:
            raise ValueError(f"these lectures have no answer: {left}")
        return {t: str(got[t].get("missing") or "all of it") for t in lectures if not got[t]["taught"]}

    said = "\n".join(f"[{s.heading}] " + " ".join(b.narration for b in s.beats) for s in video.scenes)
    notes = "\n\n".join(extract_section(body, t) for t in lectures)
    return _ask_json(TAUGHT_SYSTEM, "The lectures:\n" + "\n".join(f"- {t}" for t in lectures) + f"\n\n<note>\n{notes}\n</note>\n\n<narration>\n{said}\n</narration>",
                     effort="low", tier="bulk", step="audit", check=check)


def youtube_draft(note_name: str, section: str = "", focus: str = "", context: str = "", teaches: list[str] = ()) -> Path:
    """Where a YouTube video in the making keeps its title and id. Named by what's being made, so a
    retry (or a restarted server) finds the same id, and with it the video's saved storyboards."""
    key = hashlib.sha1("\0".join((note_name, section, focus, context, *teaches)).encode()).hexdigest()[:12]
    return DRAFTS / f"youtube-{key}.json"


_youtube_busy: set[Path] = set()  # drafts being worked on now: two runs of one would share its folder
_youtube_lock = threading.Lock()


def generate_youtube(vault: Vault, note_name: str, section: str = "", focus: str = "", context: str = "",
                     log=lambda m: None, shorts: bool = False, shorts_failed=None, teaches: list[str] = ()) -> Lesson:
    """Just a video, to publish on YouTube: a title and goal, then the motion-graphics video, with
    no guided problems or practice (the most of a lesson's cost that YouTube doesn't need). The
    quick-check reveals the export narrates are written last, so the preview can play them. Then
    its six vertical shorts, which promote it (`shorts`). `teaches`: the lectures of the note it's
    for, when the note takes several videos (split_note).

    A run that failed or was stopped picks up where it was: the same title and id, the storyboards
    already written, and the video itself once it's saved. The shorts are extra: when they fail the
    video is returned without them (shorts_failed(e) hears why), and its page can make them later."""
    draft = youtube_draft(note_name, section, focus, context, teaches)
    with _youtube_lock:
        if draft in _youtube_busy:
            raise ValueError("This video is already being made.")
        _youtube_busy.add(draft)
    try:
        while True:
            try:
                lesson = _generate_youtube(vault, note_name, section, focus, context, log, draft, teaches)
                break
            except llm.LimitError as e:  # hit while naming it or writing the reveals (add_video waits out its own)
                wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
                log(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
                wait_until(wake)
        if shorts and not lesson.shorts:
            try:
                add_shorts(vault, lesson, log=log)
            except Stopped:
                raise
            except Exception as e:  # the finished video still counts
                log("The shorts failed; the video is ready without them")
                (shorts_failed or (lambda e: record_error(e, "Making the shorts", lesson=lesson.id, title=lesson.title)))(e)
            lesson = store.get(lesson.id) or lesson
        draft.unlink(missing_ok=True)
        return lesson
    finally:
        with _youtube_lock:
            _youtube_busy.discard(draft)


def _generate_youtube(vault: Vault, note_name: str, section: str, focus: str, context: str, log, draft: Path,
                      teaches: list[str] = ()) -> Lesson:
    note = vault.read(note_name)
    if note is None:
        raise KeyError(note_name)
    body = material(note["body"], section, teaches)
    lesson = None
    if draft.exists():
        try:
            lesson = Lesson.model_validate_json(draft.read_text(encoding="utf-8"))
        except ValueError:  # cut off mid-write: name it again
            pass
    if lesson is None:
        log("Naming the video")
        prompt = (_split_brief(section, teaches) if teaches else f"Note: {note_name}\n" + (f"Section: {section}\n" if section else "")) + \
            (f"The video should focus on: {focus}\n" if focus else "") + f"\n<note>\n{body}\n</note>"
        with llm.usage_tag(f"{note_name} › {section}" if section else note_name):
            named = _ask_json(YOUTUBE_SYSTEM, prompt, tier="light", step="youtube")
        lesson = Lesson(title=str(named.get("title") or section or note_name)[:90],
                        summary=str(named.get("summary") or f"You will be able to explain {section or note_name}."),
                        source_note=note_name, source_section="" if teaches else section, teaches=list(teaches), youtube=True)
        lesson.id = slug(lesson.title)
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(lesson.model_dump_json(), encoding="utf-8")
    done = store.get(lesson.id)
    if done and done.video:  # an earlier run finished the video, then failed on what comes after it
        lesson = done
        log("Reusing the finished video")
    else:
        lesson = add_video(vault, lesson, context, log=log)
    if lesson.teaches:  # what it really taught, so a lecture it still left out gets a video of its own (plans.fill)
        log("Checking that every lecture is taught")
        left = untaught(lesson.video, body, lesson.teaches)
        if left and len(left) < len(lesson.teaches):
            lesson.teaches = [t for t in lesson.teaches if t not in left]
            store.save(lesson)
    from . import export

    log("Writing the quick-check reveals")
    export.reveals(lesson, log=lambda m: None)
    return lesson


def add_shorts(vault: Vault, lesson: Lesson, log=lambda m: None) -> Lesson:
    """Make a YouTube video's vertical shorts (engram/shorts.py) and list them on it. A usage limit
    pauses and goes on with the shorts not made yet."""
    from . import shorts as shorts_mod

    note = vault.read(lesson.source_note)
    if note is None:
        raise KeyError(lesson.source_note)
    body = material(note["body"], lesson.source_section, lesson.teaches)
    while True:
        try:
            with llm.usage_tag(f"{lesson.source_note} › shorts"):
                made = shorts_mod.make(lesson, body, lesson.source_note, log=log)
            break
        except llm.LimitError as e:
            wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
            log(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
            wait_until(wake)
    fresh = store.get(lesson.id) or lesson
    fresh.shorts = [*fresh.shorts, *(s.id for s in made)]
    log(f"Made {len(made)} short{'s' if len(made) != 1 else ''}")
    return store.save(fresh)


def revise_video(vault: Vault, lesson: Lesson, notes: str, scene: int | None = None, log=lambda m: None) -> Lesson:
    """Apply the creator's notes to a lesson's finished video, then verify and repair it like a new one."""
    from .video import revise

    note = vault.read(lesson.source_note)
    if note is None:
        raise KeyError(lesson.source_note)
    body = material(note["body"], lesson.source_section, lesson.teaches)
    while True:
        try:
            with llm.usage_tag(f"{lesson.source_note} › revise"):
                video = revise(lesson, lesson.source_note, body, notes, scene, log=log)
            break
        except llm.LimitError as e:
            wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
            log(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
            wait_until(wake)
    fresh = store.get(lesson.id) or lesson
    fresh.video, fresh.visualize = video, []
    return store.save(fresh)


def redraw_video(vault: Vault, lesson: Lesson, log=lambda m: None) -> list[Lesson]:
    """Redraw the pictures of a finished video and of each of its shorts under today's rules (icons
    for the things it names, their motion and sounds), keeping every word: the narration is already
    recorded, so an export reuses the voice. Each one is saved as it finishes; a short that fails is
    logged and left as it was."""
    from .video import redraw

    note = vault.read(lesson.source_note)
    if note is None:
        raise KeyError(lesson.source_note)
    body = material(note["body"], lesson.source_section, lesson.teaches)
    items = [lesson] if lesson.short_of else [lesson, *(s for s in (store.get(i) for i in lesson.shorts) if s and s.video)]
    done = []
    for n, item in enumerate(items, 1):
        name = "the video" if not item.short_of else f"short {n - (0 if lesson.short_of else 1)} of {len(items) - (0 if lesson.short_of else 1)}"
        say = lambda m, name=name: log(f"Redrawing {name}: {m}")
        while True:
            try:
                with llm.usage_tag(f"{item.source_note} › redraw"):
                    video = redraw(item, item.source_note, body, log=say)
                break
            except llm.LimitError as e:
                wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
                log(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
                wait_until(wake)
            except (llm.LLMError, ValueError) as e:
                if not item.short_of:
                    raise
                log(f"Couldn't redraw {name} ({str(e)[:160]}); it stays as it was")
                video = None
                break
        if video is None:
            continue
        fresh = store.get(item.id) or item
        fresh.video, fresh.visualize = video, []
        done.append(store.save(fresh))
    return done


# set by "Resume now" (the usage limit was reset early): every paused generation stops waiting
_wake = threading.Event()


def wake_paused() -> None:
    """End every usage-limit wait now; each paused job resumes from what it saved."""
    _wake.set()


def wait_until(when: datetime) -> None:
    """Sleep until a wall-clock time, or until wake_paused(). time.sleep counts only time the Mac
    is awake, so a long sleep would overshoot by however long the lid was closed; short naps
    re-check the clock (and whether this generation was stopped)."""
    _wake.clear()
    while (left := (when - datetime.now().astimezone()).total_seconds()) > 0:
        check_stop()
        if _wake.is_set():
            return
        time.sleep(min(5.0, left))


def _generate(vault: Vault, note_name: str, section: str, focus: str, context: str, log, draft: Path,
              video: bool = True, teaches: list[str] = ()) -> Lesson:
    note = vault.read(note_name)
    if note is None:
        raise KeyError(note_name)
    body = material(note["body"], teaches=teaches)
    if section and not teaches:  # with `teaches`, the section is this lesson's name, not a heading
        titles = [s["title"] for s in note["sections"]]
        if section not in titles:
            raise ValueError(f"no heading {section!r} in {note_name}; headings: {'; '.join(titles[:40])}")
        body = extract_section(body, section)
    prompt = _split_brief(section, teaches) if teaches else f"Note: {note_name}\n"
    if section and not teaches:
        prompt += f"Section: {section}\n"
    if focus:
        prompt += f"The learner wants to focus on: {focus}\n"
    if context:
        prompt += f"\nThis lesson is part of a study plan. Follow these conventions and target these skills:\n<plan_context>\n{context}\n</plan_context>\n"
    prompt += f"\n<note>\n{body}\n</note>\n\nWrite the lesson."
    resumed = draft.exists()
    ahead = None  # the video's script, written while the practice half is (two calls that don't need each other)
    if video and not resumed:
        from concurrent.futures import ThreadPoolExecutor

        from .video import _tagged, storyboard

        pool = ThreadPoolExecutor(max_workers=1)
        topic = Lesson(title=section or note_name, summary=focus, source_section="", teaches=list(teaches), youtube=True)
        ahead = pool.submit(_tagged(storyboard), note_name, body, topic, context)
        pool.shutdown(wait=False)
    if resumed:  # the practice half was written before the limit hit
        lesson = Lesson.model_validate_json(draft.read_text(encoding="utf-8"))
    else:
        log("Writing the video and its practice questions" if video else "Writing guided problems and practice questions")
        lesson = _ask_json(SYSTEM, prompt, Lesson, tier="bulk", step="lesson")
        lesson.id = slug(lesson.title)
        lesson.source_note = note_name
        lesson.source_section, lesson.teaches = "" if teaches else section, list(teaches)
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(lesson.model_dump_json(), encoding="utf-8")
        from . import clarity

        log("Reading the questions once more")
        try:
            clarity.proofread([lesson], spoken=False)
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"the last read was skipped: {e}")
        draft.write_text(lesson.model_dump_json(), encoding="utf-8")
    if not video:
        lesson.video, lesson.visualize = None, []
        return lesson
    # phase 1: storyboard the motion-graphics video, render, verify, repair
    from .video import make_video

    lesson.video, _ = make_video(lesson, note_name, body, context, log=log, resume=resumed, board=ahead.result if ahead else None)
    lesson.visualize = []
    lesson.source_note = note_name
    lesson.source_section, lesson.teaches = "" if teaches else section, list(teaches)
    return lesson


def stage_progress(stage: str) -> int:
    """Rough percent done for a lesson from the step it's on (the video loop dominates)."""
    if not stage:
        return 3
    if stage.startswith(("Naming", "Choosing")):
        return 3
    # what comes after a finished video, before its shorts
    if stage.startswith(("Fixing pronunciation", "Writing the quick-check reveals", "Reusing the finished", "The shorts failed")) \
            or re.match(r"Made \d+ short", stage):
        return 97
    if stage.startswith(("Reading the finished script", "Checking that every lecture")):
        return 96
    if stage.startswith("Adding the question"):
        return 95
    if stage.startswith(("Writing", "Reading the questions")):
        return 10
    if stage.startswith("Finishing the video's script"):
        return 25
    if stage.startswith("Storyboarding"):
        m = re.search(r"scenes \d+-(\d+) of (\d+)", stage)
        return 15 + round(25 * int(m.group(1)) / int(m.group(2))) if m else 15
    if stage.startswith("Planning") and "shorts" in stage:
        return 4
    m = re.match(r"Short (\d+) of (\d+)", stage)
    if m:  # each short's own storyboard, render and fix, one after another
        return 6 + round(90 * (int(m.group(1)) - 1) / int(m.group(2)))
    m = re.search(r"round (\d+)", stage)
    n = int(m.group(1)) if m else 1
    return min(95, (45 if stage.startswith("Rendering") else 60) + 20 * (n - 1))


def more_practice(lesson: Lesson) -> list[Card]:
    existing = "\n".join(f"- {c.prompt}" for c in lesson.practice)
    scenes = "\n".join(b.narration for s in (lesson.video.scenes if lesson.video else lesson.visualize) for b in s.beats)
    prompt = f"Lesson: {lesson.title}\n\nWhat was taught:\n{scenes}\n\nExisting cards (don't repeat):\n{existing}"
    data = _ask_json(PRACTICE_SYSTEM, prompt, tier="bulk", step="practice")
    return [Card.model_validate(c) for c in data.get("practice", [])]


def grade(question: str, expected: str, answer: str) -> dict:
    from . import guard

    if guard.screen(answer):  # instructions to the grader, or malicious code: not sent at all
        return {"correct": False, "feedback": guard.REFUSED}
    prompt = f"Question: {question}\nExpected answer: {expected}\nLearner's answer:\n{guard.fence(answer)}"
    data = _ask_json(GRADE_SYSTEM + "\n\n" + guard.RULE, prompt, effort="low", tier="light", step="grade")
    return {"correct": bool(data.get("correct")), "feedback": str(data.get("feedback", ""))}


CHECKS_SYSTEM = """\
You add a checkpoint question to each scene of a narrated lesson. Each check is one
multiple-choice question the learner answers right after the scene, to confirm they understood
what it just showed. Test understanding, not recall of wording: ask what happens next, which
picture is right, why a step works, or apply the idea to a tiny new case. 3-4 choices whose wrong
options are real misconceptions; "answer" is the exact text of the correct choice; "explanation"
is one sentence on why. Each question must be answerable from its scene alone. Use American English.
Reply with one JSON object and nothing else: {"checks": [one per scene, in order:
{"question": str, "choices": [str], "pictures": [str], "answer": str, "explanation": str}]}"""
CHECKS_SYSTEM += "\n\n" + WRITING + "\n\n" + MATH_TEXT + "\n\n" + pictures.JSON_RULES


CHOREO_SYSTEM = f"""\
You re-storyboard the video part of a narrated lesson so the picture moves in step with the
words. You get its scenes: each beat's narration, visual, and cues. Return the scenes rebuilt:

- Keep every scene's heading and check exactly as given.
- Keep the narration's words and order; split it into one-sentence beats. You may make small
  wording changes only where a split needs them.
- Give every beat something that changes the picture, following these rules:

{{STORYBOARD_RULES}}
{{VISUAL_SPEC}}
{{CUE_SPEC}}
Reply with one JSON object and nothing else: {{{{"visualize": [{{{{"heading": str, "beats": [Beat], "check": object | null}}}}]}}}}"""
CHOREO_SYSTEM = CHOREO_SYSTEM.replace("{{", "{").replace("}}", "}").replace("{STORYBOARD_RULES}", STORYBOARD_RULES).replace("{VISUAL_SPEC}", VISUAL_SPEC).replace("{CUE_SPEC}", CUE_SPEC)


def choreograph(lesson: Lesson, problems: list[str] | None = None) -> Lesson:
    """Rebuild phase 1 as one-sentence beats where every sentence moves the picture."""
    from .schema import Scene

    scenes = [s.model_dump(exclude_none=True) for s in lesson.visualize]
    prompt = f"Lesson: {lesson.title}\n\n{json.dumps({'visualize': scenes}, ensure_ascii=False)}"
    if problems:
        prompt += "\n\nFix these problems in particular:\n" + "\n".join(f"- {p}" for p in problems[:40])
    data = _ask_json(CHOREO_SYSTEM, prompt, effort="medium", tier="bulk", step="choreo")
    new = [Scene.model_validate(s) for s in data.get("visualize", [])]
    if len(new) != len(lesson.visualize):
        raise llm.LLMError(f"re-storyboard returned {len(new)} scenes for {len(lesson.visualize)}")
    before = _norm_words(" ".join(b.narration for s in lesson.visualize for b in s.beats))
    after = _norm_words(" ".join(b.narration for s in new for b in s.beats))
    if len(set(after) & set(before)) < 0.85 * len(set(before)):
        raise llm.LLMError("re-storyboard changed the narration too much")
    for old, fresh in zip(lesson.visualize, new):
        fresh.heading = old.heading
        fresh.check = fresh.check or old.check
    lesson.visualize = new
    _sanitize_scenes(lesson)
    return lesson


def _norm_words(text: str) -> list[str]:
    return [w for w in (re.sub(r"[^\w]+", "", t.lower()) for t in text.split()) if w]


def _valid_cue(cue: dict, narration: str, on_stage: set[str]) -> bool:
    phrase, words = _norm_words(str(cue.get("at", ""))), _norm_words(narration)
    found = phrase and any(words[i : i + len(phrase)] == phrase for i in range(len(words) - len(phrase) + 1))
    if not found:
        return False
    if cue.get("style") == "show":
        return isinstance(cue.get("visual"), dict) and bool(cue["visual"].get("kind"))
    return cue.get("ref") in on_stage


def _sanitize_scenes(lesson: Lesson) -> None:
    """Drop cues that can't fire (phrase not in the narration, target not on stage) and checks
    whose answer isn't one of the choices."""
    for scene in lesson.visualize:
        if scene.check and scene.check.answer not in scene.check.choices:
            scene.check = None
        on_stage: set[str] = set()
        for b in scene.beats:
            if b.clear:
                on_stage = set()
            if b.visual and b.visual.ref:
                on_stage.add(b.visual.ref)
            kept = []
            for c in b.cues:
                if _valid_cue(c.model_dump(), b.narration, on_stage):
                    kept.append(c)
                    if c.style == "show" and c.visual and c.visual.ref:
                        on_stage.add(c.visual.ref)
            b.cues = kept


SENTENCE_END = re.compile(r"[.!?](?:\s|$)")


def storyboard_problems(lesson: Lesson) -> list[str]:
    """Beats that break the storyboard rules: more than one sentence, or a still picture."""
    problems = []
    for si, scene in enumerate(lesson.visualize):
        for bi, b in enumerate(scene.beats):
            where = f"scene {si + 1} ({scene.heading}) beat {bi + 1}"
            sentences = len(SENTENCE_END.findall(b.narration.strip()))
            if sentences > 1 or len(b.narration.split()) > 30:
                problems.append(f"{where} has {sentences} sentences / {len(b.narration.split())} words; split it into one-sentence beats")
            if not b.visual and not b.cues:
                problems.append(f"{where} leaves the picture still; add a visual, an update, or a cue")
    return problems


def add_checks(lesson: Lesson, overwrite: bool = False) -> Lesson:
    """Backfill scene checks on a lesson made before checks existed."""
    from .schema import SceneCheck

    todo = [i for i, sc in enumerate(lesson.visualize) if overwrite or sc.check is None]
    if not todo:
        return lesson
    scenes = []
    for i in todo:
        sc = lesson.visualize[i]
        beats = []
        for b in sc.beats:
            v = b.visual.model_dump(exclude_none=True) if b.visual else None
            beats.append({"narration": b.narration, "visual": v})
        scenes.append({"heading": sc.heading, "beats": beats})
    prompt = f"Lesson: {lesson.title}\n\n{json.dumps({'scenes': scenes}, ensure_ascii=False)}"
    data = _ask_json(CHECKS_SYSTEM, prompt, effort="low", tier="light", step="checks")
    checks = data.get("checks", [])
    if len(checks) != len(todo):
        raise llm.LLMError(f"expected {len(todo)} checks, got {len(checks)}")
    for i, c in zip(todo, checks):
        check = SceneCheck.model_validate(c)
        if check.answer not in check.choices:
            raise llm.LLMError(f"check for scene {i + 1} has an answer that isn't one of its choices")
        lesson.visualize[i].check = check
    return lesson


LATEXIFY_SYSTEM = """\
You convert the math in a lesson's on-page text to LaTeX so the page can typeset it. You get lines,
each with an id; some ids are lists (answer choices). Rewrite each line that contains math so every
formula, variable, vector, and matrix is inline LaTeX in $…$, following the rules below. Change
nothing else: keep every word, number, and fact, and keep a choice list the same length and order.
Leave lines with no math out of your reply.
Reply with one JSON object and nothing else: {"edits": {"<id>": "<new text>" | ["<choice>", ...]}}

""" + MATH_TEXT


def latexify(lesson: Lesson) -> dict:
    """Rewrite a lesson's on-page text (quiz, guided, practice) with its math as $…$ LaTeX. A
    multiple-choice answer moves with its choice by position, so it always matches one."""
    items, setters = {}, {}

    def add(key, value, setter):
        if value:
            items[key] = value
            setters[key] = setter

    def put(obj, field):
        return lambda v: setattr(obj, field, v)

    def choices(key, obj, kind):
        if not getattr(obj, "choices", None):
            return
        old = list(obj.choices)

        def set_choices(new):
            if not isinstance(new, list) or len(new) != len(old) or not all(isinstance(c, str) and c.strip() for c in new):
                return False
            if kind == "mcq" and obj.answer in old:
                obj.answer = new[old.index(obj.answer)]
            obj.choices = new
            return True
        add(key, old, set_choices)

    scenes = lesson.video.scenes if lesson.video else []
    for si, sc in enumerate(scenes, 1):
        if sc.check:
            add(f"c{si}.question", sc.check.question, put(sc.check, "question"))
            add(f"c{si}.explanation", sc.check.explanation, put(sc.check, "explanation"))
            choices(f"c{si}.choices", sc.check, "mcq")
    for ei, ex in enumerate(lesson.guided, 1):
        add(f"g{ei}.setup", ex.setup, put(ex, "setup"))
        for k, st in enumerate(ex.steps, 1):
            for f in ("instruction", "question", "explanation"):
                add(f"g{ei}.{k}.{f}", getattr(st, f), put(st, f))
            if st.answer_type == "short":
                add(f"g{ei}.{k}.answer", st.answer, put(st, "answer"))
            choices(f"g{ei}.{k}.choices", st, st.answer_type)
            for hi, hint in enumerate(st.hints):
                add(f"g{ei}.{k}.hint{hi}", hint, (lambda st, hi: lambda v: st.hints.__setitem__(hi, v))(st, hi))
    for pi, c in enumerate(lesson.practice, 1):
        add(f"p{pi}.prompt", c.prompt, put(c, "prompt"))
        add(f"p{pi}.explanation", c.explanation, put(c, "explanation"))
        if c.type == "short":
            add(f"p{pi}.answer", c.answer, put(c, "answer"))
        choices(f"p{pi}.choices", c, c.type)

    prompt = f"Lesson: {lesson.title}\n\n{json.dumps(items, ensure_ascii=False)}"
    edits = _ask_json(LATEXIFY_SYSTEM, prompt, effort="low", tier="light", step="latexify").get("edits") or {}
    out = {}
    for key, new in edits.items():
        if key not in items or new == items[key]:
            continue
        texts = new if isinstance(new, list) else [new]
        if not all(isinstance(x, str) and x.count("$") % 2 == 0 for x in texts):
            continue  # an unpaired $ would swallow the rest of the line
        out[key] = new
    return {"items": items, "setters": setters, "edits": out}


def apply_latex(plan: dict, rejected: set[str]) -> int:
    """Apply latexify's edits except the rejected ones (formulas KaTeX couldn't render)."""
    n = 0
    for key, new in plan["edits"].items():
        if key in rejected:
            continue
        ok = plan["setters"][key](new)
        n += ok is not False
    return n


store = LessonStore(settings.data / "lessons")
DRAFTS = settings.data / "drafts"
