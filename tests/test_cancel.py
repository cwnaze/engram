"""Cancel: work stops at once, even while a model is writing, and what it would have replaced stays."""

import json
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from engram import lessons as L
from engram import llm, server
from engram import video as V
from engram.schema import Lesson


def until(what, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def client():
    server.jobs.clear()
    yield TestClient(server.app)
    server.jobs.clear()


def test_a_model_that_is_writing_is_ended_at_once():
    stop, out = threading.Event(), {}

    def work():
        llm.stop_with(stop)
        try:
            llm._run_awake([sys.executable, "-c", "import time; time.sleep(60)"], "", 90, cwd=".")
        except llm.Stopped:
            out["after"] = time.monotonic() - t0

    t0 = time.monotonic()
    t = threading.Thread(target=work)
    t.start()
    time.sleep(0.3)
    stop.set()
    t.join(5)
    assert out["after"] < 4


def test_a_long_reply_still_arrives_whole():
    code = "import sys,time; s=sys.stdin.read(); time.sleep(1.2); sys.stdout.write(s*2)"
    got = llm._run_awake([sys.executable, "-c", code], "x" * 200_000, 30, cwd=".")
    assert got.returncode == 0 and got.stdout == "x" * 400_000


def test_the_flag_reaches_other_threads():
    stop = threading.Event()
    stop.set()
    llm.stop_with(stop)
    try:
        carried = llm.carry(lambda: "ran")
    finally:
        llm.stop_with(None)
    seen = {}

    def other():
        try:
            seen["got"] = carried()
        except llm.Stopped:
            seen["got"] = "stopped"

    t = threading.Thread(target=other)
    t.start()
    t.join()
    assert seen["got"] == "stopped" and carried is not None


def test_cancelling_a_job_ends_it_and_takes_it_off_the_list(client):
    seen = []

    def work(job):
        for n in range(500):
            job["stage"] = f"step {n}"
            seen.append(n)
            time.sleep(0.01)

    jid = server._run_job(work, meta={"kind": "video", "title": "New video: T", "lesson": "t"}, with_status=True)
    assert until(lambda: seen)
    row = client.get("/api/jobs").json()[0]
    assert row["can_cancel"] and not row["stopping"]
    assert client.post(f"/api/jobs/{jid}/cancel").json() == {"ok": True}
    assert until(lambda: server.jobs[jid]["status"] == "cancelled")
    assert len(seen) < 400 and client.get("/api/jobs").json() == []
    assert client.post(f"/api/jobs/{jid}/cancel").status_code == 409


def test_a_render_that_reports_with_update_stops_too(client):
    """Export everything and a unit's export move their job along with job.update(...)."""
    def work(job):
        for n in range(500):
            job.update(stage=f"frame {n}")
            time.sleep(0.01)

    jid = server._run_job(work, meta={"kind": "export", "title": "E", "lesson": "t"}, with_status=True)
    client.post(f"/api/jobs/{jid}/cancel")
    assert until(lambda: server.jobs[jid]["status"] == "cancelled", 2)


def test_publishing_cant_be_cancelled(client):
    done = threading.Event()
    jid = server._run_job(done.wait, meta={"kind": "publish", "title": "P", "lesson": "t"})
    assert not client.get("/api/jobs").json()[0]["can_cancel"]
    assert client.post(f"/api/jobs/{jid}/cancel").status_code == 400
    done.set()


def test_a_cancelled_remake_leaves_the_old_video_and_its_storyboards(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "FILM", tmp_path)
    old = Lesson.model_validate({"id": "t", "title": "T", "summary": "s", "youtube": True, "source_note": "N",
                                 "video": {"scenes": [{"heading": "h", "beats": [{"narration": "Hi there.", "actions": []}]}]}})
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "storyboard-1.json").write_text("old")

    class Vault:
        def read(self, name):
            return {"body": "b", "sections": []}

    def make(lesson, *a, **k):
        (tmp_path / "t" / "storyboard-1.json").write_text("new")
        raise llm.Stopped("stopped")

    monkeypatch.setattr(V, "make_video", make)
    saved = []
    monkeypatch.setattr(L.store, "save", saved.append)
    with pytest.raises(llm.Stopped):
        L.add_video(Vault(), old)
    assert saved == [] and (tmp_path / "t" / "storyboard-1.json").read_text() == "old"
    assert not (tmp_path / "t" / "remake.json").exists()
    assert len(list(tmp_path.glob("t-cancelled-*"))) == 1 and not list(tmp_path.glob("t-before-remake-*"))


def test_a_job_is_still_plain_json(client):
    done = threading.Event()
    jid = server._run_job(done.wait, meta={"kind": "export", "title": "E", "lesson": "t"})
    assert json.loads(json.dumps(client.get(f"/api/jobs/{jid}").json()))["status"] == "running"
    done.set()


def test_a_job_that_starts_at_once_can_say_where_it_is(client, monkeypatch):
    """The job's thread can run before the request that started it has the job's id."""
    monkeypatch.setattr(server, "_lesson", lambda i: Lesson.model_validate({"id": "t", "title": "T", "summary": "s", "youtube": True, "source_note": "N"}))
    monkeypatch.setattr(server, "_vault", lambda: None)

    def add(vault, lesson, context="", log=None):
        log("Writing the storyboard")
        return lesson

    monkeypatch.setattr(server, "add_video", add)

    class Now:  # a thread that has finished by the time start() returns
        def __init__(self, target, daemon=True):
            self.start = target

    monkeypatch.setattr(server.threading, "Thread", Now)
    got = server.make_lesson_video("t")
    assert server.jobs[got["job"]]["status"] == "done" and server.jobs[got["job"]]["stage"] == "Writing the storyboard"
