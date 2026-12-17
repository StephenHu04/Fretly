"""The HTTP API: upload a recording, follow its job, fetch the tab.

Run locally (from backend/):
    uvicorn app.main:app --reload

Uploads are checked (type, size, whether they decode, length) before a job is
created, so a bad file is refused at once. Accepted jobs run one at a time on
a background thread, which loads the model once when the server starts
(decision 008); clients poll ``/status`` and then fetch ``/result``. An upload
identical to an earlier finished one (same bytes, by SHA-256, and the same
settings) is answered from memory without running the model. Every error has the shape
``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.jobs import Job, JobError, JobStatus, JobStore
from app.service import make_tab
from app.settings import TabSettings
from pipeline.audio_validation import DEFAULT_MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, validate_audio
from pipeline.errors import PipelineError
from pipeline.transcribe import PredictFn, load_model_predict
from tab.fretboard import DEFAULT_MAX_FRET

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
    load_predict: Callable[[], PredictFn] = load_model_predict,
) -> FastAPI:
    """Build the app. Tests pass their own storage folder, executor, tab maker and model."""
    storage = storage_dir or Path(tempfile.gettempdir()) / "fretly-jobs"
    jobs = JobStore()
    state: dict[str, Executor] = {}
    model: dict[str, PredictFn] = {}  # loaded once, used only on the worker thread
    # Finished results by the upload's SHA-256 and its settings.
    results: dict[tuple[str, TabSettings], dict[str, Any]] = {}
    results_lock = threading.Lock()

    def predictor() -> PredictFn:
        """The loaded model, loading it if needed. A failed load is tried again by the next job."""
        if "predict" not in model:
            model["predict"] = load_predict()
        return model["predict"]

    def warm_up() -> None:
        try:
            predictor()
        except PipelineError as exc:  # the jobs will report it
            log.warning("model not loaded at start-up: %s", exc.message)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        storage.mkdir(parents=True, exist_ok=True)
        # One worker: the model is heavy, and jobs run in the order they came in.
        state["executor"] = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="fretly-job")
        state["executor"].submit(warm_up)  # first in the queue, so jobs wait for it rather than loading it again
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

    def run_job(job_id: str, audio: Path, digest: str, settings: TabSettings) -> None:
        try:
            result = tab_maker(audio, audio.parent, lambda stage: jobs.update(job_id, status=stage),
                               predict_fn=predictor(), settings=settings)
        except PipelineError as exc:
            jobs.update(job_id, status=JobStatus.FAILED, error=JobError(exc.code, exc.message))
        except Exception:  # anything unexpected: log it here, show the user only a generic message
            log.exception("job %s failed", job_id)
            jobs.update(job_id, status=JobStatus.FAILED,
                        error=JobError("internal_error", "Something went wrong while making the tab."))
        else:
            with results_lock:
                results[digest, settings] = result
            jobs.update(job_id, status=JobStatus.COMPLETED, result=result)

    def get_job(job_id: str) -> Job:
        job = jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", "No transcription with that ID.")
        return job

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """For the host's health checks: the server answers, and whether the model is loaded yet."""
        return {"status": "ok", "model_loaded": "predict" in model}

    @app.post("/api/transcriptions", status_code=202)
    def create_transcription(
        file: Annotated[UploadFile, File()],
        max_fret: Annotated[int, Form(ge=1, le=DEFAULT_MAX_FRET)] = DEFAULT_MAX_FRET,
        style: Annotated[Literal["balanced", "open", "lead"], Form()] = "balanced",
        chords: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        settings = TabSettings(max_fret, style, chords)
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise ApiError(400, "unsupported_extension", f"Unsupported file type. Allowed: {allowed}.")
        job_id = jobs.new_id()
        folder = storage / job_id
        folder.mkdir(parents=True)
        audio = folder / f"input{suffix}"  # the client's file name never becomes a path
        sha256 = hashlib.sha256()
        try:
            size = 0
            with audio.open("wb") as out:
                while chunk := file.file.read(UPLOAD_CHUNK_BYTES):
                    sha256.update(chunk)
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
        digest = sha256.hexdigest()
        with results_lock:
            cached = results.get((digest, settings))
        job = Job(job_id, Path(file.filename or "").name, audio_info, settings)
        if cached is not None:
            shutil.rmtree(folder, ignore_errors=True)  # the earlier job's files already cover it
            return jobs.add(replace(job, status=JobStatus.COMPLETED, result=cached, cached=True)).to_dict()
        jobs.add(job)
        state["executor"].submit(run_job, job_id, audio, digest, settings)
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
