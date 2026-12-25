import pytest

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
    for expect in ["'teach' is empty", "isn't in the narration", "is a sentence", "'ghost'", "0 payoffs"]:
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


def test_a_typed_answer_is_short_and_plain():
    def fails(answer):
        v = Video.model_validate(GOOD)
        v.scenes[1].beats[0].predict = type(v.scenes[1].beats[0].predict)(prompt="How many?", answer=answer)
        return static_check(v)
    for ok in ("4", "1 1/2", "every block after"):
        assert fails(ok) == [], ok
    for bad in ("", "it moves every block after it", "$x^2$"):
        assert len(fails(bad)) == 1 and "Scene 2 beat 1" in fails(bad)[0], bad


def test_verify_finds_dead_air_and_static_frames():
    video = Video.model_validate(GOOD)
    def fails(quiet):
        beats = [{"n": 0, "scene": 1, "beat": 0, "start": 0, "speech_end": quiet + 1, "end": quiet + 1, "payoff": False, "teach": "x",
                  "narration": "long", "moves": [{"do": "add", "at": "a", "t": 0}]}]
        events = [{"at": 0.0, "do": "add"}, {"at": quiet, "do": "focus"}]
        frames = [{"t": 0.5, "diff": 5.0}, {"t": quiet / 2, "diff": 0.0}, {"t": quiet, "diff": 0.0}]
        got, table = verify(video, {"beats": beats, "events": events, "frames": frames, "texts": []})
        assert table.startswith("| Time | What is being taught | What moves | Synced word |")
        return got
    long = fails(15.0)
    assert any(f.startswith("Nothing new happens from 0.0s to 15.0s") for f in long)
    assert any(f.startswith("The picture doesn't change") for f in long)
    assert all(f.startswith(MINOR) for f in fails(11.0) if "Nothing new" in f or "doesn't change" in f)  # a little long is polish
    assert not any("Nothing new" in f for f in fails(8.0))  # a held picture is part of explaining


def test_static_check_places_objects_on_axes_from_the_same_add():
    sb = Video.model_validate(GOOD).model_dump()
    beat = sb["scenes"][1]["beats"][0]
    beat["actions"].append({"do": "add", "at": "Here is", "objs": [
        {"type": "axes", "id": "ax", "x": 960, "y": 540, "unit": 90},
        {"type": "node", "id": "p", "on": "ax", "x": -3, "y": -2, "label": "P"},  # plane coords: pixel (690, 720)
        {"type": "node", "id": "far", "on": "ax", "x": 12, "y": 0, "label": "F"},  # pixel 2040: past a short's frame
        {"type": "node", "id": "early", "on": "ax2", "x": 0, "y": 0, "label": "E"},  # ax2 comes after it
        {"type": "axes", "id": "ax2", "x": 960, "y": 540},
    ]})
    fails = "\n".join(static_check(Video.model_validate(sb)))
    assert "'p' is placed on" not in fails and "p x=-3" not in fails and "p y=-2" not in fails
    assert "outside the safe area" not in fails  # a wide video's camera frames whatever is there
    tall = "\n".join(static_check(Video.model_validate({**sb, "format": "vertical"})))
    assert "far x=12 (pixel 2040) is outside the safe area" in tall  # a short's frame is fixed
    assert "'early' is placed on 'ax2', which isn't an axes or space added before it" in fails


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


SCRIPT = """
palette: c1=the new key
part: Heaps | "Why is the smallest on top?" | Every parent is smaller than its children.

== hook | set=stage | The smallest first
(hook) You need the [1]smallest number, right now.
1 add prop pile 960 540 model=crate size=300 color=c1 label=numbers
== concept | set=table | part=1 | A pile with a rule
wrong: The newest number sits on top.
(calm) Here's a [1]row of three.
1 add array row 960 540 values=[3,5,8]
(curious) Which one do you [1]take?
1 focus row[0]
ask: Which comes out? / *3 / 8
(reveal) The [1]three, every time.
1 payoff row[0]
check: Which is smallest? / *3 / 5 / why: It's three.
again: Which is largest? / 3 / *8 / why: It's eight.
== recap | set=table | Back to the pile
(warm) So take the [1]top one.
1 add array row 960 540 values=[3,5,8]
"""


def _lesson():
    from engram.schema import Lesson

    return Lesson(title="T", summary="s", youtube=True)


def test_a_whole_video_is_one_reply(monkeypatch):
    from engram import video as V

    sent = []
    monkeypatch.setattr(V.llm, "complete", lambda system, prompt, **kw: sent.append((system, prompt, kw)) or SCRIPT)
    stages = []
    v = V.storyboard("Secret Course 101", "body text", _lesson(), log=stages.append)
    assert len(sent) == 1 and sent[0][2]["effort"] == "low"
    assert "body text" in sent[0][1] and "Secret Course" not in sent[0][1]  # the note's name never reaches the writer
    assert [s.kind for s in v.scenes] == ["hook", "concept", "recap"] and v.scenes[0].set == "stage"
    assert v.scenes[1].check.variant.answer == "8" and v.scenes[1].beats[1].predict.answer == "3"
    assert [b.delivery for b in v.scenes[1].beats] == ["calm", "curious", "reveal"]
    # both scenes call their row "row": on the one canvas the second gets its own name
    assert v.scenes[2].beats[0].actions[0]["objs"][0]["id"] == "row_3"
    assert static_check(v) == []


def test_an_unreadable_reply_is_asked_for_once_more(monkeypatch):
    from engram import llm
    from engram import video as V

    replies, sent = ["Sorry, I can't.", SCRIPT], []
    monkeypatch.setattr(V, "_keep_bad_reply", lambda *a: None)
    monkeypatch.setattr(V.llm, "complete", lambda system, prompt, **kw: sent.append(prompt) or replies.pop(0))
    assert len(V.storyboard("N", "b", _lesson()).scenes) == 3
    assert "no scenes" in sent[1]
    monkeypatch.setattr(V.llm, "complete", lambda *a, **k: "nope")
    import pytest
    with pytest.raises(llm.LLMError):
        V.storyboard("N", "b", _lesson())


def test_one_bad_action_doesnt_cost_the_script(monkeypatch):
    from engram import video as V

    calls, said = [], []
    broken = SCRIPT.replace("1 payoff row[0]", "1 payoff row[0]\n1 wobble row[0] [oops")
    monkeypatch.setattr(V.llm, "complete", lambda *a, **k: calls.append(1) or broken.replace("[oops", "values=[1,2"))
    broken = broken.replace("wobble", "focus")
    V.storyboard("N", "b", _lesson(), log=said.append)
    assert len(calls) == 1 and any("left out an action" in m for m in said)


def test_the_answer_lands_once_and_after_the_question():
    from engram import script
    from engram import video as V

    early = SCRIPT.replace("1 add array row 960 540 values=[3,5,8]\n(curious)", "1 add array row 960 540 values=[3,5,8]\n1 payoff row\n(curious)")
    v = V.one_payoff(V.scope_ids(script.parse(early)))
    dos = [[a["do"] for a in b.actions] for b in v.scenes[1].beats]
    assert dos == [["add", "focus"], ["focus"], ["payoff"]]
    only_early = early.replace("(reveal) The [1]three, every time.\n1 payoff row[0]", "(reveal) The [1]three, every time.\n1 focus row[0]")
    v = V.one_payoff(V.scope_ids(script.parse(only_early)))
    assert v.scenes[1].beats[2].actions[-1] == {"do": "payoff", "id": "row[0]", "at": "three,"}


def test_a_number_on_top_of_a_graph_goes_beside_it():
    from engram import script
    from engram import video as V

    v = script.parse("""== concept | set=table | G
See the [1]graph and the [2]number.
1 add axes ax 960 540 x_range=[0,4] y_range=[0,3]
2 add counter n 1100 500 to=40 label=cm
2 add text far 200 200 text=aside size=M""")
    V.clear_diagrams(v)
    ax, (n, far) = v.scenes[0].beats[0].actions[0]["objs"][0], v.scenes[0].beats[0].actions[1]["objs"]
    assert n["x"] - 100 > ax["x"] + 4 * ax["unit"] and far["x"] == 200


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

    v = Video.model_validate({"scenes": [{"heading": "Mirror", "beats": [{"narration": "A reflects every point across the line.", "actions": []}]}]})
    seen = {}

    def fake(system, prompt, **kw):
        seen.update(kw, prompt=prompt)
        return {"gaps": [{"scene": 1, "beat": 1, "kind": "lost", "problem": "Never says what reflecting means.", "fix": "Say it flips like a mirror."},
                         {"scene": 1, "beat": 1, "kind": "stiff", "problem": "Nobody talks like this.", "fix": "Shorten it."}]}

    monkeypatch.setattr(V, "_ask_json", fake)
    fails = V.explain_audit(v, "MAS3114 L19")
    assert "1: A reflects every point" in seen["prompt"] and "MAS3114" not in seen["prompt"]  # narration only goes in
    assert seen["tier"] == "bulk"
    assert fails == ["Scene 1 beat 1: this line loses a new student: Never says what reflecting means. Say it flips like a mirror.",
                     "Scene 1 beat 1: this line sounds wrong out loud: Nobody talks like this. Shorten it."]


def test_the_new_student_tries_the_questions_too(monkeypatch):
    from engram import video as V

    seen = {}
    gaps = [{"scene": 1, "beat": 1, "kind": "lost", "problem": f"p{i}"} for i in range(9)] + [
        {"scene": 2, "beat": 1, "kind": "told", "problem": "Line 1 says it.", "fix": "Cut that."},
        {"scene": 2, "beat": 1, "kind": "unworkable", "problem": "No heap is drawn yet."}]
    monkeypatch.setattr(V, "_ask_json", lambda system, prompt, **k: seen.update(system=system, prompt=prompt) or {"gaps": gaps})
    fails = V.explain_audit(Video.model_validate(GOOD))
    # it reads the question where it's asked, with its answer and what has been drawn by then, and no later
    said = seen["prompt"].split("ask: Where does the smallest key sit? / *at the root / at a leaf")[0]
    assert "on screen: add caption cap" in said and "tree" not in seen["prompt"]
    assert "told" in seen["system"] and "unworkable" in seen["system"]
    assert len(fails) == 10  # its limit on lines doesn't drop a question
    assert fails[8] == "Scene 2 beat 1: its question (ask:) was already answered before it's asked: Line 1 says it. Cut that."
    assert fails[9].startswith("Scene 2 beat 1: its question (ask:) can't be worked out")


def test_the_first_draft_is_read_by_a_new_student(monkeypatch, tmp_path):
    from engram import video as V

    read, sent = [], []
    video = Video.model_validate(GOOD)
    film = {"duration": 60.0, "frames": [], "sheets": [], "beats": [], "events": [], "layout": [], "texts": []}
    monkeypatch.setattr(V, "FILM", tmp_path)
    drawn = []
    monkeypatch.setattr(V, "render", lambda v, title, out, only=None: drawn.append(only) or film)
    monkeypatch.setattr(V, "explain_audit", lambda v, note="": read.append(1) or ["Scene 2 beat 1: this line loses a new student: what's a heap?"])

    def fix(v, fails, *a, **k):
        sent.append(fails)
        v = v.model_copy(deep=True); v.scenes[1].beats[0].narration = "Which number sits at the very top?"
        return v
    monkeypatch.setattr(V, "repair", fix)
    out, report = V.make_video(_lesson(), "N", "b", board=lambda: video)
    assert read == [1] and "what's a heap?" in sent[0][0]
    assert drawn == [None, {1}]  # after the fix only the scene that changed is drawn again
    assert out.scenes[1].beats[0].narration.endswith("very top?") and report["attempt"] == 2


ASKED = "@ 2.1\nWhich number sits at the [1]top?\n1 add caption cap 960 900 text=\"where is the smallest?\"\nask: Where does the smallest key sit? / *at the root / at a leaf"


@pytest.fixture
def silent(monkeypatch, tmp_path):
    """make_video on a lesson whose scene never asks before its answer: `run(replies)` answers each repair in
    turn ("" leaves the scene as it is) and returns (video or error, prompts sent, scenes drawn, storyboards)."""
    from engram import video as V

    film = {"duration": 60.0, "frames": [], "sheets": [], "beats": [], "events": [], "layout": [], "texts": []}
    monkeypatch.setattr(V, "FILM", tmp_path)
    monkeypatch.setattr(V, "explain_audit", lambda v, note="": [])
    monkeypatch.setattr(V.clarity, "proofread", lambda *a, **k: [])
    mute = Video.model_validate(GOOD)
    mute.scenes[1].beats[0].predict = None

    def run(replies, video=mute, **lesson):
        sent, drawn, replies = [], [], list(replies)
        monkeypatch.setattr(V, "render", lambda v, title, out, only=None: drawn.append(only) or film)

        def complete(system, prompt, **k):
            sent.append(prompt)
            return replies.pop(0) or "@ 2.2\nHere is a [1]heap with three at the [2]top.\n1 focus cap\n2 payoff cap"
        monkeypatch.setattr(V.llm, "complete", complete)
        work = _lesson().model_copy(update={"id": "l", "youtube": False, **lesson})
        try:
            out = V.make_video(work, "N", "b", board=lambda: video.model_copy(deep=True), resume=(tmp_path / "l").exists())[0]
        except V.llm.LLMError as e:
            out = e
        return out, sent, drawn, sorted((tmp_path / "l").glob("storyboard-*.json"))
    return run


def test_a_scene_that_still_doesnt_ask_goes_back_on_its_own(silent):
    video, sent, drawn, _ = silent(["", ASKED])
    assert video.scenes[1].beats[0].predict.answer == "at the root"
    assert len(sent) == 2 and "@ 2.1" in sent[1] and "@ 1.1" not in sent[1]
    assert sent[1].count("\n- ") == 1 and "has no predict prompt" in sent[1] and "ask: the question" in sent[1]  # nothing else to fix
    assert drawn[-1] == {1}  # the scene with its new question is drawn before it ships


def test_a_lesson_that_never_asks_isnt_released_and_a_retry_goes_on_from_its_script(silent):
    err, sent, _, saved = silent(["", ""])
    assert isinstance(err, Exception) and "scene 2 (Insert)" in str(err) and "try again" in str(err)
    kept = Video.model_validate_json(saved[-1].read_text())
    assert kept.scenes[1].heading == "Insert" and kept.scenes[1].beats[0].predict is None
    video, sent, _, _ = silent([ASKED], video=None)  # the retry reads the saved script, and only asks for the question
    assert video.scenes[1].beats[0].predict and "has no predict prompt" in sent[0]


def test_a_question_that_wont_draw_doesnt_ship(silent, monkeypatch):
    from engram import video as V

    real = V._make_ask
    def then_break(*a, **k):
        def broken(*x, **y):
            raise RuntimeError("bad action")
        got = real(*a, **k)
        monkeypatch.setattr(V, "render", broken)
        return got
    monkeypatch.setattr(V, "_make_ask", then_break)
    err, _, _, saved = silent(["", ASKED])
    assert isinstance(err, Exception) and Video.model_validate_json(saved[-1].read_text()).scenes[1].beats[0].predict is None


def test_a_youtube_video_ships_without_asking(silent):
    video, sent, _, _ = silent([""], youtube=True)
    assert video.scenes[1].beats[0].predict is None and len(sent) == 1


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
        return "@ 2.2\nHere is a [1]heap with three at the [2]top.\n1 add tree h 960 500 w=700 h=300 root={id:n3,label:\"3\",children:[{id:n5,label:\"5\"}]}\n2 payoff n3"

    monkeypatch.setattr(V.llm, "complete", ask)
    fixed = V.repair(video, fails, broken_only=True)
    assert len(sent) == 1 and "@ 2.2" in sent[0] and "@ 1.1" not in sent[0] and "words with nothing new" not in sent[0]
    assert [a["do"] for a in fixed.scenes[1].beats[1].actions] == ["add", "payoff"]
    assert fixed.scenes[0] == video.scenes[0] and fixed.scenes[2] == video.scenes[2]
    assert fixed.scenes[1].beats[0].predict == video.scenes[1].beats[0].predict


def test_repair_drops_a_patch_that_breaks_references(monkeypatch):
    from engram import video as V

    video = Video.model_validate(GOOD)
    monkeypatch.setattr(V.llm, "complete", lambda *a, **k: "@ 2.1\nWhich number sits at the [1]top?\n1 focus gone")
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


def test_a_trees_nodes_go_by_their_own_names():
    from engram.video import static_check

    tree = {"type": "tree", "id": "t", "x": 480, "y": 560, "root": {"id": "a", "label": "8", "children": [None, {"id": "b_3", "label": "9"}]}}
    math = {"type": "math", "id": "m", "x": 960, "y": 900, "terms": [{"id": "a", "tex": "x"}]}
    v = Video.model_validate({"scenes": [{"heading": "a", "kind": "hook", "beats": [{"narration": "one two three.", "actions": [
        {"do": "add", "at": "one", "objs": [tree, math, {"type": "pointer", "id": "p", "target": "t.a"}]},
        {"do": "pointer", "at": "two", "id": "p", "target": "t.b"},
        {"do": "focus", "at": "three.", "ids": ["t.a", "t.a-b", "m.a", "t.zz", "t"]}]}]}]})
    acts = v.scenes[0].beats[0].actions
    assert acts[0]["objs"][2]["target"] == "a" and acts[1]["target"] == "b_3"  # renamed for its scene
    assert acts[2]["ids"] == ["a", "a-b_3", "m.a", "t.zz", "t"]  # an equation's part keeps its name
    assert [f for f in static_check(v) if "hasn't been added" in f] == ["Scene 1 beat 1: focus refers to 't.zz', which hasn't been added yet."]
    assert Video.model_validate_json(v.model_dump_json()) == v


def test_a_pointer_can_start_by_pointing():
    from engram.video import static_check

    v = Video.model_validate({"scenes": [{"heading": "a", "kind": "hook", "beats": [{"narration": "one two three.", "actions": [
        {"do": "add", "at": "one", "obj": {"type": "array", "id": "r", "x": 960, "y": 540, "values": [1, 2]}},
        {"do": "pointer", "at": "two", "id": "p", "target": "r[1]", "label": "here"}, {"do": "exit", "at": "three.", "id": "p"}]}]}]})
    assert not any("hasn't been added" in f for f in static_check(v))


def test_what_a_scene_goes_on_with_comes_along():
    from engram.video import auto_fix, static_check

    v = Video.model_validate({"scenes": [
        {"heading": "a", "kind": "hook", "beats": [{"narration": "one two.", "actions": [
            {"do": "add", "at": "one", "obj": {"type": "blocks", "id": "row", "x": 960, "y": 540, "values": [7, 4]}},
            {"do": "add", "at": "one", "obj": {"type": "text", "id": "gone", "x": 300, "y": 300, "text": "x"}},
            {"do": "move", "at": "two.", "id": "row", "x": 900, "y": 500}, {"do": "exit", "at": "two.", "id": "gone"}]}]},
        {"heading": "b", "kind": "recap", "beats": [{"narration": "first the row.", "actions": [{"do": "focus", "at": "row.", "ids": ["row[1]"]}]},
                                                    {"narration": "then flat.", "actions": [{"do": "become", "at": "flat.", "id": "row", "obj": {"type": "array", "id": "arr"}}, {"do": "focus", "at": "flat.", "ids": ["gone"]}]}]}]})
    assert sum("not on screen" in f for f in static_check(v)) == 3
    fixed, notes = auto_fix(v)
    assert fixed.scenes[1].beats[0].actions[0] == {"do": "move", "at": "first", "id": "row", "x": 900, "y": 500}  # where it stood
    assert len(notes) == 1 and [f for f in static_check(fixed) if "not on screen" in f][0].startswith("Scene 2 beat 2: focus uses 'gone'")  # what left stays gone
    assert auto_fix(fixed)[1] == []


def test_a_count_stands_clear_of_the_marker_under_it():
    from engram import video as V

    v = Video.model_validate({"scenes": [{"heading": "a", "kind": "hook", "beats": [{"narration": "one two three.", "actions": [
        {"do": "add", "at": "one", "objs": [{"type": "node", "id": "a", "x": 660, "y": 540}, {"type": "node", "id": "b", "x": 960, "y": 540},
                                            {"type": "pointer", "id": "f", "target": "a", "side": "top"}]},
        {"do": "pointer", "at": "two", "id": "f", "target": "b"},
        {"do": "add", "at": "three.", "objs": [{"type": "counter", "id": "n", "x": 960, "y": 260, "to": 2, "label": "size"},
                                               {"type": "counter", "id": "far", "x": 1500, "y": 260, "to": 2, "label": "size"}]}]}]}]})
    n, far = V.clear_diagrams(v).scenes[0].beats[0].actions[2]["objs"]
    assert n["y"] < 220 and far["y"] == 260
    was = n["y"]
    assert V.clear_diagrams(v).scenes[0].beats[0].actions[2]["objs"][0]["y"] == was  # done once


def test_a_label_shows_the_symbol_not_how_it_is_said():
    v = Video.model_validate({"scenes": [{"heading": "h", "beats": [{"narration": "Write that O(n), for even ones.", "actions": [
        {"do": "add", "at": "O(n),", "objs": [{"type": "text", "id": "bad", "x": 1, "y": 1, "text": "{O(n)|O-of-n}"},
                                              {"type": "text", "id": "set", "x": 1, "y": 9, "text": "{x|x is even}"}]}]}]}]})
    assert [o["text"] for o in v.scenes[0].beats[0].actions[0]["objs"]] == ["O(n)", "{x|x is even}"]


def test_a_quote_written_as_a_list_loses_its_brackets():
    from engram.schema import MotionBeat, MotionScene, Video
    v = Video(scenes=[MotionScene(heading="h", beats=[
        MotionBeat(narration='Find Aman inside ["has a man."]'), MotionBeat(narration='Read a["key"] twice.')])])
    assert [b.narration for b in v.scenes[0].beats] == ['Find Aman inside "has a man."', 'Read a["key"] twice.']


def test_a_reply_with_misplaced_brackets_is_repaired():
    """The real failure: an action closed with } before its "at", then a stray ], many times over."""
    from engram.llm import extract_json

    bad = ('{"heading": "A", "beats": [{"narration": "n", "actions": [{"do": "focus", "ids": ["kt"]},"at": "A times"]}, '
           '{"narration": "m", "actions": [{"do": "unfocus"},"at": "next"]}]}')
    good = '{"heading": "B", "beats": [{"actions": [{"do": "add", "obj": {"type": "node", "id": "n"}, "at": "x"}]}]}'
    got = extract_json('{"scenes": [' + bad + ", " + good + "]}")["scenes"]
    assert [s["heading"] for s in got] == ["A", "B"]
    assert got[0]["beats"][0]["actions"] == [{"do": "focus", "ids": ["kt"], "at": "A times"}]
    assert got[1]["beats"][0]["actions"][0]["obj"] == {"type": "node", "id": "n"}  # a legit },"at" is left alone


@pytest.mark.parametrize("cut", ['{"practice": [{"q": "a", "a": "1"}, {"q": "b"', '{"practice": [{"q": "a", "a": "1"}, {"q": "b", "a": "2"}'])
def test_a_reply_that_was_cut_off_is_not_passed_off_as_whole(cut):
    from engram.llm import extract_json

    with pytest.raises(ValueError):
        extract_json(cut)
