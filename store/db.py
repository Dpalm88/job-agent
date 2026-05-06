"""
SQLite store for jobs and their Claude-generated scores.

Schema:
  jobs       — one row per posting, dedup'd on (source, external_id)
  scores     — one row per (job_id, scored_at), keeping history if you re-score
  status     — track whether you've seen / applied / dismissed a job

The store is idempotent: re-running ingest won't create duplicates, but it
WILL refresh the description in case the company edited the posting.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "jobs.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    company         TEXT NOT NULL,
    title           TEXT NOT NULL,
    location        TEXT,
    url             TEXT,
    description     TEXT,
    updated_at      TEXT,
    first_seen_at   TEXT NOT NULL,
    last_seen_at    TEXT NOT NULL,
    UNIQUE(source, external_id)
);

CREATE TABLE IF NOT EXISTS scores (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL,
    score       INTEGER NOT NULL,
    fit_summary TEXT,
    concerns    TEXT,
    why_apply   TEXT,
    raw_json    TEXT,
    scored_at   TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(id)
);

CREATE TABLE IF NOT EXISTS status (
    job_id      INTEGER PRIMARY KEY,
    state       TEXT NOT NULL DEFAULT 'new',  -- new | seen | applied | dismissed
    notified_at TEXT,
    updated_at  TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(id)
);

CREATE INDEX IF NOT EXISTS idx_scores_job ON scores(job_id);
CREATE INDEX IF NOT EXISTS idx_status_state ON status(state);
"""


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as c:
        c.executescript(SCHEMA)


def upsert_job(job: dict) -> tuple[int, bool]:
    """
    Insert or update a job. Returns (job_id, is_new).
    is_new=True means we hadn't seen this posting before.
    """
    now = datetime.utcnow().isoformat(timespec="seconds")
    with connect() as c:
        existing = c.execute(
            "SELECT id FROM jobs WHERE source=? AND external_id=?",
            (job["source"], job["external_id"]),
        ).fetchone()

        if existing:
            c.execute(
                """UPDATE jobs SET title=?, location=?, url=?, description=?,
                   updated_at=?, last_seen_at=? WHERE id=?""",
                (job["title"], job["location"], job["url"], job["description"],
                 job["updated_at"], now, existing["id"]),
            )
            return existing["id"], False

        cur = c.execute(
            """INSERT INTO jobs
               (source, external_id, company, title, location, url, description,
                updated_at, first_seen_at, last_seen_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (job["source"], job["external_id"], job["company"], job["title"],
             job["location"], job["url"], job["description"], job["updated_at"],
             now, now),
        )
        c.execute(
            "INSERT INTO status (job_id, state, updated_at) VALUES (?, 'new', ?)",
            (cur.lastrowid, now),
        )
        return cur.lastrowid, True


def jobs_needing_score() -> list[sqlite3.Row]:
    """Jobs that have never been scored."""
    with connect() as c:
        return c.execute(
            """SELECT j.* FROM jobs j
               LEFT JOIN scores s ON s.job_id = j.id
               WHERE s.id IS NULL
               ORDER BY j.first_seen_at DESC"""
        ).fetchall()


def save_score(job_id: int, score_data: dict) -> None:
    now = datetime.utcnow().isoformat(timespec="seconds")
    with connect() as c:
        c.execute(
            """INSERT INTO scores (job_id, score, fit_summary, concerns, why_apply,
                                   raw_json, scored_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (job_id, score_data["score"], score_data.get("fit_summary"),
             score_data.get("concerns"), score_data.get("why_apply"),
             json.dumps(score_data), now),
        )


def top_matches(min_score: int = 70, limit: int = 20,
                only_unnotified: bool = False) -> list[sqlite3.Row]:
    """Latest score per job, filtered by min_score and (optionally) unnotified."""
    where_extra = "AND st.notified_at IS NULL" if only_unnotified else ""
    with connect() as c:
        return c.execute(
            f"""
            SELECT j.id, j.company, j.title, j.location, j.url,
                   s.score, s.fit_summary, s.concerns, s.why_apply,
                   st.state, j.first_seen_at
            FROM jobs j
            JOIN (
              SELECT job_id, MAX(id) AS latest_id FROM scores GROUP BY job_id
            ) latest ON latest.job_id = j.id
            JOIN scores s ON s.id = latest.latest_id
            JOIN status st ON st.job_id = j.id
            WHERE s.score >= ?
              AND st.state IN ('new', 'seen')
              {where_extra}
            ORDER BY s.score DESC, j.first_seen_at DESC
            LIMIT ?
            """,
            (min_score, limit),
        ).fetchall()


def mark_notified(job_ids: list[int]) -> None:
    if not job_ids:
        return
    now = datetime.utcnow().isoformat(timespec="seconds")
    placeholders = ",".join("?" * len(job_ids))
    with connect() as c:
        c.execute(
            f"UPDATE status SET notified_at=?, updated_at=? WHERE job_id IN ({placeholders})",
            (now, now, *job_ids),
        )


def set_state(job_id: int, state: str) -> None:
    """state in: new | seen | applied | dismissed"""
    now = datetime.utcnow().isoformat(timespec="seconds")
    with connect() as c:
        c.execute(
            "UPDATE status SET state=?, updated_at=? WHERE job_id=?",
            (state, now, job_id),
        )
