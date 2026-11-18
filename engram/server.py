"""HTTP API and static frontend."""

from __future__ import annotations

import threading
import traceback
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import llm, plans, secretary, tts
from .config import ROOT, settings
from .lessons import generate, grade, more_practice, store
from .schema import Lesson
from .srs import GRADES, srs
from .vault import Vault

app = FastAPI(title="engram")
vault = Vault(settings.vault)
jobs: dict[str, dict] = {}


def _register(lesson: Lesson) -> None:
    srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice])


def _seed_examples() -> None:
    for path in (ROOT / "examples").glob("*.json"):
        lesson = Lesson.model_validate_json(path.read_text())
        if store.get(lesson.id) is None:
            store.save(lesson)
            _register(lesson)


_seed_examples()
tts.warm()


def _run_job(fn, *args) -> str:
    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {"status": "running"}

    def work():
        try:
            jobs[job_id] = {"status": "done", "result": fn(*args)}
        except Exception as e:  # surfaced to the UI as the job's error
            traceback.print_exc()
            jobs[job_id] = {"status": "error", "error": str(e) or e.__class__.__name__}

    threading.Thread(target=work, daemon=True).start()
    return job_id


@app.get("/api/status")
def status():
    return {
        "vault": str(settings.vault),
        "vault_ok": vault.exists(),
        "vault_name": settings.vault.name,
        "llm": llm.backend_name(),
        "model": settings.model if llm.backend_name() == "api" else (settings.cli_model or "claude code default"),
        "tts": tts.available(),
        "tts_default": tts.default_provider(),
        "voices": tts.voices(),
        "secretary": secretary.status(),
    }


@app.get("/api/vault/tree")
def vault_tree():
    if not vault.exists():
        raise HTTPException(404, f"Vault not found at {settings.vault}")
    return vault.tree()


@app.get("/api/vault/note")
def vault_note(name: str):
    note = vault.read(name)
    if note is None:
        raise HTTPException(404, "note not found")
    note["obsidian_url"] = f"obsidian://open?vault={quote(settings.vault.name)}&file={quote(name)}"
    return note


class NewLesson(BaseModel):
    note: str
    section: str = ""
    focus: str = ""


@app.post("/api/lessons")
def create_lesson(req: NewLesson):
    def work():
        lesson = store.save(generate(vault, req.note, req.section, req.focus))
        _register(lesson)
        return {"id": lesson.id}

    return {"job": _run_job(work)}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "unknown job")
    return jobs[job_id]


@app.get("/api/lessons")
def list_lessons():
    counts, progress = srs.counts(), srs.progress()
    return [{**l, "srs": counts.get(l["id"], {"cards": 0, "due": 0}), "done": progress.get(l["id"], [])} for l in store.list()]


def _lesson(lesson_id: str) -> Lesson:
    try:
        lesson = store.get(lesson_id)
    except KeyError:
        lesson = None
    if lesson is None:
        raise HTTPException(404, "lesson not found")
    return lesson


@app.get("/api/lessons/{lesson_id}")
def get_lesson(lesson_id: str):
    return _lesson(lesson_id)


@app.delete("/api/lessons/{lesson_id}")
def delete_lesson(lesson_id: str):
    _lesson(lesson_id)
    store.delete(lesson_id)
    srs.remove_lesson(lesson_id)
    return {"ok": True}


class Phase(BaseModel):
    phase: str


@app.post("/api/lessons/{lesson_id}/progress")
def mark_progress(lesson_id: str, req: Phase):
    if req.phase not in ("visualize", "guided", "practice"):
        raise HTTPException(400, "bad phase")
    srs.mark(lesson_id, req.phase)
    return {"ok": True}


@app.post("/api/lessons/{lesson_id}/more-practice")
def add_practice(lesson_id: str):
    lesson = _lesson(lesson_id)

    def work():
        cards = more_practice(lesson)
        start = len(lesson.practice)
        for i, c in enumerate(cards):
            c.id = f"{lesson.id}-{start + i}-{uuid.uuid4().hex[:6]}"
        lesson.practice.extend(cards)
        store.save(lesson)
        _register(lesson)
        return {"added": len(cards)}

    return {"job": _run_job(work)}


@app.get("/api/review")
def review_due(lesson: str | None = None, plan: str | None = None, session: str | None = None):
    if plan and session:
        # a reps session drills the lessons it lists (all of the plan's lessons when it lists none)
        p = _plan(plan)
        sess = next((x for x in p.sessions if x.id == session), None)
        if sess is None:
            raise HTTPException(404, "session not found")
        keys = set(sess.lessons) or {l.key for l in p.lessons}
        ids = [l.lesson_id for l in p.lessons if l.key in keys and l.lesson_id]
        return srs.due(lesson_ids=ids, limit=200)
    return srs.due(lesson, plan_id=plan, limit=200 if plan else 50)


class Review(BaseModel):
    grade: str


@app.post("/api/review/{card_id}")
def review_card(card_id: str, req: Review):
    if req.grade not in GRADES:
        raise HTTPException(400, "grade must be again, hard, good, or easy")
    try:
        return srs.review(card_id, req.grade)
    except KeyError:
        raise HTTPException(404, "card not found")


class GradeReq(BaseModel):
    question: str
    expected: str
    answer: str


@app.post("/api/grade")
def grade_answer(req: GradeReq):
    try:
        return grade(req.question, req.expected, req.answer)
    except llm.LLMError as e:
        raise HTTPException(503, str(e))


class Speak(BaseModel):
    text: str
    provider: str = ""
    gender: str = "female"


@app.post("/api/tts")
def speak(req: Speak):
    provider = req.provider or tts.default_provider()
    if provider == "browser":
        return {"provider": "browser"}
    try:
        path = tts.synthesize(req.text, provider, "male" if req.gender == "male" else "female")
    except tts.TTSError as e:
        raise HTTPException(503, str(e))
    return {"provider": provider, "url": f"/api/audio/{path.name}"}


@app.get("/api/audio/{name}")
def audio(name: str):
    path = (tts.CACHE / name).resolve()
    if path.parent != tts.CACHE.resolve() or not path.exists():
        raise HTTPException(404, "no such audio")
    return FileResponse(path)


# ---------------------------------------------------------------- plans + sessions


def _plan(plan_id: str):
    try:
        p = plans.get(plan_id)
    except KeyError:
        p = None
    if p is None:
        raise HTTPException(404, "plan not found")
    return p


@app.get("/api/plans")
def list_plans():
    return [plans.summary(p) for p in plans.all_plans()]


@app.get("/api/plans/{plan_id}")
def get_plan(plan_id: str):
    return plans.resolve(_plan(plan_id))


@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: str):
    _plan(plan_id)
    plans.delete(plan_id)
    return {"ok": True}


@app.post("/api/plans/{plan_id}/generate")
def generate_plan(plan_id: str):
    _plan(plan_id)
    return {"job": _run_job(lambda: plans.generate_pending(plan_id, jobs=2, log=lambda m: None))}


class Done(BaseModel):
    done: bool = True


@app.post("/api/plans/{plan_id}/sessions/{session_id}/done")
def session_done(plan_id: str, session_id: str, req: Done):
    p = _plan(plan_id)
    if not any(x.id == session_id for x in p.sessions):
        raise HTTPException(404, "session not found")
    srs.session_done(plan_id, session_id, req.done)
    return {"ok": True}


@app.get("/api/sessions")
def sessions(start: str | None = None, end: str | None = None):
    return plans.sessions_between(plans.parse_time(start), plans.parse_time(end))


# ---------------------------------------------------------------- practice exams


def _exam(exam_id: str):
    try:
        e = plans.get_exam(exam_id)
    except KeyError:
        e = None
    if e is None:
        raise HTTPException(404, "exam not found")
    return e


@app.get("/api/exams/{exam_id}")
def get_exam(exam_id: str, reveal: bool = False):
    exam = _exam(exam_id)
    data = exam.model_dump()
    if not reveal:  # answers stay on the server until the attempt is submitted
        for section in data["sections"]:
            for q in section["questions"]:
                for k in ("answer", "rubric", "explanation"):
                    q.pop(k, None)
    return data


class Submit(BaseModel):
    answers: dict
    started: str | None = None


@app.post("/api/exams/{exam_id}/submit")
def submit_exam(exam_id: str, req: Submit):
    _exam(exam_id)
    return {"job": _run_job(plans.submit_exam, exam_id, req.answers, req.started)}


@app.get("/api/exams/{exam_id}/attempts")
def exam_attempts(exam_id: str):
    _exam(exam_id)
    return srs.attempts(exam_id)


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="web")
