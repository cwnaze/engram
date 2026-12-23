"""How a line is said, for the voices that run on this computer: pace and pauses by the kind of beat,
word timings for engines that report none, and a light master so every clip sits at one loudness.

Only numpy, and no speech models: tts.py makes the audio, `finish` turns it into the clip that plays.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Direction:
    slow: float  # Phonon's trained duration control: 0 is its own ~205 words a minute, 1 ~165, 1.6 ~155 (at 2.5 it drops words)
    speed: float  # Kokoro's speed (its own pace is ~200 words a minute); Qwen's pace follows it too
    gap: float  # shortest pause between two sentences, in seconds
    lead: float  # quiet before the first word
    tail: float  # quiet after the last: the moment a line is given to land


# A documentary narrator, whose delivery follows the beat. script.DELIVERY lists the names a script uses.
DIRECTIONS = {
    "calm": Direction(1.0, 0.88, 0.38, 0.05, 0.25),
    "hook": Direction(1.4, 0.86, 0.55, 0.05, 0.45),
    "curious": Direction(0.8, 0.90, 0.45, 0.05, 0.50),
    "warm": Direction(1.0, 0.88, 0.42, 0.05, 0.30),
    "reveal": Direction(1.6, 0.84, 0.55, 0.15, 0.50),
    "wry": Direction(0.5, 0.91, 0.42, 0.05, 0.35),
    "grave": Direction(1.6, 0.82, 0.60, 0.10, 0.55),
}


def resolve(text: str, delivery: str | None = None) -> str:
    """The direction for a line: the one its beat names, else curious for a question and calm for the
    rest. Works from the line alone, so the player, an export and a batch all land on the same clip."""
    name = (delivery or "").strip().lower()
    if name in DIRECTIONS:
        return name
    return "curious" if text.rstrip(" \"'”’)").endswith("?") else "calm"


# ---------------------------------------------------------------- word timings

SENTENCE_END = re.compile(r"[.?!…][\"'”’)]*$")
CLAUSE_END = re.compile(r"[.?!,;:…—-][\"'”’)]*$")


def quiet_spans(audio, rate: int, least: float = 0.09) -> list[tuple[int, int]]:
    """Silences as (first sample, last sample): the lead-in, each pause of `least` seconds or more, the tail."""
    import numpy as np

    hop = rate // 100
    n = len(audio) // hop
    if n < 3:
        return []
    level = np.sqrt((audio[: n * hop].reshape(n, hop) ** 2).mean(1))
    on = np.where(level > max(1e-4, np.percentile(level, 95) * 10 ** (-32 / 20)))[0]
    if not len(on):
        return []
    inner = [((int(on[g]) + 1) * hop, int(on[g + 1]) * hop) for g in np.where(np.diff(on) > 1)[0]
             if (on[g + 1] - on[g] - 1) * hop >= least * rate]
    return [(0, int(on[0]) * hop), *inner, ((int(on[-1]) + 1) * hop, len(audio))]


def _weight(word: str) -> float:
    """About how long a word takes to say: its syllables, and a little for each consonant."""
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    syllables = len(re.findall(r"[aeiouy]+", re.sub(r"(?<=[^aeiouy])e$", "", w))) or 1
    return 1.6 * syllables + 0.45 * len(re.findall(r"[^aeiouy]", w))


def align(text: str, audio, rate: int) -> tuple[list[float], list[tuple[int, int, int]]]:
    """(start of each word in seconds, pauses as (index of the word after it, first sample, last sample)).

    Pauses heard in the clip are matched to the gaps between words, preferring punctuation, and the
    words between two pauses share that stretch by their length. Against ElevenLabs' and Kokoro's own
    timings (1,865 words) this is 90 ms off on average; spreading words over the clip was 173 ms."""
    import numpy as np

    words = text.split()
    n, spans = len(words), quiet_spans(audio, rate)
    if not n or not spans:
        return [0.0] * n, []
    begin, stop, inner = spans[0][1], spans[-1][0], spans[1:-1]
    weights = np.array([_weight(w) for w in words])
    talking = max(1, (stop - begin) - sum(e - s for s, e in inner)) / rate
    due = np.concatenate([[0], np.cumsum(weights)]) * talking / weights.sum()  # each gap, in speaking time
    heard, silent = [], 0  # each pause, in speaking time
    for s, e in inner:
        heard.append((s - begin - silent) / rate)
        silent += e - s
    long = [(e - s) / rate for s, e in inner]
    m, mark = len(inner), [bool(CLAUSE_END.search(w)) for w in words[:-1]]
    # cost[i][j]: the first i gaps and j pauses settled, each pause given to one gap or left out
    cost = np.full((n, m + 1), 1e9)
    cost[0] = [sum(0.25 + x for x in long[:j]) for j in range(m + 1)]
    came: dict = {}
    for i in range(1, n):
        for j in range(m + 1):
            ways = [(cost[i - 1][j] + (0.12 if mark[i - 1] else 0), i - 1, j, False)]
            if j:
                ways += [(cost[i][j - 1] + 0.25 + long[j - 1], i, j - 1, False),
                         (cost[i - 1][j - 1] + abs(due[i] - heard[j - 1]) + (0 if mark[i - 1] else 0.3), i - 1, j - 1, True)]
            best = min(ways)
            cost[i][j], came[i, j] = best[0], best[1:]
    i, j, at = n - 1, m, {}
    while i > 0:
        pi, pj, matched = came[i, j]
        if matched:
            at[i] = inner[j - 1]
        i, j = pi, pj
    starts, lo = [0.0] * n, 0
    for hi in [*sorted(at), n]:
        end = at[hi][0] if hi in at else stop
        share = np.concatenate([[0], np.cumsum(weights[lo:hi])[:-1]]) / weights[lo:hi].sum()
        for k, x in enumerate(share):
            starts[lo + k] = float(begin + x * (end - begin)) / rate
        if hi in at:
            begin = at[hi][1]
        lo = hi
    return starts, [(k, *at[k]) for k in sorted(at)]


# ---------------------------------------------------------------- mastering

LOUDNESS = -16.0  # LUFS: spoken word online. The voices came out at -20 to -27, each at its own level
CEILING = -1.5  # dBTP
# how much louder a mastered clip is than the ones the sound effects and music were set against
LIFT = 2.1


def _filtered(audio, rate: int, response):
    """The audio through a frequency response (a function of frequency in Hz), with no delay."""
    import numpy as np

    n = 1 << int(np.ceil(np.log2(len(audio) + rate // 5)))
    return np.fft.irfft(np.fft.rfft(audio, n) * response(np.fft.rfftfreq(n, 1 / rate)), n)[: len(audio)]


def _bump(f, center: float, db: float, octaves: float):
    import numpy as np

    return 10 ** (db / 20 * np.exp(-0.5 * (np.log2(np.maximum(f, 1) / center) / octaves) ** 2))


def _k_weight(f):
    """ITU-R BS.1770's K-weighting: how loud each frequency counts."""
    import numpy as np

    z = np.exp(-2j * np.pi * f / 48000)
    shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z**2) / (1 - 1.69065929318241 * z + 0.73248077421585 * z**2)
    low = (1 - 2 * z + z**2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z**2)
    return np.abs(shelf * low)


def loudness(audio, rate: int) -> float:
    """Integrated loudness in LUFS (BS.1770 gating); -inf for silence."""
    import numpy as np

    power = _filtered(audio, rate, _k_weight) ** 2
    size, hop = min(len(power), int(0.4 * rate)), int(0.1 * rate)
    if not size:
        return float("-inf")
    total = np.concatenate([[0], np.cumsum(power)])
    at = np.arange(0, len(power) - size + 1, hop)
    blocks = (total[at + size] - total[at]) / size
    lufs = lambda x: -0.691 + 10 * np.log10(np.maximum(x, 1e-12))
    blocks = blocks[lufs(blocks) > -70]
    if not len(blocks):
        return float("-inf")
    return float(lufs(blocks[lufs(blocks) > lufs(blocks.mean()) - 10].mean()))


def _frames(audio, hop: int):
    """RMS of each `hop` samples."""
    import numpy as np

    n = -(-len(audio) // hop)
    return np.sqrt((np.pad(audio, (0, n * hop - len(audio))).reshape(n, hop) ** 2).mean(1))


def _ride(gain_db, hop: int, size: int):
    """Per-frame gains in dB as a smooth per-sample gain."""
    import numpy as np

    return 10 ** (np.interp(np.arange(size), np.arange(len(gain_db)) * hop + hop / 2, gain_db) / 20)


def _compress(audio, rate: int, over: float = 8.0, ratio: float = 2.5):
    """Gentle leveling: what rises to within `over` dB of the loudest speech is eased down (quick to
    act, slow to let go), so quiet word endings come up beside it once the clip is leveled."""
    import numpy as np

    hop = max(1, rate // 200)
    level = 20 * np.log10(_frames(audio, hop) + 1e-6)
    want = -np.maximum(0, level - (np.percentile(level, 95) - over)) * (1 - 1 / ratio)
    gain, g = np.empty_like(want), 0.0
    for i, w in enumerate(want):
        g += (w - g) * (0.45 if w < g else 0.05)
        gain[i] = g
    return audio * _ride(gain, hop, len(audio))


def _deess(audio, rate: int, most: float = 6.0):
    """Turn the 5-10 kHz band down where it takes over the sound (a sharp s), by up to `most` dB."""
    import numpy as np

    if rate < 16000:
        return audio
    band = _filtered(audio, rate, lambda f: ((f > 5000) & (f < 10000)).astype(float))
    hop = max(1, rate // 200)
    share = 20 * np.log10((_frames(band, hop) + 1e-6) / (_frames(audio, hop) + 1e-6))
    cut = np.convolve(-np.clip((share + 6) * 1.5, 0, most), np.ones(3) / 3, mode="same")
    return audio + band * (_ride(cut, hop, len(audio)) - 1)


def true_peaks(audio, hop: int):
    """The highest point of the waveform in each `hop` samples, between samples too (4x oversampled)."""
    import numpy as np

    n = -(-len(audio) // hop)
    out, step, edge = np.zeros(n), max(1, 200_000 // hop), 64
    x = np.pad(audio, (edge, n * hop - len(audio) + edge))
    for a in range(0, n, step):  # a stretch at a time: a long passage oversampled whole takes gigabytes
        b = min(n, a + step)
        part = x[a * hop : b * hop + 2 * edge]
        up = np.fft.irfft(np.fft.rfft(part), 4 * len(part)) * 4
        out[a:b] = np.abs(up[4 * edge : 4 * edge + 4 * (b - a) * hop]).reshape(b - a, 4 * hop).max(1)
    return out


def _limit(audio, rate: int, ceiling: float):
    import numpy as np

    hop, reach = max(1, rate // 1000), 3  # 1 ms steps, easing in and out over 3
    peaks = true_peaks(audio, hop)
    need = np.minimum(1, ceiling / np.maximum(peaks, 1e-9))
    if need.min() >= 1:
        return audio
    wide = np.lib.stride_tricks.sliding_window_view(np.pad(need, 2 * reach, constant_values=1), 2 * reach + 1).min(1)
    gain = np.convolve(wide, np.ones(2 * reach + 1) / (2 * reach + 1), mode="valid")
    return audio * np.interp(np.arange(len(audio)), np.arange(len(gain)) * hop + hop / 2, gain)


def master(audio, rate: int, target: float = LOUDNESS):
    """A finished voice clip: rumble out, a little less mud and more presence, gentle compression,
    softer s sounds, then one loudness under a true-peak limit. Timing is unchanged."""
    import numpy as np

    audio = np.asarray(audio, dtype=np.float64)
    if not len(audio) or not np.any(np.abs(audio) > 1e-5):
        return audio.astype(np.float32)
    tone = lambda f: (f / 75) ** 2 / np.sqrt(1 + (f / 75) ** 4) * _bump(f, 250, -1.5, 0.6) * _bump(f, 3500, 2.0, 0.7)
    audio = _deess(_compress(_filtered(audio, rate, tone), rate), rate)
    top = 10 ** (CEILING / 20)
    for _ in range(2):  # limiting takes a little loudness back
        now = loudness(audio, rate)
        if not np.isfinite(now):
            break
        audio = _limit(audio * 10 ** ((target - now) / 20), rate, top)
    return np.clip(audio, -top, top).astype(np.float32)


# ---------------------------------------------------------------- the whole clip


def finish(text: str, audio, rate: int, delivery: str, starts: list[float] | None = None):
    """(clip, start of each word): the engine's audio with the direction's pauses, then mastered.
    `starts` are the engine's own word timings when it reports them; else they're worked out (align)."""
    import numpy as np

    d, words = DIRECTIONS[delivery], text.split()
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    spans = quiet_spans(audio, rate)
    if not spans:
        return master(audio, rate), list(starts or [0.0] * len(words))
    found, pauses = align(text, audio, rate)
    at = np.array(starts if starts and len(starts) == len(words) else found, dtype=float)
    first, last = spans[0][1], spans[-1][0]
    # keep the breath the engine left around the words, up to what the direction asks for
    lo, hi = max(0, first - int(0.03 * rate)), min(len(audio), last + int(0.08 * rate))
    pieces, cut = [np.zeros(int(d.lead * rate), np.float32)], lo
    shift = d.lead - lo / rate
    moved = at + shift
    for k, s, e in pauses:
        more = int(d.gap * rate) - (e - s)
        if more > 0 and SENTENCE_END.search(words[k - 1]):
            mid = (s + e) // 2
            pieces += [audio[cut:mid], np.zeros(more, np.float32)]
            cut = mid
            moved[k:] += more / rate
    pieces += [audio[cut:hi], np.zeros(int(d.tail * rate), np.float32)]
    fade = min(int(0.02 * rate), (hi - cut) // 2, len(pieces[1]) // 2)
    if fade > 0:
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        pieces[1] = pieces[1].copy()
        pieces[1][:fade] *= ramp
        pieces[-2] = pieces[-2].copy()
        pieces[-2][-fade:] *= ramp[::-1]
    clip = np.concatenate(pieces)
    moved = np.maximum.accumulate(np.clip(moved, 0, len(clip) / rate))
    return master(clip, rate), [round(float(x), 3) for x in moved]
