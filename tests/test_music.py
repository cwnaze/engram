import numpy as np

from engram import music

RATE = 24000


def test_music_is_steady_and_quiet_through_the_video():
    lines = [{"start": 1.0, "duration": 3.0}, {"start": 4.5, "duration": 3.0}, {"start": 15.0, "duration": 2.0}]
    g = music.envelope(25 * RATE, RATE, lines)
    at = lambda s: float(g[int(s * RATE)])
    assert at(0.1) < 0.01  # easing in
    # the same level under the voice and in a silence: no ducking, no swells
    for t in (5.0, 6.0, 10.0, 16.0, 19.0):
        assert abs(at(t) - music.LEVEL) < 1e-6
    assert at(24.99) < 0.001  # eased out at the end
    assert music.LEVEL <= 0.05  # and quiet: well under the narration


def test_pick_is_the_same_for_a_lesson_and_matches_the_player(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "DIR", tmp_path)
    assert music.pick("any") is None
    for name in ("b.mp3", "a.mp3", "c.wav", "notes.txt", ".hidden.mp3"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in music.tracks()] == ["a.mp3", "b.mp3", "c.wav"]
    first = music.pick("big-o-notation")
    assert first == music.pick("big-o-notation")
    # web/video.js: sum of the id's UTF-8 bytes, modulo the number of tracks
    assert first.name == ["a.mp3", "b.mp3", "c.wav"][sum("big-o-notation".encode()) % 3]


def test_a_short_track_loops_to_fill_the_video(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "DIR", tmp_path)
    (tmp_path / "loop.wav").write_bytes(b"x")
    tone = (0.3 * np.sin(np.arange(10 * RATE) * 2 * np.pi * 220 / RATE)).astype(np.float32)
    out = music.bed("x", 35 * RATE, RATE, [], lambda p, tempo: tone)
    assert len(out) == 35 * RATE
    # music all the way through (between the fades), no silent gap where it loops
    mid = out[3 * RATE : 31 * RATE].reshape(-1, RATE // 10)
    # (levelled to TARGET_RMS, a sine peaks at TARGET_RMS * sqrt 2; at LEVEL, in every tenth of a second)
    assert np.abs(mid).max(axis=1).min() > 0.9 * music.TARGET_RMS * 2 ** 0.5 * music.LEVEL


def test_credit_line_comes_from_credits_json(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "DIR", tmp_path)
    (tmp_path / "silken-notes.mp3").write_bytes(b"x")
    assert music.credit(tmp_path / "silken-notes.mp3") == ""
    (tmp_path / "credits.json").write_text('{"silken-notes.mp3": "Silken Notes by Sascha Ende (ende.app), CC BY 4.0"}')
    assert music.credit(tmp_path / "silken-notes.mp3").startswith("Silken Notes by Sascha Ende")
