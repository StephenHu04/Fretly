from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest

from app.recordings import LocalRecordings, Recordings, RecordingsError, S3Recordings


class ClientError(Exception):
    """Shaped like botocore's."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self, error: str | None = None) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.error = error

    def _check(self) -> None:
        if self.error:
            raise ClientError(self.error)

    def put_object(self, Bucket: str, Key: str, Body: Any) -> None:
        self._check()
        self.objects[Bucket, Key] = Body.read()

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        self._check()
        if (Bucket, Key) not in self.objects:
            raise ClientError("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[Bucket, Key])}

    def delete_object(self, Bucket: str, Key: str) -> None:
        self._check()
        self.objects.pop((Bucket, Key), None)


@pytest.mark.parametrize("kind", ["local", "s3"])
def test_save_fetch_delete(kind: str, tmp_path: Path) -> None:
    store: Recordings = LocalRecordings(tmp_path / "kept") if kind == "local" else S3Recordings("b", FakeS3())
    source, copy = tmp_path / "in.wav", tmp_path / "out.wav"
    source.write_bytes(b"sound")
    assert not store.fetch("a.wav", copy)
    store.save("a.wav", source)
    assert store.fetch("a.wav", copy) and copy.read_bytes() == b"sound"
    store.delete("a.wav")
    store.delete("a.wav")  # already gone: fine
    assert not store.fetch("a.wav", copy)


def test_s3_objects_go_under_the_prefix_the_server_may_use(tmp_path: Path) -> None:
    source = tmp_path / "in.wav"
    source.write_bytes(b"sound")
    s3 = FakeS3()
    S3Recordings("bucket", s3).save("a.wav", source)
    assert s3.objects == {("bucket", "recordings/a.wav"): b"sound"}


def test_s3_failures_are_not_mistaken_for_a_missing_recording(tmp_path: Path) -> None:
    path = tmp_path / "in.wav"
    path.write_bytes(b"sound")
    store = S3Recordings("b", FakeS3(error="AccessDenied"))
    for call in (lambda: store.save("a", path), lambda: store.fetch("a", path), lambda: store.delete("a")):
        with pytest.raises(RecordingsError):
            call()


def test_local_disk_errors_become_recordings_errors(tmp_path: Path) -> None:
    source = tmp_path / "take.wav"
    source.write_bytes(b"audio")
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"a file where the folder should be")
    with pytest.raises(RecordingsError, match="can't save"):
        LocalRecordings(blocked).save("a.wav", source)

    store = LocalRecordings(tmp_path / "kept")
    store.save("a.wav", source)
    with pytest.raises(RecordingsError, match="can't read"):
        store.fetch("a.wav", tmp_path)  # a folder can't be overwritten with a file
    (tmp_path / "kept" / "folder.wav").mkdir()
    with pytest.raises(RecordingsError, match="can't delete"):
        store.delete("folder.wav")  # a folder isn't a recording to unlink
