"""YouTube thumbnails: what the ideas call must return, that saving them never makes a finished render stale,
and the lines for YouTube Studio's Education fields."""

import os

import pytest

from engram import covers
from engram.lessons import LessonStore
from engram.schema import Cover, Lesson, Video
from tests.test_shorts import short
from tests.test_video import GOOD

PROP = {"kind": "prop", "model": "trophy"}


@pytest.fixture
def pair(tmp_path, monkeypatch):
    store = LessonStore(tmp_path)
    monkeypatch.setattr(covers, "store", store)
    video = store.save(Lesson(id="vid-1", title="Heaps", summary="s", youtube=True, video=Video.model_validate(GOOD), shorts=["s-1"]))
    return store, [video, store.save(Lesson(id="s-1", title="Why three", summary="d", youtube=True, short_of="vid-1", video=short()))]


def reply(**change):
    ids = ["v0#1", "v0#2", "v0#3", "v1"]
    return {"covers": [{"id": i, "words": f"Idea {n}", "hot": "Idea", "art": [PROP], **change.get(i, {})} for n, i in enumerate(ids)],
            "listing": {"titles": ["Heaps", "Another title"], "type": "Concept overview", "level": "Undergraduate"}}


def test_a_video_gets_three_ideas_and_a_short_one_without_making_a_render_stale(pair, monkeypatch):
    store, items = pair
    os.utime(store._path("vid-1"), (1000, 1000))
    asked = []
    monkeypatch.setattr(covers, "_ask_json", lambda system, prompt, check, **k: asked.append(prompt) or check(reply()))
    covers.ideas(items)
    video, small = store.get("vid-1"), store.get("s-1")
    assert [len(video.covers), len(small.covers)] == [3, 1]
    assert len({c.ground for c in video.covers}) == 3  # they must differ to be worth testing
    assert video.listing.titles == ["Another title"]  # never its own title again
    assert store._path("vid-1").stat().st_mtime == 1000
    covers.ideas(items)
    assert len(asked) == 1  # kept: no second call
    covers.ideas(items, again=True)
    assert "Already tried" in asked[1]


@pytest.mark.parametrize("bad, why", [
    ({"v0#2": {"art": [{"kind": "prop", "model": "zorblax"}]}}, "zorblax"),
    ({"v0#1": {"art": [PROP, PROP]}}, "must look different"),
    ({"v1": {"words": "far too many words to read on a phone"}}, "words"),
    ({"v0#3": {"id": "nope"}}, "no cover for v0#3"),
])
def test_an_idea_that_cant_be_drawn_is_sent_back(pair, monkeypatch, bad, why):
    monkeypatch.setattr(covers, "_ask_json", lambda system, prompt, check, **k: check(reply(**bad)))
    with pytest.raises(ValueError, match=why):
        covers.ideas(pair[1])


def test_the_problems_box_lists_each_explanation_on_the_finished_videos_clock():
    plan = {"speed": 2.0, "checks": {"4": {"reveal_at": 190.0, "question": "What is $5n^2 \\times 2$ when **n** is 3?"}, "1": {"reveal_at": 64.0, "question": "How many\nchecks?"}, "9": {}}}
    assert covers.problems(plan) == "0:32 How many checks?\n1:35 What is 5n² × 2 when n is 3?"
    assert covers.problems({}) == ""


def test_the_checklist_only_names_the_fields_that_apply():
    lesson = Lesson(title="t", summary="s", youtube=True, covers=[Cover(art=[PROP])] * 3, listing={"level": "Undergraduate"})
    text = "\n".join(covers.checklist(lesson, "0:32 How many?"))
    assert "Type: Concept overview" in text and "Level: Undergraduate" in text and "problems.txt" in text and "A/B testing" in text
    assert "Academic system" not in text and "Exam, course" not in text
