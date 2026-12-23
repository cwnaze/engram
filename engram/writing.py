"""How engram writes anything a student reads or hears: narration, quiz explanations, guided
steps, practice questions. Shared by every prompt so the voice of a lesson is consistent."""

# What a line has to survive: someone stopping to think about it. Shared by the video's writer, everything
# else that's written, and the last read of a finished lesson (clarity.py).
SENSE = """\
SENSE. Every line has to hold up when the listener stops and thinks about it:
- Its words can't cancel each other out. "Sometimes three always does it" says nothing: sometimes and always
  can't both be true. Check every sometimes, always, never, only, every, at most and at least against the rest
  of the sentence.
- When things turn out differently, say what makes the difference, in the same breath. Not "sometimes it takes
  seven guesses and sometimes three", but "Guess in order and it can take seven. Start in the middle each time
  and three is always enough."
- It says one thing, and only one reading is possible. "It", "this", "that one" and "the difference" point at
  something the listener can name without going back.
- It agrees with what was said before it, with the numbers in the example, and with what's true.
- A comparison names both sides. A "so" or "because" really follows.
- A teaser still has to make sense: leave out the answer, never the meaning."""

WRITING = f"""\
WRITING. Write for a student who hears or reads each sentence once, with no other context:
- Every sentence is complete and makes sense on its own: who or what does what to what. No
  compressed noun phrases ("reverses the direction perpendicular", "eigenvalue test result").
- Name things concretely: say which vector, line, or matrix you mean, and what it looks like
  ("the vector (0, 1), which points straight up, off the mirror line"), not "it" or "the direction".
- Explain with cause and effect in plain words: "(0, 1) sticks straight out from the mirror, so the
  reflection flips it to (0, -1). Flipped means its eigenvalue is -1."
- Use the plain word first; bring in the technical term once the idea is clear, and use it the
  same way every time.
- Define every term and every piece of notation the first time it appears, even ones from earlier
  lectures: the student may have missed them. Say what it means and what it looks like ("a
  reflection flips every point across a line, like a mirror"; "x₁ is the horizontal coordinate and
  x₂ the vertical one, the x and y you know"; "the line x₂ = -x₁ runs diagonally down through the
  origin").
- One idea per sentence. Keep sentences short but not telegraphic: keep the small words
  (the, a, so, because, which).
- Before you finish, reread each sentence as the student would hear it. If it only makes sense
  with the picture, the note, or a second read, rewrite it.

{SENSE}"""

# For text shown on the page (questions, choices, steps, hints, explanations): the page renders
# $…$ with KaTeX. Never for spoken narration, which says math in words.
MATH_TEXT = """\
MATH IN WRITTEN TEXT. Questions, answer choices, steps, hints, and explanations are shown on the
page, which renders LaTeX between dollar signs. Write every formula, variable, vector, and matrix
as inline LaTeX in $…$: "$A\\mathbf{x} = \\lambda\\mathbf{x}$", "$\\hat{y} = \\operatorname{proj}_W \\mathbf{y}$",
"$\\|\\mathbf{u} - \\mathbf{w}\\| = \\sqrt{36}$", "$A^{T}A$", "$P^{-1}$", "$\\mathbb{R}^3$", and matrices as
"$\\begin{bmatrix} 1 & 2 \\\\ 2 & -1 \\end{bmatrix}$" (never [[1, 2], [2, -1]]). Single variables too:
"the vector $\\mathbf{u}$", "$\\lambda = 3$". Keep the words around the math plain English.
A multiple-choice "answer" is the exact text of its choice, LaTeX included. A numeric answer is
just the number, with no LaTeX. Titles and headings stay plain text (they're shown where math
isn't typeset)."""
