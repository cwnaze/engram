"""Narration direction: pace and pauses by delivery, word timings from pauses, mastering, cache keys."""

import numpy as np
import pytest

from engram import delivery, tts
from engram.script import DELIVERY

RATE = 24000


def speech(*parts, level=0.1):
    """A fake voice: (seconds talking, seconds quiet) pairs, a 150 Hz buzz with a syllable rhythm."""
    out = []
    for talk, quiet in parts:
        t = np.arange(int(talk * RATE)) / RATE
        out += [level * np.sign(np.sin(2 * np.pi * 150 * t)) * (0.75 + 0.25 * np.sin(2 * np.pi * 5 * t)), np.zeros(int(quiet * RATE))]
    return np.concatenate(out).astype(np.float32)


def test_every_delivery_a_script_can_name_has_a_direction():
    assert set(DELIVERY) == set(delivery.DIRECTIONS)


def test_a_line_without_a_delivery_is_read_from_its_punctuation():
    assert delivery.resolve("Which ones?") == delivery.resolve("“Which ones?”", "") == "curious"
    assert delivery.resolve("It holds.", None) == "calm"
    assert delivery.resolve("Which ones?", "Hook") == "hook"
    assert delivery.resolve("It holds.", "nonsense") == "calm"


def test_word_starts_follow_the_pauses():
    audio = np.concatenate([np.zeros(RATE // 5, np.float32), speech((1.0, 0.5), (0.8, 0.3))])
    starts, pauses = delivery.align("They swing away. Which ones?", audio, RATE)
    assert len(starts) == 5 and starts == sorted(starts)
    assert starts[0] == pytest.approx(0.2, abs=0.03)
    assert starts[3] == pytest.approx(1.7, abs=0.03)  # "Which" waits for the pause to end
    assert [k for k, _, _ in pauses] == [3]


def test_a_sentence_gap_is_stretched_to_the_direction_and_the_words_move_with_it():
    audio, line = speech((1.0, 0.2), (0.8, 0.3)), "They swing away. Which ones?"
    calm, at_calm = delivery.finish(line, audio, RATE, "calm")
    grave, at_grave = delivery.finish(line, audio, RATE, "grave")
    d = delivery.DIRECTIONS
    assert at_grave[3] - at_grave[0] == pytest.approx(1.0 + d["grave"].gap, abs=0.04)
    assert at_calm[3] - at_calm[0] == pytest.approx(1.0 + d["calm"].gap, abs=0.04)
    assert len(grave) > len(calm)


def test_a_comma_or_a_long_enough_pause_is_left_alone():
    audio = speech((1.0, 0.2), (0.8, 0.3))
    _, at = delivery.finish("They swing away, every time.", audio, RATE, "grave")
    assert at[3] - at[0] == pytest.approx(1.2, abs=0.04)


def test_the_engines_own_word_timings_are_kept_and_moved():
    _, at = delivery.finish("Up it goes.", np.concatenate([np.zeros(RATE // 2, np.float32), speech((1.0, 0.2))]), RATE, "calm", [0.5, 0.7, 0.9])
    assert at[1] - at[0] == pytest.approx(0.2, abs=0.002) and at[2] - at[1] == pytest.approx(0.2, abs=0.002)
    assert at[0] < 0.15  # the half second of dead air is gone


@pytest.mark.parametrize("level", [0.01, 0.08, 0.6])
def test_a_quiet_and_a_loud_take_are_mastered_to_one_loudness(level):
    out = delivery.master(speech((1.0, 0.3), (1.0, 0.2), level=level), RATE)
    assert delivery.loudness(out, RATE) == pytest.approx(delivery.LOUDNESS, abs=0.7)
    assert delivery.true_peaks(out, 24).max() <= 10 ** (delivery.CEILING / 20) * 1.03
    assert len(out) == int(2.5 * RATE)  # nothing shifts


def test_loudness_reads_a_reference_tone_right():
    t = np.arange(48000 * 3) / 48000
    assert delivery.loudness(np.sin(2 * np.pi * 997 * t), 48000) == pytest.approx(-3.01, abs=0.1)  # BS.1770's own check


def test_silence_survives():
    clip, at = delivery.finish("Hm.", np.zeros(4800, np.float32), RATE, "calm")
    assert not clip.any() and at == [0.0]


def test_naming_a_delivery_never_makes_an_elevenlabs_recording_stale(monkeypatch):
    monkeypatch.setattr(tts, "elevenlabs_model", lambda: tts.STEADY_MODEL)
    monkeypatch.delenv("ELEVENLABS_DIRECTED", raising=False)
    plain = tts._entry("It holds.", "elevenlabs", "female", "")
    assert plain == tts._entry("It holds.", "elevenlabs", "female", "", "reveal")
    settings = tts.elevenlabs_voice_settings()
    assert set(settings) == {"stability", "similarity_boost", "style", "use_speaker_boost"}
    assert settings == tts.elevenlabs_voice_settings("reveal")
    monkeypatch.setenv("ELEVENLABS_DIRECTED", "true")  # asked for: each delivery is its own take
    assert plain != tts._entry("It holds.", "elevenlabs", "female", "", "reveal")
    assert tts.elevenlabs_voice_settings("grave")["speed"] < tts.elevenlabs_voice_settings("calm")["speed"]


def test_a_local_voice_has_one_clip_per_delivery():
    path = lambda d: tts._entry("It holds.", "kokoro", "female", "", d)[2]
    assert path(None) == path("") == path("calm") != path("reveal")


def test_phonon_speaks_a_joined_part_as_words_and_retakes_a_run_on(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    said, takes = [], iter([speech((30, 0.1)), speech((1.2, 0.1))])  # the first never finishes

    class Model:
        sample_rate = RATE
        flow_lm = NS(duration_delta=None)

        def generate(self, text, voice):
            said.append(text)
            return [NS(audio=next(takes))]

    monkeypatch.setattr(tts, "_load_phonon", Model)
    monkeypatch.setattr(tts, "_phonon_file", lambda repo, name: tmp_path / "voice.safetensors")
    monkeypatch.setattr(tts, "_qwen_seed", lambda seed: None)
    timing = tts._phonon_tts("Adding is O-of-n here.", "maeve", tmp_path / "a.wav", "calm")
    assert said == ["Adding is O of n here."] * 2
    assert len(timing["starts"]) == 4 and timing["duration"] < 3  # one start per caption word


def test_phonon_is_offered_only_once_its_files_are_here(monkeypatch):
    monkeypatch.setattr(tts, "_qwen_backend", lambda: "mlx")
    monkeypatch.setattr(tts, "_phonon_file", lambda repo, name: None)
    assert "phonon" not in tts.available()


def test_narration_lines_carry_each_beats_delivery(monkeypatch):
    from types import SimpleNamespace as NS

    from engram import narration

    beat = lambda text, how: NS(narration=text, say="", delivery=how)
    lesson = NS(id="x", youtube=False, visualize=[], video=NS(scenes=[NS(beats=[beat("Look.", "hook"), beat("Fine.", ""), beat("Look.", "grave")])]))
    assert narration.directed_lines(lesson) == [("Look.", "hook"), ("Look.", "grave"), ("Fine.", "")]
