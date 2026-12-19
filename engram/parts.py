"""A long video in parts of about five or six minutes (2-3 concept scenes each), with a real break
between them: engagement falls off after about six minutes whatever a video's length (Guo et al.
2014), and quizzes between ~5 minute segments halve mind wandering (Szpunar et al. 2013).

A video planned with parts carries them (MotionScene.part, Video.parts). An older one is grouped
here by its spoken words, so every video gets breaks.
"""

from __future__ import annotations

from .schema import Video

WPM = 150  # the narration's pace (video.RULES)
TARGET = 5.5 * 60 * WPM / 60  # words in a part of about five and a half minutes
MAX_SCENES = 4  # short scenes: up to four still make about five minutes


def _words(scene) -> int:
    return sum(len(b.narration.split()) for b in scene.beats)


def numbers(video: Video) -> list[int]:
    """The part (1-based) of each scene. Shorts are one part."""
    scenes = video.scenes
    if video.format == "vertical" or not scenes:
        return [1] * len(scenes)
    concept = [i for i, s in enumerate(scenes) if s.kind == "concept"]
    if concept and all(scenes[i].part > 0 for i in concept):
        # as planned, renumbered 1, 2, 3 in order (a repair may leave gaps)
        order = {p: n for n, p in enumerate(dict.fromkeys(scenes[i].part for i in concept), 1)}
        out, current = [], order[scenes[concept[0]].part]
        for s in scenes:
            current = order.get(s.part, current) if s.kind == "concept" else current
            out.append(current)
        return out
    # grouped by words: a part closes once it has two scenes and the next would carry it past the
    # target, or it has three
    out, part, count, words = [], 1, 0, 0
    for s in scenes:
        if s.kind == "concept":
            w = _words(s)
            if count >= MAX_SCENES or (count >= 2 and words + w > TARGET):
                part, count, words = part + 1, 0, 0
            count += 1
            words += w
        out.append(part)
    # a last part of a single scene (a break, then two minutes and the recap) joins the one before it
    last = [i for i, n in enumerate(out) if n == part and scenes[i].kind == "concept"]
    if part > 1 and len(last) == 1:
        out = [n if n < part else part - 1 for n in out]
    return out


def fill(video: Video) -> Video:
    """Set every scene's part (in place) and pad `parts` to one entry per part."""
    from .schema import Part

    nums = numbers(video)
    for s, n in zip(video.scenes, nums):
        s.part = n
    total = max(nums, default=0)
    video.parts = (video.parts + [Part() for _ in range(total)])[:total]
    return video
