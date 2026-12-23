"""ElevenLabs requests: v4 gets only what it takes, each line comes with the lines around it, and a refusal
falls back instead of stopping the voice. No request here reaches ElevenLabs."""

import base64
import io
import json
import urllib.error
from types import SimpleNamespace

import pytest

from engram import tts


@pytest.fixture
def eleven(monkeypatch, tmp_path):
    """A stand-in for the API: `answer(body)` returns None to read the line, or (status, detail) to refuse it."""
    api = SimpleNamespace(sent=[], answer=lambda body: None)

    def urlopen(req, timeout=0):
        body = json.loads(req.data)
        api.sent.append(body)
        if no := api.answer(body):
            raise urllib.error.HTTPError(req.full_url, no[0], "no", {}, io.BytesIO(json.dumps({"detail": no[1]}).encode()))
        chars = list(body["text"])
        al = {"characters": chars, "character_start_times_seconds": [i / 10 for i in range(len(chars))],
              "character_end_times_seconds": [(i + 1) / 10 for i in range(len(chars))]}
        got = io.BytesIO(json.dumps({"audio_base64": base64.b64encode(b"mp3").decode(), "alignment": al}).encode())
        got.headers = {}
        return got

    monkeypatch.setattr(tts.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(tts, "CACHE", tmp_path)
    monkeypatch.setattr(tts, "available", lambda: ["elevenlabs", "browser"])
    monkeypatch.setattr(tts, "voice_options", lambda p: [])
    monkeypatch.setattr(tts, "_el_refused", set())
    monkeypatch.setattr(tts, "_el_formats", ["mp3_44100_192", "mp3_44100_128"])
    monkeypatch.setattr(tts, "settings", SimpleNamespace(elevenlabs_key="k", elevenlabs_model="eleven_v4", voices={"elevenlabs": {"female": "F", "male": "M"}}))
    for k in ("ELEVENLABS_STABILITY", "ELEVENLABS_SIMILARITY", "ELEVENLABS_STYLE", "ELEVENLABS_CHECK", "ELEVENLABS_DIRECTED"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ENGRAM_WARM_VOICE", "true")  # a Multilingual v2 experiment: v4 has no style to warm
    return api


def test_a_line_is_read_by_v4_as_part_of_the_lines_around_it(eleven):
    path, timing = tts.synthesize("It falls forever.", "elevenlabs", "male", around=("Here is a satellite.", "So why?"))
    body, = eleven.sent
    assert path.read_bytes() == b"mp3" and len(timing["starts"]) == 3
    assert body == {"text": "It falls forever.", "model_id": "eleven_v4", "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
                    "previous_text": "Here is a satellite.", "next_text": "So why?"}


def test_a_plan_without_v4_reads_with_the_steady_model(eleven):
    eleven.answer = lambda body: (403, "model eleven_v4 is not available on your plan") if body["model_id"] == "eleven_v4" else None
    path, _ = tts.synthesize("It falls.", "elevenlabs")
    assert [b["model_id"] for b in eleven.sent] == ["eleven_v4", "eleven_multilingual_v2"]
    assert "style" in eleven.sent[1]["voice_settings"]
    assert tts.synthesize("It falls.", "elevenlabs")[0] == path and len(eleven.sent) == 2  # found again, not recorded again
    tts.synthesize_passage(["It falls.", "It misses."], previous="Look.")
    assert eleven.sent[-1]["model_id"] == "eleven_multilingual_v2"


def test_a_model_that_wont_take_the_lines_around_reads_without_them(eleven):
    eleven.answer = lambda body: (400, "previous_text is not supported") if "previous_text" in body else None
    tts.synthesize("One.", "elevenlabs", around=("Zero.", "Two."))
    tts.synthesize("Two.", "elevenlabs", around=("One.", "Three."))
    assert [("previous_text" in b, b["model_id"]) for b in eleven.sent] == [(True, "eleven_v4"), (False, "eleven_v4"), (False, "eleven_v4")]


def test_a_retired_voice_says_so(eleven):
    eleven.answer = lambda body: (404, {"status": "voice_not_found", "message": "A voice with ID 'M' was not found for this model."})
    with pytest.raises(tts.TTSError, match="pick another in Settings"):
        tts.synthesize("It falls.", "elevenlabs", "male")
    assert len(eleven.sent) == 1


def test_running_out_of_credits_is_not_blamed_on_the_model(eleven):
    eleven.answer = lambda body: (401, {"status": "quota_exceeded", "message": "This request exceeds your quota."})
    with pytest.raises(tts.TTSError, match="quota"):
        tts.synthesize("It falls.", "elevenlabs")
    assert len(eleven.sent) == 1 and not tts._el_refused
