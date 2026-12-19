from engram.schema import Video
from engram.video import MINOR, layout_check, static_check, verify

GOOD = {
    "palette": {"c1": "the new key"},
    "scenes": [
        {"heading": "Hook", "kind": "hook", "beats": [
            {"narration": "What comes out first?", "teach": "the question",
             "actions": [{"do": "add", "at": "What comes", "obj": {"type": "title", "id": "q", "x": 960, "y": 500, "text": "first?", "color": "c1"}}]}]},
        {"heading": "Insert", "kind": "concept", "misconception": "the newest key sits at the top", "beats": [
            {"narration": "Which number sits at the top?", "teach": "where the minimum is",
             "actions": [{"do": "add", "at": "Which number", "obj": {"type": "caption", "id": "cap", "x": 960, "y": 900, "text": "where is the smallest?"}}],
             "predict": {"prompt": "Where does the smallest key sit?", "choices": ["at the root", "at a leaf"], "answer": "at the root"}},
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


def test_a_concept_scene_needs_its_misconception():
    bare = Video.model_validate(GOOD)
    bare.scenes[1].misconception = ""
    assert any("misconception" in f for f in static_check(bare))


def test_static_check_catches_rule_breaks():
    bad = Video.model_validate(GOOD).model_dump()
    beat = bad["scenes"][1]["beats"][1]
    beat["teach"] = ""
    beat["actions"].append({"do": "add", "at": "not said", "obj": {"type": "text", "id": "t", "x": 5, "y": 500, "text": "a whole sentence on the screen here"}})
    beat["actions"].append({"do": "focus", "at": "heap", "ids": ["ghost"]})
    bad["scenes"][1]["beats"][1]["actions"] = [a for a in beat["actions"] if a["do"] != "payoff"]
    fails = "\n".join(static_check(Video.model_validate(bad)))
    for expect in ["'teach' is empty", "isn't in the narration", "is a sentence", "outside the safe area", "'ghost'", "0 payoffs"]:
        assert expect in fails, expect


def test_static_check_wants_a_prediction_before_the_payoff():
    sb = Video.model_validate(GOOD).model_dump()
    scene = sb["scenes"][1]
    predict = scene["beats"][0].pop("predict")
    assert any("has no predict prompt" in f for f in static_check(Video.model_validate(sb)))
    scene["beats"][1]["predict"] = predict  # on the payoff's own beat: too late
    assert any("before the payoff" in f for f in static_check(Video.model_validate(sb)))
    scene["beats"][1].pop("predict")
    scene["beats"][0]["predict"] = {**predict, "answer": "in the middle"}
    assert any("isn't one of its choices" in f for f in static_check(Video.model_validate(sb)))
    sb["scenes"][0]["beats"][0]["predict"] = predict
    assert any("only concept scenes" in f for f in static_check(Video.model_validate(sb)))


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


def test_static_check_places_objects_on_axes_from_the_same_add():
    sb = Video.model_validate(GOOD).model_dump()
    beat = sb["scenes"][1]["beats"][0]
    beat["actions"].append({"do": "add", "at": "Here is", "objs": [
        {"type": "axes", "id": "ax", "x": 960, "y": 540, "unit": 90},
        {"type": "node", "id": "p", "on": "ax", "x": -3, "y": -2, "label": "P"},  # plane coords: pixel (690, 720)
        {"type": "node", "id": "far", "on": "ax", "x": 12, "y": 0, "label": "F"},  # pixel 2040: off screen
        {"type": "node", "id": "early", "on": "ax2", "x": 0, "y": 0, "label": "E"},  # ax2 comes after it
        {"type": "axes", "id": "ax2", "x": 960, "y": 540},
    ]})
    fails = "\n".join(static_check(Video.model_validate(sb)))
    assert "'p' is placed on" not in fails and "p x=-3" not in fails and "p y=-2" not in fails
    assert "far x=12 (pixel 2040) is outside the safe area" in fails
    assert "'early' is placed on 'ax2', which isn't an axes object added before it" in fails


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


def test_clarify_keeps_animation_anchors(monkeypatch):
    from engram import lessons
    from engram import video as V
    from engram.schema import Lesson

    lesson = Lesson.model_validate({
        "title": "T", "summary": "s",
        "video": {"scenes": [{"heading": "h", "beats": [
            {"narration": "The mirror reverses the direction perpendicular.", "actions": [{"do": "focus", "at": "the mirror", "ids": []}]},
            {"narration": "Then A flips it.", "actions": [{"do": "focus", "at": "A flips", "ids": []}]}]}]},
        "guided": [{"title": "g", "setup": "s", "steps": [{"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e"}]}],
        "practice": [{"type": "short", "prompt": "Why?", "answer": "a", "explanation": "Maps to it."}],
    })
    monkeypatch.setattr(lessons, "_ask_json", lambda *a, **k: {"edits": {
        "n1.1": "The mirror flips the arrow over.",  # keeps "the mirror", fits the animation
        "n1.2": "Then the reflection flips it.",  # drops the anchor "A flips": rejected
        "p1.explanation": "The reflection sends (0, 1) to (0, -1).",
        "zz": "unknown id: ignored"}})
    monkeypatch.setattr(V, "add_pronunciation", lambda v: 0)
    r = lessons.clarify(lesson)
    beats = lesson.video.scenes[0].beats
    assert beats[0].narration == "The mirror flips the arrow over."
    assert beats[1].narration == "Then A flips it."
    assert lesson.practice[0].explanation == "The reflection sends (0, 1) to (0, -1)."
    assert r == {"edited": 2, "narration": 1}



def test_clarify_reverts_narration_that_outruns_the_animation(monkeypatch):
    from engram import lessons
    from engram import video as V
    from engram.schema import Lesson

    lesson = Lesson.model_validate({
        "title": "T", "summary": "s",
        "video": {"scenes": [{"heading": "h", "beats": [
            {"narration": "The mirror reverses it.", "actions": [{"do": "focus", "at": "The mirror", "ids": []}]}]}]},
        "guided": [{"title": "g", "setup": "s", "steps": [{"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e"}]}],
        "practice": [{"type": "short", "prompt": "Why?", "answer": "a"}],
    })
    long = "The mirror flips any vector that points straight out from it, so that vector lands on its own negative and its eigenvalue is negative one."
    monkeypatch.setattr(lessons, "_ask_json", lambda *a, **k: {"edits": {"n1.1": long}})
    monkeypatch.setattr(V, "add_pronunciation", lambda v: 0)
    assert lessons.clarify(lesson) == {"edited": 0, "narration": 0}
    assert lesson.video.scenes[0].beats[0].narration == "The mirror reverses it."


def test_storyboard_outlines_then_writes_in_batches(monkeypatch):
    from engram import video as V
    from engram.schema import Lesson

    plan = [{"heading": f"S{k}", "kind": "hook" if k == 1 else "recap" if k == 6 else "concept"} for k in range(1, 7)]
    calls = []

    def fake(system, prompt, model_cls=None, **kw):
        calls.append(prompt)
        if system is V.OUTLINE_SYSTEM:
            return {"palette": {"c1": "x"}, "scenes": plan}
        import re
        a, b = map(int, re.search(r"Write scenes (\d+)-(\d+)", prompt).groups())
        return {"scenes": [{"heading": f"S{k}", "kind": plan[k - 1]["kind"],
                            "beats": [{"narration": f"Scene {k}.", "actions": [{"do": "add", "obj": {"type": "node", "id": f"n{k}", "x": 100, "y": 100}}]}]}
                           for k in range(a, b + 1)]}

    monkeypatch.setattr(V, "_ask_json", fake)
    lesson = Lesson.model_validate({"title": "T", "summary": "s", "guided": [{"title": "g", "setup": "s", "steps": [
        {"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e"}]}],
        "practice": [{"type": "short", "prompt": "p", "answer": "a"}]})
    stages = []
    v = V.storyboard("N", "body", lesson, log=stages.append)
    assert [s.heading for s in v.scenes] == [f"S{k}" for k in range(1, 7)] and v.palette == {"c1": "x"}
    assert [re for re in stages] == ["Storyboarding the video (scenes 1-3 of 6)", "Storyboarding the video (scenes 4-5 of 6)", "Storyboarding the video (scenes 6-6 of 6)"]
    assert "n1: node in scene 1" in calls[2] and "Scene 1 (S1): Scene 1." in calls[2]  # later batches see earlier objects and narration
    from engram.lessons import stage_progress
    assert stage_progress(stages[0]) < stage_progress(stages[1]) < stage_progress(stages[2]) <= 40


def test_auto_fix_exits_lines_stretched_across_scenes():
    from engram.video import auto_fix, static_check

    add = lambda o: {"do": "add", "obj": o, "at": "one"}
    v = Video.model_validate({"scenes": [
        {"heading": "a", "kind": "hook", "beats": [{"narration": "one two.", "actions": [
            add({"type": "node", "id": "p", "x": 400, "y": 500}), add({"type": "node", "id": "q", "x": 900, "y": 500}),
            add({"type": "edge", "id": "pq", "from": "p", "to": "q"})]}]},
        {"heading": "b", "kind": "recap", "beats": [{"narration": "one two.", "actions": [
            {"do": "move", "id": "q", "x": 960, "y": 540, "at": "two"}]}]}]})
    assert any("pq now stretches" in f for f in static_check(v))
    fixed, notes = auto_fix(v)
    acts = fixed.scenes[1].beats[0].actions
    assert acts[0] == {"do": "exit", "id": "pq", "at": "two"} and acts[1]["do"] == "move"  # exits as the move starts
    assert not any("stretches" in f for f in static_check(fixed)) and len(notes) == 1
    assert not any("stretches" in f for f in static_check(auto_fix(fixed)[0]))  # idempotent


def test_explain_audit_turns_gaps_into_failures(monkeypatch):
    from engram import video as V

    v = Video.model_validate({"scenes": [{"heading": "Mirror", "beats": [{"narration": "A reflects every point across the line where x two equals negative x one.", "actions": []}]}]})
    seen = {}

    def fake(system, prompt, **kw):
        seen["prompt"] = prompt
        return {"gaps": [{"scene": 1, "beat": 1, "term": "reflection", "problem": "Never says what reflecting a point means.",
                          "fix": "Say a reflection flips each point across the line like a mirror, and show one point jumping across."}]}

    monkeypatch.setattr(V, "_ask_json", fake)
    fails = V.explain_audit(v, "MAS3114 L19")
    assert "beat 1: A reflects every point" in seen["prompt"]  # narration only goes in
    assert fails == ['Scene 1 beat 1: a new student is lost at "reflection": Never says what reflecting a point means. '
                     "Explain it before it's used: Say a reflection flips each point across the line like a mirror, and show one point jumping across."]


def test_storyboard_resumes_from_saved_batches(monkeypatch, tmp_path):
    """A usage limit mid-storyboard: the outline and finished batches are kept, and the resumed
    run asks only for the rest (paying for nothing twice)."""
    import pytest

    from engram import llm
    from engram import video as V
    from engram.schema import Lesson

    plan = [{"heading": f"S{k}", "kind": "hook" if k == 1 else "recap" if k == 6 else "concept"} for k in range(1, 7)]
    asked, limit = [], {"hit": True}

    def fake(system, prompt, model_cls=None, **kw):
        if system is V.OUTLINE_SYSTEM:
            asked.append("outline"); return {"palette": {}, "scenes": plan}
        import re
        a, b = map(int, re.search(r"Write scenes (\d+)-(\d+)", prompt).groups())
        asked.append(f"{a}-{b}")
        if a == 4 and limit["hit"]:
            limit["hit"] = False
            raise llm.LimitError("limit")
        return {"scenes": [{"heading": f"S{k}", "kind": plan[k - 1]["kind"], "beats": [{"narration": f"Scene {k}.", "actions": []}]} for k in range(a, b + 1)]}

    monkeypatch.setattr(V, "_ask_json", fake)
    lesson = Lesson.model_validate({"title": "T", "summary": "s", "guided": [{"title": "g", "setup": "s", "steps": [
        {"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e"}]}],
        "practice": [{"type": "short", "prompt": "p", "answer": "a"}]})
    keep = tmp_path / "storyboard-partial.json"
    with pytest.raises(llm.LimitError):
        V.storyboard("N", "body", lesson, keep=keep)
    assert keep.exists() and asked == ["outline", "1-3", "4-5"]
    v = V.storyboard("N", "body", lesson, keep=keep)
    assert asked == ["outline", "1-3", "4-5", "4-5", "6-6"]  # no second outline, no redo of 1-3
    assert [s.heading for s in v.scenes] == [f"S{k}" for k in range(1, 7)] and not keep.exists()


def test_repair_sends_only_broken_scenes_and_patches_beats(monkeypatch):
    from engram import video as V

    video = Video.model_validate(GOOD)
    fails = [
        "Scene 2 beat 2 (4.0s): n5 \"5\" overlaps the text of n3; move one of them so ~40px separates them.",
        "Scene 1 beat 1: 8 words with nothing new: \"x\". Anchor an action inside that stretch.",  # pacing, not a broken frame
        MINOR + "Scene 3 beat 1: something small.",
    ]
    sent = []

    def ask(system, prompt, **k):
        sent.append(prompt)
        beat = video.scenes[1].beats[1].model_dump()
        beat["actions"] = beat["actions"] + [{"do": "move", "id": "n5", "at": "heap", "x": 1200, "y": 700}]
        return {"beats": [{"scene": 2, "beat": 2, **beat}]}

    monkeypatch.setattr(V, "_ask_json", ask)
    fixed = V.repair(video, fails, broken_only=True)
    assert len(sent) == 1 and "Scene 2:" in sent[0] and "Scene 1:" not in sent[0] and "words with nothing new" not in sent[0]
    assert fixed.scenes[1].beats[1].actions[-1]["do"] == "move"
    assert fixed.scenes[0] == video.scenes[0] and fixed.scenes[2] == video.scenes[2]


def test_repair_drops_a_patch_that_breaks_references(monkeypatch):
    from engram import video as V

    video = Video.model_validate(GOOD)
    beat = video.scenes[1].beats[0].model_dump()
    beat["actions"] = [{"do": "focus", "at": "heap", "ids": ["gone"]}]
    monkeypatch.setattr(V, "_ask_json", lambda *a, **k: {"beats": [{"scene": 2, "beat": 1, **beat}]})
    fails = ["Scene 2 beat 1 (4.0s): n5 \"5\" runs off the frame; keep it inside x 96-1824, y 54-1026 (or move the camera)."]
    assert V.repair(video, fails) == video


def test_keep_better_restores_a_scene_the_repair_made_worse():
    from engram import video as V

    old = Video.model_validate(GOOD)
    new = old.model_copy(deep=True)
    new.scenes[1].heading = "Insert, rewritten"
    beats = [{"scene": 1, "start": 0, "end": 5}]
    was = ["Scene 2 beat 1 (4.0s): a overlaps the text of b; move one."]
    now = was + ["Scene 2 beat 1 (4.0s): c overlaps the text of d; move one."]
    assert V._keep_better((old, was, beats), (new, now, beats)).scenes[1].heading == "Insert"
    assert V._keep_better((old, now, beats), (new, was, beats)).scenes[1].heading == "Insert, rewritten"


def test_scene_of_maps_time_spans_through_the_beats():
    from engram import video as V

    beats = [{"scene": 0, "start": 0, "end": 10}, {"scene": 1, "start": 10, "end": 20}]
    assert V._scene_of("Nothing new happens from 12.0s to 16.0s; add a build step.", beats) == 2
    assert V._scene_of("The hook runs 14s; keep it under 10.", beats) == 1
    assert V._scene_of("On-screen text 'x y z w' repeats the narration.", beats) is None


def test_narration_naming_an_unshown_symbol_fails():
    from engram import video as V

    video = Video.model_validate({"scenes": [{"heading": "h", "kind": "hook", "beats": [
        {"narration": "Take A and the vector p.", "teach": "t", "actions": [
            {"do": "add", "at": "Take A", "obj": {"type": "math", "id": "M", "x": 900, "y": 500, "terms": [{"id": "m", "tex": "\\begin{bmatrix}1&0\\\\0&1\\end{bmatrix}"}]}}]},
        {"narration": "A matrix is a grid. A times p is new.", "teach": "t", "actions": [
            {"do": "math", "at": "A times", "id": "M", "terms": [{"id": "a", "tex": "A"}, {"id": "p", "tex": "\\mathbf p"}]}]},
        {"narration": "Then A moves on, and lambda is two.", "teach": "t", "actions": [
            {"do": "exit", "at": "moves on", "id": "M"},
            {"do": "add", "at": "lambda", "obj": {"type": "text", "id": "l", "x": 900, "y": 500, "text": "λ = 2"}}]},
        {"narration": "Now multiply A by p.", "teach": "t", "actions": [{"do": "focus", "at": "Now", "ids": ["l"]}]},
    ]}]})
    fails = V._unshown(video)
    assert len(fails) == 2
    assert fails[0].startswith("Scene 1 beat 1: the narration names A, p")  # a bare grid isn't "A"
    assert fails[1].startswith("Scene 1 beat 4: the narration names A, p")  # A left the screen in beat 3
    assert V._rank(fails[0]) == 0  # counts as a broken frame, so the guaranteed fix round takes it


def test_quick_check_answers_become_cards_and_a_miss_gets_a_new_question(tmp_path, monkeypatch):
    from datetime import timedelta

    from fastapi.testclient import TestClient

    from engram import server
    from engram import video as V
    from engram.lessons import LessonStore
    from engram.schema import Lesson
    from engram.srs import SRS, now

    srs = SRS(tmp_path / "t.db")
    store = LessonStore(tmp_path / "lessons")
    monkeypatch.setattr(server, "srs", srs)
    monkeypatch.setattr(server, "store", store)
    lesson = store.save(Lesson.model_validate({
        "id": "heap", "title": "Heaps", "summary": "s", "video": GOOD,
        "guided": [{"title": "t", "setup": "s", "steps": [{"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e"}]}],
        "practice": [{"type": "short", "prompt": "p", "answer": "a"}]}))
    deadline = now() + timedelta(days=4)
    srs.add_cards("heap", [c.model_dump() for c in lesson.practice], plan_id="p1", deadline=deadline)
    c = TestClient(server.app)

    assert c.post("/api/lessons/heap/checks", json={"scene": 1, "right": False}).json()["interval_days"] < 0.01  # back in minutes
    import json
    card = json.loads(srs.db.execute("SELECT data FROM cards WHERE id='heap-check-1'").fetchone()["data"])
    assert card["prompt"] == "Where is the minimum?" and card["answer"] == "root"
    assert srs.plan_card_stats("p1")["cards"] == 2  # joined the lesson's plan
    assert c.post("/api/lessons/heap/checks", json={"scene": 0, "right": True}).status_code == 404  # the hook has none
    assert c.post("/api/lessons/heap/checks", json={"scene": 1, "right": True, "variant": True}).status_code == 409

    asked = []
    def ask(system, prompt, **k):
        asked.append(prompt)
        return {"question": "Where is the largest key in a min-heap?", "choices": ["a leaf", "the root"], "answer": "a leaf", "explanation": "e"}
    monkeypatch.setattr(V, "_ask_json", ask)
    got = c.post("/api/lessons/heap/checks/1/variant").json()
    assert got["question"].startswith("Where is the largest") and "Where is the minimum?" in asked[0]
    assert store.get("heap").video.scenes[1].check.variant.answer == "a leaf"  # kept: not written twice
    c.post("/api/lessons/heap/checks/1/variant")
    assert len(asked) == 1
    assert c.post("/api/lessons/heap/checks", json={"scene": 1, "right": True, "variant": True}).json()["interval_days"] >= 0.5
