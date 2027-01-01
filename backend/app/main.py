"""The HTTP API: upload a recording, follow its job, fetch the tab.

Run locally (from backend/):
    uvicorn app.main:app --reload

Uploads are checked (type, size, whether they decode, length) before a job is
created, so a bad file is refused at once. Accepted jobs run one at a time on
a background thread, which loads the model once when the server starts
(decision 008); clients poll ``/status`` and then fetch ``/result``. An upload
identical to an earlier finished one (same bytes, by SHA-256, and the same
settings) is answered from that job's result without running the model. Jobs
are kept in SQLite in the storage folder, so they survive a restart (decision
034). A job's working files are deleted when it finishes; the job and its
recording a week later (decisions 035 and 036). Every error has the shape
``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Body, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.background import BackgroundTask

from app.edits import EditError, corrections, edited_version, note_from_dict
from app.jobs import Job, JobError, JobStatus, JobStore, QueueFull
from app.recordings import LocalRecordings, Recordings, RecordingsError, S3Recordings, S3Uploads
from app.service import make_tab
from app.settings import PROFILE_ID, TabSettings
from pipeline.audio_validation import DEFAULT_MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, validate_audio
from pipeline.errors import PipelineError
from pipeline.transcribe import PredictFn, load_model_predict
from tab.assign import Assignment, TabNote
from tab.export import tab_midi
from tab.fretboard import DEFAULT_MAX_FRET, STANDARD_TUNING, Fretboard, Position
from tab.string_model import Profile

log = logging.getLogger(__name__)

UPLOAD_CHUNK_BYTES = 1024 * 1024
FORM_OVERHEAD_BYTES = 64 * 1024  # room for the form around the file, when checking a request's size
KEEP_JOBS_FOR = timedelta(days=7)
MAX_PROFILE_BYTES = 256 * 1024  # a saved profile is about 20 KB
MAX_UNFINISHED_JOBS = 10
JOB_FOLDER = re.compile(r"[0-9a-f]{32}")  # JobStore.new_id
PLAYBACK_PREFIX = "recording-"  # a recording on its way to the browser
TabMaker = Callable[..., dict[str, Any]]
# For playing a kept recording in the browser (decision 043); every supported extension is here.
AUDIO_TYPES = {
    ".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg", ".mp3": "audio/mpeg",
    ".aiff": "audio/aiff", ".aif": "audio/aiff", ".m4a": "audio/mp4", ".aac": "audio/aac",
}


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
    keep_jobs_for: timedelta = KEEP_JOBS_FOR,
    max_unfinished_jobs: int = MAX_UNFINISHED_JOBS,
    recordings: Recordings | None = None,
    cors_origins: Sequence[str] | None = None,
    jobs: Any = None,
    uploads: S3Uploads | None = None,
    invoke: Callable[[str], None] | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own storage folder, executor, tab maker and model.

    Without ``storage_dir``, uploads and the job database go to
    ``$FRETLY_STORAGE_DIR``, or a ``fretly-jobs`` folder in the system temp folder.
    Recordings are kept there too, or in the S3 bucket ``$FRETLY_S3_BUCKET`` if that's set.
    Without ``cors_origins``, the web origins allowed to call the API come from
    ``$FRETLY_CORS_ORIGINS`` (comma-separated); by default there are none.

    On Lambda (decision 044): jobs go in the DynamoDB table ``$FRETLY_DYNAMODB_TABLE``
    (or ``jobs``), uploads come straight to S3 when ``$FRETLY_UPLOADS`` is ``s3`` (or
    ``uploads``), and ``invoke`` starts a job in another invocation, which calls
    ``app.state.run_stored_job``. ``app.state.recover`` tidies up after jobs that died.
    """
    storage = storage_dir or Path(os.environ.get("FRETLY_STORAGE_DIR") or Path(tempfile.gettempdir()) / "fretly-jobs")
    storage.mkdir(parents=True, exist_ok=True)
    if jobs is None:
        table = os.environ.get("FRETLY_DYNAMODB_TABLE")
        if table:
            from app.dynamo_jobs import DynamoJobStore  # only the Lambda image needs boto3

            jobs = DynamoJobStore(table, keep_for=keep_jobs_for)
        else:
            jobs = JobStore(storage / "jobs.sqlite3")
    state: dict[str, Executor] = {}
    model: dict[str, PredictFn] = {}  # loaded once, used only on the worker thread

    if recordings is None:
        bucket = os.environ.get("FRETLY_S3_BUCKET")
        recordings = S3Recordings(bucket) if bucket else LocalRecordings(storage / "recordings")
    if uploads is None and os.environ.get("FRETLY_UPLOADS") == "s3":
        uploads = S3Uploads(os.environ["FRETLY_S3_BUCKET"])

    def keep_recording(job: Job, audio: Path) -> None:
        """Keep a job's recording. A failure is only logged: the tab doesn't depend on it."""
        try:
            recordings.save(job.recording_name, audio)
        except RecordingsError:
            log.exception("job %s: recording not kept", job.id)

    def delete_expired() -> None:
        try:
            for job in jobs.finished_before(datetime.now(UTC) - keep_jobs_for):
                recordings.delete(job.recording_name)  # first, so a failure is tried again next time
                jobs.delete(job.id)
        except RecordingsError:
            log.exception("expired jobs not deleted")

    def recover() -> None:
        """Tidy up after the last run: its unfinished jobs will never finish, and their files aren't needed."""
        interrupted = jobs.fail_unfinished(
            JobError("interrupted", "The server restarted before this job finished. Please upload the file again.")
        )
        if interrupted:
            log.warning("marked %d unfinished job(s) as failed after a restart", interrupted)
        for folder in storage.iterdir():
            if folder.is_dir() and (JOB_FOLDER.fullmatch(folder.name) or folder.name.startswith(PLAYBACK_PREFIX)):
                shutil.rmtree(folder, ignore_errors=True)
        delete_expired()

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
        recover()  # here rather than in create_app, so importing this module changes no jobs
        # One worker: the model is heavy, and jobs run in the order they came in.
        state["executor"] = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="fretly-job")
        state["executor"].submit(warm_up)  # first in the queue, so jobs wait for it rather than loading it again
        yield
        state["executor"].shutdown(wait=False, cancel_futures=True)
        jobs.close()

    app = FastAPI(title="Fretly", summary="Guitar recordings to tablature", lifespan=lifespan)

    too_large = f"Audio file exceeds the {max_upload_bytes / (1024 * 1024):g} MB limit."

    @app.middleware("http")
    async def refuse_large_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Refuse a too-large upload from its headers, before the body is read and written to disk."""
        if request.method in ("POST", "PATCH"):
            chunked = "transfer-encoding" in request.headers
            length = request.headers.get("content-length", "" if chunked else "0")  # neither: no body
            if not length.isdecimal():
                return _error(411, "length_required", "The request needs a Content-Length header.")
            if int(length) > max_upload_bytes + FORM_OVERHEAD_BYTES:
                return _error(413, "file_too_large", too_large)
        return await call_next(request)

    if cors_origins is None:
        cors_origins = [o.strip() for o in os.environ.get("FRETLY_CORS_ORIGINS", "").split(",") if o.strip()]
    # Added last, so it runs first: the size check's errors get CORS headers too, and the web app can read them.
    app.add_middleware(CORSMiddleware, allow_origins=list(cors_origins), allow_methods=["GET", "POST", "PATCH", "DELETE"])

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = ", ".join(".".join(str(p) for p in e["loc"] if p != "body") for e in exc.errors())
        return _error(422, "invalid_request", f"Missing or invalid: {fields}." if fields else "Invalid request.")

    def run_job(job: Job, audio: Path, keep: bool = True) -> None:
        job_id = job.id
        if keep:
            keep_recording(job, audio)
        outcome: dict[str, Any]
        try:
            extra = {"profile": stored_profile(job.settings.profile)} if job.settings.profile else {}
            result = tab_maker(audio, audio.parent, lambda stage: jobs.update(job_id, status=stage),
                               predict_fn=predictor(), settings=job.settings, **extra)
        except PipelineError as exc:
            outcome = {"status": JobStatus.FAILED, "error": JobError(exc.code, exc.message)}
        except Exception:  # anything unexpected: log it here, show the user only a generic message
            log.exception("job %s failed", job_id)
            outcome = {"status": JobStatus.FAILED,
                       "error": JobError("internal_error", "Something went wrong while making the tab.")}
        else:
            outcome = {"status": JobStatus.COMPLETED, "result": result}
        # Before the job counts as finished, so a finished job never has files left.
        shutil.rmtree(audio.parent, ignore_errors=True)
        jobs.update(job_id, **outcome)

    def get_job(job_id: str) -> Job:
        job = jobs.get(job_id)
        if job is None:
            raise ApiError(404, "job_not_found", "No transcription with that ID.")
        return job

    def stored_profile(profile_id: str) -> Profile:
        text = jobs.get_profile(profile_id)
        if text is None:
            raise PipelineError("profile_not_found", "That sound profile isn't stored here.")
        return Profile.from_json(text)  # checked when it was stored

    def check_settings(**chosen: Any) -> TabSettings:
        """Settings from form fields, with the same codes for every endpoint."""
        try:
            settings = TabSettings(**chosen)
        except ValueError as exc:
            raise ApiError(422, "invalid_settings", f"{str(exc).capitalize()}.") from None
        if settings.profile is not None and jobs.get_profile(settings.profile) is None:
            raise ApiError(404, "profile_not_found", "No sound profile with that ID. Upload it to /api/profiles first.")
        return settings

    def start(job: Job, audio: Path, digest: str) -> dict[str, Any]:
        """Answer a new job from an earlier result, or put it in the queue."""
        cached = jobs.find_result(digest, job.settings)
        if cached is not None:
            keep_recording(job, audio)
            shutil.rmtree(audio.parent, ignore_errors=True)
            # Fretly's tab only: one player's corrections aren't handed to another (decision 041).
            cached = {key: value for key, value in cached.items() if key != "edited"}
            return jobs.add(replace(job, status=JobStatus.COMPLETED, result=cached, cached=True), digest).to_dict()
        try:
            jobs.add(job, digest, max_unfinished=max_unfinished_jobs)
        except QueueFull:
            shutil.rmtree(audio.parent, ignore_errors=True)
            raise ApiError(503, "busy", "Too many recordings are waiting right now. Try again in a minute.") from None
        if invoke is None:
            state["executor"].submit(run_job, job, audio)
            return job.to_dict()
        # On Lambda the job runs in another invocation, which finds the recording in S3.
        try:
            recordings.save(job.recording_name, audio)
            invoke(job.id)
        except Exception:
            log.exception("job %s: not started", job.id)
            jobs.update(job.id, status=JobStatus.FAILED,
                        error=JobError("not_started", "The job couldn't be started. Please try again."))
            raise ApiError(503, "storage_unavailable", "The job couldn't be started. Try again later.") from None
        finally:
            shutil.rmtree(audio.parent, ignore_errors=True)
        return job.to_dict()

    def run_stored_job(job_id: str) -> None:
        """Run a job whose recording is in storage: on Lambda, in the invocation ``invoke`` started."""
        job = jobs.get(job_id)
        if job is None or job.status.finished:
            return  # expired, or already run (Lambda may deliver an event twice)
        folder = storage / job.id
        folder.mkdir(parents=True, exist_ok=True)
        audio = folder / f"input{Path(job.filename).suffix.lower()}"
        try:
            found = recordings.fetch(job.recording_name, audio)
        except RecordingsError:
            log.exception("job %s: recording not read", job_id)
            found = False
        if not found:
            shutil.rmtree(folder, ignore_errors=True)
            jobs.update(job_id, status=JobStatus.FAILED,
                        error=JobError("recording_gone", "The recording couldn't be read. Please upload it again."))
            return
        run_job(job, audio, keep=False)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """For the host's health checks: the server answers, and whether the model is loaded yet.

        On Lambda (``invoke`` given) each copy of the function loads the model at its
        first job, so ``model_loaded`` says little there: ``model_loads`` says which.
        """
        return {"status": "ok", "model_loaded": "predict" in model,
                "model_loads": "at_start" if invoke is None else "on_demand",
                "uploads": "form" if uploads is None else "s3"}

    def check_extension(filename: str) -> str:
        suffix = Path(filename).suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise ApiError(400, "unsupported_extension", f"Unsupported file type. Allowed: {allowed}.")
        return suffix

    @app.post("/api/uploads", status_code=201)
    def offer_upload(request: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Where to send a recording straight to S3, when the API runs on Lambda (decision 044).

        Send ``{"filename": "riff.m4a"}``; POST the file to ``url`` with ``fields``,
        then create the transcription with ``upload`` and ``filename`` in place of ``file``.
        """
        if uploads is None:
            raise ApiError(404, "uploads_not_offered", "Send the file with the transcription request instead.")
        filename = request.get("filename")
        if not isinstance(filename, str) or not filename:
            raise ApiError(422, "invalid_request", "Missing or invalid: filename.")
        try:
            offer = uploads.offer(check_extension(filename), max_upload_bytes)
        except RecordingsError:
            log.exception("upload not offered")
            raise ApiError(503, "storage_unavailable", "Uploads can't be taken right now. Try again later.") from None
        return {**offer, "max_bytes": max_upload_bytes}

    @app.post("/api/transcriptions", status_code=202)
    def create_transcription(
        file: Annotated[UploadFile | None, File()] = None,
        upload: Annotated[str | None, Form()] = None,
        filename: Annotated[str | None, Form()] = None,
        max_fret: Annotated[int, Form(ge=1, le=DEFAULT_MAX_FRET)] = DEFAULT_MAX_FRET,
        style: Annotated[Literal["balanced", "open", "lead"], Form()] = "balanced",
        chords: Annotated[bool, Form()] = False,
        profile: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        """A job from ``file``, or from ``upload`` and ``filename`` after an upload to S3 (``/api/uploads``)."""
        settings = check_settings(max_fret=max_fret, style=style, chords=chords, profile=profile or None)
        if file is not None:
            name = file.filename or ""
        elif upload is not None and uploads is not None:
            name = filename or ""
            if uploads.suffix(upload) != Path(name).suffix.lower():
                raise ApiError(400, "upload_not_found", "That upload doesn't exist. Please upload the file again.")
        else:
            raise ApiError(422, "invalid_request", "Missing or invalid: file.")
        suffix = check_extension(name)
        delete_expired()
        job_id = jobs.new_id()
        folder = storage / job_id
        folder.mkdir(parents=True)
        audio = folder / f"input{suffix}"  # the client's file name never becomes a path
        sha256 = hashlib.sha256()
        try:
            if file is not None:
                size = 0
                with audio.open("wb") as out:
                    while chunk := file.file.read(UPLOAD_CHUNK_BYTES):
                        sha256.update(chunk)
                        size += len(chunk)
                        if size > max_upload_bytes:
                            raise ApiError(413, "file_too_large", too_large)
                        out.write(chunk)
            else:
                assert uploads is not None and upload is not None
                try:
                    claimed = uploads.claim(upload, audio, max_upload_bytes)
                except RecordingsError:
                    log.exception("upload not fetched")
                    raise ApiError(503, "storage_unavailable", "The upload can't be read right now.") from None
                if claimed == "too_large":
                    raise ApiError(413, "file_too_large", too_large)
                if claimed == "missing":
                    raise ApiError(400, "upload_not_found", "That upload doesn't exist. Please upload the file again.")
                with audio.open("rb") as stored:
                    while chunk := stored.read(UPLOAD_CHUNK_BYTES):
                        sha256.update(chunk)
            info = validate_audio(audio)
        except PipelineError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(400, exc.code, exc.message) from None
        except ApiError:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        audio_info = {"duration_s": round(info.duration_s, 3), "format": info.format}
        return start(Job(job_id, Path(name).name, audio_info, settings), audio, sha256.hexdigest())

    @app.post("/api/transcriptions/{job_id}/remake", status_code=202)
    def remake_transcription(
        job_id: str,
        max_fret: Annotated[int | None, Form(ge=1, le=DEFAULT_MAX_FRET)] = None,
        style: Annotated[Literal["balanced", "open", "lead"] | None, Form()] = None,
        chords: Annotated[bool | None, Form()] = None,
        profile: Annotated[str | None, Form()] = None,
    ) -> dict[str, Any]:
        """A new job from a finished job's recording. Settings left out stay as they were;
        ``profile=none`` removes the profile (an empty field counts as left out)."""
        source = get_job(job_id)
        if not source.status.finished:
            raise ApiError(409, "not_finished", "This job is still running. Try again once it has finished.")
        chosen = {"max_fret": max_fret, "style": style, "chords": chords, "profile": profile}
        changes = {k: v for k, v in chosen.items() if v is not None}
        if changes.get("profile") == "none":
            changes["profile"] = None
        settings = check_settings(**{**source.settings.to_dict(), **changes})
        job = Job(jobs.new_id(), source.filename, source.audio, settings)
        folder = storage / job.id
        folder.mkdir(parents=True)
        audio = folder / f"input{Path(source.filename).suffix.lower()}"
        try:
            found = recordings.fetch(source.recording_name, audio)
        except RecordingsError:
            log.exception("job %s: recording not read", job_id)
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(503, "storage_unavailable", "The recording can't be read right now. Try again later.") from None
        digest = jobs.digest(job_id)
        if not found or digest is None:
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(410, "recording_gone", "The recording is no longer kept. Please upload it again.")
        return start(job, audio, digest)

    @app.post("/api/profiles", status_code=201)
    def create_profile(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        """Store a sound profile from ``calibrate.py``; its ID goes in an upload's ``profile`` field."""
        raw = file.file.read(MAX_PROFILE_BYTES + 1)
        if len(raw) > MAX_PROFILE_BYTES:
            raise ApiError(413, "file_too_large", f"A profile can be at most {MAX_PROFILE_BYTES // 1024} KB.")
        try:
            text = raw.decode("utf-8")
            loaded = Profile.from_json(text)
        except (UnicodeDecodeError, ValueError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "the profile isn't UTF-8 text"
            raise ApiError(400, "invalid_profile", f"{message[0].upper()}{message[1:]}.") from None
        if loaded.tuning != tuple(STANDARD_TUNING):
            raise ApiError(400, "invalid_profile", "Only profiles recorded in standard tuning can be used for now.")
        profile_id = hashlib.sha256(raw).hexdigest()
        jobs.add_profile(profile_id, text)
        return profile_summary(profile_id, loaded)

    @app.get("/api/profiles/{profile_id}")
    def read_profile(profile_id: str) -> dict[str, Any]:
        text = jobs.get_profile(profile_id) if PROFILE_ID.fullmatch(profile_id) else None
        if text is None:
            raise ApiError(404, "profile_not_found", "No sound profile with that ID.")
        return profile_summary(profile_id, Profile.from_json(text))

    def profile_summary(profile_id: str, profile: Profile) -> dict[str, Any]:
        return {"id": profile_id, "tuning": list(profile.tuning), "info": dict(profile.info)}

    @app.get("/api/transcriptions/{job_id}")
    def read_transcription(job_id: str) -> dict[str, Any]:
        return get_job(job_id).to_dict()

    @app.delete("/api/transcriptions/{job_id}", status_code=204)
    def delete_transcription(job_id: str) -> None:
        job = get_job(job_id)
        if not job.status.finished:
            raise ApiError(409, "not_finished", "This job is still running. Delete it once it has finished.")
        try:
            recordings.delete(job.recording_name)
        except RecordingsError:  # keep the job, so the delete can be tried again
            log.exception("job %s: recording not deleted", job_id)
            raise ApiError(503, "storage_unavailable", "The recording can't be deleted right now. Try again later.") from None
        jobs.set_corrections(job_id, job.settings, [])  # "with your corrections", as the site says
        jobs.delete(job_id)

    @app.get("/api/transcriptions/{job_id}/status")
    def read_status(job_id: str) -> dict[str, Any]:
        job = get_job(job_id)
        return {"id": job.id, "status": job.status.value, "finished": job.status.finished,
                "updated_at": job.updated_at.isoformat()}

    def finished_result(job: Job) -> dict[str, Any]:
        if job.status is JobStatus.FAILED and job.error is not None:
            raise ApiError(409, job.error.code, job.error.message)
        if job.result is None:
            raise ApiError(409, "not_ready", f"The tab isn't ready yet (status: {job.status.value}).")
        return job.result

    @app.get("/api/transcriptions/{job_id}/result")
    def read_result(job_id: str) -> dict[str, Any]:
        job = get_job(job_id)
        return {"id": job.id, **finished_result(job)}

    @app.get("/api/transcriptions/{job_id}/export")
    def export(job_id: str, format: Literal["txt", "midi"] = "txt", version: str = "fretly") -> Response:
        """Download one version of the tab (decision 042).

        ``version`` is ``fretly`` (Fretly's choice), ``edited`` (the player's corrections) or
        ``option-2``, ``option-3`` (the alternatives, numbered as the web app shows them).
        """
        job = get_job(job_id)
        result = finished_result(job)
        if version == "fretly":
            chosen = result
        elif version == "edited":
            chosen = result.get("edited")
        elif match := re.fullmatch(r"option-(\d+)", version):
            alternatives = result.get("alternatives", [])
            index = int(match[1]) - 2
            chosen = alternatives[index] if 0 <= index < len(alternatives) else None
        else:
            chosen = None
        if chosen is None:
            raise ApiError(404, "version_not_found", f"This tab has no version called {version!r}.")

        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(job.filename).stem).strip("._") or "fretly"
        name = f"{stem}-tab" + ("" if version == "fretly" else f"-{version}")
        if format == "txt":
            body, media_type, name = chosen["tab"].encode(), "text/plain; charset=utf-8", f"{name}.txt"
        else:
            notes = [TabNote(note_from_dict(n), Position(n["string"], n["fret"])) for n in chosen["notes"]]
            body = tab_midi(Assignment(notes, []), Fretboard(max_fret=job.settings.max_fret))
            media_type, name = "audio/midi", f"{name}.mid"
        return Response(body, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/transcriptions/{job_id}/recording")
    def read_recording(job_id: str) -> Response:
        """The recording as it was uploaded, to hear a note in the browser (decision 043)."""
        job = get_job(job_id)
        suffix = Path(job.filename).suffix.lower()
        try:
            link = recordings.link(job.recording_name, AUDIO_TYPES.get(suffix, "application/octet-stream"))
        except RecordingsError:
            log.exception("job %s: recording not linked", job_id)
            raise ApiError(503, "storage_unavailable", "The recording can't be read right now. Try again later.") from None
        if link is not None:  # on Lambda: from S3 itself (decision 044)
            return RedirectResponse(link, status_code=307, headers={"Cache-Control": "no-store"})
        folder = Path(tempfile.mkdtemp(prefix=PLAYBACK_PREFIX, dir=storage))
        audio = folder / f"recording{suffix}"
        try:
            found = recordings.fetch(job.recording_name, audio)
        except RecordingsError:
            log.exception("job %s: recording not read", job_id)
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(503, "storage_unavailable", "The recording can't be read right now. Try again later.") from None
        if not found:
            shutil.rmtree(folder, ignore_errors=True)
            raise ApiError(410, "recording_gone", "The recording is no longer kept.")
        return FileResponse(
            audio,
            media_type=AUDIO_TYPES.get(suffix, "application/octet-stream"),
            headers={"Cache-Control": "no-store"},  # it's someone's recording, and it's deleted after a week
            background=BackgroundTask(shutil.rmtree, folder, ignore_errors=True),
        )

    @app.patch("/api/transcriptions/{job_id}/notes")
    def edit_notes(job_id: str, edit: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Save corrections: one position per note, or ``{"positions": null}`` to go back to Fretly's tab."""
        job = get_job(job_id)
        result = dict(finished_result(job))
        if "positions" not in edit:
            raise ApiError(422, "invalid_edit", 'Send {"positions": [...]}, or {"positions": null} to undo the edits.')
        if edit["positions"] is None:
            result.pop("edited", None)
            changed = []
        else:
            try:
                result["edited"] = edited_version(result, edit["positions"], job.settings)
            except EditError as exc:
                raise ApiError(422, "invalid_edit", str(exc)) from None
            changed = corrections(result, edit["positions"])
        jobs.set_result(job.id, result)
        jobs.set_corrections(job.id, job.settings, changed)  # kept past the job's week (decision 045)
        return {"id": job.id, **result}

    app.state.recover = recover
    app.state.run_stored_job = run_stored_job
    return app


app = create_app()
