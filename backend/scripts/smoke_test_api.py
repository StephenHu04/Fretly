"""Check a running Fretly API end to end: wait for the model, upload a tone, get its tab.

Uses only the standard library, so it runs anywhere Python does: in CI against
the Docker image, or from a laptop against a deployed server.

    python scripts/smoke_test_api.py                         # http://127.0.0.1:8000
    python scripts/smoke_test_api.py https://api.example.com --timeout 300

Exits 0 when the API returns a tab with the tone's pitch (A3, MIDI 57) in it.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import time
import urllib.error
import urllib.request
import uuid
import wave
from typing import Any

TONE_PITCH = 57  # A3: string 4 fret 7, string 5 fret 0, string 6 fret 5...


def tone_wav(pitch: int = TONE_PITCH, duration_s: float = 1.5, rate: int = 22050) -> bytes:
    """A plucked-sounding note (three harmonics, decaying) as 16-bit mono WAV bytes."""
    freq = 440.0 * 2 ** ((pitch - 69) / 12)
    frames = bytearray()
    for i in range(int(duration_s * rate)):
        t = i / rate
        sample = math.exp(-3.0 * t) * sum(math.sin(2 * math.pi * k * freq * t) / k for k in (1, 2, 3))
        frames += int(0.4 * 32767 * sample / 1.84).to_bytes(2, "little", signed=True)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return out.getvalue()


def multipart(fields: dict[str, str], name: str, filename: str, content: bytes) -> tuple[bytes, str]:
    """A multipart/form-data body with ``fields`` and one file, and its content type."""
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for key, value in fields.items():
        body.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    body.write(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
        "Content-Type: audio/wav\r\n\r\n".encode()
    )
    body.write(content)
    body.write(f"\r\n--{boundary}--\r\n".encode())
    return body.getvalue(), f"multipart/form-data; boundary={boundary}"


def request(url: str, data: bytes | None = None, content_type: str | None = None) -> Any:
    req = urllib.request.Request(url, data=data, headers={"Content-Type": content_type} if content_type else {})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def wait_for(check: Any, timeout_s: float, what: str) -> Any:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            value = check()
            if value:
                return value
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass  # not up yet
        if time.monotonic() > deadline:
            raise SystemExit(f"FAIL: timed out after {timeout_s:g} s waiting for {what}")
        time.sleep(1.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8000", help="the API's base URL")
    parser.add_argument("--timeout", type=float, default=180.0, help="seconds to wait for each step")
    args = parser.parse_args(argv)
    base = args.url.rstrip("/")

    start = time.monotonic()
    wait_for(lambda: request(f"{base}/api/health")["model_loaded"], args.timeout, "the model to load")
    print(f"model loaded ({time.monotonic() - start:.1f} s)")

    body, content_type = multipart({"max_fret": "19"}, "file", "tone.wav", tone_wav())
    job = request(f"{base}/api/transcriptions", body, content_type)
    print(f"uploaded: job {job['id']}")

    def finished() -> dict[str, Any] | None:
        status = request(f"{base}/api/transcriptions/{job['id']}/status")
        return status if status["finished"] else None

    status = wait_for(finished, args.timeout, "the job to finish")
    job_url = f"{base}/api/transcriptions/{job['id']}"
    if status["status"] != "completed":
        print(f"FAIL: job {status['status']}: {request(job_url)}")
        return 1
    result = request(f"{job_url}/result")
    print(result["tab"])
    pitches = {n["pitch"] for n in result["notes"]}
    if TONE_PITCH not in pitches:
        print(f"FAIL: expected pitch {TONE_PITCH} in the tab, got {sorted(pitches)}")
        return 1
    print(f"OK: found pitch {TONE_PITCH}, {time.monotonic() - start:.1f} s in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
