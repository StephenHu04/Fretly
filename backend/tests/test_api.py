from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.jobs import JobStatus, JobStore
from app.main import create_app
from app.recordings import LocalRecordings, RecordingsError
from app.settings import TabSettings
from pipeline.errors import PipelineError
from tab.optimizer import STYLES
from tests.conftest import WriteTone
from tests.test_transcribe import FakePredict


class RunNow(Executor):
    """Runs each job inside ``submit``, so a job has finished when the upload returns."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        future.set_result(fn(*args, **kwargs))
        return future


def fake_tab(stages: list[JobStatus] | None = None, error: Exception | None = None) -> Callable[..., dict[str, Any]]:
    def make(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None], predict_fn: Any, **_: Any) -> dict[str, Any]:
        assert isinstance(predict_fn, FakePredict)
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
        kwargs.setdefault("load_predict", FakePredict)
        client = TestClient(create_app(storage_dir=tmp_path / "jobs", **kwargs))
        clients.append(client.__enter__())
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def job_folders(tmp_path: Path) -> list[Path]:
    """Upload folders in the storage folder (the job database and the kept recordings sit beside them)."""
    return [p for p in (tmp_path / "jobs").iterdir() if p.is_dir() and p.name != "recordings"]


def kept(tmp_path: Path) -> list[str]:
    """Names of the recordings kept."""
    return sorted(p.name for p in (tmp_path / "jobs").glob("recordings/*"))


def upload(client: TestClient, path: Path, name: str | None = None, **settings: Any) -> Any:
    with path.open("rb") as f:
        return client.post("/api/transcriptions", data=settings,
                           files={"file": (name or path.name, f, "application/octet-stream")})


def test_health_says_when_the_model_is_loaded(client_for: Callable[..., TestClient]) -> None:
    class Later(Executor):  # holds the start-up model load until asked
        def __init__(self) -> None:
            self.waiting: list[Callable[[], Any]] = []

        def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
            self.waiting.append(lambda: fn(*args, **kwargs))
            return Future()

    later = Later()
    client = client_for(executor=later)
    assert client.get("/api/health").json() == {"status": "ok", "model_loaded": False, "model_loads": "at_start", "uploads": "form"}
    for run in later.waiting:
        run()
    assert client.get("/api/health").json() == {"status": "ok", "model_loaded": True, "model_loads": "at_start", "uploads": "form"}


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
    release = threading.Event()

    def slow(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None], predict_fn: Any, **_: Any) -> dict[str, Any]:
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
    assert not job_folders(tmp_path)  # nothing left behind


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
def test_end_to_end_with_the_fake_model(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    from pipeline.audio_validation import ffprobe_available

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    client = client_for()  # the real tab maker, with the fake model
    job_id = upload(client, write_tone(name="clip.wav")).json()["id"]
    result = client.get(f"/api/transcriptions/{job_id}/result").json()
    assert [(n["pitch"], n["string"], n["fret"]) for n in result["notes"]] == [(64, 1, 0), (67, 1, 3)]
    assert result["tab"].splitlines()[0].startswith("e|") and result["detected"] == 2


def test_the_model_is_loaded_once_at_start_up_and_reused(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    loads: list[FakePredict] = []

    def load() -> FakePredict:
        loads.append(FakePredict())
        return loads[-1]

    seen: list[Any] = []

    def make(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None], predict_fn: Any, **_: Any) -> dict[str, Any]:
        seen.append(predict_fn)
        return {"tab": ""}

    client = client_for(tab_maker=make, load_predict=load)
    assert len(loads) == 1  # loaded when the server started, before any upload
    upload(client, write_tone(name="a.wav"))
    upload(client, write_tone(name="b.wav", duration_s=1.5))
    assert len(loads) == 1 and seen == [loads[0], loads[0]]


def test_a_model_that_fails_to_load_fails_the_jobs_and_is_tried_again(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    attempts: list[int] = []

    def broken() -> FakePredict:
        attempts.append(1)
        raise PipelineError("model_unavailable", "The transcription model could not be loaded.")

    client = client_for(tab_maker=fake_tab(), load_predict=broken)
    job = client.get(f"/api/transcriptions/{upload(client, write_tone()).json()['id']}").json()
    assert job["status"] == "failed" and job["error"]["code"] == "model_unavailable"
    assert len(attempts) == 2  # once at start-up, once for the job


def test_an_identical_upload_reuses_the_finished_result(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    calls: list[Path] = []

    def make(audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None], predict_fn: Any, **_: Any) -> dict[str, Any]:
        calls.append(audio)
        return {"tab": f"tab {len(calls)}"}

    client = client_for(tab_maker=make)
    clip = write_tone(name="clip.wav")
    first = upload(client, clip).json()
    again = upload(client, clip, "renamed.wav").json()
    assert len(calls) == 1 and not first["cached"]
    assert again["status"] == "completed" and again["cached"] and again["id"] != first["id"]
    assert again["filename"] == "renamed.wav"
    assert client.get(f"/api/transcriptions/{again['id']}/result").json()["tab"] == "tab 1"
    assert not (tmp_path / "jobs" / again["id"]).exists()

    upload(client, write_tone(name="other.wav", duration_s=1.5))  # different audio runs again
    assert len(calls) == 2


def test_failed_jobs_are_not_reused(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(tab_maker=fake_tab(error=PipelineError("inference_failed", "Transcription failed.")))
    clip = write_tone()
    upload(client, clip)
    second = client.get(f"/api/transcriptions/{upload(client, clip).json()['id']}").json()
    assert second["status"] == "failed" and not second["cached"]  # ran again, and failed again


def test_settings_reach_the_tab_maker_and_show_on_the_job(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    seen: list[TabSettings] = []

    def make(*_: Any, settings: TabSettings, **__: Any) -> dict[str, Any]:
        seen.append(settings)
        return {"tab": ""}

    client = client_for(tab_maker=make)
    plain = upload(client, write_tone()).json()
    assert plain["settings"] == {"max_fret": 24, "style": "balanced", "chords": False, "profile": None}
    chosen = upload(client, write_tone(), max_fret=19, style="lead", chords="true").json()
    assert chosen["settings"] == {"max_fret": 19, "style": "lead", "chords": True, "profile": None}
    assert seen == [TabSettings(), TabSettings(19, "lead", True)]


@pytest.mark.parametrize("bad", [{"max_fret": 0}, {"max_fret": 25}, {"max_fret": "x"}, {"style": "jazz"}, {"chords": "maybe"}])
def test_bad_settings_are_refused_by_name(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path, bad: dict[str, Any]
) -> None:
    response = upload(client_for(tab_maker=fake_tab()), write_tone(), **bad)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_request"
    assert next(iter(bad)) in response.json()["error"]["message"]
    assert not job_folders(tmp_path)


def test_every_optimizer_style_is_accepted(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(tab_maker=fake_tab())
    assert [upload(client, write_tone(), style=s).status_code for s in STYLES] == [202] * len(STYLES)


def test_the_same_file_with_other_settings_runs_again(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=fake_tab())
    clip = write_tone()
    cached = [upload(client, clip, **s).json()["cached"] for s in ({}, {"max_fret": 19}, {"max_fret": 19}, {})]
    assert cached == [False, False, True, True]


@pytest.mark.parametrize("kwargs", [{"max_fret": 0}, {"max_fret": 25}, {"style": "jazz"}])
def test_invalid_tab_settings_are_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        TabSettings(**kwargs)


@pytest.mark.ffmpeg
def test_settings_change_the_tab(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    from pipeline.audio_validation import ffprobe_available

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    # E4 and G4 together, and a D#6 (high e string, fret 23).
    events = [(0.0, 0.4, 64, 0.8, None), (0.0, 0.4, 67, 0.5, None), (0.5, 0.9, 87, 0.8, None)]
    client = client_for(load_predict=lambda: FakePredict(events))
    clip = write_tone()

    def result(**settings: Any) -> dict[str, Any]:
        job_id = upload(client, clip, **settings).json()["id"]
        return client.get(f"/api/transcriptions/{job_id}/result").json()

    assert [n["pitch"] for n in result()["notes"]] == [64, 87]  # the quieter note together with E4 is filtered
    chords = result(chords="true")
    assert [n["pitch"] for n in chords["notes"]] == [64, 67, 87]
    assert chords["metrics"]["string_changes"] == 1  # the E4+G4 pair is one event
    short = result(max_fret=19)
    assert [n["pitch"] for n in short["notes"]] == [64] and [n["pitch"] for n in short["unplayable"]] == [87]


@pytest.mark.ffmpeg
def test_the_smoke_test_upload_is_one_the_api_accepts(client_for: Callable[..., TestClient]) -> None:
    """scripts/smoke_test_api.py builds its upload by hand; it must stay one the API reads."""
    from pipeline.audio_validation import ffprobe_available
    from scripts.smoke_test_api import TONE_PITCH, multipart, tone_wav

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    client = client_for(load_predict=lambda: FakePredict([(0.0, 1.0, TONE_PITCH, 0.8, None)]))
    body, content_type = multipart({"max_fret": "19"}, "file", "tone.wav", tone_wav())
    response = client.post("/api/transcriptions", content=body, headers={"Content-Type": content_type})
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["settings"]["max_fret"] == 19
    assert job["audio"]["duration_s"] == pytest.approx(1.5, abs=0.01)
    result = client.get(f"/api/transcriptions/{job['id']}/result").json()
    assert [n["pitch"] for n in result["notes"]] == [TONE_PITCH]



def smoke_test_against(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Any:
    """scripts/smoke_test_api.py with its HTTP calls sent to ``client`` instead of the network."""
    from urllib.parse import urlsplit

    from scripts import smoke_test_api

    def request(url: str, data: bytes | None = None, content_type: str | None = None) -> Any:
        path = urlsplit(url).path
        if data is None:
            return client.get(path).json()
        return client.post(path, content=data, headers={"Content-Type": content_type or ""}).json()

    monkeypatch.setattr(smoke_test_api, "request", request)
    return smoke_test_api


@pytest.mark.ffmpeg
@pytest.mark.parametrize(("pitch", "code", "says"), [(57, 0, "OK: found pitch 57"), (60, 1, "FAIL: expected pitch 57")])
def test_the_smoke_test_passes_only_when_it_hears_its_tone(
    client_for: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    pitch: int, code: int, says: str,
) -> None:
    from pipeline.audio_validation import ffprobe_available

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    client = client_for(load_predict=lambda: FakePredict([(0.0, 1.0, pitch, 0.8, None)]))
    smoke = smoke_test_against(client, monkeypatch)
    assert smoke.main(["http://api.test", "--timeout", "5"]) == code
    assert says in capsys.readouterr().out


@pytest.mark.ffmpeg
def test_the_smoke_test_fails_when_the_job_fails(
    client_for: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline.audio_validation import ffprobe_available

    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")
    client = client_for(tab_maker=fake_tab(error=PipelineError("no_notes", "No notes.")))
    smoke = smoke_test_against(client, monkeypatch)
    assert smoke.main(["http://api.test", "--timeout", "5"]) == 1
    assert "FAIL: job failed" in capsys.readouterr().out


def test_the_smoke_test_waits_for_the_server_then_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error

    from scripts import smoke_test_api

    clock = iter(range(0, 100, 10))  # each look at the clock is 10 s later
    monkeypatch.setattr(smoke_test_api.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(smoke_test_api.time, "sleep", lambda _: None)
    answers: list[Any] = [urllib.error.URLError("refused"), None, "up"]

    def check() -> Any:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert smoke_test_api.wait_for(check, 100, "the server") == "up"  # an error and a "no" are both retried
    with pytest.raises(SystemExit, match="timed out after 15 s waiting for the server"):
        smoke_test_api.wait_for(lambda: None, 15, "the server")


class Never(Executor):
    """Accepts jobs and never runs them, like a server stopped mid-job."""

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        return Future()


def test_jobs_survive_a_restart(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    clip = write_tone(name="clip.wav")
    before = client_for(tab_maker=fake_tab())
    done = upload(before, clip).json()
    stopped = client_for(executor=Never(), tab_maker=fake_tab())
    cut_off = upload(stopped, write_tone(name="other.wav", duration_s=2.0)).json()
    assert stopped.get(f"/api/transcriptions/{cut_off['id']}/status").json()["status"] == "pending"

    after = client_for(tab_maker=fake_tab(error=AssertionError("the model must not run again")))
    assert after.get(f"/api/transcriptions/{done['id']}/result").json()["tab"] == "e|-0-|"
    again = upload(after, clip).json()  # same file and settings: answered from the stored result
    assert again["status"] == "completed" and again["cached"]
    failed = after.get(f"/api/transcriptions/{cut_off['id']}").json()
    assert failed["status"] == "failed" and failed["error"]["code"] == "interrupted"


def test_the_storage_folder_can_be_set_by_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRETLY_STORAGE_DIR", str(tmp_path / "data"))
    create_app(executor=RunNow(), load_predict=FakePredict)
    assert (tmp_path / "data" / "jobs.sqlite3").is_file()


@pytest.mark.parametrize("error", [None, PipelineError("bad", "Bad."), RuntimeError("boom")])
def test_a_finished_job_leaves_no_files(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path, error: Exception | None
) -> None:
    client = client_for(tab_maker=fake_tab(error=error))
    job_id = upload(client, write_tone()).json()["id"]
    assert client.get(f"/api/transcriptions/{job_id}/status").json()["finished"]
    assert not job_folders(tmp_path)


def test_a_restart_removes_the_files_of_unfinished_jobs(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    upload(client_for(executor=Never(), tab_maker=fake_tab()), write_tone())
    assert len(job_folders(tmp_path)) == 1
    other = tmp_path / "jobs" / "not-a-job"
    other.mkdir()
    create_app(storage_dir=tmp_path / "jobs")  # only starting the server tidies up
    assert len(job_folders(tmp_path)) == 2
    client_for()
    assert job_folders(tmp_path) == [other]


def test_delete(client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path) -> None:
    client = client_for(tab_maker=fake_tab())
    job_id = upload(client, write_tone()).json()["id"]
    url = f"/api/transcriptions/{job_id}"
    assert kept(tmp_path) == [f"{job_id}.wav"]
    response = client.delete(url)
    assert response.status_code == 204 and response.content == b""
    assert kept(tmp_path) == []
    for gone in (client.get(url), client.get(f"{url}/result"), client.delete(url)):
        assert gone.status_code == 404 and gone.json()["error"]["code"] == "job_not_found"


def test_an_unfinished_job_cannot_be_deleted(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(executor=Never(), tab_maker=fake_tab())
    url = f"/api/transcriptions/{upload(client, write_tone()).json()['id']}"
    response = client.delete(url)
    assert response.status_code == 409 and response.json()["error"]["code"] == "not_finished"
    assert client.get(url).status_code == 200


def test_old_jobs_are_deleted_by_the_next_upload(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    client = client_for(tab_maker=fake_tab(), keep_jobs_for=timedelta(seconds=-1))  # expired at once
    clip = write_tone()
    old = upload(client, clip).json()["id"]
    new = upload(client, clip).json()
    assert not new["cached"]
    assert client.get(f"/api/transcriptions/{old}").status_code == 404
    assert kept(tmp_path) == [f"{new['id']}.wav"]



def test_an_expired_job_stays_if_its_recording_cannot_be_deleted(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    class Stuck(LocalRecordings):
        def delete(self, name: str) -> None:
            raise RecordingsError(f"can't delete {name}")

    client = client_for(tab_maker=fake_tab(), keep_jobs_for=timedelta(seconds=-1),
                        recordings=Stuck(tmp_path / "jobs" / "recordings"))
    old = upload(client, write_tone()).json()["id"]
    upload(client, write_tone(duration_s=2.0))  # the next upload tries to delete the expired one
    assert client.get(f"/api/transcriptions/{old}").status_code == 200  # kept, to be tried again


def test_a_file_over_the_limit_is_refused_while_it_streams(
    client_for: Callable[..., TestClient], tmp_path: Path
) -> None:
    """Small enough for the header check (the form's allowance), too big once counted."""
    client = client_for(tab_maker=fake_tab(), max_upload_bytes=1000)
    response = client.post("/api/transcriptions", files={"file": ("big.wav", b"x" * 5000, "audio/wav")})
    assert response.status_code == 413 and response.json()["error"]["code"] == "file_too_large"
    assert job_folders(tmp_path) == []  # the partial upload was removed

def test_a_full_queue_refuses_uploads(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    client = client_for(executor=Never(), tab_maker=fake_tab(), max_unfinished_jobs=1)
    assert upload(client, write_tone()).status_code == 202
    response = upload(client, write_tone())
    assert response.status_code == 503 and response.json()["error"]["code"] == "busy"
    assert len(job_folders(tmp_path)) == 1  # only the first job's


def test_large_requests_are_refused_from_their_headers(client_for: Callable[..., TestClient]) -> None:
    client = client_for(max_upload_bytes=1000)

    def unread() -> Iterator[bytes]:
        yield b"x"

    url = "/api/transcriptions"
    large = client.post(url, content=b"", headers={"Content-Length": "10000000"})
    assert large.status_code == 413 and large.json()["error"]["code"] == "file_too_large"
    unknown = client.post(url, content=unread())  # chunked: no length given
    assert unknown.status_code == 411 and unknown.json()["error"]["code"] == "length_required"


def test_remake_uses_the_kept_recording(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    clip = write_tone()
    heard: list[bytes] = []

    def tab(audio: Path, work_dir: Path, on_stage: Any, predict_fn: Any, settings: TabSettings, **_: Any) -> dict[str, Any]:
        heard.append(audio.read_bytes())
        return {"tab": settings.style, "notes": []}

    client = client_for(tab_maker=tab)
    first = upload(client, clip, max_fret=19).json()
    url = f"/api/transcriptions/{first['id']}/remake"
    response = client.post(url, data={"style": "lead"})
    assert response.status_code == 202, response.text
    second = response.json()
    assert second["id"] != first["id"] and second["filename"] == first["filename"]
    assert second["settings"] == {"max_fret": 19, "style": "lead", "chords": False, "profile": None}  # max_fret as before
    assert client.get(f"/api/transcriptions/{second['id']}/result").json()["tab"] == "lead"
    assert heard == [clip.read_bytes()] * 2
    assert client.post(url).json()["cached"]  # nothing changed: the first result again

    # Each job has its own copy, so deleting the first leaves the second usable.
    client.delete(f"/api/transcriptions/{first['id']}")
    again = client.post(f"/api/transcriptions/{second['id']}/remake", data={"chords": "true"})
    assert again.status_code == 202 and len(heard) == 3
    assert not job_folders(tmp_path)


def test_remake_problems(client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path) -> None:
    client = client_for(tab_maker=fake_tab())
    assert client.post("/api/transcriptions/nope/remake").status_code == 404
    job_id = upload(client, write_tone()).json()["id"]
    assert client.post(f"/api/transcriptions/{job_id}/remake", data={"max_fret": 99}).status_code == 422
    (tmp_path / "jobs" / "recordings" / f"{job_id}.wav").unlink()
    gone = client.post(f"/api/transcriptions/{job_id}/remake", data={"style": "lead"})
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "recording_gone"
    waiting = client_for(executor=Never(), tab_maker=fake_tab())
    running = upload(waiting, write_tone(name="b.wav", duration_s=2.0)).json()["id"]
    assert waiting.post(f"/api/transcriptions/{running}/remake").json()["error"]["code"] == "not_finished"


def test_broken_storage_costs_the_recording_not_the_tab(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    class Broken:
        def save(self, *_: Any) -> None:
            raise RecordingsError("down")

        fetch = delete = save

    client = client_for(tab_maker=fake_tab(), recordings=Broken())
    url = f"/api/transcriptions/{upload(client, write_tone()).json()['id']}"
    assert client.get(f"{url}/result").json()["tab"] == "e|-0-|"
    for response in (client.post(f"{url}/remake"), client.delete(url)):
        assert response.status_code == 503 and response.json()["error"]["code"] == "storage_unavailable"
    assert client.get(url).status_code == 200  # not half deleted
    assert not job_folders(tmp_path)


PROFILE = Path(__file__).parents[2] / "samples" / "calibration" / "profile.json"


def add_profile(client: TestClient, content: bytes | None = None) -> Any:
    body = PROFILE.read_bytes() if content is None else content
    return client.post("/api/profiles", files={"file": ("profile.json", body, "application/json")})


def test_a_profile_is_stored_once_and_reaches_the_tab_maker(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    seen: list[Any] = []

    def make(*_: Any, settings: TabSettings, **extra: Any) -> dict[str, Any]:
        seen.append((settings.profile, extra.get("profile")))
        return {"tab": "", "notes": []}

    client = client_for(tab_maker=make)
    stored = add_profile(client)
    assert stored.status_code == 201, stored.text
    profile_id = stored.json()["id"]
    assert stored.json()["info"]["notes"] == 78 and stored.json()["tuning"] == [64, 59, 55, 50, 45, 40]
    assert add_profile(client).json()["id"] == profile_id  # the same file: the same ID
    assert client.get(f"/api/profiles/{profile_id}").json() == stored.json()

    clip = write_tone()
    job = upload(client, clip, profile=profile_id).json()
    assert job["settings"]["profile"] == profile_id
    (used_id, used), = seen
    assert used_id == profile_id and used.info["notes"] == 78
    plain = upload(client, clip).json()  # without the profile: a different result, not the cached one
    assert not plain["cached"] and seen[-1] == (None, None)

    # A remake keeps the profile; "none" removes it.
    url = f"/api/transcriptions/{job['id']}/remake"
    assert client.post(url, data={"style": "lead"}).json()["settings"]["profile"] == profile_id
    assert client.post(url, data={"profile": "none"}).json()["settings"]["profile"] is None


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda p: "not json", "isn't JSON"),
        (lambda p: {**p, "version": 2}, "version 1"),
        (lambda p: {**p, "tuning": [64, 59, 55, 50, 45, 38]}, "standard tuning"),
        (lambda p: {**p, "tuning": "EADGBE"}, "tuning"),
        (lambda p: {**p, "model": {**p["model"], "inv_cov": p["model"]["inv_cov"][:3]}}, "list of 21"),
        (lambda p: {**p, "model": {**p["model"], "temperature": -1}}, "positive"),
        (lambda p: {**p, "model": {**p["model"], "coef": [[[True] * 21] * 2] * 6}}, "finite numbers"),
        (lambda p: {**p, "model": {**p["model"], "coef": [[[1e999] * 21] * 2] * 6}}, "finite numbers"),
    ],
)
def test_bad_profiles_are_refused(
    client_for: Callable[..., TestClient], change: Callable[[dict[str, Any]], Any], expected: str
) -> None:
    import json

    changed = change(json.loads(PROFILE.read_text(encoding="utf-8")))
    body = changed.encode() if isinstance(changed, str) else json.dumps(changed).encode()
    response = add_profile(client_for(), body)
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_profile"
    assert expected in response.json()["error"]["message"]


def test_profile_problems_on_upload(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(tab_maker=fake_tab())
    assert add_profile(client, b"x" * (300 * 1024)).json()["error"]["code"] == "file_too_large"
    unknown = upload(client, write_tone(), profile="0" * 64)
    assert unknown.status_code == 404 and unknown.json()["error"]["code"] == "profile_not_found"
    bad_id = upload(client, write_tone(), profile="nope")
    assert bad_id.status_code == 422 and bad_id.json()["error"]["code"] == "invalid_settings"
    profile_id = add_profile(client).json()["id"]
    both = upload(client, write_tone(), profile=profile_id, chords="true")
    assert both.status_code == 422 and "chords" in both.json()["error"]["message"]
    assert client.get("/api/profiles/nope").status_code == 404


WEB_APP = "http://localhost:3000"


def test_cors_allows_only_the_listed_origins(client_for: Callable[..., TestClient]) -> None:
    client = client_for(cors_origins=[WEB_APP])
    allowed = client.get("/api/health", headers={"Origin": WEB_APP})
    assert allowed.headers["access-control-allow-origin"] == WEB_APP
    other = client.get("/api/health", headers={"Origin": "https://elsewhere.example"})
    assert "access-control-allow-origin" not in other.headers
    preflight = client.options("/api/transcriptions/abc", headers={
        "Origin": WEB_APP, "Access-Control-Request-Method": "DELETE"})
    assert preflight.status_code == 200 and "DELETE" in preflight.headers["access-control-allow-methods"]


def test_cors_headers_reach_errors_from_the_size_check(client_for: Callable[..., TestClient]) -> None:
    client = client_for(cors_origins=[WEB_APP], max_upload_bytes=10)
    response = client.post("/api/transcriptions", content=b"x" * 100_000,
                           headers={"Origin": WEB_APP, "Content-Type": "application/octet-stream"})
    assert response.status_code == 413 and response.headers["access-control-allow-origin"] == WEB_APP


def test_cors_origins_come_from_the_environment(
    client_for: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FRETLY_CORS_ORIGINS", f" {WEB_APP} , https://fretly.example ")
    client = client_for()
    for origin in (WEB_APP, "https://fretly.example"):
        assert client.get("/api/health", headers={"Origin": origin}).headers["access-control-allow-origin"] == origin
    monkeypatch.delenv("FRETLY_CORS_ORIGINS")
    assert "access-control-allow-origin" not in client_for().get("/api/health", headers={"Origin": WEB_APP}).headers


E4_NOTE = {"start_s": 0.0, "end_s": 0.5, "pitch": 64, "velocity": 80, "name": "E4", "string": 1, "fret": 0}
G4_NOTE = {"start_s": 0.5, "end_s": 1.0, "pitch": 67, "velocity": 80, "name": "G4", "string": 1, "fret": 3}


def two_note_tab(*_: Any, **__: Any) -> dict[str, Any]:
    return {"tab": "e|-0-3-|", "notes": [E4_NOTE, G4_NOTE], "beats": [[0], [1]], "alternatives": [],
            "unplayable": [], "removed": {}, "detected": 2, "metrics": {}}


def finished_job(client: TestClient, write_tone: WriteTone, **kwargs: Any) -> str:
    return f"/api/transcriptions/{upload(client, write_tone(**kwargs)).json()['id']}"


def test_corrections_are_saved_and_kept_beside_fretly_s_tab(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=two_note_tab)
    url = finished_job(client, write_tone)
    response = client.patch(f"{url}/notes", json={"positions": [{"string": 2, "fret": 5}, None]})
    assert response.status_code == 200, response.text
    edited = response.json()["edited"]
    assert [(n["string"], n["fret"]) for n in edited["notes"]] == [(2, 5)]
    saved = client.get(f"{url}/result").json()
    assert saved["edited"] == edited
    assert saved["tab"] == "e|-0-3-|"  # Fretly's own tab is still there

    undone = client.patch(f"{url}/notes", json={"positions": None})
    assert undone.status_code == 200 and "edited" not in undone.json()
    assert "edited" not in client.get(f"{url}/result").json()


def test_bad_corrections_are_refused_and_change_nothing(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=two_note_tab)
    url = finished_job(client, write_tone)
    wrong = client.patch(f"{url}/notes", json={"positions": [{"string": 1, "fret": 5}, None]})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "invalid_edit"
    assert "can't be played on string 1, fret 5" in wrong.json()["error"]["message"]
    missing = client.patch(f"{url}/notes", json={"notes": []})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "invalid_edit"
    not_json = client.patch(f"{url}/notes", content=b"positions", headers={"Content-Type": "application/json"})
    assert not_json.status_code == 422
    assert "edited" not in client.get(f"{url}/result").json()
    assert client.patch("/api/transcriptions/nope/notes", json={"positions": None}).status_code == 404


def test_a_running_job_cannot_be_corrected(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(executor=Never(), tab_maker=two_note_tab)
    url = finished_job(client, write_tone)
    response = client.patch(f"{url}/notes", json={"positions": None})
    assert response.status_code == 409 and response.json()["error"]["code"] == "not_ready"


def test_corrections_are_not_handed_to_the_next_upload_of_the_same_file(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=two_note_tab)
    clip = write_tone()
    first = upload(client, clip).json()["id"]
    client.patch(f"/api/transcriptions/{first}/notes", json={"positions": [None, None]})
    again = upload(client, clip).json()
    assert again["cached"]
    result = client.get(f"/api/transcriptions/{again['id']}/result").json()
    assert "edited" not in result and len(result["notes"]) == 2
    assert "edited" in client.get(f"/api/transcriptions/{first}/result").json()  # still the first player's


def test_correcting_a_job_does_not_extend_how_long_it_is_kept(
    client_for: Callable[..., TestClient], write_tone: WriteTone
) -> None:
    client = client_for(tab_maker=two_note_tab)
    url = finished_job(client, write_tone)
    before = client.get(url).json()["updated_at"]
    client.patch(f"{url}/notes", json={"positions": [None, None]})
    assert client.get(url).json()["updated_at"] == before


def test_corrections_can_be_sent_from_the_web_app(client_for: Callable[..., TestClient]) -> None:
    client = client_for(cors_origins=[WEB_APP])
    preflight = client.options("/api/transcriptions/abc/notes", headers={
        "Origin": WEB_APP, "Access-Control-Request-Method": "PATCH", "Access-Control-Request-Headers": "content-type"})
    assert preflight.status_code == 200 and "PATCH" in preflight.headers["access-control-allow-methods"]


def test_a_huge_correction_is_refused_from_its_headers(client_for: Callable[..., TestClient]) -> None:
    client = client_for(max_upload_bytes=10)
    response = client.patch("/api/transcriptions/abc/notes", content=b"x" * 100_000,
                            headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_a_tab_downloads_as_text_and_as_midi(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    import io

    import mido

    client = client_for(tab_maker=two_note_tab)
    url = finished_job(client, write_tone, name="My Song (take 2).wav")
    text = client.get(f"{url}/export")
    assert text.status_code == 200 and text.text == "e|-0-3-|"
    assert text.headers["content-type"] == "text/plain; charset=utf-8"
    assert text.headers["content-disposition"] == 'attachment; filename="My_Song_take_2-tab.txt"'

    midi = client.get(f"{url}/export", params={"format": "midi"})
    assert midi.headers["content-type"] == "audio/midi"
    assert midi.headers["content-disposition"] == 'attachment; filename="My_Song_take_2-tab.mid"'
    played = [(m.channel, m.note) for m in mido.MidiFile(file=io.BytesIO(midi.content))
              if m.type == "note_on" and m.velocity > 0]
    assert played == [(0, 64), (0, 67)]  # both on the high e string: channel 1


def test_any_version_shown_can_be_downloaded(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    alternative = {"tab": "B|-5-8-|", "notes": [{**E4_NOTE, "string": 2, "fret": 5}, {**G4_NOTE, "string": 2, "fret": 8}],
                   "beats": [[0], [1]], "metrics": {}}

    def with_option(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {**two_note_tab(*args, **kwargs), "alternatives": [alternative]}

    client = client_for(tab_maker=with_option)
    url = finished_job(client, write_tone)
    option = client.get(f"{url}/export", params={"version": "option-2"})
    assert option.text == "B|-5-8-|" and option.headers["content-disposition"].endswith('-tab-option-2.txt"')
    assert client.get(f"{url}/export", params={"version": "edited"}).status_code == 404  # nothing corrected yet

    client.patch(f"{url}/notes", json={"positions": [{"string": 2, "fret": 5}, None]})
    edited = client.get(f"{url}/export", params={"version": "edited", "format": "midi"})
    assert edited.status_code == 200 and edited.headers["content-disposition"].endswith('-tab-edited.mid"')

    for missing in ("option-3", "option-1", "option-x", "nonsense"):
        response = client.get(f"{url}/export", params={"version": missing})
        assert response.status_code == 404 and response.json()["error"]["code"] == "version_not_found"
    assert client.get(f"{url}/export", params={"format": "pdf"}).status_code == 422


def test_only_finished_jobs_can_be_downloaded(client_for: Callable[..., TestClient], write_tone: WriteTone) -> None:
    client = client_for(executor=Never(), tab_maker=two_note_tab)
    url = finished_job(client, write_tone)
    assert client.get(f"{url}/export").status_code == 409
    assert client.get("/api/transcriptions/nope/export").status_code == 404


def test_the_recording_can_be_played_back(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    client = client_for(tab_maker=fake_tab())
    clip = write_tone()
    job_id = upload(client, clip, name="my riff.wav").json()["id"]
    response = client.get(f"/api/transcriptions/{job_id}/recording")
    assert response.status_code == 200
    assert response.content == clip.read_bytes()
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["cache-control"] == "no-store"
    assert job_folders(tmp_path) == []  # the copy sent is deleted afterwards


def test_a_recording_no_longer_kept_or_unreadable_is_reported(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    class Broken(LocalRecordings):
        def fetch(self, name: str, path: Path) -> bool:
            raise RecordingsError(f"can't read {name}")

    client = client_for(tab_maker=fake_tab())
    job_id = upload(client, write_tone()).json()["id"]
    (tmp_path / "jobs" / "recordings" / f"{job_id}.wav").unlink()
    gone = client.get(f"/api/transcriptions/{job_id}/recording")
    assert gone.status_code == 410 and gone.json()["error"]["code"] == "recording_gone"
    assert client.get("/api/transcriptions/nope/recording").status_code == 404

    broken = client_for(tab_maker=fake_tab(), recordings=Broken(tmp_path / "other"))
    job_id = upload(broken, write_tone(duration_s=2.0)).json()["id"]
    response = broken.get(f"/api/transcriptions/{job_id}/recording")
    assert response.status_code == 503 and response.json()["error"]["code"] == "storage_unavailable"
    assert job_folders(tmp_path) == []


def test_a_restart_removes_recordings_left_on_their_way_out(
    client_for: Callable[..., TestClient], tmp_path: Path
) -> None:
    left = tmp_path / "jobs" / "recording-abc"
    left.mkdir(parents=True)
    client_for(tab_maker=fake_tab())
    assert not left.exists()


def test_corrections_are_tallied_and_the_tally_outlives_the_job_but_not_a_delete(
    client_for: Callable[..., TestClient], write_tone: WriteTone, tmp_path: Path
) -> None:
    client = client_for(tab_maker=two_note_tab, keep_jobs_for=timedelta(seconds=-1))  # expired at once
    tally = JobStore(tmp_path / "jobs" / "jobs.sqlite3")
    url = finished_job(client, write_tone)
    client.patch(f"{url}/notes", json={"positions": [{"string": 2, "fret": 5}, None]})
    assert [(c["pitch"], c["from_string"], c["from_fret"], c["to_string"], c["to_fret"])
            for c in tally.corrections()] == [(64, 1, 0, 2, 5), (67, 1, 3, None, None)]
    client.patch(f"{url}/notes", json={"positions": [{"string": 2, "fret": 5}, {"string": 1, "fret": 3}]})
    assert len(tally.corrections()) == 1  # G4 put back where Fretly had it: no longer a correction
    client.patch(f"{url}/notes", json={"positions": None})
    assert tally.corrections() == []

    client.patch(f"{url}/notes", json={"positions": [None, None]})
    upload(client, write_tone(duration_s=2.0))  # the next upload deletes the expired job...
    assert client.get(url).status_code == 404
    assert len(tally.corrections()) == 2  # ...and its corrections are kept

    other = finished_job(client, write_tone, duration_s=3.0)
    client.patch(f"{other}/notes", json={"positions": [None, None]})
    assert len(tally.corrections()) == 4
    assert client.delete(other).status_code == 204  # deleted by the player: corrections go too
    assert len(tally.corrections()) == 2
