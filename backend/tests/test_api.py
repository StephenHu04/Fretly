from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.jobs import JobStatus
from app.main import create_app
from pipeline import transcribe as transcribe_module
from pipeline.errors import PipelineError
from tests.conftest import WriteTone
from tests.test_transcribe import FakePredict


class RunNow(Executor):
    """Runs each job inside ``submit``, so a job has finished when the upload returns."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        future.set_result(fn(*args, **kwargs))
        return future


def fake_tab(stages: list[JobStatus] | None = None, error: Exception | None = None) -> Callable[..., dict[str, Any]]:
    def make(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None]) -> dict[str, Any]:
        for stage in (JobStatus.PREPROCESSING, JobStatus.TRANSCRIBING):
            on_stage(stage)
            if stages is not None:
                stages.append(stage)
        if error:
            raise error
        return {"tab": "e|-0-|", "notes": []}
    return make


@pytest.fixture
def client_for(tmp_path: Path) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def make(**kwargs: Any) -> TestClient:
        kwargs.setdefault("executor", RunNow())
        client = TestClient(create_app(storage_dir=tmp_path / "jobs", **kwargs))
        clients.append(client.__enter__())
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def upload(client: TestClient, path: Path, name: str | None = None) -> Any:
    with path.open("rb") as f:
        return client.post("/api/transcriptions", files={"file": (name or path.name, f, "application/octet-stream")})


def test_upload_creates_a_job_and_the_result_can_be_fetched(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    stages: list[JobStatus] = []
    client = client_for(tab_maker=fake_tab(stages))
    response = upload(client, write_tone(name="clip.wav"))
    assert response.status_code == 202
    job = response.json()
    assert job["filename"] == "clip.wav" and job["audio"]["duration_s"] == pytest.approx(1.0, abs=0.01)
    assert stages == [JobStatus.PREPROCESSING, JobStatus.TRANSCRIBING]

    status = client.get(f"/api/transcriptions/{job['id']}/status").json()
    assert status["status"] == "completed" and status["finished"]
    assert client.get(f"/api/transcriptions/{job['id']}").json()["error"] is None
    result = client.get(f"/api/transcriptions/{job['id']}/result").json()
    assert result == {"id": job["id"], "tab": "e|-0-|", "notes": []}


def test_the_upload_returns_before_the_job_finishes(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    release = __import__("threading").Event()

    def slow(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None]) -> dict[str, Any]:
        on_stage(JobStatus.TRANSCRIBING)
        release.wait(5)
        return {"tab": ""}

    client = client_for(tab_maker=slow, executor=None)  # the real background thread
    job = upload(client, write_tone()).json()
    assert job["status"] == "pending"
    deadline = time.monotonic() + 5
    while client.get(f"/api/transcriptions/{job['id']}/status").json()["status"] != "transcribing":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    not_ready = client.get(f"/api/transcriptions/{job['id']}/result")
    assert not_ready.status_code == 409 and not_ready.json()["error"]["code"] == "not_ready"
    release.set()
    while not client.get(f"/api/transcriptions/{job['id']}/status").json()["finished"]:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert client.get(f"/api/transcriptions/{job['id']}/result").status_code == 200


def test_pipeline_errors_fail_the_job_with_their_safe_message(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=fake_tab(error=PipelineError("model_unavailable", "Basic Pitch is not installed.")))
    job_id = upload(client, write_tone()).json()["id"]
    job = client.get(f"/api/transcriptions/{job_id}").json()
    assert job["status"] == "failed"
    assert job["error"] == {"code": "model_unavailable", "message": "Basic Pitch is not installed."}
    result = client.get(f"/api/transcriptions/{job_id}/result")
    assert result.status_code == 409 and result.json()["error"]["code"] == "model_unavailable"


def test_unexpected_errors_show_only_a_generic_message(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=fake_tab(error=RuntimeError("C:\\secret\\path exploded")))
    job_id = upload(client, write_tone()).json()["id"]
    error = client.get(f"/api/transcriptions/{job_id}").json()["error"]
    assert error["code"] == "internal_error" and "secret" not in error["message"]


@pytest.mark.parametrize(
    ("name", "content", "status", "code"),
    [
        ("notes.txt", b"hello", 400, "unsupported_extension"),
        ("clip.wav", b"", 400, "empty_file"),
        ("clip.wav", b"not really audio" * 10, 400, "unreadable_audio"),
    ],
)
def test_bad_uploads_are_refused_without_a_job(
    client_for: Callable[..., TestClient], tmp_path: Path, name: str, content: bytes, status: int, code: str
) -> None:
    client = client_for(tab_maker=fake_tab())
    path = tmp_path / "upload.bin"
    path.write_bytes(content)
    response = upload(client, path, name)
    assert response.status_code == status and response.json()["error"]["code"] == code
    assert not any((tmp_path / "jobs").iterdir())  # nothing left behind


def test_uploads_over_the_size_limit_are_refused(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=fake_tab(), max_upload_bytes=1000)
    response = upload(client, write_tone())
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"


def test_missing_file_and_unknown_jobs(client_for: Callable[..., TestClient]) -> None:
    client = client_for(tab_maker=fake_tab())
    missing = client.post("/api/transcriptions")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "invalid_request"
    for path in ("", "/status", "/result"):
        response = client.get(f"/api/transcriptions/nope{path}")
        assert response.status_code == 404 and response.json()["error"]["code"] == "job_not_found"


@pytest.mark.ffmpeg
def test_end_to_end_with_the_fake_model(
    client_for: Callable[..., TestClient], write_tone: WriteTone, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pipeline.audio_validation import ffprobe_available

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    monkeypatch.setattr(transcribe_module, "_load_predict", lambda: FakePredict())
    client = client_for()  # the real tab maker
    job_id = upload(client, write_tone(name="clip.wav")).json()["id"]
    result = client.get(f"/api/transcriptions/{job_id}/result").json()
    assert [(n["pitch"], n["string"], n["fret"]) for n in result["notes"]] == [(64, 1, 0), (67, 1, 3)]
    assert result["tab"].splitlines()[0].startswith("e|") and result["detected"] == 2
