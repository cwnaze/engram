from engram.schema import Video
from engram.video import MINOR, layout_check, static_check, verify

GOOD = {
    "palette": {"c1": "the new key"},
    "scenes": [
        {"heading": "Hook", "kind": "hook", "beats": [
            {"narration": "What comes out first?", "teach": "the question",
             "actions": [{"do": "add", "at": "What comes", "obj": {"type": "title", "id": "q", "x": 960, "y": 500, "text": "first?", "color": "c1"}}]}]},
        {"heading": "Insert", "kind": "concept", "beats": [
            {"narration": "Here is a heap with three at the top.", "teach": "min at root",
             "actions": [{"do": "add", "at": "Here is a heap", "obj": {"type": "tree", "id": "h", "x": 960, "y": 500, "w": 600, "h": 300,
                                                                        "root": {"id": "n3", "label": "3", "children": [{"id": "n5", "label": "5"}]}}},
                         {"do": "focus", "at": "three at the top", "ids": ["n3"]},
                         {"do": "payoff", "at": "top", "id": "n3"}]}],
         "check": {"question": "Where is the minimum?", "choices": ["root", "leaf"], "answer": "root"}},
        {"heading": "Recap", "kind": "recap", "beats": [
            {"narration": "Three stays on top.", "teach": "recap", "actions": [{"do": "camera", "at": "Three", "scene": 1}]}]},
    ],
}


def test_good_storyboard_passes_static_checks():
    assert static_check(Video.model_validate(GOOD)) == []


def test_static_check_catches_rule_breaks():
    bad = Video.model_validate(GOOD).model_dump()
    beat = bad["scenes"][1]["beats"][0]
    beat["teach"] = ""
    beat["actions"].append({"do": "add", "at": "not said", "obj": {"type": "text", "id": "t", "x": 5, "y": 500, "text": "a whole sentence on the screen here"}})
    beat["actions"].append({"do": "focus", "at": "heap", "ids": ["ghost"]})
    bad["scenes"][1]["beats"][0]["actions"] = [a for a in beat["actions"] if a["do"] != "payoff"]
    fails = "\n".join(static_check(Video.model_validate(bad)))
    for expect in ["'teach' is empty", "isn't in the narration", "is a sentence", "outside the safe area", "'ghost'", "0 payoffs"]:
        assert expect in fails, expect


def test_verify_finds_dead_air_and_static_frames():
    video = Video.model_validate(GOOD)
    beats = [{"n": 0, "scene": 1, "beat": 0, "start": 0, "speech_end": 9, "end": 9, "payoff": False, "teach": "x",
              "narration": "long", "moves": [{"do": "add", "at": "a", "t": 0}]}]
    events = [{"at": 0.0, "do": "add"}, {"at": 8.0, "do": "focus"}]
    frames = [{"t": i * 5 / 30, "diff": 0.0 if i else 5.0} for i in range(54)]
    fails, table = verify(video, {"beats": beats, "events": events, "frames": frames, "texts": []})
    assert any("Nothing new happens from 0.0s to 8.0s" in f for f in fails)
    assert any("doesn't change" in f for f in fails)
    assert table.startswith("| Time | What is being taught | What moves | Synced word |")


def test_static_check_flags_color_on_everything():
    busy = Video.model_validate(GOOD).model_dump()
    beat = busy["scenes"][1]["beats"][0]
    beat["actions"].append({"do": "add", "at": "Here is", "objs": [
        {"type": "node", "id": f"x{i}", "x": 300 + i * 200, "y": 800, "label": str(i), "color": "c1"} for i in range(5)]})
    fails = static_check(Video.model_validate(busy))
    assert any(f.startswith(MINOR) and "accent marks nothing" in f for f in fails)


def test_layout_check_reports_each_problem_once(tmp_path):
    from PIL import Image

    low = tmp_path / "low.png"
    Image.new("RGB", (200, 100), (240, 240, 240)).save(low)
    Image.new("RGB", (40, 20), (200, 200, 200)).save(tmp_path / "glyph.png")
    im = Image.open(low)
    im.paste(Image.open(tmp_path / "glyph.png"), (20, 20))
    im.save(low)
    beats = [{"scene": 0, "beat": 0, "start": 0, "end": 5}]
    rest = {"file": str(low), "texts": [{"id": "lbl", "text": "pale", "box": [10, 10, 60, 40]}],
            "findings": [{"code": "overlap-shape", "id": "a", "text": "A", "other": "b"},
                         {"code": "small", "id": "t", "text": "tiny", "px": 20}]}
    fails = layout_check({"beats": beats, "layout": [{"t": 1.0, **rest}, {"t": 2.0, **rest}]})
    assert len(fails) == 3
    assert any("collides with b" in f for f in fails)
    assert any("too small" in f for f in fails)
    assert any("contrast" in f and "needs 3:1" in f for f in fails)


def test_repair_patch_replaces_only_named_scenes():
    from engram.video import apply_patch

    scene = lambda h: {"heading": h, "kind": "concept", "beats": [{"narration": f"{h}.", "actions": []}]}
    v = Video.model_validate({"palette": {"c1": "x"}, "scenes": [scene("one"), scene("two"), scene("three")]})
    out = apply_patch(v, {"scenes": [{"index": 2, **scene("TWO")}]})
    assert [s.heading for s in out.scenes] == ["one", "TWO", "three"] and out.palette == {"c1": "x"}
    assert [s.heading for s in v.scenes] == ["one", "two", "three"]  # the original is untouched
    whole = apply_patch(v, {"scenes": [scene("a"), scene("b"), scene("c")]})  # a full rewrite still works
    assert [s.heading for s in whole.scenes] == ["a", "b", "c"]
    import pytest
    from engram import llm
    with pytest.raises(llm.LLMError):
        apply_patch(v, {"scenes": [{"index": 9, **scene("nope")}]})


def test_pronunciation_keeps_word_count(monkeypatch):
    from engram import video as V

    beat = lambda n: {"narration": n, "actions": []}
    v = Video.model_validate({"scenes": [{"heading": "h", "beats": [beat("A reflects every point."), beat("A matrix is a grid."), beat("Here x1 moves.")]}]})
    monkeypatch.setattr(V, "_ask_json", lambda *a, **k: {"say": {"1": "Ay reflects every point.", "2": "Ay matrix is a grid, really.", "3": "Here ex-one moves."}})
    assert V.add_pronunciation(v) == 2
    beats = v.scenes[0].beats
    assert beats[0].say == "Ay reflects every point." and beats[0].narration == "A reflects every point."
    assert beats[1].say == ""  # a different word count would break caption timing: dropped
    assert beats[2].say == "Here ex-one moves."
