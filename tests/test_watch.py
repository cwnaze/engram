from datetime import timedelta

import pytest

from engram import srs as srs_mod
from engram import watch


@pytest.fixture()
def db(tmp_path, monkeypatch):
    fresh = srs_mod.SRS(tmp_path / "engram.db")
    monkeypatch.setattr(watch, "srs", fresh)
    with fresh.lock, fresh.db:
        fresh.db.executescript("""
            CREATE TABLE IF NOT EXISTS video_events (lesson_id TEXT, session TEXT, at TEXT, type TEXT, scene INTEGER, beat INTEGER, data TEXT);
            CREATE TABLE IF NOT EXISTS reflections (lesson_id TEXT, part INTEGER, answer TEXT, correct INTEGER, feedback TEXT, at TEXT);""")
    return fresh


def ev(type, scene=None, **data):
    return {"type": type, "scene": scene, "data": data or None}


def test_stats_per_scene_and_per_setting(db):
    watch.log("L", "a", [ev("start", music=False, captions="off", rate=1), ev("scene", 0), ev("scene", 1), ev("pause", 1),
                         ev("predict", 1, right=True), ev("check", 1, right=True, first=True), ev("end")])
    watch.log("L", "b", [ev("start", music=True, captions="full", rate=2), ev("scene", 0), ev("seek", 0, **{"from": 3, "to": 1}),
                         ev("check", 1, right=False, first=True), ev("check", 1, right=True, first=False)])
    st = watch.stats("L", 2)
    assert st["sessions"] == 2 and st["finished"] == 1
    assert st["scenes"][0]["reached"] == 2 and st["scenes"][1]["reached"] == 1
    assert st["scenes"][0]["rewinds"] == 1 and st["scenes"][1]["pauses"] == 1
    assert st["scenes"][1]["check"] == 0.5 and st["scenes"][1]["checks"] == 2  # first tries only
    music = {r["value"]: r for r in st["settings"]["music"]}
    assert music["off"]["finished"] == 1.0 and music["on"]["finished"] == 0.0
    assert {r["value"] for r in st["settings"]["rate"]} == {"1x or slower", "faster than 1.5x"}


def test_later_recall_counts_only_reviews_an_hour_on(db):
    start = srs_mod.now()
    with db.lock, db.db:
        for at, grade in ((start, 2), (start + timedelta(minutes=5), 0), (start + timedelta(days=1), 2)):
            db.db.execute("INSERT INTO reviews VALUES (?, ?, ?)", ("L-check-1", grade, at.isoformat()))
    assert watch.stats("L", 2)["scenes"][1]["recall"] == 1.0


def test_unknown_events_are_dropped(db):
    assert watch.log("L", "s", [{"type": "nonsense"}, ev("scene", 0)]) == 1
