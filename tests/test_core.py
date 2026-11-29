import json
from pathlib import Path

from engram.schema import Lesson
from engram.srs import SRS, schedule
from engram.vault import Vault, extract_section, sections, split_frontmatter
from engram.llm import extract_json

ROOT = Path(__file__).resolve().parent.parent

NOTE = """---
tags:
  - school/cop3530
type: note
course: cop3530
module: M5
---
# Heaps

## L1 — Priority Queues
---
Intro.

### Naive implementations
Arrays.

## L2 — Properties
Shape and order.

## Related
- [[COP3530]] — hub
"""


def test_frontmatter_and_sections():
    meta, body = split_frontmatter(NOTE)
    assert meta["course"] == "cop3530"
    titles = [(s["title"], s["level"]) for s in sections(body)]
    assert titles == [("L1 — Priority Queues", 2), ("Naive implementations", 3), ("L2 — Properties", 2)]
    l1 = extract_section(body, "L1 — Priority Queues")
    assert "Naive implementations" in l1 and "L2" not in l1


def test_vault_tree(tmp_path):
    (tmp_path / "COP3530.md").write_text("---\ntype: hub\ncourse: cop3530\n---\n# Hub\n")
    (tmp_path / "COP3530 M5 — Heaps.md").write_text(NOTE)
    (tmp_path / "COP3530 M10 — Graphs.md").write_text(NOTE.replace("M5", "M10"))
    (tmp_path / "Daily").mkdir()
    (tmp_path / "Daily" / "2026-11-18.md").write_text("---\ntype: daily\n---\n")
    tree = Vault(tmp_path).tree()
    assert len(tree) == 1 and tree[0]["hub"] == "COP3530"
    assert [n["name"] for n in tree[0]["notes"]] == ["COP3530 M5 — Heaps", "COP3530 M10 — Graphs"]
    note = Vault(tmp_path).read("COP3530 M5 — Heaps")
    assert note["links"] == ["COP3530"]


def test_schedule():
    ease, interval, reps = schedule(2.5, 0, 0, 2)
    assert (interval, reps) == (1, 1)
    ease, interval, reps = schedule(ease, interval, reps, 2)
    assert interval == 3
    _, interval, reps = schedule(ease, 3, 2, 2)
    assert interval == 7.5
    _, interval, reps = schedule(2.5, 30, 5, 0)
    assert reps == 0 and interval < 0.01


def test_srs_roundtrip(tmp_path):
    srs = SRS(tmp_path / "t.db")
    srs.add_cards("l1", [{"id": "c1", "type": "numeric", "prompt": "?", "answer": "1"}])
    assert [c["id"] for c in srs.due()] == ["c1"]
    srs.review("c1", "good")
    assert srs.due() == []
    assert srs.counts()["l1"] == {"cards": 1, "due": 0}


def test_extract_json():
    assert extract_json('Here you go:\n```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}


def test_example_lessons_validate():
    for path in (ROOT / "examples").glob("*.json"):
        Lesson.model_validate(json.loads(path.read_text()))


def test_cue_validation():
    from engram.lessons import _valid_cue
    narration = "Four's parent is eight, at index two."
    assert _valid_cue({"at": "four's parent is eight", "ref": "heap"}, narration, {"heap"})
    assert not _valid_cue({"at": "parent is nine", "ref": "heap"}, narration, {"heap"})  # not said
    assert not _valid_cue({"at": "index two", "ref": "arr"}, narration, {"heap"})  # not on stage


def test_demo_has_checks_and_cues():
    lesson = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text()))
    assert all(sc.check and sc.check.answer in sc.check.choices for sc in lesson.visualize)
    assert sum(len(b.cues) for sc in lesson.visualize for b in sc.beats) > 10


def test_storyboard_rules():
    from engram.lessons import storyboard_problems
    lesson = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text()))
    assert storyboard_problems(lesson) == []  # the demo is one sentence per beat, and nothing sits still
    lesson.visualize[0].beats.append(lesson.visualize[0].beats[0].model_copy(update={
        "narration": "First sentence here. Second sentence here.", "visual": None, "cues": []}))
    probs = storyboard_problems(lesson)
    assert len(probs) == 2 and "split" in probs[0] and "still" in probs[1]


def test_limit_reset_parsing():
    from datetime import datetime

    from engram.llm import LIMIT, limit_reset

    now = datetime(2026, 11, 24, 17, 30).astimezone()
    assert limit_reset("You've hit your session limit · resets 6pm (America/New_York)", now).hour == 18
    assert limit_reset("5-hour limit reached ∙ resets 3:30pm", now).day == 25  # already past today
    assert (limit_reset("Weekly limit reached · resets Nov 27, 9am", now).day, limit_reset("resets Nov 27, 9am", now).hour) == (27, 9)
    assert limit_reset("limit reached", now) is None
    assert LIMIT.search("Claude AI usage limit reached|1795564800") and not LIMIT.search("the speed limit is 55")


def test_generate_waits_out_the_limit_and_resumes(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from engram import lessons, llm

    monkeypatch.setattr(lessons, "DRAFTS", tmp_path)
    monkeypatch.setattr(lessons, "wait_until", lambda when: None)
    calls, logs = [], []

    def fake(vault, note, section, focus, context, log, draft):
        calls.append(draft)
        if len(calls) == 1:
            draft.write_text("{}")  # the practice half got saved before the limit hit
            log("Fixing the video (round 1)")
            raise llm.LimitError("limit", datetime.now().astimezone() + timedelta(hours=1))
        assert draft.exists()  # resumed from the same draft
        return "lesson"

    monkeypatch.setattr(lessons, "_generate", fake)
    assert lessons.generate(None, "N", log=logs.append) == "lesson"
    assert calls[0] == calls[1] and not calls[0].exists()  # draft cleaned up at the end
    assert "paused for the usage limit, resumes" in logs[1] and logs[1].startswith("Fixing the video (round 1)")
    assert lessons.stage_progress(logs[1]) == lessons.stage_progress("Fixing the video (round 1)")


def test_wait_until_follows_the_wall_clock(monkeypatch):
    """A nap that overshoots (the Mac slept) ends the wait as soon as the clock is past the time."""
    from datetime import datetime, timedelta

    from engram import lessons

    target = datetime.now().astimezone() + timedelta(hours=2)
    naps = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return target + timedelta(minutes=5) if naps else target - timedelta(hours=2)

    monkeypatch.setattr(lessons, "datetime", Clock)
    monkeypatch.setattr(lessons.time, "sleep", naps.append)
    lessons.wait_until(target)
    assert naps == [30.0]  # one short nap, then the clock (lid opened 2h later) says it's time


def test_kokoro_spelling_of_letter_a():
    """espeak reads "Ay" as "eye"; Kokoro gets "Eigh" (said "ay"), one word for one word."""
    from engram.tts import speakable

    line = "So Ay ex equals lambda, ay is Ay's scalar. Say Ay-transpose; Maybe Away."
    out = speakable(line, "kokoro")
    assert out == "So Eigh ex equals lambda, eigh is Eigh's scalar. Say Eigh-transpose; Maybe Away."
    assert len(out.split()) == len(line.split())
    assert speakable(line, "say") == line
