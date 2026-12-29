"""Transcription jobs and where they're kept.

A job moves through the stages in ``JobStatus`` in order and ends COMPLETED or
FAILED. Jobs are kept in SQLite (milestone 4.4, decision 034), so they survive
a restart; a job the restart interrupted is marked failed.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.settings import TabSettings


class JobStatus(StrEnum):
    PENDING = "pending"
    PREPROCESSING = "preprocessing"
    TRANSCRIBING = "transcribing"
    POST_PROCESSING = "post_processing"
    OPTIMIZING_TAB = "optimizing_tab"
    COMPLETED = "completed"
    FAILED = "failed"

    @property
    def finished(self) -> bool:
        return self in (JobStatus.COMPLETED, JobStatus.FAILED)


_FINISHED = tuple(s.value for s in JobStatus if s.finished)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class JobError:
    code: str
    message: str  # safe to show to a user: no paths, stderr or stack traces


@dataclass(frozen=True)
class Job:
    id: str
    filename: str
    audio: dict[str, Any]
    settings: TabSettings = TabSettings()
    status: JobStatus = JobStatus.PENDING
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)
    error: JobError | None = None
    result: dict[str, Any] | None = None
    cached: bool = False  # answered from an earlier identical upload, without running the model

    @property
    def recording_name(self) -> str:
        """The name its recording is kept under (``app.recordings``)."""
        return self.id + Path(self.filename).suffix.lower()

    def to_dict(self) -> dict[str, Any]:
        """The job as the API shows it (the result has its own endpoint)."""
        return {
            "id": self.id,
            "status": self.status.value,
            "filename": self.filename,
            "audio": self.audio,
            "settings": self.settings.to_dict(),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "cached": self.cached,
            "error": None if self.error is None else {"code": self.error.code, "message": self.error.message},
        }


def _to_json(job: Job) -> str:
    return json.dumps({**job.to_dict(), "result": job.result})


def _from_json(text: str) -> Job:
    data = json.loads(text)
    error = data["error"]
    return Job(
        id=data["id"],
        filename=data["filename"],
        audio=data["audio"],
        settings=TabSettings(**data["settings"]),
        status=JobStatus(data["status"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        updated_at=datetime.fromisoformat(data["updated_at"]),
        error=None if error is None else JobError(error["code"], error["message"]),
        result=data["result"],
        cached=data["cached"],
    )


def _settings_key(settings: TabSettings) -> str:
    return json.dumps(settings.to_dict(), sort_keys=True)


class QueueFull(Exception):
    """Too many jobs are waiting or running to take another."""


class JobStore:
    """Jobs by ID in one SQLite file, safe to use from the request handlers and the worker thread at once.

    Each job is stored whole as JSON, with the columns needed to look it up
    beside it. ``":memory:"`` keeps them in memory instead (for tests).
    """

    SCHEMA_VERSION = 3  # 2 added the profiles table, 3 the corrections

    def __init__(self, path: Path | str = ":memory:") -> None:
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            version = self._db.execute("PRAGMA user_version").fetchone()[0]
            if version > self.SCHEMA_VERSION:
                raise RuntimeError(f"{path}: job database version {version}, expected {self.SCHEMA_VERSION}")
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    digest TEXT NOT NULL,     -- SHA-256 of the upload
                    settings TEXT NOT NULL,   -- TabSettings as sorted JSON
                    updated_at TEXT NOT NULL,
                    job TEXT NOT NULL         -- the whole Job as JSON
                )"""
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS jobs_by_upload ON jobs (digest, settings, status)")
            # Sound profiles by their SHA-256; small, and kept until deleted by hand.
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, profile TEXT NOT NULL)"
            )
            # The tally of corrections (decision 045): what was moved where, kept after the job
            # expires. No audio, file names or tab; ``job_id`` only so a job's rows can be replaced.
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS corrections (
                    job_id TEXT NOT NULL,
                    note INTEGER NOT NULL,
                    pitch INTEGER NOT NULL,
                    from_string INTEGER NOT NULL,
                    from_fret INTEGER NOT NULL,
                    to_string INTEGER,           -- NULL: the note was deleted
                    to_fret INTEGER,
                    settings TEXT NOT NULL,      -- TabSettings as sorted JSON
                    saved_at TEXT NOT NULL,
                    PRIMARY KEY (job_id, note)
                )"""
            )
            self._db.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def add(self, job: Job, digest: str = "", max_unfinished: int | None = None) -> Job:
        """Store a new job. With ``max_unfinished``, raise QueueFull if that many haven't finished."""
        with self._lock:
            if max_unfinished is not None:
                unfinished = self._db.execute(
                    "SELECT COUNT(*) FROM jobs WHERE status NOT IN (?, ?)", _FINISHED
                ).fetchone()[0]
                if unfinished >= max_unfinished:
                    raise QueueFull
            self._db.execute(
                "INSERT INTO jobs (id, status, digest, settings, updated_at, job) VALUES (?, ?, ?, ?, ?, ?)",
                (job.id, job.status.value, digest, _settings_key(job.settings), job.updated_at.isoformat(), _to_json(job)),
            )
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self._db.execute("SELECT job FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else _from_json(row[0])

    def update(self, job_id: str, **changes: Any) -> Job:
        with self._lock:
            row = self._db.execute("SELECT job FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            job = replace(_from_json(row[0]), updated_at=_now(), **changes)
            self._db.execute(
                "UPDATE jobs SET status = ?, updated_at = ?, job = ? WHERE id = ?",
                (job.status.value, job.updated_at.isoformat(), _to_json(job), job_id),
            )
            return job

    def set_result(self, job_id: str, result: dict[str, Any]) -> Job:
        """Replace a finished job's result, keeping ``updated_at``: edits don't extend how long a job is kept."""
        with self._lock:
            row = self._db.execute("SELECT job FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            job = replace(_from_json(row[0]), result=result)
            self._db.execute("UPDATE jobs SET job = ? WHERE id = ?", (_to_json(job), job_id))
            return job

    def find_result(self, digest: str, settings: TabSettings) -> dict[str, Any] | None:
        """The result of the latest completed job for the same upload and settings, if any."""
        with self._lock:
            row = self._db.execute(
                "SELECT job FROM jobs WHERE digest = ? AND settings = ? AND status = ? "
                "ORDER BY updated_at DESC, rowid DESC LIMIT 1",
                (digest, _settings_key(settings), JobStatus.COMPLETED.value),
            ).fetchone()
        return None if row is None else _from_json(row[0]).result

    def fail_unfinished(self, error: JobError) -> int:
        """Mark every job that hasn't finished as failed (after a restart); returns how many."""
        with self._lock:
            ids = [
                r[0]
                for r in self._db.execute("SELECT id FROM jobs WHERE status NOT IN (?, ?)", _FINISHED)
            ]
        for job_id in ids:
            self.update(job_id, status=JobStatus.FAILED, error=error)
        return len(ids)

    def delete(self, job_id: str) -> bool:
        """Delete a finished job; False if there's no such job or it hasn't finished."""
        with self._lock:
            return self._db.execute(
                "DELETE FROM jobs WHERE id = ? AND status IN (?, ?)", (job_id, *_FINISHED)
            ).rowcount == 1

    def finished_before(self, cutoff: datetime) -> list[Job]:
        """The jobs that finished before ``cutoff`` (UTC)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT job FROM jobs WHERE updated_at < ? AND status IN (?, ?)", (cutoff.isoformat(), *_FINISHED)
            ).fetchall()
        return [_from_json(row[0]) for row in rows]

    def digest(self, job_id: str) -> str | None:
        """The SHA-256 of the job's upload, or None if there's no such job."""
        with self._lock:
            row = self._db.execute("SELECT digest FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else row[0]

    def add_profile(self, profile_id: str, text: str) -> None:
        """Store a profile under its ID; storing the same one again changes nothing."""
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO profiles (id, created_at, profile) VALUES (?, ?, ?)",
                (profile_id, _now().isoformat(), text),
            )

    def get_profile(self, profile_id: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT profile FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        return None if row is None else row[0]

    _CORRECTION_FIELDS = ("note", "pitch", "from_string", "from_fret", "to_string", "to_fret")

    def set_corrections(self, job_id: str, settings: TabSettings, changed: list[dict[str, Any]]) -> None:
        """Replace a job's rows in the tally; an empty list removes them."""
        saved_at = _now().isoformat()
        with self._lock:
            self._db.execute("BEGIN")  # all of a job's rows change together
            try:
                self._db.execute("DELETE FROM corrections WHERE job_id = ?", (job_id,))
                self._db.executemany(
                    "INSERT INTO corrections (job_id, note, pitch, from_string, from_fret, to_string, to_fret, "
                    "settings, saved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(job_id, *(c[f] for f in self._CORRECTION_FIELDS), _settings_key(settings), saved_at)
                     for c in changed],
                )
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def corrections(self) -> list[dict[str, Any]]:
        """Every correction in the tally, with its job's settings."""
        with self._lock:
            rows = self._db.execute(
                f"SELECT {', '.join(self._CORRECTION_FIELDS)}, settings FROM corrections ORDER BY saved_at, job_id, note"
            ).fetchall()
        fields = (*self._CORRECTION_FIELDS, "settings")
        return [{**dict(zip(fields, row, strict=True)), "settings": json.loads(row[-1])} for row in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
