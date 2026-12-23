"""Launch the browser that renders the videos, installing it when it's missing.

Each Playwright release drives its own Chromium build, so updating the package leaves the old browser
behind and every launch fails ("Executable doesn't exist ... playwright install") until the matching
one is downloaded. launch() downloads it then, once, and goes on.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import threading

MISSING = re.compile(r"executable doesn't exist|playwright install(?!-deps)", re.I)
INSTALL = [sys.executable, "-m", "playwright", "install", "chromium"]
INSTALL_SECONDS = 600  # about 150 MB, so a slow connection still finishes
# the 3D stage needs a real graphics chip: headless Chromium otherwise draws WebGL on the CPU, ~10x slower
GPU = ["--enable-gpu", "--ignore-gpu-blocklist", *(["--use-angle=metal"] if sys.platform == "darwin" else [])]
_lock = threading.Lock()  # lessons render side by side: one of them installs, the rest wait for it


class BrowserError(RuntimeError):
    """The browser is missing and couldn't be installed: nothing about the video being rendered is
    wrong, so there's nothing in it to repair."""


def launch(pw, **kw):
    """pw.chromium.launch(**kw) (headless, args, ...), installing Playwright's Chromium first if it's
    missing. Raises BrowserError when the install fails."""
    try:
        return pw.chromium.launch(**kw)
    except Exception as e:
        # a browser the caller picked itself isn't one that Playwright's install would bring
        if not MISSING.search(str(e)) or kw.get("executable_path") or kw.get("channel"):
            raise
    with _lock:
        try:
            return pw.chromium.launch(**kw)  # another render may have installed it while this one waited
        except Exception as e:
            if not MISSING.search(str(e)):
                raise
        _install()
        try:
            return pw.chromium.launch(**kw)
        except Exception as e:
            if not MISSING.search(str(e)):
                raise
            raise BrowserError(f"The browser that renders videos is still missing after installing it. Run: {_command()}") from e


def _command() -> str:
    return " ".join(INSTALL)


def _install() -> None:
    print("[engram] Playwright's Chromium is missing (the package was updated): installing it", file=sys.stderr, flush=True)
    # its own process group: the install hands the download to a child process, which has to go too
    # when time runs out
    proc = subprocess.Popen(INSTALL, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", start_new_session=os.name != "nt")
    try:
        out, _ = proc.communicate(timeout=INSTALL_SECONDS)
    except BaseException as e:
        _kill(proc)
        if isinstance(e, subprocess.TimeoutExpired):
            raise BrowserError(f"Installing the browser that renders videos took longer than {INSTALL_SECONDS // 60} minutes. "
                               f"Check the connection, or run: {_command()}") from e
        raise
    if proc.returncode != 0:
        why = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip()), f"exit code {proc.returncode}")
        raise BrowserError(f"The browser that renders videos is missing and couldn't be installed ({why[:300]}). Run: {_command()}")


def _kill(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.communicate()
