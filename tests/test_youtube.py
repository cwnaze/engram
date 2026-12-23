from datetime import datetime, timedelta, timezone

import pytest

from engram import youtube


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "DIR", tmp_path)
    monkeypatch.setattr(youtube, "SCHEDULE", tmp_path / "schedule.json")
    monkeypatch.setattr(youtube, "QUEUE", tmp_path / "queue.json")
    monkeypatch.setattr(youtube, "TOKEN", tmp_path / "token.json")


def local(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm).astimezone()


def test_default_schedule_is_sunday_videos_and_a_short_a_day():
    s = youtube.schedule()
    assert s["video"] == {"days": [6], "times": ["10:00"]}
    assert s["short"] == {"days": [0, 1, 2, 3, 4, 5], "times": ["12:00"]}


def test_slots_follow_the_rule_and_skip_taken_ones():
    rule = {"days": [6], "times": ["10:00"]}
    after = local(2026, 12, 19, 9)  # a Saturday
    sunday = local(2026, 12, 20, 10)
    assert youtube.slots(rule, after, set()) == [sunday]
    assert youtube.slots(rule, after, {sunday}) == [local(2026, 12, 27, 10)]


def test_shorts_take_one_slot_a_day_monday_to_saturday():
    rule = youtube.schedule()["short"]
    got = youtube.slots(rule, local(2026, 12, 20, 10), set(), count=7)  # from Sunday morning
    assert [g.weekday() for g in got] == [0, 1, 2, 3, 4, 5, 0]
    assert all((g.hour, g.minute) == (12, 0) for g in got)


def test_several_times_a_day():
    rule = {"days": [0], "times": ["09:00", "17:30"]}
    got = youtube.slots(rule, local(2026, 12, 20), set(), count=3)
    assert got == [local(2026, 12, 21, 9), local(2026, 12, 21, 17, 30), local(2026, 12, 28, 9)]


def test_bad_schedules_are_refused():
    with pytest.raises(ValueError):
        youtube.save_schedule({"video": {"days": [6], "times": ["25:00"]}, "short": {"days": [0], "times": ["12:00"]}})
    with pytest.raises(ValueError):
        youtube.save_schedule({"video": {"days": [], "times": ["10:00"]}, "short": {"days": [0], "times": ["12:00"]}})
    saved = youtube.save_schedule({"video": {"days": [6, 6, 9], "times": ["9:05"]}, "short": {"days": [2], "times": ["12:00"]}})
    assert saved["video"] == {"days": [6], "times": ["09:05"]}


def post(lid, kind="video", parent=""):
    return {"lesson_id": lid, "kind": kind, "parent": parent, "title": lid, "description": f"{lid}\n\n#shorts\n",
            "mp4": "/nope.mp4", "srt": "", "thumbnail": ""}


def test_a_videos_shorts_come_after_it_one_per_day():
    added = youtube.enqueue([post("v1"), *(post(f"s{i}", "short", "v1") for i in range(6))])
    video = datetime.fromisoformat(added[0]["publish_at"])
    shorts = [datetime.fromisoformat(e["publish_at"]) for e in added[1:]]
    assert video.weekday() == 6
    assert all(s > video for s in shorts)
    assert len({s.date() for s in shorts}) == 6
    assert all(s.weekday() != 6 for s in shorts)


def test_a_second_video_takes_the_next_sunday_and_requeueing_is_a_no_op():
    first = youtube.enqueue([post("v1")])[0]
    second = youtube.enqueue([post("v2")])[0]
    gap = datetime.fromisoformat(second["publish_at"]) - datetime.fromisoformat(first["publish_at"])
    assert gap == timedelta(days=7) or abs(gap - timedelta(days=7)) <= timedelta(hours=1)  # DST
    assert youtube.enqueue([post("v1")]) == []


def test_a_short_links_to_its_published_video():
    youtube.enqueue([post("v1"), post("s1", "short", "v1")])
    entries = youtube.queue()
    youtube._update(entries[0]["id"], video_id="abc123")
    text = youtube._short_description(entries[1], youtube.queue())
    assert "https://youtu.be/abc123" in text and text.rstrip().endswith("#shorts")


@pytest.mark.parametrize("privacy", ["public", "unlisted"])
def test_every_upload_and_reschedule_is_marked_as_made_with_ai(privacy, monkeypatch):
    monkeypatch.setattr(youtube, "schedule", lambda: {"privacy": privacy})
    sent = []
    monkeypatch.setattr(youtube, "_call", lambda method, url, body=None, **kw: sent.append(body))
    at = datetime(2027, 1, 3, 15, tzinfo=timezone.utc)
    assert youtube._status_body(at)["containsSyntheticMedia"] is True
    youtube._set_publish("abc", at)
    assert sent[0]["status"]["containsSyntheticMedia"] is True


def test_titles_fit_youtubes_limits():
    assert youtube._title("a <b> " + "x" * 200).startswith("a b ")
    assert len(youtube._title("x" * 200)) == 100


def test_a_shorts_thumbnail_waits_until_youtube_has_processed_it(tmp_path, monkeypatch):
    jpg = tmp_path / "t.jpg"
    jpg.write_bytes(b"jpg")
    entry = youtube.enqueue([{**post("s1", "short"), "thumbnail": str(jpg)}])[0]
    youtube._update(entry["id"], video_id="abc", status="scheduled")
    ready = []

    def send(video_id, path):
        if not ready:
            raise youtube.YouTubeError("YouTube said 400: still processing")

    monkeypatch.setattr(youtube, "set_thumbnail", send)
    monkeypatch.setattr(youtube, "status", lambda: {"connected": True})
    assert "once YouTube has processed" in youtube._thumbnail(entry, "abc")
    ready.append(True)
    youtube.process()
    done = youtube.queue()[0]
    assert not done["thumb_tries"] and not done["note"]
