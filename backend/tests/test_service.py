"""app/service.py's own failures: the steps a sound profile adds."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import soundfile as sf

from app import service
from app.jobs import JobStatus
from pipeline.errors import PipelineError
from pipeline.midi_parser import NoteEvent
from tab.string_model import SAMPLE_RATE

NOTE = NoteEvent(0.1, 0.6, 64, 80)


class MismatchedProfile:
    def string_probabilities(self, *_: Any) -> None:
        raise ValueError("tuning differs")


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Preprocessing returns ``converted``, whatever it holds; the model hears one E4."""
    converted = tmp_path / "converted.wav"
    monkeypatch.setattr(service, "preprocess_audio", lambda *_: converted)
    monkeypatch.setattr(service, "transcribe", lambda *_, **__: SimpleNamespace(notes=[NOTE]))
    return converted


def make(tmp_path: Path, profile: Any) -> dict[str, Any]:
    stages: list[JobStatus] = []
    return service.make_tab(tmp_path / "in.wav", tmp_path, stages.append, predict_fn=None, profile=profile)


def test_unreadable_converted_audio_is_a_pipeline_error(tmp_path: Path, pipeline: Path) -> None:
    pipeline.write_bytes(b"not a wav")
    with pytest.raises(PipelineError) as error:
        make(tmp_path, MismatchedProfile())
    assert error.value.code == "unreadable_audio"


def test_a_profile_for_another_tuning_is_a_pipeline_error(tmp_path: Path, pipeline: Path) -> None:
    sf.write(pipeline, np.zeros(SAMPLE_RATE, dtype=np.float32), SAMPLE_RATE)
    with pytest.raises(PipelineError) as error:
        make(tmp_path, MismatchedProfile())
    assert error.value.code == "profile_mismatch"


def test_without_a_profile_the_audio_is_not_read(tmp_path: Path, pipeline: Path) -> None:
    pipeline.write_bytes(b"never read")
    result = make(tmp_path, None)
    assert [n["pitch"] for n in result["notes"]] == [64]
