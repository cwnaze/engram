import json
import os

import pytest

from engram import direct, export, lessons, pictures, plans, script
from engram.schema import Card, Lesson, SceneCheck

TREES = ["tree a(b,c)", "graph a>b b>c c>a", "graph a>c b>c"]


@pytest.mark.parametrize("line", [*TREES, "tree 8(3(1,6),10(_,14))", "graph bare a@0,0 b@1,-2 a-b", "array 4 *8 _", "bars 3 5.5", "field -y, x",
                                  "plot x=-3..3; y=-1..9; x^2 dashed; open 1,1; text 1,2 any words", "draw disc 0,0 2; hole 0,0 .1",
                                  "surface cos(u), sin(u), v; u=0..2*pi"])
def test_lines_in_the_language(line):
    assert pictures.drawable(line)


@pytest.mark.parametrize("line", ["", "tree", "tree a(b", "tree a(,b)", "tree _(a)", "graph a->b", "cat 3", "plot \\frac{1}{x}", "plot foo(x)",
                                  "surface x^2; dot 1,1", "a ring of three nodes", "plot " + "x+" * 300 + "x"])
def test_lines_that_are_not(line):
    assert not pictures.drawable(line)


def test_pictures_are_all_or_none():
    q = {"question": "Which is a tree?", "choices": ["a", "b", "c"], "answer": "a"}
    assert SceneCheck(**q, pictures=TREES).pictures == TREES
    for bad in (TREES[:2], [*TREES[:2], "a cat"], [TREES[0], TREES[0], TREES[1]], [TREES[0], "tree  a(b, c)", TREES[1]], None, "tree a", []):
        assert SceneCheck.model_validate({**q, "pictures": bad}).pictures == []
    assert Card(type="numeric", prompt="2+2", answer="4").pictures == []


SCRIPT = """palette: c1=node
== concept | set=table | A tree
wrong: Anything branching is a tree.
(calm) Is a [1]ring a tree?
1 add node a 100 100 label=a
ask: Which is a tree? / *This one / A ring
pics: tree a(b,c) | graph a>b b>c c>a
check: Which has one root? / Two tops / *A chart / why: One top.
pics: graph a>c b>c | tree a(b,c)
again: How many roots? / *One / Two / why: One.
"""


def test_a_script_carries_pictures_both_ways():
    video = script.parse(SCRIPT)
    sc = video.scenes[0]
    assert sc.beats[0].predict.pictures == ["tree a(b,c)", "graph a>b b>c c>a"]
    assert sc.check.pictures == ["graph a>c b>c", "tree a(b,c)"] and sc.check.variant.pictures == []
    assert script.parse(script.write(video)).model_dump() == video.model_dump()
    _, checks = script.parse_fix("@ 1 check\ncheck: Which? / *x / y / why: z\npics: tree a(b) | tree a(b,c)")
    assert checks[1].pictures == ["tree a(b)", "tree a(b,c)"]


def test_every_writer_of_questions_is_taught_them():
    from engram import video
    for text in (lessons.SYSTEM, lessons.PRACTICE_SYSTEM, lessons.CHECKS_SYSTEM, video.VARIANT_SYSTEM, plans.UNIT_EXAM_SYSTEM, direct.writer(5)):
        assert pictures.LANGUAGE in text


def _lesson():
    return Lesson.model_validate({
        "id": "trees-1", "title": "Trees", "summary": "s", "source_note": "n",
        "guided": [{"title": "g", "setup": "s", "steps": [{"instruction": "i", "question": "1+1", "answer_type": "numeric", "answer": "2", "explanation": "e"}]}],
        "video": {"scenes": [{"heading": "A tree", "beats": [{"narration": "Look."}],
                              "check": {"question": "Which of these is a tree?", "choices": ["one", "ring", "shared"], "answer": "one"}}]},
        "practice": [{"id": "c1", "type": "mcq", "prompt": "Why?", "choices": ["a", "b"], "answer": "a"}, {"id": "c2", "type": "numeric", "prompt": "2+2", "answer": "4"}]})


def test_old_questions_get_theirs_and_keep_their_words(monkeypatch, tmp_path):
    asked = {}

    def reply(system, prompt, **kw):
        asked.update(json.loads(prompt))
        return {"pictures": {"q1": TREES, "q2": ["nonsense", "tree a"], "q9": TREES}}

    monkeypatch.setattr(lessons, "_ask_json", reply)
    store, seen = lessons.LessonStore(tmp_path), []
    monkeypatch.setattr(lessons, "store", store)
    monkeypatch.setattr("engram.srs.srs.update_card_data", seen.extend)
    lesson = store.save(_lesson())
    os.utime(tmp_path / "trees-1.json", (1000, 1000))
    assert pictures.backfill([lesson]) == {0: 1}
    assert set(asked) == {"q1", "q2"} and asked["q2"]["question"] == "Why?"  # nothing without choices
    pictures.save(lesson)
    ck = store.get("trees-1").video.scenes[0].check
    assert ck.pictures == TREES and ck.choices == ["one", "ring", "shared"]
    assert (tmp_path / "trees-1.json").stat().st_mtime == 1000
    assert [c["pictures"] for c in seen if c["id"] == "trees-1-check-0"] == [TREES]


def test_an_exported_check_has_them_in_its_shuffled_order(monkeypatch):
    lesson = _lesson()
    lesson.video.scenes[0].check.pictures = TREES
    monkeypatch.setattr(export, "_reveals", lambda *a: {0: {"order": ["ring", "shared", "one"], "answer": "one"}})
    assert export.reveals(lesson)[0]["pictures"] == [TREES[1], TREES[2], TREES[0]]
