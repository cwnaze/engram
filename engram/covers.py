"""YouTube thumbnails, made as posters of their own instead of a frame of the video.

A thumbnail is mostly seen about 170 pixels wide, between a dozen others. A frame of a lesson is dark,
detailed and laid out for a full screen, so with words laid over it nobody could tell what it was. Here one
small call picks the ideas for a video and its shorts (a few words, one or two things to show), and
web/thumb.js draws them: a bright ground, big things, huge type, nothing overlapping.

A video gets three, each built on a different idea, for YouTube Studio's two experiments (A/B testing
and dynamic thumbnails). Both take up to three, on long videos only, and only in Studio: the API can't
start one. A short gets one.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path

from pydantic import ValidationError

from .direct import PROPS
from .lessons import _ask_json, store
from .schema import Cover, Lesson, Listing

SETS = 3  # thumbnails for a video: the most YouTube tests at once
GROUNDS = ("sun", "flame", "mint", "sky", "bone")  # thumb.js GROUNDS; a video's three never share one

SYSTEM = """\
You design YouTube thumbnails for short educational videos. Reply with one JSON object and nothing else:
{"covers": [{"id": str, "words": str, "hot": str, "art": [ART] or [ART, ART], "join": "vs" | "arrow" | ""}],
 "listing": {"titles": [str, str], "type": str, "system": str, "level": str, "exam": str}}

A thumbnail is seen the size of a postage stamp for under a second. It has one idea: something surprising,
a stark contrast, or a question the viewer wants settled. Someone who has never heard the topic's vocabulary
should feel the pull. The title sits right under it, so never repeat the title: the two work as a pair.

- words: 1 to 4 short words, 20 characters at most, or "" when the pictures say it alone. Plain and
  concrete ("Why so slow?", "Only 20 checks"), never the topic's name, no hype.
- hot: the one word (or two) of `words` to highlight, spelled the same. Can be "".
- art: ONE big thing, or TWO set against each other (join "vs" for rivals, "arrow" for before and after).
  Two only when the contrast is the idea, and then they must look different at a glance (never the same model
  twice): a snail's pace against a rocket, one person against a crowd. Each ART has a kind, and may have:
    tag: up to 9 characters under it, best when it's a number that makes the point ("17 min", "20").
    crossed: true to cross it out (the wrong idea).
  Kinds:
    {"kind": "prop", "model": M}  a solid 3D object, the strongest choice. M is one of: """ + PROPS + """
    {"kind": "blocks", "values": ["3", "8", "12"], "hot": [1]}  a row of cubes (3 or 4 is best, 6 at most) with a few characters
      on each; hot lists the ones that stand out (counted from 0)
    {"kind": "bars", "values": [2, 5, 9, 4], "hot": [2]}  2-8 solid columns, their heights the point
    {"kind": "curves", "curves": [{"y": "x^2", "tag": "n²"}, {"y": "x", "tag": "n"}]}  1-3 curves of x from
      0 to 10, the one that matters first
    {"kind": "text", "parts": [{"text": "3n²"}, {"text": "+ 5n", "cut": true}]}  1-3 pieces of huge type, for a
      formula of 8 characters at most in all (it has to be huge); cut strikes a piece out
    {"kind": "code", "lines": ["for i in n:", "  for j in n:"], "hot": [1]}  2-4 lines, 16 characters each at most
    {"kind": "draw", "draw": "tree 8(3(1,6),10)"}  a tree, or a graph as "graph a>b b>c c>a"; 7 nodes at most
- It has to make sense to someone who hasn't seen the video, from the words, the picture and the title alone. Names
  and details met only inside the video ("Smith?", "peak?") mean nothing to them. The words must be about the
  thing in the picture, read together in one glance.
- Say each thing once. A tag or a picture never repeats the words.
- It must be true to the video: only numbers and claims from its text, set up the way the video does. A
  thumbnail that promises something else loses the viewer in ten seconds.
- An id ending in #1, #2, #3 is the same video three times, to test against each other. #1 is the video's own opening,
  the situation or the surprise it starts on. Make them different ideas, not versions of one: a different picture kind, different words, a different reason to click (what's at
  stake, a puzzle to guess, a surprising result). At least two of the three show a solid object from the video's
  story, not a formula or a chart: someone new to the topic can't feel a formula.
- listing, about the long video (leave it out when no id ends in #1):
  titles: two other titles, to test against its own: what a viewer would search for or wonder, at most 70
    characters, plain, true, each a different angle.
  type: "Concept overview", or "Problem walkthrough" only when most of it is working problems, or "How-to",
    "Lecture", "Real life application", "Science experiment", "Tips".
  system: the country whose schooling it follows, only when its course code or text shows one ("United States"), else "".
  level: who it's for, in that country's words ("Undergraduate", "Grade 9"), else "".
  exam: the widely known exam or standard course it matches ("AP Computer Science A", "Calculus III"), never a
    college's own course code; "" when unsure.
Use American English. No emoji."""


def _gist(lesson: Lesson, limit: int) -> str:
    """What the video says, cut to its opening and its reveals: the facts a thumbnail may use."""
    beats = [(s, b) for s in lesson.video.scenes for b in s.beats] if lesson.video else []
    if lesson.short_of or len(beats) <= 8:
        picked = [b.narration for _, b in beats]
    else:
        picked = [b.narration for s, b in beats if s.kind == "hook" or b.delivery == "reveal" or any(a.get("do") == "payoff" for a in b.actions)]
    return " ".join(picked)[:limit]


def _wanted(lesson: Lesson) -> int:
    return 1 if lesson.short_of else SETS


def _known(model: str) -> bool:
    from .video import _model_ok

    return _model_ok(model)


def _read(raw: dict) -> Cover:
    """One reply's cover, tidied, or ValueError saying what's wrong with it."""
    try:
        cover = Cover.model_validate(raw)
    except ValidationError as e:
        raise ValueError(f"cover {raw.get('id')}: {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from e
    if len(cover.art) == 2 and cover.art[0].kind == "prop" and cover.art[0].model == cover.art[1].model:
        raise ValueError(f"cover {raw.get('id')}: both things are a {cover.art[0].model}; the two must look different")
    for a in cover.art:
        if a.kind == "prop" and not _known(a.model):
            raise ValueError(f"cover {raw.get('id')}: no model called {a.model!r}")
    if cover.hot and cover.hot.lower() not in cover.words.lower():
        cover.hot = ""
    return cover


def ideas(items: list[Lesson], again: bool = False, log=lambda m: None) -> None:
    """Fill in the covers of the lessons that have none (`again`: of all of them), in one call, and keep
    them on the lessons. A video also gets its listing: what Studio's Education
    fields ask, and two more titles to test."""
    todo = [l for l in items if l.video and (again or len(l.covers) < _wanted(l) or not (l.short_of or l.listing))]
    if not todo:
        return
    log("Thinking up the thumbnails")
    ids = [(l, k, f"v{i}#{k + 1}" if _wanted(l) > 1 else f"v{i}") for i, l in enumerate(todo) for k in range(_wanted(l))]
    rows = []
    for i, l in enumerate(todo):
        names = ", ".join(n for m, _, n in ids if m is l)
        rows.append(f"{names}: a {'vertical short' if l.short_of else 'long video'} titled {l.title!r}, from the note {l.source_note!r}\n  {_gist(l, 700 if l.short_of else 2400)}")
        if again and l.covers:
            rows.append(f"  Already tried, so think of something else: {json.dumps([[c.words, [a.model or a.kind for a in c.art]] for c in l.covers], ensure_ascii=False)}")

    def usable(data: dict) -> dict:
        got = {str(c.get("id")): _read(c) for c in data.get("covers") or [] if isinstance(c, dict)}
        if missing := [n for _, _, n in ids if n not in got]:
            raise ValueError(f"no cover for {', '.join(missing)}")
        try:
            listing = Listing.model_validate(data.get("listing") or {})
        except ValidationError as e:
            raise ValueError(f"listing: {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from e
        return {"covers": got, "listing": listing}

    data = _ask_json(SYSTEM, "\n\n".join(rows), effort="medium", tier="bulk", step="youtube", check=usable)
    for l in todo:
        mine = [data["covers"][n] for m, _, n in ids if m is l]
        # grounds differ within a video's three, and from one short to the next along the shelf
        start = int(hashlib.sha1((l.short_of or l.id).encode()).hexdigest(), 16) + (items.index(l) if l.short_of else 0)
        for k, c in enumerate(mine):
            c.ground = GROUNDS[(start + k) % len(GROUNDS)]
        l.covers = mine
        if not l.short_of:
            l.listing = data["listing"]
            l.listing.titles = [t.strip()[:100] for t in l.listing.titles if t.strip() and t != l.title][:SETS - 1]
        if fresh := store.get(l.id):
            fresh.covers, fresh.listing = l.covers, l.listing
            store.save(fresh, same_video=True)


def names(lesson: Lesson) -> list[str]:
    """The file names of a lesson's thumbnails. The first is the one it's uploaded with."""
    return ["thumbnail.jpg", "thumbnail-b.jpg", "thumbnail-c.jpg"][:max(1, len(lesson.covers))]


def draw(jobs: list[tuple[Cover, bool, Path]]) -> list[Path]:
    """Draw covers as JPEGs, all in one browser: (cover, vertical, where to put it). 1920x1080 for a video (YouTube
    drops a whole test to 480p if one is under 720p), 1080x1920 for a short."""
    from playwright.sync_api import sync_playwright

    from .browser import GPU, launch
    from .video import DRAFTS, _server_url

    token = uuid.uuid4().hex[:12]
    DRAFTS.mkdir(parents=True, exist_ok=True)
    draft = DRAFTS / f"{token}.json"
    draft.write_text(json.dumps({"covers": [c.model_dump(exclude_none=True) for c, _, _ in jobs], "vertical": [v for _, v, _ in jobs]}), encoding="utf-8")
    server = None
    try:
        base, server = _server_url(token)
        with sync_playwright() as pw:
            browser = launch(pw, args=GPU)
            try:
                for vertical in sorted({v for _, v, _ in jobs}):
                    size = {"width": 1080, "height": 1920} if vertical else {"width": 1280, "height": 720}
                    page = browser.new_page(viewport=size, device_scale_factor=1 if vertical else 1.5)
                    page.goto(f"{base}/thumb.html#{token}")
                    page.wait_for_function("window.__thumb?.ready || window.__thumbError", timeout=60000)
                    if err := page.evaluate("window.__thumbError"):
                        raise RuntimeError(f"the thumbnail page failed: {err[:300]}")
                    for i, (_, v, out) in enumerate(jobs):
                        if v != vertical:
                            continue
                        page.evaluate("(i) => __thumb.draw(i)", i)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(out), type="jpeg", quality=92)
                    page.close()
            finally:
                browser.close()
    finally:
        draft.unlink(missing_ok=True)
        if server is not None:
            server.should_exit = True
    return [out for _, _, out in jobs]


def make(items: list[Lesson], folder, again: bool = False, log=lambda m: None) -> dict[str, list[Path]]:
    """Every thumbnail of these lessons, drawn into folder(lesson): {lesson id: its files, the main one first}."""
    ideas(items, again, log)
    log("Drawing the thumbnails")
    jobs, out = [], {}
    for l in items:
        out[l.id] = [folder(l) / n for n in names(l)]
        jobs += [(c, l.video.format == "vertical", p) for c, p in zip(l.covers, out[l.id])]
    draw(jobs)
    return out


# ---------------------------------------------------------------- what's typed into YouTube Studio

TEX = {r"\times": "×", r"\cdot": "·", r"\le": "≤", r"\leq": "≤", r"\ge": "≥", r"\geq": "≥", r"\ne": "≠", r"\neq": "≠",
       r"\pi": "π", r"\theta": "θ", r"\infty": "∞", r"\log": "log", r"\Theta": "Θ", r"\Omega": "Ω", r"\,": " "}


def _plain(text: str) -> str:
    """A question as one line of ordinary text: its math without the LaTeX."""
    text = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    text = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", text)
    for a in sorted(TEX, key=len, reverse=True):
        text = text.replace(a, TEX[a])
    text = re.sub(r"\^\{?(\d+)\}?", lambda m: m[1].translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")), text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|left|right|operatorname)\b", "", text)
    return " ".join(re.sub(r"[${}*`]", "", text).split())


def problems(plan: dict) -> str:
    """Studio's Problems box: when each quick check's explanation starts, and its question, a line each. From an
    export's plan, which has the finished video's times."""
    from .export import _clock

    speed = plan.get("speed") or 1
    asked = sorted((c["reveal_at"] / speed, _plain(c.get("question") or "")) for c in (plan.get("checks") or {}).values() if c.get("reveal_at"))
    return "\n".join(f"{_clock(t)} {q}" for t, q in asked if q)


def details(lesson: Lesson) -> dict:
    """Everything a video's page and its upload checklist say about filling in YouTube Studio."""
    from .export import EXPORTS, _plan_path, _slug

    folder = EXPORTS / lesson.id
    try:
        plan = json.loads(_plan_path(folder / f"{_slug(lesson.title)}.mp4").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        plan = {}
    made = [n for n in names(lesson) if lesson.covers and (folder / n).is_file()]
    return {"thumbnails": [{"name": n, "url": f"/api/lessons/{lesson.id}/exports/{n}", "made": (folder / n).stat().st_mtime_ns} for n in made],
            "listing": lesson.listing.model_dump() if lesson.listing else None, "problems": "" if lesson.short_of else problems(plan)}


def checklist(lesson: Lesson, asked: str) -> list[str]:
    """The upload checklist's lines for the Education fields and the tests."""
    info = lesson.listing or Listing()
    lines = ["- AI use: Yes (the narrator's voice is generated)", "- Category: Education", f"- Type: {info.type}"]
    if asked:
        lines.append("- Problems: paste problems.txt, if Studio shows the box (it's for the Problem walkthrough type)")
    lines += [f"- {k}: {v}" for k, v in (("Academic system", info.system), ("Level", f"{info.level} (or the closest one listed)" if info.level else ""),
                                         ("Exam, course, or standard", f"search for \"{info.exam}\"; leave it empty if it isn't listed" if info.exam else "")) if v]
    if len(lesson.covers) > 1:
        lines += ["", "### Testing the thumbnails", "",
                  "In Studio on a computer: Thumbnail > Experiments. Upload thumbnail.jpg first, then thumbnail-b.jpg and thumbnail-c.jpg, and pick one:",
                  "- A/B testing: ends within two weeks and keeps the one that got the most watch time.",
                  "- Dynamic thumbnails: keeps running, and shows each viewer the one likeliest to keep them watching.",
                  "A video can run one of them at a time, and not while it's private. Shorts can't run either."]
        if info.titles:
            lines += ["Titles to test with them:", *(f"- {t}" for t in info.titles)]
    return lines
