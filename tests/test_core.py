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
