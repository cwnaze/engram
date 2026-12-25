"""The lesson player (web/video.js) in a real browser, with a stand-in voice: when it stops to ask, and how a
learner gets past a question. No server, no voice, nothing generated."""

import functools
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from engram import browser

WEB = Path(__file__).resolve().parent.parent / "web"

PAGE = """<!doctype html><html><head><script src="/vendor/gsap.min.js"></script><link rel="stylesheet" href="/app.css">
<link rel="stylesheet" href="/ui/ui.css"><link rel="stylesheet" href="/ui/player.css"></head><body><div id="root" style="width:900px"></div>
<script type="module">
import { runVideo } from "/video.js";
import { h, rich, shuffle } from "/util.js";
// a voice that says a line in 150 ms and stops where it is while paused
class Voice {
  constructor() { Object.assign(this, { rate: 5, volume: 1, muted: false, provider: "stub", paused: false, audio: null, deliveries: new Map(), contexts: new Map() }); }
  prepare() { return Promise.resolve(null); }
  prefetch() {} newRun() {} load() { return Promise.resolve(null); }
  speak(text) {
    this.stop(); window.said.push(text);
    return new Promise((done) => {
      let left = LINE;
      const t = setInterval(() => { if (!this.paused && (left -= 25) <= 0) end(); }, 25);
      const end = () => { clearInterval(t); this.end = null; done(); };
      this.end = end;
    });
  }
  pause() { this.paused = true; } resume() { this.paused = false; }
  stop() { this.paused = false; this.end?.(); }
}
window.said = [];
window.still_ = () => !gsap.globalTimeline.getChildren(false).some((t) => t.isActive()); // nothing is moving
window.open_ = (lesson, extra = {}) => {
  window.close_?.(); window.said = [];
  window.close_ = runVideo(lesson, document.getElementById("root"), { h, rich, shuffle, stripMd: String, narrator: new Voice(), markDone: () => { window.finished = true; },
    safeSet: () => {}, VOICE_NAMES: {}, savePosition: (beat) => { window.saved = beat; }, resume: null, ...extra });
};
window.ready = true;
</script></body></html>"""


def lesson(ask=None):
    """A hook, two concept scenes that each ask on their second line and answer on their third, and a recap."""
    dot = lambda i: [{"do": "add", "at": "Line", "obj": {"type": "node", "id": i, "x": 960, "y": 500, "label": i}}]
    def concept(n):
        return {"heading": f"Idea {n}", "kind": "concept", "misconception": "no", "beats": [
            {"narration": f"Line {n} sets up.", "teach": "t", "actions": dot(f"d{n}")},
            {"narration": f"Line {n} asks.", "teach": "t", "actions": [{"do": "focus", "at": "Line", "ids": [f"d{n}"]}],
             "predict": ask or {"prompt": f"What is {n}?", "choices": ["this", "that"], "answer": "that"}},
            {"narration": f"Line {n} answers.", "teach": "t", "actions": [{"do": "payoff", "at": "Line", "id": f"d{n}"}]}]}
    return {"id": "l", "title": "T", "summary": "s", "video": {"palette": {}, "scenes": [
        {"heading": "Hook", "kind": "hook", "beats": [{"narration": "Line zero.", "teach": "t", "actions": dot("d0")}]},
        concept(1), concept(2),
        {"heading": "Recap", "kind": "recap", "beats": [{"narration": "Line last.", "teach": "t", "actions": dot("d9")}]}]}}


ASKS_1, ASKS_2 = 2, 5  # the lines that ask, counted through the video


class Player:
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self, lesson=lesson(), **extra):
        self.page.evaluate("([l, x]) => open_(l, x)", [lesson, extra])

    def start(self):
        self.page.click(".stage-start")

    card = property(lambda self: self.page.locator(".stage-predict"))
    said = property(lambda self: self.page.evaluate("said"))

    def asked(self, n):
        self.page.wait_for_selector(f".stage-predict:has-text('What is {n}?')", timeout=10000)

    def press(self, name):
        self.page.click(f".controls [aria-label='{name}']")


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright

    quiet = type("Quiet", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None})
    site = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, directory=str(WEB)))
    threading.Thread(target=site.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{site.server_port}"
    try:
        with sync_playwright() as pw:
            try:
                b = browser.launch(pw, headless=True)
            except browser.BrowserError as e:
                pytest.skip(f"no browser to play in: {e}")
            p = b.new_page(viewport={"width": 1000, "height": 800})
            def serve(route):
                path = route.request.url.removeprefix(base)
                if path == "/play":
                    route.fulfill(content_type="text/html", body=PAGE.replace("LINE;", "150;"))
                elif path.startswith("/api/"):
                    route.fulfill(content_type="application/json", body=json.dumps([] if path.endswith("/notes") else {}))
                elif route.request.url.startswith(base):
                    route.continue_()
                else:
                    route.abort()  # fonts and KaTeX: not needed here
            p.route("**/*", serve)
            p.goto(base + "/play")
            p.wait_for_function("window.ready", timeout=10000)
            yield p
            b.close()
    finally:
        site.shutdown()


@pytest.fixture
def player(page):
    p = Player(page)
    yield p
    page.evaluate("close_?.(); close_ = null")
    assert p.errors == []


def test_no_way_of_skipping_ahead_passes_an_unanswered_question(player):
    p, page = player, player.page
    for skip in (lambda: page.click(".scrub-seg >> nth=3"), lambda: [p.press("Next") for _ in range(6)],
                 lambda: [page.keyboard.press("ArrowRight") for _ in range(6)]):
        p.open()
        p.start()
        skip()
        p.asked(1)
        assert "Line 1 answers." not in p.said
    # answered, the way is open as far as the next one
    page.click(".stage-predict .choice >> nth=0")
    p.card.wait_for(state="detached")
    page.click(".scrub-seg >> nth=3")
    p.asked(2)
    assert "Line 2 answers." not in p.said and "Line last." not in p.said


def test_next_on_an_open_question_leaves_it_open(player):
    p = player
    p.open()
    p.start()
    p.asked(1)
    p.press("Next")
    p.page.keyboard.press("ArrowRight")
    p.page.wait_for_timeout(300)
    assert p.card.count() == 1 and "Line 1 answers." not in p.said


def test_not_knowing_is_an_answer_and_the_answer_is_shown(player):
    p = player
    p.open()
    p.start()
    p.asked(1)
    assert "Skip" not in p.card.inner_text()
    p.page.click("text=I don't know yet")
    note = p.page.wait_for_selector(".guess-note", timeout=10000).inner_text()
    assert "Line 1 answers." in p.said and "that" in note and "null" not in note


def answered(p, ask, given):
    """What the learner is shown after typing `given`."""
    p.open(lesson(ask))
    p.start()
    p.asked(1)
    p.card.locator("input").fill(given)
    p.page.keyboard.press("Enter")
    return " ".join(p.page.wait_for_selector(".guess-note", timeout=10000).inner_text().split())


def test_a_typed_answer_is_marked_only_when_its_a_number(player):
    ask = lambda a: {"prompt": "What is 1? Or What is 2?", "choices": [], "answer": a}
    for want, given, shown in [("4", "four", "You said four Right"), ("4", "5", "You said 5 Not quite Answer 4"),
                               ("every block", "all of them", "You said all of them Answer every block"),
                               ("", "all of them", "You said all of them")]:  # the last: a lesson from before typed answers had one
        assert answered(player, ask(want), given) == shown


def test_the_card_says_to_work_it_out(player):
    p = player
    for ask in (None, {"prompt": "What is 1?", "choices": [], "answer": "4"}):
        p.open(lesson(ask))
        p.start()
        p.asked(1)
        assert "Work it out first" in p.card.inner_text()
        assert "guess" not in p.card.evaluate("(e) => e.innerText + [...e.querySelectorAll('*'), e].map((x) => x.ariaLabel + x.placeholder + x.title).join()").lower()
    p.page.click("text=I don't know yet")


@pytest.mark.parametrize("after", [False, True], ids=["during the line", "in the breath after it"])
def test_after_a_pause_the_line_that_asks_plays_again_then_asks(player, after):
    p, page = player, player.page
    for _ in range(4):  # the breath is short: a busy computer can miss it
        p.open(rate=1)
        page.evaluate("""(after) => { let gone = 0; const t = setInterval(() => {
            if (!said.includes("Line 1 asks.") || (after && !(++gone > 40 && still_()))) return;
            clearInterval(t); document.querySelector(".controls [aria-label=Pause]")?.click(); }, 5); }""", after)
        p.start()
        page.wait_for_selector(".controls [aria-label='Play']", timeout=10000)
        page.wait_for_timeout(300)
        if not p.card.count():
            break
    else:
        pytest.skip("the question always came up before the pause did")
    p.press("Play")
    p.asked(1)
    assert p.said.count("Line 1 asks.") == 2 and "Line 1 answers." not in p.said


def test_a_lesson_watched_to_the_end_is_free_to_roam(player):
    p, page = player, player.page
    p.open(watched=True)
    p.start()
    page.click(".scrub-seg >> nth=3")
    page.wait_for_function("said.includes('Line last.')", timeout=6000)
    assert p.card.count() == 0
    # and one just finished, without reopening it
    page.evaluate("finished = false")
    p.open()
    p.start()
    for n in (1, 2):
        p.asked(n)
        page.click("text=I don't know yet")
    page.wait_for_function("window.finished", timeout=12000)


def test_a_lesson_left_partway_isnt_sent_back_to_questions_met_last_time(player):
    p, page = player, player.page
    p.open(resume={"beat": ASKS_1 + 2, "checks": {}})
    p.start()
    page.click(".scrub-seg >> nth=3")
    p.asked(2)
    assert not any(x.startswith("Line 1") for x in p.said)


def test_a_youtube_preview_never_asks(player):
    p, page = player, player.page
    p.open(youtube={"reveals": {}, "hold": 1})
    p.start()
    page.click(".scrub-seg >> nth=3")
    page.wait_for_function("said.includes('Line last.')", timeout=6000)
    assert p.card.count() == 0
