"""Settings, read from the environment and an optional .env file at the repo root."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# where an install that predates setup finds its vault (ENGRAM_VAULT overrides)
DEFAULT_VAULT = Path.home() / "Library/Mobile Documents/iCloud~md~obsidian/Documents/Notes"


# ENGRAM_ENV_FILE points engram at another settings file (a test run, a second profile), so the
# settings page can't write over the real one
ENV_FILE = Path(os.environ.get("ENGRAM_ENV_FILE") or ROOT / ".env").expanduser()
# set in the shell that started engram: these win over .env, so the settings page can't change them
SHELL_KEYS = frozenset(os.environ)


def read_dotenv(path: Path | None = None) -> dict[str, str]:
    path = path or ENV_FILE
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


_from_file: dict[str, str] = {}


def _apply_dotenv() -> None:
    """Put .env into the environment (under anything the shell set), dropping keys it no longer has."""
    global _from_file
    fresh = read_dotenv()
    for key in set(_from_file) - set(fresh) - SHELL_KEYS:
        os.environ.pop(key, None)
    for key, value in fresh.items():
        if key not in SHELL_KEYS:
            os.environ[key] = value
    _from_file = fresh


_apply_dotenv()


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


@dataclass(frozen=True)
class Settings:
    data: Path  # the vault itself is in the vault profile (engram/profile.py)
    host: str
    port: int
    # LLM
    # auto | api | cli | codex | agy | openai, or several in order ("cli,codex,agy"): when one hits
    # its usage limit, engram carries on with the next instead of waiting (engram/llm.py)
    llm: str
    # per step group ({"video", "repair", "writing", "checks"}): its own backend list, "" = use the
    # parent group's (repair -> video), then llm
    routes: dict
    model: str
    effort: str
    cli_model: str
    # three tiers, so the bulk of the writing doesn't run on the most expensive model: "plan" (the
    # video outline) uses cli_model/model; "bulk" (storyboards, repairs, questions) and "light"
    # (pronunciation, read-throughs, grading) use these
    model_bulk: str
    model_light: str
    model_video: str  # Claude model for outline/storyboard/visual review; "" = the tier's model
    # the other backends' models per tier ({"plan", "bulk", "light"}; "" = the tool's own default)
    codex_models: dict
    agy_models: dict
    # any OpenAI-compatible server: a local llama.cpp / LM Studio / Ollama, OpenRouter, Gemini's API
    openai_url: str
    openai_key: str
    openai_models: dict
    openai_vision: bool  # the model takes images (the video's visual review)
    video_budget: float  # API-equivalent dollars a video may spend before optional review and repair are skipped
    visual_review: bool  # a model also looks at contact sheets of the finished video (about doubles its cost)
    word_gap: int  # most spoken words a storyboard may go without something new on screen (each gap past it is a repair)
    jobs: int  # lessons generated at once when a plan is generated
    calendar_url: str  # the study calendar's private iCal address (a secret), for a calendar kept online
    # TTS
    tts: str  # auto | elevenlabs | voicestudio | phonon | qwen | kokoro | say | browser
    elevenlabs_key: str
    elevenlabs_model: str
    # VoiceStudio (separate local app): its OpenAI-compatible speech and transcription API
    voicestudio_url: str
    voicestudio_key: str
    voicestudio_model: str
    kokoro_dir: Path
    # provider -> {"female": voice, "male": voice}
    voices: dict


def _tiers(name: str, plan: str, bulk: str | None = None, light: str | None = None) -> dict:
    """ENGRAM_<NAME>_MODEL, _MODEL_BULK and _MODEL_LIGHT; bulk and light default to the plan model."""
    top = _env(f"ENGRAM_{name}_MODEL", plan)
    return {"plan": top, "bulk": _env(f"ENGRAM_{name}_MODEL_BULK", top if bulk is None else bulk),
            "light": _env(f"ENGRAM_{name}_MODEL_LIGHT", top if light is None else light)}


def load() -> Settings:
    data = Path(_env("ENGRAM_DATA") or ROOT / "data").expanduser()
    return Settings(
        data=data,
        host=_env("ENGRAM_HOST", "127.0.0.1"),
        port=int(_env("ENGRAM_PORT", "8765")),
        llm=_env("ENGRAM_LLM", "auto"),
        routes={g: _env(f"ENGRAM_LLM_{g.upper()}") for g in ("video", "repair", "writing", "checks")},
        model=_env("ENGRAM_MODEL", "claude-opus-5-5"),
        effort=_env("ENGRAM_EFFORT", "medium"),
        cli_model=_env("ENGRAM_CLI_MODEL", "claude-opus-5-5"),
        model_bulk=_env("ENGRAM_MODEL_BULK", "claude-sonnet-5-6"),
        model_light=_env("ENGRAM_MODEL_LIGHT", "claude-haiku-5-5"),
        model_video=_env("ENGRAM_MODEL_VIDEO"),
        codex_models=_tiers("CODEX", ""),
        agy_models=_tiers("AGY", "gemini-4-neon-high", "gemini-4-neon-medium", "gemini-4-hydrogen-medium"),
        openai_url=_env("ENGRAM_OPENAI_URL").rstrip("/"),
        openai_key=_env("ENGRAM_OPENAI_KEY"),
        openai_models=_tiers("OPENAI", ""),
        openai_vision=_env("ENGRAM_OPENAI_VISION").lower() in ("1", "true", "yes"),
        video_budget=float(_env("ENGRAM_VIDEO_BUDGET", "1.0")),
        visual_review=_env("ENGRAM_VISUAL_REVIEW", "0") in ("1", "true", "on"),
        word_gap=int(_env("ENGRAM_WORD_GAP", "22")),
        jobs=int(_env("ENGRAM_JOBS", "3")),
        calendar_url=_env("ENGRAM_CALENDAR_URL"),
        tts=_env("ENGRAM_TTS", "auto"),
        elevenlabs_key=_env("ELEVENLABS_API_KEY"),
        elevenlabs_model=_env("ELEVENLABS_MODEL", "eleven_v4"),
        voicestudio_url=_env("VOICESTUDIO_URL", "http://127.0.0.1:3900").rstrip("/"),
        voicestudio_key=_env("VOICESTUDIO_API_KEY"),
        # tts-1 is an alias for VoiceStudio's active engine; or name one (omnivoice, voxcpm2, ...)
        voicestudio_model=_env("VOICESTUDIO_MODEL", "tts-1"),
        kokoro_dir=Path(_env("KOKORO_DIR") or data / "models").expanduser(),
        voices={
            # ElevenLabs default voices "Sarah" and "George"; swap for any voice ID in your library.
            "elevenlabs": {"female": _env("ELEVENLABS_VOICE_FEMALE", "EXAVITQu4vr4xnSDxMaL"),
                           "male": _env("ELEVENLABS_VOICE_MALE") or _env("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb")},
            # "default" is the active engine's own voice; any voice-profile id or name from VoiceStudio works.
            "voicestudio": {"female": _env("VOICESTUDIO_VOICE_FEMALE", "default"),
                            "male": _env("VOICESTUDIO_VOICE_MALE", "default")},
            # Qwen3-TTS preset speakers (Ryan and Aiden are its native English ones), or "clone:<name>" for
            # a voice cloned from data/voices/<name>.wav (see tts.qwen_voices)
            "qwen": {"female": _env("QWEN_VOICE_FEMALE", "serena"), "male": _env("QWEN_VOICE_MALE", "ryan")},
            # Phonon voices by name (tts.PHONON_VOICES): the two whose pitch moved most in a test of ten
            "phonon": {"female": _env("PHONON_VOICE_FEMALE", "maeve"), "male": _env("PHONON_VOICE_MALE", "sterling")},
            # af_heart is Kokoro's top-graded voice (VOICES.md in hexgrad/Kokoro-82M); am_fenrir moved its
            # pitch more than am_michael and scored higher with a listening-score predictor
            "kokoro": {"female": _env("KOKORO_VOICE_FEMALE") or _env("KOKORO_VOICE", "af_heart"),
                       "male": _env("KOKORO_VOICE_MALE", "am_fenrir")},
            "say": {"female": _env("SAY_VOICE_FEMALE") or _env("SAY_VOICE", "Samantha"),
                    "male": _env("SAY_VOICE_MALE", "Eddy (English (US))")},
        },
    )


settings = load()


def reload() -> None:
    """Re-read .env and update `settings` in place, so every module that imported it sees the change.
    Paths, host and port are read into module constants at import, so those still need a restart."""
    _apply_dotenv()
    fresh = load()
    for name in fresh.__dataclass_fields__:
        object.__setattr__(settings, name, getattr(fresh, name))
