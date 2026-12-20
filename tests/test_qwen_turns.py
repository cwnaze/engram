"""Qwen makes live lines one at a time in the order the player needs them (tts._Turns)."""

import threading
import time
from pathlib import Path

from engram import tts


def _start(turns, order, name, at, now=False, run=1, hold=0.05, errors=None):
    def go():
        try:
            with turns.turn(Path(name), at, now, run):
                order.append(name)
                time.sleep(hold)
        except tts.Superseded:
            (errors if errors is not None else []).append(name)

    t = threading.Thread(target=go)
    t.start()
    time.sleep(0.02)  # requests arrive in this order
    return t


def test_lines_are_made_in_playback_order_whenever_they_were_asked_for():
    turns, order = tts._Turns(), []
    busy = _start(turns, order, "busy", 0, now=True, hold=0.3)
    # asked for at different moments, each as "the 8th line ahead" of its own beat: playback order wins
    ts = [_start(turns, order, f"line{k}", k) for k in (9, 10, 12, 11)]
    ts.append(_start(turns, order, "line5", 5, now=True))
    for t in [busy, *ts]:
        t.join(5)
    assert order == ["busy", "line5", "line9", "line10", "line11", "line12"]


def test_a_line_asked_for_twice_is_made_once():
    turns, order = tts._Turns(), []
    busy = _start(turns, order, "busy", 0, now=True, hold=0.2)
    a = _start(turns, order, "line", 4)
    b = _start(turns, order, "line", 4, now=True)
    c = _start(turns, order, "other", 5)
    for t in (busy, a, b, c):
        t.join(5)
    # both callers for "line" get a turn back to back, before "other" (synthesize finds it cached on the second)
    assert order == ["busy", "line", "line", "other"]


def test_a_skip_drops_the_old_positions_look_aheads_but_not_a_line_being_waited_on():
    turns, order, dropped = tts._Turns(), [], []
    busy = _start(turns, order, "busy", 0, now=True, run=1, hold=0.3)
    stale = [_start(turns, order, f"old{k}", k, run=1, errors=dropped) for k in (1, 2)]
    waited = _start(turns, order, "old-now", 0, now=True, run=1)
    fresh = _start(turns, order, "new-now", 30, now=True, run=2)
    for t in [busy, *stale, waited, fresh]:
        t.join(5)
    assert sorted(dropped) == ["old1", "old2"]
    assert order == ["busy", "new-now", "old-now"]
