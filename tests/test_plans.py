import json

import pytest

from engram import plans, secretary
from engram.schema import Exam, Plan
from engram.srs import SRS

ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:abc@claude-secretary
DTSTART:20991110T010000Z
DTEND:20991110T023000Z
SUMMARY:COP3530 Final · Learn (1/2)
DESCRIPTION:Watch and work the lessons. Open in engram: http://127.0.0.1:8765
 /#/session/p-1/s1
END:VEVENT
BEGIN:VEVENT
UID:other
DTSTART;TZID=America/New_York:20991111T090000
SUMMARY:Dentist
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "vault" / "Secretary"
    root.mkdir(parents=True)
    (root / "calendar.ics").write_text(ICS)
    (root / "Settings.md").write_text(f"---\ntimezone: America/New_York\ncalendar_file: {root / 'calendar.ics'}\n---\n")
    cfg = tmp_path / "sec.json"
    cfg.write_text(json.dumps({"vault": str(tmp_path / "vault"), "root": "Secretary"}))
    monkeypatch.setattr(secretary, "CONFIG", cfg)
    monkeypatch.setattr(plans, "PLANS", tmp_path / "plans")
    monkeypatch.setattr(plans, "EXAMS", tmp_path / "exams")
    monkeypatch.setattr(plans, "srs", SRS(tmp_path / "t.db"))
    return tmp_path


def test_calendar_events_and_links(env):
    evs = secretary.events()
    assert len(evs) == 2
    learn = secretary.session_events()[("p-1", "s1")]
    # folded description line is joined, UTC converted to the secretary's timezone
    assert learn.start.isoformat() == "2099-11-09T20:00:00-05:00"
    assert secretary.by_uid()["other"].start.hour == 9


def test_calendar_time_wins(env):
    plan = plans.create(Plan.model_validate({
        "id": "p-1", "title": "Final", "exam": {"title": "Final", "date": "2099-11-20T20:00"},
        "lessons": [{"note": "N"}],
        "sessions": [
            {"phase": "learn", "title": "Learn", "start": "2099-11-01T19:00", "minutes": 90, "lessons": ["l1"]},
            {"phase": "reps", "title": "Reps", "start": "2099-11-12T19:00", "minutes": 30, "lessons": ["l1"]},
        ],
    }))
    r = plans.resolve(plan)
    s1, s2 = r["sessions"]
    assert s1["source"] == "calendar" and s1["start"].startswith("2099-11-09T20:00")
    assert s2["source"] == "plan" and s2["status"] == "upcoming"
    due, deadline = plans._card_schedule(plan, "l1")
    assert due.isoformat().startswith("2099-11-12T19:00") and deadline.day == 20


def test_unknown_lesson_key_rejected(env):
    with pytest.raises(ValueError):
        plans.create(Plan.model_validate({"title": "x", "lessons": [], "sessions": [{"phase": "learn", "title": "L", "lessons": ["l9"]}]}))


def test_grade_exam_objective(env):
    exam = Exam.model_validate({"title": "E", "sections": [{"title": "A", "questions": [
        {"type": "numeric", "prompt": "?", "answer": "4", "points": 2},
        {"type": "mcq", "prompt": "?", "choices": ["a", "b"], "answer": "b", "points": 1},
        {"type": "select", "prompt": "?", "choices": ["a", "b", "c"], "answer": ["a", "b"], "points": 2},
    ]}]})
    plans.import_exam(exam)
    g = plans.grade_exam(exam, {"q1": "4.0", "q2": "a", "q3": ["a"]})
    assert g["results"]["q1"]["awarded"] == 2
    assert g["results"]["q2"]["awarded"] == 0
    assert g["results"]["q3"]["awarded"] == 1  # one of two right picks, no wrong picks
    assert (g["score"], g["total"]) == (3, 5)


def test_deadline_caps_interval(env):
    from datetime import timedelta
    db = plans.srs
    db.add_cards("l", [{"id": "c", "type": "numeric", "prompt": "?", "answer": "1"}], deadline=plans.now() + timedelta(days=4))
    for _ in range(4):
        r = db.review("c", "easy")
    assert r["interval_days"] <= 2.01


UNIT_NOTE = """---
type: note
course: COP3530
---
## L1 — Priority Queues
A priority queue serves the smallest key first.
### Operations
insert, extractMin
## L2 — Binary Heap Properties
Complete tree, parent <= children.
## Check Yourself
1. What is a heap?
## Related
- [[COP3530]]
"""


@pytest.fixture
def unit_vault(env):
    from engram.vault import Vault

    root = env / "vault"
    (root / "M5 — Heaps.md").write_text(UNIT_NOTE)
    (root / "One Lecture.md").write_text("## Example 1\nx\n## Summary\ny\n")
    return Vault(root)


def test_lectures_only_on_unit_notes(unit_vault):
    assert unit_vault.read("M5 — Heaps")["lectures"] == ["L1 — Priority Queues", "L2 — Binary Heap Properties"]
    assert unit_vault.read("One Lecture")["lectures"] == []


def test_create_unit(unit_vault):
    plan = plans.create_unit(unit_vault, "M5 — Heaps")
    assert plan.kind == "unit" and plan.course == "COP3530"
    assert [l.section for l in plan.lessons] == ["L1 — Priority Queues", "L2 — Binary Heap Properties"]
    assert [(s.phase, s.lessons) for s in plan.sessions] == [
        ("learn", ["l1"]), ("learn", ["l2"]), ("exam", ["l1", "l2"]), ("debrief", ["l1", "l2"])]
    assert "L2 — Binary Heap Properties" in plan.context
    with pytest.raises(ValueError):
        plans.create_unit(unit_vault, "One Lecture")


def test_unit_exam_covers_every_lecture(unit_vault, monkeypatch):
    plan = plans.create_unit(unit_vault, "M5 — Heaps")
    monkeypatch.setattr(plans, "Vault", lambda root: unit_vault)
    q = lambda lesson, **kw: {"type": "mcq", "prompt": "?", "choices": ["a", "b"], "answer": "a", "lesson": lesson, **kw}
    replies = iter([
        # first try: misses l2 (its only question has an answer that isn't a choice), cites an unknown lecture
        {"title": "T", "sections": [{"title": "A", "questions": [q("l1"), q("l2", answer="c"), q("l9")]}]},
        {"title": "T", "sections": [{"title": "A", "questions": [q("l1"), q("l2")]}]},
    ])
    prompts = []

    def fake(system, prompt, model_cls=None, **kw):
        prompts.append(prompt)
        return model_cls.model_validate(next(replies))

    monkeypatch.setattr(plans.lessons_mod, "_ask_json", fake)
    exam = plans.write_unit_exam(plan.id)
    assert "cover every one: l2" in prompts[1]
    qs = [x for s in exam.sections for x in s.questions]
    assert [x.lesson for x in qs] == ["l1", "l2"]
    assert qs[1].topic == "L2 — Binary Heap Properties"
    assert next(s for s in plans.get(plan.id).sessions if s.phase == "exam").exam_id == exam.id


def test_hub_units(unit_vault):
    from engram.vault import hub_units

    root = unit_vault.root
    for n in (1, 2, 3):
        (root / f"PHY L{n}.md").write_text(f"## Example 1\nlecture {n}\n## Chapter 8 — review topic\nx\n## Chapter 9 — another\ny\n")
    hub = """## Lectures
### Unit 1 — Kinematics
1. [[PHY L1]]
2. [[PHY L2]]
### Unit 2 — Energy
3. [[PHY L3]]
4. [[M5 — Heaps]]
5. [[Not Written Yet]]
## Reference
- [[PHY L1]]
"""
    (root / "PHY.md").write_text("---\ntype: hub\n---\n" + hub)
    units = hub_units(unit_vault, hub)
    assert [u["title"] for u in units] == ["Unit 1 — Kinematics", "Unit 2 — Energy"]
    # lecture notes stay whole (Chapter headings aren't lectures); a module note splits by lecture
    assert units[0]["lessons"] == [{"note": "PHY L1", "section": ""}, {"note": "PHY L2", "section": ""}]
    assert units[1]["lessons"][1:] == [{"note": "M5 — Heaps", "section": "L1 — Priority Queues"},
                                       {"note": "M5 — Heaps", "section": "L2 — Binary Heap Properties"}]
    # a hub with no unit headings: each linked module note is a unit
    assert [u["title"] for u in hub_units(unit_vault, "## Modules\n1. [[M5 — Heaps]]\n2. [[PHY L1]]\n")] == ["M5 — Heaps"]

    plan = plans.create_unit(unit_vault, "PHY", "Unit 1 — Kinematics")
    assert plan.title == "PHY · Unit 1 — Kinematics" and plan.course == "PHY"
    assert [s.title for s in plan.sessions] == ["PHY L1", "PHY L2", "Unit test", "Debrief"]
