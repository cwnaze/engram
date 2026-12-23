import pytest


@pytest.fixture(autouse=True)
def stock_voices(monkeypatch):
    """Tests see the stock voice defaults, not the ones a local .env picks (VOICESTUDIO_VOICE_MALE …)."""
    from engram.config import settings

    for provider, stock in {"voicestudio": {"female": "default", "male": "default"},
                            "qwen": {"female": "serena", "male": "ryan"}}.items():
        monkeypatch.setitem(settings.voices, provider, stock)


@pytest.fixture(autouse=True)
def scratch_files(tmp_path, monkeypatch):
    """What making a lesson leaves behind (errors, drafts, storyboards) goes to the test's own folder,
    never the app's data."""
    from engram import lessons, video

    monkeypatch.setattr(lessons, "ERRORS", tmp_path / "errors.jsonl")
    monkeypatch.setattr(lessons, "DRAFTS", tmp_path / "lesson-drafts")
    monkeypatch.setattr(video, "FILM", tmp_path / "film")
