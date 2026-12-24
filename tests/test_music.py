import numpy as np

from engram import music

RATE = 24000


def test_a_video_has_one_quiet_bed_that_swells_in_a_long_quiet():
    """The same under the voice, in a breath and in a short pause; up a little in a long quiet (a
    check's thinking time), settled when the voice comes back, and never a jump."""
    lines = [{"start": 1.0, "duration": 6.0}, {"start": 7.5, "duration": 3.0}, {"start": 20.0, "duration": 2.0}, {"start": 25.8, "duration": 9.0}]
    g = music.envelope(41 * RATE, RATE, lines)
    at = lambda s: float(g[int(s * RATE)])
    for t in (4.0, 7.2, 9.0, 20.1, 21.9, 24.0, 30.0):
        assert abs(at(t) - music.UNDER) < 1e-4
    assert abs(at(15.0) - music.GAP) < 1e-4  # the 9.5 s quiet
    assert at(0) < 0.001 and at(40.99) < 0.001  # eased in and out
    assert np.abs(np.diff(g[:: RATE // 10])).max() < music.GAP * 0.1  # under a tenth of the way in any tenth of a second
    assert music.UNDER < music.SHORT < music.GAP <= 0.2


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
    assert all(f"`{t.name}`" in sources for t in tracks)
    assert all(music.credit(t) for t in tracks)  # they're free on the condition that they're credited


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


def test_the_description_credits_the_track_once():
    from engram.export import _music_credit

    one = _music_credit("What it teaches\n\nMade with Engram\n", "A by B")
    assert one == "What it teaches\n\nMade with Engram\n\nMusic: A by B\n"
    assert _music_credit(one, "C by D") == one.replace("A by B", "C by D")  # another track: its credit instead
    assert "Music" not in _music_credit(one, "")
    assert _music_credit("About\n\n#shorts\n", "A by B") == "About\n\nMusic: A by B\n\n#shorts\n"


def test_a_track_that_fades_out_loops_without_a_hole(tmp_path, monkeypatch):
    """Its silent start and its fade out are skipped, so the music never drops away mid-video."""
    monkeypatch.setattr(music, "DIR", tmp_path)
    (tmp_path / "loop.wav").write_bytes(b"x")
    noise = np.random.default_rng(1).normal(0, 0.1, 30 * RATE).astype(np.float32)
    noise[: 2 * RATE] = 0
    noise[20 * RATE :] *= np.linspace(1, 0, 10 * RATE, dtype=np.float32) ** 3
    out = music.bed("x", 100 * RATE, RATE, [], lambda p, tempo: noise, short=True)[4 * RATE : 94 * RATE]
    level = np.sqrt(np.mean(out.reshape(-1, RATE) ** 2, axis=1))
    assert level.min() > 0.45 * np.median(level)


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

    assert music_on(True) and music_on(False)
    assert not music_on(True, music_shorts=False) and not music_on(False, music=False)
    assert music_on(True, music=False)  # a video's choice doesn't reach the shorts
