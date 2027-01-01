"""Where uploaded recordings are kept until their job is deleted (decision 036).

One file per job: a private S3 bucket on the server, a local folder otherwise.
Both raise ``RecordingsError`` when the storage itself fails.
"""

from __future__ import annotations

import logging
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Literal, Protocol

log = logging.getLogger(__name__)


class RecordingsError(Exception):
    """The storage couldn't be reached or refused the request."""


class Recordings(Protocol):
    def save(self, name: str, path: Path) -> None: ...

    def fetch(self, name: str, path: Path) -> bool:
        """Copy the recording to ``path``; False if there's no such recording."""
        ...

    def delete(self, name: str) -> None:
        """Delete the recording; nothing happens if it's already gone."""
        ...

    def link(self, name: str, content_type: str) -> str | None:
        """A short-lived address the browser can download the recording from, or None to send it ourselves."""
        ...


class LocalRecordings:
    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def save(self, name: str, path: Path) -> None:
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, self._folder / name)
        except OSError as exc:
            raise RecordingsError(f"can't save {name}") from exc

    def fetch(self, name: str, path: Path) -> bool:
        try:
            shutil.copyfile(self._folder / name, path)
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise RecordingsError(f"can't read {name}") from exc
        return True

    def delete(self, name: str) -> None:
        try:
            (self._folder / name).unlink(missing_ok=True)
        except OSError as exc:
            raise RecordingsError(f"can't delete {name}") from exc

    def link(self, name: str, content_type: str) -> str | None:
        return None


def s3_client() -> Any:
    """An S3 client whose presigned links name the bucket's region.

    Without ``addressing_style="virtual"``, boto3 signs links for S3's global
    address, ``<bucket>.s3.amazonaws.com``. A new bucket outside us-east-1 is
    redirected from there, and a browser's upload fails on the redirect.
    Credentials and region come from the server's IAM role and environment.
    """
    import boto3  # only the server needs it (the "aws" extra)
    from botocore.config import Config

    return boto3.client("s3", config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 3},
                                            s3={"addressing_style": "virtual"}))


class S3Recordings:
    PREFIX = "recordings/"

    def __init__(self, bucket: str, client: Any = None) -> None:
        self._bucket, self._client = bucket, client or s3_client()

    def _where(self, name: str) -> dict[str, str]:
        return {"Bucket": self._bucket, "Key": self.PREFIX + name}

    def save(self, name: str, path: Path) -> None:
        try:
            with path.open("rb") as body:
                self._client.put_object(**self._where(name), Body=body)
        except Exception as exc:  # boto3 has many error types; all mean the same here
            raise RecordingsError(f"can't save {name} to S3") from exc

    def fetch(self, name: str, path: Path) -> bool:
        try:
            body = self._client.get_object(**self._where(name))["Body"]
            with path.open("wb") as out:
                shutil.copyfileobj(body, out)
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") == "NoSuchKey":
                return False
            raise RecordingsError(f"can't read {name} from S3") from exc
        return True

    def delete(self, name: str) -> None:
        try:
            self._client.delete_object(**self._where(name))
        except Exception as exc:
            raise RecordingsError(f"can't delete {name} from S3") from exc

    def link(self, name: str, content_type: str) -> str | None:
        """A presigned download: Lambda can't send more than 6 MB itself (decision 044)."""
        try:
            return self._client.generate_presigned_url(
                "get_object", ExpiresIn=LINK_SECONDS,
                Params={**self._where(name), "ResponseContentType": content_type, "ResponseCacheControl": "no-store"},
            )
        except Exception as exc:
            raise RecordingsError(f"can't link {name} in S3") from exc


LINK_SECONDS = 300
UPLOAD_KEY = re.compile(r"uploads/[0-9a-f]{32}(\.[a-z0-9]{1,5})")


class S3Uploads:
    """Uploads that go from the browser straight to S3 (decision 044).

    The API hands out a presigned POST for a key it makes up, with the size
    limit in S3's own policy, then fetches the file by that key. Only keys of
    that shape are fetched, so a client can't name another object in the
    bucket. Unclaimed uploads are deleted by the bucket's lifecycle rule.
    """

    PREFIX = "uploads/"

    def __init__(self, bucket: str, client: Any = None) -> None:
        self._bucket, self._client = bucket, client or s3_client()

    def offer(self, suffix: str, max_bytes: int) -> dict[str, Any]:
        """Where the browser should POST the file: ``url`` and ``fields``, and the ``upload`` key to send back."""
        key = f"{self.PREFIX}{uuid.uuid4().hex}{suffix}"
        try:
            post = self._client.generate_presigned_post(
                self._bucket, key, ExpiresIn=LINK_SECONDS, Conditions=[["content-length-range", 1, max_bytes]]
            )
        except Exception as exc:
            raise RecordingsError("can't offer an upload") from exc
        return {"upload": key, "url": post["url"], "fields": post["fields"]}

    @staticmethod
    def suffix(key: str) -> str | None:
        """The key's extension if it's one we handed out, else None."""
        match = UPLOAD_KEY.fullmatch(key)
        return match[1] if match else None

    def claim(self, key: str, path: Path, max_bytes: int) -> Literal["claimed", "missing", "too_large"]:
        """Move the upload to ``path``, deleting it from S3. S3's policy checks the size too; this is in case."""
        where = {"Bucket": self._bucket, "Key": key}
        try:
            head = self._client.head_object(**where)
            if head["ContentLength"] > max_bytes:
                self._client.delete_object(**where)
                return "too_large"
            body = self._client.get_object(**where)["Body"]
            with path.open("wb") as out:
                shutil.copyfileobj(body, out)
            self._client.delete_object(**where)
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in ("NoSuchKey", "404"):
                return "missing"
            raise RecordingsError(f"can't fetch {key} from S3") from exc
        return "claimed"
