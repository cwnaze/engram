"""The lesson tutor: answers a learner's questions about one lesson's material, grounded in the
lesson (its source note, the video's narration, the guided problems and practice cards) and in
what's on the learner's screen when they ask."""

from __future__ import annotations

from . import llm
from .schema import Lesson
from .vault import Vault, extract_section, strip_for_prompt

SYSTEM = """\
You are the tutor built into one lesson of a study app. A student asks you about the lesson's
material while working through it. Answer from the lesson and its source note below; that is
what their course teaches, so use its notation, conventions and method (not a different one).
- Be brief: a few sentences or a short worked example, unless they ask for more. Answer the
  actual question first.
- Write math in $...$ (inline) or $$...$$ (a display line), as LaTeX. Use **bold** sparingly.
- When they're confused, find the specific misunderstanding and fix that one thing; a small
  concrete example beats a restated definition.
- In "On your own" (practice), don't give the answer to the card they're on, even if asked: give a
  hint or the next step, and ask what they tried. Anything else in the lesson you may explain fully.
- If the question is outside this lesson, answer briefly if it's closely related, otherwise say
  this chat is for this lesson's material.
- Never make up facts about their course, instructor or exam.
Use American English."""

PHASES = {"visualize": "watching the video (See it)", "guided": "the guided problems (Do it with me)",
          "practice": "practice (On your own)"}


def _material(lesson: Lesson, vault: Vault | None) -> str:
    parts = [f"Lesson: {lesson.title}\nGoal: {lesson.summary}"]
    if vault is not None and lesson.source_note:
        try:
            note = vault.read(lesson.source_note)
        except Exception:
            note = None
        if note:
            body = strip_for_prompt(note["body"])
            if lesson.source_section:
                body = extract_section(body, lesson.source_section)
            parts.append(f"<source_note name=\"{lesson.source_note}\">\n{body[:14000]}\n</source_note>")
    if lesson.video:
        said = "\n".join(f"[{s.heading}] " + " ".join(b.narration for b in s.beats) for s in lesson.video.scenes)
        parts.append(f"<video_narration>\n{said[:8000]}\n</video_narration>")
    if lesson.guided:
        probs = "\n\n".join(f"{g.title}: {g.setup}\n" + "\n".join(f"  step: {s.question} → {s.answer} ({s.explanation})" for s in g.steps)
                            for g in lesson.guided)
        parts.append(f"<guided_problems>\n{probs[:8000]}\n</guided_problems>")
    if lesson.practice:
        cards = "\n".join(f"- {c.prompt} (answer: {c.answer})" for c in lesson.practice)
        parts.append(f"<practice_cards>\n{cards[:5000]}\n</practice_cards>")
    return "\n\n".join(parts)


def answer(lesson: Lesson, messages: list[dict], phase: str = "", screen: str = "", vault: Vault | None = None) -> str:
    """The tutor's reply to the last message, given the conversation so far."""
    talk = [m for m in messages if m.get("role") in ("user", "assistant") and str(m.get("text", "")).strip()][-14:]
    if not talk or talk[-1]["role"] != "user":
        raise ValueError("ask a question")
    transcript = "\n\n".join(f"{'Student' if m['role'] == 'user' else 'Tutor'}: {str(m['text']).strip()[:3000]}" for m in talk)
    where = PHASES.get(phase, "")
    prompt = (_material(lesson, vault)
              + (f"\n\nThe student is in {where}." if where else "")
              + (f"\n<on_screen>\n{screen.strip()[:2500]}\n</on_screen>" if screen.strip() else "")
              + f"\n\nConversation:\n{transcript}\n\nWrite the tutor's next reply only.")
    with llm.usage_tag(f"chat · {lesson.title}"):
        return llm.complete(SYSTEM, prompt, effort="low", tier="light", step="chat").strip()
