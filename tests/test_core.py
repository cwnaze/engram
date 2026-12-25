import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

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
    (tmp_path / "COP3530.md").write_text("---\ntype: hub\ncourse: cop3530\n---\n# Hub\n", encoding="utf-8")
    (tmp_path / "COP3530 M5 — Heaps.md").write_text(NOTE, encoding="utf-8")
    (tmp_path / "COP3530 M10 — Graphs.md").write_text(NOTE.replace("M5", "M10"), encoding="utf-8")
    (tmp_path / "Daily").mkdir()
    (tmp_path / "Daily" / "2026-11-18.md").write_text("---\ntype: daily\n---\n", encoding="utf-8")
    tree = Vault(tmp_path).tree()
    assert len(tree) == 1 and tree[0]["hub"] == "COP3530"
    assert tree[0]["title"] == "Hub"  # the course's full name, from its own heading
    assert [n["name"] for n in tree[0]["notes"]] == ["COP3530 M5 — Heaps", "COP3530 M10 — Graphs"]
    note = Vault(tmp_path).read("COP3530 M5 — Heaps")
    assert note["links"] == ["COP3530"]



def test_hidden_groups_leave_the_tree_but_setup_still_sees_them(tmp_path):
    from engram.analyze import preview
    from engram.profile import Profile

    (tmp_path / "COP3530.md").write_text("---\ntype: hub\ncourse: cop3530\n---\n# Hub\n", encoding="utf-8")
    (tmp_path / "Recipes.md").write_text("---\ncourse: recipes\n---\n# Pie\n", encoding="utf-8")
    p = Profile(vault=str(tmp_path), hidden_groups=["recipes"])
    assert [g["key"] for g in Vault(profile=p).tree()] == ["cop3530"]
    pv = preview(p)
    assert pv["groups"] == 1 and {g["key"]: g["hidden"] for g in pv["list"]} == {"cop3530": False, "recipes": True}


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


@pytest.fixture
def deck(tmp_path, monkeypatch):
    """One new card, on a clock the test moves."""
    from engram import srs as S

    at = [datetime(2026, 12, 1, 9, tzinfo=timezone.utc)]
    monkeypatch.setattr(S, "now", lambda: at[0])
    db = SRS(tmp_path / "t.db")
    db.add_cards("l1", [{"id": "c1", "type": "numeric", "prompt": "?", "answer": "1"}])

    def answer(grade, **later):
        at[0] += timedelta(**later)
        db.review("c1", grade)
        r = db.db.execute("SELECT * FROM cards WHERE id='c1'").fetchone()
        return round(r["interval"], 3), datetime.fromisoformat(r["due"]) - at[0], r["reps"]
    answer.db, answer.now = db, lambda: at[0]
    return answer


def test_practicing_again_before_its_due_doesnt_push_a_card_away(deck):
    assert deck("good") == (1, timedelta(days=1), 1)
    for n, grade in enumerate(("good", "easy", "hard"), 1):  # again, seconds later: same date, same gap
        assert deck(grade, seconds=1) == (1, timedelta(days=1, seconds=-n), 1)
    assert deck("good", days=1) == (3, timedelta(days=3), 2)  # on its day it counts
    r = deck.db.review("c1", "easy")
    assert r["interval_days"] == 3  # and the learner is told when it's really back


def test_every_miss_counts_and_so_does_the_first_right_answer_after_one(deck):
    deck("good"); deck("good", days=1)
    soon = timedelta(minutes=10)
    assert deck("again", seconds=1)[1:] == (soon, 0) and deck("again", seconds=1)[1:] == (soon, 0)
    assert deck.db.db.execute("SELECT lapses FROM cards").fetchone()[0] == 2
    assert deck("good", seconds=30) == (1, timedelta(days=1), 1)  # before the 10 minutes are up
    assert deck("good", seconds=30) == (1, timedelta(days=1, seconds=-30), 1)
    assert deck.db.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 6


def test_a_card_answered_early_still_comes_back_before_the_exam(deck):
    for later in (0, 1, 3, 8):
        gap = deck("good", days=later)[0]
    assert gap > 18
    exam = deck.now() + timedelta(days=6)
    deck.db.attach_plan("l1", "p", None, exam)  # it joins an exam sooner than its date
    assert deck("good", seconds=1)[0] == pytest.approx(3, abs=0.01) and datetime.fromisoformat(deck.db.review("c1", "good")["due"]) < exam


def test_extract_json():
    assert extract_json('Here you go:\n```json\n{"a": {"b": 1}}\n```') == {"a": {"b": 1}}


def test_example_lessons_validate():
    for path in (ROOT / "examples").glob("*.json"):
        Lesson.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_cue_validation():
    from engram.lessons import _valid_cue
    narration = "Four's parent is eight, at index two."
    assert _valid_cue({"at": "four's parent is eight", "ref": "heap"}, narration, {"heap"})
    assert not _valid_cue({"at": "parent is nine", "ref": "heap"}, narration, {"heap"})  # not said
    assert not _valid_cue({"at": "index two", "ref": "arr"}, narration, {"heap"})  # not on stage


def test_demo_has_checks_and_cues():
    lesson = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    assert all(sc.check and sc.check.answer in sc.check.choices for sc in lesson.visualize)
    assert sum(len(b.cues) for sc in lesson.visualize for b in sc.beats) > 10


def test_storyboard_rules():
    from engram.lessons import storyboard_problems
    lesson = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    assert storyboard_problems(lesson) == []  # the demo is one sentence per beat, and nothing sits still
    lesson.visualize[0].beats.append(lesson.visualize[0].beats[0].model_copy(update={
        "narration": "First sentence here. Second sentence here.", "visual": None, "cues": []}))
    probs = storyboard_problems(lesson)
    assert len(probs) == 2 and "split" in probs[0] and "still" in probs[1]


def test_limit_reset_parsing():
    from datetime import datetime

    from engram.llm import LIMIT, limit_reset

    now = datetime(2026, 11, 24, 17, 30).astimezone()
    assert limit_reset("You've hit your session limit · resets 6pm (America/New_York)", now).hour == 18
    assert limit_reset("5-hour limit reached ∙ resets 3:30pm", now).day == 25  # already past today
    assert (limit_reset("Weekly limit reached · resets Nov 27, 9am", now).day, limit_reset("resets Nov 27, 9am", now).hour) == (27, 9)
    assert limit_reset("limit reached", now) is None
    assert LIMIT.search("Claude AI usage limit reached|1795564800") and not LIMIT.search("the speed limit is 55")


def test_generate_waits_out_the_limit_and_resumes(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from engram import lessons, llm

    monkeypatch.setattr(lessons, "DRAFTS", tmp_path)
    monkeypatch.setattr(lessons, "wait_until", lambda when: None)
    calls, logs = [], []

    def fake(vault, note, section, focus, context, log, draft, video=True, teaches=()):
        calls.append(draft)
        if len(calls) == 1:
            draft.write_text("{}", encoding="utf-8")  # the practice half got saved before the limit hit
            log("Fixing the video (round 1)")
            raise llm.LimitError("limit", datetime.now().astimezone() + timedelta(hours=1))
        assert draft.exists()  # resumed from the same draft
        return "lesson"

    monkeypatch.setattr(lessons, "_generate", fake)
    assert lessons.generate(None, "N", log=logs.append) == "lesson"
    assert calls[0] == calls[1] and not calls[0].exists()  # draft cleaned up at the end
    assert "paused for the usage limit, resumes" in logs[1] and logs[1].startswith("Fixing the video (round 1)")
    assert lessons.stage_progress(logs[1]) == lessons.stage_progress("Fixing the video (round 1)")


def test_wait_until_follows_the_wall_clock(monkeypatch):
    """A nap that overshoots (the Mac slept) ends the wait as soon as the clock is past the time."""
    from datetime import datetime, timedelta

    from engram import lessons

    target = datetime.now().astimezone() + timedelta(hours=2)
    naps = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return target + timedelta(minutes=5) if naps else target - timedelta(hours=2)

    monkeypatch.setattr(lessons, "datetime", Clock)
    monkeypatch.setattr(lessons.time, "sleep", naps.append)
    lessons.wait_until(target)
    assert naps == [5.0]  # one short nap (short, so a Stop lands soon), then the clock (lid opened 2h later) says it's time


def test_group_key_unwraps_wikilinks():
    from engram.vault import _key
    assert _key("[[MAC2313 — Calculus III]]") == _key("MAC2313 — Calculus III") == "mac2313-—-calculus-iii"
    assert _key("[[Course Hub|alias]]") == "course-hub"
    assert _key(["[[A B]]", "C"]) == "a-b"


def test_kokoro_spelling_of_letter_a():
    """espeak reads "Ay" as "eye"; Kokoro gets "Eigh" (said "ay"), one word for one word."""
    from engram.tts import speakable

    line = "So Ay ex equals lambda, ay is Ay's scalar. Say Ay-transpose; Maybe Away."
    out = speakable(line, "kokoro")
    assert out == "So Eigh ex equals lambda, eigh is Eigh's scalar. Say Eigh-transpose; Maybe Away."
    assert len(out.split()) == len(line.split())
    assert speakable(line, "say") == line


def test_math_speech_js():
    """web/speech.js turns written math into words for the voice (runs its node test)."""
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("node isn't installed")
    root = Path(__file__).resolve().parent.parent
    r = subprocess.run(["node", str(root / "tests/speech.test.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or r.stdout


def test_latexify_keeps_answers_on_their_choices(monkeypatch):
    from engram import lessons
    from engram.schema import Lesson

    lesson = Lesson.model_validate({
        "title": "T", "summary": "s",
        "guided": [{"title": "g", "setup": "Let A = [[1, 2], [3, 4]].", "steps": [
            {"instruction": "i", "question": "Which is A^T?", "answer_type": "mcq",
             "choices": ["[[1, 3], [2, 4]]", "[[4, 3], [2, 1]]"], "answer": "[[1, 3], [2, 4]]", "explanation": "e"}]}],
        "practice": [{"type": "numeric", "prompt": "det A = ?", "answer": "-2"}],
    })
    monkeypatch.setattr(lessons, "_ask_json", lambda *a, **k: {"edits": {
        "g1.setup": r"Let $A = \begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}$.",
        "g1.1.question": r"Which is $A^T$?",
        "g1.1.choices": [r"$\begin{bmatrix} 1 & 3 \\ 2 & 4 \end{bmatrix}$", r"$\begin{bmatrix} 4 & 3 \\ 2 & 1 \end{bmatrix}$"],
        "p1.prompt": r"$\det A = $ ? and $broken",  # unpaired $: refused
    }})
    plan = lessons.latexify(lesson)
    assert "p1.prompt" not in plan["edits"]
    assert lessons.apply_latex(plan, rejected={"g1.1.question"}) == 2
    step = lesson.guided[0].steps[0]
    assert step.answer == step.choices[0] == r"$\begin{bmatrix} 1 & 3 \\ 2 & 4 \end{bmatrix}$"  # followed its choice
    assert step.question == "Which is A^T?"  # rejected (KaTeX couldn't render): kept as it was
    assert lesson.practice[0].answer == "-2"  # numeric answers never change


def test_kokoro_says_verbs_as_verbs():
    """espeak reads "live" as in alive and "use"/"project" as nouns; verbs are respelled for Kokoro only."""
    from engram.tts import speakable

    cases = {
        "So the eigenvectors live on just two lines.": "So the eigenvectors liv on just two lines.",
        "Where do these vectors live?": "Where do these vectors liv?",
        "A live demo follows.": "A live demo follows.",
        "Project y onto u, then use the formula.": "Pruh-ject y onto u, then yooz the formula.",
        "Use it; the use of it is clear.": "Yooz it; the use of it is clear.",
        "Separate the terms in a separate case.": "Sepper-ate the terms in a separate case.",
        "Get as close to b as you can, then close the gap.": "Get as close to b as you can, then cloze the gap.",
        "The project is done.": "The project is done.",
        "This field lives on the whole plane.": "This field livs on the whole plane.",
        "It changed their lives.": "It changed their lives.",
        "Both paths close in on p.": "Both paths cloze in on p.",
        "Work is F dot dr, so dy and du are next.": "Work is F dot dee-ar, so dee-why and dee-you are next.",
        "Parametrize the paraboloid; Clairaut says so.": "Puh-ramma-trize the puh-rabba-loid; Clair-oh says so.",
    }
    for line, want in cases.items():
        assert speakable(line, "kokoro") == want
        assert len(want.split()) == len(line.split())  # one word for one word: captions stay in sync
        assert speakable(line, "say") == line


def test_extract_json_repairs_near_misses():
    from engram.llm import extract_json

    raw = 'Here: {"actions": [{"do": "move", "offset": -.4, "x": .5}, ], "q": "Is $\\mathbf{x} = \\lambda x$?", "n": "a\\nb",}'
    d = extract_json(raw)
    assert d["actions"] == [{"do": "move", "offset": -0.4, "x": 0.5}]
    assert d["q"] == "Is $\\mathbf{x} = \\lambda x$?"  # LaTeX survives as written
    assert d["n"] == "a\nb"  # a real escape is still an escape
    assert extract_json('{"a": "1.5", "b": 2.25}') == {"a": "1.5", "b": 2.25}  # valid JSON is untouched
    # single-backslash LaTeX that happens to be a valid escape (\t, \n, \b, \f) stays LaTeX
    assert extract_json('{"q": "$\\theta$, $\\nabla f$, $\\begin{bmatrix} 1 \\\\\\\\ 2 \\end{bmatrix}$, $\\frac{1}{2}$"}')["q"] == \
        "$\\theta$, $\\nabla f$, $\\begin{bmatrix} 1 \\\\ 2 \\end{bmatrix}$, $\\frac{1}{2}$"
    assert extract_json('{"q": "$\\\\theta$"}')["q"] == "$\\theta$"  # already escaped: unchanged
    assert extract_json('{"obj": {"size":S, "x": 1e2, "on": true, "c": null}}') == \
        {"obj": {"size": "S", "x": 100.0, "on": True, "c": None}}  # a bare size word gets quoted
    # a reply that broke off and started over: the last whole object wins
    assert extract_json('{"scenes": [{"a": 1}, "oops"]}]}\n\nWait, corrected:\n\n{"scenes": [{"a": "}"}]}') == {"scenes": [{"a": "}"}]}


def test_kokoro_word_starts_survive_words_run_together():
    from types import SimpleNamespace as NS

    from engram import tts

    sounds = {"lands": "lændz", "on": "ɔn", "the": "ðə", "line.": "laɪn."}
    kokoro = NS(tokenizer=NS(phonemize=lambda w, lang: sounds[w]))
    # espeak says "on the" as one group: "lændz ɔnðə laɪn."
    timings, t = [], 0.0
    for ch in "lændz ɔnðə laɪn.":
        timings.append(NS(phoneme=ch, start=round(t, 2)))
        t += 0.1
    assert tts._word_starts(kokoro, ["lands", "on", "the", "line."], timings) == [0.0, 0.6, 0.8, 1.1]


def test_add_video_to_a_questions_only_lesson(tmp_path, monkeypatch):
    """A lesson made without its video gets one later, keeping its questions."""
    from types import SimpleNamespace as NS

    from engram import lessons, video
    from engram.lessons import LessonStore

    base = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    from engram.schema import Video
    from tests.test_video import GOOD

    made = Video.model_validate(GOOD)
    lesson = base.model_copy(update={"id": "q-only", "video": None, "visualize": [], "source_note": "Heaps", "source_section": ""})
    store = LessonStore(tmp_path)
    store.save(lesson)
    monkeypatch.setattr(lessons, "store", store)
    monkeypatch.setattr(video, "make_video", lambda work, note, body, context, log=None, resume=False: (made, {}))
    vault = NS(read=lambda name: {"body": "# Heaps\nA heap keeps its minimum at the root.", "sections": []})
    out = lessons.add_video(vault, lesson)
    assert out.video == made and store.get("q-only").video == made and made is not None
    assert [c.prompt for c in out.practice] == [c.prompt for c in lesson.practice]


def test_voicestudio_word_timings_from_the_recognizer():
    from engram.tts import _heard_starts, _match_key

    # the recognizer writes digits and letters where the narration spells them out
    assert _match_key("ex-one") == _match_key("x1") == "x1"
    assert _match_key("three,") == _match_key("3,") == "3"
    assert _match_key("Ay") == _match_key("A") == "a"
    text = "Its top entry is called x one, and three, three is next."
    heard = [{"word": w, "start": s, "end": s + 0.2} for w, s in
             [("Its", 0.0), ("top", 0.3), ("entry", 0.6), ("is", 0.9), ("called", 1.1), ("x1", 1.5),
              ("and", 2.2), ("is", 3.4), ("next.", 3.6)]]
    starts = _heard_starts(text, heard)
    assert len(starts) == len(text.split())
    assert starts[5] == 1.5  # "x" takes the start of "x1"
    assert starts == sorted(starts)  # dropped words are interpolated, never out of order
    assert 2.2 < starts[8] < starts[9] < 3.4  # "three, three" fall between "and" and "is"


def _mp3(frames: int, xing: bool = False) -> bytes:
    """Silent MPEG-1 layer III frames, 128 kbps at 44.1 kHz (417 bytes each), behind an ID3v2 tag."""
    frame = b"\xff\xfb\x90\x00" + bytes(413)
    head = frame[:36] + b"Xing" + frame[40:] if xing else b""
    return b"ID3\x04\x00\x00\x00\x00\x00\x05" + bytes(5) + head + frame * frames + b"TAG" + bytes(125)


def test_mp3_duration_from_frame_headers():
    from engram.tts import _mp3_duration

    assert _mp3_duration(_mp3(100)) == round(100 * 1152 / 44100, 3)
    assert _mp3_duration(_mp3(100, xing=True)) == round(100 * 1152 / 44100, 3)  # the Xing frame isn't audio
    assert _mp3_duration(b"not audio") is None


def test_voicestudio_take_is_cached_when_transcription_fails(tmp_path, monkeypatch):
    from engram import tts

    calls = []

    def post(path, data, content_type, timeout=300):
        calls.append(path)
        if path.endswith("/speech"):
            return _mp3(50)
        raise tts.TTSError("VoiceStudio error 503 on /v1/audio/transcriptions: still loading")

    monkeypatch.setattr(tts, "_vs_post", post)
    monkeypatch.setattr(tts, "available", lambda: ["voicestudio"])
    monkeypatch.setattr(tts, "CACHE", tmp_path)
    path, timing = tts.synthesize("The heap property holds.", "voicestudio")
    assert timing == {"starts": [], "duration": round(50 * 1152 / 44100, 3)}
    again, cached = tts.synthesize("The heap property holds.", "voicestudio")
    assert (again, cached) == (path, timing)
    assert calls.count("/v1/audio/speech") == 1  # the second request reuses the take


def test_youtube_only_video_skips_the_questions(tmp_path, monkeypatch):
    """A YouTube-only video is a title, a goal and a video: no guided problems or practice."""
    from types import SimpleNamespace as NS

    import pytest

    from engram import export, lessons, video
    from engram.lessons import LessonStore
    from engram.schema import Video
    from tests.test_video import GOOD

    with pytest.raises(ValueError):
        Lesson(title="t", summary="s")  # an ordinary lesson still needs its questions
    store = LessonStore(tmp_path)
    monkeypatch.setattr(lessons, "store", store)
    asked = []

    def ask(system, prompt, model_cls=None, **kw):
        asked.append(system)
        return {"title": "Heaps: Why the Minimum Sits on Top", "summary": "You will be able to insert into a heap."}

    monkeypatch.setattr(lessons, "_ask_json", ask)
    monkeypatch.setattr(video, "make_video", lambda work, note, body, context, log=None, resume=False: (Video.model_validate(GOOD), {}))
    monkeypatch.setattr(export, "reveals", lambda lesson, log=None: {})
    vault = NS(read=lambda name: {"body": "# Heaps\nA heap keeps its minimum at the root.", "sections": []})
    out = lessons.generate_youtube(vault, "Heaps")
    assert asked == [lessons.YOUTUBE_SYSTEM]  # one small call to name it; the lesson SYSTEM never runs
    assert out.youtube and out.video and not out.guided and not out.practice
    assert store.get(out.id).title == "Heaps: Why the Minimum Sits on Top"
    assert next(l for l in store.list() if l["id"] == out.id)["youtube"] is True


def test_revise_applies_notes_then_reverifies(tmp_path, monkeypatch):
    from engram import video
    from engram.schema import Video
    from tests.test_video import GOOD

    base = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    lesson = base.model_copy(update={"id": "rev", "video": Video.model_validate(GOOD)})
    monkeypatch.setattr(video, "FILM", tmp_path)
    seen = {}
    monkeypatch.setattr(video, "repair", lambda v, asks, **k: seen.setdefault("asks", asks) and v)
    monkeypatch.setattr(video, "make_video", lambda work, note, body, context="", log=None, resume=False: (seen.setdefault("resume", resume) and work.video, {}))
    out = video.revise(lesson, "Heaps", "body", "Slow down the swap\n\nLabel the root", scene=2)
    assert seen["asks"] == ["Scene 2: The video's creator watched it and wants this changed: Slow down the swap",
                            "Scene 2: The video's creator watched it and wants this changed: Label the root"]
    assert seen["resume"] is True and out == lesson.video
    assert (tmp_path / "rev" / "storyboard-1.json").exists()  # saved, so the verify loop starts from it


def test_tutor_is_grounded_in_the_lesson_and_hides_practice_answers(monkeypatch):
    from types import SimpleNamespace as NS

    import pytest

    from engram import chat

    lesson = Lesson.model_validate(json.loads((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    sent = {}
    monkeypatch.setattr(chat.llm, "complete", lambda system, prompt, **kw: sent.update(system=system, prompt=prompt) or "  Sift it up.  ")
    vault = NS(read=lambda name: {"body": "# Heaps\nInsert at the end, then sift up.", "sections": []})
    lesson.source_note = "Heaps"
    reply = chat.answer(lesson, [{"role": "user", "text": "Why sift up?"}], "practice", "Card: insert 2 into [3, 5]", vault)
    assert reply == "Sift it up."
    p = sent["prompt"]
    assert "Insert at the end, then sift up." in p and lesson.guided[0].setup in p  # the note and the problems
    assert "practice (On your own)" in p and "Card: insert 2 into [3, 5]" in p and p.rstrip().endswith("next reply only.")
    assert "don't give the answer to the card they're on" in sent["system"]
    with pytest.raises(ValueError):
        chat.answer(lesson, [{"role": "assistant", "text": "hi"}])  # nothing asked


def test_voicestudio_lists_profiles_and_presets_and_speaks_the_chosen_voice(tmp_path, monkeypatch):
    import io

    from engram import tts

    listing = {"voices": [{"voice_id": "alloy", "name": "Alloy", "type": "openai_alias"},
                          {"voice_id": "demo0001", "name": "Demo Voice", "type": "profile"}],
               "engines": [{"id": "omnivoice", "display_name": "VoiceStudio (k2-fsa/OmniVoice)", "available": True,
                            "preset_voices": []},
                           {"id": "kittentts", "display_name": "KittenTTS (English, 8 preset voices)", "available": True,
                            "preset_voices": ["expr-voice-3-m"]},
                           {"id": "supertonic3", "display_name": "Supertonic-3", "available": False, "preset_voices": ["M1"]}]}
    monkeypatch.setattr(tts.urllib.request, "urlopen", lambda req, timeout=5: io.BytesIO(json.dumps(listing).encode()))
    monkeypatch.setattr(tts, "_vs_list", (0.0, []))
    monkeypatch.setattr(tts, "_vs_broken", set())
    voices = tts.voicestudio_voices()
    # the OpenAI names all play the default voice and an unavailable engine's presets can't play: neither is offered
    assert [(v["id"], v["group"]) for v in voices] == [(f"design:{k}", "Narrators") for k, _, _ in tts.VOICESTUDIO_NARRATORS] + [
        ("default", "VoiceStudio"), ("demo0001", "Your voices"), ("kittentts:expr-voice-3-m", "KittenTTS")]
    sent = []

    def post(path, data, content_type, timeout=300):
        if path.endswith("/speech"):
            sent.append(json.loads(data))
            return _mp3(20)
        raise tts.TTSError("no recognizer")

    monkeypatch.setattr(tts, "_vs_post", post)
    monkeypatch.setattr(tts, "available", lambda: ["voicestudio"])
    monkeypatch.setattr(tts, "CACHE", tmp_path)
    tts.synthesize("One line.", "voicestudio", voice="kittentts:expr-voice-3-m")
    tts.synthesize("One line.", "voicestudio", voice="demo0001")
    tts.synthesize("One line.", "voicestudio", voice="deleted-profile")  # gone: falls back to the gender's voice
    tts.synthesize("One line.", "voicestudio", voice="design:librarian")
    tts.synthesize("Another line.", "voicestudio", voice="design:librarian")
    assert [(s["model"], s["voice"]) for s in sent[:3]] == [("kittentts", "expr-voice-3-m"), ("tts-1", "demo0001"),
                                                            ("tts-1", "default")]
    # a designed narrator is OmniVoice's voice shaped by its description, with the same seed on every line
    assert sent[3]["model"] == "omnivoice" and sent[3]["instruct"] == "female, middle-aged, low pitch, british accent"
    assert sent[3]["seed"] == sent[4]["seed"]


def test_voicestudio_narration_renders_ahead_in_two_passes(tmp_path, monkeypatch):
    """Playback never waits on VoiceStudio: a line it hasn't rendered is refused (the player speaks it
    with a fast voice), and the background render makes every line's speech before any transcription,
    so VoiceStudio isn't swapping models on each line."""
    import pytest

    from engram import narration, tts

    calls = []

    def post(path, data, content_type, timeout=300):
        calls.append(path.rsplit("/", 1)[-1])
        if path.endswith("/speech"):
            return _mp3(50)
        return json.dumps({"words": [{"word": "the", "start": 0.1, "end": 0.3}], "duration": 1.3, "text": "the"}).encode()

    monkeypatch.setattr(tts, "_vs_post", post)
    monkeypatch.setattr(tts, "available", lambda: ["voicestudio", "browser"])
    monkeypatch.setattr(tts, "CACHE", tmp_path / "audio")
    monkeypatch.setattr(narration, "STATE", tmp_path / "narration")
    lesson = Lesson.model_validate_json(next((ROOT / "examples").glob("*.json")).read_text(encoding="utf-8"))
    monkeypatch.setattr(narration.store, "get", lambda lesson_id: lesson)
    lines = narration.lesson_lines(lesson)
    assert lines

    with pytest.raises(tts.NotRendered):
        tts.synthesize(lines[0], "voicestudio", cached_only=True)
    assert calls == []

    narration._render(lesson.id, "default", {"Not quite. Check the root."})
    n = len(lines) + 1
    assert calls == ["speech"] * n + ["transcriptions"] * n
    assert narration.status(lesson.id)["default"] == {"status": "ready", "total": n, "spoken": n, "timed": n}
    path, timing = tts.synthesize(lines[0], "voicestudio", cached_only=True)
    assert path.exists() and timing["duration"] == 1.3 and "untimed" not in timing

    calls.clear()
    narration._render(lesson.id, "default", set())  # asking again only fills gaps
    assert calls == []


def test_qwen_lists_presets_and_cloned_voices_and_keeps_the_chosen_one(tmp_path, monkeypatch):
    from engram import tts

    voices = tmp_path / "voices"
    voices.mkdir()
    (voices / "the-explainer.wav").write_bytes(b"RIFF")
    monkeypatch.setattr(tts, "VOICES_DIR", voices)
    monkeypatch.setattr(tts, "CACHE", tmp_path / "audio")
    ids = [v["id"] for v in tts.qwen_voices()]
    assert ids[:2] == ["ryan", "aiden"] and "clone:the-explainer" in ids
    assert {"id": "clone:the-explainer", "name": "The Explainer", "group": "Cloned voices"} in tts.qwen_voices()

    spoken = []
    monkeypatch.setattr(tts, "available", lambda: ["qwen", "browser"])
    monkeypatch.setattr(tts, "_qwen_tts", lambda text, voice, out, delivery: (spoken.append(voice), out.write_bytes(b"wav"), {"starts": [], "duration": 1.0})[2])
    tts.synthesize("One line.", "qwen", voice="clone:the-explainer")
    tts.synthesize("One line.", "qwen", voice="nobody")  # not a Qwen voice: the gender's default
    tts.synthesize("One line.", "qwen", gender="male")
    assert spoken == ["clone:the-explainer", "serena", "ryan"]


def test_qwen_voice_load_reports_its_steps_and_times_them(tmp_path, monkeypatch):
    """Picking a new preset voice: preset model, its reference clip, then the clone model, each timed."""
    from engram import tts

    monkeypatch.setattr(tts, "available", lambda: ["qwen", "browser"])
    monkeypatch.setattr(tts, "ANCHORS", tmp_path / "anchors")
    monkeypatch.setattr(tts, "QWEN_LOAD_TIMES", tmp_path / "times.json")
    monkeypatch.setattr(tts, "_qwen", {"repo": None, "model": None})
    loaded = []
    monkeypatch.setattr(tts, "_load_qwen", lambda repo: (loaded.append(repo), tts._qwen.update(repo=repo))[0])
    monkeypatch.setattr(tts, "_qwen_anchor", lambda v: loaded.append(f"anchor:{v}"))
    threads = []
    monkeypatch.setattr(tts.threading, "Thread", lambda target, daemon: threads.append(target) or type("T", (), {"start": lambda self: None})())

    tts.warm_qwen("ryan")
    assert tts.qwen_warm_status()["state"] == "waiting"
    threads.pop()()
    s = tts.qwen_warm_status()
    assert s["state"] == "ready" and s["progress"] == 1.0
    assert loaded == [tts.QWEN_MODEL, "anchor:ryan", tts.QWEN_CLONE_MODEL]
    assert set(json.loads((tmp_path / "times.json").read_text())) == {"preset_model", "anchor", "clone_model"}

    # the clone model is loaded and ryan's clip exists: nothing to load, nothing to wait for
    (tmp_path / "anchors").mkdir()
    (tmp_path / "anchors" / "ryan.wav").write_bytes(b"")
    tts.warm_qwen("ryan")
    threads.pop()()
    assert len(loaded) == 3 and tts.qwen_warm_status()["expected"] == 0 and tts.qwen_warm_status()["state"] == "ready"


def test_qwen_on_cuda_speaks_presets_and_reuses_a_clips_clone_prompt(tmp_path):
    """The CUDA adapter answers the mlx-audio calls: presets by speaker, clones from one prompt per clip."""
    from engram import tts

    calls = []

    class FakeQwen:  # stands in for qwen_tts.Qwen3TTSModel
        def generate_custom_voice(self, text, speaker, **kw):
            calls.append(("preset", speaker, kw))
            return [[0.1, 0.2]], 24000

        def create_voice_clone_prompt(self, ref_audio, ref_text, x_vector_only_mode):
            calls.append(("prompt", ref_text, x_vector_only_mode))
            return {"clip": ref_audio}

        def generate_voice_clone(self, text, voice_clone_prompt, **kw):
            calls.append(("clone", voice_clone_prompt["clip"], kw))
            return [[0.3]], 24000

    ref = tmp_path / "the-explainer.wav"
    ref.write_bytes(b"RIFF")
    model = tts._CudaQwen.__new__(tts._CudaQwen)  # skip loading weights onto a GPU
    model.tts, model.sample_rate, model._prompts = FakeQwen(), 24000, {}

    parts = model.generate(text="Hi.", voice="ryan", lang_code="english", temperature=0.5)
    assert list(parts[0].audio) == [0.1, 0.2] and parts[0].audio.dtype.name == "float32"
    for _ in range(2):
        model.generate(text="Hi.", ref_audio=str(ref), ref_text="What it says.", lang_code="english", temperature=0.5)
    assert calls[0] == ("preset", "ryan", {"language": "English", "temperature": 0.5, "max_new_tokens": tts._qwen_cap("Hi.")})
    assert [c[0] for c in calls[1:]] == ["prompt", "clone", "clone"]  # the prompt is worked out once
    assert calls[1] == ("prompt", "What it says.", False)
    model.generate(text="Hi.", ref_audio=str(ref), ref_text=None)  # no transcript: voice features only
    assert calls[-2] == ("prompt", None, True)


def test_rendering_qwen_ahead_batches_uncached_lines_into_the_playback_cache(tmp_path, monkeypatch):
    import numpy as np

    from engram import tts

    monkeypatch.setattr(tts, "CACHE", tmp_path / "audio")
    monkeypatch.setattr(tts, "available", lambda: ["qwen", "browser"])
    monkeypatch.setattr(tts, "QWEN_BATCH", 2)
    batches = []
    monkeypatch.setattr(tts, "_qwen_batch", lambda texts, voice: (batches.append((list(texts), voice)),
                                                                  ([np.full(2400, 0.1, np.float32) for _ in texts], 24000))[1])
    lines = ["One.", "Two.", "One.", "Three.", "  "]
    assert tts.render_qwen(lines, voice="ryan") == {"made": 3, "already": 0, "failed": 0}
    assert batches == [(["One.", "Two."], "ryan"), (["Three."], "ryan")]  # duplicates and blanks skipped
    path, timing = tts.synthesize("Two.", "qwen", voice="ryan", cached_only=True)  # playback finds it
    assert path.exists() and len(timing["starts"]) == 1 and timing["duration"] > 0.1  # the line, then its pause
    assert tts.render_qwen(lines + ["Four."], voice="ryan") == {"made": 1, "already": 3, "failed": 0}


def test_links_by_path_name_the_same_note():
    from engram.vault import link_name

    assert link_name("Fall 26/MAS3114/Notes/Lesson 01 - Systems") == "Lesson 01 - Systems"
    assert link_name(" Notes/Lesson 02.md ") == "Lesson 02"
    assert link_name("Lesson 03") == "Lesson 03"


def test_a_qwen_take_that_runs_on_is_capped_and_caught():
    import numpy as np

    from engram import tts

    line = "Six words make up this line."
    cap = tts._qwen_cap(line)  # frames: 4 s plus three times the line at 120 words a minute
    assert cap == 12 * (4 + 9)
    rate = 24000
    assert not tts._qwen_ran_on(line, np.zeros(3 * rate), rate)  # a normal 3 s take
    assert tts._qwen_ran_on(line, np.zeros(cap // 12 * rate), rate)  # ran to the cap


# ---------------------------------------------------------------- model backends


def _backends(monkeypatch, llm_value: str, **extra):
    import dataclasses

    from engram import llm

    # routes start empty so a developer's own ENGRAM_LLM_VIDEO/_WRITING/_CHECKS can't leak into a test
    extra.setdefault("routes", {g: "" for g in ("video", "repair", "writing", "checks")})
    monkeypatch.setattr(llm, "settings", dataclasses.replace(llm.settings, llm=llm_value, **extra))
    monkeypatch.setattr(llm, "_resting", {})
    monkeypatch.setattr(llm, "available", lambda name: True)
    monkeypatch.setattr(llm, "_log_usage", lambda *a, **k: None)
    return llm


def test_a_usage_limit_hands_the_work_to_the_next_backend_until_it_resets(monkeypatch):
    from datetime import datetime, timedelta

    llm = _backends(monkeypatch, "cli,codex")
    reset = datetime.now().astimezone() + timedelta(hours=2)
    calls = []

    def cli(*a, **k):
        calls.append("cli")
        raise llm.LimitError("Claude usage limit reached", reset)

    monkeypatch.setattr(llm, "_complete_cli", cli)
    monkeypatch.setattr(llm, "_complete_codex", lambda *a, **k: calls.append("codex") or "from codex")
    assert llm.complete("sys", "prompt") == "from codex"
    assert llm.backend_name() == "codex"  # Claude is resting until its reset
    assert llm.complete("sys", "prompt") == "from codex"
    assert calls == ["cli", "codex", "codex"]  # the resting backend isn't asked again

    llm._resting["cli"] = datetime.now().astimezone() - timedelta(minutes=1)  # the reset has passed
    monkeypatch.setattr(llm, "_complete_cli", lambda *a, **k: "from claude")
    assert llm.complete("sys", "prompt") == "from claude"


def test_every_backend_at_its_limit_pauses_until_the_soonest_reset(monkeypatch):
    from datetime import datetime, timedelta

    import pytest

    llm = _backends(monkeypatch, "cli,agy")
    now = datetime.now().astimezone()
    monkeypatch.setattr(llm, "_complete_cli", lambda *a, **k: (_ for _ in ()).throw(llm.LimitError("x", now + timedelta(hours=3))))
    monkeypatch.setattr(llm, "_complete_agy", lambda *a, **k: (_ for _ in ()).throw(llm.LimitError("y", now + timedelta(hours=1))))
    with pytest.raises(llm.LimitError) as e:
        llm.complete("sys", "prompt")
    assert abs((e.value.reset - (now + timedelta(hours=1))).total_seconds()) < 1


def test_codex_backend_reads_the_final_message_and_catches_its_limit(monkeypatch):
    import subprocess
    from datetime import datetime, timedelta
    from pathlib import Path

    import pytest

    llm = _backends(monkeypatch, "codex", codex_models={"plan": "gpt-x", "bulk": "gpt-x-mini", "light": ""})
    monkeypatch.setattr(llm.shutil, "which", lambda name: f"/bin/{name}")
    seen = {}

    def run(cmd, stdin, timeout, cwd=None):
        seen.update(cmd=cmd, stdin=stdin)
        Path(cmd[cmd.index("-o") + 1]).write_text('{"ok": 1}', encoding="utf-8")
        events = ['{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":5}}']
        return subprocess.CompletedProcess(cmd, 0, "\n".join(events), "")

    monkeypatch.setattr(llm, "_run_awake", run)
    assert llm.complete("be brief", "the note", tier="bulk") == '{"ok": 1}'
    cmd = seen["cmd"]
    assert cmd[:2] == ["/bin/codex", "exec"] and cmd[-1] == "-" and "read-only" in cmd
    assert cmd[cmd.index("-m") + 1] == "gpt-x-mini"  # the bulk tier's model
    assert "<instructions>\nbe brief\n</instructions>" in seen["stdin"] and "the note" in seen["stdin"]

    def limited(cmd, stdin, timeout, cwd=None):
        Path(cmd[cmd.index("-o") + 1]).write_text("", encoding="utf-8")
        err = '{"type":"error","message":"You\'ve hit your usage limit. Try again in 2 hours 5 minutes."}'
        return subprocess.CompletedProcess(cmd, 1, err, "")

    monkeypatch.setattr(llm, "_run_awake", limited)
    with pytest.raises(llm.LimitError) as e:
        llm.complete("s", "p")
    want = datetime.now().astimezone() + timedelta(hours=2, minutes=5)
    assert abs((e.value.reset - want).total_seconds()) < 5


def test_agy_backend_parses_its_json_and_streams_long_prompts(monkeypatch):
    import json
    import subprocess

    import pytest

    llm = _backends(monkeypatch, "agy")
    monkeypatch.setattr(llm, "_agy_path", lambda: "agy")
    seen = []

    def run(cmd, stdin, timeout, cwd=None):
        seen.append((cmd, stdin))
        if "stream-json" in cmd:  # the real stream: step updates, then the result wrapped in an event
            return subprocess.CompletedProcess(cmd, 0, '{"event":"step_update","step_update":{}}\n' + json.dumps(
                {"event": "result", "result": {"status": "SUCCESS", "response": "hi", "usage": {}}}), "")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"status": "SUCCESS", "response": "hi", "usage": {}}), "")

    monkeypatch.setattr(llm, "_run_awake", run)
    assert llm.complete("s", "short") == "hi"
    cmd, stdin = seen[-1]
    assert cmd[cmd.index("--model") + 1] == llm.settings.agy_models["plan"] and cmd[cmd.index("-p") + 1].endswith("</task>")
    assert llm.complete("s", "x" * 30000) == "hi"
    cmd, stdin = seen[-1]
    assert cmd[cmd.index("--input-format") + 1] == cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert cmd[cmd.index("-p") + 1] == ""  # -p needs a value; the prompt comes on stdin
    assert json.loads(stdin)["message"]["content"].endswith("</task>")
    assert json.loads(cmd[cmd.index("--settings") + 1]) == {"toolPermission": "strict"}

    monkeypatch.setattr(llm, "_run_awake", lambda cmd, stdin, timeout, cwd=None: subprocess.CompletedProcess(
        cmd, 1, json.dumps({"status": "ERROR", "error": "RESOURCE_EXHAUSTED: quota exceeded, resets in 3 hours"}), ""))
    with pytest.raises(llm.LimitError):
        llm.complete("s", "p")


def test_openai_backend_talks_to_a_local_server(monkeypatch):
    import io
    import json

    llm = _backends(monkeypatch, "openai", openai_url="http://127.0.0.1:8080/v1",
                    openai_models={"plan": "qwen", "bulk": "qwen", "light": "qwen"})
    sent = {}

    def urlopen(req, timeout=0):
        sent.update(url=req.full_url, body=json.loads(req.data))
        reply = {"choices": [{"message": {"content": "<think>hmm</think>{\"a\": 1}"}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 3, "completion_tokens": 2}}

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R(json.dumps(reply).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert llm.complete("sys", "prompt") == '{"a": 1}'  # the thinking block is dropped
    assert sent["url"] == "http://127.0.0.1:8080/v1/chat/completions"
    assert sent["body"]["model"] == "qwen" and sent["body"]["messages"][0] == {"role": "system", "content": "sys"}


def test_image_review_skips_models_that_cant_see(monkeypatch, tmp_path):
    import pytest

    llm = _backends(monkeypatch, "agy,codex")
    got = {}
    monkeypatch.setattr(llm, "_complete_codex", lambda s, p, e=None, m=None, images=(): got.update(images=images) or '{"issues": []}')
    monkeypatch.setattr(llm, "_complete_agy", lambda *a, **k: pytest.fail("Antigravity can't take images"))
    assert llm.complete_json_with_images("s", "p", ["a.png"]) == {"issues": []}
    assert got["images"] == ["a.png"]

    llm = _backends(monkeypatch, "agy")
    with pytest.raises(llm.LLMError):
        llm.complete_json_with_images("s", "p", ["a.png"])


def test_limit_reset_reads_codex_and_gemini_wording():
    from datetime import datetime

    from engram import llm

    now = datetime(2026, 12, 5, 14, 0).astimezone()
    assert llm.limit_reset("Try again at 5:43 PM.", now).strftime("%H:%M") == "17:43"
    assert (llm.limit_reset("quota exceeded, resets in 1 day 2 hours", now) - now).total_seconds() == 26 * 3600


def test_each_step_group_routes_to_its_own_backends(monkeypatch):
    llm = _backends(monkeypatch, "cli", routes={"video": "cli", "writing": "cli,agy", "checks": "agy,cli"})
    used = []
    monkeypatch.setattr(llm, "_complete_cli", lambda *a, **k: used.append("cli") or "c")
    monkeypatch.setattr(llm, "_complete_agy", lambda *a, **k: used.append("agy") or "g")
    llm.complete("s", "p", step="storyboard")
    llm.complete("s", "p", step="practice")
    llm.complete("s", "p", step="grade")
    llm.complete("s", "p")  # no step: ENGRAM_LLM
    assert used == ["cli", "cli", "agy", "cli"]
    assert llm.chain("latexify") == ["agy", "cli"] and llm.chain("repair") == ["cli"]  # repairs follow the video


def test_video_steps_can_use_their_own_claude_model(monkeypatch):
    llm = _backends(monkeypatch, "cli", model_bulk="sonnet", model_video="opus")
    assert llm._model("cli", "bulk", "script") == "opus" and llm._model("api", "bulk", "review") == "opus"
    assert llm._model("cli", "bulk", "repair") == "sonnet" and llm._model("cli", "bulk", "lesson") == "sonnet"
    assert llm._model("agy", "bulk", "script") != "opus"  # Claude only
    llm = _backends(monkeypatch, "cli", model_bulk="sonnet", model_video="")
    assert llm._model("cli", "bulk", "script") == "sonnet"


def test_repairs_can_have_their_own_backends(monkeypatch):
    llm = _backends(monkeypatch, "cli", routes={"video": "cli", "repair": "agy,cli"})
    assert llm.chain("repair") == ["agy", "cli"] and llm.chain("storyboard") == ["cli"] and llm.chain("review") == ["cli"]
