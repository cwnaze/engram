"""What survives a failure: a finished video, its title and storyboards, its shorts, and the error."""
import json
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import pytest

from engram import export, lessons, llm, narration, plans, server, shorts, video
from engram.schema import Lesson, Plan, Video
from engram.srs import SRS
from tests.test_video import GOOD

NOTE = "Lists"


@pytest.fixture
def made(tmp_path, monkeypatch):
    """A plan of two YouTube lectures with every model call and render faked. `made` counts what ran and
    `fail` names the steps that raise (each a list of exceptions, used up in order)."""
    s = NS(tmp=tmp_path, named=0, resumes=[], planned=0, short_runs=[], fail={})

    def boom(step):
        if s.fail.get(step):
            raise s.fail[step].pop(0)

    store = lessons.LessonStore(tmp_path / "lessons")
    vault = NS(read=lambda name: {"body": f"# {name}\nText.", "sections": []})
    for mod in (lessons, shorts, server):
        monkeypatch.setattr(mod, "store", store)
    monkeypatch.setattr(plans, "PLANS", tmp_path / "plans")
    monkeypatch.setattr(plans, "srs", SRS(tmp_path / "t.db"))
    monkeypatch.setattr(plans, "Vault", lambda *a, **k: vault)
    monkeypatch.setattr(server, "jobs", {})
    monkeypatch.setattr(lessons, "wait_until", lambda when: None)

    def ask(system, prompt, *a, **k):
        if system == shorts.PLAN_SYSTEM:
            s.planned += 1
            boom("plan")
            return {"shorts": [{"title": f"Short {s.planned}-{n}", "hook": "h"} for n in range(1, 4)]}
        s.named += 1
        boom("name")
        return {"title": f"Take {s.named}", "summary": "s"}

    def make_video(work, note, body, context="", log=lambda m: None, resume=False, **k):
        if work.short_of:
            s.short_runs.append(work.title)
            log("Rendering and checking the video (round 1)")
            boom(work.title)
        else:
            s.resumes.append((work.id, resume))
            log("Rendering and checking the video (round 1)")
            folder = video.FILM / work.id
            (folder / "storyboard-1.json").write_text("{}")
            boom("render")
        return Video.model_validate(GOOD), {}

    monkeypatch.setattr(lessons, "_ask_json", ask)
    monkeypatch.setattr(shorts, "_ask_json", ask)
    monkeypatch.setattr(video, "make_video", make_video)
    monkeypatch.setattr(shorts, "make_video", make_video)
    monkeypatch.setattr(export, "reveals", lambda lesson, log=None: boom("reveals") or {})
    plans.create(Plan.model_validate({"id": "u-1", "title": "Unit", "kind": "unit", "make": "youtube", "lessons": [{"note": NOTE}]}))
    s.store, s.vault = store, vault
    s.run = lambda: plans.generate_pending("u-1", jobs=1, log=lambda m: None)
    s.entry = lambda: plans.get("u-1").lessons[0]
    s.videos = lambda: [l for l in store.list() if not l["short_of"]]
    s.errors = lambda: [json.loads(x) for x in lessons.ERRORS.read_text(encoding="utf-8").splitlines()] if lessons.ERRORS.exists() else []
    return s


def test_shorts_failing_keeps_the_video(made):
    made.fail["plan"] = [llm.LLMError("claude -p failed: overloaded")]
    made.run()
    e = made.entry()
    assert e.status == "ready" and e.error == ""
    assert "overloaded" in e.last_error  # why it has no shorts
    lesson = made.store.get(e.lesson_id)
    assert lesson.video and lesson.shorts == []
    rec, = made.errors()
    assert (rec["plan"], rec["key"], rec["step"]) == ("u-1", "l1", "Making the shorts")
    assert "overloaded" in rec["message"] and "Traceback" in rec["traceback"]
    # Make the shorts, on the video's page
    assert len(lessons.add_shorts(made.vault, lesson).shorts) == 3


def test_a_retry_goes_on_with_the_same_title_and_storyboards(made):
    made.fail["render"] = [llm.LLMError("the video didn't render")]
    made.run()
    assert made.entry().status == "error"
    made.run()
    assert made.entry().status == "ready" and made.named == 1
    (first, r1), (second, r2) = made.resumes
    assert first == second == made.entry().lesson_id and (r1, r2) == (False, True)
    assert not list(lessons.DRAFTS.glob("youtube-*"))  # done: making this video again starts a new one


def test_a_retry_reuses_the_finished_video(made):
    made.fail["reveals"] = [llm.LLMError("bad reply")]
    made.run()
    assert made.entry().status == "error"
    made.run()
    assert made.entry().status == "ready" and made.entry().last_error == ""
    assert made.named == 1 and len(made.resumes) == 1 and len(made.videos()) == 1
    assert len(made.store.get(made.entry().lesson_id).shorts) == 3


def test_a_failure_after_the_lesson_is_made_reuses_it(made, monkeypatch):
    after = [RuntimeError("no narrator")]
    monkeypatch.setattr(narration, "after_generate", lambda *a: after and (_ for _ in ()).throw(after.pop()))
    made.run()
    assert made.entry().status == "error" and made.entry().lesson_id
    made.run()
    assert made.entry().status == "ready" and len(made.resumes) == 1 and len(made.videos()) == 1


def test_a_finished_video_no_plan_has_is_attached_on_a_retry_only(made):
    """The one a failure orphaned before engram kept track of it."""
    made.store.save(Lesson(id="orphan-1", title="t", summary="s", source_note=NOTE, youtube=True, video=Video.model_validate(GOOD)))
    entry = made.entry()
    assert plans._already_made(entry, "youtube", "", retry=False) is None  # a first try makes its own
    assert plans._already_made(entry.model_copy(update={"section": "Other"}), "youtube", "", retry=True) is None
    assert plans._already_made(entry.model_copy(update={"focus": "stacks"}), "youtube", "", retry=True) is None
    with plans.editing("u-1") as p:
        p.lessons[0].status, p.lessons[0].error = "error", "old failure"
    made.run()
    assert made.entry().lesson_id == "orphan-1" and made.entry().status == "ready" and not made.resumes


def test_shorts_cut_off_partway_go_on_from_the_ones_made(made):
    made.fail["Short 1-2"] = [llm.LimitError("limit", datetime.now().astimezone() + timedelta(hours=1))]
    made.run()
    assert made.planned == 1  # not planned again after the limit
    assert made.short_runs == ["Short 1-1", "Short 1-2", "Short 1-2", "Short 1-3"]
    assert len(made.store.get(made.entry().lesson_id).shorts) == 3


def test_one_bad_short_is_skipped_and_all_bad_is_an_error(made):
    made.fail["Short 1-2"] = [RuntimeError("page crashed")]
    made.run()
    lesson = made.store.get(made.entry().lesson_id)
    assert len(lesson.shorts) == 2 and made.entry().last_error == ""
    assert made.errors()[0]["message"] == "page crashed"
    for n in (1, 2, 3):
        made.fail[f"Short 2-{n}"] = [llm.LLMError("no")]
    with pytest.raises(llm.LLMError, match="none of the 3 shorts"):
        lessons.add_shorts(made.vault, lesson)


def test_a_usage_limit_while_naming_waits_instead_of_failing(made):
    made.fail["name"] = [llm.LimitError("limit", None)]
    made.run()
    assert made.entry().status == "ready" and not made.errors()


def test_the_last_error_outlives_the_retry_and_reaches_the_log(made, monkeypatch, caplog):
    made.fail["render"] = [llm.LLMError("the video didn't render"), lessons.Stopped("stopped")]
    with caplog.at_level(logging.WARNING):
        made.run()
    assert "the video didn't render" in caplog.text and "plan=u-1" in caplog.text
    assert made.errors()[0]["step"].startswith("Rendering")
    made.run()  # stopped partway
    e = made.entry()
    assert (e.status, e.error, e.last_error) == ("pending", "", "the video didn't render")
    assert len(made.errors()) == 1  # a stop isn't a failure


def test_a_failed_job_is_kept(made, caplog):
    def bad():
        raise ValueError("no such heading")

    with caplog.at_level(logging.WARNING):
        jid = server._run_job(bad, meta={"kind": "lesson", "title": "Heaps", "note": "Heaps"})
        for _ in range(100):
            if server.jobs[jid]["status"] != "running":
                break
            __import__("time").sleep(0.02)
    assert server.jobs[jid]["error"] == "no such heading"
    assert made.errors()[0]["title"] == "Heaps" and "no such heading" in caplog.text


# ---------------------------------------------------------------- one percentage per job (issue 5)


@pytest.fixture
def unit(made):
    plans.create(Plan.model_validate({"id": "u-2", "title": "Big unit", "kind": "unit", "lessons": [
        {"note": "A", "lesson_id": "a", "status": "ready"}, {"note": "B", "lesson_id": "b", "status": "ready"},
        {"note": "C", "status": "generating"}, {"note": "D", "status": "generating"}]}))
    yield made
    for d in (plans.RUN, plans.STAGES, plans.REGEN):
        for k in [k for k in d if k == "u-2" or k[0] == "u-2"]:
            d.pop(k)
    plans.ACTIVE.difference_update({("u-2", "l3"), ("u-2", "l4")})


def job(**meta):
    server.jobs["j"] = {"status": "running", "meta": {"title": "t", "note": "", "plan": "u-2", **meta}, "started": 0, "stage": ""}
    return next(j for j in server.active_jobs() if j["id"] == "j")


def page():
    return plans.resolve(plans.get("u-2"))


def test_a_regens_percentage_is_over_the_videos_being_remade(unit):
    plans.REGEN["u-2"] = plans.new_regen(stage="Starting")
    assert job(kind="regen")["progress"] == 0  # every lesson is still ready: this used to read 100
    plans.REGEN["u-2"].update(order=["l1", "l2"], current="l1", stage="Rendering", progress=45)
    assert job(kind="regen")["progress"] == page()["regen"]["overall"] == 22
    plans.REGEN["u-2"].update(done=["l1"])
    assert job(kind="regen")["progress"] == page()["regen"]["overall"] == 50


def test_a_units_percentage_is_over_the_lessons_being_made(unit):
    plans.RUN.update({("u-2", "l3"): False, ("u-2", "l4"): False})
    plans.ACTIVE.update({("u-2", "l3"), ("u-2", "l4")})
    plans.STAGES[("u-2", "l3")] = "Rendering and checking the video (round 1)"  # 45
    j = job(kind="unit", keys=["l3", "l4"])
    assert j["progress"] == page()["progress"] == 24  # (45 + 3) / 2, without the two made before
    assert (j["lessons_ready"], j["lessons_total"]) == (0, 2)
    plans.RUN[("u-2", "l4")] = True  # failed: the run has moved on
    with plans.editing("u-2") as p:
        p.lessons[3].status = "error"
    assert job(kind="unit", keys=["l3", "l4"])["progress"] == page()["progress"] == 72
    plans.STAGES[("u-2", "l3")] = "Storyboarding · paused for the usage limit, resumes 6:00 PM"
    assert "paused for the usage limit" in job(kind="unit", keys=["l3", "l4"])["stage"]  # shows Resume now
    assert job(kind="plan-lesson", keys=["l3"])["stage"].startswith("Storyboarding")  # one lesson: its own step


def test_a_job_that_makes_no_lessons_isnt_measured_by_them(unit):
    assert job(kind="test")["progress"] == 3 and "lessons_total" not in job(kind="test")


def test_a_youtube_lessons_percentage_only_goes_up(made):
    seen, plan = [], plans.get("u-1")
    log = lambda m: seen.append(plans.lesson_progress(plan, plan.lessons[0], m))
    lessons.generate_youtube(made.vault, NOTE, log=log, shorts=True)
    assert seen == sorted(seen) and seen[0] < 5 and seen[-1] > 90


def test_a_regen_tracks_its_own_progress(made, monkeypatch):
    for i in ("a", "b", "c"):
        made.store.save(Lesson(id=i, title=i, summary="s", source_note=i, youtube=True, video=Video.model_validate(GOOD)))
    plans.create(Plan.model_validate({"id": "u-3", "title": "U", "lessons": [
        {"note": "a", "lesson_id": "a", "status": "ready"}, {"note": "b", "lesson_id": "gone", "status": "ready"},
        {"note": "c", "lesson_id": "c", "status": "ready"}, {"note": "d", "lesson_id": "a", "status": "ready"}]}))
    monkeypatch.setattr(plans.shutil, "which", lambda name: None)
    made.fail["render"] = [llm.LLMError("network dropped")]
    seen = []
    plans.regen_videos("u-3", log=lambda m: seen.append((m, plans.regen_progress("u-3"))), keys=["l1", "l2", "l3"])
    pct = [p for _, p in seen]
    assert pct == sorted(pct) and pct[0] == 15 and pct[-1] == 99
    failed = next(p for m, p in seen if "failed (network dropped)" in m)
    assert failed == 15  # waiting to retry: it stays where it was
    assert made.errors()[0]["message"] == "network dropped"
