"""Vertical shorts (YouTube Shorts, Reels) made alongside a YouTube video, to promote it.

Each short teaches one sharp idea from the video's topic, written fresh for a phone feed (not a
clip of the long video): 30-45 seconds, a hook in the first two seconds, something new on screen
every second or two, one payoff, and a last line that opens a new question the full lesson answers.
What the rules lean on (practitioner guidance; YouTube publishes no thresholds):
- most viewers who leave a short leave in its first ~3 seconds, so the opening line and first
  frame carry it; no intro, title card or greeting
- an open question held until the payoff is what keeps people watching (a curiosity loop), and a
  payoff saved for the very end makes them sit through setup, so it lands around 60-85%
- the Shorts feed and long videos are ranked separately: what carries viewers to the long video is
  the short's Related Video link, and a short that wraps everything up gives no reason to tap it. So
  the short answers its own question in full, then its last line (the tease) opens the next one, which
  the long video really does answer, and says where; a caption points at the link

Each short is its own YouTube-only lesson (`short_of` the video it promotes), so preview, revise
and export work on it the same way as on the video.
"""

from __future__ import annotations

import json
import re

from . import direct, llm, script
from .lessons import Stopped, _ask_json, record_error, slug, store
from .schema import Lesson, Video
from .video import MINOR, _ask_script, make_video

COUNT = 6
# where the picture lives in the 1080x1920 frame: YouTube's buttons cover the right edge and its
# title and channel the bottom, and the engine's burned-in captions sit just above those
SAFE_X = (60, 900)
SAFE_Y = (170, 1400)
CAPTION_Y = 1440  # the burned-in caption line (web/captions.js)

ANGLES = {
    "surprise": "a counterintuitive result shown first, then why it's true",
    "mistake": "the wrong idea most people hold, shown so it looks right, then broken on screen",
    "puzzle": "a challenge the viewer can try (\"which of these...?\"), a beat to guess, then the answer",
    "picture": "the one visual that makes the idea click",
    "why": "the reason a rule works, built in one picture",
    "speedrun": "the core method start to finish on one example, fast",
    "real world": "where the idea shows up outside a classroom",
    "versus": "two things people mix up, side by side, and the one difference",
}

TEASE = """\
It opens one new question that this short leaves unanswered and the long video answers outright, then
  says the full lesson has it. 10-20 words, one or two sentences, said the way a friend would.
  - The question grows out of what the viewer just saw: the next thing they'd wonder, the case where it
    breaks, or what it costs. Name the actual thing ("So what happens when two names land on the same
    slot? The full lesson shows the fix."), never "want to know more?" or "there's a twist".
  - The short's own answer stays whole. Never hint that it was wrong or incomplete, or that part of it was held back.
  - Only promise what the long video's narration really says, and don't give its answer away.
  - Use only words the short has already explained, or everyday ones.
  - Word each short's differently: vary the question and how "the full lesson" comes in. No "click", "tap",
    "link", "subscribe", "like" or "follow"."""

PLAN_SYSTEM = f"""\
You plan {COUNT} YouTube Shorts (vertical, 30-45 seconds) that promote a long lesson video by teaching
one sharp idea each from the same topic. They are not clips of the long video: each is written
fresh for a phone feed and stands alone, so a viewer who never watches the long video still learns
something real, and one who wants more has a reason to.
Give each a different angle; use the {COUNT} that fit the material best, each at most once:
""" + "\n".join(f"- {k}: {v}" for k, v in ANGLES.items()) + """
Spread them across the lesson's ideas: no two on the same idea. Prefer the ideas with a surprise,
a tempting mistake, or a picture that makes them click. Never name or hint at a course, school,
instructor or exam.
For each short:
- angle: one of the angles above
- title: at most 55 characters, opens a curiosity gap honestly (the short answers it), no emoji,
  no clickbait words ("You've been multiplying matrices backwards")
- hook: the first spoken line, at most 10 words: a question, a bold claim, or the result before
  its reason. No greeting, no "in this video".
- idea: what it teaches, one sentence
- picture: the one visual that carries it, and how it moves
- payoff: the moment the answer lands on screen
- tease: the last spoken line. {TEASE}
- scene: the scene of the long video that covers this idea (1-based), for the viewer who wants more
- description: one or two plain sentences for the upload
Reply with one JSON object and nothing else:
{"shorts": [{"angle": str, "title": str, "hook": str, "idea": str, "picture": str, "payoff": str,
             "tease": str, "scene": int, "description": str}]}
Use American English.""".replace("{TEASE}", TEASE)

FRAME = f"""\
THE PICTURE
One vertical 1080x1920 frame (a phone held upright), one scene, one ground seen by one camera. Looking
straight down (shot top) it's a flat drawing board; tilt the camera and solid things stand on it. Going from
the thing to its diagram is one move the viewer can follow (become, cut, dive, trace, flatten).
Keep everything inside x {SAFE_X[0]}-{SAFE_X[1]}, y {SAFE_Y[0]}-{SAFE_Y[1]}, laid out evenly around (480, 760): the camera puts the
middle of what's there in the middle of the frame, above the captions burned in at y {CAPTION_Y}. The frame is narrow, so stack top to bottom. The engine list below was
written for a 1920x1080 frame; sizes and actions are the same.
- Big and bold: text and equations L or XL, nothing under M; props 300-560. One thing to look at at a time.
- At most three things in view; exit what's done. What the words say happens, happens on that word.
- Something changes every 1-2 seconds: an action every 3-6 words, on the word that names it.
- Labels are 1-4 words, never the narration (it's already captioned)."""

SHORT = """\
A SHORT, 30-45 seconds: 85-120 spoken words in 8-14 lines of 4-14 words. Exactly the plan's one idea,
carried by one picture that changes.
- Line 1 is the plan's hook (at most 10 words), and the picture moves on its first word. No greeting, no
  "in this video". It opens a question; hold the answer until the payoff.
- One payoff, 60-85% of the way through. After it, at most two lines: what it means, then the plan's tease,
  word for word, as the last line. The picture shows the thing the tease asks about, on the word that names it.
- mistake and puzzle: show the tempting wrong answer working before you break it.
- The last line also adds one caption pointing at the full lesson ("full lesson linked below"), at most 6
  words, low in the frame. No "subscribe", "like" or "follow".
- Easy on one watch: one idea per line, plain words, name each picture as it appears, one comparison at most.
- It stands alone: never mention a course, school, teacher, exam or grade."""

_TEACH = direct.TEACH[: direct.TEACH.index("STORY (")].strip()

WRITER = f"""\
You write and direct a vertical short that stops the scroll and teaches one idea so it sticks, on a live
animation engine. American English.

{_TEACH}

{SHORT}

{FRAME}

{direct.ENGINE}

WRITE IT AS A SCRIPT, exactly in this form and nothing else:
palette: c1=what it stands for
== short | set=stage | The short's title
(hook) A spoken line, with [1]cues before the [2]words they fire on.
1 shot low
1 add prop box 480 760 model=box size=420 color=c1
2 cut box 0.5
- Every line has a cue on its first or second word. Actions go right under their line, starting with their
  cue's number. Text with spaces or symbols goes in "quotes".
- set: table, space, field, city or stage. delivery: hook, calm, curious, warm, reveal, wry, grave."""

TEASER = f"""\
You write the last spoken line of finished YouTube Shorts that promote a long lesson video. Each short
teaches one idea and answers its own question. You replace only its final line, so a viewer who liked it
has an honest reason to watch the full lesson. You get the long video's narration by scene, then each
short's narration with its old last line marked.
For each short:
- tease: the new last line. {TEASE}
  It follows straight on from the line before it, and no two shorts of a set ask the same thing.
- scene: the scene of the long video that answers it (1-based)
- answer: the words of that scene that answer it, copied exactly
Reply with one JSON object and nothing else, one entry per short in the order given:
{{"teases": [{{"short": int, "tease": str, "scene": int, "answer": str}}]}}
Use American English."""

FIXER = direct.FIXER.replace(_TEACH, _TEACH + "\n\n" + SHORT + "\n\n" + FRAME)


def _words(text: str) -> list[str]:
    return [w for w in text.split() if w != "⁠"]


def short_fails(video: Video) -> list[str]:
    """The short-form rules that can be checked from the storyboard alone (static_check adds the
    engine's own checks: ids, anchors, gaps between actions)."""
    fails = []
    if len(video.scenes) != 1 or video.scenes[0].kind != "short":
        return ['A short is exactly one scene with kind "short".']
    sc = video.scenes[0]
    words = [len(_words(b.narration)) for b in sc.beats]
    total = sum(words)
    if not 80 <= total <= 135:
        fails.append(f"The short's narration is {total} words; it must be about 85-120 (30-45 seconds).")
    if words[0] > 10:
        fails.append(f"Beat 1 (the hook) is {words[0]} words; the hook is at most 10.")
    first = sc.beats[0]
    early = [a for a in first.actions if _at_index(a.get("at", ""), first.narration) in (0, 1)]
    if not early:
        fails.append("Beat 1: nothing moves on its first two words. The picture must change in the first second.")
    pays = [(bi, a) for bi, b in enumerate(sc.beats) for a in b.actions if a.get("do") == "payoff"]
    if len(pays) != 1:
        fails.append(f"The short has {len(pays)} payoffs; it has exactly one.")
    else:
        bi = pays[0][0]
        at = (sum(words[:bi]) + max(0, _at_index(pays[0][1].get("at", ""), sc.beats[bi].narration))) / max(1, total)
        if not 0.5 <= at <= 0.9:
            fails.append(f"The payoff lands {at:.0%} of the way through; land it around 60-85% (beat {bi + 1} now).")
    if sc.check or any(b.predict for b in sc.beats):
        fails.append("A short has no check and no predict prompt.")
    banned = re.compile(r"\b(subscribe|like and|follow for|in this video|link in (the )?bio|let's learn|hey guys)\b", re.I)
    for bi, b in enumerate(sc.beats, 1):
        if banned.search(b.narration):
            fails.append(f"Beat {bi}: \"{banned.search(b.narration).group(0)}\" doesn't belong in a short's narration.")
    last = sc.beats[-1]
    if not any(a.get("do") == "add" and any(o.get("type") == "caption" for o in _objs(a)) for a in last.actions):
        fails.append("The last beat adds no caption pointing at the full lesson (\"full lesson linked below ↓\").")
    for bi, b in enumerate(sc.beats, 1):
        for a in b.actions:
            for o in _objs(a):
                if o.get("on") is not None:
                    continue  # plane coordinates; static_check places those
                if o.get("size") == "S":
                    fails.append(f"Beat {bi}: {o.get('id')} is size S; on a phone nothing is smaller than M.")
                for k, (lo, hi) in (("x", SAFE_X), ("y", SAFE_Y)):
                    v = o.get(k)
                    if isinstance(v, (int, float)) and not lo <= v <= hi:
                        fails.append(f"Beat {bi}: {o.get('id')} {k}={v} is outside the short's safe area "
                                     f"(x {SAFE_X[0]}-{SAFE_X[1]}, y {SAFE_Y[0]}-{SAFE_Y[1]}).")
    return fails


def _objs(a: dict) -> list[dict]:
    return [o for o in (a.get("objs") or ([a["obj"]] if a.get("obj") else [])) if isinstance(o, dict)]


def _at_index(phrase: str, narration: str) -> int:
    norm = lambda s: [re.sub(r"[^\w]+", "", w.lower()) for w in s.split()]
    ws, ph = norm(narration), norm(phrase)
    for i in range(len(ws) - len(ph) + 1):
        if ph and ws[i : i + len(ph)] == ph:
            return i
    return -1


def _narrated(video_lesson: Lesson) -> str:
    """The long video's scenes with their narration: a tease may only promise what's really in it."""
    return "\n".join(f"{i}. {sc.heading}: " + " ".join(b.narration for b in sc.beats)
                     + (f" (checks: {sc.check.question})" if sc.check else "")
                     for i, sc in enumerate(video_lesson.video.scenes, 1))


def _same(a: str, b: str) -> bool:
    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return norm(a) == norm(b)


def tease_fails(tease: str) -> str:
    """What's wrong with a tease, or ""."""
    n = len(tease.split())
    if not 8 <= n <= 24:
        return f"it's {n} words; write 10-20"
    if "full lesson" not in tease.lower():
        return "it doesn't say the full lesson has the answer"
    if "?" not in tease:
        return "it asks no question"
    if m := re.search(r"\b(subscribe|follow|click|tap|link|want to know more|twist)\b", tease, re.I):
        return f"{m.group(0)!r} doesn't belong in it"
    return ""


def teases(video_lesson: Lesson, items: list[Lesson], asked: list[str] = []) -> list[dict]:
    """A new last line for each finished short of a video, each checked against the scene that answers it.
    `asked` is what the set's other shorts already ask."""
    said = "\n\n".join(f"Short {n}: {s.title}\n" + "\n".join(b.narration for b in s.video.scenes[0].beats[:-1])
                       + f"\nOLD LAST LINE: {s.video.scenes[0].beats[-1].narration}" for n, s in enumerate(items, 1))
    scenes = video_lesson.video.scenes

    def usable(data):
        got = {int(t["short"]): t for t in (data.get("teases") or []) if isinstance(t, dict) and str(t.get("short", "")).isdigit()}
        wrong = [f"short {n}: no tease" for n in range(1, len(items) + 1) if n not in got]
        for n, t in sorted(got.items()):
            if bad := tease_fails(str(t.get("tease") or "")):
                wrong.append(f"short {n}: {bad}")
            where = int(t.get("scene") or 0)
            text = " ".join(b.narration for b in scenes[where - 1].beats) if 1 <= where <= len(scenes) else ""
            if _at_index(str(t.get("answer") or ""), text) < 0:
                wrong.append(f"short {n}: \"answer\" isn't copied word for word from scene {where}")
        if wrong:
            raise ValueError("; ".join(wrong))
        return {"teases": [got[n] for n in range(1, len(items) + 1)]}

    prompt = f"The long video: {video_lesson.title}\n{_narrated(video_lesson)}\n\n{said}\n\n"
    if asked:
        prompt += "The set's other shorts already end like this; ask something else:\n" + "\n".join(f"- {a}" for a in asked) + "\n\n"
    prompt += f"Write the {len(items)} last line{'s' if len(items) != 1 else ''}."
    return _ask_json(TEASER, prompt, effort="medium", tier="bulk", step="script", check=usable)["teases"]


def end_on(video: Video, tease: str, wrong: list[str] = []) -> Video:
    """The short with `tease` as its last line and a picture for it. Every line before it, words and
    pictures, stays exactly as it was. `wrong` is what the last try's picture got wrong, measured."""
    sc = video.scenes[0]
    n = len(sc.beats)
    ask = (f"palette: {', '.join(f'{k}={v}' for k, v in video.palette.items())}\n\n{script.write_scene(sc, 1)}\n\n"
           f"Replace line 1.{n}, the last one, and nothing else. Its new words, exactly: {tease}\n"
           "Its actions show the thing the question asks about: use what's already on screen by its id, bring out or "
           "change the part the question names on the word that names it, and clear anything in the way. Keep the "
           "result the short just showed in view unless the question needs its place. Nothing new may touch or cover "
           "anything on screen or its label: work out where things are by now (moves included) and leave 48px around "
           "each, or exit what's in the way first. The caption pointing at the full lesson comes in on the words "
           "\"full lesson\", in clear space below everything else, at x 480 and y 1300-1390."
           + ("\n\nLine 1." + str(n) + " as you see it is the last try. Drawn, it had these problems; fix them:\n"
              + "\n".join(f"- {w}" for w in wrong[:8]) if wrong else "")
           + f"\nReply with only @ 1.{n}.")

    def read(text: str) -> Video:
        got, _ = script.parse_fix(text)
        new = got.get((1, n)) or []
        if set(got) != {(1, n)} or len(new) != 1:
            raise ValueError(f"reply with @ 1.{n} only, as one line")
        if not _same(new[0].narration, tease):
            raise ValueError(f"the line's words must be exactly: {tease}")
        new[0].teach, new[0].predict = sc.beats[-1].teach or sc.heading, None
        out = video.model_copy(deep=True)
        out.scenes[0].beats[-1] = new[0]
        worse = [f for f in _real(out) if f not in _real(video)]
        if worse:
            raise ValueError("; ".join(worse[:6]))
        return out

    return _ask_script(FIXER, ask, read, step="script")


def _real(video: Video) -> list[str]:
    from .video import static_check

    return [f for f in static_check(video) if not f.startswith(MINOR)]


TRIES = 3  # pictures drawn for an ending before the short keeps the one it had


def _drawn_wrong(video: Video, film: dict) -> list[str]:
    """What's wrong with the last line's picture as drawn: overlaps, cut-off or unreadable text."""
    from .video import layout_check

    last = f"Scene 1 beat {len(video.scenes[0].beats)} "
    return [f for f in layout_check(film) if f.startswith(last)]


def new_endings(video_lesson: Lesson, log=lambda m: None, only: str = "") -> list[dict]:
    """Give every finished short of a video (or the one named by `only`) a last line that opens a question the full lesson answers.
    Nothing before it changes, so the voice already recorded for those lines is reused. A short that
    can't be done is logged and stays as it was."""
    from .video import FILM, render

    items = [s for s in (store.get(i) for i in video_lesson.shorts) if s and s.video]
    asked = [s.video.scenes[0].beats[-1].narration for s in items if only and s.id != only]
    items = [s for s in items if not only or s.id == only]
    if not items:
        return []
    log(f"Writing {len(items)} last line{'s' if len(items) != 1 else ''}")
    lines = teases(video_lesson, items, asked)

    def one(n: int, short: Lesson, t: dict) -> dict | None:
        log(f"Short {n} of {len(items)}: {t['tease']}")
        try:
            video, wrong = short.video, []
            for _ in range(TRIES):
                try:
                    video = end_on(video, str(t["tease"]), wrong)
                except llm.LimitError:
                    raise
                except llm.LLMError as e:  # actions the engine can't run: say which, and try again
                    wrong = [str(e)]
                    continue
                film = render(video, short.title, FILM / short.id / "film", since=len(video.scenes[0].beats) - 1)
                wrong = _drawn_wrong(video, film)
                if not wrong:
                    break
                log(f"Short {n} of {len(items)}: drawing the ending again ({wrong[0][:140]})")
            if wrong:
                raise llm.LLMError(f"the ending still draws badly after {TRIES} tries: {wrong[0]}")
        except (llm.LimitError, Stopped):
            raise
        except Exception as e:  # one that can't be done never costs the others
            record_error(e, f"A new ending for short {n}", lesson=short.id, title=short.title)
            log(f"Short {n} of {len(items)} failed ({str(e)[:200]}); it stays as it was")
            return None
        fresh = store.get(short.id) or short
        fresh.video = video
        store.save(fresh)
        return {"id": short.id, "title": short.title, "old": short.video.scenes[0].beats[-1].narration,
                "new": video.scenes[0].beats[-1].narration, "scene": t["scene"], "answer": t["answer"],
                "duration": film["duration"], "sheets": film["sheets"]}

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=3) as pool:  # each one draws in its own browser
        futures = [pool.submit(llm.carry(one), n, short, t) for n, (short, t) in enumerate(zip(items, lines), 1)]
        return [d for d in (f.result() for f in futures) if d]


def plan(video_lesson: Lesson, body: str) -> list[dict]:
    """Six angles on the video's topic, one idea each."""
    scenes = _narrated(video_lesson)
    prompt = (f"The long video: {video_lesson.title}\nIts goal: {video_lesson.summary}\nIts scenes, with what each one says:\n{scenes}\n\n"
              f"<note>\n{body}\n</note>\n\nPlan the {COUNT} shorts.")
    def usable(data):
        got = [s for s in (data.get("shorts") or []) if isinstance(s, dict) and s.get("title") and s.get("hook")] \
            if isinstance(data, dict) else []
        if not got:
            raise ValueError(f"the plan needs \"shorts\": {COUNT} objects, each with at least a title and a hook")
        return {**data, "shorts": got}

    return _ask_json(PLAN_SYSTEM, prompt, effort="low", tier="light", step="youtube", check=usable)["shorts"][:COUNT]


def storyboard(spec: dict, video_lesson: Lesson, body: str) -> Video:
    scene = int(spec.get("scene") or 0)
    sc = video_lesson.video.scenes[scene - 1] if 1 <= scene <= len(video_lesson.video.scenes) else None
    covers = f"\n\nHow the long video explains it (scene {scene}, {sc.heading}):\n" + " ".join(b.narration for b in sc.beats) if sc else ""
    prompt = (f"The short's plan:\n{json.dumps(spec, ensure_ascii=False)}\n\nThe angle: {ANGLES.get(spec.get('angle'), spec.get('angle', ''))}"
              f"{covers}\n\n<note>\n{body}\n</note>\n\nWrite the short.")
    def read(text: str) -> Video:
        video = script.parse(text, "vertical")
        if len(video.scenes) != 1:
            raise ValueError(f"a short is one scene, not {len(video.scenes)}")
        sc = video.scenes[0]
        sc.kind, sc.check, sc.part = "short", None, 0
        return video

    video = _ask_script(WRITER, prompt, read, step="script")
    tease = str(spec.get("tease") or "")
    if tease_fails(tease) or _same(video.scenes[0].beats[-1].narration, tease):
        return video
    try:  # the writer drifted from the planned ending: write that one line again
        return end_on(video, tease)
    except llm.LimitError:
        raise
    except llm.LLMError:
        return video


def make(video_lesson: Lesson, body: str, note_name: str, log=lambda m: None) -> list[Lesson]:
    """Plan the shorts, then make each one (storyboard, render, verify, repair). A short that fails
    is skipped and logged; the rest still ship. The plan and each finished short are noted beside the
    video's storyboards as they come, so a run cut off (a usage limit, a stop, a restart) goes on with
    the shorts not made yet. Raises LLMError when not one could be made."""
    from .video import FILM

    keep = FILM / video_lesson.id / "shorts.json"
    try:
        saved = json.loads(keep.read_text(encoding="utf-8"))
        specs, ids = saved["specs"], dict(saved["made"])
    except (OSError, ValueError, KeyError, TypeError):
        log(f"Planning {COUNT} shorts")
        specs, ids = plan(video_lesson, body), {}

    def note() -> None:
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_text(json.dumps({"specs": specs, "made": ids}, ensure_ascii=False), encoding="utf-8")

    note()
    made: list[Lesson] = []
    last: Exception | None = None
    for n, spec in enumerate(specs, 1):
        if done := store.get(ids[str(n)]) if str(n) in ids else None:
            made.append(done)
            continue
        short = Lesson(title=str(spec["title"])[:70], summary=str(spec.get("description") or spec.get("idea") or ""),
                       source_note=video_lesson.source_note, source_section=video_lesson.source_section, teaches=video_lesson.teaches,
                       youtube=True, short_of=video_lesson.id, angle=str(spec.get("angle") or ""))
        short.id = slug(short.title)
        say = lambda m, n=n: log(f"Short {n} of {len(specs)}: {m}")
        try:
            short.video, report = make_video(short, note_name, body, log=say, visual_review=False,
                                             board=lambda spec=spec: storyboard(spec, video_lesson, body), audit=False)
        except (llm.LimitError, Stopped):
            raise
        except Exception as e:  # one bad short never costs the others
            last = e
            record_error(e, f"Short {n} of {len(specs)}", lesson=video_lesson.id, title=short.title)
            log(f"Short {n} of {len(specs)} failed ({str(e)[:160]}); skipping it")
            continue
        left = [f for f in report.get("failures", []) if not f.startswith(MINOR)]
        if left:
            log(f"Short {n} of {len(specs)} still has {len(left)} problem{'s' if len(left) != 1 else ''} to look at")
        made.append(store.save(short))
        ids[str(n)] = short.id
        note()
    keep.unlink(missing_ok=True)  # this set is done: asking for shorts again plans new ones
    if last is not None and not made:
        raise llm.LLMError(f"none of the {len(specs)} shorts could be made: {str(last)[:300] or last.__class__.__name__}") from last
    return made
