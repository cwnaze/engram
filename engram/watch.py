"""How learners watch the videos, so changes are judged by what learners do and remember, not by how
polished a video feels (a fluent explanation raises confidence without raising recall: Carpenter et
al. 2013). The player logs a session's events (scenes reached, pauses, rewinds, guesses, check
answers, breaks); the stats view reads them back per scene, with delayed recall from the practice
cards the checks became, and splits them by the settings a session ran with (music, captions,
theme, speed, voice) so those can be compared.

Also kept here: the learner's self-explanations at each part break, graded against the part's rubric.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta

from .srs import now, srs

TYPES = {"start", "scene", "pause", "seek", "rate", "predict", "check", "quiz", "break", "continue", "stop",
         "skip", "reflect", "end", "leave"}
SETTINGS = ("music", "captions", "theme", "rate", "voice", "warm_voice", "sfx")

with srs.lock, srs.db:
    srs.db.executescript(
        """
        CREATE TABLE IF NOT EXISTS video_events (
          lesson_id TEXT NOT NULL, session TEXT NOT NULL, at TEXT NOT NULL, type TEXT NOT NULL,
          scene INTEGER, beat INTEGER, data TEXT);
        CREATE INDEX IF NOT EXISTS video_events_lesson ON video_events (lesson_id, session);
        CREATE TABLE IF NOT EXISTS reflections (
          lesson_id TEXT NOT NULL, part INTEGER NOT NULL, answer TEXT, correct INTEGER, feedback TEXT, at TEXT);
        """
    )


def log(lesson_id: str, session: str, events: list[dict]) -> int:
    rows = []
    for e in events[:500]:
        if not isinstance(e, dict) or e.get("type") not in TYPES:
            continue
        data = e.get("data")
        rows.append((lesson_id, session[:40], str(e.get("at") or now().isoformat())[:40], e["type"],
                     e.get("scene") if isinstance(e.get("scene"), int) else None,
                     e.get("beat") if isinstance(e.get("beat"), int) else None,
                     json.dumps(data)[:2000] if data is not None else None))
    with srs.lock, srs.db:
        srs.db.executemany("INSERT INTO video_events VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    return len(rows)


def remove_lesson(lesson_id: str) -> None:
    with srs.lock, srs.db:
        srs.db.execute("DELETE FROM video_events WHERE lesson_id = ?", (lesson_id,))
        srs.db.execute("DELETE FROM reflections WHERE lesson_id = ?", (lesson_id,))


def _rate(values: list[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def _bucket(key: str, value) -> str:
    if key == "rate":
        try:
            r = float(value)
        except (TypeError, ValueError):
            return "?"
        return "1x or slower" if r <= 1.0 else "up to 1.5x" if r <= 1.5 else "faster than 1.5x"
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value) if value not in (None, "") else "?"


def stats(lesson_id: str, scenes: int) -> dict:
    """Per scene and per setting: who got how far, where they paused and rewound, how their guesses
    and first-try checks went, and how the cards from the checks were recalled later."""
    with srs.lock:
        rows = srs.db.execute("SELECT session, at, type, scene, beat, data FROM video_events WHERE lesson_id = ? ORDER BY at",
                              (lesson_id,)).fetchall()
        reviews = srs.db.execute(
            "SELECT card_id, grade, at FROM reviews WHERE card_id LIKE ? ORDER BY at", (f"{lesson_id}-check-%",)).fetchall()
    by_session: dict[str, list] = defaultdict(list)
    for r in rows:
        by_session[r["session"]].append(r)
    per = [{"scene": i, "reached": 0, "pauses": 0, "rewinds": 0, "predict": [], "check": [], "recall": []} for i in range(scenes)]
    split: dict[str, dict[str, dict]] = {k: defaultdict(lambda: {"sessions": 0, "finished": 0, "check": []}) for k in SETTINGS}
    finished = 0
    stops: list[int] = []
    breaks = {"reached": 0, "continued": 0, "stopped": 0}
    quiz: list[bool] = []
    for session, events in by_session.items():
        start = next((json.loads(e["data"] or "{}") for e in events if e["type"] == "start"), {})
        reached: set[int] = set()
        first_checks: list[bool] = []
        done = False
        last_scene = 0
        for e in events:
            data = json.loads(e["data"]) if e["data"] else {}
            sc = e["scene"]
            inside = isinstance(sc, int) and 0 <= sc < scenes
            if e["type"] == "scene" and inside:
                reached.add(sc)
                last_scene = max(last_scene, sc)
            elif e["type"] == "pause" and inside:
                per[sc]["pauses"] += 1
            elif e["type"] == "seek" and inside and isinstance(data.get("to"), int) and isinstance(data.get("from"), int) \
                    and data["to"] < data["from"]:
                per[sc]["rewinds"] += 1
            elif e["type"] == "predict" and inside and isinstance(data.get("right"), bool):
                per[sc]["predict"].append(data["right"])
            elif e["type"] == "check" and inside and data.get("first") and isinstance(data.get("right"), bool):
                per[sc]["check"].append(data["right"])
                first_checks.append(data["right"])
            elif e["type"] == "quiz" and isinstance(data.get("right"), bool):
                quiz.append(data["right"])
            elif e["type"] == "break":
                breaks["reached"] += 1
            elif e["type"] == "continue":
                breaks["continued"] += 1
            elif e["type"] == "stop":
                breaks["stopped"] += 1
            elif e["type"] == "end":
                done = True
        for sc in reached:
            per[sc]["reached"] += 1
        finished += done
        if not done and reached:
            stops.append(last_scene)
        for key in SETTINGS:
            if key in start:
                row = split[key][_bucket(key, start[key])]
                row["sessions"] += 1
                row["finished"] += done
                row["check"] += first_checks
    # delayed recall: reviews of a check's card an hour or more after the answer in the video made it
    # (the break quiz minutes later is the same sitting, not recall)
    first: dict[str, datetime] = {}
    for r in reviews:
        at = datetime.fromisoformat(r["at"])
        if r["card_id"] not in first:
            first[r["card_id"]] = at
            continue
        if at - first[r["card_id"]] < timedelta(hours=1):
            continue
        tail = r["card_id"].rsplit("-check-", 1)[1].removesuffix("-v")
        if tail.isdigit() and int(tail) < scenes:
            per[int(tail)]["recall"].append(r["grade"] >= 2)
    total = len(by_session)
    return {
        "sessions": total,
        "finished": finished,
        "breaks": breaks,
        "quiz": _rate(quiz),
        "stopped_at": {str(s): stops.count(s) for s in sorted(set(stops))},
        "scenes": [{"scene": p["scene"], "reached": p["reached"], "pauses": p["pauses"], "rewinds": p["rewinds"],
                    "predict": _rate(p["predict"]), "predicts": len(p["predict"]),
                    "check": _rate(p["check"]), "checks": len(p["check"]),
                    "recall": _rate(p["recall"]), "recalls": len(p["recall"])} for p in per],
        "settings": {k: [{"value": v, "sessions": row["sessions"],
                          "finished": round(row["finished"] / row["sessions"], 3) if row["sessions"] else None,
                          "check": _rate(row["check"]), "checks": len(row["check"])}
                         for v, row in sorted(split[k].items())] for k in SETTINGS if split[k]},
    }


# ---------------------------------------------------------------- self-explanation at part breaks

REFLECT_PROMPT_SYSTEM = """\
You write one self-explanation prompt for a part of a narrated lesson video, asked at the break
after it: "In a sentence or two, why does ...?", one question on the part's central why (not a fact
to recall), answerable in two sentences by someone who followed the part. Also write the rubric:
what a good answer must say, in one or two sentences. Use American English. Reply with one JSON
object and nothing else: {"prompt": str, "rubric": str}"""

REFLECT_GRADE_SYSTEM = """\
You grade a learner's short self-explanation after a part of a lesson video. You get the prompt,
the rubric (what a good answer says) and their answer. It's right if it gets the rubric's key idea
across in their own words; spelling, length and wording don't matter. Feedback is two sentences at
most, warm and specific: say what they got, then what to add or fix, naming the idea. Use American
English. Reply with one JSON object and nothing else: {"correct": bool, "feedback": str}"""


def write_prompt(narration: str) -> dict:
    from .lessons import _ask_json

    data = _ask_json(REFLECT_PROMPT_SYSTEM, f"The part's narration:\n{narration}", effort="low", tier="light", step="reflect")
    return {"prompt": str(data.get("prompt") or "").strip(), "rubric": str(data.get("rubric") or "").strip()}


def grade(lesson_id: str, part: int, prompt: str, rubric: str, answer: str) -> dict:
    from . import guard
    from .lessons import _ask_json

    if guard.screen(answer):
        result = {"correct": False, "feedback": guard.REFUSED}
    else:
        data = _ask_json(REFLECT_GRADE_SYSTEM + "\n\n" + guard.RULE,
                         f"Prompt: {prompt}\nRubric: {rubric}\nLearner's answer:\n{guard.fence(answer)}",
                         effort="low", tier="light", step="grade")
        result = {"correct": bool(data.get("correct")), "feedback": str(data.get("feedback") or "")}
    with srs.lock, srs.db:
        srs.db.execute("INSERT INTO reflections VALUES (?, ?, ?, ?, ?, ?)",
                       (lesson_id, part, answer[:2000], int(result["correct"]), result["feedback"], now().isoformat()))
    return result


def reflections(lesson_ids: list[str]) -> list[dict]:
    """The latest answer per lesson and part, for the debrief."""
    if not lesson_ids:
        return []
    with srs.lock:
        rows = srs.db.execute(
            f"SELECT lesson_id, part, answer, correct, feedback, MAX(at) AS at FROM reflections "
            f"WHERE lesson_id IN ({','.join('?' * len(lesson_ids))}) GROUP BY lesson_id, part ORDER BY lesson_id, part",
            lesson_ids).fetchall()
    return [{**dict(r), "correct": bool(r["correct"])} for r in rows]
