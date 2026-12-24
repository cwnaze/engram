import numpy as np

from engram import music

RATE = 24000


def test_a_video_has_music_only_where_no_one_is_speaking():
    """Silent under the voice, silent in a breath between sentences, up in a longer quiet (a check's
    thinking time, the end), and already gone when the voice comes back."""
    lines = [{"start": 1.0, "duration": 3.0}, {"start": 4.5, "duration": 3.0}, {"start": 17.0, "duration": 2.0}, {"start": 22.8, "duration": 1.0}]
    g = music.envelope(36 * RATE, RATE, lines)
    at = lambda s: float(g[int(s * RATE)])
    for t in (2.0, 4.2, 6.0, 17.5, 18.9, 21.0):  # under the voice, in a breath (4-4.5), and in a pause too short to come and go in (19-22.8)
        assert at(t) == 0
    assert abs(at(12.0) - music.GAP) < 1e-6  # the 9.5 s quiet: up, at its level
    assert at(16.99) < 0.001  # gone as the voice starts again
    assert abs(at(28.0) - music.GAP) < 1e-6  # after the last line
    step = np.abs(np.diff(g[:: RATE // 10])).max()
    assert step < music.GAP * 0.1  # it never jumps: under a tenth of the way in any tenth of a second
    assert at(35.99) < 0.001  # eased out at the end
    assert music.GAP <= 0.2  # well under the voice even with nothing to compete with


def test_a_short_has_a_steady_quiet_bed():
    lines = [{"start": 1.0, "duration": 3.0}, {"start": 8.0, "duration": 3.0}]
    g = music.envelope(20 * RATE, RATE, lines, short=True)
    for t in (3.5, 6.0, 9.0, 12.0):  # the same under the voice and between lines (past the fade-in)
        assert abs(float(g[int(t * RATE)]) - music.SHORT) < 1e-6
    assert music.SHORT < music.GAP  # under the voice it's quieter than a video's music in a pause


def test_every_track_is_shipped_with_its_source():
    tracks = music.tracks()
    assert len(tracks) >= 2
    sources = (music.DIR / "SOURCES.md").read_text(encoding="utf-8")
    assert all(f"`{t.name}`" in sources for t in tracks) and "CC0" in sources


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
    out = music.bed("x", 35 * RATE, RATE, [], lambda p, tempo: tone, short=True)
    assert len(out) == 35 * RATE
    # music all the way through (between the fades), no silent gap where it loops
    mid = out[3 * RATE : 31 * RATE].reshape(-1, RATE // 10)
    # (levelled to TARGET_RMS, a sine peaks at TARGET_RMS * sqrt 2; at SHORT, in every tenth of a second)
    assert np.abs(mid).max(axis=1).min() > 0.9 * music.TARGET_RMS * 2 ** 0.5 * music.SHORT


def test_credit_line_comes_from_credits_json(tmp_path, monkeypatch):
    monkeypatch.setattr(music, "DIR", tmp_path)
    (tmp_path / "silken-notes.mp3").write_bytes(b"x")
    assert music.credit(tmp_path / "silken-notes.mp3") == ""
    (tmp_path / "credits.json").write_text('{"silken-notes.mp3": "Silken Notes by Sascha Ende (ende.app), CC BY 4.0"}')
    assert music.credit(tmp_path / "silken-notes.mp3").startswith("Silken Notes by Sascha Ende")


def test_shorts_get_music_unless_turned_off_and_videos_only_if_turned_on():
    from engram.export import music_on

    assert music_on(True) and not music_on(False)
    assert not music_on(True, music_shorts=False) and music_on(False, music=True)
    assert music_on(True, music=False)  # a video's choice doesn't reach the shorts
