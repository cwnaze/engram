"""The last read for sense: which lines it's shown, which rewrites it takes, and where it runs."""

import pytest

from engram import clarity, direct, writing
from engram import lessons as L
from engram import video as V
from engram.schema import Exam, Lesson

LINE = "After each guess you hear higher or lower. Sometimes you need seven guesses, and sometimes three always does it."
CLEAR = "After each guess you hear higher or lower. Guess in order and it can take seven, but start in the middle and three is always enough."


def lesson(narration=LINE, actions=None):
    beat = {"narration": narration, "say": "kept", "actions": actions if actions is not None else [
        {"do": "add", "at": "seven", "objs": [{"type": "counter", "id": "n", "x": 960, "y": 220, "to": 7}]},
        {"do": "count", "at": "three", "id": "n", "to": 3}]}
    return Lesson.model_validate({
        "id": "t", "title": "Trees", "summary": "s",
        "video": {"scenes": [{"heading": "h", "beats": [beat, {"narration": "That shape is called a tree.", "say": "as recorded", "actions": []}],
                              "check": {"question": "Which is it?", "choices": ["a", "b"], "answer": "a", "explanation": "Because."}}]},
        "guided": [{"title": "g", "setup": "s", "steps": [{"instruction": "i", "question": "q", "answer_type": "short", "answer": "a", "explanation": "e", "hints": ["h1"]}]}],
        "practice": [{"type": "short", "prompt": "Why?", "answer": "a", "explanation": "Maps to it."}],
    })


@pytest.fixture
def replies(monkeypatch):
    """Answers for the model, in order; returns the prompts it was sent."""
    sent, queue = [], []

    def ask(system, prompt, *a, **k):
        sent.append(prompt)
        return {"edits": queue.pop(0) if queue else []}

    monkeypatch.setattr(L, "_ask_json", ask)
    monkeypatch.setattr(V, "_ask_json", lambda *a, **k: {"say": {}})
    return sent, queue


def test_a_line_that_cancels_itself_out_is_rewritten_with_its_cues(replies):
    sent, queue = replies
    queue.append([{"id": "L1.n1.1", "why": "sometimes and always cancel out", "text": CLEAR}, {"id": "L1.zz", "text": "unknown: ignored"}])
    ls = lesson()
    got = clarity.proofread([ls])
    assert [(e.id, e.new) for e in got] == [("n1.1", CLEAR)]
    first, second = ls.video.scenes[0].beats
    assert first.narration == CLEAR and first.say == ""
    assert second.say == "as recorded"  # only the changed line is recorded again
    assert '"cues": ["seven", "three"]' in sent[0]


@pytest.mark.parametrize("bad, why", [
    ("Start in the middle each time and it goes much faster.", "lost a cue"),
    ("Start in the middle and three is always enough, not seven.", "changed order"),
    ("$7$ or seven, then three.", "LaTeX"),
])
def test_a_rewrite_that_breaks_the_cues_goes_back_once_with_the_reason(replies, bad, why):
    sent, queue = replies
    queue += [[{"id": "L1.n1.1", "text": bad}], [{"id": "L1.n1.1", "text": CLEAR}]]
    ls = lesson()
    assert len(clarity.proofread([ls])) == 1
    assert ls.video.scenes[0].beats[0].narration == CLEAR and why in sent[1]
    queue += [[{"id": "L1.n1.1", "text": bad}], [{"id": "L1.n1.1", "text": bad}]]
    ls = lesson()
    assert clarity.proofread([ls]) == [] and ls.video.scenes[0].beats[0].narration == LINE


@pytest.mark.parametrize("said", ["Scene 1 beat 1: too long", "Beat 1 (the hook) is 11 words; the hook is at most 10."])
def test_a_line_that_outruns_its_picture_goes_back(replies, monkeypatch, said):
    ls = lesson()
    monkeypatch.setattr(V, "static_check", lambda v: [said] if v.scenes[0].beats[0].narration == CLEAR else [])
    replies[1].append([{"id": "L1.n1.1", "text": CLEAR}, {"id": "L1.p1.why", "text": "It reaches the root."}])
    assert [e.id for e in clarity.proofread([ls])] == ["p1.why"]
    assert ls.video.scenes[0].beats[0].narration == LINE and ls.video.scenes[0].beats[0].say == "kept"


def test_it_reads_every_line_a_student_meets_and_only_the_half_asked_for():
    every = clarity._lines(lesson(), True, True)
    assert {"n1.1", "c1", "c1.why", "w1", "w1.1", "w1.1.do", "w1.1.hint1", "p1", "p1.why"} <= set(every)
    assert not [k for k in clarity._lines(lesson(), True, False) if k[0] in "wp"]
    assert not [k for k in clarity._lines(lesson(), False, True) if k[0] in "ncg"]
    exam = Exam.model_validate({"title": "E", "sections": [{"title": "A", "questions": [{"type": "short", "prompt": "Q?", "answer": "a", "explanation": "x"}]}]})
    assert set(clarity._lines(exam, True, True)) == {"t1.1", "t1.1.why"}


def test_long_lessons_are_read_in_separate_calls(replies):
    clarity.proofread([lesson(), lesson(), lesson()], size=10)
    assert len(replies[0]) == 3


def test_the_rule_is_in_everything_that_writes():
    for prompt in (writing.WRITING, direct.WRITER, direct.FIXER, clarity.SYSTEM, L.SYSTEM):
        assert writing.SENSE in prompt
    assert '"senseless"' in direct.STUDENT


def test_a_senseless_line_is_a_failure_the_repair_must_clear(monkeypatch):
    monkeypatch.setattr(V, "_ask_json", lambda *a, **k: {"gaps": [{"scene": 1, "beat": 1, "kind": "senseless", "problem": "sometimes and always cancel out"}]})
    assert "doesn't make sense: sometimes and always" in V.explain_audit(lesson().video)[0]


def test_a_sweep_saves_as_it_goes_and_a_limit_costs_only_whats_left(monkeypatch, tmp_path):
    monkeypatch.setattr(clarity, "settings", type("S", (), {"data": tmp_path}))
    a, b = lesson(), lesson("That shape is a tree.", [])
    a.id, b.id = "a", "b"
    b.title = "Limited"
    limited, asked, saved = [True], [], []

    def ask(system, prompt, *args, **k):
        asked.append(prompt.split("\n")[0])
        if "Limited" in prompt and limited[0]:
            raise clarity_llm.LimitError("limit", None)
        return {"edits": [{"id": "L1.n1.1", "text": CLEAR}] if LINE in prompt else []}

    from engram import llm as clarity_llm

    monkeypatch.setattr(L, "_ask_json", ask)
    monkeypatch.setattr(V, "_ask_json", lambda *a, **k: {"say": {}})
    got = clarity.sweep([a, b], lambda s: saved.append(s.id), size=10)
    assert [(s.id, e.id) for s, e in got] == [("a", "n1.1")] and saved == ["a"]
    limited[0] = False
    asked.clear()
    assert clarity.sweep([a, b], lambda s: saved.append(s.id), size=10) == []
    assert asked == ["Limited"] and saved == ["a"]
    asked.clear()
    clarity.sweep([a, b], saved.append, size=10)
    assert asked == []  # nothing new to read
