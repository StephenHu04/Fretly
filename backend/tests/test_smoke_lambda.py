"""scripts/smoke_test_lambda.py, against the app in this process instead of the emulator.

The function here is what app/lambda_handler.py builds, with a fake model: a
function URL request goes through Mangum, ``{"fretly_job": ...}`` runs the job.
Its self-invocation is the boto3 call app/lambda_handler.py makes, sent to the
script's stand-in. (Importing that module would build its app from this
process's environment, so the call is repeated here.)
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from app.main import create_app
from pipeline.audio_validation import ffprobe_available
from pipeline.errors import PipelineError
from scripts import smoke_test_lambda as smoke
from tests.test_api import fake_tab
from tests.test_transcribe import FakePredict

boto3 = pytest.importorskip("boto3")


@pytest.fixture
def stub() -> Iterator[smoke.InvokeStub]:
    stub = smoke.InvokeStub()
    yield stub
    stub.close()


@pytest.fixture
def function(tmp_path: Path, stub: smoke.InvokeStub) -> Callable[..., smoke.Invoke]:
    """The Lambda function, made with ``create_app``'s arguments; it invokes itself through ``stub``."""
    from mangum import Mangum

    client = boto3.client("lambda", endpoint_url=f"http://127.0.0.1:{stub.port}", region_name="us-east-2",
                          aws_access_key_id="testing", aws_secret_access_key="testing")

    def make(**kwargs: Any) -> smoke.Invoke:
        def invoke_self(job_id: str) -> None:
            client.invoke(FunctionName="fretly-api", InvocationType="Event",
                          Payload=json.dumps({"fretly_job": job_id}).encode())

        app = create_app(storage_dir=tmp_path / "tmp", invoke=invoke_self, **kwargs)
        http = Mangum(app, lifespan="off")

        def invoke(event: dict[str, Any]) -> Any:
            if "fretly_job" in event:
                app.state.run_stored_job(event["fretly_job"])
                return {"job": event["fretly_job"]}
            return http(event, None)
        return invoke
    return make


def needs_ffmpeg() -> None:
    if not ffprobe_available():
        pytest.skip("ffmpeg not on PATH")


@pytest.mark.ffmpeg
@pytest.mark.parametrize(("pitch", "ok", "says"), [(57, True, "OK: found pitch 57"), (60, False, "FAIL: expected pitch 57")])
def test_the_lambda_smoke_test_runs_a_job_through_the_self_invocation(
    function: Callable[..., smoke.Invoke], stub: smoke.InvokeStub, pitch: int, ok: bool, says: str
) -> None:
    needs_ffmpeg()
    lines: list[str] = []
    invoke = function(load_predict=lambda: FakePredict([(0.0, 1.0, pitch, 0.8, None)]))
    assert smoke.check(invoke, stub, lines.append) is ok
    assert stub.calls[0][0] == "fretly-api"  # boto3's call, as the stand-in saw it
    assert "first request (cold start)" in lines[0] and says in lines[-1]


@pytest.mark.ffmpeg
def test_the_lambda_smoke_test_fails_when_the_job_fails(
    function: Callable[..., smoke.Invoke], stub: smoke.InvokeStub
) -> None:
    needs_ffmpeg()
    lines: list[str] = []
    invoke = function(load_predict=FakePredict, tab_maker=fake_tab(error=PipelineError("no_notes", "No notes.")))
    assert smoke.check(invoke, stub, lines.append) is False
    assert lines[-1].startswith("FAIL: job failed")


@pytest.mark.ffmpeg
def test_the_lambda_smoke_test_fails_when_no_job_is_invoked(stub: smoke.InvokeStub, tmp_path: Path) -> None:
    from mangum import Mangum

    needs_ffmpeg()
    lines: list[str] = []
    app = create_app(storage_dir=tmp_path / "tmp", invoke=lambda job_id: None, load_predict=FakePredict)
    assert smoke.check(lambda event: Mangum(app, lifespan="off")(event, None), stub, lines.append) is False
    assert lines[-1].startswith("FAIL: expected one invocation")


def test_errors_from_the_function_or_the_api_are_raised() -> None:
    with pytest.raises(RuntimeError, match="the function failed"):
        smoke.http(lambda event: {"errorMessage": "boom"}, "GET", "/api/health")
    with pytest.raises(RuntimeError, match="404"):
        smoke.http(lambda event: {"statusCode": 404, "body": '{"error": {}}'}, "GET", "/api/nothing")
    assert smoke.http(lambda event: {"statusCode": 200, "body": "eyJhIjogMX0=", "isBase64Encoded": True},
                      "GET", "/") == {"a": 1}


def test_the_events_are_what_a_function_url_sends() -> None:
    event = smoke.url_event("POST", "/api/transcriptions", b"abc", "multipart/form-data; boundary=x")
    assert event["version"] == "2.0" and event["requestContext"]["http"]["method"] == "POST"
    assert event["headers"]["content-type"] == "multipart/form-data; boundary=x"
    assert event["body"] == "YWJj" and event["isBase64Encoded"] is True
    assert "content-type" not in smoke.url_event("GET", "/api/health")["headers"]


def test_main_waits_for_the_emulator_then_checks_it(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Connection:
        def close(self) -> None:
            pass

    def connect(address: tuple[str, int], timeout: float) -> Connection:
        seen["address"] = address
        return Connection()

    def check(invoke: smoke.Invoke, stub: smoke.InvokeStub) -> bool:
        seen["stub"] = stub
        return False

    monkeypatch.setattr(smoke.socket, "create_connection", connect)
    monkeypatch.setattr(smoke, "check", check)
    assert smoke.main(["--url", "http://127.0.0.1:9123/2015-03-31/functions/function/invocations",
                       "--stub-port", "0"]) == 1
    assert seen["address"] == ("127.0.0.1", 9123)
    monkeypatch.setattr(smoke, "check", lambda invoke, stub: True)
    assert smoke.main(["--stub-port", "0"]) == 0


def test_rie_posts_the_event_and_reads_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: dict[str, Any] = {}

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: Any) -> None:
            pass

        def read(self) -> bytes:
            return b'{"statusCode": 200}'

    def urlopen(request: Any, timeout: float) -> Response:
        sent.update(url=request.full_url, body=request.data, timeout=timeout)
        return Response()

    monkeypatch.setattr(smoke.urllib.request, "urlopen", urlopen)
    assert smoke.rie("http://rie.test/invocations", 5)({"fretly_job": "x"}) == {"statusCode": 200}
    assert sent == {"url": "http://rie.test/invocations", "body": b'{"fretly_job": "x"}', "timeout": 5}
