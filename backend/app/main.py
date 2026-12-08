"""The HTTP API: upload a recording, follow its job, fetch the tab.

Run locally (from backend/):
    uvicorn app.main:app --reload

Uploads are checked (type, size, whether they decode, length) before a job is
created, so a bad file is refused at once. Accepted jobs run one at a time on
a background thread; clients poll ``/status`` and then fetch ``/result``.
Every error has the shape ``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.jobs import Job, JobError, JobStatus, JobStore
from app.service import make_tab
from pipeline.audio_validation import DEFAULT_MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, validate_audio
from pipeline.errors import PipelineError

log = logging.getLogger(__name__)

UPLOAD_CHUNK_BYTES = 1024 * 1024
TabMaker = Callable[..., dict[str, Any]]


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def create_app(
    storage_dir: Path | None = None,
    executor: Executor | None = None,
    tab_maker: TabMaker = make_tab,
    max_upload_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> FastAPI:
    """Build the app. Tests pass their own storage folder, executor and tab maker."""
    storage = storage_dir or Path(tempfile.gettempdir()) / "fretly-jobs"
    jobs = JobStore()
    state: dict[str, Executor] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        storage.mkdir(parents=True, exist_ok=True)
        # One worker: the model is heavy, and jobs run in the order they came in.
        state["executor"] = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="fretly-job")
        yield
        state["executor"].shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Fretly", summary="Guitar recordings to tablature", lifespan=lifespan)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = ", ".join(".".join(str(p) for p in e["loc"] if p != "body") for e in exc.errors())
        return _error(422, "invalid_request", f"Missing or invalid: {fields}." if fields else "Invalid request.")

    def run_job(job_id: str, audio: Path) -> None:
        try:
            result = tab_maker(audio, audio.parent, lambda stage: jobs.update(job_id, status=stage))
        except PipelineError as exc:
            jobs.update(job_id, status=JobStatus.FAILED, error=JobError(exc.code, exc.message))
        except Exception:  # anything unexpected: log it here, show the user only a generic message
            log.exception("job %s failed", job_id)
            jobs.update(job_id, status=JobStatus.FAILED,
                        error=JobError("internal_error", "Something went wrong while making the tab."))
        else:
            jobs.update(job_id, status=JobStatus.COMPLETED, result=result)

    def get_job(job_id: str) -> Job:
        job = jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", "No transcription with that ID.")
        return job

    @app.post("/api/transcriptions", status_code=202)
    def create_transcription(file: UploadFile = File(...)) -> dict[str, Any]:  # noqa: B008 (FastAPI's style)
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise ApiError(400, "unsupported_extension", f"Unsupported file type. Allowed: {allowed}.")
        job_id = jobs.new_id()
        folder = storage / job_id
        folder.mkdir(parents=True)
        audio = folder / f"input{suffix}"  # the client's file name never becomes a path
        try:
            size = 0
            with audio.open("wb") as out:
                while chunk := file.file.read(UPLOAD_CHUNK_BYTES):
                    size += len(chunk)
                    if size > max_upload_bytes:
                        raise ApiError(413, "file_too_large",
                                       f"Audio file exceeds the {max_upload_bytes / (1024 * 1024):g} MB limit.")
                    out.write(chunk)
            info = validate_audio(audio)
        except PipelineError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(400, exc.code, exc.message) from None
        except ApiError:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        audio_info = {"duration_s": round(info.duration_s, 3), "format": info.format}
        job = jobs.add(Job(job_id, Path(file.filename or "").name, audio_info))
        state["executor"].submit(run_job, job_id, audio)
        return job.to_dict()

    @app.get("/api/transcriptions/{job_id}")
    def read_transcription(job_id: str) -> dict[str, Any]:
        return get_job(job_id).to_dict()

    @app.get("/api/transcriptions/{job_id}/status")
    def read_status(job_id: str) -> dict[str, Any]:
        job = get_job(job_id)
        return {"id": job.id, "status": job.status.value, "finished": job.status.finished,
                "updated_at": job.updated_at.isoformat()}

    @app.get("/api/transcriptions/{job_id}/result")
    def read_result(job_id: str) -> dict[str, Any]:
        job = get_job(job_id)
        if job.status is JobStatus.FAILED and job.error is not None:
            raise ApiError(409, job.error.code, job.error.message)
        if job.result is None:
            raise ApiError(409, "not_ready", f"The tab isn't ready yet (status: {job.status.value}).")
        return {"id": job.id, **job.result}

    return app


app = create_app()
