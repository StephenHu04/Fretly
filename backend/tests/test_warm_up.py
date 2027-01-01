"""app/warm_up.py: the image's build runs a job to fill Numba's cache; cold starts copy it."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

from app import warm_up


def test_the_warm_up_runs_one_whole_job_on_a_tone() -> None:
    seen: dict[str, Any] = {}

    def make(audio: Path, work: Path, on_stage: Any, predict_fn: Any) -> dict[str, Any]:
        with wave.open(str(audio)) as tone:
            seen.update(rate=tone.getframerate(), seconds=tone.getnframes() / tone.getframerate())
        seen.update(work=work.is_dir(), predict=predict_fn)
        return {"notes": [{"pitch": 57}]}

    assert warm_up.warm_up(make, lambda: "model") == {"notes": [{"pitch": 57}]}
    assert seen == {"rate": 22050, "seconds": 1.5, "work": True, "predict": "model"}


def test_the_cache_is_copied_once_and_only_when_there_is_one(tmp_path: Path, monkeypatch: Any) -> None:
    seed, target = tmp_path / "seed", tmp_path / "tmp" / "numba"
    assert not warm_up.seed_numba_cache(str(seed), str(target))  # no cache in the image
    (seed / "librosa").mkdir(parents=True)
    (seed / "librosa" / "f.nbi").write_bytes(b"index")
    monkeypatch.setenv("FRETLY_NUMBA_SEED", str(seed))
    monkeypatch.setenv("NUMBA_CACHE_DIR", str(target))
    assert warm_up.seed_numba_cache()
    assert (target / "librosa" / "f.nbi").read_bytes() == b"index"
    assert not warm_up.seed_numba_cache()  # already there: a warm copy keeps what it has
    monkeypatch.delenv("NUMBA_CACHE_DIR")
    assert not warm_up.seed_numba_cache()  # not on Lambda
