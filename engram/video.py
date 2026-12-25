"""Videos for phase 1: write the script, render a filmstrip, check it, fix what's broken.

Three model calls for a whole video, where it used to take a dozen:
1. the writer (direct.WRITER) writes the video as a script (script.py) in one reply
2. a "new student" (direct.STUDENT) reads the narration and says where they'd be lost, while the
   video renders in a headless browser (web/film.html) and gets measured
3. the fixer (direct.FIXER) rewrites only the lines those two found wrong
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import threading
import time
import uuid
from pathlib import Path

from pydantic import ValidationError

from . import clarity, direct, icons, llm, pictures, script
from .browser import GPU, BrowserError, launch
from .config import settings
from .lessons import _ask_json, _keep_bad_reply, _norm_words, untaught
from .schema import Lesson, MotionBeat, MotionScene, Part, SceneCheck, Video

FILM = settings.data / "film"
DRAFTS = settings.data / "drafts"
MINOR = "(minor) "  # polish only: reported and passed to repair, but doesn't hold the video back

REVIEW_SYSTEM = """\
You review the filmstrip of an educational motion-graphics video. You get a beat-by-beat table
(time, what is being taught, what moves, synced word) and contact sheets: each scene's frames in
order, every frame labeled with its time and beat. Report only real, visible problems:
- objects overlapping or colliding, or text overlapping shapes
- anything cut off at the frame edge or crammed into a corner
- text too small to read on a phone, or sentences on screen
- the picture not showing what the narration says at that point
- a cluttered or unbalanced composition, or a finished diagram appearing all at once
- stretches that look like a static slideshow
- a concept scene that never shows its misconception (each scene's misconception is listed)
  being tried and breaking on screen: that is "major"
- anything a first-time viewer would find confusing to look at: something on screen nobody has named,
  two pictures competing, a 3D shot where the thing being talked about is hidden or too small
Judge as a learner who hasn't seen the notes, not as the storyboard's author. Give each issue a
severity: "blocking" (wrong or unreadable: the picture contradicts the narration, text can't be
read, something is cut off), "major" (hurts understanding or reads as boring), "minor" (polish).
Reply with one JSON object and nothing else:
{"issues": [{"scene": int, "beat": int, "severity": "blocking"|"major"|"minor", "problem": str, "fix": str}]}
(scene and beat 1-based; an empty list means it passes)"""


# ---------------------------------------------------------------- storyboard


_tagged = llm.carry  # a call for another thread, with this job's usage tag and its Cancel


def _ask_script(system: str, prompt: str, read, *, step: str, tier: str = "bulk"):
    """Ask for a script and read it with `read`; a reply it can't read goes back once with what was wrong."""
    err = ""
    for _ in range(2):
        text = llm.complete(system, prompt + (f"\n\nYour last reply had lines that couldn't be read: {err}\nReply again, whole, with those fixed."
                                              if err else ""), effort="low", tier=tier, step=step)
        text = re.sub(r"^```\w*\n|\n```\s*$", "", text.strip())
        try:
            return read(text)
        except (ValueError, ValidationError) as e:
            err = str(e)[:1500]
            _keep_bad_reply(text, err)
    raise llm.LLMError(f"the script couldn't be read: {err[:300]}")


def explain_audit(video: Video, note_name: str = "") -> list[str]:
    """A new student reads the narration (words only, so it's cheap) and tries the questions it stops to ask:
    where they'd be lost, lines nobody would say out loud, and questions with nothing to work out become
    failures the fix has to clear."""
    lines = []
    for si, sc in enumerate(video.scenes, 1):
        lines.append(f"Scene {si} ({sc.heading}):")
        for bi, b in enumerate(sc.beats, 1):
            lines.append(f"  {bi}: {b.narration}")
            if b.predict:
                lines += [f"     on screen: {script.drawn(sc.beats[:bi])[-1500:]}", f"     {script.write_ask(b.predict)}"]
    data = _ask_json(direct.STUDENT, "\n".join(lines), effort="medium", tier="bulk", step="audit")
    out, asks = [], {"told": "was already answered before it's asked", "unworkable": "can't be worked out from what's been said and shown"}
    gaps = [g for g in data.get("gaps") or [] if isinstance(g, dict) and g.get("problem")]
    for g in [g for g in gaps if g.get("kind") not in asks][:8] + [g for g in gaps if g.get("kind") in asks]:
        if what := asks.get(g.get("kind")):
            out.append(f"Scene {g.get('scene')} beat {g.get('beat')}: its question (ask:) {what}: {g['problem']} {g.get('fix', '')}".strip())
        else:
            what = {"stiff": "sounds wrong out loud", "senseless": "doesn't make sense"}.get(g.get("kind"), "loses a new student")
            out.append(f"Scene {g.get('scene')} beat {g.get('beat')}: this line {what}: {g['problem']} {g.get('fix', '')}".strip())
    return out


def _registry(scenes: list[MotionScene]) -> str:
    """What earlier scenes left on the canvas, compactly: so a later batch can reuse objects by id
    (moving them into its scene) without being sent every earlier action."""
    live: dict[str, dict] = {}
    for si, sc in enumerate(scenes, 1):
        for b in sc.beats:
            for a in b.actions:
                do = a.get("do")
                if do == "add":
                    for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if isinstance(o, dict) and o.get("id"):
                            live[o["id"]] = {"type": o.get("type"), "scene": si, "x": o.get("x"), "y": o.get("y"),
                                             "shows": str(o.get("text") or o.get("label") or "")[:30]}
                elif do == "move" and a.get("id") in live:
                    live[a["id"]].update(scene=si, x=a.get("x"), y=a.get("y"))
                elif do == "exit":
                    live.pop(a.get("id"), None)
    return "\n".join(f"- {k}: {v['type']} in scene {v['scene']} at ({v['x']}, {v['y']}){' showing ' + repr(v['shows']) if v['shows'] else ''}"
                     for k, v in live.items())


def storyboard(note_name: str, body: str, lesson: Lesson, context: str = "", log=lambda m: None) -> Video:
    """The whole video, written as one script in one reply: one mind on the story from the first line to
    the last, and the rules and the note are sent once instead of once per couple of scenes."""
    minutes = direct.length(body)
    prompt = f"Topic: {lesson.title}\n" + (f"Goal: {lesson.summary}\n" if lesson.summary else "")
    if lesson.source_section:
        prompt += f"Section: {lesson.source_section}\n"
    if lesson.teaches:
        prompt += "It teaches each of these lectures of the note, and leaves none out:\n" + "\n".join(f"- {t}" for t in lesson.teaches) + "\n"
    if context:
        prompt += f"\nConventions to follow (never mention them, or where they come from):\n{context}\n"
    prompt += f"\nWhat to teach from:\n<note>\n{body}\n</note>\n\nWrite the video: about {minutes:g} minutes. Script only."

    def read(text: str) -> Video:
        dropped: list[str] = []
        video = script.parse(text, dropped=dropped)
        if len(dropped) > 8:
            raise ValueError("; ".join(dropped[:12]))
        for d in dropped:
            log(f"left out an action that couldn't be read ({d})")
        if len(video.scenes) < 3:
            raise ValueError("the video needs a hook, its concept scenes and a recap")
        return video

    log("Writing the video")
    video = _ask_script(direct.writer(minutes), prompt, read, step="script")
    if left := untaught(video, body, lesson.teaches):
        log("Writing in what the script left out")
        gaps = "\n".join(f"- {t}: {why}" for t, why in left.items())
        video = _ask_script(direct.writer(minutes), f"{prompt}\n\nYour last script never taught these, so teach them too, and shorten the rest to make room:\n{gaps}", read, step="script")
    from .parts import fill

    return fill(one_payoff(clear_diagrams(scope_ids(whole_terms(video)))))


SIZE_K = {"S": 0.4, "M": 0.64, "L": 1.0, "XL": 1.5}


def _words_box(o: dict) -> tuple[float, float, float, float] | None:
    """About how much room a number, a formula or some words take: x0, y0, x1, y1."""
    x, y, kind = o.get("x"), o.get("y"), o.get("type")
    if not all(isinstance(v, (int, float)) for v in (x, y)) or o.get("on") is not None:
        return None
    k = SIZE_K.get(o.get("size"), 1.0)
    if kind == "counter":
        w = max(90 * k * len(f"{o.get('prefix', '')}{o.get('to', 0)}{o.get('suffix', '')}"), 24 * len(str(o.get("label", ""))))
        return x - w / 2, y - 90 * k, x + w / 2, y + 90 * k + (60 if o.get("label") else 0)
    if kind == "math":
        w = 34 * k * len(re.sub(r"\\[A-Za-z]+|[{}^_ ]", "", "".join(str(t.get("tex", "")) for t in o.get("terms") or [])))
        return x - w / 2, y - 70 * k, x + w / 2, y + 70 * k
    if kind == "text" and o.get("size") in ("M", "L", "XL"):
        w = 62 * k * len(str(o.get("text", "")))
        return x - w / 2, y - 60 * k, x + w / 2, y + 60 * k
    return None


def clear_markers(video: Video) -> Video:
    """A number or some words over the very thing a pointer marks sat right on the pointer's own label ("size"
    on "front"). They keep their side and stand clear of it. In place."""
    if video.format == "vertical":
        return video
    for sc in video.scenes:
        at: dict[str, tuple] = {}  # id -> x, y, half its height
        words: dict[str, dict] = {}
        marks: dict[str, tuple] = {}  # pointer id -> target, side
        for a in (a for b in sc.beats for a in b.actions):
            for o in _made(a):
                x, y, i = o.get("x"), o.get("y"), str(o.get("id"))
                if o.get("type") == "pointer":
                    marks[i] = (str(o.get("target")), o.get("side"))
                if not all(isinstance(v, (int, float)) for v in (x, y)) or o.get("on") is not None:
                    continue
                if o.get("type") == "node":
                    at[i] = (x, y, o.get("r") or 58)
                elif o.get("type") == "box":
                    at[i] = (x, y, (o.get("h") or 120) / 2)
                elif o.get("type") == "array":
                    n, cell = len(o.get("values") or []), o.get("cell") or 124
                    at.update({f"{i}[{k}]": (x + (k - (n - 1) / 2) * (cell + 14), y, cell / 2) for k in range(n)})
                elif _words_box(o):
                    words[i] = o
            i = str(a.get("id"))
            if a.get("do") == "pointer" and a.get("target"):
                marks[i] = (str(a["target"]), a.get("side") or marks.get(i, ("", ""))[1])
            elif a.get("do") == "exit":
                for d in (at, words, marks):
                    d.pop(i, None)
            elif a.get("do") == "move":
                words.pop(i, None)
                if i in at and all(isinstance(a.get(k), (int, float)) for k in ("x", "y")):
                    at[i] = (a["x"], a["y"], at[i][2])
            for target, side in marks.values():
                if target not in at:
                    continue
                x, y, half = at[target]
                y0, y1 = (y + half + 10, y + half + 110) if side == "bottom" else (y - half - 110, y - half - 10)
                for o in words.values():
                    b = _words_box(o)
                    if b[0] < x + 60 and b[2] > x - 60 and b[1] < y1 and b[3] > y0 and (o["y"] > y if side == "bottom" else o["y"] < y):
                        o["y"] = round(o["y"] + (y1 + 24 - b[1] if side == "bottom" else y0 - 24 - b[3]))
    return video


def clear_diagrams(video: Video) -> Video:
    """A number or a formula set down on top of a graph goes beside it instead, on the side it was nearer
    (the camera takes in whatever is there). In place."""
    if video.format == "vertical":
        return video
    for sc in clear_markers(video).scenes:
        made = [o for b in sc.beats for a in b.actions for o in _made(a)]
        graphs = []
        for o in made:
            x, y = o.get("x"), o.get("y")
            if o.get("type") == "axes" and all(isinstance(v, (int, float)) for v in (x, y)):
                u, (x0, x1), (y0, y1) = o.get("unit") or 90, o.get("x_range") or (-4, 4), o.get("y_range") or (-3, 3)
                graphs.append((x + x0 * u - 50, y - y1 * u - 80, x + x1 * u + 110, y - y0 * u + 50))
            elif o.get("type") == "plot" and o.get("on") is None and all(isinstance(v, (int, float)) for v in (x, y)):
                w, h = o.get("w") or 900, o.get("h") or 520
                graphs.append((x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        lines = [[o.get(k) for k in ("x1", "y1", "x2", "y2")] + [len(str(o.get("label") or "")) * 17]
                 for o in made if o.get("type") == "arrow" and o.get("on") is None]
        if lines := [p for p in lines if all(isinstance(v, (int, float)) for v in p)]:  # a drawing made of arrows
            graphs.append((min(min(p[0], p[2]) for p in lines) - 40, min(min(p[1], p[3]) for p in lines) - 40,
                           max(max(p[0], p[2]) + max(40, 20 + p[4] if abs(p[2] - p[0]) < 60 else 0) for p in lines), max(max(p[1], p[3]) for p in lines) + 40))
        for o in made:
            if at := _words_box(o):
                for g in graphs:
                    if at[0] < g[2] and at[2] > g[0] and at[1] < g[3] and at[3] > g[1]:
                        half, x = (at[2] - at[0]) / 2, o["x"]
                        o["x"] = round(g[0] - half - 50 if x < (g[0] + g[2]) / 2 else g[2] + half + 50)
                        at = _words_box(o)
    return video


def one_payoff(video: Video) -> Video:
    """A concept scene lands its answer once, after the viewer has answered. An extra payoff, or one before
    the question, becomes a plain focus; if that leaves none, the first line after the question lands it.
    (Cheaper and surer than sending the scene back to be fixed.) In place."""
    for sc in video.scenes:
        if sc.kind != "concept":
            continue
        ask = next((i for i, b in enumerate(sc.beats) if b.predict), -1)
        hits = [(i, a) for i, b in enumerate(sc.beats) for a in b.actions if a.get("do") == "payoff"]
        keep = next((a for i, a in hits if i > ask), None)
        for _, a in hits:
            if a is not keep:
                a["do"] = "focus"
                a["ids"] = [a.pop("id")]
                a.pop("color", None)
        if keep is not None or not hits or ask < 0:
            continue
        for b in sc.beats[ask + 1 :]:
            on = next((a for a in b.actions if a.get("at") and a.get("do") in ("focus", "pointer", "add", "become", "math", "set", "insert")), None)
            if on is None:
                continue
            made = _made(on)
            what = (on.get("ids") or [None])[0] or on.get("array") or on.get("id") or (made[0].get("id") if made else None)
            if on.get("do") == "become" and made:
                what = made[0].get("id")
            if what:
                b.actions.append({"do": "payoff", "id": what, "at": on["at"]})
                break
    return video


REF = re.compile(r"^([^.\[#:]+)(.*)$", re.S)  # "m.t4" -> "m", ".t4"; "a[3]" -> "a", "[3]"


def _open_tex(tex: str) -> int:
    bare = re.sub(r"\\[{}]", "", tex)
    return bare.count("{") - bare.count("}") + len(re.findall(r"\\left(?![a-z])", bare)) - len(re.findall(r"\\right(?![a-z])", bare))


def whole_terms(video: Video) -> Video:
    """Each part of an equation is drawn by itself, so a fraction split over three parts ("\\frac{-b\\pm",
    "\\sqrt{d}", "}{2}") draws as nothing but error bars. Its pieces become one part again, and whatever
    pointed at a piece points at the whole. In place."""
    for sc in video.scenes:
        into: dict[str, str] = {}
        for b in sc.beats:
            for a in b.actions:
                for o in [*_made(a), *([a] if a.get("do") == "math" else [])]:
                    if not isinstance(o.get("terms"), list) or not all(isinstance(t, dict) for t in o["terms"]):
                        continue
                    out, depth = [], 0
                    for t in o["terms"]:
                        tex = str(t.get("tex", ""))
                        if out and (depth > 0 or tex.lstrip().startswith("}")):
                            out[-1]["tex"] += " " + tex
                            into[f"{o.get('id')}.{t.get('id')}"] = f"{o.get('id')}.{out[-1].get('id')}"
                        else:
                            out.append({**t, "tex": tex})
                            depth = 0
                        depth += _open_tex(tex)
                    o["terms"] = out
        if not into:
            continue
        for b in sc.beats:
            for a in b.actions:
                for k in ("id", "target", "on", "a", "b"):
                    if isinstance(a.get(k), str):
                        a[k] = into.get(a[k], a[k])
                for k in ("ids", "focus"):
                    if isinstance(a.get(k), list):
                        a[k] = list(dict.fromkeys(into.get(x, x) if isinstance(x, str) else x for x in a[k]))
                for o in _made(a):
                    for k in ("target", "from", "to", "on"):
                        if isinstance(o.get(k), str):
                            o[k] = into.get(o[k], o[k])
    return video


def scope_ids(video: Video) -> Video:
    """Every scene starts empty, so a writer rightly calls two different rows "row". On the engine's one
    canvas an id is one object, so a name already used by an earlier scene gets this scene's number, in
    every place this scene says it. In place."""
    used: set[str] = set()
    for si, sc in enumerate(video.scenes, 1):
        mine = {i for b in sc.beats for a in b.actions for o in _made(a) for i in _ids_made(o) if not re.search(r"[.\[#:]", i)}
        new = {i: f"{i}_{si}" for i in mine if i in used}

        def name(v):
            if not isinstance(v, str) or not new:
                return v
            if v in new:
                return new[v]
            m = REF.match(v)
            if m and m[1] in new:
                return new[m[1]] + m[2]
            x, dash, y = v.partition("-")  # a tree's edge, "parent-child"
            return f"{new.get(x, x)}-{new.get(y, y)}" if dash and (x in new and y in mine or y in new and x in mine) else v

        def walk(node):
            if isinstance(node, dict):
                node["id"] = name(str(node.get("id", node.get("label"))))
                for c in node.get("children") or []:
                    walk(c)

        for b in sc.beats:
            for a in b.actions:
                for k in ("id", "a", "b", "array", "target", "on", "as"):
                    if k in a:
                        a[k] = name(a[k])
                for k in ("ids", "focus"):
                    if isinstance(a.get(k), list):
                        a[k] = [name(x) for x in a[k]]
                for o in [a.get("obj"), *(a.get("objs") or [])]:
                    if isinstance(o, dict):
                        for k in ("id", "from", "to", "on", "follow", "target"):
                            if k in o:
                                o[k] = name(o[k])
                        walk(o.get("root"))
                walk(a.get("root"))
        used |= mine | set(new.values())
    return video


SCENE_RX = re.compile(r"\b[Ss]cene (\d+)\b")
FROM_RX = re.compile(r"\bfrom (\d+(?:\.\d+)?)s\b")
REF_RX = re.compile(r"hasn't been added yet|isn't an axes object|not on screen")
VISIBLE_RX = re.compile(r"overlaps|collides|runs off the frame|contrast against|too small|now stretches from|nothing on screen shows")


def _scene_of(failure: str, beats: list[dict] | None) -> int | None:
    """The 1-based scene a failure is about, from its text or (for a time span) the film's beats."""
    if failure.removeprefix(MINOR).startswith("The hook runs"):
        return 1
    m = SCENE_RX.search(failure)
    if m:
        return int(m.group(1))
    m = FROM_RX.search(failure)
    if m and beats:
        t = float(m.group(1))
        b = next((b for b in beats if b["start"] <= t + 0.01 < b["end"] + 0.01), None)
        if b:
            return b["scene"] + 1
    return None


def _rank(failure: str) -> int:
    """Broken frames first (things a viewer sees wrong), then the other real failures, then minor."""
    return 2 if failure.startswith(MINOR) else 0 if VISIBLE_RX.search(failure) else 1


def _refs(video: Video) -> int:
    return sum(1 for f in static_check(video) if REF_RX.search(f))


def repair(video: Video, failures: list[str], beats: list[dict] | None = None, log=lambda m: None,
           broken_only: bool = False) -> Video:
    """Fix only the lines that need it. The scenes with failures go out as script, their lines numbered,
    and the changed lines come back (script.parse_fix). With `broken_only`, only scenes with broken frames
    (overlaps, cut-off or unreadable text, stretched lines) go. A fix that breaks an object reference is
    dropped, scene by scene."""
    by_scene: dict[int, list[str]] = {}
    loose = []
    for f in failures:
        n = _scene_of(f, beats)
        if n and 1 <= n <= len(video.scenes):
            by_scene.setdefault(n, []).append(f)
        elif not f.startswith(MINOR):
            loose.append(f)
    if loose:  # about the whole video (a render that failed, a rule every scene is held to)
        by_scene = {n: by_scene.get(n, []) for n in range(1, len(video.scenes) + 1)}
        todo = sorted(by_scene)
    else:
        # scenes whose only failures are minor aren't worth a call
        todo = sorted(n for n, fs in by_scene.items() if any(_rank(f) == 0 if broken_only else not f.startswith(MINOR) for f in fs))
    if not todo:
        return video
    batches = [todo[i : i + 4] for i in range(0, len(todo), 4)]

    def fix(batch: list[int]):
        parts = []
        for n in batch:
            fs = sorted((f for f in by_scene[n] if not broken_only or _rank(f) == 0), key=_rank)
            parts.append(script.write_scene(video.scenes[n - 1], n) + ("\n\nWrong in this scene:\n" + "\n".join(f"- {f}" for f in fs[:9]) if fs else ""))
        carried = _registry(video.scenes[: batch[0] - 1]) if _shares(video) else ""
        prompt = (f"palette: {', '.join(f'{k}={v}' for k, v in video.palette.items())}\nScenes: "
                  + "; ".join(f"{i} {s.heading}" for i, s in enumerate(video.scenes, 1))
                  + (f"\nAlready on the canvas from earlier scenes:\n{carried}" if carried else "") + "\n\n" + "\n\n".join(parts)
                  + ("\n\nWrong in the video:\n" + "\n".join(f"- {f}" for f in loose[:8]) if loose else "")
                  + "\n\nReply with only the changed lines.")

        def read(text: str):
            dropped: list[str] = []
            got, checks = script.parse_fix(text, dropped)
            for d in dropped[:4]:
                log(f"left out an action nobody could read: {d}")
            for si, bi in got:
                if si not in batch or not 1 <= bi <= len(video.scenes[si - 1].beats):
                    raise ValueError(f"@ {si}.{bi} isn't one of the lines you were sent")
            if any(si not in batch for si in checks):
                raise ValueError(f"a check for a scene you weren't sent (you have {batch})")
            return got, checks
        return _ask_script(_fixer(video), prompt, read, step="repair")

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(b, pool.submit(_tagged(fix), b)) for b in batches]
    out, base = video, _refs(video)
    for batch, fut in futures:
        try:
            got, checks = fut.result()
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"the fix of scenes {batch} was skipped: {e}")
            continue
        for n in batch:  # each scene on its own: one bad fix doesn't cost the others
            patched = _patch_scene(out, n, got, checks.get(n))
            if patched is None:
                continue
            if _refs(patched) > base:
                log(f"the fix of scene {n} was dropped: it broke object references")
                continue
            out = patched
    return out if _shares(video) else scope_ids(out)  # a fix may reuse a name from another scene


def _patch_scene(video: Video, n: int, got: dict, check: SceneCheck | None) -> Video | None:
    """`video` with scene n's changed lines in place (a line may become several, or none)."""
    if not any(si == n for si, _ in got) and check is None:
        return None
    out = video.model_copy(deep=True)
    sc, beats = out.scenes[n - 1], []
    for bi, b in enumerate(sc.beats, 1):
        new = got.get((n, bi))
        if new is None:
            beats.append(b)
            continue
        for i, x in enumerate(new):
            x.teach = b.teach or sc.heading
            if i == len(new) - 1 and b.predict and not x.predict and not any(y.predict for y in new):
                x.predict = b.predict  # the scene's question stays unless it was rewritten
            beats.append(x)
    if beats:
        sc.beats = beats
    if check is not None:
        sc.check = check
    return out


def _shares(video: Video) -> bool:
    """Whether any scene uses an object another scene made (videos from before scenes started empty)."""
    made: dict[str, int] = {}
    for si, sc in enumerate(video.scenes):
        for b in sc.beats:
            for a in b.actions:
                for o in _made(a):
                    for i in _ids_made(o):
                        made.setdefault(i, si)
                if any(made.get(r, si) != si for r in [a.get("id"), *(a.get("ids") or [])] if isinstance(r, str)):
                    return True
    return False


def _fixer(video: Video) -> str:
    """The fixer's instructions: a vertical short has its own rules."""
    if video.format == "vertical":
        from . import shorts
        return shorts.FIXER
    return direct.FIXER


def _keep_better(old: tuple, new: tuple, log=lambda m: None) -> Video:
    """After a repair is rendered: any scene with more real failures than before the repair goes
    back to its old version (unless that would break an object reference)."""
    (ov, of, ob), (nv, nf, nb) = old, new
    if len(ov.scenes) != len(nv.scenes):
        return nv
    def count(fails, beats):
        c: dict[int, int] = {}
        for f in fails:
            n = _scene_of(f, beats)
            if n and not f.startswith(MINOR):
                c[n] = c.get(n, 0) + 1
        return c
    was, now = count(of, ob), count(nf, nb)
    out = nv
    for n in range(1, len(nv.scenes) + 1):
        if now.get(n, 0) > was.get(n, 0) and nv.scenes[n - 1] != ov.scenes[n - 1]:
            trial = out.model_copy(deep=True)
            trial.scenes[n - 1] = ov.scenes[n - 1].model_copy(deep=True)
            if _refs(trial) <= _refs(out):
                log(f"scene {n}: the repair made it worse ({was.get(n, 0)} -> {now.get(n, 0)} failures); kept the old scene")
                out = trial
    return out


def revise(lesson: Lesson, note_name: str, body: str, notes: str, scene: int | None = None, log=lambda m: None) -> Video:
    """The creator's notes on a finished video ("scene 3 is too fast", "label the axes"): the
    storyboard is rewritten to apply them, saved as the newest storyboard, and then rendered,
    verified and repaired like a new video."""
    if not lesson.video:
        raise ValueError("this lesson has no video to revise")
    where = f"Scene {scene}: " if scene else ""
    asks = [f"{where}The video's creator watched it and wants this changed: {line.strip()}"
            for line in notes.splitlines() if line.strip()]
    if not asks:
        raise ValueError("say what should change")
    log("Revising the storyboard")
    video = repair(lesson.video, asks, log=log)
    out = FILM / lesson.id
    out.mkdir(parents=True, exist_ok=True)
    nums = [int(p.stem.split("-")[1]) for p in out.glob("storyboard-*.json") if p.stem.split("-")[1].isdigit()]
    (out / f"storyboard-{max(nums, default=0) + 1}.json").write_text(video.model_dump_json(indent=1, exclude_none=True), encoding="utf-8")
    # resume picks up the storyboard just saved and takes it through render, verify, repair
    work = lesson.model_copy(deep=True)
    work.video = video
    return make_video(work, note_name, body, log=log, resume=True)[0]


SAY_SYSTEM = """\
You prepare a lesson's narration for a text-to-speech voice. The captions keep the original text;
the voice reads your version. Change ONLY words the voice would say wrong, mostly math:
- a capital letter naming a matrix, set, or point: "A" -> "Ay" (the voice says the article "uh"
  for a bare "A"), "B" -> "Bee", "C" -> "See", "U" -> "You", "W" -> "Double-you", "I" -> "Eye"
  when it's the identity matrix (leave the pronoun "I" alone)
- a lowercase variable letter: "x" -> "ex", "u" -> "you", "v" -> "vee", "y" -> "why", "a" -> "ay"
  only when it's a variable (never the article "a")
- a letter-digit name: "R2" -> "R-two", "R4" -> "R-four", "x1" -> "ex-one", "v2" -> "vee-two"
- leave already-spoken forms ("x one", "lambda", "A transpose") and ordinary words as they are
A sentence-initial "A" is the matrix when a verb follows ("A reflects", "A has", "A times"), and
the article when a noun follows ("A matrix", "A vector").
Every replacement is ONE word (join with hyphens), so the line keeps exactly as many
space-separated words as the original; keep all punctuation attached as it was.
Reply with one JSON object and nothing else: {"say": {"<line number>": "<spoken line>", ...}}
listing only the lines you changed (an empty object if none need it)."""


def add_pronunciation(video: Video, only: list | None = None) -> int:
    """Fill each beat's `say` where the voice would mispronounce the caption. Returns how many
    lines changed. A spoken line that doesn't keep the caption's word count is dropped. With `only`, just those beats (the rest are recorded)."""
    beats = only if only is not None else [b for s in video.scenes for b in s.beats]
    lines = "\n".join(f"{i}: {b.narration}" for i, b in enumerate(beats, 1))
    data = _ask_json(SAY_SYSTEM, f"Narration, one numbered line per sentence:\n{lines}", effort="low", tier="light", step="say")
    changed = 0
    for k, spoken in (data.get("say") or {}).items():
        try:
            b = beats[int(k) - 1]
        except (ValueError, IndexError):
            continue
        spoken = str(spoken).strip()
        if spoken and spoken != b.narration and len(spoken.split()) == len(b.narration.split()):
            b.say = spoken
            changed += 1
    return changed


def apply_patch(video: Video, patch: dict) -> Video:
    """Merge a repair reply: scenes by 1-based index replace the originals. A reply that is a whole
    storyboard (every scene, no indexes) replaces it."""
    scenes = patch.get("scenes") if isinstance(patch, dict) else None
    if not isinstance(scenes, list) or not scenes:
        raise llm.LLMError("the repair changed no scenes")
    def keep(new: MotionScene, old: MotionScene) -> MotionScene:
        # a repair rewrites a scene's beats; its part and misconception stay unless it changes them
        new.part = new.part or old.part
        new.misconception = new.misconception or old.misconception
        return new

    if all("index" not in s for s in scenes) and len(scenes) == len(video.scenes):
        whole = Video.model_validate({"palette": patch.get("palette") or video.palette, "scenes": scenes,
                                      "parts": [p.model_dump() for p in video.parts], "format": video.format})
        whole.scenes = [keep(n, o) for n, o in zip(whole.scenes, video.scenes)]
        return whole
    out = video.model_copy(deep=True)
    for s in scenes:
        i = int(s.get("index", 0)) - 1
        if not 0 <= i < len(out.scenes):
            raise llm.LLMError(f"the repair named scene {i + 1}, but the storyboard has {len(out.scenes)}")
        out.scenes[i] = keep(MotionScene.model_validate({k: v for k, v in s.items() if k != "index"}), out.scenes[i])
    if isinstance(patch.get("palette"), dict) and patch["palette"]:
        out.palette = patch["palette"]
    return out


# ---------------------------------------------------------------- static checks


def _phrase_in(phrase: str, narration: str) -> bool:
    p, w = _norm_words(phrase), _norm_words(narration)
    return bool(p) and any(w[i : i + len(p)] == p for i in range(len(w) - len(p) + 1))


def _made(a: dict) -> list[dict]:
    """The objects an action creates."""
    if a.get("do") == "add":
        return [o for o in (a.get("objs") or ([a["obj"]] if a.get("obj") else [])) if isinstance(o, dict)]
    if a.get("do") == "become" and isinstance(a.get("obj"), dict):
        return [a["obj"]]
    if a.get("do") == "trace":
        return [{"type": "outline", "id": a.get("as") or f"{a.get('id')}-trace"}]
    return []


def _model_ok(name: str) -> bool:
    """Whether the engine has a solid for this name (web/props3d.js: a model, another name for one, or an icon)."""
    n = str(name or "").lower().strip()
    return n in direct.PROPS.split() or n in ALIASES or icons.exists(n)


ALIASES = set(re.findall(r'[{,]\s*"?([a-z][\w-]*)"?: "', (re.search(r"const ALIAS = \{.*?\};", (Path(__file__).parent.parent / "web" / "props3d.js").read_text(encoding="utf-8"), re.S) or [""])[0]))


def _ids_made(obj: dict) -> list[str]:
    t, i = obj.get("type"), obj.get("id", "")
    out = [i]
    if t in ("blocks", "bars3"):
        out += [f"{i}[{k}]" for k in range(len(obj.get("values") or []))]
    elif t == "array":
        n = len(obj.get("values") or [])
        out += [f"{i}[{k}]" for k in range(n)] + [f"{i}#{k}" for k in range(n)]
    elif t == "tree":
        def walk(node, parent=None):
            if not node:
                return
            nid = str(node.get("id", node.get("label")))
            out.append(nid)
            if parent:
                out.append(f"{parent}-{nid}")
            for c in node.get("children") or []:
                walk(c, nid)
        walk(obj.get("root"))
    elif t == "math":
        out += [f"{i}.{term.get('id')}" for term in obj.get("terms") or []]
    elif t == "code":
        out += [f"{i}:{k + 1}" for k in range(len(obj.get("lines") or []))]
    return out


STRETCH = re.compile(r"^Scene (\d+) beat (\d+): the edge (\S+) now stretches")


def _unique_ids(video: Video) -> list[str]:
    """An object added under an id that's still on screen (two equations both called "m") gets its
    own id, and the later references move to it: otherwise the engine takes the old object over and
    the parts they share leave the old picture. A reference made while the camera is in the old
    object's scene (a recap visiting it) still means the old one. Changes `video` in place."""
    done = []
    split = re.compile(r"^([^.\[#:]+)(.*)$")  # "m.t4" -> "m", ".t4"; "a[3]" -> "a", "[3]"
    versions: dict[str, list[list]] = {}  # storyboard id -> [[actual id, home scene], ...], newest last
    live: set[str] = set()  # actual ids on screen (every copy, not just the newest)
    taken = {o.get("id") for sc in video.scenes for b in sc.beats for a in b.actions
             for o in (a.get("objs") or ([a["obj"]] if a.get("obj") else [])) if isinstance(o, dict)}

    def pick(base, view):
        vs = versions.get(base)
        if not vs:
            return None
        here = [v for v in vs if v[1] == view]
        return (here or vs)[-1]

    def resolve(ref, view):
        if not isinstance(ref, str) or not (m := split.match(ref)):
            return ref
        v = pick(m[1], view)
        return v[0] + m[2] if v else ref

    for si, sc in enumerate(video.scenes, 1):
        view = si
        for b in sc.beats:
            for a in b.actions:
                do = a.get("do")
                if do == "camera":
                    view = a["scene"] if isinstance(a.get("scene"), int) else si if a.get("reset") else view
                for k in ("id", "a", "b", "array", "target", "on"):
                    if do != "add" and k in a:
                        a[k] = resolve(a[k], view)
                for k in ("ids", "focus"):
                    if isinstance(a.get(k), list):
                        a[k] = [resolve(x, view) for x in a[k]]
                if do == "add":
                    for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if not isinstance(o, dict):
                            continue
                        for k in ("from", "to", "on", "follow", "target"):
                            if k in o:
                                o[k] = resolve(o[k], view)
                        oid = o.get("id")
                        if any(v[0] in live for v in versions.get(oid, [])):
                            n = 2
                            while f"{oid}_{n}" in taken:
                                n += 1
                            new = f"{oid}_{n}"
                            taken.add(new)
                            o["id"] = new
                            versions[oid].append([new, si])
                            live.add(new)
                            done.append(f"scene {si}: a second {oid!r} added while the first was on screen is now {new!r}")
                        elif oid:
                            versions[oid] = [[oid, si]]
                            live.add(oid)
                if do == "exit" and isinstance(a.get("id"), str):
                    live.discard(a["id"])
                if do == "move" and isinstance(a.get("id"), str):
                    for vs in versions.values():
                        for v in vs:
                            if v[0] == a["id"]:
                                v[1] = si
    return done


AWAY = re.compile(r"^Scene (\d+) beat (\d+): \S+ uses '([^']+)', which is in scene \d+'s region")


def bring_along(video: Video) -> list[str]:
    """A scene that goes on with something from an earlier one, without moving it over, left it in the old
    scene's part of the canvas: the camera backed off to fit both, and the row was a strip in the corner. It
    comes along on the first word of the line that needs it, to where it stood. In place."""
    done: list[str] = []
    seen = set()
    for _ in range(20):
        hit = next(((int(m[1]), int(m[2]), m[3]) for f in static_check(video) for m in [AWAY.match(f)] if m and (m[1], m[3]) not in seen), None)
        if not hit:
            break
        si, bi, ref = hit
        seen.add((str(si), ref))
        spot = None  # the thing it's part of, while it's on screen: [id, x, y]
        for n, sc in enumerate(video.scenes[:si], 1):
            for a in (a for k, b in enumerate(sc.beats, 1) if n < si or k < bi for a in b.actions):
                for o in _made(a):
                    if ref in _ids_made(o) and o.get("type") not in ("edge", "arrow", "pointer") and o.get("on") is None:
                        spot = [o["id"], o.get("x"), o.get("y")]
                if spot and a.get("id") == spot[0]:
                    if a.get("do") in ("exit", "become"):
                        spot = None if a["do"] == "exit" or ref not in _ids_made(a.get("obj") or {}) else spot
                    elif a.get("do") == "move" and a.get("on") is None:
                        spot = [spot[0], a.get("x", spot[1]), a.get("y", spot[2])]
        beat = video.scenes[si - 1].beats[bi - 1]
        if not spot or not all(isinstance(v, (int, float)) for v in spot[1:]) or not beat.narration.split():
            continue
        beat.actions.insert(0, {"do": "move", "at": beat.narration.split()[0], "id": spot[0], "x": spot[1], "y": spot[2]})
        done.append(f"scene {si} beat {bi}: {spot[0]} comes along from the scene before")
    return done


def auto_fix(video: Video) -> tuple[Video, list[str]]:
    """Mechanical fixes applied before a video ships, whatever the repair rounds left behind.
    An object added under an id that's still on screen gets its own id (_unique_ids). A line whose
    ends end up in different scenes would streak across the canvas between them, so it exits on the
    same word that moves its end away."""
    video = video.model_copy(deep=True)
    done = _unique_ids(video) + bring_along(video)
    for _ in range(20):  # each exit can expose the next stretched line
        hit = next((m for f in static_check(video) for m in [STRETCH.match(f)] if m), None)
        if not hit:
            break
        si, bi, eid = int(hit.group(1)), int(hit.group(2)), hit.group(3)
        beat = video.scenes[si - 1].beats[bi - 1]
        k = next((i for i, a in enumerate(beat.actions) if a.get("do") == "move" and a.get("at")), None)
        if k is None:
            k = next((i for i, a in enumerate(beat.actions) if a.get("at")), None)
        if k is None:
            break
        # the line leaves on the same word, just before its end starts to travel
        beat.actions.insert(k, {"do": "exit", "id": eid, "at": beat.actions[k]["at"]})
        done.append(f"scene {si} beat {bi}: line {eid} exits as its end moves to another scene")
    return video, done


# what narration calls a symbol on screen: a matrix (capital letter), a vector or scalar (these
# lowercase letters; "a" is the article), lambda
SYMBOL_LOWER = set("bcpquvwxyk")
# after a sentence-initial "A", these mean A is the matrix ("A has…"), not the article ("A matrix…")
MATRIX_VERBS = {"has", "is", "times", "equals", "maps", "sends", "reflects", "rotates", "stretches", "acts", "and", "or",
                "must", "can", "would", "will", "does", "gives", "becomes", "transpose", "inverse", "squared", "minus", "plus"}
NOT_MATRIX = {"am", "will", "think", "have", "know", "said", "can", "need", "want", "mean", "was", "had"}  # "I" the pronoun


def _narrated_symbols(narration: str) -> set[str]:
    words = narration.split()
    out = set()
    for i, raw in enumerate(words):
        w = re.sub(r"^[^\w]+|[^\w]+$", "", raw)
        nxt = re.sub(r"[^\w]", "", words[i + 1]).lower() if i + 1 < len(words) else ""
        start = i == 0 or words[i - 1][-1:] in ".?!:"
        if w.lower() == "lambda":
            out.add("λ")
        elif len(w) == 1 and w.isupper():
            if w == "A" and start and nxt.isalpha() and len(nxt) > 1 and nxt not in MATRIX_VERBS:
                continue  # "A matrix is…": the article
            if w == "I" and nxt in NOT_MATRIX:
                continue
            out.add(w)
        elif len(w) == 1 and w in SYMBOL_LOWER:
            out.add(w)
    return out


def _shown_symbols(text: str) -> set[str]:
    """The letters an on-screen label or equation shows: "A", "\\mathbf x", "x_1", "Ax", "λ = 2"."""
    t = re.sub(r"\\lambda\b", " λ ", str(text)).replace("ℝ", " R ").replace("\\mathbb{R}", " R ")
    t = re.sub(r"\\(?:mathbf|vec|hat|bar|boldsymbol|mathrm|text)\b", " ", t)
    t = re.sub(r"\\[A-Za-z]+", " ", t)
    out = set("λ" if "λ" in t else "")
    for tok in re.findall(r"[A-Za-z]+", t):
        if len(tok) == 1:
            out.add(tok)
        elif len(tok) <= 3 and all(c in SYMBOL_LOWER or c.isupper() for c in tok):
            out.update(tok)  # Ax, APx, cu: a product of symbols
    return out


def _unshown(video: Video) -> list[str]:
    """Beats whose narration names a symbol (A, x, λ…) that nothing on screen shows during the beat:
    a viewer can't follow "multiply A by x" with no A in sight."""
    shows: dict[str, set[str]] = {}  # live object id -> symbols it shows
    home: dict[str, int] = {}
    parts: dict[str, list[str]] = {}
    fails = []

    def gone(i):
        for m in parts.pop(i, [i]):
            shows.pop(m, None)
        shows.pop(i, None)

    for si, sc in enumerate(video.scenes, 1):
        view = si
        told: set[str] = set()
        for bi, b in enumerate(sc.beats, 1):
            seen: set[str] = set()

            def look():
                seen.update(*(v for k, v in shows.items() if home.get(k) == view))

            look()
            for a in b.actions:
                do = a.get("do")
                if _made(a):
                    for o in _made(a):
                        if not o.get("id"):
                            continue
                        i = o["id"]
                        if o.get("type") == "math":
                            parts[i] = [f"{i}.{t.get('id')}" for t in o.get("terms") or []]
                            for t in o.get("terms") or []:
                                shows[f"{i}.{t.get('id')}"] = _shown_symbols(t.get("tex", ""))
                                home[f"{i}.{t.get('id')}"] = si
                        elif o.get("type") == "axes":
                            shows[i] = _shown_symbols(" ".join(map(str, o.get("labels") or [])))
                        else:
                            shows[i] = _shown_symbols(" ".join(str(o.get(k) or "") for k in ("text", "label", "tag"))
                                                      + " " + " ".join(map(str, o.get("values") or [])))
                        home[i] = si
                elif do == "math" and a.get("id"):
                    i = a["id"]
                    gone(i)
                    parts[i] = [f"{i}.{t.get('id')}" for t in a.get("terms") or []]
                    for t in a.get("terms") or []:
                        shows[f"{i}.{t.get('id')}"] = _shown_symbols(t.get("tex", ""))
                        home[f"{i}.{t.get('id')}"] = home.get(i, si)
                    shows[i] = set()
                elif do == "morph" and a.get("id") in shows and (a.get("text") is not None or a.get("label") is not None):
                    shows[a["id"]] = shows[a["id"]] | _shown_symbols(str(a.get("text") or a.get("label") or ""))
                elif do == "exit" and a.get("id"):
                    look()  # it was on screen until it left
                    gone(a["id"])
                elif do == "move" and a.get("id"):
                    for m in parts.get(a["id"], []) + [a["id"]]:
                        home[m] = si
                elif do == "camera":
                    if a.get("scene") is not None and isinstance(a.get("scene"), int):
                        view = a["scene"]
                    elif a.get("reset"):
                        view = si
                look()
            told -= seen
            missing = _narrated_symbols(b.narration) - seen - told  # said once: fixing the first use shows it for the rest
            told |= missing
            if missing:
                names = ", ".join(sorted(missing))
                fails.append(f"Scene {si} beat {bi}: the narration names {names} but nothing on screen shows or labels "
                             f"{'it' if len(missing) == 1 else 'them'}, so a viewer can't tell what it means. While it's talked "
                             f"about, keep {names} on screen and labeled (a matrix gets an \"A =\" term or tag beside it; "
                             f"don't exit it yet, or move it into this scene).")
    return fails


def _pointer_pairs(video: Video) -> list[str]:
    """Two pointers on one array that have moved together (the same step in the same beat, or one
    following the other) work as a pair (i and i+1 checking neighbors) and must keep moving together
    (RULES: pointers that work as a pair): one moving while its partner stays behind, or the two
    passing each other, looks like a mistake; landing on one box is noted. Pointers that move
    independently (j sweeping past i in a nested loop, lo and mid in a binary search) aren't checked."""
    fails = []
    cell = re.compile(r"^(.*)\[(-?\d+)\]$")
    where_at: dict[str, tuple[str, int]] = {}  # pointer id -> (array, index)
    follows: dict[str, tuple[str, int]] = {}  # follower id -> (leader id, offset)
    paired: set[tuple[str, str]] = set()

    def same_array(state):
        ids = sorted(state)
        return [(x, y) for x in ids for y in ids if x < y and state[x][0] == state[y][0]]

    for si, sc in enumerate(video.scenes, 1):
        for bi, b in enumerate(sc.beats, 1):
            start = dict(where_at)
            moved: set[str] = set()
            groups: list[list[dict]] = []  # actions on the same word fire together
            for a in b.actions:
                if groups and a.get("at") and a.get("at") == groups[-1][0].get("at"):
                    groups[-1].append(a)
                else:
                    groups.append([a])
            for group in groups:
                before = dict(where_at)
                for a in group:
                    objs = a.get("objs") or ([a["obj"]] if a.get("obj") else [])
                    for o in objs if a.get("do") == "add" else []:
                        if isinstance(o, dict) and o.get("type") == "pointer" and (m := cell.match(str(o.get("target", "")))):
                            where_at[o["id"]] = (m[1], int(m[2]))
                            if o.get("follow"):
                                follows[o["id"]] = (o["follow"], int(o.get("offset") or 1))
                                paired.add(tuple(sorted((o["id"], o["follow"]))))
                    if a.get("do") == "pointer" and (m := cell.match(str(a.get("target", "")))):
                        where_at[a["id"]] = (m[1], int(m[2]))
                        moved.add(a["id"])
                        for f, (lead, off) in follows.items():
                            if lead == a["id"] and f in where_at:
                                where_at[f] = (m[1], int(m[2]) + off)
                                moved.add(f)
                    if a.get("do") == "exit" and a.get("id") in where_at:
                        where_at.pop(a["id"])
                for x, y in same_array(where_at):
                    if (x, y) not in paired or x not in before or y not in before:
                        continue
                    i0, j0, i1, j1 = before[x][1], before[y][1], where_at[x][1], where_at[y][1]
                    if (i0, j0) == (i1, j1):
                        continue
                    tag = f"Scene {si} beat {bi}: the pair {x!r} and {y!r} on {where_at[x][0]!r} (\"{group[0].get('at', '')}\")"
                    if (i0 - j0) * (i1 - j1) < 0:
                        fails.append(f"{tag} pass each other ({i0},{j0} -> {i1},{j1}). Move them together on the same word, "
                                     f"or give one \"follow\" so it rides along.")
                    elif i1 == j1:
                        fails.append(f"{MINOR}{tag} land on the same box ({i1}) for a moment. Unless that's the point, move "
                                     f"them together on the same word, or give one \"follow\".")
            for x, y in same_array(where_at):
                if x not in start or y not in start or start[x][0] != start[y][0]:
                    continue
                dx, dy = where_at[x][1] - start[x][1], where_at[y][1] - start[y][1]
                if (x, y) in paired and (x in moved) != (y in moved):
                    left = y if x in moved else x
                    fails.append(f"Scene {si} beat {bi}: {x!r} and {y!r} move as a pair on {where_at[x][0]!r}, but only one moved "
                                 f"and {left!r} was left behind (now {where_at[x][1]},{where_at[y][1]}). Move both, or give "
                                 f"{left!r} \"follow\" so it rides along.")
                    paired.discard((x, y))  # reported once; it's no longer moving as a pair
                elif x in moved and y in moved:
                    if dx == dy != 0:
                        paired.add((x, y))  # the same step together: a pair from here on
                    else:
                        paired.discard((x, y))
    return fails


VARIANT_SYSTEM = """\
A learner just missed a quick check in a lesson video, then rewatched the part of the scene that
answers it. Write ONE new multiple-choice question on the same idea from another angle (other
numbers, another case, or the idea run backward) so that remembering the first question's answer
doesn't answer it. 3-4 choices, the wrong ones real misconceptions; "answer" is the exact text of
the right choice; "explanation" is two or three plain sentences saying why. Math as inline LaTeX in
$…$. Use American English. Reply with one JSON object and nothing else:
{"question": str, "choices": [str], "pictures": [str], "answer": str, "explanation": str}

""" + pictures.JSON_RULES


def check_variant(lesson: Lesson, si: int) -> SceneCheck:
    """The second question for scene `si`'s check (written by the storyboard, or now for an older video)."""
    sc = lesson.video.scenes[si]
    if sc.check.variant:
        return sc.check.variant
    first = sc.check.model_dump(exclude={"variant"})
    prompt = (f"Lesson: {lesson.title}\nScene: {sc.heading}\nWhat the scene says:\n"
              + "\n".join(b.narration for b in sc.beats) + f"\n\nThe question they missed:\n{json.dumps(first, ensure_ascii=False)}")
    for _ in range(2):
        got = SceneCheck.model_validate(_ask_json(VARIANT_SYSTEM, prompt, effort="low", tier="light", step="checks"))
        if got.answer in got.choices and got.question.strip() != sc.check.question.strip():
            return got.model_copy(update={"variant": None})
    raise llm.LLMError("the new question didn't hold together (its answer isn't one of its choices)")


def _predict_fails(si: int, sc: MotionScene) -> list[str]:
    """A concept scene asks the learner to work its answer out before its payoff (see schema.Predict)."""
    where = f"Scene {si} ({sc.heading})"
    asks = [bi for bi, b in enumerate(sc.beats) if b.predict]
    pay = next((bi for bi, b in enumerate(sc.beats) if any(a.get("do") == "payoff" for a in b.actions)), None)
    fails = []
    if len(asks) > 1:
        fails.append(f"{where} has {len(asks)} predict prompts; give it one, on the beat that asks the key question.")
    if sc.kind != "concept":
        if asks:
            fails.append(f"{where}: only concept scenes have a predict prompt.")
        return fails
    if pay is None:
        return fails  # the payoff count is reported on its own
    if not asks:
        fails.append(f"{where} has no predict prompt. Rewrite the line before its payoff that asks the key question out "
                     f"loud (or add one), with this under its actions: {script.ASK_FORM}")
    elif asks[0] >= pay:
        fails.append(f"{where}: the predict prompt is on beat {asks[0] + 1}, but the payoff lands on beat {pay + 1}. "
                     f"Put it on the beat that asks the question, before the payoff.")
    for bi in asks:
        p = sc.beats[bi].predict
        if p.choices and p.answer not in p.choices:
            fails.append(f"Scene {si} beat {bi + 1}: the predict answer isn't one of its choices.")
        if not p.choices and not p.answer:
            fails.append(f"Scene {si} beat {bi + 1}: the predict prompt has no right answer. Write {script.ASK_FORM}")
        elif not p.choices and (len(p.answer.split()) > 3 or re.search(r"[$\\]", p.answer)):
            fails.append(f"Scene {si} beat {bi + 1}: the learner has to type \"{p.answer}\"; a typed answer is a plain number or "
                         f"one to three plain words. Ask for something shorter, or offer choices.")
        if p.choices and not 2 <= len(p.choices) <= 4:
            fails.append(f"Scene {si} beat {bi + 1}: a predict prompt has 2-4 choices, not {len(p.choices)}.")
    return fails


def _unasked(video: Video) -> list[int]:
    """The concept scenes (1-based) that give their answer away: no question comes before the payoff."""
    out = []
    for n, sc in enumerate(video.scenes, 1):
        pay = next((bi for bi, b in enumerate(sc.beats) if any(a.get("do") == "payoff" for a in b.actions)), len(sc.beats))
        if sc.kind == "concept" and not any(b.predict for b in sc.beats[:pay]):
            out.append(n)
    return out


def _make_ask(video: Video, mend, log=lambda m: None) -> Video:
    """Send each scene that still doesn't ask before its answer back on its own, with only that to fix (among
    a scene's other failures it was easy to pass over)."""
    for n in _unasked(video):
        log(f"Adding the question scene {n} still doesn't ask before its answer")
        fixed = mend(video, _predict_fails(n, video.scenes[n - 1]) or [f"Scene {n} asks nothing before its answer. Add {script.ASK_FORM}"], log=log)
        if n not in _unasked(fixed):
            video = fixed
    return video


def static_check(video: Video) -> list[str]:
    """The rules that can be checked from the storyboard alone."""
    fails = _pointer_pairs(video)
    scenes = video.scenes
    if video.format == "vertical":
        from .shorts import short_fails
        fails += short_fails(video)
    else:
        if scenes[0].kind != "hook":
            fails.append("Scene 1 must be the hook (kind \"hook\").")
        if scenes[-1].kind != "recap":
            fails.append("The last scene must be a recap (kind \"recap\") replaying the key transforms.")
    known: set[str] = set()
    home: dict[str, int] = {}  # object id -> the scene (1-based) whose region it's in
    groups: dict[str, list[str]] = {}
    edges: dict[str, tuple[str, str]] = {}  # edge id -> (from, to)
    stretched: set[str] = set()
    axes_ids: dict[str, dict] = {}  # axes object id -> its spec (for placing things on it)
    live: dict[str, int] = {}  # added object id -> the scene it was added in, until it exits
    palette = set(video.palette)
    for si, sc in enumerate(scenes, 1):
        view = si  # the scene region the camera is showing
        payoffs = sum(1 for b in sc.beats for a in b.actions if a.get("do") == "payoff")
        if sc.kind == "concept" and payoffs != 1:
            fails.append(f"Scene {si} ({sc.heading}) has {payoffs} payoffs; a concept scene has exactly one.")
        if sc.kind == "concept" and not sc.check:
            fails.append(f"Scene {si} ({sc.heading}) needs a check question.")
        if sc.kind == "concept" and not sc.misconception.strip():
            fails.append(f"Scene {si} ({sc.heading}) has no \"misconception\": give it the wrong idea a beginner "
                         f"holds about it (a wrong: line), offer it among the ask: choices if it has them, and show it "
                         f"tried on screen and breaking.")
        if sc.check and sc.check.answer not in sc.check.choices:
            fails.append(f"Scene {si} check: the answer isn't one of the choices.")
        if sc.check and sc.check.variant and sc.check.variant.answer not in sc.check.variant.choices:
            fails.append(f"Scene {si} check: the variant's answer isn't one of its choices.")
        fails += _predict_fails(si, sc)
        added = [o for b in sc.beats for a in b.actions for o in _made(a) if o.get("type") not in ("edge", "arrow", "title", "outline")]
        for o in added:  # a picture by a name the icon set doesn't have would draw a question mark
            if o.get("type") == "icon" and not icons.exists(str(o.get("icon", ""))):
                fails.append(f"Scene {si}: no icon called \"{o.get('icon')}\" (icon {o.get('id')}). "
                             f"Close ones: {', '.join(icons.suggest(str(o.get('icon', '')))) or 'none'}.")
            if o.get("type") == "prop" and not _model_ok(o.get("model", "")):
                fails.append(f"Scene {si}: there's no solid called \"{o.get('model')}\" (prop {o.get('id')}); use one from the models list.")
        for b in sc.beats:
            for a in b.actions:
                if a.get("do") == "morph" and a.get("icon") is not None and not icons.exists(str(a["icon"])):
                    fails.append(f"Scene {si}: morph {a.get('id')} into icon \"{a['icon']}\": there's no icon by that name. "
                                 f"Close ones: {', '.join(icons.suggest(str(a['icon']))) or 'none'}.")
        colored = [o for o in added if o.get("color") in palette]
        if len(added) >= 5 and len(colored) / len(added) > 0.6:
            fails.append(f"{MINOR}Scene {si} ({sc.heading}): {len(colored)} of {len(added)} objects carry a palette color, so "
                         f"the accent marks nothing. Make most of them ink or muted and color only the ones that are the concept.")
        for bi, b in enumerate(sc.beats, 1):
            where = f"Scene {si} beat {bi}"
            if not b.teach.strip():
                fails.append(f"{where}: 'teach' is empty (say what is being taught).")
            if len(b.narration.split()) > 34:
                fails.append(f"{where}: narration is {len(b.narration.split())} words; split it into one-idea beats.")
            if not b.actions:
                fails.append(f"{where}: nothing moves. Every beat needs at least one action.")
            # spoken-word gaps between actions (ENGRAM_WORD_GAP words). The beat after a payoff may hold
            # twice as long: the result sits still while the narration says what it means
            landed = bi > 1 and any(a.get("do") == "payoff" for a in sc.beats[bi - 2].actions)
            # a short moves faster: something new every few words, like a feed expects
            gap = (5 if video.format == "vertical" else settings.word_gap) * (2 if landed else 1)
            words = b.narration.split()
            normed = [re.sub(r"[^\w]+", "", w.lower()) for w in words]
            anchors = []
            for a in b.actions:
                ph = _norm_words(str(a.get("at", "")))
                for i in range(len(normed) - len(ph) + 1):
                    if ph and normed[i : i + len(ph)] == ph:
                        anchors.append(i)
                        break
            marks = sorted(set(anchors)) + [len(words)]
            prev = 0
            for m in marks:
                if m - prev > gap:  # a little long is polish; half as long again is a stalled picture
                    fails.append(f"{'' if m - prev > gap * 1.5 or video.format == 'vertical' else MINOR}{where}: {m - prev} words with nothing new: \"{' '.join(words[prev:m])}\". "
                                 f"Anchor an action inside that stretch (a focus shift, a build step, a morph, a camera move).")
                prev = m
            for a in b.actions:
                do = a.get("do")
                if a.get("at") and not _phrase_in(a["at"], b.narration):
                    fails.append(f"{where}: 'at' phrase {a['at']!r} isn't in the narration.")
                if do == "become":
                    live.pop(a.get("id"), None)
                if _made(a):
                    for obj in _made(a):
                        if obj.get("type") in ("text", "title") and len(str(obj.get("text", "")).split()) > 5:
                            fails.append(f"{where}: on-screen text {obj.get('text')!r} is a sentence; keep labels to 5 words (a caption can hold a short line).")
                        if obj.get("type") == "caption" and len(str(obj.get("text", "")).replace("**", "").split()) > 12:
                            fails.append(f"{where}: caption {obj.get('text')!r} is too long; keep captions to 12 words.")
                        if obj.get("type") == "title" and sc.kind == "concept":
                            fails.append(f"{where}: kinetic titles belong in the hook or recap, not an explanation scene.")
                        # objects are made in list order, so axes earlier in this same add already count
                        ax = axes_ids.get(obj["on"]) if obj.get("on") is not None else None
                        if obj.get("on") is not None and ax is None:
                            fails.append(f"{where}: {obj.get('id')!r} is placed on {obj['on']!r}, which isn't an axes or space added before it.")
                        fw, fh = video.frame
                        for k, lo, hi in (("x", round(fw * 0.05), round(fw * 0.95)), ("y", round(fh * 0.05), round(fh * 0.95))):
                            v = obj.get(k)
                            if not isinstance(v, (int, float)):
                                continue
                            if obj.get("on") is not None:
                                # x, y are plane coordinates: check where they land in pixels
                                o_ = ax.get(k) if ax else None
                                if not isinstance(o_, (int, float)):
                                    continue
                                u = ax.get("unit") if isinstance(ax.get("unit"), (int, float)) and ax.get("unit") else 90
                                v = o_ + v * u if k == "x" else o_ - v * u
                            if not lo <= v <= hi and video.format == "vertical":  # (a wide video's camera frames whatever is there)
                                shown = f"{k}={obj.get(k)} (pixel {v:g})" if obj.get("on") is not None else f"{k}={v}"
                                fails.append(f"{where}: {obj.get('id')} {shown} is outside the safe area ({lo}-{hi}).")
                        if obj.get("type") in ("axes", "space"):
                            axes_ids[obj.get("id")] = obj
                        c = obj.get("color")
                        if c and c not in ("ink", "muted") and c not in palette and c not in ("c1", "c2", "c3", "c4"):
                            fails.append(f"{where}: color {c!r} isn't in the palette.")
                        if do == "become" and "values" not in obj and obj.get("type") in ("array", "blocks"):
                            n = sum(1 for m in groups.get(a.get("id"), []) if "[" in m)  # it takes over the row's values
                            obj = {**obj, "values": [""] * n}
                        made = _ids_made(obj)
                        # an id that's still on screen can't be added again: the engine takes the old
                        # object over, and terms it shares with the new one leave the scene they were in
                        # (8 x 8 = 64 lost its 8 x 8 to a later equation also called "m")
                        if obj.get("id") in live:
                            fails.append(f"{where}: adds {obj.get('id')!r}, but the {obj.get('id')!r} added in scene "
                                         f"{live[obj.get('id')]} is still there. Give the new object its own id (or "
                                         f"exit the old one first, or transform the old one instead of adding).")
                        live[obj.get("id")] = si
                        known.update(made)
                        groups[obj.get("id")] = made
                        if obj.get("type") == "edge":
                            edges[obj.get("id")] = (obj.get("from"), obj.get("to"))
                        for m in made:
                            if "-" in m and obj.get("type") == "tree":
                                a_, _, b_ = m.partition("-")
                                edges[m] = (a_, b_)
                        for m in made:
                            home[m] = si
                if do == "pointer" and a.get("target") and a.get("id"):  # the engine makes it where it points, on its first use there
                    known.add(a["id"])
                    live[a["id"]] = si
                    home[a["id"]] = home.get(a["target"], si)
                refs = list(a.get("ids") or []) + [a.get(k) for k in ("id", "a", "b", "array", "target") if a.get(k)]
                if do == "move" and a.get("on") is not None and axes_ids.get(a["on"]) is None:
                    fails.append(f"{where}: {a.get('id')!r} is placed on {a['on']!r}, which isn't an axes object added before it.")
                if do == "insert" and a.get("array") in groups:  # the row is one longer from here on
                    row = a["array"]
                    k = sum(1 for m in groups[row] if m.startswith(f"{row}["))
                    more = [f"{row}[{k}]"] + ([f"{row}#{k}"] if f"{row}#0" in known else [])
                    groups[row] += more
                    known.update(more)
                    home.update({m: home.get(row, si) for m in more})
                if do == "become":
                    refs = [a["id"]] if a.get("id") else []
                if do == "shot":
                    refs = list(a.get("focus") or [])
                    view = si
                if do == "camera":
                    refs = list(a.get("focus") or [])
                    n = a.get("scene")
                    if n is not None and not (isinstance(n, int) and 1 <= n <= si):
                        fails.append(f"{where}: camera scene {n!r} must be an earlier-or-current scene number, 1 to {si}.")
                    elif n is not None:
                        view = n
                    elif a.get("reset"):
                        view = si
                for r in refs:
                    # a pointer may step one slot past either end of an array (an index out of bounds,
                    # drawn as an empty slot): "a[8]" of an 8-box array is fine, "a[12]" isn't
                    past = re.match(r"^(.*)\[(-?\d+)\]$", str(r)) if do in ("pointer", "focus") else None
                    if past and r not in known and f"{past[1]}[0]" in known and (int(past[2]) == -1 or f"{past[1]}[{int(past[2]) - 1}]" in known):
                        continue
                    if do != "add" and r not in known:
                        fails.append(f"{where}: {do} refers to {r!r}, which hasn't been added yet.")
                    elif do not in ("add", "move", "relayout") and r in home and home[r] != view:
                        fails.append(f"{where}: {do} uses {r!r}, which is in scene {home[r]}'s region, not on screen. "
                                     f"Move it into this scene first (move a whole tree/array/equation by its id), "
                                     f"or in the recap visit it with camera {{scene: {home[r]}}}.")
                if do == "exit" and a.get("id"):
                    edges.pop(a["id"], None)  # an exited line no longer follows its ends
                    live.pop(a["id"], None)
                if do == "move" and a.get("id"):
                    for m in groups.get(a["id"], [a["id"]]):
                        home[m] = si
                if do == "relayout" and a.get("root"):
                    made = _ids_made({"type": "tree", "id": a.get("id"), "root": a["root"]})
                    known.update(made)
                    for old_id in groups.get(a.get("id"), []):
                        edges.pop(old_id, None)
                    groups[a.get("id")] = made
                    for m in made:
                        if "-" in m:
                            x_, _, y_ = m.partition("-")
                            edges[m] = (x_, y_)
                    for m in made:
                        home[m] = si
                for eid, (x, y) in edges.items():
                    if eid not in stretched and x in home and y in home and home[x] != home[y]:
                        stretched.add(eid)
                        fails.append(f"{where}: the edge {eid} now stretches from scene {home[x]} to scene {home[y]}. "
                                     f"Move the whole tree/graph (by its id) instead of single nodes.")
                if do == "math":
                    terms = [f"{a.get('id')}.{t.get('id')}" for t in a.get("terms") or []]
                    known.update(terms)
                    for m in terms:
                        home[m] = home.get(a.get("id"), si)
                    groups[a.get("id")] = [a.get("id"), *terms]
    return fails + _unshown(video)


# ---------------------------------------------------------------- rendering


def _server_url(token: str) -> tuple[str, object | None]:
    """The running engram server, or a temporary one in this process. The running one has to have this
    draft: another engram on the port, with its own data folder, would draw nothing."""
    import urllib.request

    url = f"http://{settings.host}:{settings.port}"
    try:
        urllib.request.urlopen(f"{url}/api/drafts/{token}", timeout=2)
        return url, None
    except Exception:
        pass
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config("engram.server:app", host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    return f"http://127.0.0.1:{port}", server




def render(video: Video, title: str, out: Path, only: set[int] | None = None, since: int = 0) -> dict:
    """Draw every moment the picture comes to rest and measure it. `only` keeps to those scenes (0-based),
    after a repair that left the others alone; `since` to the beats from that one on (0-based, in each
    scene), when nothing before it changed."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    from playwright.sync_api import sync_playwright

    DRAFTS.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:12]
    (DRAFTS / f"{token}.json").write_text(json.dumps({"id": f"draft-{token}", "title": title, "summary": "", "video": video.model_dump(exclude_none=True)}), encoding="utf-8")
    if out.exists():
        shutil.rmtree(out)
    (out / "frames").mkdir(parents=True)
    base, server = _server_url(token)
    try:
        with sync_playwright() as pw:
            browser = launch(pw, args=GPU)
            fw, fh = video.frame
            size = {"width": fw * 2 // 3, "height": fh * 2 // 3}  # sharp enough to judge the thinnest text
            page = browser.new_page(viewport=size)
            page.goto(f"{base}/film.html#draft-{token}")
            page.wait_for_function("window.__film?.ready || window.__filmError", timeout=60000)
            err = page.evaluate("window.__filmError")
            if err:
                raise llm.LLMError(f"the film page failed: {err[:300]}")
            info = page.evaluate("({duration: __film.duration, beats: __film.beats, events: __film.events, texts: __film.texts, warnings: __film.warnings || []})")
            frames = []
            for t in _rest_times([b for b in info["beats"] if (only is None or b["scene"] in only) and b["beat"] >= since]):
                llm.check_stop()
                try:  # the measurements are advisory: a frame that hangs is skipped, not a failed render
                    page.evaluate(f"__film.seek({t})")
                    path = out / "frames" / f"{round(t * 100):06d}.png"
                    page.screenshot(path=str(path), timeout=10000)
                    frames.append({"t": t, "file": str(path), **page.evaluate("__film.layout()")})
                except Exception:
                    pass
            browser.close()
    finally:
        (DRAFTS / f"{token}.json").unlink(missing_ok=True)
        if server is not None:
            server.should_exit = True

    # frame-to-frame change
    prev = None
    for f in frames:
        im = Image.open(f["file"]).convert("L").resize((fw // 12, fh // 12))
        f["diff"] = 0.0 if prev is None else ImageStat.Stat(ImageChops.difference(im, prev)).mean[0]
        prev = im

    # contact sheets: one per scene, a frame at each event (+0.4s) and each beat's end
    sheets, shots = [], frames
    by_scene: dict[int, list[tuple[float, str]]] = {}
    for b in info["beats"]:
        marks = [(m["t"] + 0.4, f"s{b['scene'] + 1} b{b['beat'] + 1} · {m['do']} \"{m['at']}\"") for m in b["moves"]]
        marks.append((b["end"] - 0.1, f"s{b['scene'] + 1} b{b['beat'] + 1} · end"))
        by_scene.setdefault(b["scene"], []).extend(marks)
    for si, marks in sorted(by_scene.items()):
        if not shots or only is not None and si not in only:
            continue
        cells = []
        for tm, label in marks[:24]:
            f = min(shots, key=lambda x: abs(x["t"] - tm))
            cells.append((f["file"], f"{f['t']:.1f}s {label}"))
        cw, ch = fw // 3, fh // 3
        cols = 4 if fw > fh else 6  # a vertical short's tall frames: more to a row
        rows = (len(cells) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cw, rows * (ch + 30)), "white")
        draw = ImageDraw.Draw(sheet)
        for n, (file, label) in enumerate(cells):
            x, y = (n % cols) * cw, (n // cols) * (ch + 30)
            sheet.paste(Image.open(file).convert("RGB").resize((cw, ch)), (x, y))
            draw.text((x + 8, y + ch + 4), label[: 90 if fw > fh else 50], fill=(20, 20, 20))
        path = out / f"scene-{si + 1:02d}.png"
        sheet.save(path)
        sheets.append(str(path))
    return {**info, "frames": frames, "sheets": sheets, "layout": frames}


def _rest_times(beats: list[dict]) -> list[float]:
    """When the picture should be at rest: each line's end, and ~1.2s after each move that isn't already
    near it (the big moves settle in 34 frames). Two within half a second are one."""
    out = set()
    for b in beats:
        out.add(max(0.0, round(b["end"] - 0.12, 2)))
        for m in b["moves"]:
            if m["t"] + 1.2 < b["end"] - 0.4:
                out.add(round(m["t"] + 1.2, 2))
    kept: list[float] = []
    for t in sorted(out, reverse=True):
        if not kept or kept[-1] - t >= 0.5:
            kept.append(t)
    return kept[::-1]


def _contrast(file: str, box: list[float]) -> float | None:
    """WCAG contrast inside a text box: the glyphs are one end of the luminance range, the ground
    the other (after motion-skills' check.js, MIT)."""
    from PIL import Image

    im = Image.open(file).convert("RGB")
    x, y, w, h = box
    x0, y0, x1, y1 = max(0, int(x)), max(0, int(y)), min(im.width, int(x + w + 1)), min(im.height, int(y + h + 1))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    lin = lambda v: v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    lum = sorted(0.2126 * lin(r / 255) + 0.7152 * lin(g / 255) + 0.0722 * lin(b / 255)
                 for r, g, b in im.crop((x0, y0, x1, y1)).get_flattened_data())
    # thin glyphs ("=", "-") cover only a few percent of their box, so take the extremes
    lo, hi = lum[int(len(lum) * 0.005)], lum[int(len(lum) * 0.995)]
    return (hi + 0.05) / (lo + 0.05)


def layout_check(film: dict) -> list[str]:
    """Text cut off by the frame, colliding with another object, too small, or low in contrast,
    measured on the filmstrip's rest frames. One finding per problem, at its first time."""
    fails, seen = [], set()
    beats = film["beats"]
    what = {"cut": "runs off the frame", "overlap-text": "overlaps the text of", "overlap-shape": "collides with"}
    for rest in film.get("layout", []):
        t = rest["t"]
        beat = next((b for b in beats if b["start"] <= t < b["end"] + 0.01), None)
        where = f"Scene {beat['scene'] + 1} beat {beat['beat'] + 1} ({t:.1f}s)" if beat else f"At {t:.1f}s"
        for f in rest["findings"]:
            key = (f["code"], f["id"], f.get("other"))
            if key in seen:
                continue
            seen.add(key)
            label = f"{f['id']} \"{f['text']}\""
            if f["code"] == "crowd":
                fails.append(f"{MINOR}{where}: {label} sits {max(f['gap'], 0)}px from {f['other']}; give them ~48px so they read as separate.")
            elif f["code"] == "small":
                fails.append(f"{where}: {label} is {f['px']}px tall at 1080p, too small to read on a phone; use size S (44px) or larger, or a bigger node/box.")
            elif f["code"] == "cut":
                fails.append(f"{where}: {label} {what['cut']}; keep it inside x 96-1824, y 54-1026 (or move the camera).")
            else:
                fails.append(f"{where}: {label} {what[f['code']]} {f['other']}; move one of them so ~48px separates them.")
        for tx in rest.get("texts", []):
            key = ("contrast", tx["id"])
            ratio = _contrast(rest["file"], tx["box"])
            if key in seen or ratio is None or not 1.15 < ratio < 3.0:  # ~1:1 is masked or not drawn yet
                continue
            seen.add(key)
            fails.append(f"{where}: {tx['id']} \"{tx['text']}\" has {ratio:.1f}:1 contrast against what's behind it (needs 3:1); "
                         f"change its color or what it sits on.")
    return fails


# ---------------------------------------------------------------- verification (section 9)


def verify(video: Video, film: dict) -> tuple[list[str], str]:
    """Measured fail conditions, plus the beat-by-beat table as markdown."""
    fails = []
    beats, events = film["beats"], sorted(film["events"], key=lambda e: e["at"])
    rows = ["| Time | What is being taught | What moves | Synced word |", "|---|---|---|---|"]
    for b in beats:
        moves = ", ".join(m["do"] for m in b["moves"]) or "—"
        words = ", ".join(f"\"{m['at']}\"" for m in b["moves"] if m["at"]) or "—"
        rows.append(f"| {b['start']:.1f}–{b['end']:.1f}s | {b['teach'] or '**(empty)**'} | {moves} | {words} |")
    table = "\n".join(rows)

    # the holds after a payoff: the payoff beat's end through the next beat of its scene, where the
    # result sits still while the narration says what it means (RULES: "Let it land")
    holds = []
    for i, b in enumerate(beats):
        if b["payoff"]:
            after = beats[i + 1] if i + 1 < len(beats) and beats[i + 1]["scene"] == b["scene"] else None
            holds.append((b["speech_end"], after["end"] if after else b["end"]))
    held = lambda t0, t1: any(h0 - 0.2 <= t0 and t1 <= h1 + 0.2 for h0, h1 in holds) or \
        any(h0 <= t1 and t0 <= h1 and t1 - t0 <= 9.0 for h0, h1 in holds)
    # any 4-second window with nothing new, outside a hold
    times = [e["at"] for e in events]
    for a, b in zip(times, times[1:]):
        if b - a > 9.0 and not held(a, b):
            beat = next((x for x in beats if x["start"] <= a + 0.01 < x["end"] + 0.01), None)
            where = f" (scene {beat['scene'] + 1} beat {beat['beat'] + 1}: \"{beat['narration'][:70]}\")" if beat else ""
            fails.append(f"{MINOR if b - a < 13 else ''}Nothing new happens from {a:.1f}s to {b:.1f}s{where}; add a build step, transform, highlight, or camera move.")
    for b in beats:
        if not b["teach"]:
            fails.append(f"Scene {b['scene'] + 1} beat {b['beat'] + 1}: 'teach' is empty.")

    # moments that look the same for a long stretch, outside post-reveal pauses
    frames, run = film["frames"], []
    # the intentional pause after a payoff: from the snap until the pause after it ends
    snaps = [e["at"] for e in events if e["do"] == "payoff"]
    pauses = [(t, t + 2.2) for t in snaps] + [(b["speech_end"], b["end"]) for b in beats if b["payoff"]] + holds
    def flush():
        if len(run) < 2:
            return
        t0, t1 = run[0]["t"], run[-1]["t"]
        if t1 - t0 > 9.0 and not any(p0 - 0.2 <= t0 and t1 <= p1 + 0.2 for p0, p1 in pauses):  # stillness is part of explaining; a dead picture isn't
            fails.append(f"{MINOR if t1 - t0 < 13 else ''}The picture doesn't change from {t0:.1f}s to {t1:.1f}s; give that stretch motion tied to the narration.")
    for f in frames:
        if run and f["diff"] >= 0.25:
            flush()
            run = []
        run.append(f)
    flush()

    # on-screen sentences duplicating narration
    narr = " ".join(b["narration"] for b in beats)
    for tx in film.get("texts", []):
        if len(tx["text"].split()) >= 4 and _phrase_in(tx["text"], narr):
            fails.append(f"On-screen text {tx['text']!r} repeats the narration; use a key term instead.")

    # pacing per scene
    for si, sc in enumerate(video.scenes):
        span = [b for b in beats if b["scene"] == si]
        if not span:
            continue
        dur = span[-1]["end"] - span[0]["start"]
        if sc.kind == "hook" and dur > 32:
            fails.append(f"The hook runs {dur:.0f}s; keep it under 30.")
        if sc.kind == "concept" and dur > 115:
            fails.append(f"Scene {si + 1} ({sc.heading}) runs {dur:.0f}s; split it (concept scenes are 45-90s).")
        if sc.kind == "short" and not 25 <= dur <= 55:
            fails.append(f"The short runs {dur:.0f}s; it must be 30-45 seconds (never over 55): "
                         + ("cut beats or words." if dur > 55 else "add a beat or two."))
    return fails, table


def review(video: Video, film: dict, table: str) -> list[str]:
    """Claude looks at the contact sheets for the problems pixels-and-timestamps can't catch."""
    wrong = "\n".join(f"Scene {si} ({sc.heading}): {sc.misconception}" for si, sc in enumerate(video.scenes, 1)
                      if sc.kind == "concept" and sc.misconception)
    prompt = (f"Beat-by-beat table:\n{table}\n\n" + (f"Each concept scene's misconception:\n{wrong}\n\n" if wrong else "")
              + "Contact sheets, one per scene, in order:\n" + "\n".join(film["sheets"]))
    data = llm.complete_json_with_images(REVIEW_SYSTEM, prompt, film["sheets"])
    out = []
    for i in data.get("issues", []) if isinstance(data, dict) else []:
        minor = MINOR if i.get("severity") == "minor" else ""
        out.append(f"{minor}Scene {i.get('scene')} beat {i.get('beat')}: {i.get('problem')} Fix: {i.get('fix')}")
    return out


# ---------------------------------------------------------------- the whole loop


LOCKED = ("(minor) The words are locked: keep every beat's narration and say, and each scene's check, exactly "
          "as they are (they're already recorded). Fix the picture only: actions, objects, palette.")

REDRAW_SYSTEM = f"""\
You redraw the pictures of a finished video. Its voice is already recorded, so the words are fixed: keep
every spoken line exactly as given, in the same order, with nothing added, split or dropped, and copy the
wrong:, ask:, check: and again: lines as they are. Rewrite only the cues and the actions (and each scene's
set) so the picture explains the words as clearly as it can.

{direct.FILM}

{direct.ENGINE}

{direct.FORMAT}"""


def lock_words(new: Video, words: Video, fallback: Video | None = None) -> Video:
    """`new` with `words`' narration, pronunciation and quick checks put back, scene by scene. A
    scene whose beats no longer line up (added, dropped or merged) takes `fallback`'s version (the
    one before this change) or `words`' own; a changed number of scenes takes the fallback whole."""
    back = fallback if fallback is not None and len(fallback.scenes) == len(words.scenes) else words
    if len(new.scenes) != len(words.scenes):
        return back
    scenes = []
    for sc, old, prev in zip(new.scenes, words.scenes, back.scenes):
        if len(sc.beats) != len(old.beats):
            sc = prev
        sc = sc.model_copy(deep=True)
        for nb, ob in zip(sc.beats, old.beats):
            nb.narration, nb.say, nb.predict = ob.narration, ob.say, ob.predict
        sc.heading, sc.kind, sc.check, sc.part, sc.misconception = old.heading, old.kind, old.check, old.part, old.misconception
        scenes.append(sc)
    return new.model_copy(update={"scenes": scenes, "parts": words.parts, "format": words.format})


def redraw_board(lesson: Lesson, log=lambda m: None) -> Video:
    """The lesson's video with its pictures drawn again under today's rules and its words unchanged, in
    one reply (a few scenes per call for a long one)."""
    old = lesson.video
    if old is None:
        raise llm.LLMError("this lesson has no video to redraw")
    vertical = old.format == "vertical"
    if vertical:
        from . import shorts
        system = REDRAW_SYSTEM.replace(direct.FILM, shorts.FRAME)
    else:
        system = REDRAW_SYSTEM
    palette, done, n = dict(old.palette), [], len(old.scenes)
    for i in range(0, n, 6):
        part = old.scenes[i : i + 6]
        log(f"Redrawing the pictures (scenes {i + 1}-{i + len(part)} of {n})")
        src = script.write(old.model_copy(update={"scenes": part, "palette": palette, "parts": []}))

        def read(text: str, k=len(part)) -> Video:
            got = script.parse(text, old.format)
            if len(got.scenes) != k:
                raise ValueError(f"you were sent {k} scenes and returned {len(got.scenes)}")
            return got

        got = _ask_script(system, f"Topic: {lesson.title}\n\n{src}\n\nRedraw all {len(part)} scenes. Script only.", read, step="redraw")
        palette.update(got.palette)
        done += lock_words(got, old.model_copy(update={"scenes": list(part)})).scenes
    for new, was in zip(done, old.scenes):
        new.set = new.set or was.set
    return clear_diagrams(scope_ids(whole_terms(Video(palette=palette, scenes=done, parts=old.parts, format=old.format))))


def redraw(lesson: Lesson, note_name: str, body: str, log=lambda m: None) -> Video:
    """Redraw a finished video's pictures, then render, verify and repair it with its words locked."""
    return make_video(lesson, note_name, body, log=log, board=lambda: redraw_board(lesson, log), audit=False, lock=lesson.video)[0]


def make_video(lesson: Lesson, note_name: str, body: str, context: str = "", rounds: int = 1,
               log=lambda m: None, visual_review: bool | None = None, resume: bool = False,
               board=None, audit: bool = True, lock: Video | None = None) -> tuple[Video, dict]:
    """Storyboard → render → verify → repair, until it passes or rounds run out. With `resume`,
    start from the newest saved storyboard (or the lesson's current video) instead of a new one.
    `board` writes the storyboard instead of `storyboard` (a short's); `audit` runs the new-student
    read-through of the first draft. With `lock` (the video as it was), every repair keeps its words:
    the narration and the quick checks stay exactly as recorded, so its voice is reused (redraw).
    A lesson whose scenes still don't ask before their answers after that isn't released: it stops with an
    LLMError, its script saved for `resume`. (YouTube videos and shorts don't stop to ask.)"""
    def mend(video, failures, *a, **k):  # with a lock, a repair keeps the words
        fixed = repair(video, failures + ([LOCKED] if lock is not None else []), *a, **k)
        return fixed if lock is None else lock_words(fixed, lock, video)
    if visual_review is None:
        visual_review = settings.visual_review
    out = FILM / (lesson.id or "draft")
    out.mkdir(parents=True, exist_ok=True)
    saved = sorted((p for p in out.glob("storyboard-*.json") if p.stem.split("-")[1].isdigit()), key=lambda p: int(p.stem.split("-")[1]))
    first = int(saved[-1].stem.split("-")[1]) + 1 if saved else 1
    if resume and saved:
        video = Video.model_validate_json(saved[-1].read_text(encoding="utf-8"))
        log(f"resuming from {saved[-1].name}")
        try:
            prior = json.loads((out / "report.json").read_text(encoding="utf-8")).get("failures", [])
        except (OSError, ValueError):
            prior = []
        video = mend(video, static_check(video) + [f for f in prior if not f.removeprefix(MINOR).startswith("Scene")])
    elif resume and lesson.video:
        video = lesson.video
    else:
        log("Finishing the video's script")
        video = board() if board else storyboard(note_name, body, lesson, context, log=log)
        first = 1
    asks = lock is None and not lesson.youtube and video.format != "vertical"  # it stops before each answer, for the learner's
    report: dict = {}
    before = None  # (video, failures, beats) the last repair started from
    for attempt in range(rounds + 1):
        # keep every storyboard: the expensive part shouldn't be lost to a render problem
        (out / f"storyboard-{first + attempt}.json").write_text(video.model_dump_json(indent=1, exclude_none=True), encoding="utf-8")
        for f in bring_along(video):
            log(f"auto-fixed: {f}")
        fails = static_check(video)
        # the first draft also gets a new student's read-through of its narration, run while it renders
        reading = None
        if attempt == 0 and audit:
            from concurrent.futures import ThreadPoolExecutor

            pool = ThreadPoolExecutor(max_workers=1)
            read = video.model_copy(deep=True)
            for b in [b for sc in read.scenes for b in sc.beats if not asks]:
                b.predict = None  # never asked, so not worth reading
            reading = pool.submit(_tagged(explain_audit), read, note_name)
            pool.shutdown(wait=False)
        log(f"Rendering and checking the video (round {attempt + 1})")
        try:
            changed = None if before is None else {i for i, (x, y) in enumerate(zip(before[0].scenes, video.scenes)) if x != y}
            film = render(video, lesson.title, out / "film", changed if before is not None and len(before[0].scenes) == len(video.scenes) else None)
        except llm.Stopped:
            raise
        except BrowserError:
            raise  # no browser to draw with: nothing about the script is wrong
        except Exception as e:  # the engine choked on something in the storyboard
            msg = str(e).split("\n")[0][:300]
            fails.append(f"The video failed to render ({msg}). Check every action's fields against the engine reference.")
            log(f"attempt {attempt + 1}: render failed: {msg}")
            if reading is not None:  # keep the read-through even when the render failed
                try:
                    fails += reading.result()
                except llm.LimitError:
                    raise
                except (llm.LLMError, ValidationError):
                    pass
            if before is not None:  # the repair broke the render: ship the version that rendered
                log("the repaired video didn't render; keeping the version before the repair")
                video = before[0]
                break
            if attempt == rounds:
                raise llm.LLMError(f"the video didn't render after {rounds + 1} attempts: {msg}")
            log(f"Fixing the video (round {attempt + 1})")
            video = mend(video, fails)
            continue
        if reading is not None:
            try:
                fails += reading.result()
            except llm.LimitError:
                raise
            except (llm.LLMError, ValidationError) as e:
                log(f"clarity read-through skipped: {e}")
        measured, table = verify(video, film)
        fails += measured + layout_check(film)
        fails += [f"Scene {w['scene']}: {w['do']} {w.get('id')} (\"{w.get('at')}\") was skipped: {w['why']}. Check its fields against the engine reference."
                  for w in film.get("warnings", []) if w.get("broke")]
        checked = list(fails)  # measured the same way every round (the optional review isn't), so rounds compare
        over = llm.spent() > settings.video_budget
        if over:
            log(f"Over the video budget (${llm.spent():.2f} of ${settings.video_budget:.2f}): skipping the optional review"
                + (" and further repair" if attempt > 0 else "; one fix round of the broken scenes still runs"))
        if visual_review and len(fails) <= 5 and not over:
            try:
                fails += review(video, film, table)
            except llm.LimitError:
                raise  # stop here; the storyboard is saved and the lesson resumes after the reset
            except llm.LLMError as e:
                log(f"visual review skipped: {e}")
        report = {"attempt": attempt + 1, "failures": fails, "table": table, "duration": round(film["duration"], 1),
                  "frames": len(film["frames"]), "sheets": film["sheets"]}
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "report.md").write_text(f"# {lesson.title}\n\n{table}\n\n## Failures (attempt {attempt + 1})\n\n" + "\n".join(f"- {f}" for f in fails) + "\n", encoding="utf-8")
        log(f"attempt {attempt + 1}: {film['duration']:.0f}s, {len(film['frames'])} frames, {len(fails)} failures")
        if before is not None:
            video = _keep_better(before, (video, checked, film["beats"]), log)
        # the first fix round always runs (it sends only the broken scenes, so it's cheap); the
        # budget stops the rounds after it
        if all(f.startswith(MINOR) for f in fails) or attempt == rounds or (attempt > 0 and llm.spent() > settings.video_budget):
            break
        log(f"Fixing the video (round {attempt + 1})")
        before = (video, checked, film["beats"])
        try:
            video = mend(video, fails, film["beats"], log=log, broken_only=over)
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"repair failed: {e}")
            break
    if asks and _unasked(video):
        kept = video
        video = _make_ask(video, mend, log)
        if changed := {i for i, (x, y) in enumerate(zip(kept.scenes, video.scenes)) if x != y}:
            log("Adding the questions: drawing their scenes again")
            try:
                render(video, lesson.title, out / "film", changed)
            except (llm.Stopped, BrowserError):
                raise
            except Exception as e:
                log(f"the scenes with their questions didn't render ({str(e).splitlines()[0][:200] if str(e) else type(e).__name__}); keeping the ones before")
                video = kept
        last = max(int(p.stem.split("-")[1]) for p in out.glob("storyboard-*.json") if p.stem.split("-")[1].isdigit())
        (out / f"storyboard-{last + 1}.json").write_text(video.model_dump_json(indent=1, exclude_none=True), encoding="utf-8")
        if quiet := _unasked(video):
            names = ", ".join(f"{n} ({video.scenes[n - 1].heading})" for n in quiet)
            raise llm.LLMError(f"scene{'s' if len(quiet) > 1 else ''} {names} still give{'' if len(quiet) > 1 else 's'} the answer without "
                               "asking first, so the lesson wasn't released. Its script is saved: try again to go on from there.")
    video, fixed = auto_fix(video)
    for f in fixed:
        log(f"auto-fixed: {f}")
    # the words are read once more now that no repair will touch them: a line can pass every check on the
    # picture and still not make sense. With the words locked they're already recorded, so they stay.
    if lock is None:
        log("Reading the finished script once more")
        try:
            done = lesson.model_copy(update={"video": video})
            for e in clarity.proofread([done], written=False):
                log(f"clearer ({e.id}): {e.why}")
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"the last read was skipped: {e}")
    # the writer marks how odd words are said as it goes; only a video from before that needs the pass
    if any(b.say for s in video.scenes for b in s.beats) or not any(_narrated_symbols(b.narration) for s in video.scenes for b in s.beats):
        return video, report
    log("Fixing pronunciation for the voice")
    try:
        add_pronunciation(video)
    except llm.LimitError:
        raise
    except (llm.LLMError, ValidationError) as e:  # captions still read right; only the voice suffers
        log(f"pronunciation pass skipped: {e}")
    return video, report
