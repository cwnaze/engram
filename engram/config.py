"""Settings, read from the environment and an optional .env file at the repo root."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VAULT = Path.home() / "Library/Mobile Documents/iCloud~md~obsidian/Documents/Notes"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


@dataclass(frozen=True)
class Settings:
    vault: Path
    data: Path
    host: str
    port: int
    # LLM
    llm: str  # auto | api | cli
    model: str
    effort: str
    cli_model: str
    # TTS
    tts: str  # auto | elevenlabs | kokoro | say | browser
    elevenlabs_key: str
    elevenlabs_voice: str
    elevenlabs_model: str
    kokoro_dir: Path
    kokoro_voice: str
    say_voice: str


def load() -> Settings:
    data = Path(_env("ENGRAM_DATA") or ROOT / "data").expanduser()
    return Settings(
        vault=Path(_env("ENGRAM_VAULT") or DEFAULT_VAULT).expanduser(),
        data=data,
        host=_env("ENGRAM_HOST", "127.0.0.1"),
        port=int(_env("ENGRAM_PORT", "8765")),
        llm=_env("ENGRAM_LLM", "auto"),
        model=_env("ENGRAM_MODEL", "claude-opus-5-5"),
        effort=_env("ENGRAM_EFFORT", "medium"),
        cli_model=_env("ENGRAM_CLI_MODEL", ""),
        tts=_env("ENGRAM_TTS", "auto"),
        elevenlabs_key=_env("ELEVENLABS_API_KEY"),
        # "George", one of ElevenLabs' default voices. Swap for any voice ID in your library.
        elevenlabs_voice=_env("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"),
        elevenlabs_model=_env("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
        kokoro_dir=Path(_env("KOKORO_DIR") or data / "models").expanduser(),
        kokoro_voice=_env("KOKORO_VOICE", "af_heart"),
        say_voice=_env("SAY_VOICE", "Samantha"),
    )


settings = load()
