from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.jobs import Job, JobError, JobStatus, JobStore, QueueFull
from app.settings import TabSettings

AUDIO = {"duration_s": 2.5, "format": "wav"}
DEFAULT = TabSettings()


def job(job_id: str, settings: TabSettings = DEFAULT) -> Job:
    return Job(job_id, "clip.wav", AUDIO, settings)


def test_a_job_comes_back_exactly_as_stored() -> None:
    store = JobStore()
    stored = store.add(job("a", TabSettings(max_fret=19, style="lead", chords=True)), digest="d1")
    assert store.get("a") == stored
    done = store.update("a", status=JobStatus.COMPLETED, result={"tab": "e|-0-|", "notes": [{"pitch": 64}]})
    assert store.get("a") == done
    assert done.updated_at >= stored.updated_at and done.created_at == stored.created_at
    failed = store.update("a", status=JobStatus.FAILED, error=JobError("bad", "Something went wrong."))
    assert store.get("a") == failed


def test_unknown_jobs() -> None:
    store = JobStore()
    assert store.get("missing") is None
    with pytest.raises(KeyError):
        store.update("missing", status=JobStatus.FAILED)


def test_results_are_found_by_upload_and_settings() -> None:
    store = JobStore()
    lead = TabSettings(style="lead")
    store.add(job("old"), digest="d1")
    store.update("old", status=JobStatus.COMPLETED, result={"tab": "old"})
    store.add(job("new"), digest="d1")
    store.update("new", status=JobStatus.COMPLETED, result={"tab": "new"})
    store.add(job("running"), digest="d1")  # not finished: never a result
    store.add(job("other", lead), digest="d1")
    store.update("other", status=JobStatus.FAILED, error=JobError("x", "y"))  # failed: never a result

    assert store.find_result("d1", TabSettings()) == {"tab": "new"}
    assert store.find_result("d1", lead) is None
    assert store.find_result("d2", TabSettings()) is None


def test_jobs_survive_reopening_the_file(tmp_path: Path) -> None:
    path = tmp_path / "jobs.sqlite3"
    first = JobStore(path)
    first.add(job("done"), digest="d1")
    first.update("done", status=JobStatus.COMPLETED, result={"tab": "t"})
    first.add(job("busy"), digest="d2")
    first.update("busy", status=JobStatus.TRANSCRIBING)
    first.close()

    again = JobStore(path)
    assert again.get("done") is not None and again.find_result("d1", TabSettings()) == {"tab": "t"}
    assert again.fail_unfinished(JobError("interrupted", "Upload it again.")) == 1
    busy = again.get("busy")
    assert busy is not None and busy.status is JobStatus.FAILED
    assert busy.error == JobError("interrupted", "Upload it again.")
    assert again.get("done").status is JobStatus.COMPLETED  # type: ignore[union-attr]


def test_a_database_from_a_newer_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "jobs.sqlite3"
    JobStore(path).close()
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA user_version = {JobStore.SCHEMA_VERSION + 1}")
    db.close()
    with pytest.raises(RuntimeError, match="version"):
        JobStore(path)


def test_only_finished_jobs_can_be_deleted() -> None:
    store = JobStore()
    store.add(job("a"))
    assert not store.delete("a") and not store.delete("missing")
    store.update("a", status=JobStatus.COMPLETED, result={"tab": "t"})
    assert store.delete("a")
    assert store.get("a") is None


def test_old_finished_jobs_are_found() -> None:
    store = JobStore()
    store.add(job("done"))
    store.update("done", status=JobStatus.FAILED, error=JobError("x", "y"))
    store.add(job("busy"))
    now = datetime.now(UTC)
    assert store.finished_before(now - timedelta(hours=1)) == []
    assert store.finished_before(now + timedelta(hours=1)) == [store.get("done")]


def test_digest() -> None:
    store = JobStore()
    store.add(job("a"), digest="d1")
    assert store.digest("a") == "d1" and store.digest("missing") is None


def test_a_full_queue_takes_no_more_jobs() -> None:
    store = JobStore()
    store.add(job("a"), max_unfinished=1)
    with pytest.raises(QueueFull):
        store.add(job("b"), max_unfinished=1)
    store.update("a", status=JobStatus.COMPLETED, result={})
    store.add(job("b"), max_unfinished=1)


def test_a_version_1_database_gets_the_profiles_table(tmp_path: Path) -> None:
    path = tmp_path / "jobs.sqlite3"
    first = JobStore(path)
    first.add(job("a"), digest="d1")
    first.close()
    db = sqlite3.connect(path)
    db.execute("DROP TABLE profiles")
    db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()
    again = JobStore(path)
    assert again.get("a") is not None
    again.add_profile("p" * 64, "{}")
    assert again.get_profile("p" * 64) == "{}"
    again.close()
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == JobStore.SCHEMA_VERSION


def test_the_tally_of_corrections_replaces_a_job_s_rows_and_outlives_the_job() -> None:
    store = JobStore()
    store.add(job("a"))
    moved = {"note": 0, "pitch": 64, "from_string": 1, "from_fret": 0, "to_string": 2, "to_fret": 5}
    deleted = {"note": 1, "pitch": 67, "from_string": 1, "from_fret": 3, "to_string": None, "to_fret": None}
    store.set_corrections("a", DEFAULT, [moved, deleted])
    store.set_corrections("a", DEFAULT, [moved])  # saved again: replaced, not added
    assert store.corrections() == [{**moved, "settings": DEFAULT.to_dict()}]

    store.update("a", status=JobStatus.COMPLETED)
    assert store.delete("a")  # the job goes; its corrections stay
    assert len(store.corrections()) == 1
    store.set_corrections("a", DEFAULT, [])
    assert store.corrections() == []


def test_a_failed_tally_change_leaves_the_old_rows() -> None:
    store = JobStore()
    good = {"note": 0, "pitch": 64, "from_string": 1, "from_fret": 0, "to_string": 2, "to_fret": 5}
    store.set_corrections("a", DEFAULT, [good])
    with pytest.raises(KeyError):
        store.set_corrections("a", DEFAULT, [good, {"note": 1}])  # a row without its fields
    assert len(store.corrections()) == 1
