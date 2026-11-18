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
