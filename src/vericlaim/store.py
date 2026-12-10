"""Persist claim snapshots and record local review actions in SQLite."""

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from time import time
from uuid import uuid4


SCHEMA = """
CREATE TABLE IF NOT EXISTS claim_runs (
    run_id TEXT PRIMARY KEY,
    claim_id TEXT NOT NULL,
    route TEXT NOT NULL,
    created_at TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    run_id TEXT PRIMARY KEY REFERENCES claim_runs(run_id),
    status TEXT NOT NULL CHECK (status IN ('pending', 'evidence_requested')),
    revision INTEGER NOT NULL CHECK (revision >= 0)
);
CREATE TABLE IF NOT EXISTS review_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES reviews(run_id),
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    revision INTEGER NOT NULL,
    UNIQUE (run_id, revision)
);
CREATE TABLE IF NOT EXISTS estimate_corrections (
    predecessor TEXT PRIMARY KEY REFERENCES claim_runs(run_id),
    successor TEXT NOT NULL UNIQUE REFERENCES claim_runs(run_id)
);
CREATE TABLE IF NOT EXISTS intake_requests (
    request_key TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    owner TEXT NOT NULL,
    expires_at REAL NOT NULL,
    run_id TEXT REFERENCES claim_runs(run_id)
);
"""
INITIALIZE_LOCK = Lock()
INTAKE_LEASE_SECONDS = 600


class ReviewNotFound(LookupError):
    """The run has no review item."""


class ReviewConflict(ValueError):
    """The requested review transition is stale or has already happened."""


class IntakeConflict(ValueError):
    """The retry key is already in use for an active or different request."""


@dataclass(frozen=True)
class IntakeReservation:
    key: str
    owner: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def _connection(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=5, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with INITIALIZE_LOCK:
            if connection.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                connection.execute("PRAGMA journal_mode = WAL").fetchone()
            connection.executescript(SCHEMA)
        yield connection
    finally:
        connection.close()


def reserve_intake(db_path: Path, key: str, fingerprint: str) -> IntakeReservation | str:
    with _connection(db_path) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT fingerprint, expires_at, run_id FROM intake_requests WHERE request_key = ?", (key,),
        ).fetchone()
        now = time()
        if previous is not None:
            if previous["fingerprint"] != fingerprint:
                raise IntakeConflict("idempotency_key_reused")
            if previous["run_id"] is not None:
                return previous["run_id"]
            if previous["expires_at"] > now:
                raise IntakeConflict("intake_in_progress")
        reservation = IntakeReservation(key, uuid4().hex)
        connection.execute(
            """INSERT INTO intake_requests (request_key, fingerprint, owner, expires_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(request_key) DO UPDATE SET owner = excluded.owner, expires_at = excluded.expires_at""",
            (key, fingerprint, reservation.owner, now + INTAKE_LEASE_SECONDS),
        )
        return reservation


def abandon_intake(db_path: Path, reservation: IntakeReservation) -> None:
    with _connection(db_path) as connection:
        connection.execute(
            "DELETE FROM intake_requests WHERE request_key = ? AND owner = ? AND run_id IS NULL",
            (reservation.key, reservation.owner),
        )


def save_run(db_path: Path, result: dict, *, run_id: str | None = None,
             correction: tuple[str, int, str] | None = None, intake: IntakeReservation | None = None) -> str:
    run_id = run_id or uuid4().hex
    decision = result["decision"]
    snapshot = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with _connection(db_path) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO claim_runs (run_id, claim_id, route, created_at, snapshot) VALUES (?, ?, ?, ?, ?)",
            (run_id, decision["claim_id"], decision["route"], _utc_now(), snapshot),
        )
        if intake is not None:
            updated = connection.execute(
                "UPDATE intake_requests SET run_id = ? WHERE request_key = ? AND owner = ? AND run_id IS NULL",
                (run_id, intake.key, intake.owner),
            )
            if updated.rowcount != 1:
                raise IntakeConflict("intake_in_progress")
        if decision["route"] in {"human_review", "fraud_review"}:
            connection.execute(
                "INSERT INTO reviews (run_id, status, revision) VALUES (?, 'pending', 0)",
                (run_id,),
            )
        if correction:
            previous, revision, reason = correction
            updated = connection.execute(
                """UPDATE reviews SET revision = revision + 1
                   WHERE run_id = ? AND revision = ? AND status = 'evidence_requested'
                   AND NOT EXISTS (SELECT 1 FROM estimate_corrections WHERE predecessor = ?)
                   AND EXISTS (SELECT 1 FROM claim_runs WHERE run_id = ? AND claim_id = ?)""",
                (previous, revision, previous, previous, decision["claim_id"]),
            )
            if updated.rowcount != 1:
                raise ReviewConflict(previous)
            connection.execute("INSERT INTO estimate_corrections VALUES (?, ?)", (previous, run_id))
            connection.execute(
                """INSERT INTO review_events
                   (event_id, run_id, action, actor, created_at, reason, previous_status, new_status, revision)
                   VALUES (?, ?, 'replace_estimate', 'local_reviewer', ?, ?, 'evidence_requested', 'superseded', ?)""",
                (uuid4().hex, previous, _utc_now(), reason, revision + 1),
            )
    return run_id


def _read_run(connection: sqlite3.Connection, run_id: str) -> dict | None:
    row = connection.execute(
        """
        SELECT claim_runs.created_at, claim_runs.snapshot, reviews.status, reviews.revision,
               (SELECT predecessor FROM estimate_corrections WHERE successor = claim_runs.run_id) AS predecessor,
               (SELECT successor FROM estimate_corrections WHERE predecessor = claim_runs.run_id) AS successor
        FROM claim_runs LEFT JOIN reviews USING (run_id)
        WHERE claim_runs.run_id = ?
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        return None

    review = None
    if row["status"] is not None:
        events = connection.execute(
            """
            SELECT event_id, action, actor, created_at, reason, previous_status, new_status, revision
            FROM review_events WHERE run_id = ? ORDER BY revision
            """,
            (run_id,),
        )
        review = {
            "status": "superseded" if row["successor"] else row["status"],
            "revision": row["revision"],
            "events": [dict(event) for event in events],
        }
    return {
        **json.loads(row["snapshot"]),
        "run_id": run_id,
        "created_at": row["created_at"],
        "predecessor_run_id": row["predecessor"],
        "successor_run_id": row["successor"],
        "review": review,
    }


def get_run(db_path: Path, run_id: str) -> dict | None:
    with _connection(db_path) as connection, connection:
        connection.execute("BEGIN")
        return _read_run(connection, run_id)


def list_reviews(db_path: Path) -> list[dict]:
    with _connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT run_id, claim_id, route, created_at, status, revision
            FROM reviews JOIN claim_runs USING (run_id)
            WHERE NOT EXISTS (SELECT 1 FROM estimate_corrections WHERE predecessor = reviews.run_id)
            ORDER BY created_at DESC, run_id DESC
            """
        )
        return [dict(row) for row in rows]


def request_more_evidence(
    db_path: Path, run_id: str, expected_revision: int, reason: str,
) -> dict:
    with _connection(db_path) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        updated = connection.execute(
            """
            UPDATE reviews
            SET status = 'evidence_requested', revision = revision + 1
            WHERE run_id = ? AND revision = ? AND status = 'pending'
            """,
            (run_id, expected_revision),
        )
        if updated.rowcount != 1:
            if connection.execute("SELECT 1 FROM reviews WHERE run_id = ?", (run_id,)).fetchone() is None:
                raise ReviewNotFound(run_id)
            raise ReviewConflict(run_id)

        connection.execute(
            """
            INSERT INTO review_events (
                event_id, run_id, action, actor, created_at, reason, previous_status, new_status, revision
            )
            VALUES (?, ?, 'request_more_evidence', 'local_reviewer', ?, ?, 'pending', 'evidence_requested', ?)
            """,
            (uuid4().hex, run_id, _utc_now(), reason, expected_revision + 1),
        )
        result = _read_run(connection, run_id)
        assert result is not None
        return result


def record_voice_date_check(db_path: Path, run_id: str, expected_revision: int, reason: str) -> dict:
    with _connection(db_path) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        status = connection.execute(
            """UPDATE reviews SET revision = revision + 1
               WHERE run_id = ? AND revision = ?
               AND NOT EXISTS (SELECT 1 FROM estimate_corrections WHERE predecessor = reviews.run_id)
               RETURNING status""",
            (run_id, expected_revision),
        ).fetchone()
        if status is None:
            raise ReviewConflict(run_id)
        connection.execute(
            """INSERT INTO review_events
               (event_id, run_id, action, actor, created_at, reason, previous_status, new_status, revision)
               VALUES (?, ?, 'check_voice_date', 'local_reviewer', ?, ?, ?, ?, ?)""",
            (uuid4().hex, run_id, _utc_now(), reason, status["status"], status["status"], expected_revision + 1),
        )
        return _read_run(connection, run_id)
