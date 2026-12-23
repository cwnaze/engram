import json
from pathlib import Path

import numpy as np
import pytest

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
        Path(cmd[-1]).write_bytes(b"video")  # ffmpeg writes to the last path it's given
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

    def voice(text, provider, gender, voicestudio_voice="", how=""):
        said.append(text)
        n = len(text.split())
        return {"samples": np.full(int(n * 0.3 * export.RATE), 0.1, dtype=np.float32), "duration": round(n * 0.3, 3),
                "starts": [i * 0.3 for i in range(n)]}

    monkeypatch.setattr(export, "_voice", voice)
    written = {}
    import soundfile

    monkeypatch.setattr(soundfile, "write", lambda path, data, rate, **kw: written.update(samples=data.copy(), rate=rate))

    # cancelled halfway through the frames: the last good render is untouched and nothing is left behind
    folder = tmp_path / "exports" / "tiny"
    folder.mkdir(parents=True)
    (folder / "tiny-heap.mp4").write_bytes(b"last good one")

    def cancel(pct):
        if pct > 40:
            raise export.llm.Stopped("stopped")

    with pytest.raises(export.llm.Stopped):
        export.export("tiny", log=lambda m: None, progress=cancel)
    assert [p.name for p in folder.iterdir()] == ["tiny-heap.mp4"] and (folder / "tiny-heap.mp4").read_bytes() == b"last good one"
    said.clear()

    out = export.export("tiny", log=lambda m: None)
    assert (folder / "tiny-heap.mp4").read_bytes() == b"video" and not list(folder.glob("*.part"))

    assert "Where is the minimum? Pause the video and pick one." in said and "The answer is B, the root." in said
    # the film is the beats, plus the check's hold and reveal after scene 2
    beats_len = sum(len(b.narration.split()) * 0.3 for s in tiny.video.scenes for b in s.beats)
    assert out["duration"] > beats_len + 3.0 + len("The answer is B, the root.".split()) * 0.3
    # frames come from the exact duration; the reported one is rounded to 0.1 s, so allow a frame
    assert abs(FakeEncoder.last.frames - (out["duration"] * 2 + 1)) <= 1
    assert written["rate"] == export.RATE and np.count_nonzero(written["samples"]) > 0
    # the question is read in full before the countdown, and the countdown runs its whole hold
    # before the answer: nothing overlaps
    plan = json.loads(export._plan_path(Path(out["mp4"])).read_text(encoding="utf-8"))
    lines = {line["key"]: line for line in plan["lines"]}
    ask, reveal = lines["ask.1"], lines["reveal.1"]
    assert reveal["start"] - (ask["start"] + ask["duration"]) >= 3.0
    srt =(tmp_path / "exports" / "tiny" / "tiny-heap.srt").read_text(encoding="utf-8")
    assert "Here is a heap" in srt and "Pause the video" in srt and "The answer is B" in srt
    desc = (tmp_path / "exports" / "tiny" / "tiny-heap.txt").read_text(encoding="utf-8")
    assert desc.startswith("Tiny Heap\n\nA heap.")
    assert desc.rstrip().endswith("This video was generated with Engram: https://github.com/cwnaze/engram")


def test_every_description_credits_engram_once():
    assert export.credited("A heap.\n") == f"A heap.\n\n{export.CREDIT}\n"
    short = export.credited("A heap.\n\n#shorts\n")
    assert short.index(export.CREDIT) < short.index("#shorts") and short.rstrip().endswith("#shorts")
    assert export.credited(short) == short


def test_sound_effects_land_on_the_video_events():
    """The export's sound cues: each engine action's sound at its moment, the card's tick, the last
    three seconds ticking down and the reveal's chime; a burst of the same sound plays once."""
    from engram import sfx

    events = [{"at": 0.0, "do": "section"}, {"at": 1.0, "do": "add", "kind": "node"}, {"at": 1.02, "do": "add", "kind": "node"},
              {"at": 1.5, "do": "add", "kind": "arrow"}, {"at": 1.7, "do": "add", "kind": "caption"},
              {"at": 2.0, "do": "unfocus"}, {"at": 2.5, "do": "param"}, {"at": 3.0, "do": "payoff"}]
    checks = {"1": {"start": 10.0, "reveal_at": 20.0}}
    assert [(t, name) for t, name, _ in sfx.cues(events, checks)] == [(0.0, "passage"), (1.0, "pip"), (1.5, "bell"), (2.5, "bell"),
                                        (3.0, "resolve"), (10.1, "tick"), (17.0, "tock"), (18.0, "tock"), (19.0, "tock"), (20.0, "chime")]
    # the spotlight moves on nearly every beat: a rhythm, not a signal, so it makes no sound
    focus = [{"at": t, "do": "focus"} for t in (0.0, 1.0, 2.0, 3.0, 6.0)]
    assert sfx.cues(focus) == []
    assert sfx.ducked(0.0) == 1.0 and sfx.ducked(0.2) == sfx.DUCK  # full in a pause, subtle under speech
    folder = sfx.ensure()
    assert all((folder / f"{n}-{k}.wav").exists() for n in sfx.SOUNDS for k in range(sfx.takes(n)))
    assert (set(sfx.MAP.values()) - {""}) | set(sfx.CARD.values()) <= set(sfx.SOUNDS)  # "" is deliberate silence


def test_revoice_swaps_only_the_audio(tmp_path, monkeypatch):
    """A new voice goes on an exported MP4 without touching its picture: each line is fitted into the
    slot the old one had, and captions follow the video's speed."""
    import json
    import shutil
    import subprocess

    import numpy as np
    import pytest

    from engram import export

    exe = shutil.which("ffmpeg")
    if not exe:
        pytest.skip("needs ffmpeg")
    out = tmp_path / "lesson-1"
    out.mkdir()
    mp4 = out / "clip.mp4"
    subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=4",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(mp4)], check=True)
    before = subprocess.run([exe, "-v", "error", "-i", str(mp4), "-map", "0:v", "-f", "md5", "-"], capture_output=True, text=True).stdout
    export._plan_path(mp4).write_text(json.dumps({
        "duration": 4.28, "speed": 1.07, "sound_effects": False, "events": [], "checks": {},
        "voice": {"provider": "kokoro"},
        "lines": [{"key": "0.0", "text": "One line.", "caption": "One line.", "start": 0.2, "duration": 1.5},
                  {"key": "0.1", "text": "Two lines here.", "caption": "Two lines here.", "start": 2.0, "duration": 1.8}]}))
    monkeypatch.setattr(export, "EXPORTS", tmp_path)
    monkeypatch.setattr(export, "pick_provider", lambda p=None: "qwen")
    tone = lambda secs: (0.2 * np.sin(np.linspace(0, 440 * 2 * np.pi * secs, int(secs * export.RATE)))).astype(np.float32)
    takes = {"One line.": 1.8, "Two lines here.": 1.6}  # the first runs into the next line; the second has room
    fitted = []
    monkeypatch.setattr(export, "_voice", lambda text, *a: {"samples": tone(takes[text]), "duration": takes[text], "starts": []})
    real = export._tempo
    monkeypatch.setattr(export, "_tempo", lambda s, f, e: (fitted.append(round(f, 3)), real(s, f, e))[1])

    export.revoice("lesson-1", "clip.mp4", "qwen", voice="ryan", log=lambda m: None)

    after = subprocess.run([exe, "-v", "error", "-i", str(mp4), "-map", "0:v", "-f", "md5", "-"], capture_output=True, text=True).stdout
    assert before and before == after  # the picture is copied, not re-encoded
    # only a take that would run into the next line is sped up, and only enough to end 0.15 s before
    # it (1.8 s into 2.0 - 0.2 - 0.15 = 1.65 s); a take with room keeps its own pace (stretching every
    # take to its old slot made the voice sound metallic)
    assert fitted == [round(1.8 / 1.65, 3), 1.07]  # then the whole soundtrack plays at the video's speed
    first = (out / "clip.srt").read_text().split("\n")[1]
    assert first.startswith("00:00:00,187")  # 0.2 s on the film clock is 0.187 s in the sped-up video
    assert json.loads(export._plan_path(mp4).read_text())["voice"]["provider"] == "qwen"


def test_spoken_text_sounds_once_per_phrase():
    """Text that appears as it's spoken makes a soft sound per phrase; its add makes none of its own."""
    from engram import sfx

    events = [{"at": 1.0, "do": "add", "kind": "text", "quiet": True},
              {"at": 1.0, "do": "reveal", "kind": "word"}, {"at": 2.6, "do": "reveal", "kind": "word"},
              {"at": 3.3, "do": "reveal", "kind": "word"}, {"at": 4.0, "do": "add", "kind": "box"}]
    assert [(t, name) for t, name, _ in sfx.cues(events)] == [(1.0, "word"), (2.6, "word"), (3.3, "word"), (4.0, "pip")]
    assert sfx.GAIN["word"] < sfx.GAIN["tap"]  # subtler than a label appearing


def test_sounds_bend_with_the_motion():
    """A sound describes its motion: a bell rings a rising pair for something going up and a falling
    pair going down (never sliding in pitch); a click's pitch bends the way the player bends it."""
    import numpy as np

    from engram import sfx

    events = [{"at": 1.0, "do": "move", "glide": [0.9, 1.22]}, {"at": 2.0, "do": "exit", "glide": [1.04, 0.82]},
              {"at": 3.0, "do": "morph", "kind": "caption", "quiet": True}, {"at": 4.0, "do": "set", "glide": [0.9, 1.22]},
              {"at": 5.0, "do": "move"}]
    got = sfx.cues(events)
    # leaving and caption changes are silent (not changes to watch); a value flipping up ticks a touch higher
    assert [(name, glide) for _, name, glide in got] == [("bell-up", (1.0, 1.0)), ("tick", (0.9, 1.22)), ("bell", (1.0, 1.0))]
    down = sfx.cues([{"at": 0.0, "do": "move", "glide": [1.15, 0.85]}])
    assert down[0][1] == "bell-down"
    # two sounds at nearly the same moment: only the more important one plays
    near = sfx.cues([{"at": 1.0, "do": "morph"}, {"at": 1.05, "do": "payoff"}, {"at": 1.1, "do": "pointer"}])
    assert [name for _, name, _ in near] == ["resolve"]
    rate = 48000
    tone = np.sin(2 * np.pi * 440 * np.arange(rate // 2) / rate).astype(np.float32)
    up = sfx.bend(tone, (1.0, 1.5))
    crossings = lambda x: np.count_nonzero(np.diff(np.signbit(x)))
    third = len(up) // 3
    assert crossings(up[-third:]) > crossings(up[:third]) * 1.3  # higher at the end than at the start
    assert sfx.bend(tone, (1, 1)) is tone


def test_elevenlabs_says_a_variable_a_as_the_letter():
    """ElevenLabs read the say pass's "Ay" as "eye"; it gets "Eigh", and only it does."""
    from engram.tts import speakable

    assert speakable("Ay reflects every vector, so ay times x.", "elevenlabs") == "Eigh reflects every vector, so eigh times x."
    assert speakable("Ay-two and Aye and away", "elevenlabs") == "Eigh-two and Aye and away"
    assert speakable("Ay reflects", "qwen") == "Eigh reflects"  # it read "Ay" as "eye" too
    assert speakable("Ay reflects", "phonon") == "Ay reflects"  # Phonon reads it right, and "Eigh" as "eye"


def test_elevenlabs_videos_play_at_their_own_pace():
    from engram import export

    assert export.speed_for("elevenlabs") == export.ELEVENLABS_SPEED == 1.0
    assert export.speed_for("kokoro") == export.speed_for("qwen") == export.SPEED


def test_elevenlabs_says_letter_names_that_are_foreign_words_as_capitals():
    """Multilingual v2 read the variable "en" as French or Dutch now and then ("een", "nnnn")."""
    from engram.tts import speakable

    assert speakable("boxes en. Here, en is eight, and T of en", "elevenlabs") == "boxes N. Here, N is eight, and T of N"
    assert speakable("en-one plus el-two", "elevenlabs") == "N-one plus L-two"
    assert speakable("en-route, the Enlightenment, Elm", "elevenlabs") == "en-route, the Enlightenment, Elm"
    assert speakable("boxes en", "kokoro") == "boxes en"
