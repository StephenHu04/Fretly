from __future__ import annotations

from pathlib import Path

import pytest

from pipeline import transcribe as transcribe_module
from pipeline.run import transcribe_file
from pipeline.transcribe import TranscriptionSettings
from tests.conftest import WriteTone
from tests.test_transcribe import FakePredict


class CountingPredict(FakePredict):
    calls = 0

    def __call__(self, audio_path: Path, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        return super().__call__(audio_path, **kwargs)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> CountingPredict:
    fake = CountingPredict()
    monkeypatch.setattr(transcribe_module, "_load_predict", lambda: fake)
    return fake


def test_cached_notes_are_reused_and_identical(write_tone: WriteTone, tmp_path: Path, model: CountingPredict) -> None:
    src, out = write_tone(name="clip.wav"), tmp_path / "out"
    _, first, timings = transcribe_file(src, out, skip_preprocess=True, cache=True)
    _, again, cached = transcribe_file(src, out, skip_preprocess=True, cache=True)
    assert model.calls == 1
    assert again.notes == first.notes and again.midi_path == first.midi_path
    assert "transcribe_s" in timings and "cached_s" in cached


def test_no_cache_by_default(write_tone: WriteTone, tmp_path: Path, model: CountingPredict) -> None:
    src, out = write_tone(name="clip.wav"), tmp_path / "out"
    transcribe_file(src, out, skip_preprocess=True)
    transcribe_file(src, out, skip_preprocess=True)
    transcribe_file(src, out, skip_preprocess=True, cache=True)  # nothing saved yet
    assert model.calls == 3


def test_changed_audio_settings_or_missing_files_run_the_model_again(
    write_tone: WriteTone, tmp_path: Path, model: CountingPredict
) -> None:
    src, out = write_tone(name="clip.wav"), tmp_path / "out"
    transcribe_file(src, out, skip_preprocess=True, cache=True)
    transcribe_file(src, out, TranscriptionSettings(onset_threshold=0.6), skip_preprocess=True, cache=True)
    assert model.calls == 2
    write_tone(name="clip.wav", duration_s=1.5)  # same name, different audio
    transcribe_file(src, out, TranscriptionSettings(onset_threshold=0.6), skip_preprocess=True, cache=True)
    assert model.calls == 3
    (out / "clip.mid").unlink()
    transcribe_file(src, out, TranscriptionSettings(onset_threshold=0.6), skip_preprocess=True, cache=True)
    assert model.calls == 4


def test_a_damaged_cache_file_is_ignored(write_tone: WriteTone, tmp_path: Path, model: CountingPredict) -> None:
    src, out = write_tone(name="clip.wav"), tmp_path / "out"
    transcribe_file(src, out, skip_preprocess=True, cache=True)
    (out / "clip.notes.json").write_text("{not json", encoding="utf-8")
    transcribe_file(src, out, skip_preprocess=True, cache=True)
    assert model.calls == 2
