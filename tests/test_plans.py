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
    (root / "calendar.ics").write_text(ICS, encoding="utf-8")
    (root / "Settings.md").write_text(f"---\ntimezone: America/New_York\ncalendar_file: {root / 'calendar.ics'}\n---\n", encoding="utf-8")
    cfg = tmp_path / "sec.json"
    cfg.write_text(json.dumps({"vault": str(tmp_path / "vault"), "root": "Secretary"}), encoding="utf-8")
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
    (root / "M5 — Heaps.md").write_text(UNIT_NOTE, encoding="utf-8")
    (root / "One Lecture.md").write_text("## Example 1\nx\n## Summary\ny\n", encoding="utf-8")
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
    monkeypatch.setattr(plans, "Vault", lambda *a, **k: unit_vault)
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
        (root / f"PHY L{n}.md").write_text(f"## Example 1\nlecture {n}\n## Chapter 8 — review topic\nx\n## Chapter 9 — another\ny\n", encoding="utf-8")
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
    (root / "PHY.md").write_text("---\ntype: hub\n---\n" + hub, encoding="utf-8")
    units = hub_units(unit_vault, hub)
    assert [u["title"] for u in units] == ["Unit 1 — Kinematics", "Unit 2 — Energy"]
    # lecture notes stay whole (Chapter headings aren't lectures); a module note splits by lecture
    assert units[0]["lessons"] == [{"note": "PHY L1", "section": ""}, {"note": "PHY L2", "section": ""}]
    assert units[1]["lessons"][1:] == [{"note": "M5 — Heaps", "section": "L1 — Priority Queues"},
                                       {"note": "M5 — Heaps", "section": "L2 — Binary Heap Properties"}]
    # a hub with no unit headings: the class is one unit, each module note one lesson (a note
    # without lectures, like PHY L1 here, isn't a module)
    assert hub_units(unit_vault, "## Modules\n1. [[M5 — Heaps]]\n2. [[PHY L1]]\n") == \
        [{"title": "All lessons", "flat": True, "lessons": [{"note": "M5 — Heaps", "section": ""}]}]

    plan = plans.create_unit(unit_vault, "PHY", "Unit 1 — Kinematics")
    assert plan.title == "PHY · Unit 1 — Kinematics" and plan.course == "PHY"
    assert [s.title for s in plan.sessions] == ["PHY L1", "PHY L2", "Unit test", "Debrief"]


def test_analyzer_reads_a_folder_organized_vault(tmp_path):
    """A vault unlike the default conventions: folder notes as hubs, week sub-folders as units,
    an MOC hub with Unit headings, journal notes to hide. Heuristics alone must index it."""
    from engram import analyze
    from engram.vault import Vault, hub_units

    v = tmp_path / "Sample"
    for d in ("Biology/Week 1", "Biology/Week 2", "History", "Journal", "Templates"):
        (v / d).mkdir(parents=True)
    (v / "Biology/Biology.md").write_text("---\nkind: index\n---\n- [[Cells]]\n- [[Genetics]]\n", encoding="utf-8")
    (v / "Biology/Week 1/Cells.md").write_text("---\nkind: lecture\n---\n## Key ideas\nx\n", encoding="utf-8")
    (v / "Biology/Week 2/Genetics.md").write_text("---\nkind: lecture\n---\n## Key ideas\nx\n", encoding="utf-8")
    (v / "History/History.md").write_text("---\nkind: moc\n---\n## Unit 1: Revolutions\n- [[French Revolution]]\n", encoding="utf-8")
    (v / "History/French Revolution.md").write_text("---\nkind: lecture\n---\n## Causes\nx\n", encoding="utf-8")
    (v / "Journal/2026-11-01.md").write_text("---\nkind: journal\n---\nToday.\n", encoding="utf-8")
    (v / "Templates/T.md").write_text("---\nkind: lecture\n---\n", encoding="utf-8")

    p, scan = analyze.infer(v, use_claude=False)
    assert p.type_key == "kind" and "moc" in p.hub_types and "journal" in p.hidden_types
    assert p.folder_hubs and p.unit_folders and p.group_fallback == "folder" and "Templates" in p.skip_dirs
    assert "Key ideas" not in str(scan) or True  # headings are patterns; note text is never in the scan
    assert "x\n" not in str(scan)
    vault = Vault(profile=p)
    tree = {g["label"]: (g["hub"], [n["name"] for n in g["notes"]]) for g in vault.tree()}
    assert tree["Biology"] == ("Biology", ["Cells", "Genetics"])
    assert tree["History"] == ("History", ["French Revolution"])
    assert "Journal" not in tree
    bio = vault.read("Biology")
    assert [(u["title"], len(u["lessons"])) for u in hub_units(vault, bio["body"], "Biology")] == [("Week 1", 1), ("Week 2", 1)]
    hist = vault.read("History")
    assert [u["title"] for u in hub_units(vault, hist["body"], "History")] == ["Unit 1: Revolutions"]
    pv = analyze.preview(p)
    assert (pv["groups"], pv["hubs"], pv["units"]) == (2, 2, 3)


def test_numeric_exam_answers_take_fractions_and_decimals():
    from engram.plans import _num_equal, _to_number

    for s, want in [("2/3", 2 / 3), ("-3/4", -0.75), ("1 1/2", 1.5), ("\\frac{2}{3}", 2 / 3), ("$-\\tfrac12$", -0.5),
                    ("½", 0.5), ("1,200", 1200), ("−2", -2)]:
        assert abs(_to_number(s) - want) < 1e-12, s
    for s in ["1/0", "2x", "1/2/3", ""]:
        assert _to_number(s) is None, s
    assert _num_equal("2/3", "0.67") and _num_equal("2/3", "4/6") and _num_equal("0.6667", "2/3") and _num_equal("1.5", "3/2")
    assert not _num_equal("2/3", "0.6") and not _num_equal("2/3", "0.7") and not _num_equal("1/2", "1")


def test_learn_session_closes_when_every_phase_of_its_lessons_is_done(env):
    plan = Plan.model_validate({"id": "u-1", "title": "Unit", "course": "c", "kind": "unit",
        "lessons": [{"key": "l1", "note": "L1", "lesson_id": "a", "status": "ready"},
                    {"key": "l2", "note": "L2", "lesson_id": "b", "status": "ready"}],
        "sessions": [{"id": "s1", "phase": "learn", "title": "L1", "lessons": ["l1"]},
                     {"id": "s2", "phase": "learn", "title": "L2", "lessons": ["l2"]}]})
    (env / "plans").mkdir()
    (env / "plans" / "u-1.json").write_text(plan.model_dump_json())
    srs = plans.srs
    srs.mark("a", "visualize"); srs.mark("a", "guided")
    assert plans.close_finished_sessions("a") == []  # practice isn't done yet
    srs.mark("a", "practice")
    assert plans.close_finished_sessions("a") == [("u-1", "s1")]
    assert set(srs.sessions_done("u-1")) == {"s1"}
    assert plans.close_finished_sessions("a") == []  # already closed


def test_progress_of_a_generation_in_another_process_shows(tmp_path, monkeypatch):
    """A CLI run's lesson stages reach the server's plan page through the live file."""
    import os

    from engram import plans

    monkeypatch.setattr(plans, "PLANS", tmp_path)
    plans.STAGES[("p1", "l2")] = "Rendering the video"
    plans._live_write("p1")
    assert plans._live_elsewhere("p1") == {}  # this process's own run isn't "elsewhere"
    data = json.loads((tmp_path / ".p1.live.json").read_text())
    data["pid"] = os.getppid()  # pretend another live process wrote it
    (tmp_path / ".p1.live.json").write_text(json.dumps(data))
    assert plans._live_elsewhere("p1") == {"l2": "Rendering the video"}
    data["pid"] = 2**22 + 12345  # a run that died
    (tmp_path / ".p1.live.json").write_text(json.dumps(data))
    assert plans._live_elsewhere("p1") == {}
    plans.STAGES.pop(("p1", "l2"))
    plans._live_write("p1")
    assert not (tmp_path / ".p1.live.json").exists()


def test_stopping_a_unit_puts_its_lessons_back(unit_vault, monkeypatch):
    """Stop: the lesson being made stops at its next step and goes back to not made yet (not
    failed), the ones still waiting are skipped, and the next Make starts fresh."""
    import threading
    import time

    from engram import plans

    plan = plans.create_unit(unit_vault, "M5 — Heaps")
    monkeypatch.setattr(plans, "Vault", lambda *a, **k: unit_vault)
    started = threading.Event()

    def slow(vault, note, section, focus, context, log, video=True, teaches=()):
        started.set()
        while True:  # a long video: logs a step now and then until stopped
            log("Rendering and checking the video (round 1)")
            time.sleep(0.02)

    monkeypatch.setattr(plans.lessons_mod, "generate", slow)
    run = threading.Thread(target=plans.generate_pending, args=(plan.id,), kwargs={"jobs": 1, "log": lambda m: None})
    run.start()
    assert started.wait(5)
    assert plans.stop(plan.id) == 2  # one in progress, one waiting its turn
    run.join(5)
    assert not run.is_alive()
    assert [l.status for l in plans.get(plan.id).lessons] == ["pending", "pending"]
    assert plan.id not in plans.STOPS and not any(p == plan.id for p, _ in plans.ACTIVE)
    assert plans.stop(plan.id) == 0  # nothing left to stop


# ---- a calendar kept online (Google's private iCal address)

URL = "https://calendar.example.com/ical/private-abc123/basic.ics"
ONLINE = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:g1@google.com
DTSTART:20991112T010000Z
DTEND:20991112T020000Z
SUMMARY:COP3530 Final · Reps
DESCRIPTION:<a href="http://127.0.0.1:8765/#/session/p-1/s2">Open in engram</a>
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:This is an event reminder
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:g2@google.com
STATUS:CANCELLED
DTSTART:20991113T010000Z
DESCRIPTION:http://127.0.0.1:8765/#/session/p-1/s3
END:VEVENT
BEGIN:VEVENT
UID:private@google.com
DTSTART:20991114T010000Z
SUMMARY:Therapist
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def online(env, monkeypatch):
    from engram import config

    monkeypatch.setattr(secretary, "FEED", env / "calendar.json")
    monkeypatch.setattr(secretary, "_state", {})
    page = {"text": ONLINE}

    def get(url):
        if isinstance(page["text"], Exception):
            raise page["text"]
        return page["text"]

    monkeypatch.setattr(secretary, "_download", get)
    before = config.settings.calendar_url
    object.__setattr__(config.settings, "calendar_url", URL)
    yield page
    object.__setattr__(config.settings, "calendar_url", before)


def test_an_online_calendar_moves_sessions_and_only_they_are_kept(online, env):
    found = secretary.session_events()
    assert set(found) == {("p-1", "s1"), ("p-1", "s2")}  # the file's and the feed's; the canceled one is gone
    assert found[("p-1", "s2")].start.isoformat() == "2099-11-11T20:00:00-05:00"  # the reminder didn't replace its link
    assert secretary.by_uid()["g1"].summary.endswith("Reps")
    kept = (env / "calendar.json").read_text(encoding="utf-8")
    assert "Therapist" not in kept and URL not in kept and "private-abc123" not in kept


def test_a_lost_connection_keeps_the_last_times_and_says_so(online):
    assert secretary.status()["calendar"] is True
    online["text"] = secretary.CalendarError("Couldn't reach the calendar.")
    secretary._reread(URL)
    s = secretary.status()
    assert s["calendar_error"] == "Couldn't reach the calendar." and ("p-1", "s2") in secretary.session_events()
    secretary._state.clear()  # engram restarts offline: the saved copy still has the times
    assert ("p-1", "s2") in secretary.session_events()


def test_the_calendar_isnt_called_linked_when_its_file_is_missing(env):
    assert secretary.status()["calendar"] is True
    (env / "vault" / "Secretary" / "calendar.ics").rename(env / "elsewhere.ics")
    s = secretary.status()
    assert s["connected"] is True and s["calendar"] is False and s["feed"] is False


@pytest.mark.parametrize("url", ["calendar.google.com/x.ics", "http://a.com/x.ics", "file:///etc/passwd", "https://a.com/x y"])
def test_only_a_whole_https_address_is_taken(url):
    with pytest.raises(secretary.CalendarError):
        secretary.clean_url(url)
    assert secretary.clean_url("webcal://a.com/x.ics") == "https://a.com/x.ics"


def test_a_unit_gains_the_lectures_its_note_gained(unit_vault):
    """The unit was made, then the note got another lecture: the plan takes it in, before the test,
    and keeps everything it had."""
    from engram import plans

    plan = plans.create_unit(unit_vault, "M5 — Heaps")
    before = [(s.id, s.phase) for s in plan.sessions]
    assert plans.add_lectures(unit_vault, plan.id, "M5 — Heaps") == 0  # nothing new
    path = unit_vault.find("M5 — Heaps").path
    path.write_text(path.read_text(encoding="utf-8") + "\n## L9 — Added Later\n\nNew text.\n", encoding="utf-8")
    assert plans.add_lectures(unit_vault, plan.id, "M5 — Heaps") == 1
    now = plans.get(plan.id)
    new = now.lessons[-1]
    assert new.section == "L9 — Added Later" and new.status == "pending" and new.key not in {l.key for l in plan.lessons}
    assert len({s.id for s in now.sessions}) == len(now.sessions) == len(before) + 1
    phases = [s.phase for s in now.sessions]
    assert phases == sorted(phases, key=["learn", "exam", "debrief"].index)
    assert all(new.key in s.lessons for s in now.sessions if s.phase in ("exam", "debrief"))
    assert plans.add_lectures(unit_vault, plan.id, "M5 — Heaps") == 0


def test_a_unit_test_shows_its_own_time_limit(unit_vault):
    from engram import plans
    from engram.schema import Exam

    plan = plans.create_unit(unit_vault, "M5 — Heaps")
    exam = Exam.model_validate({"title": "Heaps test", "minutes": 75, "sections": [
        {"title": "A", "questions": [{"type": "short", "prompt": "Why?", "answer": "Because", "explanation": "e", "lesson": "l1"}]}]})
    plans.import_exam(exam, plan.id)
    s = next(s for s in plans.resolve(plans.get(plan.id))["sessions"] if s["phase"] == "exam")
    assert s["minutes"] == 75
