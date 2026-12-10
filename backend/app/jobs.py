"""Transcription jobs and where they're kept.

A job moves through the stages in ``JobStatus`` in order and ends COMPLETED or
FAILED. Jobs live in memory for now (phase 4.1), so they're lost on restart.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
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


class JobStore:
    """Jobs by ID, safe to use from the request handlers and the worker thread at once."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def add(self, job: Job) -> Job:
        with self._lock:
            self._jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **changes: Any) -> Job:
        with self._lock:
            job = replace(self._jobs[job_id], updated_at=_now(), **changes)
            self._jobs[job_id] = job
            return job
