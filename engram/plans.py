"""Study plans (lessons + scheduled sessions toward an exam or topic) and practice exams.

A plan's sessions carry their own start times, but when the secretary's calendar has an event
linking to a session (its description holds the session's deep link), the event's time wins.
"""

from __future__ import annotations

import fcntl
import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from . import lessons as lessons_mod
from . import secretary
from .config import settings
from .schema import Exam, Plan
from .srs import srs
from .vault import Vault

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
    tmp.write_text(model.model_dump_json(indent=2))
    tmp.replace(path)


@contextmanager
def _locked(name: str):
    """Cross-process lock, so the CLI and the server can both update a plan."""
    PLANS.mkdir(parents=True, exist_ok=True)
    with open(PLANS / f".{name}.lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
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
    return Plan.model_validate_json(path.read_text()) if path.exists() else None


def all_plans() -> list[Plan]:
    out = []
    for path in sorted(PLANS.glob("*.json")):
        try:
            out.append(Plan.model_validate_json(path.read_text()))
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
        if ev:
            start, end, source = ev.start, ev.end, "calendar"
        else:
            start = parse_time(s.start)
            end = start + timedelta(minutes=s.minutes) if start else None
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
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
            "source": source,
            "status": status,
            "done_at": done.get(s.id),
            "url": link(plan.id, s.id),
        })
    sessions.sort(key=lambda x: (x["start"] is None, x["start"] or ""))
    lessons = []
    for l in plan.lessons:
        lessons.append({**l.model_dump(), "done": progress.get(l.lesson_id, []) if l.lesson_id else []})
    exam_date = parse_time(plan.exam.date) if plan.exam and plan.exam.date else None
    return {
        **plan.model_dump(),
        "sessions": sessions,
        "lessons": lessons,
        "exam_days": (exam_date.date() - today).days if exam_date else None,
        "cards": srs.plan_card_stats(plan.id),
        "secretary": bool(events) or secretary.status().get("connected", False),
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


def generate_pending(plan_id: str, jobs: int = 2, log=print, retry_errors: bool = True) -> dict:
    """Generate every lesson in the plan that isn't ready yet. Safe to re-run."""
    vault = Vault(settings.vault)
    with editing(plan_id) as plan:
        todo = [l.key for l in plan.lessons if l.status in ("pending", "generating") or (retry_errors and l.status == "error")]
        for l in plan.lessons:
            if l.key in todo:
                l.status, l.error = "generating", ""
        context = plan.context

    def one(key: str):
        plan = get(plan_id)
        spec = next(l for l in plan.lessons if l.key == key)
        t0 = time.time()
        try:
            lesson = lessons_mod.generate(vault, spec.note, spec.section, spec.focus, context)
            lessons_mod.store.save(lesson)
            due, deadline = _card_schedule(plan, key)
            srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice], due=due, deadline=deadline, plan_id=plan_id)
            with editing(plan_id) as p:
                entry = next(l for l in p.lessons if l.key == key)
                entry.lesson_id, entry.status = lesson.id, "ready"
            log(f"ready  {key}  {lesson.title}  ({time.time() - t0:.0f}s)")
        except Exception as e:  # recorded on the plan; re-run to retry
            with editing(plan_id) as p:
                entry = next(l for l in p.lessons if l.key == key)
                entry.status, entry.error = "error", str(e)[:500]
            log(f"error  {key}  {spec.note} › {spec.section}: {e}")

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(one, todo))
    plan = get(plan_id)
    return {"ready": sum(l.status == "ready" for l in plan.lessons), "errors": sum(l.status == "error" for l in plan.lessons), "total": len(plan.lessons)}


def attach_lesson(plan_id: str, key: str, lesson_id: str) -> None:
    """Point a plan lesson at a lesson that already exists (imported or made earlier)."""
    with editing(plan_id) as plan:
        entry = next((l for l in plan.lessons if l.key == key), None)
        if entry is None:
            raise KeyError(key)
        entry.lesson_id, entry.status, entry.error = lesson_id, "ready", ""
    lesson = lessons_mod.store.get(lesson_id)
    if lesson is None:
        raise KeyError(lesson_id)
    due, deadline = _card_schedule(get(plan_id), key)
    srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice], due=due, deadline=deadline, plan_id=plan_id)
    srs.attach_plan(lesson.id, plan_id, due, deadline)


# ---------------------------------------------------------------- exams


def get_exam(exam_id: str) -> Exam | None:
    path = EXAMS / f"{_check_id(exam_id)}.json"
    return Exam.model_validate_json(path.read_text()) if path.exists() else None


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


def _num_equal(a, b) -> bool:
    try:
        x, y = float(str(a).replace(",", "")), float(str(b).replace(",", ""))
    except ValueError:
        return _norm(a) == _norm(b)
    return abs(x - y) <= 1e-6 + abs(x) * 0.01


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
                else:
                    written.append({"id": q.id, "question": q.prompt, "points": q.points,
                                    "expected": q.answer, "rubric": q.rubric, "answer": given})
            results[q.id] = r
    if written:
        data = lessons_mod._ask_json(GRADE_EXAM_SYSTEM, json.dumps({"items": written}, ensure_ascii=False), effort="medium")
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
