"""A reply that is valid JSON but the wrong shape (a storyboard batch with no scenes, an empty shorts
plan) is kept and asked again, like a reply that didn't parse, instead of failing the lesson."""
import json

import pytest

from engram import lessons, llm, shorts
from engram.schema import Lesson, Video
from engram.video import batch_scenes, storyboard

SCENE = {"heading": "Arrays", "kind": "concept", "beats": [{"narration": "An array sits in one block.", "actions": []}]}


@pytest.fixture()
def replies(monkeypatch, tmp_path):
    """Queue up the model's replies; collect the prompts it was sent and the replies kept as bad."""
    queue, sent, kept = [], [], []
    monkeypatch.setattr(lessons.llm, "complete", lambda system, prompt, **kw: sent.append(prompt) or queue.pop(0))
    monkeypatch.setattr(lessons, "_keep_bad_reply", lambda text, err: kept.append(err))
    return queue, sent, kept


def test_a_batch_with_no_scenes_is_asked_again(replies):
    queue, sent, kept = replies
    queue += [json.dumps({"scenes": []}), json.dumps({"scenes": [SCENE, {**SCENE, "kind": "recap"}]})]
    got = lessons._ask_json("sys", "write 10-11", check=lambda d: batch_scenes(d, 2, 10, 11))
    assert len(got["scenes"]) == 2
    assert len(sent) == 2 and "asked for scenes 10-11" in sent[1]
    assert kept and "got 0" in kept[0]


def test_two_bad_batches_still_fail(replies):
    queue, _, _ = replies
    queue += [json.dumps({"scenes": []})] * 2
    with pytest.raises(llm.LLMError):
        lessons._ask_json("sys", "p", check=lambda d: batch_scenes(d, 2, 10, 11))


@pytest.mark.parametrize("reply", [{"scene": SCENE}, SCENE])
def test_a_lone_scene_is_taken(reply):
    assert batch_scenes(reply, 1, 3, 3)["scenes"] == [SCENE]


def test_a_malformed_scene_is_a_bad_reply():
    with pytest.raises(ValueError):
        batch_scenes({"scenes": [{"heading": "no beats"}]}, 1, 3, 3)


def test_storyboard_survives_an_empty_batch(replies, tmp_path):
    queue, _, _ = replies
    outline = {"palette": {}, "scenes": [{"heading": "Hook", "kind": "hook"}, {"heading": "Arrays", "kind": "concept"},
                                         {"heading": "Recap", "kind": "recap"}]}
    queue += [json.dumps(outline),
              json.dumps({"scenes": [{**SCENE, "kind": "hook"}, SCENE, SCENE]}),  # hook + BATCH
              json.dumps({"scenes": []}), json.dumps({"scenes": [{**SCENE, "kind": "recap"}]})]
    outline["scenes"].insert(2, {"heading": "Lists", "kind": "concept"})
    queue[0] = json.dumps(outline)
    video = storyboard("note", "body", Lesson(title="t", summary="s", youtube=True))
    assert isinstance(video, Video) and len(video.scenes) == 4


def test_an_empty_shorts_plan_is_asked_again(replies):
    queue, sent, _ = replies
    lesson = Lesson(title="t", summary="s", youtube=True, video=Video.model_validate({"scenes": [SCENE]}))
    queue += [json.dumps({"shorts": []}), json.dumps({"shorts": [{"title": "A", "hook": "B"}]})]
    assert shorts.plan(lesson, "body") == [{"title": "A", "hook": "B"}]
    assert len(sent) == 2
