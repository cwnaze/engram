"""HTTP API and static frontend."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from . import export as exporter
from . import learn, llm, narration, plans, secretary, tts, watch, youtube
from .config import ROOT, settings
from .lessons import Stopped, stop_with
from .lessons import add_video, generate, generate_youtube, grade, more_practice, record_error, revise_video, slug, split_note, stage_progress, store, wake_paused
from .schema import Exam, Lesson, Plan
from .srs import GRADES, srs
from . import profile as vault_profile
from .vault import Vault, hub_units, strip_for_prompt

# failures (lessons.record_error) go to stderr with their time, which is data/server.log for the background server
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="engram")


@app.middleware("http")
async def revalidate(request, call_next):
    """Make the browser re-check the UI files on every load (cheap: unchanged files come back
    304), so an update shows up on a normal reload instead of running stale JavaScript."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _vault() -> Vault:
    """The vault the profile points at (None-safe: an unconfigured install has an empty root)."""
    p = vault_profile.current()
    if p is None:
        raise HTTPException(409, "No vault set up yet")
    return Vault(profile=p)
jobs: dict[str, dict] = {}
_lesson_import_lock = threading.RLock()


def _register(lesson: Lesson) -> None:
    srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice])


def _seed_examples() -> None:
    for path in (ROOT / "examples").glob("*.json"):
        lesson = Lesson.model_validate_json(path.read_text(encoding="utf-8"))
        if store.get(lesson.id) is None:
            store.save(lesson)
            _register(lesson)


_seed_examples()
tts.warm()
threading.Thread(target=lambda: __import__("engram.sfx", fromlist=["ensure"]).ensure(), daemon=True).start()
youtube.start()  # uploads what's waiting on the YouTube queue (after a quota stop or a restart)


class Job(dict):
    """A running job's state. Once it's cancelled, its next word about where it is stops it."""

    def __init__(self, meta: dict | None):
        super().__init__(status="running", meta=meta, started=time.time(), stage="")
        self.stop = threading.Event()

    def __setitem__(self, key, value):
        if self.stop.is_set() and key in ("stage", "pct"):
            raise Stopped("stopped")
        super().__setitem__(key, value)

    def update(self, **now):
        if self.stop.is_set() and now.keys() & {"stage", "pct"}:
            raise Stopped("stopped")
        super().update(**now)


# what Cancel can stop: work that leaves what was there before alone until it's finished. Publishing isn't
# here (an upload can't be taken back halfway), and a unit's lessons stop through their plan.
CANCELS = {"video", "export", "unit-export", "shorts", "lesson", "regen"}
PLAN_JOBS = {"unit", "plan-lesson"}


def _run_job(fn, *args, meta: dict | None = None, with_status: bool = False) -> str:
    """Run fn in the background. `meta` (kind, title, note, plan) puts the job in the list the
    UI polls, so it can show what's being made from any page."""
    job_id = uuid.uuid4().hex[:12]
    status = jobs[job_id] = Job(meta)

    def work():
        stop_with(status.stop)
        try:
            result = fn(status, *args) if with_status else fn(*args)
            status.update(status="done", result=result, ended=time.time())
        except Stopped:
            status.update(status="cancelled", ended=time.time())
        except Exception as e:  # surfaced to the UI as the job's error
            m = meta or {}
            why = record_error(e, status["stage"], job=m.get("kind", ""), plan=m.get("plan", ""), lesson=m.get("lesson", ""), title=m.get("title", ""))
            status.update(status="error", error=why, ended=time.time())

    threading.Thread(target=work, daemon=True).start()
    return job_id


@app.get("/api/sfx")
def sfx_manifest():
    """The video sound effects: which engine event plays which sound, and the files."""
    from . import sfx

    sfx.ensure()
    return sfx.manifest()


@app.get("/api/music")
def music_list():
    """The music bed's tracks (data/music), in the order music.pick counts them."""
    from . import music

    return {"tracks": [f"/api/music/{p.name}" for p in music.tracks()]}


@app.get("/api/music/{name}")
def music_file(name: str):
    from . import music

    path = next((p for p in music.tracks() if p.name == name), None)  # only a listed track, never a path
    if path is None:
        raise HTTPException(404, "no such track")
    return FileResponse(path, headers={"Cache-Control": "max-age=86400"})


@app.get("/api/sfx/{name}")
def sfx_file(name: str):
    from . import sfx

    if not re.fullmatch(r"[a-z-]+-\d\.wav", name):
        raise HTTPException(404, "no such sound")
    path = sfx.ensure() / name
    if not path.is_file():
        raise HTTPException(404, "no such sound")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/status")
def status():
    return {
        "vault": str(vault_profile.vault_path() or ""),
        "vault_ok": bool(vault_profile.vault_path() and vault_profile.vault_path().is_dir()),
        "vault_name": vault_profile.vault_path().name if vault_profile.vault_path() else "",
        # first run: nothing saved yet, so setup (pick the vault, what to include) comes first
        "setup": vault_profile.current() is None or not vault_profile.PATH.exists(),
        "profile_source": (vault_profile.current().source if vault_profile.current() else ""),
        "llm": llm.backend_name(),
        "model": llm.model_label(),
        "tts": tts.available(),
        "tts_default": tts.default_provider(),
        "voices": tts.voices(),
        "video_speed": exporter.SPEED,  # exported videos play this fast; the player starts there too
        # per voice: ElevenLabs paces itself (1x), the others play a little faster
        "video_speeds": {p: exporter.speed_for(p) for p in tts.available()},
        # every voice to choose from, for a provider with more than a female and a male one
        "voice_options": {p: tts.voice_options(p) for p in ("voicestudio", "phonon", "qwen") if p in tts.available()},
        "secretary": secretary.status(),
        "warm_voice": tts.warm_voice(),  # logged with each viewing, so the video stats can compare reads
    }


# ---------------------------------------------------------------- settings (.env)

# loopback only: these read and write API keys, even if engram is served on the network
_LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


def _local_only(request: Request) -> None:
    if (request.client.host if request.client else "") not in _LOCAL:
        raise HTTPException(403, "Settings can only be changed on the computer engram runs on")


@app.get("/api/settings")
def get_settings(request: Request):
    from . import options

    _local_only(request)
    return options.describe()


@app.post("/api/settings")
def save_settings(request: Request, req: dict = Body()):
    from . import options

    _local_only(request)
    try:
        out = options.save(req.get("values") or {})
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {**options.describe(), **out}


@app.post("/api/settings/elevenlabs/voices")
def elevenlabs_voices(request: Request, req: dict = Body(default={})):
    from . import options

    _local_only(request)
    try:
        return {"voices": options.elevenlabs_voices(req.get("key") or "")}
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- setup (vault profile)


class SetupPath(BaseModel):
    path: str


@app.get("/api/setup")
def setup_info():
    from . import analyze

    p = vault_profile.current()
    return {"profile": p.model_dump() if p else None, "saved": vault_profile.PATH.exists(), "known": analyze.known_vaults()}


@app.post("/api/setup/analyze")
def setup_analyze(req: SetupPath):
    """Scan a vault's structure and propose a profile, with a preview of what it would show."""
    from . import analyze

    root = Path(req.path.strip()).expanduser()
    if not root.is_dir():
        raise HTTPException(400, f"No folder at {root}")
    if not any(root.rglob("*.md")):
        raise HTTPException(400, f"{root} has no Markdown notes")

    def work():
        p, scan = analyze.infer(root)
        return {"profile": p.model_dump(), "preview": analyze.preview(p), "scanned": scan["notes"]}

    return {"job": _run_job(work, meta={"kind": "setup", "title": f"Analyzing {root.name}", "note": ""})}


@app.post("/api/setup/preview")
def setup_preview(req: dict):
    from . import analyze

    try:
        p = vault_profile.Profile.model_validate(req.get("profile") or {})
    except ValueError as e:
        raise HTTPException(400, f"Those rules aren't valid: {str(e)[:300]}")
    if not p.root.is_dir():
        raise HTTPException(400, f"No folder at {p.root}")
    return {"profile": p.model_dump(), "preview": analyze.preview(p)}


@app.post("/api/setup/save")
def setup_save(req: dict):
    try:
        p = vault_profile.Profile.model_validate(req.get("profile") or {})
    except ValueError as e:
        raise HTTPException(400, f"Those rules aren't valid: {str(e)[:300]}")
    if not p.root.is_dir():
        raise HTTPException(400, f"No folder at {p.root}")
    vault_profile.save(p)
    return {"ok": True}


@app.get("/api/vault/tree")
def vault_tree():
    vault = _vault()
    if not vault.exists():
        raise HTTPException(404, f"Vault not found at {vault.root}")
    return vault.tree()


@app.get("/api/vault/note")
def vault_note(name: str):
    vault = _vault()
    note = vault.read(name)
    if note is None:
        raise HTTPException(404, "note not found")
    if note["hub"]:
        note["units"] = hub_units(vault, note["body"], name)
    note["obsidian_url"] = f"obsidian://open?vault={quote(vault.root.name)}&file={quote(name)}"
    return note


class NewCourse(BaseModel):
    topic: str
    goal: str = ""  # what the learner wants from it, in their words
    size: str = "full"  # quick | full | deep (learn.SIZES)


class CourseChoices(BaseModel):
    name: str = ""
    sources: list[str] | None = None  # source ids to keep; None keeps every one that could be read
    lectures: list[str] | None = None  # "unit.lecture" (from 0) to keep; None keeps them all


def _course(course_id: str) -> learn.Course:
    c = learn.get(course_id)
    if c is None:
        raise HTTPException(404, "no such course")
    return c


def _course_out(c: learn.Course) -> dict:
    return {**c.model_dump(), "busy": c.id in learn.RUNNING, "kinds": learn.KINDS}


def _course_job(c: learn.Course, fn, title: str) -> dict:
    learn.RUNNING.add(c.id)  # before the thread starts, so the page opens already following it
    return {"id": c.id, "job": _run_job(fn, with_status=True, meta={"kind": "learn", "title": title, "note": "", "learn": c.id})}


@app.get("/api/learn")
def list_courses():
    """Courses being put together from official sources (finished ones are in the vault)."""
    return [_course_out(c) for c in learn.all_courses() if c.status != "done"]


@app.post("/api/learn")
def start_course(req: NewCourse):
    """Search the web for official sources on a topic, read them, and plan a course for review."""
    _vault()
    try:
        c = learn.start(req.topic, req.goal, req.size)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _course_job(c, lambda status: learn.research(c.id, status), f"Sources for {c.topic}")


@app.get("/api/learn/{course_id}")
def get_course(course_id: str):
    return _course_out(_course(course_id))


@app.post("/api/learn/{course_id}/search")
def search_again(course_id: str):
    c = _course(course_id)
    if c.id in learn.RUNNING or c.status not in ("searching", "review"):
        raise HTTPException(409, "This course is already being made.")
    c.status, c.error = "searching", ""
    learn.save(c)
    return _course_job(c, lambda status: learn.research(c.id, status), f"Sources for {c.topic}")


@app.post("/api/learn/{course_id}/write")
def write_course(course_id: str, req: CourseChoices):
    """Write the reviewed course into the vault; on one that stopped partway, carry on."""
    c, vault = _course(course_id), _vault()
    if c.id in learn.RUNNING:
        raise HTTPException(409, "This course is already being made.")
    if c.status != "writing":
        try:
            c = learn.choose(c, vault, req.name, req.sources, req.lectures)
        except ValueError as e:
            raise HTTPException(400, str(e))
    return _course_job(c, lambda status: learn.write(c.id, vault, status), f"Writing {c.name}")


@app.delete("/api/learn/{course_id}")
def delete_course(course_id: str):
    """Forget a course that isn't in the vault yet, and stop making it."""
    _course(course_id)
    learn.delete(course_id)
    return {"ok": True}


class NewLesson(BaseModel):
    note: str
    section: str = ""
    focus: str = ""
    video: bool = True  # False: guided problems and practice only
    narrator: str = ""  # a VoiceStudio voice to render the narration in once it's made (narration.py)


@app.post("/api/lessons")
def create_lesson(req: NewLesson):

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        lesson = store.save(generate(_vault(), req.note, req.section, req.focus, log=stage, video=req.video))
        _register(lesson)
        narration.after_generate(lesson, req.narrator)
        return {"id": lesson.id, "title": lesson.title}

    job_id = _run_job(work, with_status=True, meta={"kind": "lesson", "title": req.section or req.note, "note": req.note})
    return {"job": job_id}


@app.get("/api/usage")
def usage_summary():
    """What the Claude calls cost, totaled per lesson (its tag) and per model, newest lessons first."""
    by_tag: dict[str, dict] = {}
    if llm.USAGE.exists():
        for line in llm.USAGE.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t_ = by_tag.setdefault(r.get("tag") or "(untagged)", {"calls": 0, "in": 0, "out": 0, "cost": 0.0, "models": {}, "last": ""})
            t_["calls"] += 1
            t_["in"] += r.get("in", 0) + r.get("cache_read", 0) + r.get("cache_write", 0)
            t_["out"] += r.get("out", 0)
            t_["cost"] += r.get("cost") or 0
            t_["models"][r.get("model", "?")] = t_["models"].get(r.get("model", "?"), 0) + (r.get("cost") or 0)
            t_["last"] = r.get("at", "")
    return sorted(({"tag": k, **v, "cost": round(v["cost"], 4)} for k, v in by_tag.items()), key=lambda x: x["last"], reverse=True)


@app.get("/api/jobs")
def active_jobs():
    """Jobs the UI shows: everything running, plus what finished in the last ten minutes (so a
    page that was elsewhere can still tell the learner it's ready)."""
    cutoff = time.time() - 600
    out = []
    live_plans = {p.id for p in plans.all_plans()}
    for jid, j in list(jobs.items()):
        if not j.get("meta") or j["status"] == "cancelled" or (j["status"] != "running" and j.get("ended", 0) < cutoff):
            continue
        # a finished job for a plan that was deleted since has nothing left to show
        if j["status"] != "running" and j["meta"].get("plan") and j["meta"]["plan"] not in live_plans:
            continue
        out.append({"id": jid, **j["meta"], "status": j["status"], "stage": j.get("stage", ""),
                    "progress": _job_progress(j), "elapsed": round(time.time() - j["started"]), "result": j.get("result"), "error": j.get("error"),
                    "can_cancel": j["status"] == "running" and j["meta"].get("kind") in CANCELS | PLAN_JOBS, "stopping": _stopping(j), **_making(j)})
    return out


def _stopping(j: dict) -> bool:
    if j["status"] != "running":
        return False
    plan = plans.STOPS.get(j["meta"].get("plan")) if j["meta"].get("kind") in PLAN_JOBS else None
    return bool(plan and plan.is_set()) or (isinstance(j, Job) and j.stop.is_set())


def _making(j: dict) -> dict:
    """For a job making a plan's lessons (its `keys`): the one lesson's step, or how many of them are
    ready, and whether any is paused for the usage limit."""
    keys = j["meta"].get("keys")
    p = plans.get(j["meta"]["plan"]) if keys and j["status"] == "running" else None
    if p is None:
        return {}
    stages = plans.lesson_stages(p.id)
    mine = [l for l in p.lessons if l.key in keys]
    if len(mine) == 1:
        return {"stage": stages.get(mine[0].key) or ("Writing the unit test" if mine[0].status == "ready" else "")}
    return {"lessons_ready": sum(l.status == "ready" for l in mine), "lessons_total": len(mine),
            "stage": next((m for l in mine if "paused" in (m := stages.get(l.key, ""))), "")}


def _job_progress(j: dict) -> int:
    """The one percentage of a job. The plan page shows this number too (plans.build_progress and
    regen_progress), so the sidebar and the page always agree."""
    if j["status"] != "running":
        return 100
    if j["meta"].get("kind") == "regen":
        return plans.regen_progress(j["meta"]["plan"])
    if j["meta"].get("keys"):
        p = plans.get(j["meta"]["plan"])
        return plans.build_progress(p, j["meta"]["keys"]) if p else 0
    if j.get("pct") is not None:
        return j["pct"]
    return stage_progress(j.get("stage", ""))


class NewUnit(BaseModel):
    note: str  # a hub (with `unit`) or a note split by its lecture headings
    unit: str = ""
    focus: str = ""
    video: bool = True  # False: every lecture with questions only
    make: str = ""  # "full" | "questions" | "youtube" (overrides `video`)
    generate: bool = True  # False: set the unit up; its lessons are made one at a time from its page
    narrator: str = ""  # a VoiceStudio voice to render the narration in once it's made (narration.py)


@app.post("/api/units")
def create_unit(req: NewUnit):
    """A whole unit note: a plan with a lesson per lecture and a unit test, built in the background."""
    # the same unit again (e.g. picking more lessons of a class with no units) reuses its plan
    title = f"{req.note} · {req.unit}" if req.unit else req.note
    same = next((p for p in plans.all_plans() if p.kind == "unit" and p.title == title), None)
    if same is not None and not req.generate:
        try:  # lectures the note has gained since the plan was made
            plans.add_lectures(_vault(), same.id, req.note, req.unit)
        except (KeyError, ValueError):
            pass  # the note moved: the plan still has what it was made with
        return {"plan": same.id, "existing": True}
    try:
        plan = plans.create_unit(_vault(), req.note, req.unit, req.focus, videos=req.video and req.make != "questions", make=req.make)
    except KeyError:
        raise HTTPException(404, "note not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    if req.narrator:
        narration.PLAN_VOICE[plan.id] = req.narrator
    if not req.generate:
        return {"plan": plan.id}
    plans.BUILDING.add(plan.id)  # before the thread starts, so the plan page opens already polling
    _run_job(plans.build, plan.id, settings.jobs, lambda m: None, meta={"kind": "unit", "title": plan.title, "note": req.note, "plan": plan.id,
                                                                               "keys": [l.key for l in plan.lessons]})
    return {"plan": plan.id}


@app.post("/api/plans/{plan_id}/stop")
def stop_plan(plan_id: str):
    """Stop making this unit's lessons (each stops at its next step; nothing made so far is lost)."""
    _plan(plan_id)
    if not plans.stop(plan_id):
        raise HTTPException(400, "Nothing in this unit is being made right now.")
    return {"ok": True}


class MakeLessons(BaseModel):
    keys: list[str]  # the lessons picked on the unit page
    make: str = ""  # "full" | "questions" | "youtube"; empty: the unit's choice
    narrator: str = ""  # a VoiceStudio voice to render the narration in once it's made (narration.py)


@app.post("/api/plans/{plan_id}/make")
def make_plan_lessons(plan_id: str, req: MakeLessons):
    """Make the lessons picked on a unit's page, all as one kind (a full lesson, questions only, or
    only the YouTube video). Picking every lesson also writes the unit test."""
    p = _plan(plan_id)
    if req.make and req.make not in ("full", "questions", "youtube"):
        raise HTTPException(400, "make is full, questions or youtube")
    if plans.STOPS.get(plan_id) and plans.STOPS[plan_id].is_set():
        raise HTTPException(409, "This unit is still stopping; try again in a moment.")
    todo = [l.key for l in p.lessons if l.key in req.keys and l.status != "ready" and (plan_id, l.key) not in plans.ACTIVE]
    if not todo:
        raise HTTPException(400, "Pick at least one lesson that isn't made yet.")
    if req.narrator:
        narration.PLAN_VOICE[plan_id] = req.narrator
    if req.make:
        with plans.editing(plan_id) as plan:
            for l in plan.lessons:
                if l.key in todo:
                    l.make = req.make
    everything = all(l.status == "ready" or l.key in todo for l in p.lessons)
    names = [l.section or l.note for l in p.lessons if l.key in todo]
    title = p.title if everything else (names[0] if len(names) == 1 else f"{len(names)} lessons · {p.title}")
    run = (lambda: plans.build(plan_id, jobs=settings.jobs, log=lambda m: None, keys=todo)) if everything else \
        (lambda: plans.generate_pending(plan_id, jobs=settings.jobs, log=lambda m: None, keys=todo))
    job_id = _run_job(run, meta={"kind": "plan-lesson", "title": title, "note": p.lessons[0].note if p.lessons else "", "plan": plan_id, "keys": todo})
    return {"job": job_id, "making": todo}


@app.delete("/api/jobs/{job_id}")
def dismiss_job(job_id: str):
    """Hide a finished job (a failed one stays in the sidebar until dismissed or ten minutes pass)."""
    j = jobs.get(job_id)
    if j and j["status"] != "running":
        jobs.pop(job_id, None)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    """Stop a job now: a video being made, changed or rendered, a unit's lessons. What was there before it
    (the old video, the last good render) stays."""
    j = jobs.get(job_id)
    if j is None or j["status"] != "running":
        raise HTTPException(409, "That already finished.")
    meta = j.get("meta") or {}
    if meta.get("kind") in PLAN_JOBS:
        if not plans.stop(meta["plan"]):
            raise HTTPException(409, "No lesson is being made right now, so there's nothing to stop.")
    elif meta.get("kind") in CANCELS:
        j.stop.set()
    else:
        raise HTTPException(400, "This one can't be cancelled.")
    return {"ok": True}


@app.post("/api/jobs/wake")
def wake_jobs():
    """Resume now: every job paused for the usage limit stops waiting (the limit was reset early)."""
    wake_paused()
    return {"ok": True}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "unknown job")
    return jobs[job_id]


@app.get("/api/lessons")
def list_lessons():
    counts, progress = srs.counts(), srs.progress()
    return [{**l, "srs": counts.get(l["id"], {"cards": 0, "due": 0}), "done": progress.get(l["id"], [])} for l in store.list()]


def _check_imported_lesson(lesson: Lesson, existing: Lesson | None):
    exclude = {"practice": {"__all__": {"id"}}}
    if existing and existing.model_dump(exclude=exclude) != lesson.model_dump(exclude=exclude):
        raise HTTPException(409, f'A different lesson named "{existing.title}" already uses this ID.')


@app.post("/api/lessons/import")
def import_lesson(data: object = Body()):
    try:
        lesson = Lesson.model_validate(data)
    except ValidationError as e:
        raise HTTPException(422, "This file is not an Engram lesson.") from e
    lesson.id = lesson.id or slug(lesson.title)
    with _lesson_import_lock:
        try:
            existing = store.get(lesson.id)
        except KeyError as e:
            raise HTTPException(422, "Invalid lesson ID in the export.") from e
        if existing is None:
            # Review cards get local IDs, independent of the sender's database.
            for card in lesson.practice:
                card.id = ""
            store.save(lesson)
        else:
            _check_imported_lesson(lesson, existing)
            lesson = existing
        _register(lesson)
    return {"id": lesson.id, "title": lesson.title, "created": existing is None}


class UnitExport(BaseModel):
    format: Literal["engram-unit-v1"]
    plan: Plan
    lessons: list[Lesson]
    exams: list[Exam]


@app.get("/api/plans/{plan_id}/export/engram")
def export_unit(plan_id: str):
    plan = _plan(plan_id)
    if plan.kind != "unit":
        raise HTTPException(400, "Choose a unit to export.")
    lesson_ids = dict.fromkeys(entry.lesson_id for entry in plan.lessons if entry.lesson_id)
    exam_ids = dict.fromkeys(session.exam_id for session in plan.sessions if session.exam_id)
    for session in plan.sessions:
        session.calendar_uid = ""
    for entry in plan.lessons:
        entry.status = "ready" if entry.lesson_id else "pending"
        entry.error = entry.last_error = ""
    bundle = UnitExport(format="engram-unit-v1", plan=plan,
                        lessons=[_lesson(key) for key in lesson_ids], exams=[_exam(key) for key in exam_ids])
    return Response(bundle.model_dump_json(), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{plan_id}.unit.engram.json"'})


@app.post("/api/units/import")
def import_unit(bundle: UnitExport):
    plan = bundle.plan
    lesson_ids = [lesson.id for lesson in bundle.lessons]
    exam_ids = [exam.id for exam in bundle.exams]
    keys = {entry.key for entry in plan.lessons}
    if (plan.kind != "unit" or any(not re.fullmatch(r"[a-z0-9-]{1,240}", key) for key in [plan.id, *lesson_ids, *exam_ids])
            or len(keys) != len(plan.lessons) or any(set(s.lessons) - keys for s in plan.sessions)
            or len(set(lesson_ids)) != len(lesson_ids) or len(set(exam_ids)) != len(exam_ids)
            or set(lesson_ids) != {entry.lesson_id for entry in plan.lessons if entry.lesson_id}
            or set(exam_ids) != {s.exam_id for s in plan.sessions if s.exam_id}):
        raise HTTPException(422, "The unit contains invalid or missing references.")
    for session in plan.sessions:
        session.calendar_uid = ""
    for exam in bundle.exams:
        exam.plan_id = plan.id
    with _lesson_import_lock:
        existing = plans.get(plan.id)
        if existing and existing != plan:
            raise HTTPException(409, "A different unit already uses this ID.")
        for lesson in bundle.lessons:
            _check_imported_lesson(lesson, store.get(lesson.id))
        for exam in bundle.exams:
            saved = plans.get_exam(exam.id)
            if saved and saved != exam:
                raise HTTPException(409, f'A different exam already uses the ID for "{exam.title}".')
        for lesson in bundle.lessons:
            import_lesson(lesson)
        for exam in bundle.exams:
            plans._write(plans.EXAMS / f"{exam.id}.json", exam)
        if not existing:
            plans.create(plan)
    return {"id": plan.id, "created": existing is None}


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
    from .parts import fill

    lesson = _lesson(lesson_id)
    if lesson.video:
        fill(lesson.video)  # every scene's part, grouped now for a video planned before parts
    return lesson


@app.get("/api/drafts/{token}")
def get_draft(token: str):
    """Storyboards being verified (the filmstrip renderer loads them)."""
    from .video import DRAFTS

    path = DRAFTS / f"{token}.json"
    if not re.fullmatch(r"[a-f0-9]{12}", token) or not path.exists():
        raise HTTPException(404, "no such draft")
    return json.loads(path.read_text(encoding="utf-8"))


@app.delete("/api/lessons/{lesson_id}")
def delete_lesson(lesson_id: str):
    with _lesson_import_lock:
        lesson = _lesson(lesson_id)
        # a YouTube video's shorts exist to promote it: they go with it
        for sid in [lesson_id, *lesson.shorts]:
            store.delete(sid)
            srs.remove_lesson(sid)
            watch.remove_lesson(sid)
        parent = store.get(lesson.short_of) if lesson.short_of else None
        if parent and lesson_id in parent.shorts:  # one short deleted: its video stops listing it
            parent.shorts.remove(lesson_id)
            store.save(parent)
    return {"ok": True}


class Phase(BaseModel):
    phase: str


@app.post("/api/lessons/{lesson_id}/progress")
def mark_progress(lesson_id: str, req: Phase):
    if req.phase not in ("visualize", "guided", "practice"):
        raise HTTPException(400, "bad phase")
    srs.mark(lesson_id, req.phase)
    # finishing a lesson's last phase closes its session, wherever the lesson was opened from
    return {"ok": True, "closed": [{"plan": p, "session": sid} for p, sid in plans.close_finished_sessions(lesson_id)]}


class Position(BaseModel):
    beat: int
    checks: dict[str, bool] = {}


@app.get("/api/lessons/{lesson_id}/position")
def get_position(lesson_id: str):
    return srs.position(lesson_id)


@app.put("/api/lessons/{lesson_id}/position")
def set_position(lesson_id: str, req: Position):
    _lesson(lesson_id)
    srs.set_position(lesson_id, req.beat, req.checks)
    return {"ok": True}


class CheckAnswer(BaseModel):
    scene: int
    right: bool
    variant: bool = False  # the second question, asked after a miss


def _scene_check(lesson: Lesson, scene: int):
    if not lesson.video or not 0 <= scene < len(lesson.video.scenes) or not lesson.video.scenes[scene].check:
        raise HTTPException(404, "that scene has no quick check")
    return lesson.video.scenes[scene].check


@app.post("/api/lessons/{lesson_id}/checks")
def answer_check(lesson_id: str, req: CheckAnswer):
    """A quick check answered in the video joins the lesson's practice cards, scheduled by the answer."""
    lesson = _lesson(lesson_id)
    if lesson.youtube:
        return {"ok": True}  # a YouTube-only video has no practice
    ck = _scene_check(lesson, req.scene)
    if req.variant:
        if not ck.variant:
            raise HTTPException(409, "that check has no second question yet")
        ck = ck.variant
    card = {"id": f"{lesson_id}-check-{req.scene}{'-v' if req.variant else ''}", "type": "mcq", "prompt": ck.question,
            "choices": ck.choices, "pictures": ck.pictures, "answer": ck.answer, "explanation": ck.explanation}
    return srs.answer_check(lesson_id, card, req.right)


class Events(BaseModel):
    session: str
    events: list[dict]


@app.post("/api/lessons/{lesson_id}/events")
def video_events(lesson_id: str, req: Events):
    """How a learner watched: scenes reached, pauses, rewinds, guesses, answers (engram/watch.py)."""
    _lesson(lesson_id)
    return {"logged": watch.log(lesson_id, req.session, req.events)}


@app.get("/api/lessons/{lesson_id}/stats")
def video_stats(lesson_id: str):
    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(404, "This lesson has no video.")
    from .parts import fill

    fill(lesson.video)
    out = watch.stats(lesson_id, len(lesson.video.scenes))
    for row, sc in zip(out["scenes"], lesson.video.scenes):
        row.update(heading=sc.heading, kind=sc.kind, part=sc.part)
    return out


_reflect_lock = threading.Lock()


def _part_prompt(lesson: Lesson, part: int) -> dict:
    """A part's self-explanation prompt and rubric: as planned, else written once and kept beside
    the lesson (not in it, so its renders don't go out of date)."""
    from .parts import fill

    video = fill(lesson.video)
    if not 1 <= part <= len(video.parts):
        raise HTTPException(404, "no such part")
    planned = video.parts[part - 1]
    if planned.prompt and planned.rubric:
        return {"prompt": planned.prompt, "rubric": planned.rubric, "title": planned.title}
    narration = " ".join(b.narration for sc in video.scenes if sc.part == part and sc.kind == "concept" for b in sc.beats)
    key = hashlib.sha256(narration.encode()).hexdigest()[:16]
    cache = settings.data / "reflect" / f"{lesson.id}.json"
    with _reflect_lock:
        saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
        got = saved.get(str(part))
        if not got or got.get("key") != key:
            try:
                got = {**watch.write_prompt(narration), "key": key}
            except llm.LLMError as e:
                raise HTTPException(502, str(e)) from e
            saved[str(part)] = got
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    return {"prompt": got["prompt"], "rubric": got["rubric"], "title": planned.title}


@app.get("/api/lessons/{lesson_id}/parts/{part}")
def part_prompt(lesson_id: str, part: int):
    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(404, "This lesson has no video.")
    got = _part_prompt(lesson, part)
    return {"prompt": got["prompt"], "title": got["title"]}


class Reflection(BaseModel):
    answer: str


@app.post("/api/lessons/{lesson_id}/parts/{part}/reflect")
def reflect(lesson_id: str, part: int, req: Reflection):
    """Grade a self-explanation at a part break against the part's rubric, and keep it for the debrief."""
    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(404, "This lesson has no video.")
    answer = req.answer.strip()
    if not answer:
        raise HTTPException(400, "Write a sentence or two first.")
    got = _part_prompt(lesson, part)
    try:
        return watch.grade(lesson_id, part, got["prompt"], got["rubric"], answer[:2000])
    except llm.LLMError as e:
        raise HTTPException(502, str(e)) from e


@app.get("/api/plans/{plan_id}/reflections")
def plan_reflections(plan_id: str):
    """The learner's self-explanations in a plan's lessons, for its debrief."""
    plan = _plan(plan_id)
    ids = [e.lesson_id for e in plan.lessons if e.lesson_id]
    titles = {i: (store.get(i).title if store.get(i) else i) for i in ids}
    prompts = {}
    out = []
    for r in watch.reflections(ids):
        lesson = store.get(r["lesson_id"])
        if lesson is None or not lesson.video:
            continue
        k = (r["lesson_id"], r["part"])
        if k not in prompts:
            try:
                prompts[k] = _part_prompt(lesson, r["part"])["prompt"]
            except HTTPException:
                prompts[k] = ""
        out.append({**r, "title": titles.get(r["lesson_id"], ""), "prompt": prompts[k]})
    return out


_variant_lock = threading.Lock()


@app.post("/api/lessons/{lesson_id}/checks/{scene}/variant")
def check_variant(lesson_id: str, scene: int):
    """The second question for a missed check; an older video's is written now and kept in the lesson."""
    from .video import check_variant as write_variant
    ck = _scene_check(_lesson(lesson_id), scene)
    if ck.variant:
        return ck.variant.model_dump()
    try:
        variant = write_variant(_lesson(lesson_id), scene)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    with _variant_lock:
        lesson = _lesson(lesson_id)  # re-read: the file may have changed while the question was written
        lesson.video.scenes[scene].check.variant = variant
        store.save(lesson)
    return variant.model_dump()


class FixNote(BaseModel):
    """A problem spotted while watching a lesson's video, pinned to where it showed."""
    text: str
    scene: int
    beat: int
    at: float = 0  # seconds into the lesson, as the player counts them
    heading: str = ""  # the scene's heading
    narration: str = ""  # the line on screen when the note was made
    word: int = -1  # the caption word it was on


_notes_lock = threading.Lock()


def _notes_path(lesson_id: str) -> Path:
    if not re.fullmatch(r"[\w.-]+", lesson_id):
        raise HTTPException(400, "bad lesson id")
    return settings.data / "notes" / f"{lesson_id}.json"


def _read_notes(lesson_id: str) -> list[dict]:
    path = _notes_path(lesson_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _write_notes(lesson_id: str, notes: list[dict]) -> None:
    path = _notes_path(lesson_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(notes, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


@app.get("/api/lessons/{lesson_id}/notes")
def get_notes(lesson_id: str):
    return _read_notes(lesson_id)


@app.post("/api/lessons/{lesson_id}/notes")
def add_note(lesson_id: str, req: FixNote):
    lesson = _lesson(lesson_id)
    if not req.text.strip():
        raise HTTPException(400, "empty note")
    note = {"id": uuid.uuid4().hex[:8], **req.model_dump(), "text": req.text.strip(),
            "lesson_title": lesson.title, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "resolved": False}
    with _notes_lock:
        notes = _read_notes(lesson_id)
        notes.append(note)
        notes.sort(key=lambda n: (n["scene"], n["beat"], n["at"]))
        _write_notes(lesson_id, notes)
    return note


class NotePatch(BaseModel):
    text: str | None = None
    resolved: bool | None = None


@app.patch("/api/lessons/{lesson_id}/notes/{note_id}")
def edit_note(lesson_id: str, note_id: str, req: NotePatch):
    with _notes_lock:
        notes = _read_notes(lesson_id)
        note = next((n for n in notes if n["id"] == note_id), None)
        if note is None:
            raise HTTPException(404, "no such note")
        if req.text is not None and req.text.strip():
            note["text"] = req.text.strip()
        if req.resolved is not None:
            note["resolved"] = req.resolved
        _write_notes(lesson_id, notes)
    return note


@app.delete("/api/lessons/{lesson_id}/notes/{note_id}")
def delete_note(lesson_id: str, note_id: str):
    with _notes_lock:
        notes = _read_notes(lesson_id)
        _write_notes(lesson_id, [n for n in notes if n["id"] != note_id])
    return {"ok": True}


class ChatReq(BaseModel):
    messages: list[dict]  # [{role: "user" | "assistant", text}]
    phase: str = ""  # visualize | guided | practice
    screen: str = ""  # what the learner sees right now


@app.post("/api/lessons/{lesson_id}/chat")
def lesson_chat(lesson_id: str, req: ChatReq):
    """The lesson tutor: a reply to the learner's question about this lesson's material."""
    from . import chat

    lesson = _lesson(lesson_id)
    try:
        return {"reply": chat.answer(lesson, req.messages, req.phase, req.screen, _vault())}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except llm.LimitError as e:
        raise HTTPException(429, "The Claude usage limit is reached; the tutor can answer again once it resets.") from e
    except llm.LLMError as e:
        raise HTTPException(502, f"The tutor couldn't answer: {str(e)[:200]}") from e


class NewYouTube(BaseModel):
    note: str
    section: str = ""
    focus: str = ""
    narrator: str = ""  # a VoiceStudio voice to render the narration in once it's made (narration.py)


@app.post("/api/youtube")
def create_youtube(req: NewYouTube):
    """Just a video for YouTube: no guided problems or practice. Preview it, revise it, then render it."""

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        vault, videos = _vault(), []
        note = vault.read(req.note) if not req.section and not req.focus else None
        if note and note["lectures"]:  # a note with more than one video's worth becomes several, so none of it is left out
            stage("Choosing what each video teaches")
            videos = split_note(strip_for_prompt(note["body"]), note["lectures"])
        made = []
        for n, v in enumerate(videos or [{"title": req.section, "teaches": []}], 1):
            say = (lambda m, n=n: stage(f"Video {n} of {len(videos)}: {m}")) if len(videos) > 1 else stage
            lesson = generate_youtube(vault, req.note, v["title"], req.focus, log=say, shorts=False, teaches=v["teaches"])
            narration.after_generate(lesson, req.narrator)
            make_shorts(lesson.id)  # its own job: the video can be previewed while the shorts are made
            made.append(lesson)
        return {"id": made[0].id, "title": made[0].title}

    job_id = _run_job(work, with_status=True, meta={"kind": "lesson", "title": f"YouTube: {req.section or req.note}", "note": req.note})
    return {"job": job_id}


@app.post("/api/lessons/{lesson_id}/shorts")
def make_shorts(lesson_id: str):
    """Six vertical shorts for a YouTube video that has none yet (or more, after some failed)."""
    from .lessons import add_shorts

    lesson = _lesson(lesson_id)
    if not lesson.youtube or not lesson.video or lesson.short_of:
        raise HTTPException(400, "Shorts are made for a YouTube video.")

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        done = add_shorts(_vault(), _lesson(lesson_id), log=stage)
        return {"id": done.id, "title": done.title}

    job_id = _run_job(work, with_status=True, meta={"kind": "shorts", "title": f"Shorts: {lesson.title}", "note": lesson.source_note, "lesson": lesson_id})
    return {"job": job_id}


class Revision(BaseModel):
    notes: str
    scene: int | None = None  # 1-based; none means the whole video


@app.post("/api/lessons/{lesson_id}/revise")
def revise_lesson_video(lesson_id: str, req: Revision):
    """Change a finished video from the creator's notes, then re-verify it."""
    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(400, "This lesson has no video to change.")
    if not req.notes.strip():
        raise HTTPException(400, "Say what should change.")
    if req.scene is not None and not 1 <= req.scene <= len(lesson.video.scenes):
        raise HTTPException(400, "No such scene.")
    if any(j["status"] == "running" and (j.get("meta") or {}).get("kind") == "video" and j["meta"].get("lesson") == lesson_id for j in jobs.values()):
        raise HTTPException(409, "This video is already being changed.")

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        fresh = revise_video(_vault(), lesson, req.notes, req.scene, log=stage)
        return {"id": fresh.id, "title": fresh.title}

    job_id = _run_job(work, with_status=True, meta={"kind": "video", "title": f"Changing: {lesson.title}", "note": lesson.source_note, "lesson": lesson_id})
    return {"job": job_id}


@app.post("/api/lessons/{lesson_id}/redraw")
def redraw_lesson_video(lesson_id: str):
    """Redraw a finished video's pictures (and its shorts') with the words kept, so re-exporting
    reuses the recorded voice."""
    from .lessons import redraw_video

    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(400, "This lesson has no video to redraw.")
    if any(j["status"] == "running" and (j.get("meta") or {}).get("kind") == "video" and j["meta"].get("lesson") == lesson_id for j in jobs.values()):
        raise HTTPException(409, "This video is already being changed.")

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        done = redraw_video(_vault(), lesson, log=stage)
        return {"id": lesson.id, "title": lesson.title, "redrawn": len(done)}

    job_id = _run_job(work, with_status=True, meta={"kind": "video", "title": f"Redrawing: {lesson.title}", "note": lesson.source_note, "lesson": lesson_id})
    return {"job": job_id}


@app.get("/api/lessons/{lesson_id}/reveals")
def lesson_reveals(lesson_id: str):
    """What the YouTube export says and shows at each quick check (written once, then cached)."""
    lesson = _lesson(lesson_id)
    if not lesson.video:
        return {}
    return {str(si): c for si, c in exporter.reveals(lesson, log=lambda m: None).items()}


@app.post("/api/lessons/{lesson_id}/video")
def make_lesson_video(lesson_id: str):
    """Make the video for a lesson made with questions only, or make a new one for a lesson that has
    one (in the background, like a new lesson; the old video plays until the new one replaces it)."""
    lesson = _lesson(lesson_id)
    if not lesson.source_note:
        raise HTTPException(400, "This lesson has no source note to make a video from.")
    if any(j["status"] == "running" and (j.get("meta") or {}).get("kind") == "video" and j["meta"].get("lesson") == lesson_id for j in jobs.values()):
        raise HTTPException(409, "This lesson's video is already being made or changed.")
    if lesson.short_of:
        raise HTTPException(400, "A short is made from its video's plan: redraw it, or regenerate its video's shorts.")
    # a lesson in a unit is storyboarded with the unit's context, as when the unit made it
    context = next((p.context for p in plans.all_plans() if any(l.lesson_id == lesson_id for l in p.lessons)), "")

    def work(job):
        stage = lambda m: job.__setitem__("stage", m)
        fresh = add_video(_vault(), lesson, context, log=stage)
        return {"id": fresh.id, "title": fresh.title}

    title = f"{'New video' if lesson.video else 'Video'}: {lesson.title}"
    job_id = _run_job(work, with_status=True, meta={"kind": "video", "title": title, "note": lesson.source_note, "lesson": lesson_id})
    return {"job": job_id}


class ExportReq(BaseModel):
    voice: str = ""  # a narration provider; default: VoiceStudio while it's running, else the default voice
    gender: str = "female"
    voicestudio_voice: str = ""  # a voice id for a provider with a menu of voices (VoiceStudio, Qwen); else by gender
    again: bool = False  # a video's shorts: render the finished ones too
    theme: str = "atlas"  # the theme to render in (export.THEMES), optionally with its mode: "notebook-dark"
    sound_effects: bool = True  # whooshes, ticks and chimes on the video's events
    music: bool | None = None  # a quiet music bed under videos (music.py): on unless turned off
    music_shorts: bool | None = None  # a quiet music bed under shorts: on unless turned off


@app.get("/api/lessons/{lesson_id}/export/engram")
def export_engram_lesson(lesson_id: str):
    lesson = _lesson(lesson_id)
    return Response(
        lesson.model_dump_json(indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{lesson_id}.engram.json"'},
    )


@app.post("/api/lessons/{lesson_id}/export")
def export_lesson(lesson_id: str, req: ExportReq):
    """Render the lesson's video to an MP4 (+ captions and a description with chapters) for YouTube."""
    lesson = _lesson(lesson_id)
    if not lesson.video:
        raise HTTPException(400, "This lesson has no video to export.")
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        exporter.export(lesson_id, voice, req.gender, voicestudio_voice=req.voicestudio_voice, log=lambda m: job.__setitem__("stage", m),
                        progress=lambda p: job.__setitem__("pct", p), theme=req.theme, sound_effects=req.sound_effects, music=req.music, music_shorts=req.music_shorts)
        return {"id": lesson_id, "title": f"{lesson.title} (video)", "files": _export_files(lesson_id)}

    job_id = _run_job(work, meta={"kind": "export", "title": f"Exporting {lesson.title}", "note": lesson.source_note, "lesson": lesson_id},
                      with_status=True)
    return {"job": job_id, "voice": voice}


@app.get("/api/lessons/{lesson_id}/renders")
def lesson_renders(lesson_id: str, music_shorts: bool | None = None):
    """Which of a video's shorts are rendered and up to date, and whether its ZIP is."""
    _lesson(lesson_id)
    return exporter.renders(lesson_id, music_shorts)


@app.post("/api/lessons/{lesson_id}/export/shorts")
def export_shorts(lesson_id: str, req: ExportReq):
    """Render a YouTube video's shorts that aren't rendered yet or have changed. The video is left alone."""
    lesson = _lesson(lesson_id)
    if not lesson.youtube or not lesson.shorts:
        raise HTTPException(400, "This video has no shorts to render.")
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        done = exporter.export_shorts(lesson_id, voice, req.gender, job, theme=req.theme, sound_effects=req.sound_effects,
                                      voicestudio_voice=req.voicestudio_voice, music=req.music, music_shorts=req.music_shorts, again=req.again)
        return {"id": lesson_id, "title": f"{lesson.title} (shorts)", "shorts": done}

    job_id = _run_job(work, meta={"kind": "export", "title": f"Rendering the shorts: {lesson.title}", "note": lesson.source_note,
                                  "lesson": lesson_id}, with_status=True)
    return {"job": job_id, "voice": voice}


@app.post("/api/lessons/{lesson_id}/export/everything")
def export_everything(lesson_id: str, req: ExportReq):
    """A YouTube video and its shorts, ready to upload: every MP4, thumbnail, caption file and
    description, and an upload checklist, in one ZIP."""
    lesson = _lesson(lesson_id)
    if not lesson.youtube or lesson.short_of or not lesson.video:
        raise HTTPException(400, "Export everything from the YouTube video's page.")
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        exporter.export_youtube(lesson_id, voice, req.gender, job, theme=req.theme, sound_effects=req.sound_effects,
                                voicestudio_voice=req.voicestudio_voice, music=req.music, music_shorts=req.music_shorts)
        return {"id": lesson_id, "title": f"{lesson.title} (everything for YouTube)", "files": _export_files(lesson_id)}

    job_id = _run_job(work, meta={"kind": "export", "title": f"Exporting everything: {lesson.title}", "note": lesson.source_note,
                                  "lesson": lesson_id}, with_status=True)
    return {"job": job_id, "voice": voice}


@app.post("/api/lessons/{lesson_id}/publish")
def publish_lesson(lesson_id: str, req: ExportReq):
    """Render a YouTube video and its shorts (or one short), then upload them to the channel, each
    scheduled for the next free slot of its kind (engram/youtube.py)."""
    lesson = _lesson(lesson_id)
    if not lesson.youtube or not lesson.video:
        raise HTTPException(400, "Only a YouTube video or short can be published.")
    st = youtube.status()
    if not st["connected"]:
        raise HTTPException(400, "Connect your YouTube channel in Settings › YouTube first.")
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        posts = exporter.publish_youtube(lesson_id, voice, req.gender, job, theme=req.theme, sound_effects=req.sound_effects,
                                         voicestudio_voice=req.voicestudio_voice, music=req.music, music_shorts=req.music_shorts)
        return {"id": lesson_id, "title": f"{lesson.title} (on the YouTube schedule)", "posts": posts}

    job_id = _run_job(work, meta={"kind": "publish", "title": f"Publishing {lesson.title}", "note": lesson.source_note,
                                  "lesson": lesson_id}, with_status=True)
    return {"job": job_id, "voice": voice}


@app.get("/api/youtube")
def youtube_info(request: Request):
    _local_only(request)
    youtube.refresh_published()
    return {**youtube.status(), "schedule": youtube.schedule(), "queue": youtube.queue()}


@app.get("/api/youtube/posts")
def youtube_posts(lessons: str = ""):
    """The queue's posts for these lessons (comma-separated ids)."""
    youtube.refresh_published()
    return youtube.for_lessons([x for x in lessons.split(",") if x])


@app.put("/api/youtube/schedule")
def youtube_schedule(request: Request, req: dict = Body()):
    _local_only(request)
    try:
        return youtube.save_schedule(req)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/youtube/connect")
def youtube_connect(request: Request):
    _local_only(request)
    try:
        return RedirectResponse(youtube.auth_url())
    except youtube.YouTubeError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/youtube/callback")
def youtube_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    _local_only(request)
    if error or not code:
        return RedirectResponse(f"/#/settings/youtube?yt={quote(error or 'cancelled')}")
    try:
        youtube.finish_auth(code, state)
    except youtube.YouTubeError as e:
        return RedirectResponse(f"/#/settings/youtube?yt={quote(str(e))}")
    return RedirectResponse("/#/settings/youtube?yt=connected")


@app.post("/api/youtube/disconnect")
def youtube_disconnect(request: Request):
    _local_only(request)
    youtube.disconnect()
    return youtube.status()


@app.post("/api/youtube/retry")
def youtube_retry(request: Request):
    """Try the waiting uploads now (the quota was reset, or a failed one was fixed)."""
    _local_only(request)
    for e in youtube.queue():
        if e["status"] == "error" and e.get("video_id") == "" and Path(e.get("mp4", "")).is_file():
            youtube._update(e["id"], status="queued", error="")
    youtube.wake()
    return {"ok": True}


@app.put("/api/youtube/posts/{entry_id}")
def youtube_move(request: Request, entry_id: str, req: dict = Body()):
    _local_only(request)
    try:
        return youtube.reschedule(entry_id, str(req.get("publish_at") or ""))
    except youtube.YouTubeError as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/youtube/posts/{entry_id}")
def youtube_remove(request: Request, entry_id: str):
    _local_only(request)
    try:
        youtube.remove(entry_id)
    except youtube.YouTubeError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


@app.post("/api/plans/{plan_id}/export/youtube")
def export_unit_youtube(plan_id: str, req: ExportReq):
    plan = _plan(plan_id)
    if plan.kind != "unit" or not plan.lessons:
        raise HTTPException(400, "Choose a unit with lessons.")
    for entry in plan.lessons:
        if not entry.lesson_id or not _lesson(entry.lesson_id).video:
            raise HTTPException(400, f'Make the video for "{entry.note}" before exporting this unit.')
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        exporter.export_unit_videos(plan, voice, req.gender, job, theme=req.theme, sound_effects=req.sound_effects,
                                    voicestudio_voice=req.voicestudio_voice, music=req.music, music_shorts=req.music_shorts)
        return {"title": plan.title, "files": unit_exports(plan_id)}

    job_id = _run_job(work, with_status=True, meta={"kind": "unit-export", "plan": plan_id,
                                                    "title": f"Exporting {plan.title}"})
    return {"job": job_id, "voice": voice}


@app.get("/api/plans/{plan_id}/exports")
def unit_exports(plan_id: str):
    _plan(plan_id)
    path = exporter.unit_archive(plan_id)
    return [{"name": path.name, "label": "YouTube videos (ZIP)",
             "url": f"/api/plans/{plan_id}/exports/youtube"}] if path.is_file() else []


@app.get("/api/plans/{plan_id}/exports/youtube")
def download_unit_youtube(plan_id: str):
    _plan(plan_id)
    path = exporter.unit_archive(plan_id)
    if not path.is_file():
        raise HTTPException(404, "Export the unit for YouTube first.")
    return FileResponse(path, filename=path.name)


def _export_files(lesson_id: str) -> list[dict]:
    d = exporter.EXPORTS / lesson_id
    kinds = {".zip": "Everything for YouTube (ZIP)", ".mp4": "Video", ".srt": "Captions", ".txt": "Description + chapters"}
    files = sorted((p for p in d.glob("*") if p.suffix in kinds), key=lambda p: list(kinds).index(p.suffix)) if d.exists() else []
    # a render older than the lesson (its video was revised since) is out of date
    try:
        changed = store._path(lesson_id).stat().st_mtime
    except (OSError, AttributeError):
        changed = 0
    return [{"name": p.name, "label": kinds[p.suffix], "url": f"/api/lessons/{lesson_id}/exports/{p.name}", "bytes": p.stat().st_size,
             "stale": p.stat().st_mtime < changed,
             # its voice can be swapped without rendering the picture again (export.revoice)
             "revoice": p.suffix == ".mp4" and exporter._plan_path(p).exists()} for p in files]


@app.post("/api/lessons/{lesson_id}/exports/{name}/revoice")
def revoice_export(lesson_id: str, name: str, req: ExportReq):
    """Put a new voice on an exported MP4: only the audio is redone; the picture is copied as it is."""
    lesson = _lesson(lesson_id)
    if "/" in name or not (exporter.EXPORTS / lesson_id / name).exists():
        raise HTTPException(404, "no such video")
    try:
        exporter.ffmpeg()
        voice = exporter.pick_provider(req.voice or None)
    except exporter.ExportError as e:
        raise HTTPException(400, str(e)) from e

    def work(job):
        exporter.revoice(lesson_id, name, voice, req.gender, req.voicestudio_voice,
                         log=lambda m: job.__setitem__("stage", m), progress=lambda p: job.__setitem__("pct", p))
        return {"id": lesson_id, "title": f"{lesson.title} (new voice)", "files": _export_files(lesson_id)}

    job_id = _run_job(work, meta={"kind": "export", "title": f"New voice for {lesson.title}", "note": lesson.source_note, "lesson": lesson_id},
                      with_status=True)
    return {"job": job_id, "voice": voice}


@app.get("/api/lessons/{lesson_id}/youtube")
def youtube_details(lesson_id: str):
    """What goes into YouTube Studio by hand: the thumbnails, the Education fields and titles to test."""
    from . import covers

    return covers.details(_lesson(lesson_id))


@app.post("/api/lessons/{lesson_id}/thumbnails")
def make_thumbnails(lesson_id: str, again: bool = False):
    """Draw a YouTube video's or short's thumbnails; `again` thinks up new ones."""
    from . import covers

    lesson = _lesson(lesson_id)
    if not lesson.youtube or not lesson.video:
        raise HTTPException(400, "Only a YouTube video or short has thumbnails.")

    def work(job):
        covers.make([lesson], lambda l: exporter.EXPORTS / l.id, again, log=lambda m: job.__setitem__("stage", m))
        return {"id": lesson_id, "title": lesson.title}

    return {"job": _run_job(work, meta={"kind": "thumbnails", "title": f"Thumbnails: {lesson.title}", "note": lesson.source_note, "lesson": lesson_id},
                            with_status=True)}


@app.get("/api/lessons/{lesson_id}/exports")
def list_exports(lesson_id: str):
    return _export_files(lesson_id)


@app.get("/api/lessons/{lesson_id}/exports/{name}")
def get_export(lesson_id: str, name: str):
    path = exporter.EXPORTS / lesson_id / name
    if "/" in name or "\\" in name or name.startswith(".") or not path.is_file() or path.suffix not in (".zip", ".mp4", ".srt", ".txt", ".jpg"):
        raise HTTPException(404, "no such export")
    return FileResponse(path, filename=name)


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
    voice: str = ""  # a voice id, for a provider with a menu of voices (VoiceStudio, Qwen); else by gender
    preview: bool = False  # the sidebar's voice preview: VoiceStudio makes it live (slow) instead of only playing rendered lines
    delivery: str = ""  # how its beat is said (calm, curious, reveal ...), for the voices that follow it
    around: list[str] = []  # the lines before and after it, so ElevenLabs reads it as part of them
    at: float = 0  # the line's place in the video: Qwen makes live lines in this order
    now: bool = True  # the player is waiting on it (false: a look-ahead, dropped if the player skips away)
    run: int = 0  # the player's position run (a new one on each skip): the latest run's lines go first


def _around(lines: list[str]) -> tuple[str, str]:
    before, after = (*lines, "", "")[:2]
    return before, after


@app.post("/api/tts")
def speak(req: Speak):
    provider = req.provider or tts.default_provider()
    if provider == "browser":
        return {"provider": "browser"}
    try:
        # VoiceStudio is far too slow to speak live: only lines rendered ahead (narration.py) play
        path, timing = tts.synthesize(req.text, provider, "male" if req.gender == "male" else "female", req.voice,
                                      delivery=req.delivery or None, around=_around(req.around),
                                      cached_only=provider == "voicestudio" and not req.preview, at=req.at, now=req.now, run=req.run)
    except tts.NotRendered as e:
        raise HTTPException(409, str(e))
    except tts.Superseded as e:  # a look-ahead the player skipped past: nothing failed
        raise HTTPException(410, str(e))
    except tts.TTSError as e:
        raise HTTPException(503, str(e))
    return {"provider": provider, "url": f"/api/audio/{path.name}", "timing": timing}


class OpenAISpeech(BaseModel):
    """OpenAI's /v1/audio/speech request (Kokoro-FastAPI answers the same), read with engram's Kokoro."""
    input: str
    model: str = "kokoro"
    voice: str = ""  # a Kokoro voice, a mix like af_bella(2)+af_sky, or "engram" / blank for engram's own
    response_format: str = "mp3"
    speed: float = 1.0


@app.post("/v1/audio/speech")
def openai_speech(req: OpenAISpeech):
    try:
        audio, mime = tts.openai_speech(req.input, req.voice, req.speed, req.response_format)
    except tts.TTSError as e:
        raise HTTPException(400 if "kokoro" in tts.available() else 503, str(e))
    return Response(audio, media_type=mime)


@app.get("/v1/audio/voices")
def openai_voices():
    """The Kokoro voices, as Kokoro-FastAPI lists them, plus engram's own pick."""
    if "kokoro" not in tts.available():
        raise HTTPException(503, "Kokoro isn't installed in engram")
    return {"voices": sorted(tts._load_kokoro().get_voices()), "engram": settings.voices["kokoro"]}


class Redo(BaseModel):
    text: str  # the line as the voice was given it
    provider: str
    gender: str = "female"
    voice: str = ""
    delivery: str = ""
    around: list[str] = []
    caption: str = ""  # the line as shown
    words: list[str] = []  # the words that came out wrong, if they were pointed out
    lesson: str = ""


@app.post("/api/tts/redo")
def redo_line(req: Redo):
    """Someone heard this line misread: record it again and log what went wrong."""
    if req.provider == "browser" or req.provider not in tts.available():
        raise HTTPException(400, "That voice can't record lines again")
    try:
        path, timing = tts.redo(req.text, req.provider, "male" if req.gender == "male" else "female", req.voice,
                                delivery=req.delivery or None, caption=req.caption, words=req.words, lesson=req.lesson,
                                around=_around(req.around))
    except tts.TTSError as e:
        raise HTTPException(503, str(e))
    # a new file name each time, so the browser doesn't play the old take from its cache
    return {"provider": req.provider, "url": f"/api/audio/{path.name}?take={int(time.time())}", "timing": timing}


class Narrate(BaseModel):
    voice: str  # a VoiceStudio voice id
    lines: list[str] = []  # lines the player speaks that the server can't name (questions, guided steps)


@app.get("/api/lessons/{lesson_id}/narration")
def narration_status(lesson_id: str):
    """How far each VoiceStudio voice has rendered this lesson."""
    _lesson(lesson_id)
    return narration.status(lesson_id)


@app.post("/api/lessons/{lesson_id}/narration")
def render_narration(lesson_id: str, req: Narrate):
    """Render this lesson in a VoiceStudio voice in the background (lines already made are skipped)."""
    _lesson(lesson_id)
    if "voicestudio" not in tts.available():
        raise HTTPException(503, "VoiceStudio isn't running.")
    narration.enqueue(lesson_id, req.voice, req.lines[:2000])
    return narration.status(lesson_id)


class Warm(BaseModel):
    voice: str = ""


@app.post("/api/tts/qwen/warm")
def warm_qwen(req: Warm):
    """Load the Qwen3-TTS model for this voice now, so its first line doesn't wait."""
    tts.warm_qwen(req.voice)
    return tts.qwen_warm_status()


@app.get("/api/tts/qwen/warm")
def warm_qwen_status():
    """How far the voice load is, for the player's loading bar."""
    return tts.qwen_warm_status()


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
    p = _plan(plan_id)
    keys = [l.key for l in p.lessons if l.status != "ready" and (plan_id, l.key) not in plans.ACTIVE]
    return {"job": _run_job(lambda: plans.build(plan_id, jobs=settings.jobs, log=lambda m: None),
                            meta={"kind": "unit" if p.kind == "unit" else "plan", "title": p.title, "plan": plan_id, "keys": keys})}


@app.post("/api/plans/{plan_id}/fill")
def fill_plan(plan_id: str):
    """Find the lectures no video of this plan teaches, and add videos for them, ready to be made."""
    p = _plan(plan_id)

    def work(job):
        new = plans.fill_plan(plan_id, log=lambda m: job.__setitem__("stage", m))
        return {"added": [l.section for l in plans.get(plan_id).lessons if l.key in new]}

    return {"job": _run_job(work, with_status=True, meta={"kind": "fill", "title": f"Finding missing lectures: {p.title}", "plan": plan_id})}


class Regen(BaseModel):
    keys: list[str] = []  # just these lessons; empty means every lesson in the plan


@app.post("/api/plans/{plan_id}/regen-videos")
def regen_plan_videos(plan_id: str, req: Regen | None = None):
    """Remake lesson videos in the plan, in order (each replaces the old one when it's done)."""
    p = _plan(plan_id)
    if plan_id in plans.REGEN:
        raise HTTPException(409, "New videos are already being made for this plan")
    keys = (req.keys if req else []) or None

    plans.REGEN[plan_id] = plans.new_regen(stage="Starting")  # visible before the thread runs
    job_id = _run_job(lambda job: plans.regen_videos(plan_id, log=lambda m: job.__setitem__("stage", m), keys=keys), with_status=True, meta={"kind": "regen", "title": f"New videos · {p.title}", "plan": plan_id})
    return {"job": job_id}


@app.post("/api/plans/{plan_id}/exam")
def write_exam(plan_id: str):
    if _plan(plan_id).kind != "unit":
        raise HTTPException(400, "only unit plans write their own test")
    return {"job": _run_job(plans.write_unit_exam, plan_id, meta={"kind": "test", "title": f"Unit test · {_plan(plan_id).title}", "plan": plan_id})}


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
