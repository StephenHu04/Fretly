"""Jobs in DynamoDB, for the Lambda deploy (decision 044).

The same methods as ``app.jobs.JobStore`` (SQLite), on one table with a
partition key ``pk`` and a sort key ``sk``. No secondary indexes, so the free
tier's provisioned capacity goes to the table alone. The items:

| pk | sk | what |
|---|---|---|
| ``job#<id>`` | ``job`` | the whole job as gzipped JSON, with its status, digest and settings |
| ``unfinished`` | ``<id>`` | one per job not yet finished: the queue's length |
| ``result#<digest>#<settings>`` | ``latest`` | the latest completed job for an upload and settings |
| ``profile#<id>`` | ``profile`` | a sound profile |
| ``corrections`` | ``<job id>#<note>`` | the tally of corrections (decision 045), kept for good |

Jobs, queue entries and result pointers carry ``expires_at``, which
DynamoDB's TTL uses to delete them. TTL can take a day or two, so reads treat
anything past it as gone. Recordings expire on their own in S3, so
``finished_before`` has nothing to return here.

Several Lambda copies may run at once, so "unfinished" can't mean "interrupted"
as it does after a server restart: only jobs that haven't moved for longer
than a job can take (``stale_after``) are failed.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from app.jobs import Job, JobError, JobStatus, JobStore, QueueFull, _from_json, _now, _settings_key, _to_json
from app.settings import TabSettings

KEEP_FOR = timedelta(days=7)
STALE_AFTER = timedelta(minutes=15)  # Lambda's longest run; a job not updated for this long has died
QUEUE_ENTRY_FOR = timedelta(days=1)  # in case a job's entry is never removed


def _epoch(when: datetime) -> int:
    return int(when.timestamp())


def create_table(client: Any, name: str, read: int = 10, write: int = 10) -> None:
    """Make the table, with provisioned capacity (DynamoDB's free tier covers 25 of each) and TTL."""
    client.create_table(
        TableName=name,
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"},
                              {"AttributeName": "sk", "AttributeType": "S"}],
        ProvisionedThroughput={"ReadCapacityUnits": read, "WriteCapacityUnits": write},
    )
    client.get_waiter("table_exists").wait(TableName=name)
    client.update_time_to_live(TableName=name,
                               TimeToLiveSpecification={"Enabled": True, "AttributeName": "expires_at"})


class DynamoJobStore:
    """``JobStore``'s methods on a DynamoDB table (see the module's docstring)."""

    new_id = staticmethod(JobStore.new_id)
    _CORRECTION_FIELDS = JobStore._CORRECTION_FIELDS

    def __init__(self, table: str, resource: Any = None, keep_for: timedelta = KEEP_FOR,
                 stale_after: timedelta = STALE_AFTER) -> None:
        if resource is None:
            import boto3  # the "aws" extra

            resource = boto3.resource("dynamodb")
        self._table = resource.Table(table)
        self._keep_for, self._stale_after = keep_for, stale_after

    # Jobs

    def _item(self, job: Job, digest: str) -> dict[str, Any]:
        return {
            "pk": f"job#{job.id}", "sk": "job",
            "status": job.status.value, "digest": digest, "settings": _settings_key(job.settings),
            "updated_at": job.updated_at.isoformat(),
            "body": gzip.compress(_to_json(job).encode()),  # results can be large: items are at most 400 KB
            "expires_at": _epoch(job.updated_at + self._keep_for),
        }

    def _get_item(self, job_id: str) -> dict[str, Any] | None:
        item = self._table.get_item(Key={"pk": f"job#{job_id}", "sk": "job"}, ConsistentRead=True).get("Item")
        if item is None or int(item["expires_at"]) < _epoch(_now()):
            return None
        return item

    @staticmethod
    def _job(item: dict[str, Any]) -> Job:
        return _from_json(gzip.decompress(bytes(item["body"].value)).decode())

    def _saved(self, job: Job, digest: str, new: bool = False) -> None:
        """Write the job, and keep the queue and the result pointer in step with it."""
        condition = "attribute_not_exists(pk)" if new else "attribute_exists(pk)"
        self._table.put_item(Item=self._item(job, digest), ConditionExpression=condition)
        if not job.status.finished:
            self._table.put_item(Item={"pk": "unfinished", "sk": job.id,
                                       "updated_at": job.updated_at.isoformat(),
                                       "expires_at": _epoch(_now() + QUEUE_ENTRY_FOR)})
            return
        self._table.delete_item(Key={"pk": "unfinished", "sk": job.id})
        if job.status is JobStatus.COMPLETED:
            self._table.put_item(Item={"pk": f"result#{digest}#{_settings_key(job.settings)}", "sk": "latest",
                                       "job_id": job.id, "expires_at": _epoch(job.updated_at + self._keep_for)})

    def _unfinished(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {"KeyConditionExpression": "pk = :pk", "ExpressionAttributeValues": {":pk": "unfinished"},
                                  "ConsistentRead": True}
        while True:
            page = self._table.query(**kwargs)
            items += [i for i in page["Items"] if int(i["expires_at"]) >= _epoch(_now())]
            if "LastEvaluatedKey" not in page:
                return items
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def add(self, job: Job, digest: str = "", max_unfinished: int | None = None) -> Job:
        """Store a new job. With ``max_unfinished``, raise QueueFull if that many haven't finished.

        Two uploads at the same moment can both pass the check: the limit is
        there to stop a flood, not to be exact.
        """
        if max_unfinished is not None and len(self._unfinished()) >= max_unfinished:
            raise QueueFull
        self._saved(job, digest, new=True)
        return job

    def get(self, job_id: str) -> Job | None:
        item = self._get_item(job_id)
        return None if item is None else self._job(item)

    def update(self, job_id: str, **changes: Any) -> Job:
        item = self._get_item(job_id)
        if item is None:
            raise KeyError(job_id)
        job = replace(self._job(item), updated_at=_now(), **changes)
        self._saved(job, item["digest"])
        return job

    def set_result(self, job_id: str, result: dict[str, Any]) -> Job:
        """Replace a finished job's result, keeping ``updated_at``: edits don't extend how long a job is kept."""
        item = self._get_item(job_id)
        if item is None:
            raise KeyError(job_id)
        job = replace(self._job(item), result=result)
        self._table.put_item(Item=self._item(job, item["digest"]), ConditionExpression="attribute_exists(pk)")
        return job

    def find_result(self, digest: str, settings: TabSettings) -> dict[str, Any] | None:
        """The result of the latest completed job for the same upload and settings, if any."""
        pointer = self._table.get_item(Key={"pk": f"result#{digest}#{_settings_key(settings)}", "sk": "latest"},
                                       ConsistentRead=True).get("Item")
        job = None if pointer is None else self.get(pointer["job_id"])
        return job.result if job is not None and job.status is JobStatus.COMPLETED else None

    def fail_unfinished(self, error: JobError) -> int:
        """Fail the jobs that haven't moved for ``stale_after``: their Lambda run died. Returns how many."""
        cutoff = _now() - self._stale_after
        count = 0
        for entry in self._unfinished():
            if datetime.fromisoformat(entry["updated_at"]) >= cutoff:
                continue  # still running, perhaps in another copy of the function
            try:
                self.update(entry["sk"], status=JobStatus.FAILED, error=error)
                count += 1
            except KeyError:  # the job itself expired
                self._table.delete_item(Key={"pk": "unfinished", "sk": entry["sk"]})
        return count

    def delete(self, job_id: str) -> bool:
        """Delete a finished job; False if there's no such job or it hasn't finished."""
        item = self._get_item(job_id)
        if item is None or not JobStatus(item["status"]).finished:
            return False
        self._table.delete_item(Key={"pk": f"job#{job_id}", "sk": "job"})
        return True

    def finished_before(self, cutoff: datetime) -> list[Job]:
        """Nothing: DynamoDB and S3 delete expired jobs and recordings themselves."""
        return []

    def digest(self, job_id: str) -> str | None:
        item = self._get_item(job_id)
        return None if item is None else item["digest"]

    # Sound profiles

    def add_profile(self, profile_id: str, text: str) -> None:
        """Store a profile under its ID; storing the same one again changes nothing."""
        try:
            self._table.put_item(
                Item={"pk": f"profile#{profile_id}", "sk": "profile", "profile": text,
                      "created_at": _now().isoformat()},
                ConditionExpression="attribute_not_exists(pk)",
            )
        except self._table.meta.client.exceptions.ConditionalCheckFailedException:
            pass

    def get_profile(self, profile_id: str) -> str | None:
        item = self._table.get_item(Key={"pk": f"profile#{profile_id}", "sk": "profile"}).get("Item")
        return None if item is None else item["profile"]

    # The tally of corrections (decision 045)

    def _correction_keys(self, job_id: str) -> list[dict[str, str]]:
        page = self._table.query(
            KeyConditionExpression="pk = :pk AND begins_with(sk, :job)",
            ExpressionAttributeValues={":pk": "corrections", ":job": f"{job_id}#"},
            ProjectionExpression="pk, sk", ConsistentRead=True,
        )
        return [{"pk": i["pk"], "sk": i["sk"]} for i in page["Items"]]  # a tab's notes fit in one page

    def set_corrections(self, job_id: str, settings: TabSettings, changed: list[dict[str, Any]]) -> None:
        """Replace a job's rows in the tally; an empty list removes them."""
        rows = [{"pk": "corrections", "sk": f"{job_id}#{c['note']:05d}",
                 **{f: c[f] for f in self._CORRECTION_FIELDS}, "settings": _settings_key(settings),
                 "saved_at": _now().isoformat()} for c in changed]  # every field first: a bad row changes nothing
        with self._table.batch_writer() as batch:
            for key in self._correction_keys(job_id):
                if key["sk"] not in {r["sk"] for r in rows}:
                    batch.delete_item(Key=key)
            for row in rows:
                batch.put_item(Item=row)

    def corrections(self) -> list[dict[str, Any]]:
        """Every correction in the tally, with its job's settings."""
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {"KeyConditionExpression": "pk = :pk",
                                  "ExpressionAttributeValues": {":pk": "corrections"}}
        while True:
            page = self._table.query(**kwargs)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        items.sort(key=lambda i: (i["saved_at"], i["sk"]))
        number = lambda v: None if v is None else int(v)  # noqa: E731 - DynamoDB gives Decimals
        return [{**{f: number(i.get(f)) for f in self._CORRECTION_FIELDS}, "settings": json.loads(i["settings"])}
                for i in items]

    def close(self) -> None:
        pass
