"""The API as it runs on Lambda (decision 044), against moto's stand-in for DynamoDB and S3.

Nothing here touches AWS: moto answers the boto3 calls in memory.
"""

from __future__ import annotations

import base64
import importlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.dynamo_jobs import DynamoJobStore, create_table
from app.jobs import JobStatus
from app.main import create_app
from app.recordings import S3Recordings, S3Uploads
from tests.conftest import WriteTone
from tests.test_api import RunNow, fake_tab
from tests.test_transcribe import FakePredict

moto = pytest.importorskip("moto")  # dev only: the Docker image's test run skips this file
boto3 = pytest.importorskip("boto3")

REGION, BUCKET, TABLE = "us-east-2", "fretly-test-recordings", "fretly-test"


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(name, "testing")  # never real credentials
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    with moto.mock_aws():
        s3 = boto3.client("s3", region_name=REGION)
        s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
        create_table(boto3.client("dynamodb", region_name=REGION), TABLE)
        yield {"s3": s3, "dynamodb": boto3.resource("dynamodb", region_name=REGION)}


def lambda_client(aws: dict[str, Any], tmp_path: Path, invoke: Any, **kwargs: Any) -> TestClient:
    app = create_app(storage_dir=tmp_path / "tmp", jobs=DynamoJobStore(TABLE, aws["dynamodb"]),
                     recordings=S3Recordings(BUCKET, aws["s3"]), uploads=S3Uploads(BUCKET, aws["s3"]),
                     invoke=invoke, executor=RunNow(), load_predict=FakePredict, tab_maker=fake_tab(), **kwargs)
    return TestClient(app)


def keys(aws: dict[str, Any]) -> list[str]:
    return sorted(o["Key"] for o in aws["s3"].list_objects_v2(Bucket=BUCKET).get("Contents", []))


def offer_and_upload(client: TestClient, aws: dict[str, Any], audio: bytes, name: str = "riff.wav") -> str:
    """What the browser does: ask where to upload, send the file to S3 (here, directly), return the key."""
    offer = client.post("/api/uploads", json={"filename": name})
    assert offer.status_code == 201, offer.text
    aws["s3"].put_object(Bucket=BUCKET, Key=offer.json()["upload"], Body=audio)
    return offer.json()["upload"]


def test_a_recording_goes_through_s3_and_its_job_runs_in_another_invocation(
    aws: dict[str, Any], tmp_path: Path, write_tone: WriteTone
) -> None:
    invoked: list[str] = []
    client = lambda_client(aws, tmp_path, invoked.append)
    health = client.get("/api/health").json()
    assert health["uploads"] == "s3" and health["model_loads"] == "on_demand"

    offer = client.post("/api/uploads", json={"filename": "My Riff.wav"}).json()
    assert offer["upload"].startswith("uploads/") and offer["upload"].endswith(".wav")
    assert offer["fields"]["key"] == offer["upload"] and "policy" in offer["fields"]
    policy = json.loads(base64.b64decode(offer["fields"]["policy"]))
    assert ["content-length-range", 1, offer["max_bytes"]] in policy["conditions"]  # S3 enforces the size

    audio = write_tone().read_bytes()
    aws["s3"].put_object(Bucket=BUCKET, Key=offer["upload"], Body=audio)
    created = client.post("/api/transcriptions", data={"upload": offer["upload"], "filename": "My Riff.wav",
                                                       "max_fret": 19})
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["status"] == "pending" and job["filename"] == "My Riff.wav" and job["settings"]["max_fret"] == 19
    assert invoked == [job["id"]]
    assert keys(aws) == [f"recordings/{job['id']}.wav"]  # the upload moved to where recordings are kept
    assert list((tmp_path / "tmp").iterdir()) == []  # nothing left in this invocation's /tmp

    client.app.state.run_stored_job(job["id"])  # the other invocation
    result = client.get(f"/api/transcriptions/{job['id']}/result")
    assert result.status_code == 200 and result.json()["tab"] == "e|-0-|"
    client.app.state.run_stored_job(job["id"])  # delivered twice: the second does nothing

    played = client.get(f"/api/transcriptions/{job['id']}/recording", follow_redirects=False)
    assert played.status_code == 307 and played.headers["cache-control"] == "no-store"
    assert f"recordings/{job['id']}.wav" in played.headers["location"]  # straight from S3, presigned

    again_key = offer_and_upload(client, aws, audio)
    again = client.post("/api/transcriptions", data={"upload": again_key, "filename": "riff.wav", "max_fret": 19})
    assert again.json()["cached"] and invoked == [job["id"]]  # the same file: the earlier tab, no new run


def test_uploads_that_were_never_offered_or_never_arrived_are_refused(
    aws: dict[str, Any], tmp_path: Path, write_tone: WriteTone
) -> None:
    client = lambda_client(aws, tmp_path, lambda _: None, max_upload_bytes=200_000)
    aws["s3"].put_object(Bucket=BUCKET, Key="recordings/someone-else.wav", Body=b"theirs")
    for key, name in [("recordings/someone-else.wav", "x.wav"),  # not an upload key: never fetched
                      ("uploads/" + "0" * 32 + ".wav", "x.wav"),  # the right shape, but nothing there
                      ("uploads/" + "0" * 32 + ".wav", "x.mp3")]:  # not the file name it was offered for
        refused = client.post("/api/transcriptions", data={"upload": key, "filename": name})
        assert refused.status_code == 400 and refused.json()["error"]["code"] == "upload_not_found", key
    assert "recordings/someone-else.wav" in keys(aws)

    big = offer_and_upload(client, aws, b"0" * 300_000)  # past S3's own check, somehow
    refused = client.post("/api/transcriptions", data={"upload": big, "filename": "riff.wav"})
    assert refused.status_code == 413 and big not in keys(aws)
    assert client.post("/api/uploads", json={"filename": "notes.txt"}).json()["error"]["code"] == \
        "unsupported_extension"
    assert client.post("/api/uploads", json={}).status_code == 422
    assert client.post("/api/transcriptions", data={"max_fret": 19}).status_code == 422  # neither file nor upload


def test_a_job_that_can_t_be_started_or_whose_recording_is_gone_fails_clearly(
    aws: dict[str, Any], tmp_path: Path, write_tone: WriteTone
) -> None:
    def broken(_: str) -> None:
        raise RuntimeError("Lambda said no")

    client = lambda_client(aws, tmp_path, broken)
    key = offer_and_upload(client, aws, write_tone().read_bytes())
    refused = client.post("/api/transcriptions", data={"upload": key, "filename": "riff.wav"})
    assert refused.status_code == 503
    jobs = aws["dynamodb"].Table(TABLE).scan()["Items"]
    assert [j["status"] for j in jobs if j["sk"] == "job"] == ["failed"]  # failed, not left waiting
    assert [j for j in jobs if j["pk"] == "unfinished"] == []

    started: list[str] = []
    client = lambda_client(aws, tmp_path, started.append)
    key = offer_and_upload(client, aws, write_tone(duration_s=2.0).read_bytes())
    job_id = client.post("/api/transcriptions", data={"upload": key, "filename": "riff.wav"}).json()["id"]
    aws["s3"].delete_object(Bucket=BUCKET, Key=f"recordings/{job_id}.wav")
    client.app.state.run_stored_job(job_id)
    failed = client.get(f"/api/transcriptions/{job_id}").json()
    assert failed["status"] == JobStatus.FAILED.value and failed["error"]["code"] == "recording_gone"
    client.app.state.run_stored_job("no-such-job")  # nothing to do


def test_off_lambda_nothing_is_offered(tmp_path: Path) -> None:
    client = TestClient(create_app(storage_dir=tmp_path, executor=RunNow(), load_predict=FakePredict))
    assert client.post("/api/uploads", json={"filename": "riff.wav"}).json()["error"]["code"] == "uploads_not_offered"
    refused = client.post("/api/transcriptions", data={"upload": "uploads/" + "0" * 32 + ".wav", "filename": "x.wav"})
    assert refused.status_code == 422  # uploads are only taken from S3 on Lambda


def test_the_handler_sends_requests_to_the_app_and_runs_jobs(
    aws: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FRETLY_DYNAMODB_TABLE", TABLE)
    monkeypatch.setenv("FRETLY_S3_BUCKET", BUCKET)
    monkeypatch.setenv("FRETLY_UPLOADS", "s3")
    monkeypatch.setenv("FRETLY_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "fretly-api")
    handler = importlib.import_module("app.lambda_handler")

    event = {  # what a function URL sends (payload format 2.0), trimmed
        "version": "2.0", "routeKey": "$default", "rawPath": "/api/health", "rawQueryString": "",
        "headers": {"host": "example.lambda-url.us-east-2.on.aws"},
        "requestContext": {"http": {"method": "GET", "path": "/api/health", "protocol": "HTTP/1.1",
                                    "sourceIp": "203.0.113.1", "userAgent": "test"},
                           "domainName": "example.lambda-url.us-east-2.on.aws", "stage": "$default"},
        "isBase64Encoded": False,
    }
    answer = handler.handler(event, None)
    assert answer["statusCode"] == 200 and json.loads(answer["body"])["uploads"] == "s3"
    assert handler.handler({"fretly_job": "no-such-job"}, None) == {"job": "no-such-job"}

    class FakeLambda:
        calls: list[dict[str, Any]] = []

        def invoke(self, **kwargs: Any) -> None:
            self.calls.append(kwargs)

    fake = FakeLambda()
    handler.invoke_self("abc", client=fake)
    assert fake.calls == [{"FunctionName": "fretly-api", "InvocationType": "Event",
                           "Payload": b'{"fretly_job": "abc"}'}]


def test_links_name_the_bucket_s_region(aws: dict[str, Any]) -> None:
    """S3's global address redirects a new bucket's requests, and a browser's upload fails on that."""
    uploads, recordings = S3Uploads(BUCKET), S3Recordings(BUCKET)
    host = f"https://{BUCKET}.s3.{REGION}.amazonaws.com/"
    assert uploads.offer(".wav", 1000)["url"] == host
    assert recordings.link("abc.wav", "audio/wav").startswith(host + "recordings/abc.wav?")
