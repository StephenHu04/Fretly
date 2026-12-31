"""Check the Lambda image under AWS's Runtime Interface Emulator: a request, a cold start, a whole job.

The emulator runs the image as Lambda would, one invocation at a time, at
``http://127.0.0.1:8080/2015-03-31/functions/function/invocations``. This
script sends it what a function URL would (payload format 2.0) and times the
first request, which includes the cold start.

A job is started by the function invoking itself (decision 044). Here that
call goes to a stand-in for Lambda's Invoke API that this script runs (start
the image with ``AWS_ENDPOINT_URL_LAMBDA`` pointing at it), which only notes
the payload. The script then sends that payload to the emulator, as Lambda
would, and reads the finished tab. Jobs and recordings stay in the
container's ``/tmp``: no AWS account or network is needed.

    docker run -d --network host -e AWS_ENDPOINT_URL_LAMBDA=http://127.0.0.1:9100 ... fretly-lambda
    python -m scripts.smoke_test_lambda --stub-port 9100
"""

from __future__ import annotations

import argparse
import base64
import json
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from scripts.smoke_test_api import TONE_PITCH, multipart, tone_wav, wait_for

RIE_URL = "http://127.0.0.1:8080/2015-03-31/functions/function/invocations"
Invoke = Callable[[dict[str, Any]], Any]


def url_event(method: str, path: str, body: bytes = b"", content_type: str | None = None) -> dict[str, Any]:
    """What a function URL sends Lambda for one HTTP request (payload format 2.0), trimmed."""
    headers = {"host": "localhost", "user-agent": "fretly-smoke-test"}
    if content_type:
        headers["content-type"] = content_type
    return {
        "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": "", "headers": headers,
        "requestContext": {"http": {"method": method, "path": path, "protocol": "HTTP/1.1",
                                    "sourceIp": "127.0.0.1", "userAgent": "fretly-smoke-test"},
                           "domainName": "localhost", "stage": "$default"},
        "body": base64.b64encode(body).decode(), "isBase64Encoded": True,
    }


def http(invoke: Invoke, method: str, path: str, body: bytes = b"", content_type: str | None = None) -> Any:
    """Send one request through ``invoke`` and return its JSON answer; raise on an error status."""
    answer = invoke(url_event(method, path, body, content_type))
    if "statusCode" not in answer:
        raise RuntimeError(f"{method} {path}: the function failed: {answer}")
    text = base64.b64decode(answer["body"]) if answer.get("isBase64Encoded") else answer.get("body", "")
    if answer["statusCode"] >= 400:
        raise RuntimeError(f"{method} {path}: {answer['statusCode']} {text!r}")
    return json.loads(text)


def rie(url: str = RIE_URL, timeout_s: float = 300.0) -> Invoke:
    """Invoke the function in the emulator and wait for its answer."""
    def invoke(event: dict[str, Any]) -> Any:
        req = urllib.request.Request(url, json.dumps(event).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.load(resp)
    return invoke


class InvokeStub:
    """A stand-in for Lambda's Invoke API: notes each asynchronous invocation and answers 202."""

    def __init__(self, port: int = 0) -> None:
        self.calls: list[tuple[str, Any]] = []
        calls = self.calls

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (the name http.server calls)
                payload = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                function = self.path.split("/functions/", 1)[-1].split("/", 1)[0]
                calls.append((function, json.loads(payload or b"null")))
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def check(invoke: Invoke, stub: InvokeStub, log: Callable[[str], None] = print) -> bool:
    """Health (the cold start), an upload, the job's own invocation, its tab. True if all went well."""
    start = time.monotonic()
    health = http(invoke, "GET", "/api/health")
    log(f"first request (cold start): {time.monotonic() - start:.1f} s, health {health}")

    body, content_type = multipart({"max_fret": "19"}, "file", "tone.wav", tone_wav())
    job = http(invoke, "POST", "/api/transcriptions", body, content_type)
    if len(stub.calls) != 1 or stub.calls[0][1] != {"fretly_job": job["id"]}:
        log(f"FAIL: expected one invocation for job {job['id']}, got {stub.calls}")
        return False
    log(f"uploaded: job {job['id']}, invoked {stub.calls[0][0]}")

    start = time.monotonic()
    invoke(stub.calls[0][1])
    log(f"job's invocation: {time.monotonic() - start:.1f} s (loads the model)")
    status = http(invoke, "GET", f"/api/transcriptions/{job['id']}/status")
    if status["status"] != "completed":
        details = http(invoke, "GET", f"/api/transcriptions/{job['id']}")
        log(f"FAIL: job {status['status']}: {details}")
        return False
    result = http(invoke, "GET", f"/api/transcriptions/{job['id']}/result")
    log(result["tab"])
    pitches = {n["pitch"] for n in result["notes"]}
    if TONE_PITCH not in pitches:
        log(f"FAIL: expected pitch {TONE_PITCH} in the tab, got {sorted(pitches)}")
        return False
    log(f"OK: found pitch {TONE_PITCH}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=RIE_URL, help="the emulator's invocation URL")
    parser.add_argument("--stub-port", type=int, default=9100, help="port for the stand-in Invoke API")
    parser.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for the emulator")
    args = parser.parse_args(argv)

    stub = InvokeStub(args.stub_port)
    try:
        invoke = rie(args.url)
        address = urllib.parse.urlsplit(args.url)
        wait_for(lambda: socket.create_connection((address.hostname, address.port), timeout=2).close() or True,
                 args.timeout, "the emulator")
        return 0 if check(invoke, stub) else 1
    finally:
        stub.close()


if __name__ == "__main__":
    sys.exit(main())
