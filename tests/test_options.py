import os

import pytest
from fastapi.testclient import TestClient

from engram import config, options


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """A scratch .env, with the real one's keys out of the environment and settings restored after."""
    path = tmp_path / ".env"
    path.write_text("# my keys\nENGRAM_JOBS=2\nSAY_VOICE_MALE=Eddy (English (US))\n", encoding="utf-8")
    for key in config.read_dotenv():
        if key not in config.SHELL_KEYS:
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(config, "ENV_FILE", path)
    monkeypatch.setattr(config, "_from_file", {})
    before = {k: getattr(config.settings, k) for k in config.settings.__dataclass_fields__}
    config.reload()
    yield path
    for key in config.read_dotenv(path):
        if key not in config.SHELL_KEYS:
            os.environ.pop(key, None)
    for k, v in before.items():
        object.__setattr__(config.settings, k, v)


def test_save_updates_in_place_and_applies(env_file):
    options.save({"ENGRAM_JOBS": "5", "ELEVENLABS_MODEL": "eleven_flash_v2_5"})
    text = env_file.read_text()
    assert text.startswith("# my keys\nENGRAM_JOBS=5\n")  # comment and order kept
    assert "SAY_VOICE_MALE=Eddy (English (US))" in text
    assert "ELEVENLABS_MODEL=eleven_flash_v2_5" in text
    assert config.settings.jobs == 5 and config.settings.elevenlabs_model == "eleven_flash_v2_5"
    assert oct(env_file.stat().st_mode & 0o777) == "0o600"


def test_empty_value_removes_key_so_default_applies(env_file):
    options.save({"ENGRAM_JOBS": ""})
    assert "ENGRAM_JOBS" not in env_file.read_text()
    assert config.settings.jobs == 3


def test_secrets_are_never_returned(env_file):
    options.save({"ELEVENLABS_API_KEY": "sk_abcdefghijklmnop1234"})
    field = next(f for s in options.describe()["sections"] for f in s["fields"] if f["key"] == "ELEVENLABS_API_KEY")
    assert field["value"] == "" and field["set"] and field["hint"] == "…1234"
    assert config.settings.elevenlabs_key == "sk_abcdefghijklmnop1234"


@pytest.mark.parametrize("key,value", [("ENGRAM_JOBS", "three"), ("ENGRAM_TTS", "siri"), ("ENGRAM_LLM", "cli,gpt"),
                                       ("ENGRAM_VIDEO_BUDGET", "lots"), ("ELEVENLABS_API_KEY", "a\nB=c"), ("NOT_A_SETTING", "x")])
def test_bad_values_are_refused_and_nothing_written(env_file, key, value):
    before = env_file.read_text()
    with pytest.raises(ValueError):
        options.save({key: value})
    assert env_file.read_text() == before


def test_endpoint_is_loopback_only(env_file):
    from engram.server import app

    assert TestClient(app).get("/api/settings").status_code == 200
    remote = TestClient(app, client=("192.168.1.20", 5000))
    assert remote.get("/api/settings").status_code == 403
    assert remote.post("/api/settings", json={"values": {"ENGRAM_JOBS": "9"}}).status_code == 403


def test_env_file_can_point_elsewhere(tmp_path):
    """A test run or second profile reads and writes its own settings file, never the real .env."""
    import subprocess
    import sys

    alt = tmp_path / "alt.env"
    alt.write_text("ENGRAM_JOBS=7\n", encoding="utf-8")
    code = ("from engram import config, options; print(config.ENV_FILE, config.settings.jobs); "
            "options.save({'ENGRAM_JOBS': '8'})")
    env = {k: v for k, v in os.environ.items() if k != "ENGRAM_JOBS"}
    out = subprocess.run([sys.executable, "-c", code], env={**env, "ENGRAM_ENV_FILE": str(alt)},
                         capture_output=True, text=True, cwd=config.ROOT, timeout=60)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == [str(alt), "7"]
    assert alt.read_text() == "ENGRAM_JOBS=8\n"
