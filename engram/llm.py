"""Claude access through either the Anthropic API or the local Claude Code CLI.

`api` uses the Anthropic SDK and needs an API key (or an `ant auth login` profile).
`cli` shells out to `claude -p`, so it runs on whatever Claude subscription Claude Code is logged
into, with no API key. `auto` picks api when credentials are present, cli otherwise.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from .config import settings


class LLMError(RuntimeError):
    pass


def model_for(tier: str | None) -> str | None:
    """The model for a tier: "bulk" and "light" have their own; "plan" (and None) is the default."""
    return {"bulk": settings.model_bulk, "light": settings.model_light}.get(tier or "") or None


# What each call cost, so a video's spend is a number, not a guess: one JSON line per call in
# data/usage.jsonl, tagged with what it was for (set by the job running it).
USAGE = settings.data / "usage.jsonl"
_tag = threading.local()


@contextmanager
def usage_tag(tag: str):
    prev = getattr(_tag, "v", "")
    _tag.v = tag
    try:
        yield
    finally:
        _tag.v = prev


_spent: dict[str, float] = {}  # tag -> API-equivalent dollars so far this run


def spent(tag: str | None = None) -> float:
    """What calls under a tag (default: the current one) have cost so far."""
    return _spent.get(getattr(_tag, "v", "") if tag is None else tag, 0.0)


def reset_spent(tag: str) -> None:
    _spent.pop(tag, None)


def _log_usage(model: str, usage: dict, cost) -> None:
    t = getattr(_tag, "v", "")
    _spent[t] = _spent.get(t, 0.0) + (cost or 0)
    try:
        rec = {"at": datetime.now().isoformat(timespec="seconds"), "tag": getattr(_tag, "v", ""), "model": model,
               "in": usage.get("input_tokens", 0), "cache_read": usage.get("cache_read_input_tokens", 0),
               "cache_write": usage.get("cache_creation_input_tokens", 0), "out": usage.get("output_tokens", 0),
               "cost": cost}
        USAGE.parent.mkdir(parents=True, exist_ok=True)
        with USAGE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


class LimitError(LLMError):
    """The Claude subscription hit its usage limit. `reset` is when it lifts (None if the
    message didn't say); work saved so far should be kept and resumed then."""

    def __init__(self, message: str, reset: datetime | None = None):
        super().__init__(message)
        self.reset = reset


LIMIT = re.compile(r"(usage|session|weekly|5-hour|rate)[ -]limit|limit reached|hit your( \w+)? limit|out of (extra )?usage", re.I)


def limit_reset(text: str, now: datetime | None = None) -> datetime | None:
    """When a limit message says the limit lifts: "…|1732482000" or "resets 6pm" / "resets 6:30 PM"
    / "resets Nov 25, 6pm" (local time; a clock time already past means tomorrow)."""
    now = now or datetime.now().astimezone()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return datetime.fromtimestamp(int(m.group(1))).astimezone()
    m = re.search(r"resets?\s+(?:at\s+)?(?:([A-Z][a-z]{2})\s+(\d{1,2}),?\s+(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)", text, re.I)
    if not m:
        return None
    hour = int(m.group(3)) % 12 + (12 if m.group(5).lower() == "pm" else 0)
    at = now.replace(hour=hour, minute=int(m.group(4) or 0), second=0, microsecond=0)
    if m.group(1):
        try:
            month = datetime.strptime(m.group(1), "%b").month
        except ValueError:
            month = now.month
        at = at.replace(month=month, day=int(m.group(2)))
        if at < now - timedelta(days=1):
            at = at.replace(year=at.year + 1)
    elif at <= now:
        at += timedelta(days=1)
    return at


def _check_limit(text: str) -> None:
    if text and LIMIT.search(text):
        raise LimitError(f"Claude usage limit reached: {text.strip()[:200]}", limit_reset(text))


def _run_awake(cmd: list[str], stdin: str, timeout: int) -> subprocess.CompletedProcess:
    """Run a command with the Mac kept awake until it exits (`caffeinate -w` follows its pid), so
    a long Claude call isn't cut off by idle sleep. The screen can still turn off."""
    # long storyboard batches need room: let Claude Code write up to 64k tokens in one reply
    env = {**os.environ, "CLAUDE_CODE_MAX_OUTPUT_TOKENS": os.environ.get("CLAUDE_CODE_MAX_OUTPUT_TOKENS", "64000")}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", cwd=settings.data, env=env)
    awake = None
    if shutil.which("caffeinate"):
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    finally:
        if awake:
            awake.terminate()
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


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


def complete(system: str, prompt: str, *, effort: str | None = None, max_tokens: int = 64000, tier: str | None = None) -> str:
    backend = backend_name()
    model = model_for(tier)
    if backend == "api":
        return _complete_api(system, prompt, effort or settings.effort, max_tokens, model)
    if backend == "cli":
        return _complete_cli(system, prompt, effort, model)
    raise LLMError("No Claude backend: set ANTHROPIC_API_KEY or install Claude Code (`claude`).")


def _complete_api(system: str, prompt: str, effort: str, max_tokens: int, model: str | None = None) -> str:
    import anthropic

    client = anthropic.Anthropic()
    try:
        # Server-side fallback lets a refused request retry on another model instead of failing.
        with client.beta.messages.stream(
            model=model or settings.model,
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
    _log_usage(model or settings.model, getattr(message.usage, "model_dump", lambda: {})(), None)
    text = "".join(b.text for b in message.content if b.type == "text")
    if message.stop_reason == "max_tokens":
        raise LLMError("The lesson ran past the output limit; try a smaller section of the note.")
    return text


# A bare call: no tools, no MCP servers, no user/project settings or CLAUDE.md. Without these a
# plain `claude -p` carries ~18k tokens of tool definitions, connectors and memory on every call
# (measured: $0.084 vs $0.0016 for a one-word reply). `--bare` would also do it but skips OAuth,
# so it can't run on a subscription.
LEAN = ["--strict-mcp-config", "--setting-sources", ""]


def _cli_cmd(system: str, effort: str | None, tools: str = "", model: str | None = None) -> list[str]:
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system,
           "--tools", tools, *LEAN]
    if effort:
        cmd += ["--effort", effort]
    if model or settings.cli_model:
        cmd += ["--model", model or settings.cli_model]
    return cmd


def _cli_usage(out: dict, model: str | None) -> None:
    _log_usage(model or settings.cli_model or "default", out.get("usage") or {}, out.get("total_cost_usd"))


def _complete_cli(system: str, prompt: str, effort: str | None = None, model: str | None = None) -> str:
    cmd = _cli_cmd(system, effort or settings.effort, model=model)
    try:
        proc = _run_awake(cmd, prompt, timeout=900)
    except subprocess.TimeoutExpired as e:
        raise LLMError("Claude Code took longer than 15 minutes.") from e
    if proc.returncode != 0:
        _check_limit(proc.stdout + proc.stderr)
        raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout
    _cli_usage(out, model)
    if out.get("is_error"):
        _check_limit(str(out.get("result", "")))
        raise LLMError(f"Claude Code error: {out.get('result', '')[:500]}")
    return out.get("result", "")


# LaTeX commands whose first letter is also a JSON escape (\t, \n, \b, \f, \r, \u): written with a
# single backslash they parse as a tab or newline and silently mangle the math (\theta -> tab+"heta"),
# so inside strings these are always kept as LaTeX
_TEX = ("theta|times|text|textbf|tau|to|top|tilde|tan|tanh|triangle|therefore|nabla|neq|ne|not|nu|newline|ni|nleq|ngeq|"
        "beta|bar|begin|bmatrix|boldsymbol|big|Big|bigg|binom|bot|bullet|frac|forall|flat|rho|right|rangle|rightarrow|"
        "rVert|rvert|uparrow|underline|underbrace|upsilon|cup|cap|cdot|cdots|ldots|left|lambda|langle|leq|le|lVert|lvert|"
        "mathbf|mathbb|mathrm|mid|mu|operatorname|pm|perp|pi|phi|psi|partial|quad|qquad|sqrt|sum|sigma|sin|cos|"
        "vec|vdots|ddots|varepsilon|epsilon|in|infty|int|det|dim|hat|widehat|alpha|gamma|delta|Delta|omega|Omega|end|"
        "approx|ge|geq|dots|dfrac|tfrac|ker|lim|log|ln|max|min|mapsto|implies|iff|equiv|sim|circ|prime|ell|emptyset|subset|subseteq")
_TEX_RX = re.compile(r'(?<!\\)\\(?=(?:' + _TEX + r')(?![A-Za-z]))')


def _tex_safe(raw: str) -> str:
    """Inside JSON strings, double the backslash of every LaTeX command (\theta -> \\theta)."""
    out, i, n, in_str = [], 0, len(raw), False
    while i < n:
        c = raw[i]
        if in_str and c == "\\":
            if _TEX_RX.match(raw, i) and not (i + 1 < n and raw[i + 1] == "\\"):
                out.append("\\\\"); i += 1; continue
            out.append(raw[i : i + 2]); i += 2; continue
        if c == '"':
            in_str = not in_str
        out.append(c); i += 1
    return "".join(out)


def _repair_json(s: str) -> str:
    """The near-misses models write in long JSON: numbers without a leading zero (-.4, .5), stray
    backslashes that aren't JSON escapes, trailing commas, and bare word values ("size": S). Fixed
    outside strings only where it can't change a valid value."""
    out, i, n, in_str = [], 0, len(s), False
    while i < n:
        c = s[i]
        if in_str:
            if c == "\\":
                nxt = s[i + 1] if i + 1 < n else ""
                if nxt in '"\\/bfnrtu':
                    out.append(s[i : i + 2]); i += 2; continue
                out.append("\\\\"); i += 1; continue  # a stray backslash: keep it literally
            if c == '"':
                in_str = False
            out.append(c); i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if c == "." and i + 1 < n and s[i + 1].isdigit() and (not out or not out[-1][-1:].isdigit()):
            out.append("0."); i += 1; continue  # .5 / -.4 -> 0.5 / -0.4
        if c == ",":
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "]}":
                i += 1; continue  # trailing comma
        if (c.isalpha() or c == "_") and not (out and out[-1][-1:].isalnum()):  # not the e in 1e5
            j = i
            while j < n and (s[j].isalnum() or s[j] == "_"):
                j += 1
            word = s[i:j]
            if word not in ("true", "false", "null"):
                out.append(f'"{word}"'); i = j; continue  # "size": S -> "size": "S"
        out.append(c); i += 1
    return "".join(out)


def extract_json(text: str) -> dict:
    """Pull the outermost JSON object out of a reply that may carry prose or code fences, repairing
    the usual near-misses when it doesn't parse as written."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    raw = _tex_safe(text[start : end + 1])
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return json.loads(_repair_json(raw))
        except json.JSONDecodeError as e:
            err = e
    # more than one object: a reply that broke off and started over ("Wait, corrected output:")
    # means the last one that parses
    for a, b in reversed(_top_objects(text)):
        piece = _tex_safe(text[a:b])
        for attempt in (piece, _repair_json(piece)):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError:
                continue
    raise err


def _top_objects(text: str) -> list[tuple[int, int]]:
    """The spans of the reply's top-level {...} objects (braces inside strings don't count)."""
    spans, depth, start, in_str, esc = [], 0, -1, False, False
    for i, c in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"' and depth:
            in_str = True
        elif c == "{":
            if not depth:
                start = i
            depth += 1
        elif c == "}" and depth:
            depth -= 1
            if not depth:
                spans.append((start, i + 1))
    return spans


def complete_json_with_images(system: str, prompt: str, images: list[str], tier: str | None = "bulk") -> dict:
    """One JSON reply to a prompt that includes images (contact sheets). The API backend sends
    them inline; the Claude Code backend gets read-only access to their folder and reads them."""
    backend = backend_name()
    if backend == "api":
        import base64

        import anthropic

        content = []
        for path in images:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                         "data": base64.b64encode(Path(path).read_bytes()).decode()}})
        content.append({"type": "text", "text": prompt})
        client = anthropic.Anthropic()
        try:
            with client.beta.messages.stream(
                model=model_for(tier) or settings.model, max_tokens=16000, system=system, thinking={"type": "adaptive"},
                output_config={"effort": "medium"}, messages=[{"role": "user", "content": content}],
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            ) as stream:
                message = stream.get_final_message()
        except anthropic.APIError as e:
            raise LLMError(f"review failed: {e}") from e
        text = "".join(b.text for b in message.content if b.type == "text")
    elif backend == "cli":
        folders = sorted({str(Path(p).parent) for p in images})
        cmd = _cli_cmd(system, "low", tools="Read", model=model_for(tier))  # it reads the contact sheets, nothing else
        for f in folders:
            cmd += ["--add-dir", f]
        full = prompt + "\n\nRead every contact sheet image listed above with the Read tool before answering."
        try:
            proc = _run_awake(cmd, full, timeout=900)
        except subprocess.TimeoutExpired as e:
            raise LLMError("the visual review took longer than 15 minutes") from e
        if proc.returncode != 0:
            _check_limit(proc.stdout + proc.stderr)
            raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:300]}")
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            out = {"result": proc.stdout}
        _cli_usage(out, model_for(tier))
        if out.get("is_error"):
            _check_limit(str(out.get("result", "")))
        text = out.get("result", "")
    else:
        raise LLMError("no Claude backend")
    try:
        return extract_json(text)
    except (ValueError, json.JSONDecodeError) as e:
        raise LLMError(f"review reply wasn't JSON: {e}") from e
