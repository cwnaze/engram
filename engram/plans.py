"""Study plans (lessons + scheduled sessions toward an exam or topic) and practice exams.

A plan's sessions carry their own start times, but when the secretary's calendar has an event
linking to a session (its description holds the session's deep link), the event's time wins.
"""

from __future__ import annotations

import json
import os
import re
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import guard
from . import lessons as lessons_mod
from . import narration
from . import pictures
from . import secretary
from .config import settings
from .schema import Exam, Lesson, Plan, PlanLesson
from .srs import srs
from .vault import Vault
from .writing import MATH_TEXT, WRITING

PLANS = settings.data / "plans"
EXAMS = settings.data / "exams"
BASE_URL = f"http://{settings.host}:{settings.port}"


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return f"{s or 'plan'}-{int(time.time()) % 100000}"


def _check_id(i: str) -> str:
    if not re.fullmatch(r"[a-z0-9-]+", i or ""):
        raise KeyError(i)
    return i


def _write(path: Path, model: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(model.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(path)


@contextmanager
def _locked(name: str):
    """Cross-process lock, so the CLI and the server can both update a plan."""
    PLANS.mkdir(parents=True, exist_ok=True)
    with open(PLANS / f".{name}.lock", "w") as fh:
        _lock(fh)
        try:
            yield
        finally:
            _unlock(fh)


if os.name == "nt":
    import msvcrt

    def _lock(fh) -> None:
        # msvcrt has no blocking exclusive lock that waits forever, so poll the 1-byte region.
        fh.seek(0)
        while True:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.05)

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fh) -> None:
        fcntl.flock(fh, fcntl.LOCK_EX)

    def _unlock(fh) -> None:
        fcntl.flock(fh, fcntl.LOCK_UN)


# ---------------------------------------------------------------- time


def tz() -> ZoneInfo:
    s = secretary.settings()
    try:
        return ZoneInfo((s or {}).get("timezone") or "")
    except Exception:
        return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz())


def now() -> datetime:
    return datetime.now(tz())


# ---------------------------------------------------------------- store


def get(plan_id: str) -> Plan | None:
    path = PLANS / f"{_check_id(plan_id)}.json"
    return Plan.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


def all_plans() -> list[Plan]:
    out = []
    for path in sorted(PLANS.glob("*.json")):
        try:
            out.append(Plan.model_validate_json(path.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


@contextmanager
def editing(plan_id: str):
    with _locked(plan_id):
        plan = get(plan_id)
        if plan is None:
            raise KeyError(plan_id)
        yield plan
        _write(PLANS / f"{plan.id}.json", plan)


def delete(plan_id: str) -> None:
    (PLANS / f"{_check_id(plan_id)}.json").unlink(missing_ok=True)


def link(plan_id: str, session_id: str) -> str:
    return f"{BASE_URL}/#/session/{plan_id}/{session_id}"


def create(plan: Plan) -> Plan:
    """Assign ids and save. Lesson keys default to l1, l2…; sessions to s1, s2…."""
    plan.id = plan.id or _slug(plan.title)
    _check_id(plan.id)
    plan.created = plan.created or datetime.now().isoformat(timespec="seconds")
    for i, lesson in enumerate(plan.lessons, 1):
        lesson.key = lesson.key or f"l{i}"
    for i, session in enumerate(plan.sessions, 1):
        session.id = session.id or f"s{i}"
    keys = {l.key for l in plan.lessons}
    for session in plan.sessions:
        missing = [k for k in session.lessons if k not in keys]
        if missing:
            raise ValueError(f"session {session.id} refers to unknown lessons {missing}")
    if (PLANS / f"{plan.id}.json").exists():
        raise ValueError(f"plan {plan.id} already exists")
    _write(PLANS / f"{plan.id}.json", plan)
    return plan


# ---------------------------------------------------------------- schedule resolution


def _exam_minutes(exam_id: str) -> int:
    try:
        path = EXAMS / f"{_check_id(exam_id)}.json"
        return _minutes_in(str(path), path.stat().st_mtime_ns)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


@lru_cache(maxsize=256)
def _minutes_in(path: str, _changed: int) -> int:
    return int(json.loads(Path(path).read_text(encoding="utf-8")).get("minutes") or 0)


def resolve(plan: Plan) -> dict:
    """The plan with every session's effective time, status, and lesson progress filled in."""
    events = secretary.session_events()
    uids = secretary.by_uid() if any(s.calendar_uid for s in plan.sessions) else {}
    done = srs.sessions_done(plan.id)
    progress = srs.progress()
    current = now()
    today = current.date()
    lesson_by_key = {l.key: l for l in plan.lessons}
    sessions = []
    for s in plan.sessions:
        ev = events.get((plan.id, s.id)) or uids.get(s.calendar_uid)
        # a unit's test is as long as the test that was written, not the guess made before it was
        minutes = (_exam_minutes(s.exam_id) if plan.kind == "unit" and s.exam_id else 0) or s.minutes
        if ev:
            start, end, source = ev.start, ev.end, "calendar"
        else:
            start = parse_time(s.start)
            end = start + timedelta(minutes=minutes) if start else None
            source = "plan" if start else "none"
        if s.id in done:
            status = "done"
        elif start is None:
            status = "unscheduled"
        elif start.date() == today:
            status = "today"
        elif end and end < current:
            status = "overdue"
        else:
            status = "upcoming"
        sessions.append({
            **s.model_dump(),
            "minutes": minutes,
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
            "source": source,
            "status": status,
            "done_at": done.get(s.id),
            "url": link(plan.id, s.id),
        })
    sessions.sort(key=lambda x: (x["start"] is None, x["start"] or ""))
    lessons = []
    elsewhere = _live_elsewhere(plan.id)  # stages of a generation running in another process (the CLI)
    stages = lesson_stages(plan.id)
    building = plan.id in BUILDING or bool(elsewhere) or any(p == plan.id for p, _ in ACTIVE)
    for l in plan.lessons:
        stage = stages.get(l.key, "")
        lessons.append({**l.model_dump(), "done": progress.get(l.lesson_id, []) if l.lesson_id else [],
                        "has_video": _has_video(l.lesson_id) if l.lesson_id else make_of(plan, l) != "questions",
                        "make": make_of(plan, l),
                        "stage": stage,
                        "progress": lesson_progress(plan, l, stage) if l.status == "generating" else 0})
    exam_date = parse_time(plan.exam.date) if plan.exam and plan.exam.date else None
    return {
        **plan.model_dump(),
        "sessions": sessions,
        "lessons": lessons,
        "exam_days": (exam_date.date() - today).days if exam_date else None,
        "cards": srs.plan_card_stats(plan.id),
        "secretary": bool(events) or secretary.status().get("connected", False),
        "building": building,
        # percent of the lessons being made now (the same number as the job's in /api/jobs)
        "progress": build_progress(plan) if building else None,
        # its `progress` is the current lesson's; `overall` is the whole run's, as in /api/jobs
        "regen": {**regen, "overall": regen_progress(plan.id)} if (regen := REGEN.get(plan.id)) else None,
        "lesson_index": {k: v.lesson_id for k, v in lesson_by_key.items()},
    }


def summary(plan: Plan) -> dict:
    r = resolve(plan)
    nxt = next((s for s in r["sessions"] if s["status"] in ("today", "overdue", "upcoming")), None)
    return {
        "id": plan.id, "title": plan.title, "course": plan.course, "kind": plan.kind,
        "exam": plan.exam.model_dump() if plan.exam else None, "exam_days": r["exam_days"],
        "sessions": len(r["sessions"]), "done": sum(s["status"] == "done" for s in r["sessions"]),
        "overdue": sum(s["status"] == "overdue" for s in r["sessions"]),
        "next": nxt, "cards": r["cards"],
        "lessons_ready": sum(l.status == "ready" for l in plan.lessons), "lessons_total": len(plan.lessons),
    }


def close_finished_sessions(lesson_id: str | None = None) -> list[tuple[str, str]]:
    """Mark done every learn session whose lessons have all their phases done: video, guided and
    practice in a unit; video and guided in an exam plan (its practice is the reps sessions).
    Only sessions covering `lesson_id` are checked, or all of them without one. Returns the
    (plan id, session id) pairs it closed."""
    progress = srs.progress()
    closed = []
    for plan in all_plans():
        phases = ("visualize", "guided", "practice") if plan.kind == "unit" else ("visualize", "guided")
        ids = {l.key: l.lesson_id for l in plan.lessons}
        done = srs.sessions_done(plan.id)
        for s in plan.sessions:
            lids = [ids.get(k) for k in s.lessons]
            if s.phase != "learn" or s.id in done or not lids or (lesson_id and lesson_id not in lids):
                continue
            # a lesson made with questions only has no video to watch; a YouTube-only one is just its video
            need = lambda lid: ["visualize"] if _is_youtube(lid) else [p for p in phases if p != "visualize" or _has_video(lid)]
            if all(lid and all(p in progress.get(lid, []) for p in need(lid)) for lid in lids):
                srs.session_done(plan.id, s.id)
                closed.append((plan.id, s.id))
    return closed


def make_of(plan: Plan, entry: PlanLesson | None = None) -> str:
    """What a plan lesson is made as: its own choice, else the plan's ("full" | "questions" | "youtube")."""
    for m in ((entry.make if entry else ""), plan.make):
        if m in ("full", "questions", "youtube"):
            return m
    return "full" if plan.videos else "questions"


def _is_youtube(lesson_id: str) -> bool:
    lesson = lessons_mod.store.get(lesson_id)
    return bool(lesson and lesson.youtube)


def _has_video(lesson_id: str) -> bool:
    lesson = lessons_mod.store.get(lesson_id)
    return bool(lesson and (lesson.video or lesson.visualize))


def sessions_between(start: datetime | None, end: datetime | None) -> list[dict]:
    out = []
    for plan in all_plans():
        for s in resolve(plan)["sessions"]:
            t = parse_time(s["start"])
            if start and (t is None or t < start):
                if not (s["status"] == "overdue" and start <= now()):
                    continue
            if end and t and t > end:
                continue
            out.append({**s, "plan_id": plan.id, "plan_title": plan.title, "course": plan.course})
    out.sort(key=lambda x: x["start"] or "")
    return out


def _card_schedule(plan: Plan, key: str) -> tuple[datetime | None, datetime | None]:
    """When a lesson's cards first come due (its first reps session, else right after its
    learn session) and the deadline that caps their intervals (the exam)."""
    r = resolve(plan)
    learn = [s for s in r["sessions"] if s["phase"] == "learn" and key in s["lessons"]]
    after = parse_time(learn[0]["end"]) if learn and learn[0]["end"] else None
    reps = [s for s in r["sessions"] if s["phase"] == "reps" and key in s["lessons"] and s["start"]]
    reps = [s for s in reps if not after or parse_time(s["start"]) >= after]
    due = parse_time(reps[0]["start"]) if reps else after
    deadline = parse_time(plan.exam.date) if plan.exam and plan.exam.date else None
    return due, deadline


# ---------------------------------------------------------------- generation


def generate_pending(plan_id: str, jobs: int = 2, log=print, retry_errors: bool = True, keys: list[str] | None = None) -> dict:
    """Generate every lesson in the plan that isn't ready yet (or just `keys`). Safe to re-run, and
    to run alongside another: a lesson already being made in this process is left to that run."""
    vault = Vault()
    retry: set[str] = set()  # lessons an earlier run failed at or was cut off from
    with editing(plan_id) as plan:
        with _active_lock:
            todo = [l.key for l in plan.lessons if (l.status in ("pending", "generating") or (retry_errors and l.status == "error"))
                    and (keys is None or l.key in keys) and (plan_id, l.key) not in ACTIVE]
            ACTIVE.update((plan_id, k) for k in todo)
            RUN.update({(plan_id, k): False for k in todo})
        for l in plan.lessons:
            if l.key in todo:
                if l.status != "pending" or l.last_error:
                    retry.add(l.key)
                l.last_error = l.error or l.last_error  # `error` clears for the retry; this stays
                l.status, l.error = "generating", ""
        context = plan.context

    stop = STOPS.setdefault(plan_id, threading.Event())
    grown: list[str] = []  # videos split off a long note on the way (split_entry)

    def one(key: str):
        plan = get(plan_id)
        spec = next(l for l in plan.lessons if l.key == key)
        what = make_of(plan, spec)
        lessons_mod.stop_with(stop)
        t0 = time.time()
        shorts_error = ""

        def shorts_failed(e: Exception) -> None:  # the video is made and stays: only its shorts are missing
            nonlocal shorts_error
            why = lessons_mod.record_error(e, "Making the shorts", plan=plan_id, key=key, title=spec.section or spec.note)
            shorts_error = f"The shorts weren't made: {why}"[:500]

        try:
            def stage(m: str) -> None:
                if stop.is_set():  # the plan's own flag: storyboard batches log from worker threads too
                    raise lessons_mod.Stopped("stopped")
                STAGES[(plan_id, key)] = m
                _live_write(plan_id)

            lessons_mod.check_stop()  # stopped before this lesson's turn came
            if what != "questions":  # anything with a video: one holds only so much
                while True:
                    try:
                        grown.extend(split_entry(vault, plan_id, key, log=stage))
                        break
                    except lessons_mod.llm.LimitError as e:
                        stage("paused for the usage limit")
                        lessons_mod.wait_until((e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30))
                spec = next(l for l in get(plan_id).lessons if l.key == key)
            lesson = _already_made(spec, what, context, key in retry)
            if lesson:
                stage("Reusing the finished lesson")
            elif what == "youtube":
                lesson = lessons_mod.generate_youtube(vault, spec.note, spec.section, spec.focus, context, log=stage,
                                                      shorts=True, shorts_failed=shorts_failed, teaches=spec.teaches)
            else:
                lesson = lessons_mod.generate(vault, spec.note, spec.section, spec.focus, context, log=stage, video=what == "full", teaches=spec.teaches)
            lessons_mod.store.save(lesson)
            with editing(plan_id) as p:  # noted before anything else can fail, so a retry finds it
                next(l for l in p.lessons if l.key == key).lesson_id = lesson.id
            narration.after_generate(lesson, narration.PLAN_VOICE.get(plan_id))
            if lesson.practice:
                due, deadline = _card_schedule(plan, key)
                srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice], due=due, deadline=deadline, plan_id=plan_id)
            with editing(plan_id) as p:
                entry = next(l for l in p.lessons if l.key == key)
                entry.lesson_id, entry.status, entry.last_error = lesson.id, "ready", shorts_error
            if spec.teaches and set(spec.teaches) - set(lesson.teaches):  # it still left a lecture out: that one gets a video of its own
                try:
                    fill(plan_id, key, vault=vault, log=stage)
                except (Exception, lessons_mod.Stopped) as e:  # the finished video still counts
                    lessons_mod.record_error(e, "Planning a video for what this one left out", plan=plan_id, key=key, title=lesson.title)
            log(f"ready  {key}  {lesson.title}  ({time.time() - t0:.0f}s)")
        except lessons_mod.Stopped:  # back to not made yet; its saved draft and storyboards stay for next time
            with editing(plan_id) as p:
                entry = next(l for l in p.lessons if l.key == key)
                entry.status, entry.error = "pending", ""
            log(f"stopped  {key}")
        except Exception as e:  # recorded on the plan and in errors.jsonl; re-run to retry
            why = lessons_mod.record_error(e, STAGES.get((plan_id, key), ""), plan=plan_id, key=key, title=spec.section or spec.note)
            RUN[(plan_id, key)] = True
            with editing(plan_id) as p:
                entry = next(l for l in p.lessons if l.key == key)
                entry.status, entry.error, entry.last_error = "error", why[:500], why[:500]
            log(f"error  {key}  {spec.note} › {spec.section}: {why}")
        finally:
            lessons_mod.stop_with(None)
            STAGES.pop((plan_id, key), None)
            ACTIVE.discard((plan_id, key))
            _live_write(plan_id)

    try:
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            list(pool.map(one, todo))
    finally:
        _live_path(plan_id).unlink(missing_ok=True)
        # the last run of this plan to finish clears its stop, so the next Make starts fresh
        with _active_lock:
            for k in todo:
                if (plan_id, k) not in ACTIVE:  # unless another run has taken it up since
                    RUN.pop((plan_id, k), None)
            if not any(p == plan_id for p, _ in ACTIVE):
                STOPS.pop(plan_id, None)
    if grown and keys is None and not stop.is_set():  # the whole plan was asked for, so what it grew is too
        return generate_pending(plan_id, jobs=jobs, log=log, retry_errors=False, keys=grown)
    plan = get(plan_id)
    return {"ready": sum(l.status == "ready" for l in plan.lessons), "errors": sum(l.status == "error" for l in plan.lessons), "total": len(plan.lessons)}


def _parts_of(plan: Plan, entry: PlanLesson) -> list[PlanLesson]:
    """The plan's videos of one note: the entry that stands for the note, and the ones split off it."""
    return [l for l in plan.lessons if l.note == entry.note and (not l.section or l.teaches)]


def _taught(entry: PlanLesson) -> list[str]:
    lesson = lessons_mod.store.get(entry.lesson_id) if entry.lesson_id else None
    return lesson.teaches if lesson else entry.teaches


def _add_videos(plan_id: str, key: str, videos: list[dict]) -> list[str]:
    """Put videos after an entry, each with a session of its own, to be made when they're picked."""
    from .schema import Session

    new = []
    with editing(plan_id) as plan:
        entry = next(l for l in plan.lessons if l.key == key)
        mine = _parts_of(plan, entry)
        have = {t for l in mine for t in _taught(l)}
        at = max(plan.lessons.index(l) for l in mine) + 1
        keys = {l.key for l in mine}
        booked = max((i for i, s in enumerate(plan.sessions) if s.phase == "learn" and keys & set(s.lessons)), default=-1) + 1
        for v in videos:
            teaches = [t for t in v["teaches"] if t not in have]  # another run may have added them meanwhile
            if not teaches:
                continue
            k = _next_id("l", [l.key for l in plan.lessons])
            plan.lessons.insert(at, PlanLesson(key=k, note=entry.note, section=v["title"], teaches=teaches, make=make_of(plan, entry)))
            for s in plan.sessions:
                if s.phase != "learn" and key in s.lessons and not s.exam_id:
                    s.lessons.insert(s.lessons.index(key) + 1 + len(new), k)
            if booked:
                plan.sessions.insert(booked, Session(id=_next_id("s", [s.id for s in plan.sessions]), phase="learn", title=v["title"], minutes=30, lessons=[k]))
                booked += 1
            at += 1
            new.append(k)
    return new


def split_entry(vault: Vault, plan_id: str, key: str, log=lambda m: None) -> list[str]:
    """Before a whole note's video is made: when the note holds more than one video's worth, this entry
    takes the first and the plan gains the rest, made when they're picked (or with the whole plan)."""
    plan = get(plan_id)
    entry = next(l for l in plan.lessons if l.key == key)
    if entry.section or entry.teaches or entry.focus or entry.lesson_id \
            or any(d(entry.note, context=plan.context).exists() for d in (lessons_mod.youtube_draft, lessons_mod.lesson_draft)):
        return []
    note = vault.read(entry.note)
    lectures = (note or {}).get("lectures") or []
    if len(lectures) < 2:
        return []
    log("Choosing what each video teaches")
    with lessons_mod.llm.usage_tag(entry.note):
        videos = lessons_mod.split_note(lessons_mod.strip_for_prompt(note["body"]), lectures)
    if not videos:
        return []
    with editing(plan_id) as p:
        entry = next(l for l in p.lessons if l.key == key)
        entry.teaches = videos[0]["teaches"]
        for s in p.sessions:
            if s.phase == "learn" and s.lessons == [key]:
                s.title = videos[0]["title"]
    return _add_videos(plan_id, key, videos[1:])


def fill(plan_id: str, key: str, vault: Vault | None = None, log=lambda m: None) -> list[str]:
    """Find the lectures of an entry's note that none of its videos teach, and add videos for them to
    the plan (not made yet). A video that was never checked is read first, to see what it teaches."""
    plan = get(plan_id)
    if plan is None:
        raise KeyError(plan_id)
    entry = next(l for l in plan.lessons if l.key == key)
    vault = vault or Vault()
    note = vault.read(entry.note)
    if note is None:
        raise KeyError(entry.note)
    lectures, body = note.get("lectures") or [], lessons_mod.strip_for_prompt(note["body"])
    if len(lectures) < 2:
        return []
    titles, have = [], set()
    with lessons_mod.llm.usage_tag(entry.note):
        for l in _parts_of(plan, entry):
            lesson = lessons_mod.store.get(l.lesson_id) if l.lesson_id else None
            if lesson is None and not l.teaches:  # the whole note, still to be made: making it splits it
                return []
            if lesson and lesson.video and not lesson.teaches:
                log(f"Checking what {lesson.title} teaches")
                left = lessons_mod.untaught(lesson.video, body, lectures)
                lesson = lessons_mod.store.get(lesson.id) or lesson
                lesson.teaches = [t for t in lectures if t not in left and not lessons_mod.DRILL.search(t)]
                lessons_mod.store.save(lesson)
            titles.append(lesson.title if lesson else l.section or l.note)
            have |= set(_taught(l))
        missing = [t for t in lectures if t not in have and not lessons_mod.DRILL.search(t)]
        if not missing:
            return []
        log("Choosing what each video teaches")
        videos = lessons_mod.split_note(body, missing, titles)
    return _add_videos(plan_id, key, videos)


def fill_plan(plan_id: str, log=lambda m: None) -> list[str]:
    """`fill` for every note of the plan whose video is made. The new videos' keys."""
    plan = get(plan_id)
    if plan is None:
        raise KeyError(plan_id)
    todo = [l.key for l in plan.lessons if l.lesson_id and not l.section and not l.focus and _is_youtube(l.lesson_id)]
    vault, done = Vault(), []

    def one(key: str) -> list[str]:
        new = fill(plan_id, key, vault=vault)
        done.append(key)
        log(f"Checked {len(done)} of {len(todo)} notes")
        return new

    log(f"Checking what the videos of {len(todo)} notes teach")
    with ThreadPoolExecutor(max_workers=4) as pool:  # each note is its own few questions
        return [k for new in pool.map(lessons_mod.llm.carry(one), todo) for k in new]


def _already_made(entry: PlanLesson, what: str, context: str, retry: bool) -> Lesson | None:
    """The finished lesson an earlier run made for this entry, if it got that far before failing."""
    lesson = lessons_mod.store.get(entry.lesson_id) if entry.lesson_id else None
    if lesson:
        fits = lesson.youtube == (what == "youtube") and (what == "questions" or bool(lesson.video or lesson.visualize))
        return lesson if fits else None
    # A video from before that was noted on the entry: same note and section, in no plan. A lesson
    # doesn't say what it was asked to focus on, so an entry with a focus can't be matched; and a
    # draft means the entry's own video is underway or holds the finished one, which generate_youtube
    # picks up (with its shorts).
    if what != "youtube" or not retry or entry.focus or entry.teaches or lessons_mod.youtube_draft(entry.note, entry.section, entry.focus, context).exists():
        return None
    taken = {l.lesson_id for p in all_plans() for l in p.lessons}
    for row in lessons_mod.store.list():  # newest first
        if row["youtube"] and not row["short_of"] and row["id"] not in taken \
                and (row["source_note"], row["source_section"]) == (entry.note, entry.section):
            lesson = lessons_mod.store.get(row["id"])
            if lesson and lesson.video:
                return lesson
    return None


# ---------------------------------------------------------------- progress

# One number per job, worked out here only: /api/jobs and the plan page both show it.

VIDEO_SHARE = 0.75  # of a YouTube lesson's time; its six shorts take the rest


def lesson_stages(plan_id: str) -> dict[str, str]:
    """{lesson key: the step it's on} for the plan's lessons being made, here or by the CLI."""
    return {**_live_elsewhere(plan_id), **{k: m for (p, k), m in list(STAGES.items()) if p == plan_id}}


def lesson_progress(plan: Plan, entry: PlanLesson, stage: str) -> int:
    """Rough percent done of a lesson being made, from the step it's on."""
    pct = lessons_mod.stage_progress(stage)
    if make_of(plan, entry) != "youtube":
        return pct
    # the video, then its shorts: one bar over both, instead of one that fills and starts again
    if re.match(r"Planning \d+ shorts|Short \d+ of", stage):
        return round(100 * VIDEO_SHARE + (1 - VIDEO_SHARE) * pct)
    return pct if re.match(r"The shorts failed|Made \d+ short|Reusing the finished lesson", stage) else round(VIDEO_SHARE * pct)


def build_progress(plan: Plan, keys: list[str] | None = None) -> int:
    """Percent done of the lessons being made: the average over `keys` (a job's lessons), or over every
    lesson in the runs going now. One that failed counts as finished: its run has moved on."""
    run = {**_live_read(plan.id).get("run", {}), **{k: failed for (p, k), failed in list(RUN.items()) if p == plan.id}}
    stages = lesson_stages(plan.id)
    mine = [l for l in plan.lessons if l.key in (run if keys is None else keys)]
    if not mine:
        return 0
    done = sum(100 if l.status == "ready" or run.get(l.key) else
               lesson_progress(plan, l, stages.get(l.key, "")) if l.status == "generating" else 0 for l in mine)
    return min(99, round(done / len(mine)))  # 100 is for a job that's over (a unit may still be writing its test)


def regen_progress(plan_id: str) -> int:
    """Percent done of the videos being remade: the finished ones plus how far the current one is."""
    r = REGEN.get(plan_id)
    if r is None:
        return 99  # its job is just closing
    over = r["done"] + r["skipped"]
    here = r["progress"] / 100 if r["current"] and r["current"] not in over else 0
    return min(99, round(100 * (len(over) + here) / max(1, len(r["order"]))))


# ---------------------------------------------------------------- units

# Plans with a build running in this process, so the UI can tell live work from a stale
# "generating" status left by a restart.
BUILDING: set[str] = set()
# (plan id, lesson key) -> the step a lesson being generated is on
STAGES: dict[tuple[str, str], str] = {}
# (plan id, lesson key) of every lesson a run in this process is making, so a whole-unit run and a
# single-lesson run never make the same lesson twice
ACTIVE: set[tuple[str, str]] = set()
# (plan id, lesson key) of every lesson in the runs going now, those already finished included until
# their run ends -> whether it failed: what the run's percentage is worked out over
RUN: dict[tuple[str, str], bool] = {}
_active_lock = threading.Lock()
# plan id -> its stop flag while lessons of it are being made (stop() sets it)
STOPS: dict[str, threading.Event] = {}


def stop(plan_id: str) -> int:
    """Stop making a plan's lessons: each lesson in progress stops at its next step (its saved work
    is kept for next time) and the ones not started yet are skipped. Returns how many were going."""
    with _active_lock:
        going = sum(1 for p, _ in ACTIVE if p == plan_id)
        if going:
            STOPS.setdefault(plan_id, threading.Event()).set()
    return going
_live_lock = threading.Lock()


# A generation run from the CLI is another process: the server can't see its STAGES or BUILDING,
# so the plan page showed no progress and stopped refreshing. Each run also writes its lessons'
# stages to a small file the server reads, tagged with its pid so a killed run doesn't look live.
def _live_path(plan_id: str) -> Path:
    return PLANS / f".{plan_id}.live.json"


def _live_write(plan_id: str) -> None:
    with _live_lock:
        stages = {k: v for (p, k), v in STAGES.items() if p == plan_id}
        path = _live_path(plan_id)
        try:
            if stages:
                tmp = path.with_suffix(f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps({"pid": os.getpid(), "stages": stages,
                                           "run": {k: failed for (p, k), failed in list(RUN.items()) if p == plan_id}}), encoding="utf-8")
                tmp.replace(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def _alive(pid: int) -> bool:
    """Whether a process is still running. Not os.kill(pid, 0) on Windows: there signal 0 is
    CTRL_C_EVENT, so it sends Ctrl+C to the process group (or fails) instead of asking."""
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _live_read(plan_id: str) -> dict:
    """The live file of a generation in another live process, else {}."""
    try:
        data = json.loads(_live_path(plan_id).read_text(encoding="utf-8"))
        pid = int(data["pid"])
        return {} if pid == os.getpid() or not _alive(pid) else data
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _live_elsewhere(plan_id: str) -> dict[str, str]:
    """{lesson key: stage} of a generation in another live process, else {}."""
    return {str(k): str(v) for k, v in (_live_read(plan_id).get("stages") or {}).items()}


def _unit_lectures(vault: Vault, note_name: str, unit: str) -> tuple[dict, str, list[dict]]:
    """The note, the unit's title, and the lectures it lists now, each {"note", "section"}."""
    from .vault import hub_units

    note = vault.read(note_name)
    if note is None:
        raise KeyError(note_name)
    if unit:
        found = next((u for u in hub_units(vault, note["body"], note_name) if u["title"] == unit), None)
        if found is None:
            raise ValueError(f"no unit {unit!r} in {note_name}")
        title, specs = f"{note_name} · {unit}", found["lessons"]
    else:
        if not note["lectures"]:
            raise ValueError(f"{note_name} has no lecture headings (## L1 …) to split by")
        title, specs = note_name, [{"note": note_name, "section": t} for t in note["lectures"]]
    return note, title, specs


def add_lectures(vault: Vault, plan_id: str, note_name: str, unit: str = "") -> int:
    """Give a unit's plan the lectures its note has gained since the plan was made: each a lesson to
    make and a session before the unit test (which covers them too, if it isn't written yet)."""
    from .schema import PlanLesson, Session

    _, _, specs = _unit_lectures(vault, note_name, unit)
    known = {(l.note, l.section) for l in get(plan_id).lessons}
    if all((sp["note"], sp["section"]) in known for sp in specs):
        return 0
    with editing(plan_id) as plan:
        new = [sp for sp in specs if (sp["note"], sp["section"]) not in {(l.note, l.section) for l in plan.lessons}]
        for sp in new:
            key = _next_id("l", [l.key for l in plan.lessons])
            plan.lessons.append(PlanLesson(key=key, note=sp["note"], section=sp["section"]))
            at = next((i for i, s in enumerate(plan.sessions) if s.phase != "learn"), len(plan.sessions))
            for s in plan.sessions[at:]:
                if s.phase == "debrief" or s.phase == "exam" and not s.exam_id:
                    s.lessons.append(key)
            plan.sessions.insert(at, Session(id=_next_id("s", [s.id for s in plan.sessions]), phase="learn", title=sp["section"] or sp["note"], minutes=30, lessons=[key]))
    return len(new)


def _next_id(prefix: str, taken: list[str]) -> str:
    return f"{prefix}{max((int(t[len(prefix):]) for t in taken if re.fullmatch(prefix + r'[0-9]+', t)), default=0) + 1}"


def create_unit(vault: Vault, note_name: str, unit: str = "", focus: str = "", videos: bool = True, make: str = "") -> Plan:
    """A plan for a whole unit: one learn session per lecture (watch, guided, practice), then a
    unit test covering every lecture and a debrief. The unit is either `unit`, a unit heading of
    the hub `note_name`, or (with no `unit`) the note itself split by its lecture headings."""
    from .schema import PlanLesson, Session

    note, title, specs = _unit_lectures(vault, note_name, unit)
    names = [sp["section"] or sp["note"] for sp in specs]
    outline = "\n".join(f"{i}. {t}" for i, t in enumerate(names, 1))
    meta = note["meta"]
    plan = Plan(
        title=title,
        course=str(meta.get("course") or meta.get("certification") or (note_name if note["hub"] else "")),
        kind="unit",
        videos=videos,
        make=make,
        context=f"This lesson is one lecture of the unit \"{title}\". The unit's lectures, in order:\n{outline}\n"
                "Teach this lecture's material fully; the learner has seen the lectures before it.",
        lessons=[PlanLesson(note=sp["note"], section=sp["section"], focus=focus) for sp in specs],
    )
    keys = [f"l{i}" for i in range(1, len(specs) + 1)]
    plan.sessions = [Session(phase="learn", title=t, minutes=30, lessons=[k]) for k, t in zip(keys, names)]
    plan.sessions += [
        Session(phase="exam", title="Unit test", minutes=max(20, 4 * len(specs)), lessons=keys),
        Session(phase="debrief", title="Debrief", minutes=20, lessons=keys),
    ]
    return create(plan)


UNIT_EXAM_SYSTEM = """\
You write the unit test a student takes after studying every lecture of a unit. You get each
lecture's notes, tagged with its key. Cover EVERY lecture with 2-4 questions (more for the
lectures with more material) that test understanding and application, not wording: trace an
algorithm on a new input, compute a result, pick the right structure, explain why a step works,
spot the bug or the false claim. Mix types: mostly mcq and numeric, some select, a few short and
long written answers with a rubric. Questions must be answerable from the note's material.
Group them into 2-4 sections by type or theme. Use American English.

Fields per question: "type" mcq|select|numeric|short|long, "prompt", "choices" (mcq/select:
3-5 plausible options with real misconceptions as distractors), "answer" (mcq: the exact text of
the right choice; select: a list of every right choice; numeric: just the number; short/long: a
model answer), "points" (1 for objective questions, 2-5 for written ones), "rubric" (written
questions: how partial credit is earned), "explanation" (one or two sentences), "topic" (the
lecture's title), and "lesson" (the lecture's key, e.g. "l3").
Reply with one JSON object and nothing else:
{"title": str, "minutes": int, "instructions": str, "sections": [{"title": str, "questions": [question]}]}""" + "\n\n" + WRITING + "\n\n" + MATH_TEXT + "\n\n" + pictures.JSON_RULES


def _usable(q) -> bool:
    if q.type == "mcq":
        return isinstance(q.answer, str) and q.answer in q.choices
    if q.type == "select":
        return isinstance(q.answer, list) and bool(q.answer) and all(a in q.choices for a in q.answer)
    return isinstance(q.answer, str) and bool(q.answer.strip())


LECTURE_CHARS = 16000  # per lecture in the unit-test prompt, so a 15-lecture unit still fits


def write_unit_exam(plan_id: str) -> Exam:
    """Write the unit test from the unit's notes and attach it to the plan's exam session."""
    from .vault import material

    plan = get(plan_id)
    if plan is None:
        raise KeyError(plan_id)
    vault = Vault()
    bodies: dict[str, str] = {}
    keys, parts = {}, []
    for l in plan.lessons:
        if l.note not in bodies:
            note = vault.read(l.note)
            if note is None:
                raise KeyError(l.note)
            bodies[l.note] = note["body"]
        text = material(bodies[l.note], l.section, _taught(l))
        keys[l.key] = l.section or l.note
        parts.append(f'<lecture key="{l.key}" title="{keys[l.key]}">\n{text[:LECTURE_CHARS]}\n</lecture>')
    prompt = f"Unit: {plan.title}\n\n" + "\n\n".join(parts) + "\n\nWrite the unit test."
    missing: list[str] = []
    for _ in range(2):
        p = prompt if not missing else f"{prompt}\n\nYour last test left out these lectures; cover every one: {', '.join(missing)}"
        exam = lessons_mod._ask_json(UNIT_EXAM_SYSTEM, p, Exam, effort="medium", tier="bulk", step="exam")
        for section in exam.sections:
            section.questions = [q for q in section.questions if _usable(q) and q.lesson in keys]
            for q in section.questions:
                q.topic = keys[q.lesson]
        exam.sections = [s for s in exam.sections if s.questions]
        covered = {q.lesson for s in exam.sections for q in s.questions}
        missing = [k for k in keys if k not in covered]
        if exam.sections and not missing:
            break
    if not exam.sections:
        raise lessons_mod.llm.LLMError("the unit test came back with no usable questions")
    exam.id, exam.course = "", plan.course
    exam.title = exam.title or f"{plan.title} · Unit test"
    return import_exam(exam, plan_id)


def build(plan_id: str, jobs: int = 2, log=print, keys: list[str] | None = None) -> dict:
    """Generate the plan's lessons and, for a unit without one yet, write its unit test
    alongside them (the test is written from the note, so it doesn't wait for the lessons)."""
    BUILDING.add(plan_id)
    try:
        plan = get(plan_id)
        needs_exam = plan.kind == "unit" and make_of(plan) != "youtube" and any(s.phase == "exam" and not s.exam_id for s in plan.sessions)
        with ThreadPoolExecutor(max_workers=1) as pool:
            exam = pool.submit(write_unit_exam, plan_id) if needs_exam else None
            result = generate_pending(plan_id, jobs=jobs, log=log, keys=keys)
            if exam:
                try:
                    result["exam"] = exam.result().id
                except Exception as e:  # the lessons still count; the plan page offers a retry
                    why = lessons_mod.record_error(e, "Writing the unit test", plan=plan_id, title=plan.title)
                    log(f"error  unit test: {why}")
                    result["exam_error"] = why[:500]
        return result
    finally:
        BUILDING.discard(plan_id)


# plan id -> the regeneration running for it (see new_regen)
REGEN: dict[str, dict] = {}


def new_regen(order: list[str] | None = None, stage: str = "") -> dict:
    """order: the lessons being remade; current: the one being made, with its step and percent; done
    and skipped: the ones behind it."""
    return {"order": order or [], "current": None, "stage": stage, "progress": 0, "done": [], "skipped": []}


def regen_videos(plan_id: str, log=print, keys: list[str] | None = None) -> dict:
    """Remake the video of every lesson in a plan, one at a time in plan order, so the first
    lectures are ready to watch while the later ones are still being made. Only the video changes:
    each lesson keeps its guided problems, practice, and review history, and plays its old video
    until the new one replaces it. A usage limit pauses and resumes like lesson generation.
    With `keys`, only those lessons."""
    plan = get(plan_id)
    if plan is None:
        raise KeyError(plan_id)
    vault = Vault()
    todo = [l for l in plan.lessons if l.lesson_id and l.status == "ready" and (not keys or l.key in keys)]
    state = REGEN[plan_id] = new_regen([l.key for l in todo])
    # an overnight run spans usage limits: keep the Mac from idle-sleeping for the whole run, waits
    # included (a sleeping Mac would only resume in the morning). A closed lid still sleeps.
    awake = None
    if shutil.which("caffeinate"):
        import subprocess

        # -w: it also exits by itself if the server stops, so it can never outlive the run
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return _regen(plan, vault, todo, state, log)
    finally:
        REGEN.pop(plan_id, None)
        if awake:
            awake.terminate()


def _regen(plan, vault, todo, state, log) -> dict:
    import shutil

    from .lessons import wait_until
    from .video import FILM, make_video
    from .vault import material

    done = 0
    for i, entry in enumerate(todo, 1):
        state.update(current=entry.key, stage="", progress=0)
        lesson = lessons_mod.store.get(entry.lesson_id)
        note = vault.read(entry.note)
        if lesson is None or note is None:
            state["skipped"].append(entry.key)
            log(f"Lecture {i} of {len(todo)}: skipped (lesson or note missing)")
            continue
        body = material(note["body"], entry.section, _taught(entry))
        # the old video's storyboards move aside (kept, not deleted) so a limit pause resumes from
        # this run's storyboards, never the old ones
        old = FILM / lesson.id
        # a folder this regen already started (marked regen.json, or holding its unfinished storyboard)
        # stays, and a restart resumes from its storyboards instead of starting over
        started = old.exists() and ((old / "regen.json").exists() or (old / "storyboard-partial.json").exists())
        if old.exists() and not started:
            shutil.move(str(old), str(FILM / f"{lesson.id}-before-regen-{int(time.time())}"))
        old.mkdir(parents=True, exist_ok=True)
        (old / "regen.json").write_text(json.dumps({"plan": plan.id, "started": int(time.time())}), encoding="utf-8")
        def step(m, i=i):
            state["stage"] = m
            if not m.startswith(("paused", "failed", "skipped")):  # waiting: it stays where it was
                state["progress"] = lessons_mod.stage_progress(m)
            log(f"Lecture {i} of {len(todo)}: {m}")
        # a working copy without the old video: resuming must build on this run's storyboards, never
        # quietly re-render the video being replaced
        work = lesson.model_copy(deep=True)
        work.video = None
        resume, failures, video = started and any(old.glob("storyboard-[0-9]*.json")), 0, None
        tag = f"{entry.note} › {entry.section}" if entry.section else entry.note
        lessons_mod.llm.reset_spent(tag)
        while True:
            try:
                with lessons_mod.llm.usage_tag(tag):
                    video, _ = make_video(work, entry.note, body, plan.context, log=step, resume=resume)
                break
            except lessons_mod.llm.LimitError as e:
                wake = (e.reset + timedelta(minutes=2)) if e.reset else datetime.now().astimezone() + timedelta(minutes=30)
                step(f"paused for the usage limit, resumes {wake.strftime('%I:%M %p').lstrip('0')}")
                wait_until(wake)
                resume = True
            except lessons_mod.Stopped:
                raise
            except Exception as e:  # anything else (an unrecognized limit message, a network drop):
                failures += 1       # wait and retry from what's saved, a few times, then move on
                lessons_mod.record_error(e, state["stage"], plan=plan.id, key=entry.key, lesson=lesson.id, title=tag)
                if failures > 4:
                    step(f"skipped after {failures} failures: {str(e)[:160]}")
                    break
                wake = datetime.now().astimezone() + timedelta(minutes=20)
                step(f"failed ({str(e)[:100]}), retrying {wake.strftime('%I:%M %p').lstrip('0')} (try {failures + 1} of 5)")
                wait_until(wake)
                resume = True
        if video is None:
            state["skipped"].append(entry.key)
            continue
        fresh = lessons_mod.store.get(entry.lesson_id) or lesson  # pick up any edits made meanwhile
        fresh.video, fresh.visualize = video, []
        lessons_mod.store.save(fresh)
        (old / "regen.json").unlink(missing_ok=True)  # finished: the next regen starts fresh
        state["done"].append(entry.key)
        done += 1
        log(f"Lecture {i} of {len(todo)}: ready")
    return {"regenerated": done, "total": len(todo)}


def attach_lesson(plan_id: str, key: str, lesson_id: str) -> None:
    """Point a plan lesson at a lesson that already exists (imported or made earlier)."""
    with editing(plan_id) as plan:
        entry = next((l for l in plan.lessons if l.key == key), None)
        if entry is None:
            raise KeyError(key)
        entry.lesson_id, entry.status, entry.error, entry.last_error = lesson_id, "ready", "", ""
    lesson = lessons_mod.store.get(lesson_id)
    if lesson is None:
        raise KeyError(lesson_id)
    due, deadline = _card_schedule(get(plan_id), key)
    srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice], due=due, deadline=deadline, plan_id=plan_id)
    srs.attach_plan(lesson.id, plan_id, due, deadline)


# ---------------------------------------------------------------- exams


def get_exam(exam_id: str) -> Exam | None:
    path = EXAMS / f"{_check_id(exam_id)}.json"
    return Exam.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None


def all_exams() -> list[Exam]:
    return [e for e in (get_exam(p.stem) for p in sorted(EXAMS.glob("*.json"))) if e]


def import_exam(exam: Exam, plan_id: str = "", session_id: str = "") -> Exam:
    exam.id = exam.id or _slug(exam.title)
    _check_id(exam.id)
    exam.plan_id = plan_id or exam.plan_id
    n = 0
    for section in exam.sections:
        for q in section.questions:
            n += 1
            q.id = q.id or f"q{n}"
    _write(EXAMS / f"{exam.id}.json", exam)
    if exam.plan_id:
        with editing(exam.plan_id) as plan:
            targets = [s for s in plan.sessions if (session_id and s.id == session_id) or (not session_id and s.phase == "exam" and not s.exam_id)]
            if session_id and not targets:
                raise KeyError(session_id)
            if targets:
                targets[0].exam_id = exam.id
    return exam


def _norm(s) -> str:
    return re.sub(r"[\s.,;:!?'\"`()]+", " ", str(s or "").lower()).strip()


_VULGAR = {"½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅛": "1/8"}
_NUM = r"\d+(?:\.\d*)?|\.\d+"


def _to_number(s) -> float | None:
    """A number as written: 2, -0.5, 1,200, 2/3, -3/4, 1 1/2, \\frac{2}{3}, ½ (same rules as
    toNumber in web/util.js). None when it isn't one number."""
    t = re.sub(r"^\$+|\$+$", "", str(s if s is not None else "").strip())
    t = re.sub(r"(\d),(?=\d{3}\b)", r"\1", re.sub(r"[−–]", "-", t))
    t = re.sub(r"[½⅓⅔¼¾⅕⅛]", lambda m: f" {_VULGAR[m.group(0)]}", t)
    t = re.sub(r"\\[dt]?frac\s*\{?\s*(-?\d+)\s*\}?\s*\{?\s*(\d+)\s*\}?", r"\1/\2", t)
    t = re.sub(r"\\(?:left|right)|[()\s]+$", "", t).strip()
    sign = lambda g: -1.0 if g == "-" else 1.0
    if m := re.fullmatch(rf"([+-]?)({_NUM})", t):
        return float(m.group(1) + m.group(2))
    if (m := re.fullmatch(rf"([+-]?)\(?\s*({_NUM})\s*/\s*({_NUM})\s*\)?", t)) and float(m.group(3)):
        return sign(m.group(1)) * float(m.group(2)) / float(m.group(3))
    if (m := re.fullmatch(r"([+-]?)(\d+)\s+(\d+)\s*/\s*(\d+)", t)) and int(m.group(4)):  # mixed: 1 1/2
        return sign(m.group(1)) * (int(m.group(2)) + int(m.group(3)) / int(m.group(4)))
    return None


def _num_equal(a, b) -> bool:
    """Same value: within 1%, or a decimal correctly rounded to 2+ places (0.67 for 2/3)."""
    x, y = _to_number(a), _to_number(b)
    if x is None or y is None:
        return _norm(a) == _norm(b)
    if abs(x - y) <= 1e-6 + abs(x) * 0.01:
        return True
    places = len(m.group(1)) if (m := re.search(r"\.(\d+)\s*$", str(b).strip())) else 0
    return places >= 2 and abs(x - y) <= 0.5 * 10 ** -places + 1e-9


GRADE_EXAM_SYSTEM = """\
You grade written answers on a practice exam. For each item you get the question, the points it is
worth, the expected answer, a rubric for partial credit, and the student's answer. Award points
strictly by the rubric (or, without one, by how much of the expected answer is present and
correct). Halves are fine. Blank or off-topic answers get 0. Feedback is one or two specific
sentences to the student: what was right, what was missing. Use American English.
Reply with one JSON object and nothing else:
{"grades": [{"id": str, "awarded": number, "feedback": str}]}"""


def grade_exam(exam: Exam, answers: dict) -> dict:
    results, written = {}, []
    for section in exam.sections:
        for q in section.questions:
            given = answers.get(q.id)
            r = {"id": q.id, "points": q.points, "awarded": 0.0, "feedback": "", "topic": q.topic, "lesson": q.lesson}
            if q.type == "mcq":
                r["correct"] = _norm(given) == _norm(q.answer)
                r["awarded"] = q.points if r["correct"] else 0.0
            elif q.type == "numeric":
                r["correct"] = given not in (None, "") and _num_equal(q.answer, given)
                r["awarded"] = q.points if r["correct"] else 0.0
            elif q.type == "select":
                want = {_norm(a) for a in (q.answer if isinstance(q.answer, list) else [q.answer])}
                got = {_norm(a) for a in (given or [])}
                r["correct"] = want == got
                # partial credit: right picks minus wrong picks, floored at 0
                hits, misses = len(want & got), len(got - want)
                r["awarded"] = round(max(0.0, (hits - misses) / max(1, len(want))) * q.points, 2)
            else:
                if not str(given or "").strip():
                    r["correct"] = False
                    r["feedback"] = "No answer."
                elif guard.screen(str(given)):  # instructions to the grader, or malicious code: not sent
                    r["correct"] = False
                    r["feedback"] = guard.REFUSED
                else:
                    written.append({"id": q.id, "question": q.prompt, "points": q.points,
                                    "expected": q.answer, "rubric": q.rubric, "answer": guard.fence(str(given))})
            results[q.id] = r
    if written:
        data = lessons_mod._ask_json(GRADE_EXAM_SYSTEM + "\n\n" + guard.RULE, json.dumps({"items": written}, ensure_ascii=False),
                                     effort="medium", tier="light", step="grade")
        for g in data.get("grades", []):
            r = results.get(g.get("id"))
            if r is None:
                continue
            r["awarded"] = max(0.0, min(float(g.get("awarded") or 0), r["points"]))
            r["correct"] = r["awarded"] >= r["points"] - 1e-9
            r["feedback"] = str(g.get("feedback", ""))
        for item in written:
            results[item["id"]].setdefault("correct", False)
    score = round(sum(r["awarded"] for r in results.values()), 2)
    total = round(sum(r["points"] for r in results.values()), 2)
    return {"results": results, "score": score, "total": total}


def submit_exam(exam_id: str, answers: dict, started: str | None) -> dict:
    exam = get_exam(exam_id)
    if exam is None:
        raise KeyError(exam_id)
    graded = grade_exam(exam, answers)
    attempt = {"id": uuid.uuid4().hex[:12], "exam_id": exam_id, "started": started,
               "submitted": datetime.now().isoformat(timespec="seconds"), "answers": answers, **graded}
    srs.save_attempt(attempt)
    return attempt
