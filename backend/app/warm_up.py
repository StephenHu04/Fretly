"""Compile the pipeline's Numba code while the Lambda image is built (decision 046).

librosa and resampy compile parts of themselves with Numba the first time
they run, which made the first job on each new copy of the function take
about 23 s on Lambda. Numba can keep what it compiled in a cache, but Lambda
may write only to ``/tmp``, which starts empty. So the image's build runs one
job on a generated tone with the cache in the image:

    NUMBA_CACHE_DIR=/var/task/numba-cache python -m app.warm_up

and ``seed_numba_cache`` copies it to ``/tmp`` at each cold start. Numba
reads only a cache it can also write to, so a copy is needed. With
``NUMBA_CPU_NAME=generic`` at build and at run time, the cache doesn't
depend on which processor built it.
"""

from __future__ import annotations

import math
import os
import shutil
import struct
import tempfile
import wave
from pathlib import Path

from app.jobs import JobStatus
from app.service import make_tab
from pipeline.transcribe import load_model_predict


def write_tone(path: Path, seconds: float = 1.5, rate: int = 22050, freq: float = 220.0) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
                                 for i in range(int(seconds * rate))))
    return path


def warm_up(make: object = make_tab, load: object = load_model_predict) -> dict[str, object]:
    """One whole job, as the function runs it, so everything it compiles is cached."""
    with tempfile.TemporaryDirectory() as folder:
        audio = write_tone(Path(folder) / "tone.wav")
        work = Path(folder) / "work"
        work.mkdir()
        stages: list[JobStatus] = []
        result = make(audio, work, stages.append, predict_fn=load())  # type: ignore[operator]
    return result  # type: ignore[no-any-return]


def seed_numba_cache(seed: str | None = None, target: str | None = None) -> bool:
    """Copy the image's Numba cache to where Numba can use it. True if copied."""
    seed = seed if seed is not None else os.environ.get("FRETLY_NUMBA_SEED", "")
    target = target if target is not None else os.environ.get("NUMBA_CACHE_DIR", "")
    if not seed or not target or not Path(seed).is_dir() or Path(target).exists():
        return False
    shutil.copytree(seed, target)
    return True


if __name__ == "__main__":
    notes = warm_up()["notes"]
    print(f"warm-up job: {len(notes)} note(s); Numba's cache is in {os.environ.get('NUMBA_CACHE_DIR')}")
