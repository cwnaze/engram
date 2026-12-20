"""Vertical shorts (YouTube Shorts, Reels) made alongside a YouTube video, to promote it.

Each short teaches one sharp idea from the video's topic, written fresh for a phone feed (not a
clip of the long video): 30-45 seconds, a hook in the first two seconds, something new on screen
every second or two, one payoff, and a last line that loops back into the first. What the rules
lean on (practitioner guidance; YouTube publishes no thresholds):
- most viewers who leave a short leave in its first ~3 seconds, so the opening line and first
  frame carry it; no intro, title card or greeting
- an open question held until the payoff is what keeps people watching (a curiosity loop), and a
  payoff saved for the very end makes them sit through setup, so it lands around 60-85%
- a seamless loop invites replays
- the Shorts feed and long videos are ranked separately: what carries viewers to the long video is
  the short's Related Video link, so the short says nothing about it out loud (a caption points)

Each short is its own YouTube-only lesson (`short_of` the video it promotes), so preview, revise
and export work on it the same way as on the video.
"""

from __future__ import annotations

import json
import re

from . import llm
from .lessons import _ask_json, slug, store
from .schema import Lesson, MotionScene, Video
from .video import ENGINE_SPEC, MINOR, make_video
from .writing import WRITING

COUNT = 6
# where the picture lives in the 1080x1920 frame: YouTube's buttons cover the right edge and its
# title and channel the bottom, and the engine's burned-in captions sit just above those
SAFE_X = (60, 900)
SAFE_Y = (170, 1400)
CAPTION_Y = 1500  # the burned-in caption line (web/film.js)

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
- loop: the last spoken line, written so it flows straight back into the hook when the short
  replays ("...which is exactly why" -> hook)
- scene: the scene of the long video that covers this idea (1-based), for the viewer who wants more
- description: one or two plain sentences for the upload
- thumbnail: 2-4 words set big on the short's cover, the hook in fewest words ("Never divide by zero?")
Reply with one JSON object and nothing else:
{"shorts": [{"angle": str, "title": str, "hook": str, "idea": str, "picture": str, "payoff": str,
             "loop": str, "scene": int, "description": str, "thumbnail": str}]}
Use American English."""

CANVAS = f"""\
THE CANVAS. One vertical 1080x1920 frame (a phone held upright), one scene, no scene changes.
Coordinates: x 0-1080, y 0-1920, origin top-left; the center is (540, 960). YouTube's buttons cover
the right edge and its title the bottom, and the engine burns captions in at y {CAPTION_Y}: keep
everything inside x {SAFE_X[0]}-{SAFE_X[1]}, y {SAFE_Y[0]}-{SAFE_Y[1]}, composed around (480, 760).
Stack things vertically (top to bottom), not side by side: the frame is narrow. The background is a
plain dot grid drawn by the engine; don't add backdrop shapes. The engine reference below was
written for the 1920x1080 lesson frame: its object sizes and actions are the same here, only the
frame changed. There is one scene, so camera {{scene: n}} isn't used; camera focus pushes in on a
detail and camera reset pulls back."""

SHORT_ENGINE = CANVAS + "\n\n" + ENGINE_SPEC[ENGINE_SPEC.index("OBJECTS ("):]

RULES = f"""\
SHORT-FORM RULES (a vertical short in a feed where the next video is one swipe away; requirements):
Length and pace
- 30-45 seconds, never over 55: about 85-120 spoken words in 8-14 beats. Sentences of 4-14 words,
  plain and quick. Every word earns its place.
- Every line sounds like a person talking, not text read aloud: natural English, contractions, and
  lists said the way people say them ("three, eight, and five"), never a bare string of items.
- Something visibly changes every 1-2 seconds: an action every 3-5 spoken words, on the word that
  names it. Vary it: builds, moves, a push in, a pull back, a morph. No beat holds still.
The first two seconds (most viewers who leave, leave here)
- Beat 1 is the hook line from the plan (at most 10 words), and the picture moves on its first
  word: something already on screen and changing in the first second. No intro, greeting, title
  card, logo, or "in this video", and never "let's learn".
- The hook opens a question the viewer wants closed; hold the answer until the payoff.
One idea
- Exactly the plan's one idea, carried by one picture that transforms; not a summary of a lesson.
- Exactly ONE payoff action, around 60-85% of the way through the words. After it at most two
  short beats: what it means, then the loop line.
- The mistake and puzzle angles show the tempting wrong answer plausibly before breaking it; a
  puzzle leaves one quiet beat to guess before the reveal.
The loop
- The last beat's narration is the plan's loop line, flowing straight back into the hook on
  replay. No goodbye, no "subscribe", no "like", no "follow".
- The last beat also adds one caption pointing at the full lesson, at most 6 words, for example
  "full lesson linked below ↓", placed low in the safe area. The narration never mentions it.
The frame
- Big and bold for a phone: key terms and equations size L or XL, nothing smaller than M (no S).
  One focal object at a time, filling the width; exit what's done before the next thing comes.
- At most four things on screen at once. Color only the object that is the concept.
- On-screen text is key terms and short equations (at most 5 words), never the narration: the
  engine burns the spoken words in as captions already.
- Every motion the narration describes happens on screen as that motion, at that moment: things
  that shift slide (an array uses insert / remove), a value that changes in place flips, a walk
  moves a pointer hop by hop. Never a different motion in its place.
- Easy to follow on one watch: one idea per beat in plain words, say what each new picture is the
  first time it appears, at most one analogy and only one that maps exactly onto the picture.
- Show the thing, not its name: a concrete thing the narration names (a clock, money, a lock, a
  server, a person) is an icon, size 260 or more, not a box or a word. Its motion and sound (hands
  sweeping as it ticks, a coin dropping) carry the idea at a glance. Change its state with morph icon.
Stand-alone
- Never name or hint at a course, course code, school, instructor, exam, or grading.
Use American English.""" + "\n\n" + WRITING

PROCESS = """\
PROCESS: write the narration first as beats (one short sentence each), then for every beat "teach"
(at most six words) and the actions that carry it, each anchored to its word with "at". No check,
no predict.
OUTPUT: one JSON object and nothing else:
{"palette": {"c1": "<concept>", ...},
 "scenes": [{"heading": "<the short's title>", "kind": "short",
             "beats": [{"narration": str, "teach": str, "actions": [...]}]}]}"""

STORYBOARD_SYSTEM = f"""\
You make a vertical YouTube Short: a 30-45 second educational motion-graphics video on a live
animation engine, built to stop the scroll and teach one idea so it sticks.

{RULES}

{SHORT_ENGINE}

{PROCESS}"""

REPAIR_SYSTEM = f"""\
You fix the storyboard of a vertical YouTube Short. You get the storyboard and the failures from
rendering and verifying it. Change what the failures require and keep everything that works.

{RULES}

{SHORT_ENGINE}

{PROCESS}

OUTPUT FOR A FIX: return the one scene whole (every beat, as it should now be) with "index": 1.
Include "palette" only if it changes. One JSON object and nothing else:
{{"palette"?: {{...}}, "scenes": [{{"index": 1, "heading": str, "kind": "short", "beats": [...]}}]}}"""

BEAT_REPAIR_SYSTEM = f"""\
You fix broken frames in a vertical YouTube Short. You get its scene, the objects on the canvas,
and the failures measured on the rendered frames. Change as little as you can: fix each failure in
the beat where it happens and keep everything else exactly as it is, narration included.

{RULES}

{SHORT_ENGINE}

OUTPUT FOR A FIX: return ONLY the beats you change, each whole (narration, say, teach, plan and every
action), with "scene": 1 and its 1-based beat number. One JSON object and nothing else:
{{"beats": [{{"scene": 1, "beat": int, "narration": str, "say": str, "teach": str, "plan": str, "actions": [...]}}]}}"""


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


def plan(video_lesson: Lesson, body: str) -> list[dict]:
    """Six angles on the video's topic, one idea each."""
    scenes = "\n".join(f"{i}. {sc.heading}" + (f" (checks: {sc.check.question})" if sc.check else "")
                       for i, sc in enumerate(video_lesson.video.scenes, 1))
    prompt = (f"The long video: {video_lesson.title}\nIts goal: {video_lesson.summary}\nIts scenes:\n{scenes}\n\n"
              f"<note>\n{body[:6000]}\n</note>\n\nPlan the {COUNT} shorts.")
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
              f"{covers}\n\n<note>\n{body[:5000]}\n</note>\n\nWrite the short.")
    def one_scene(data):
        if isinstance(data, dict) and "scenes" not in data and "beats" in data:
            data = {"scenes": [data]}  # the scene on its own
        scenes = data.get("scenes") if isinstance(data, dict) else None
        if not isinstance(scenes, list) or not scenes or not isinstance(scenes[0], dict):
            raise ValueError("the short needs {\"scenes\": [one scene]} with its beats")
        MotionScene.model_validate({**scenes[0], "kind": "short", "check": None})
        return data

    data = _ask_json(STORYBOARD_SYSTEM, prompt, effort="low", tier="bulk", step="storyboard", check=one_scene)
    scenes = [MotionScene.model_validate({**data["scenes"][0], "kind": "short", "check": None})]
    return Video(palette=data.get("palette") or {}, scenes=scenes, format="vertical")


def make(video_lesson: Lesson, body: str, note_name: str, log=lambda m: None) -> list[Lesson]:
    """Plan the shorts, then make each one (storyboard, render, verify, repair). A short that fails
    is skipped and logged; the rest still ship."""
    log(f"Planning {COUNT} shorts")
    specs = plan(video_lesson, body)
    made: list[Lesson] = []
    for n, spec in enumerate(specs, 1):
        short = Lesson(title=str(spec["title"])[:70], summary=str(spec.get("description") or spec.get("idea") or ""),
                       source_note=video_lesson.source_note, source_section=video_lesson.source_section,
                       youtube=True, short_of=video_lesson.id, angle=str(spec.get("angle") or ""),
                       thumbnail=" ".join(str(spec.get("thumbnail") or "").split()[:5]))
        short.id = slug(short.title)
        say = lambda m, n=n: log(f"Short {n} of {len(specs)}: {m}")
        try:
            short.video, report = make_video(short, note_name, body, log=say, visual_review=False,
                                             board=lambda spec=spec: storyboard(spec, video_lesson, body), audit=False)
        except llm.LimitError:
            raise
        except (llm.LLMError, ValueError) as e:
            log(f"Short {n} of {len(specs)} failed ({str(e)[:160]}); skipping it")
            continue
        left = [f for f in report.get("failures", []) if not f.startswith(MINOR)]
        if left:
            log(f"Short {n} of {len(specs)} still has {len(left)} problem{'s' if len(left) != 1 else ''} to look at")
        made.append(store.save(short))
    return made
