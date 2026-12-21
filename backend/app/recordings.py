"""Where uploaded recordings are kept until their job is deleted (decision 036).

One file per job: a private S3 bucket on the server, a local folder otherwise.
Both raise ``RecordingsError`` when the storage itself fails.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any, Protocol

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


class S3Recordings:
    PREFIX = "recordings/"

    def __init__(self, bucket: str, client: Any = None) -> None:
        if client is None:
            import boto3  # only the server needs it (the "aws" extra)
            from botocore.config import Config

            # Credentials come from the server's IAM role.
            client = boto3.client("s3", config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 3}))
        self._bucket, self._client = bucket, client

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
