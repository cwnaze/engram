"""Spaced repetition (SM-2) and lesson progress, in SQLite."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import settings

GRADES = {"again": 0, "hard": 1, "good": 2, "easy": 3}


def now() -> datetime:
    return datetime.now(timezone.utc)


def schedule(ease: float, interval: float, reps: int, grade: int) -> tuple[float, float, int]:
    """SM-2 adapted to four buttons. Returns (ease, interval_days, reps)."""
    if grade == 0:
        return max(1.3, ease - 0.2), 10 / 1440, 0  # back in 10 minutes
    if reps == 0:
        interval = {1: 0.5, 2: 1, 3: 3}[grade]
    elif reps == 1:
        interval = {1: 2, 2: 3, 3: 5}[grade]
    else:
        interval = interval * {1: 1.2, 2: ease, 3: ease * 1.3}[grade]
    ease = max(1.3, ease + {1: -0.15, 2: 0.0, 3: 0.15}[grade])
    return ease, interval, reps + 1


class SRS:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS cards (
                  id TEXT PRIMARY KEY, lesson_id TEXT NOT NULL, data TEXT NOT NULL,
                  ease REAL NOT NULL DEFAULT 2.5, interval REAL NOT NULL DEFAULT 0,
                  reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
                  due TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reviews (
                  card_id TEXT, grade INTEGER, at TEXT);
                CREATE TABLE IF NOT EXISTS progress (
                  lesson_id TEXT, phase TEXT, at TEXT, PRIMARY KEY (lesson_id, phase));
                CREATE TABLE IF NOT EXISTS positions (
                  lesson_id TEXT PRIMARY KEY, beat INTEGER NOT NULL, checks TEXT, at TEXT);
                CREATE TABLE IF NOT EXISTS sessions_done (
                  plan_id TEXT, session_id TEXT, at TEXT, PRIMARY KEY (plan_id, session_id));
                CREATE TABLE IF NOT EXISTS exam_attempts (
                  id TEXT PRIMARY KEY, exam_id TEXT NOT NULL, started TEXT, submitted TEXT,
                  answers TEXT, results TEXT, score REAL, total REAL);
                """
            )
            cols = {r["name"] for r in self.db.execute("PRAGMA table_info(cards)")}
            if "deadline" not in cols:
                self.db.execute("ALTER TABLE cards ADD COLUMN deadline TEXT")
            if "plan_id" not in cols:
                self.db.execute("ALTER TABLE cards ADD COLUMN plan_id TEXT")
            self.db.commit()

    def add_cards(self, lesson_id: str, cards: list[dict], *, due: datetime | None = None,
                  deadline: datetime | None = None, plan_id: str | None = None) -> None:
        """New cards become due at `due` (default now). With a deadline (the exam), review
        intervals are capped so every card comes back at least once more before it."""
        with self.lock, self.db:
            for c in cards:
                self.db.execute(
                    "INSERT OR IGNORE INTO cards (id, lesson_id, data, due, deadline, plan_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (c["id"], lesson_id, json.dumps(c), (due or now()).isoformat(),
                     deadline.isoformat() if deadline else None, plan_id),
                )

    def answer_check(self, lesson_id: str, card: dict, right: bool) -> dict:
        """A quick check answered in a lesson's video becomes a practice card graded by that answer:
        a miss comes back in minutes, a hit after the usual first interval. It joins the plan the
        lesson's other cards belong to, so it's capped by the same exam."""
        with self.lock:
            r = self.db.execute("SELECT plan_id, deadline FROM cards WHERE lesson_id=? AND plan_id IS NOT NULL LIMIT 1",
                                (lesson_id,)).fetchone()
        self.add_cards(lesson_id, [card], plan_id=r["plan_id"] if r else None,
                       deadline=datetime.fromisoformat(r["deadline"]) if r and r["deadline"] else None)
        return self.review(card["id"], "good" if right else "again")

    def update_card_data(self, cards: list[dict]) -> None:
        """New wording for existing cards; their review schedule and history stay as they are."""
        with self.lock, self.db:
            for c in cards:
                self.db.execute("UPDATE cards SET data=? WHERE id=?", (json.dumps(c), c["id"]))

    def attach_plan(self, lesson_id: str, plan_id: str, due: datetime | None, deadline: datetime | None) -> None:
        """Tie an existing lesson's unreviewed cards to a plan's schedule."""
        with self.lock, self.db:
            self.db.execute("UPDATE cards SET plan_id=?, deadline=? WHERE lesson_id=?",
                            (plan_id, deadline.isoformat() if deadline else None, lesson_id))
            if due:
                self.db.execute("UPDATE cards SET due=? WHERE lesson_id=? AND reps=0 AND lapses=0", (due.isoformat(), lesson_id))

    def remove_lesson(self, lesson_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM cards WHERE lesson_id = ?", (lesson_id,))
            self.db.execute("DELETE FROM progress WHERE lesson_id = ?", (lesson_id,))
            self.db.execute("DELETE FROM positions WHERE lesson_id = ?", (lesson_id,))

    def due(self, lesson_id: str | None = None, limit: int = 50, plan_id: str | None = None,
            lesson_ids: list[str] | None = None) -> list[dict]:
        q = "SELECT * FROM cards WHERE due <= ?"
        args: list = [now().isoformat()]
        if lesson_id:
            q += " AND lesson_id = ?"
            args.append(lesson_id)
        if plan_id:
            q += " AND plan_id = ?"
            args.append(plan_id)
        if lesson_ids is not None:
            q += f" AND lesson_id IN ({','.join('?' * len(lesson_ids)) or 'NULL'})"
            args.extend(lesson_ids)
        q += " ORDER BY due LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.db.execute(q, args).fetchall()
        return [{**json.loads(r["data"]), "lesson_id": r["lesson_id"], "reps": r["reps"]} for r in rows]

    def counts(self) -> dict:
        with self.lock:
            rows = self.db.execute(
                "SELECT lesson_id, COUNT(*) AS n, SUM(due <= ?) AS due FROM cards GROUP BY lesson_id",
                (now().isoformat(),),
            ).fetchall()
        return {r["lesson_id"]: {"cards": r["n"], "due": r["due"] or 0} for r in rows}

    def review(self, card_id: str, grade_name: str) -> dict:
        """Grade a card and set when it comes back. Answered right before it's due, it keeps its due date
        and its gap: recalling something minutes later says little about weeks later, so practicing again
        the same day mustn't push it away. A miss always counts, and so does the first right answer after one."""
        grade = GRADES[grade_name]
        with self.lock, self.db:
            row = self.db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
            if row is None:
                raise KeyError(card_id)
            at, due = now(), datetime.fromisoformat(row["due"])
            relearning = row["reps"] == 0 and row["lapses"] > 0  # its last answer was a miss
            early = grade > 0 and at < due and not relearning
            ease, interval, reps = (row["ease"], row["interval"], row["reps"]) if early else \
                schedule(row["ease"], row["interval"], row["reps"], grade)
            exam = datetime.fromisoformat(row["deadline"]) if row["deadline"] else None
            # see it again at least once before the exam (a card can join an exam after its date was set)
            if exam and exam > at and not (early and due < exam):
                interval = min(interval, max(10 / 1440, (exam - at).total_seconds() / 86400 / 2))
                early = False
            if not early:
                due = at + timedelta(days=interval)
            self.db.execute(
                "UPDATE cards SET ease=?, interval=?, reps=?, lapses=lapses+?, due=? WHERE id=?",
                (ease, interval, reps, int(grade == 0), due.isoformat(), card_id),
            )
            self.db.execute("INSERT INTO reviews VALUES (?, ?, ?)", (card_id, grade, at.isoformat()))
        return {"due": due.isoformat(), "interval_days": round((due - at).total_seconds() / 86400, 3)}

    def mark(self, lesson_id: str, phase: str) -> None:
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO progress VALUES (?, ?, ?)", (lesson_id, phase, now().isoformat()))

    def set_position(self, lesson_id: str, beat: int, checks: dict | None = None) -> None:
        """Where the learner is in a lesson's video (a beat index, and the quick checks answered so
        far), so it resumes there. Beat 0 clears it."""
        with self.lock, self.db:
            if beat <= 0:
                self.db.execute("DELETE FROM positions WHERE lesson_id = ?", (lesson_id,))
            else:
                self.db.execute("INSERT OR REPLACE INTO positions VALUES (?, ?, ?, ?)",
                                (lesson_id, beat, json.dumps(checks or {}), now().isoformat()))

    def position(self, lesson_id: str) -> dict:
        with self.lock:
            r = self.db.execute("SELECT beat, checks FROM positions WHERE lesson_id = ?", (lesson_id,)).fetchone()
        return {"beat": r["beat"], "checks": json.loads(r["checks"] or "{}")} if r else {"beat": 0, "checks": {}}

    def session_done(self, plan_id: str, session_id: str, done: bool = True) -> None:
        with self.lock, self.db:
            if done:
                self.db.execute("INSERT OR REPLACE INTO sessions_done VALUES (?, ?, ?)", (plan_id, session_id, now().isoformat()))
            else:
                self.db.execute("DELETE FROM sessions_done WHERE plan_id=? AND session_id=?", (plan_id, session_id))

    def sessions_done(self, plan_id: str) -> dict[str, str]:
        with self.lock:
            rows = self.db.execute("SELECT session_id, at FROM sessions_done WHERE plan_id=?", (plan_id,)).fetchall()
        return {r["session_id"]: r["at"] for r in rows}

    def plan_card_stats(self, plan_id: str) -> dict:
        with self.lock:
            r = self.db.execute(
                "SELECT COUNT(*) AS n, SUM(due <= ?) AS due, SUM(reps > 0) AS seen FROM cards WHERE plan_id=?",
                (now().isoformat(), plan_id),
            ).fetchone()
            acc = self.db.execute(
                "SELECT AVG(r.grade >= 2) AS acc, COUNT(*) AS n FROM reviews r JOIN cards c ON c.id = r.card_id WHERE c.plan_id=?",
                (plan_id,),
            ).fetchone()
        return {"cards": r["n"] or 0, "due": r["due"] or 0, "seen": r["seen"] or 0,
                "accuracy": round(acc["acc"], 3) if acc["acc"] is not None else None, "reviews": acc["n"]}

    def save_attempt(self, attempt: dict) -> None:
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO exam_attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (attempt["id"], attempt["exam_id"], attempt.get("started"), attempt.get("submitted"),
                 json.dumps(attempt.get("answers", {})), json.dumps(attempt.get("results")),
                 attempt.get("score"), attempt.get("total")),
            )

    def attempts(self, exam_id: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM exam_attempts WHERE exam_id=? ORDER BY submitted DESC", (exam_id,)).fetchall()
        return [{**dict(r), "answers": json.loads(r["answers"] or "{}"), "results": json.loads(r["results"] or "null")} for r in rows]

    def progress(self) -> dict[str, list[str]]:
        with self.lock:
            rows = self.db.execute("SELECT lesson_id, phase FROM progress").fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["lesson_id"], []).append(r["phase"])
        return out


srs = SRS(settings.data / "engram.db")
