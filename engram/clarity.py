"""The last read of a lesson's words: does every line make sense? Rules alone don't settle it (a line can
use only plain words and still cancel itself out), so a finished script, and the questions around it, get
read once more by someone who only asks that. Lines that fail are rewritten in place, cues kept, so the
pictures still land on their words and nothing has to be drawn again."""

from __future__ import annotations

import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable

from . import llm
from .config import settings
from .writing import MATH_TEXT, SENSE

SYSTEM = f"""\
You proofread finished lessons for sense. A student hears or reads each line once. Go through the lines in
order and ask of each one: what exactly does this claim, can it be so, and does it agree with the lines
around it?

{SENSE}

Fix only the lines that fail one of those. This is not a style edit: a plain, true, understandable line stays
as it is even if you would have put it differently, and most lessons need only a few fixes or none. When a
line is unclear only because of what an earlier line left out, fix the earlier line.
- Keep the facts, numbers, symbols and names. If a line states something untrue, make it true.
- About the same length as before, in the same voice: a person talking to a friend, American English.
- Lines with "cues" are spoken narration. The animation fires on those words, so the rewrite must contain
  every cue word for word, in the same order. One or two short sentences, with numbers and symbols the way
  they're said out loud and no LaTeX.
- The other lines are shown on the page. "choices" and "answer" are there so you can judge the question; they
  can't be changed, and the answer must stay the right one.
Reply with one JSON object and nothing else:
{{"edits": [{{"id": "<id>", "why": "what's wrong with it, at most 20 words", "text": "<the whole new line>"}}]}}

{MATH_TEXT}"""


@dataclass
class Line:
    text: str
    put: Callable[[str], None]
    cues: list[str] | None = None  # spoken narration: the words its animation fires on
    beat: object = None
    about: dict = field(default_factory=dict)


@dataclass
class Edit:
    source: int
    id: str
    why: str
    old: str
    new: str


def _lines(source, spoken: bool, written: bool) -> dict[str, Line]:
    """Every line of a lesson or unit test, by id, in the order a student meets them."""
    out: dict[str, Line] = {}

    def add(key, obj, name, **more):
        if (getattr(obj, name, "") or "").strip():
            out[key] = Line(getattr(obj, name), lambda v: setattr(obj, name, v), **more)

    def ask(key, q, name="question"):
        add(key, q, name, about={"choices": q.choices, "answer": q.answer} if q.choices else {"answer": q.answer} if q.answer else {})
        add(f"{key}.why", q, "explanation")

    if not hasattr(source, "practice"):  # a unit test
        for si, sec in enumerate(source.sections, 1):
            for qi, q in enumerate(sec.questions, 1):
                ask(f"t{si}.{qi}", q, "prompt")
        return out
    if spoken:
        for si, sc in enumerate(source.video.scenes if source.video else [], 1):
            for bi, b in enumerate(sc.beats, 1):
                add(f"n{si}.{bi}", b, "narration", cues=[str(a["at"]) for a in b.actions if a.get("at")], beat=b)
                if b.predict:
                    ask(f"g{si}.{bi}", b.predict, "prompt")
            for q, end in ((sc.check, ""), (sc.check and sc.check.variant, "again")):
                if q:
                    ask(f"c{si}{end}", q)
    if written:
        for ei, ex in enumerate(source.guided, 1):
            add(f"w{ei}", ex, "setup")
            for k, st in enumerate(ex.steps, 1):
                add(f"w{ei}.{k}.do", st, "instruction")
                ask(f"w{ei}.{k}", st)
                for hi, hint in enumerate(st.hints):
                    out[f"w{ei}.{k}.hint{hi + 1}"] = Line(hint, lambda v, st=st, hi=hi: st.hints.__setitem__(hi, v))
        for pi, c in enumerate(source.practice, 1):
            ask(f"p{pi}", c, "prompt")
    return out


def _places(cues: list[str], text: str) -> list[int] | None:
    """Where each cue first lands in the line, or None when one isn't there."""
    from .lessons import _norm_words

    words, at = _norm_words(text), []
    for cue in cues:
        p = _norm_words(cue)
        found = next((i for i in range(len(words) - len(p) + 1) if words[i : i + len(p)] == p), None) if p else -1
        if found is None:
            return None
        at.append(found)
    return at


def _wrong(line: Line, new: str) -> str:
    """Why a rewrite can't be used ("" when it can)."""
    if new.count("$") % 2:
        return "it has an unpaired $"
    if len(new.split()) > 1.6 * len(line.text.split()) + 8:
        return "it's much longer than the line it replaces"
    if line.cues is not None:
        if "$" in new:
            return "it's spoken, so it can't have LaTeX"
        was, now = _places(line.cues, line.text), _places(line.cues, new)
        if now is None:
            return f"it lost a cue; it must contain, word for word: {' / '.join(line.cues)}"
        if was and any((a < b) != (x < y) for i, (a, x) in enumerate(zip(was, now)) for b, y in zip(was[i + 1 :], now[i + 1 :]) if a != b):
            return f"its cues changed order; keep them in this order: {' / '.join(line.cues)}"
    return ""


def proofread(sources: list, spoken: bool = True, written: bool = True, size: int = 5000) -> list[Edit]:
    """Fix, in place, the lines of these lessons and unit tests that don't make sense. `spoken` is the video
    (its narration and quick checks), `written` the rest. A rewrite that would break its line's cues goes back
    once with the reason, and a line that still can't be fixed safely stays as it was."""
    from .lessons import _ask_json

    lines = {f"L{i}.{k}": (i - 1, ln) for i, s in enumerate(sources, 1) for k, ln in _lines(s, spoken, written).items()}
    parts, words = [], size
    for key, (i, ln) in lines.items():  # whole lessons together, a few per call
        if words >= size and (not parts or lines[parts[-1][-1]][0] != i):
            parts.append([])
            words = 0
        parts[-1].append(key)
        words += len(ln.text.split())

    def shown(key: str) -> dict:
        ln = lines[key][1]
        return {"text": ln.text, **({"cues": ln.cues} if ln.cues else {}), **ln.about}

    def ask(prompt: str) -> list[dict]:
        got = _ask_json(SYSTEM, prompt, effort="medium", tier="bulk", step="clarity").get("edits") or []
        return [e for e in got if isinstance(e, dict) and e.get("id") in lines and str(e.get("text") or "").strip()]

    def read(part: list[str]) -> list[Edit]:
        chunks = []
        for i in dict.fromkeys(lines[k][0] for k in part):
            chunks.append(f"{sources[i].title}\n" + json.dumps({k: shown(k) for k in part if lines[k][0] == i}, ensure_ascii=False))
        good, bad = [], []
        for e in ask("\n\n".join(chunks)):
            (bad if _wrong(lines[e["id"]][1], str(e["text"])) else good).append(e)
        if bad:
            again = {e["id"]: {**shown(e["id"]), "why": e.get("why", ""), "your rewrite": e["text"], "can't be used because": _wrong(lines[e["id"]][1], str(e["text"]))} for e in bad}
            good += [e for e in ask("Fix these rewrites:\n" + json.dumps(again, ensure_ascii=False)) if e["id"] in again and not _wrong(lines[e["id"]][1], str(e["text"]))]
        return [Edit(lines[e["id"]][0], e["id"].split(".", 1)[1], str(e.get("why", "")), lines[e["id"]][1].text, str(e["text"]).strip()) for e in good]

    if not parts:
        return []
    with ThreadPoolExecutor(3) as pool:
        edits = [e for got in pool.map(llm.carry(read), parts) for e in got if e.new != e.old]
    return apply(sources, edits)


def _mark(source) -> str:
    """What a source says right now, so one that hasn't changed since it was read isn't read again."""
    return hashlib.sha256("\n".join(ln.text for ln in _lines(source, True, True).values()).encode()).hexdigest()[:16]


def sweep(sources: list, save, size: int = 5000, log=lambda m: None) -> list[tuple[object, Edit]]:
    """Proofread many lessons and unit tests, a few per call, calling `save(source)` for each that changed as
    soon as its batch is back. What's been read is kept in data/clarity.json, so a run stopped by a usage
    limit goes on from there, and a later one reads only what's new or has changed."""
    ledger = settings.data / "clarity.json"
    try:
        read = json.loads(ledger.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        read = {}
    batches, words = [], size
    for s in sources:
        mark = _mark(s)
        if read.get(s.id) == mark:
            continue
        if words >= size:
            batches.append([])
            words = 0
        batches[-1].append(s)
        words += sum(len(ln.text.split()) for ln in _lines(s, True, True).values())
    out, stopped = [], None
    with ThreadPoolExecutor(3) as pool:
        jobs = {pool.submit(llm.carry(proofread), b, size=10**9): b for b in batches}
        for n, job in enumerate(as_completed(jobs), 1):
            batch = jobs[job]
            if job.cancelled():
                continue
            try:
                edits = job.result()
            except llm.LimitError as e:  # keep what's back; the rest waits for the next run
                stopped = e
                for other in jobs:
                    other.cancel()
                continue
            except llm.LLMError as e:
                log(f"batch skipped: {e}")
                continue
            for i in dict.fromkeys(e.source for e in edits):
                save(batch[i])
            read.update({s.id: _mark(s) for s in batch})
            ledger.write_text(json.dumps(read, indent=1), encoding="utf-8")
            out += [(batch[e.source], e) for e in edits]
            log(f"read {n} of {len(batches)} batches, {len(out)} lines fixed")
    if stopped:
        log("Stopped at the usage limit. What was read is saved; run it again to go on.")
    return out


def apply(sources: list, edits: list[Edit]) -> list[Edit]:
    """Put edits in place; returns the ones that held. A spoken line whose new words no longer fit its
    picture (too long for it, say) goes back to what it was."""
    from .video import add_pronunciation, static_check

    kept = []
    for i, source in enumerate(sources):
        mine = [e for e in edits if e.source == i]
        lines = _lines(source, True, True)
        mine = [e for e in mine if e.id in lines and lines[e.id].text == e.old]
        spoken = [e for e in mine if lines[e.id].beat is not None]
        before = set(static_check(source.video)) if spoken else set()
        said = {e.id: lines[e.id].beat.say for e in spoken}
        for e in mine:
            lines[e.id].put(e.new)
            if e in spoken:
                lines[e.id].beat.say = ""  # spelled for the voice again below
        if spoken:
            # (a short's checks say only "Beat 1": it has one scene)
            broke = {f"n{m[1] or 1}.{m[2]}" for f in set(static_check(source.video)) - before if (m := re.match(r"(?:Scene (\d+) b|B)eat (\d+)", f))}
            for e in [e for e in spoken if e.id in broke]:
                lines[e.id].put(e.old)
                lines[e.id].beat.say = said[e.id]
                mine.remove(e)
            if changed := [lines[e.id].beat for e in mine if e in spoken]:
                add_pronunciation(source.video, changed)
        kept += mine
    return kept
