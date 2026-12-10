import pytest


@pytest.fixture(autouse=True)
def stock_voices(monkeypatch):
    """Tests see the stock voice defaults, not the ones a local .env picks (VOICESTUDIO_VOICE_MALE …)."""
    from engram.config import settings

    for provider, stock in {"voicestudio": {"female": "default", "male": "default"},
                            "qwen": {"female": "serena", "male": "ryan"}}.items():
        monkeypatch.setitem(settings.voices, provider, stock)
