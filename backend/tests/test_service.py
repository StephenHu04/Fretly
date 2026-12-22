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


def test_the_chosen_tab_is_unchanged_and_the_alternatives_differ(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tab.fretboard import Fretboard
    from tab.optimizer import STYLES, assign_optimized

    # A phrase that fits several hand positions: G3 A3 B3 C4 D4 E4, twice.
    notes = [NoteEvent(0.5 * i, 0.5 * i + 0.4, pitch, 80) for i, pitch in enumerate([55, 57, 59, 60, 62, 64] * 2)]
    monkeypatch.setattr(service, "preprocess_audio", lambda *_: tmp_path / "x.wav")
    monkeypatch.setattr(service, "transcribe", lambda *_, **__: SimpleNamespace(notes=notes))
    result = make(tmp_path, None)

    direct = assign_optimized(notes, Fretboard(), STYLES["balanced"])
    assert result["notes"] == direct.notes_to_dicts()  # the same tab as make_tab.py's
    assert result["beats"] == [[i] for i in range(len(notes))]
    assert 1 <= len(result["alternatives"]) <= service.ALTERNATIVES
    chosen = [(n["string"], n["fret"]) for n in result["notes"]]
    for other in result["alternatives"]:
        assert set(other) == {"tab", "notes", "beats", "metrics"}
        assert [n["pitch"] for n in other["notes"]] == [n["pitch"] for n in result["notes"]]  # same notes
        moved = sum(a != (n["string"], n["fret"]) for a, n in zip(chosen, other["notes"], strict=True))
        assert moved >= 0.3 * len(notes)  # clearly different (MIN_DIFFERENCE)
