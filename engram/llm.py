"""Claude access through either the Anthropic API or the local Claude Code CLI.

`api` uses the Anthropic SDK and needs an API key (or an `ant auth login` profile).
`cli` shells out to `claude -p`, so it runs on whatever Claude subscription Claude Code is logged
into, with no API key. `auto` picks api when credentials are present, cli otherwise.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .config import settings


class LLMError(RuntimeError):
    pass


def _has_api_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config/anthropic").is_dir()


def backend_name() -> str:
    if settings.llm in ("api", "cli"):
        return settings.llm
    if _has_api_credentials():
        return "api"
    if shutil.which("claude"):
        return "cli"
    return "none"


def complete(system: str, prompt: str, *, effort: str | None = None, max_tokens: int = 64000) -> str:
    backend = backend_name()
    if backend == "api":
        return _complete_api(system, prompt, effort or settings.effort, max_tokens)
    if backend == "cli":
        return _complete_cli(system, prompt)
    raise LLMError("No Claude backend: set ANTHROPIC_API_KEY or install Claude Code (`claude`).")


def _complete_api(system: str, prompt: str, effort: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic()
    try:
        # Server-side fallback lets a refused request retry on another model instead of failing.
        with client.beta.messages.stream(
            model=settings.model,
            max_tokens=max_tokens,
            system=system,
            thinking={"type": "adaptive"},
            output_config={"effort": effort},
            messages=[{"role": "user", "content": prompt}],
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise LLMError(f"Anthropic API rejected the credentials: {e}") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Rate limited by the Anthropic API; try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Anthropic API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError(f"Could not reach the Anthropic API: {e}") from e

    if message.stop_reason == "refusal":
        raise LLMError("Claude declined to generate this lesson.")
    text = "".join(b.text for b in message.content if b.type == "text")
    if message.stop_reason == "max_tokens":
        raise LLMError("The lesson ran past the output limit; try a smaller section of the note.")
    return text


def _complete_cli(system: str, prompt: str) -> str:
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system]
    if settings.cli_model:
        cmd += ["--model", settings.cli_model]
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900, cwd=settings.data)
    except subprocess.TimeoutExpired as e:
        raise LLMError("Claude Code took longer than 15 minutes.") from e
    if proc.returncode != 0:
        raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout
    if out.get("is_error"):
        raise LLMError(f"Claude Code error: {out.get('result', '')[:500]}")
    return out.get("result", "")


def extract_json(text: str) -> dict:
    """Pull the outermost JSON object out of a reply that may carry prose or code fences."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start : end + 1])
