"""A reply that is valid JSON but the wrong shape (an empty shorts plan) is kept and asked again,
like a reply that didn't parse, instead of failing the lesson."""
import json

import pytest

from engram import lessons, shorts
from engram.schema import Lesson, Video

SCENE = {"heading": "Arrays", "kind": "concept", "beats": [{"narration": "An array sits in one block.", "actions": []}]}


@pytest.fixture()
def replies(monkeypatch, tmp_path):
    """Queue up the model's replies; collect the prompts it was sent and the replies kept as bad."""
    queue, sent, kept = [], [], []
    monkeypatch.setattr(lessons.llm, "complete", lambda system, prompt, **kw: sent.append(prompt) or queue.pop(0))
    monkeypatch.setattr(lessons, "_keep_bad_reply", lambda text, err: kept.append(err))
    return queue, sent, kept


def test_an_empty_shorts_plan_is_asked_again(replies):
    queue, sent, _ = replies
    lesson = Lesson(title="t", summary="s", youtube=True, video=Video.model_validate({"scenes": [SCENE]}))
    queue += [json.dumps({"shorts": []}), json.dumps({"shorts": [{"title": "A", "hook": "B"}]})]
    assert shorts.plan(lesson, "body") == [{"title": "A", "hook": "B"}]
    assert len(sent) == 2
