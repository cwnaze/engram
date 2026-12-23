import os
import sys
import threading
import time

import pytest

from engram import browser

GONE = ("BrowserType.launch: Executable doesn't exist at /x/chrome-headless-shell\nLooks like Playwright was just installed "
        "or updated.\nPlease run the following command to download new browsers:\n    playwright install")


class Chromium:
    """A stand-in for pw.chromium: launches once `installed`, and keeps what each launch was given."""

    def __init__(self, installed=False, error=GONE):
        self.installed, self.error, self.calls = installed, error, []
        self.chromium = self

    def launch(self, **kw):
        self.calls.append(kw)
        if not self.installed:
            raise RuntimeError(self.error)
        return "browser"


def test_an_installed_browser_just_launches_with_its_args(monkeypatch):
    monkeypatch.setattr(browser, "_install", lambda: pytest.fail("nothing is missing"))
    pw = Chromium(installed=True)
    assert browser.launch(pw, args=["--use-gl=swiftshader"], headless=True) == "browser"
    assert pw.calls == [{"args": ["--use-gl=swiftshader"], "headless": True}]


def test_a_missing_browser_is_installed_once_for_every_render_waiting(monkeypatch):
    pw, installs, got = Chromium(), [], []

    def install():
        installs.append(1)
        time.sleep(0.1)
        pw.installed = True

    monkeypatch.setattr(browser, "_install", install)
    runs = [threading.Thread(target=lambda: got.append(browser.launch(pw, args=["--a"]))) for _ in range(3)]
    [t.start() for t in runs]
    [t.join(5) for t in runs]
    assert got == ["browser"] * 3 and installs == [1]
    assert all(c == {"args": ["--a"]} for c in pw.calls)


def test_other_launch_failures_are_left_alone(monkeypatch):
    monkeypatch.setattr(browser, "_install", lambda: pytest.fail("an install can't fix this"))
    with pytest.raises(RuntimeError, match="crashed"):
        browser.launch(Chromium(error="Target crashed"))
    with pytest.raises(RuntimeError, match="missing dependencies"):
        browser.launch(Chromium(error="Host system is missing dependencies. Run: playwright install-deps"))
    with pytest.raises(RuntimeError, match="Executable"):  # the caller's own browser isn't Playwright's to install
        browser.launch(Chromium(), executable_path="/x/chrome")


def test_a_failed_install_says_so_plainly(monkeypatch):
    monkeypatch.setattr(browser, "INSTALL", [sys.executable, "-c", "print('Downloading'); print('getaddrinfo ENOTFOUND cdn'); raise SystemExit(1)"])
    with pytest.raises(browser.BrowserError, match="couldn't be installed .*ENOTFOUND cdn"):
        browser.launch(Chromium())
    monkeypatch.setattr(browser, "INSTALL", [sys.executable, "-c", "pass"])
    with pytest.raises(browser.BrowserError, match="still missing"):  # one try, not a loop
        browser.launch(Chromium())


@pytest.mark.skipif(os.name == "nt", reason="process groups")
def test_a_stuck_install_is_stopped_with_its_download(tmp_path, monkeypatch):
    pid = tmp_path / "pid"
    child = "import subprocess, sys, time; p = subprocess.Popen(['sleep', '30']); open(sys.argv[1], 'w').write(str(p.pid)); time.sleep(30)"
    monkeypatch.setattr(browser, "INSTALL", [sys.executable, "-c", child, str(pid)])
    monkeypatch.setattr(browser, "INSTALL_SECONDS", 1.5)
    with pytest.raises(browser.BrowserError, match="took longer"):
        browser.launch(Chromium())
    for _ in range(50):
        try:
            os.kill(int(pid.read_text()), 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("the download outlived the install")
