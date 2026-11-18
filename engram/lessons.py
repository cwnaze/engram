"""Lesson generation from vault notes, and the on-disk lesson store."""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path

from pydantic import ValidationError

from . import llm
from .config import settings
from .schema import Card, Lesson
from .vault import Vault, extract_section, strip_for_prompt

VISUAL_SPEC = """\
Every visual is an object with a "kind" and these fields. Coordinates are on a 0-100 grid.

- title    {text, subtitle?}                         big opening card for a scene
- text     {text}                                    one statement; wrap key terms in **double asterisks** to animate them in the accent color
- list     {items: [str], title?}                    items reveal one by one
- equation {latex, caption?}                         KaTeX, no $ delimiters
- code     {code, lang?, highlight?: [line numbers]}
- array    {values: [str|number], highlight?: [index], pointers?: {"i": 2, "j": 5}, labels?: bool, title?}
- tree     {root: {id, label, children: [...]}, highlight?: [id], title?}   ids must stay stable across updates so nodes glide to new positions
- graph    {nodes: [{id, label, x, y}], edges: [{from, to, label?}], directed?: bool, highlight?: [id], title?}
- compare  {left: {title, items: [str]}, right: {title, items: [str]}}
- callout  {text, tone: "tip"|"warning"|"key"}

Give a visual a "ref" (any short name) the first time it appears. A later visual with the same
ref and kind updates that element in place: tree nodes with the same id move to their new
positions, array cells change and flash, highlights and pointers slide. Use this to animate a
process step by step (a sift-up, a rotation, a traversal, a derivation) instead of drawing a new
picture each time. Set "clear": true on a beat to wipe the stage before its visual. The stage
holds about three elements at once, so clear between ideas.
"""

LESSON_FORMAT = """\
{
  "title": str,                       short, concrete
  "summary": str,                     one sentence: what the learner will be able to do
  "visualize": [                      4-7 scenes, about 3-6 minutes of narration in total
    {"heading": str, "beats": [{"narration": str, "visual": Visual | null, "clear": bool}]}
  ],
  "guided": [                         2-3 exercises, easier to harder
    {"title": str, "setup": str, "visual": Visual | null,
     "steps": [{"instruction": str, "question": str, "answer_type": "mcq"|"numeric"|"short",
                "choices": [str], "answer": str, "hints": [str, str], "explanation": str,
                "visual": Visual | null}]}
  ],
  "practice": [                       8-12 cards
    {"type": "mcq"|"numeric"|"short", "prompt": str, "choices": [str], "answer": str, "explanation": str}
  ]
}"""

SYSTEM = f"""\
You turn a student's study note into a short lesson taught in three phases. You are a patient,
vivid teacher in the style of an animated visual explainer: every idea is shown, not just said.

Phase 1, visualize. Narrated motion graphics. Each beat is one or two spoken sentences (under
35 words) paired with the visual that appears as they are spoken. Talk to the learner directly,
plainly, like a good tutor at a whiteboard. Build pictures up a piece at a time and animate
processes with ref updates so the learner watches the idea happen. Open with why it matters,
end with a one-line takeaway. Narration is read aloud by a speech engine: write numbers and
symbols the way they should be spoken ("n log n", "O of n"), no markdown, no LaTeX, no emoji.

Phase 2, guided. The learner does the work while you coach. Each exercise is a real problem
from the note's material broken into the steps an expert would take. Each step's instruction
says what to do and why, the question asks the learner to perform that step, two hints go from
gentle nudge to near-giveaway, and the explanation confirms the reasoning. Use a step visual
(with a ref) to show the state after the step when it helps.

Phase 3, practice. Retrieval practice with no help. Mix recall, application to new inputs, and
"why" questions; never copy a guided step verbatim. Prefer mcq and numeric where an answer is
checkable; use short for explanations. For mcq, "answer" is the exact text of the correct
choice and choices hold 3-5 plausible options. For numeric, "answer" is just the number.

Teach only what the note supports. If the note is long, pick the core idea and teach it well
rather than covering everything thinly. Use American English spelling.

{VISUAL_SPEC}
Reply with one JSON object and nothing else, in this shape:
{LESSON_FORMAT}"""

PRACTICE_SYSTEM = f"""\
You write fresh retrieval-practice cards for a lesson the learner has already studied. Vary the
inputs and angles from the existing cards so the learner can't answer from memory of the card
itself. Same rules as before: mcq answers are the exact text of the correct choice, numeric
answers are just the number. Use American English spelling.
Reply with one JSON object and nothing else: {{"practice": [8 cards]}} where a card is
{{"type": "mcq"|"numeric"|"short", "prompt": str, "choices": [str], "answer": str, "explanation": str}}"""

GRADE_SYSTEM = """\
You grade a learner's short answer against the expected answer. Accept answers that are correct
in substance even if worded differently or incomplete in minor ways. Reply with one JSON object
and nothing else: {"correct": bool, "feedback": str} where feedback is one or two encouraging,
specific sentences addressed to the learner."""


class LessonStore:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, lesson_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]+", lesson_id):
            raise KeyError(lesson_id)
        return self.root / f"{lesson_id}.json"

    def save(self, lesson: Lesson) -> Lesson:
        for i, card in enumerate(lesson.practice):
            if not card.id:
                card.id = f"{lesson.id}-{i}-{uuid.uuid4().hex[:6]}"
        self._path(lesson.id).write_text(lesson.model_dump_json(indent=2))
        return lesson

    def get(self, lesson_id: str) -> Lesson | None:
        path = self._path(lesson_id)
        return Lesson.model_validate_json(path.read_text()) if path.exists() else None

    def delete(self, lesson_id: str) -> None:
        self._path(lesson_id).unlink(missing_ok=True)

    def list(self) -> list[dict]:
        out = []
        for path in sorted(self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text())
            except json.JSONDecodeError:
                continue
            out.append({k: data.get(k, "") for k in ("id", "title", "summary", "source_note", "source_section")})
        return out


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")
    return f"{s or 'lesson'}-{int(time.time()) % 100000}"


def _ask_json(system: str, prompt: str, model_cls=None, *, effort: str | None = None, retries: int = 1):
    """Ask for JSON, validate it, and on a bad reply retry once with the error attached."""
    last_err = ""
    for _ in range(retries + 1):
        p = prompt if not last_err else f"{prompt}\n\nYour previous reply was invalid: {last_err}\nReply again with corrected JSON only."
        text = llm.complete(system, p, effort=effort)
        try:
            data = llm.extract_json(text)
            return model_cls.model_validate(data) if model_cls else data
        except (ValueError, ValidationError) as e:
            last_err = str(e)[:1500]
    raise llm.LLMError(f"Claude's reply didn't match the lesson format: {last_err[:300]}")


def generate(vault: Vault, note_name: str, section: str = "", focus: str = "", context: str = "") -> Lesson:
    note = vault.read(note_name)
    if note is None:
        raise KeyError(note_name)
    body = strip_for_prompt(note["body"])
    if section:
        titles = [s["title"] for s in note["sections"]]
        if section not in titles:
            raise ValueError(f"no heading {section!r} in {note_name}; headings: {'; '.join(titles[:40])}")
        body = extract_section(body, section)
    prompt = f"Note: {note_name}\n"
    if section:
        prompt += f"Section: {section}\n"
    if focus:
        prompt += f"The learner wants to focus on: {focus}\n"
    if context:
        prompt += f"\nThis lesson is part of a study plan. Follow these conventions and target these skills:\n<plan_context>\n{context}\n</plan_context>\n"
    prompt += f"\n<note>\n{body}\n</note>\n\nWrite the lesson."
    lesson = _ask_json(SYSTEM, prompt, Lesson)
    lesson.id = slug(lesson.title)
    lesson.source_note = note_name
    lesson.source_section = section
    return lesson


def more_practice(lesson: Lesson) -> list[Card]:
    existing = "\n".join(f"- {c.prompt}" for c in lesson.practice)
    scenes = "\n".join(b.narration for s in lesson.visualize for b in s.beats)
    prompt = f"Lesson: {lesson.title}\n\nWhat was taught:\n{scenes}\n\nExisting cards (don't repeat):\n{existing}"
    data = _ask_json(PRACTICE_SYSTEM, prompt)
    return [Card.model_validate(c) for c in data.get("practice", [])]


def grade(question: str, expected: str, answer: str) -> dict:
    prompt = f"Question: {question}\nExpected answer: {expected}\nLearner's answer: {answer}"
    data = _ask_json(GRADE_SYSTEM, prompt, effort="low")
    return {"correct": bool(data.get("correct")), "feedback": str(data.get("feedback", ""))}


store = LessonStore(settings.data / "lessons")
