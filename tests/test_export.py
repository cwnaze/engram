import json
from pathlib import Path

import numpy as np

from engram import export
from engram.lessons import LessonStore
from engram.schema import Lesson, Video
from tests.test_video import GOOD

DEMO = Path(__file__).parent.parent / "examples" / "demo-heap-insertion.json"


def lesson(**kw) -> Lesson:
    """The demo lesson (for its guided and practice parts) with the test storyboard as its video."""
    base = Lesson.model_validate(json.loads(DEMO.read_text(encoding="utf-8")))
    return base.model_copy(update={"video": Video.model_validate(GOOD), **kw})


def test_captions_split_and_time_on_word_starts():
    cues = export._cues("one two three four five six seven eight nine ten eleven twelve", 10.0, 14.0,
                        [0.1 * i for i in range(12)])
    assert all(len(text) <= 42 for _, _, text in cues)
    assert cues[0][0] == 10.0 and cues[-1][1] == 14.0
    assert " ".join(t for _, _, t in cues).split() == "one two three four five six seven eight nine ten eleven twelve".split()
    assert export.srt([(0, 1.5, "hi"), (61.25, 62, "there")]) == \
        "1\n00:00:00,000 --> 00:00:01,500\nhi\n\n2\n00:01:01,250 --> 00:01:02,000\nthere\n\n"


def test_chapters_start_at_zero_and_skip_close_ones():
    ls = lesson(title="t")
    # YouTube wants the first at 0:00 and chapters at least 10 s apart
    assert export.chapters(ls, [3.0, 40.0, 95.0]) == "0:00 Hook\n0:40 Insert\n1:35 Recap"
    assert export.chapters(ls, [0.0, 5.0, 95.0]) == ""  # only two chapters survive: YouTube needs three


def test_check_order_is_shuffled_the_same_every_time():
    ls = lesson(id="abc", title="t")
    choices = ["w", "x", "y", "z"]
    assert export._order(ls, 1, choices) == export._order(ls, 1, choices)
    assert sorted(export._order(ls, 1, choices)) == choices


class FakeEncoder:
    def __init__(self, cmd):
        self.cmd, self.frames = cmd, 0
        outer = self

        class Pipe:
            def write(self, b):
                assert b[:2] == b"\xff\xd8"  # a JPEG frame
                outer.frames += 1

            def close(self):
                pass

        self.stdin = Pipe()
        FakeEncoder.last = self

    def wait(self):
        return 0

    def poll(self):
        return 0


def test_export_lays_out_checks_audio_and_captions(tmp_path, monkeypatch):
    """The whole export on a tiny video, with the voice and the encoder stubbed: a check holds for
    its countdown, then its reveal; every line lands at its beat; captions and chapters are written."""
    tiny = lesson(id="tiny", title="Tiny Heap", summary="A heap.")
    store = LessonStore(tmp_path / "lessons")
    store.save(tiny)
    monkeypatch.setattr(export, "store", store)
    monkeypatch.setattr(export, "EXPORTS", tmp_path / "exports")
    monkeypatch.setattr(export, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(export, "pick_provider", lambda p=None: "kokoro")
    monkeypatch.setattr(export, "FPS", 2)
    monkeypatch.setattr(export, "CHECK_HOLD", 3.0)
    monkeypatch.setattr(export, "_encoder", FakeEncoder)
    monkeypatch.setattr(export, "reveals", lambda _lesson, log=print: {1: {
        "order": ["leaf", "root"], "answer": "root", "question": "Where is the minimum?",
        "ask": "Where is the minimum? Pause the video and pick one.", "reveal": "The answer is B, the root.", "why": {"A": "Leaves are larger"}}})
    said = []

    def voice(text, provider, gender, voicestudio_voice=""):
        said.append(text)
        n = len(text.split())
        return {"samples": np.full(int(n * 0.3 * export.RATE), 0.1, dtype=np.float32), "duration": round(n * 0.3, 3),
                "starts": [i * 0.3 for i in range(n)]}

    monkeypatch.setattr(export, "_voice", voice)
    written = {}
    import soundfile

    monkeypatch.setattr(soundfile, "write", lambda path, data, rate, **kw: written.update(samples=data.copy(), rate=rate))

    out = export.export("tiny", log=lambda m: None)

    assert "Where is the minimum? Pause the video and pick one." in said and "The answer is B, the root." in said
    # the film is the beats, plus the check's hold and reveal after scene 2
    beats_len = sum(len(b.narration.split()) * 0.3 for s in tiny.video.scenes for b in s.beats)
    assert out["duration"] > beats_len + 3.0 + len("The answer is B, the root.".split()) * 0.3
    assert FakeEncoder.last.frames == int(out["duration"] * 2) + 1
    assert written["rate"] == export.RATE and np.count_nonzero(written["samples"]) > 0
    srt = (tmp_path / "exports" / "tiny" / "tiny-heap.srt").read_text(encoding="utf-8")
    assert "Here is a heap" in srt and "Pause the video" in srt and "The answer is B" in srt
    desc = (tmp_path / "exports" / "tiny" / "tiny-heap.txt").read_text(encoding="utf-8")
    assert desc.startswith("Tiny Heap\n\nA heap.")


def test_sound_effects_land_on_the_video_events():
    """The export's sound cues: each engine action's sound at its moment, the card's tick, the last
    three seconds ticking down and the reveal's chime; a burst of the same sound plays once."""
    from engram import sfx

    events = [{"at": 0.0, "do": "section"}, {"at": 1.0, "do": "add", "kind": "node"}, {"at": 1.02, "do": "add", "kind": "node"},
              {"at": 1.5, "do": "add", "kind": "arrow"}, {"at": 1.7, "do": "add", "kind": "caption"},
              {"at": 2.0, "do": "unfocus"}, {"at": 2.5, "do": "param"}, {"at": 3.0, "do": "payoff"}]
    checks = {"1": {"start": 10.0, "reveal_at": 20.0}}
    assert sfx.cues(events, checks) == [(0.0, "whoosh"), (1.0, "knock"), (1.5, "draw"), (1.7, "tap"), (2.5, "ratchet"),
                                        (3.0, "pop"), (10.1, "tick"), (17.0, "tock"), (18.0, "tock"), (19.0, "tock"), (20.0, "chime")]
    # focus is frequent: its thump is spaced out so it never becomes a rhythm
    focus = [{"at": t, "do": "focus"} for t in (0.0, 1.0, 2.0, 3.0, 6.0)]
    assert [t for t, _ in sfx.cues(focus)] == [0.0, 3.0, 6.0]
    assert sfx.ducked(0.0) == 1.0 and sfx.ducked(0.2) == sfx.DUCK  # full in a pause, subtle under speech
    folder = sfx.ensure()
    assert all((folder / f"{n}-{k}.wav").exists() for n in sfx.SOUNDS for k in range(sfx.TAKES))
    assert set(sfx.MAP.values()) | set(sfx.CARD.values()) <= set(sfx.SOUNDS)
