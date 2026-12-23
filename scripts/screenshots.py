"""The README's screenshots, from a made-up demo vault (never real notes or lessons).

    uv run python scripts/screenshots.py            # writes docs/images/*.png

Builds a vault, a lesson and a unit in a temporary folder, serves them on a spare port with no keys and no
model, and photographs the app in headless Chromium (`uv run playwright install chromium` once).
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"

HUBS = {
    "AST101": ("AST101 — Introduction to Astronomy", {
        "Unit 1 — Motion in the Sky": ["AST101 L1 — Why Orbits Work", "AST101 L2 — Kepler's Laws", "AST101 L3 — Tides", "AST101 L4 — Eclipses"],
        "Unit 2 — Light and Telescopes": ["AST101 L5 — What Light Carries", "AST101 L6 — How Telescopes See", "AST101 L7 — Reading a Spectrum"],
        "Unit 3 — The Lives of Stars": ["AST101 L8 — How Stars Form", "AST101 L9 — Main Sequence", "AST101 L10 — Supernovae"]}),
    "BIO110": ("BIO110 — Cell Biology", {
        "Unit 1 — Inside the Cell": ["BIO110 L1 — Membranes", "BIO110 L2 — Mitochondria", "BIO110 L3 — Protein Synthesis"]}),
}

SCRIPT = r'''
palette: c1=the satellite, c2=the pull of gravity, c3=the ground
== hook | set=space | Falling without landing
(hook) A [1]satellite is falling right now, and it has been falling for years.
1 shot low
1 add prop earth 960 560 model=globe size=420 color=c3 label="Earth"
1 add prop sat 1420 420 model=satellite size=230 color=c1 label="satellite"
(curious) So why hasn't it [1]landed?
1 focus sat
== concept | set=space | part=1 | Sideways beats down
wrong: There's no gravity up there, so nothing pulls it down.
(calm) Gravity still [1]pulls it, almost as hard as it pulls you. But it's also moving [2]sideways.
1 shot top
1 add prop e2 960 600 model=globe size=380 color=c3
1 add node s2 960 250 label=S r=44 color=c1
1 add arrow pull 960 300 960 400 label="gravity" color=c2
2 add arrow go 1010 250 1330 250 label="sideways" color=c1
(curious) If gravity vanished, where would it [1]go?
1 focus go
ask: Gravity switches off. Where does the satellite go? / Straight down / *Straight ahead, off into space / It stops
(reveal) Straight ahead. Gravity bends that line, and the [1]ground curves away just as fast.
1 payoff e2
check: Why does a satellite stay up? / *It moves sideways fast enough to keep missing the ground / There is no gravity in orbit / Its engine holds it up / why: Gravity pulls it the whole time. It falls around Earth because the ground curves away as fast as it drops.
again: What happens to a satellite that slows down a lot? / It drifts away / *It drops closer to the ground / Nothing changes / why: With less sideways speed, gravity bends its path further inward.
== recap | set=space | Falling around the world
(warm) An orbit is a fall that [1]keeps missing.
1 shot low
1 add prop e3 960 560 model=globe size=420 color=c3
1 add prop s3 1400 440 model=satellite size=160 color=c1
'''

GUIDED = [{"title": "Find the speed of a low orbit", "setup": "A satellite circles close to the ground, where gravity is 9.8 m/s². Earth's radius is about 6,400,000 m.",
           "steps": [
               {"instruction": "In a circle, gravity does one job: it bends the path.", "question": "Which acceleration keeps something moving in a circle of radius r at speed v?",
                "answer_type": "mcq", "choices": ["v²/r", "v·r", "r/v²"], "answer": "v²/r", "hints": ["A tighter circle needs more pull.", "A faster lap needs much more pull."],
                "explanation": "Circular motion needs an inward acceleration of v²/r."},
               {"instruction": "Gravity supplies all of it, so set the two equal: v²/r = g.", "question": "To the nearest thousand, what speed does that give, in m/s?",
                "answer_type": "numeric", "answer": "8000", "hints": ["v = √(g·r).", "√(9.8 × 6,400,000) is about 7,900."], "explanation": "√(9.8 × 6,400,000) ≈ 7,900 m/s, about 8,000."}]}]

PRACTICE = [
    {"id": "orbit-1", "type": "mcq", "prompt": "An astronaut floats inside the space station. Why?", "answer": "The astronaut and the station fall together",
     "choices": ["The astronaut and the station fall together", "There is no gravity that high", "The air holds them up"], "explanation": "Gravity up there is about 90% of what it is on the ground. Both are falling at the same rate."},
    {"id": "orbit-2", "type": "numeric", "prompt": "A low orbit is about 8 km/s. How many seconds does it take to cover 400 km?", "answer": "50", "explanation": "400 ÷ 8 = 50 seconds."},
    {"id": "orbit-3", "type": "short", "prompt": "In one sentence, what is an orbit?", "answer": "A fall that keeps missing the ground", "explanation": "Sideways speed carries it past the curve of the ground."}]


def build(home: Path) -> None:
    """The demo's vault and data folder. Imported here so ENGRAM_DATA is set first."""
    vault = home / "vault"
    vault.mkdir(parents=True)
    for code, (title, units) in HUBS.items():
        body = "\n\n".join(f"### {u}\n" + "\n".join(f"- [[{n}]]" for n in notes) for u, notes in units.items())
        (vault / f"{code}.md").write_text(f"---\ntype: hub\ncourse: {code}\n---\n# {title}\n\n{body}\n", encoding="utf-8")
        for n in (n for notes in units.values() for n in notes):
            (vault / f"{n}.md").write_text(f"---\ntype: lecture\ncourse: {code}\n---\n# {n}\n\nA demo note.\n", encoding="utf-8")

    data = Path(os.environ["ENGRAM_DATA"])
    data.mkdir(parents=True, exist_ok=True)
    (data / "vault.json").write_text(json.dumps({"vault": str(vault)}), encoding="utf-8")  # setup is done

    from engram import plans, script
    from engram.lessons import store
    from engram.schema import Lesson, Plan
    from engram.srs import srs

    first = HUBS["AST101"][1]["Unit 1 — Motion in the Sky"]
    made = []
    for i, note in enumerate(first[:3]):
        name = "Why satellites don't fall down" if i == 0 else note.split(" — ")[1]
        lesson = Lesson(id=f"demo-{i}", title=name, summary="You will be able to explain why an orbit is a fall that never lands.", source_note=note,
                        video=script.parse(SCRIPT), guided=GUIDED, practice=[{**c, "id": f"{c['id']}-{i}"} for c in PRACTICE])
        store.save(lesson)
        made.append(lesson)
    # the bundled demo lesson: its guided problems carry pictures
    store.save(Lesson.model_validate_json((ROOT / "examples" / "demo-heap-insertion.json").read_text(encoding="utf-8")))
    plan = plans.create(Plan.model_validate({
        "id": "ast101-unit-1", "title": "AST101 · Unit 1 — Motion in the Sky", "course": "ast101", "kind": "unit",
        "lessons": [{"note": n, "lesson_id": made[i].id if i < 3 else "", "status": "ready" if i < 3 else "pending"} for i, n in enumerate(first)],
        "sessions": [{"phase": "learn", "title": n, "minutes": 30, "lessons": [f"l{i + 1}"]} for i, n in enumerate(first)]}))
    for i, lesson in enumerate(made):
        srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice], due=datetime.now(timezone.utc) - timedelta(hours=1), plan_id=plan.id)
    with srs.db:
        now = datetime.now(timezone.utc).isoformat()
        srs.db.executemany("INSERT INTO progress VALUES (?, ?, ?)", [("demo-0", "visualize", now), *(("demo-1", p, now) for p in ("visualize", "guided", "practice"))])


SHOTS = [  # name, route, what to do first
    ("home", "#/", None), ("course", "#/note/AST101", None), ("video", "#/lesson/demo-0/visualize", "video"),
    ("guided", "#/lesson/demo-heap-insertion/guided", None), ("review", "#/review", None), ("learn", "#/learn", None),
]


def shoot(base: str) -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1.5, color_scheme="dark", reduced_motion="reduce")
            page = ctx.new_page()
            page.on("pageerror", lambda e: print("page error:", e))
            for name, route, act in SHOTS:
                page.goto("about:blank")
                page.goto(f"{base}/{route}")
                page.wait_for_timeout(2500)
                if act == "video":
                    page.keyboard.press("Space")
                    page.wait_for_timeout(3800)
                    page.keyboard.press("Space")
                    page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / f"{name}.png"))
                print("wrote", OUT / f"{name}.png")
        finally:
            browser.close()


def main() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="engram-demo-") as tmp:
        home = Path(tmp)
        (home / "empty.env").write_text("ENGRAM_TTS=browser\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_KEY", "_URL"))}
        env |= {"ENGRAM_DATA": str(home / "data"), "ENGRAM_VAULT": str(home / "vault"), "ENGRAM_ENV_FILE": str(home / "empty.env"), "ENGRAM_PORT": str(port), "PYTHONPATH": str(ROOT)}
        subprocess.run([sys.executable, __file__, "--build", tmp], env=env, check=True, timeout=60)
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "engram.server:app", "--port", str(port), "--log-level", "warning"], env=env, cwd=ROOT)
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs", timeout=1)
                    break
                except OSError:
                    time.sleep(0.5)
            shoot(f"http://127.0.0.1:{port}")
        finally:
            server.terminate()
            server.wait(10)


if __name__ == "__main__":
    build(Path(sys.argv[2])) if sys.argv[1:2] == ["--build"] else main()
