from engram import listen, tts

LINE = "The same search, on the same computer, can take thirty-one years, or thirty-one seconds."


def test_differences_catch_slips_and_ignore_how_a_recognizer_writes():
    assert listen.differences(LINE, "The same search on the same computer stunt can take thirty-one years or thirty-one seconds.") == ["+stunt"]
    assert listen.differences(LINE, "The same search on the same computer can take 31 years or 31 seconds.") == []
    assert listen.differences("Eigh reflects it, so eigh times x plus b.", "A reflects it, so a times x plus b.") == []
    assert listen.differences("Take ex-one in R-two, then Double-you.", "Take x1 in R2, then W.") == []
    assert listen.differences("boxes en. Here, en is eight", "boxes ean. Here, n is 8") == ["+ean"]


def test_a_bad_take_is_recorded_again_and_a_good_one_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_CHECK", "true")
    takes = iter(["stunt", "", "never"])
    calls = []

    def fake_record(text, voice, out, delivery=None):
        calls.append(out.name)
        out.write_text(next(takes))
        return {"starts": [0.0], "duration": 1.0}

    monkeypatch.setattr(tts, "_elevenlabs", fake_record)
    monkeypatch.setattr(listen, "check", lambda meant, audio: ["+stunt"] if audio.read_text() == "stunt" else [])
    out = tmp_path / "line.mp3"
    tts._elevenlabs_checked(LINE, "voice", out)
    assert len(calls) == 2 and out.read_text() == ""  # the second take was right: no third
    assert sorted(p.name for p in tmp_path.iterdir()) == ["line.mp3"]


def test_the_best_take_is_kept_when_none_is_right(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_CHECK", "true")
    takes = iter(["two slips", "one slip", "two slips again"])
    monkeypatch.setattr(tts, "_elevenlabs", lambda text, voice, out, delivery=None: out.write_text(next(takes)) and {"duration": 1.0})
    monkeypatch.setattr(listen, "check", lambda meant, audio: ["+a"] if audio.read_text() == "one slip" else ["+a", "+b"])
    out = tmp_path / "line.mp3"
    tts._elevenlabs_checked(LINE, "voice", out)
    assert out.read_text() == "one slip" and [p.name for p in tmp_path.iterdir()] == ["line.mp3"]


def test_listen_back_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_CHECK", "false")
    monkeypatch.setattr(tts, "_elevenlabs", lambda text, voice, out, delivery=None: out.write_text("x") and None)
    monkeypatch.setattr(listen, "check", lambda *a: (_ for _ in ()).throw(AssertionError("checked while off")))
    tts._elevenlabs_checked(LINE, "voice", tmp_path / "line.mp3")


def test_a_reported_line_is_logged_dropped_and_recorded_again(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(tts, "REPORTS", tmp_path / "voice-reports.jsonl")
    old, side = tmp_path / "line.mp3", tmp_path / "line.json"
    old.write_text("bad take"); side.write_text("{}")
    monkeypatch.setattr(tts, "_entry", lambda text, provider, gender, voice, delivery=None: ("v1", text, old, side))
    made = []
    monkeypatch.setattr(tts, "synthesize", lambda text, provider, gender, voice, delivery=None: made.append(old.exists()) or (old, None))
    tts.redo(LINE, "elevenlabs", caption=LINE, words=["computer,"], lesson="big-o")
    assert made == [False]  # the old take was gone before the new one was asked for
    report = json.loads((tmp_path / "voice-reports.jsonl").read_text())
    assert report["words"] == ["computer,"] and report["voice"] == "v1" and report["lesson"] == "big-o"


def test_retakes_are_off_unless_asked_for(tmp_path, monkeypatch):
    """Retakes cost credits on every false alarm (about one line in five), so they're opt-in."""
    monkeypatch.delenv("ELEVENLABS_CHECK", raising=False)
    calls = []
    monkeypatch.setattr(tts, "_elevenlabs", lambda text, voice, out, delivery=None: calls.append(1) or out.write_text("x") and None)
    monkeypatch.setattr(listen, "check", lambda *a: ["+stunt"])
    tts._elevenlabs_checked(LINE, "voice", tmp_path / "line.mp3")
    assert calls == [1]
