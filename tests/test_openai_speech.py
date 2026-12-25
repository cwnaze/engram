"""The OpenAI-compatible speech endpoint (POST /v1/audio/speech): other apps on this computer read aloud with
engram's Kokoro. A stand-in voice is used here; no model is loaded."""

import io

import numpy as np
import pytest
import soundfile as sf

from engram import server, tts


@pytest.fixture
def kokoro(monkeypatch):
    class Kokoro:
        said = []

        def get_voices(self):
            return ["af_sky", "af_bella"]

        def get_voice_style(self, name):
            return np.full(3, {"af_bella": 3.0, "af_sky": 0.0}[name])

        def create(self, text, voice, speed, lang):
            self.said.append((text, voice, speed))
            return np.zeros(2400, dtype=np.float32), 24000

    k = Kokoro()
    k.said = []
    monkeypatch.setattr(tts, "available", lambda: ["kokoro", "browser"])
    monkeypatch.setattr(tts, "_load_kokoro", lambda: k)
    monkeypatch.setitem(tts.settings.voices, "kokoro", {"female": "af_sky", "male": "af_bella"})
    return k


def test_a_line_is_read_in_engrams_own_voice_or_the_one_asked_for(kokoro):
    audio, mime = tts.openai_speech(" Hello. ", "engram", 1.0, "wav")
    samples, rate = sf.read(io.BytesIO(audio))
    assert mime == "audio/wav" and rate == 24000 and len(samples) == 2400
    tts.openai_speech("Hello.", "af_bella", 9, "pcm")
    assert kokoro.said == [("Hello.", "af_sky", 1.0), ("Hello.", "af_bella", 2.0)]  # its speed is held to 0.5-2


def test_a_mix_blends_voices_by_weight(kokoro):
    tts.openai_speech("Hello.", "af_bella(2)+af_sky", 1.0, "pcm")
    assert kokoro.said[0][1] == pytest.approx([2.0, 2.0, 2.0])


@pytest.mark.parametrize("text, voice, fmt, why", [
    ("Hello.", "nobody", "wav", "no voice 'nobody'"), ("Hello.", "af_sky*2", "wav", "isn't a Kokoro voice"),
    ("Hello.", "", "midi", "response_format"), ("  ", "", "wav", "empty"),
])
def test_a_request_it_cant_read_says_why(kokoro, text, voice, fmt, why):
    with pytest.raises(server.HTTPException) as e:
        server.openai_speech(server.OpenAISpeech(input=text, voice=voice, response_format=fmt))
    assert e.value.status_code == 400 and why in e.value.detail


def test_without_kokoro_it_says_so(monkeypatch):
    monkeypatch.setattr(tts, "available", lambda: ["browser"])
    for call in (lambda: server.openai_speech(server.OpenAISpeech(input="Hello.")), server.openai_voices):
        with pytest.raises(server.HTTPException) as e:
            call()
        assert e.value.status_code == 503
