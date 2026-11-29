"""How engram writes anything a student reads or hears: narration, quiz explanations, guided
steps, practice questions. Shared by every prompt so the voice of a lesson is consistent."""

WRITING = """\
WRITING. Write for a student who hears or reads each sentence once, with no other context:
- Every sentence is complete and makes sense on its own: who or what does what to what. No
  compressed noun phrases ("reverses the direction perpendicular", "eigenvalue test result").
- Name things concretely: say which vector, line, or matrix you mean, and what it looks like
  ("the vector (0, 1), which points straight up, off the mirror line"), not "it" or "the direction".
- Explain with cause and effect in plain words: "(0, 1) sticks straight out from the mirror, so the
  reflection flips it to (0, -1). Flipped means its eigenvalue is -1."
- Use the plain word first; bring in the technical term once the idea is clear, and use it the
  same way every time.
- One idea per sentence. Keep sentences short but not telegraphic: keep the small words
  (the, a, so, because, which).
- Before you finish, reread each sentence as the student would hear it. If it only makes sense
  with the picture, the note, or a second read, rewrite it."""
