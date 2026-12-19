import copy

from engram import video as V
from engram.schema import Lesson, Video


def vid():
    beat = lambda text, act: {"narration": text, "say": "", "teach": "t", "actions": [act]}
    box = lambda i: {"do": "add", "at": "clock", "obj": {"type": "box", "id": i, "x": 900, "y": 500, "label": "clock"}}
    return Video.model_validate({"palette": {"c1": "time"}, "scenes": [
        {"heading": "Hook", "kind": "hook", "beats": [beat("Watch the clock run.", box("a"))]},
        {"heading": "Two", "kind": "concept", "misconception": "m", "beats": [beat("The clock never stops.", box("b")), beat("And money leaks.", box("c"))],
         "check": {"question": "q", "choices": ["x", "y"], "answer": "x"}}]})


def test_the_lock_puts_every_word_back():
    old = vid()
    new = copy.deepcopy(old)
    new.scenes[1].beats[0].narration = "A different sentence entirely."
    new.scenes[1].beats[0].actions = [{"do": "add", "at": "clock", "obj": {"type": "icon", "id": "b", "x": 900, "y": 500, "icon": "clock"}}]
    new.scenes[1].check = None
    got = V.lock_words(new, old)
    assert [b.narration for s in got.scenes for b in s.beats] == [b.narration for s in old.scenes for b in s.beats]
    assert got.scenes[1].check == old.scenes[1].check
    assert got.scenes[1].beats[0].actions[0]["obj"]["type"] == "icon"  # the new picture stays


def test_a_scene_whose_beats_changed_goes_back_whole():
    old = vid()
    new = copy.deepcopy(old)
    new.scenes[1].beats = new.scenes[1].beats[:1]  # merged two beats: the recording no longer lines up
    new.scenes[0].beats[0].actions = [{"do": "add", "at": "clock", "obj": {"type": "icon", "id": "a", "x": 900, "y": 500, "icon": "clock"}}]
    got = V.lock_words(new, old)
    assert len(got.scenes[1].beats) == 2 and got.scenes[1] == old.scenes[1]
    assert got.scenes[0].beats[0].actions[0]["obj"]["type"] == "icon"
    assert V.lock_words(Video.model_validate({**new.model_dump(), "scenes": [new.scenes[0].model_dump()]}), old) == old


def test_redraw_rewrites_actions_and_keeps_words(monkeypatch):
    old = vid()

    def fake(system, prompt, **k):
        assert "words are fixed" in system
        data = {"scenes": []}
        for s in (old.scenes[:2] if "Scenes 1-2" in prompt else []):
            d = s.model_dump()
            for b in d["beats"]:
                b["narration"] = "Reworded by the model."  # the lock undoes this
                b["actions"] = [{"do": "add", "at": "clock", "obj": {"type": "icon", "id": b["actions"][0]["obj"]["id"], "x": 900, "y": 500, "icon": "clock"}}]
            data["scenes"].append(d)
        return k["check"](data)

    monkeypatch.setattr(V, "_ask_json", fake)
    got = V.redraw_board(Lesson(id="l", title="T", summary="", youtube=True, video=old))
    assert [b.narration for s in got.scenes for b in s.beats] == [b.narration for s in old.scenes for b in s.beats]
    assert all(b.actions[0]["obj"]["type"] == "icon" for s in got.scenes for b in s.beats)
    assert got.scenes[1].check == old.scenes[1].check
