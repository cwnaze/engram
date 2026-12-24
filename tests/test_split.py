"""A note with more than one video's worth becomes several videos, and no lecture is left out."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from engram import lessons, llm, plans, shorts, vault, video
from engram.schema import Lesson, Plan, Video
from tests.test_recovery import made  # noqa: F401 (a plan with every model call faked)
from tests.test_video import GOOD

ROOT = Path(__file__).parent.parent
TOPICS = ["L1 — Arrays", "L2 — Linked Lists", "L3 — Stacks", "L4 — Queues", "L5 — Practice Questions"]
BODY = "# Lists\n" + "\n".join(f"## {t}\n" + f"{t.split()[-1].lower()}word " * 900 for t in TOPICS)


def test_lectures_past_the_start_of_a_note_are_read(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(lessons, "_ask_json", lambda system, prompt, *a, **k: seen.append(prompt) or {"title": "T", "summary": "S"})
    monkeypatch.setattr(lessons, "add_video", lambda v, lesson, *a, **k: lesson)
    monkeypatch.setattr("engram.export.reveals", lambda *a, **k: {})
    lessons._generate_youtube(NS(read=lambda n: {"body": BODY}), "Lists", "", "", "", lambda m: None, tmp_path / "d.json")
    assert len(BODY) > 20000 and "queuesword" in seen[0]
    lesson = NS(title="T", summary="S", video=Video.model_validate(GOOD))
    monkeypatch.setattr(shorts, "_ask_json", lambda system, prompt, *a, **k: seen.append(prompt) or {"shorts": [{"title": "t", "hook": "h"}]})
    shorts.plan(lesson, BODY)
    assert "queuesword" in seen[1]


def test_material_is_just_the_lectures_a_video_is_for():
    got = vault.material(BODY, "Stacks and Queues", ["L3 — Stacks", "L4 — Queues"])
    assert "stacksword" in got and "queuesword" in got and "arraysword" not in got
    assert vault.material(BODY, "L1 — Arrays").count("##") == 1
    assert vault.material(BODY) == BODY.strip()


def test_a_split_that_drops_a_lecture_is_refused(monkeypatch):
    def reply(videos):
        def ask(system, prompt, *a, check=None, **k):
            try:
                return check({"videos": videos})
            except ValueError as e:
                raise llm.LLMError(str(e))
        monkeypatch.setattr(lessons, "_ask_json", ask)
        return lessons.split_note(BODY, TOPICS)

    good = [{"title": "Arrays and Linked Lists", "teaches": TOPICS[:2]}, {"title": "Stacks and Queues", "teaches": TOPICS[2:4]}, {"title": "Practice", "teaches": TOPICS[4:]}]
    assert [v["title"] for v in reply(good)] == ["Arrays and Linked Lists", "Stacks and Queues", "Practice"]
    for bad in (good[:1], [{"title": "All", "teaches": TOPICS}], [*good, good[0]]):  # drops some, too long, twice
        got = reply(bad)  # falls back to the note's order
        assert [t for v in got for t in v["teaches"]] == TOPICS and len(got) == 3
    assert lessons.split_note("## L1 — A\nx\n## L2 — B\ny", ["L1 — A", "L2 — B"]) == []  # one video holds it


def test_limits_are_not_mistaken_for_a_bad_split(monkeypatch):
    def ask(*a, **k):
        raise llm.LimitError("limit")
    monkeypatch.setattr(lessons, "_ask_json", ask)
    with pytest.raises(llm.LimitError):
        lessons.split_note(BODY, TOPICS)


@pytest.fixture
def long_note(made, monkeypatch):  # noqa: F811
    made.vault.read = lambda name: {"body": BODY, "sections": [{"title": t} for t in TOPICS], "lectures": TOPICS}
    made.left = {}
    monkeypatch.setattr(lessons, "untaught", lambda v, body, lectures: {t: "all" for t in lectures if t in made.left})
    monkeypatch.setattr(lessons, "split_note", lambda body, lectures, beside=(): [
        {"title": f"About {t}", "teaches": [t]} for t in lectures if "Practice" not in t])
    return made


def test_picking_a_long_note_makes_one_video_and_lists_the_rest(long_note):
    plans.generate_pending("u-1", jobs=1, log=lambda m: None, keys=["l1"])
    p = plans.get("u-1")
    assert [(l.section, l.teaches, l.status) for l in p.lessons] == [
        ("", [TOPICS[0]], "ready"), *((f"About {t}", [t], "pending") for t in TOPICS[1:4])]
    assert long_note.store.get(p.lessons[0].lesson_id).teaches == [TOPICS[0]]
    plans.generate_pending("u-1", jobs=1, log=lambda m: None, keys=["l3"])
    lesson = long_note.store.get(plans.get("u-1").lessons[2].lesson_id)
    assert lesson.teaches == [TOPICS[2]] and lesson.source_section == ""
    assert all(long_note.store.get(i).teaches == [TOPICS[2]] for i in lesson.shorts)


def test_the_whole_plan_makes_every_part(long_note):
    out = long_note.run()
    assert out == {"ready": 4, "errors": 0, "total": 4}


def test_what_a_made_video_left_out_is_listed_once(long_note, monkeypatch):
    split = lessons.split_note
    monkeypatch.setattr(lessons, "split_note", lambda *a: [])  # as it was made before notes were split
    long_note.run()
    monkeypatch.setattr(lessons, "split_note", split)
    long_note.left = {TOPICS[2], TOPICS[3], TOPICS[4]}
    assert len(plans.fill_plan("u-1")) == 2  # practice questions teach nothing new
    p = plans.get("u-1")
    assert [l.section for l in p.lessons] == ["", f"About {TOPICS[2]}", f"About {TOPICS[3]}"]
    assert long_note.store.get(p.lessons[0].lesson_id).teaches == TOPICS[:2]
    assert plans.fill_plan("u-1") == []


def test_the_script_is_asked_again_for_what_it_left_out(monkeypatch):
    asked = []
    monkeypatch.setattr(video, "_ask_script", lambda system, prompt, read, **k: asked.append(prompt) or Video.model_validate(GOOD))
    monkeypatch.setattr(video, "untaught", lambda v, body, lectures: {"L4 — Queues": "first in, first out"} if lectures else {})
    lesson = NS(title="T", summary="S", source_section="", teaches=["L3 — Stacks", "L4 — Queues"])
    video.storyboard("Lists", "body", lesson)
    assert len(asked) == 2 and "- L4 — Queues: first in, first out" in asked[1]
    lesson.teaches = []
    video.storyboard("Lists", "body", lesson)
    assert len(asked) == 3


def test_untaught_needs_an_answer_for_every_lecture(monkeypatch):
    reply = {"lectures": [{"lecture": TOPICS[2], "taught": False, "missing": "push and pop"}, {"lecture": TOPICS[3], "taught": True}]}
    monkeypatch.setattr(lessons, "_ask_json", lambda *a, check=None, **k: check(reply))
    assert lessons.untaught(Video.model_validate(GOOD), BODY, TOPICS[2:]) == {TOPICS[2]: "push and pop"}
    with pytest.raises(ValueError):
        lessons.untaught(Video.model_validate(GOOD), BODY, TOPICS[1:])


FULL = json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("make", ["full", "questions", "youtube"])
@pytest.mark.parametrize("entry", [
    {"note": "Lists"}, {"note": "Lists", "section": "L3 — Stacks"},
    {"note": "Lists", "section": "Stacks and Queues", "teaches": ["L3 — Stacks", "L4 — Queues"]}], ids=["whole note", "lecture", "split"])
def test_everything_can_be_made_in_every_format(long_note, monkeypatch, make, entry):
    from engram import clarity

    asked, ask = [], lessons._ask_json
    monkeypatch.setattr(lessons, "_ask_json", lambda system, prompt, cls=None, **k: (asked.append(prompt), Lesson.model_validate(FULL))[1]
                        if system == lessons.SYSTEM else ask(system, prompt, **k))
    monkeypatch.setattr(clarity, "proofread", lambda *a, **k: None)
    monkeypatch.setattr(video, "storyboard", lambda *a, **k: Video.model_validate(GOOD))
    make_video = video.make_video

    def with_folder(work, *a, **k):
        (video.FILM / work.id).mkdir(parents=True, exist_ok=True)
        return make_video(work, *a, **k)
    monkeypatch.setattr(video, "make_video", with_folder)
    plans.create(Plan.model_validate({"id": "u-2", "title": "Unit 2", "kind": "unit", "make": "youtube", "lessons": [{**entry, "make": make}]}))
    out = plans.generate_pending("u-2", jobs=1, log=lambda m: None, keys=["l1"])
    p = plans.get("u-2")
    assert out["errors"] == 0 and p.lessons[0].status == "ready", p.lessons[0].error
    lesson = long_note.store.get(p.lessons[0].lesson_id)
    assert lesson.youtube == (make == "youtube") and bool(lesson.video) == (make != "questions")
    assert bool(lesson.practice) == (make != "youtube")
    if "teaches" in entry:
        assert lesson.teaches == entry["teaches"] and lesson.source_section == ""
        assert all("stacksword" in a and "arraysword" not in a for a in asked)
    elif "section" in entry:
        assert lesson.source_section == entry["section"] and len(p.lessons) == 1
    else:  # a whole long note: its videos split, in the format that was picked
        assert [l.make for l in p.lessons[1:]] == ([] if make == "questions" else [make] * 3)
