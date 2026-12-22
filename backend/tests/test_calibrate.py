"""scripts/calibrate.py end to end, with the model replaced by the notes each recording holds."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import soundfile as sf

from pipeline.errors import PipelineError
from pipeline.midi_parser import NoteEvent
from scripts import calibrate
from tab.string_model import SAMPLE_RATE, Profile
from tests.test_string_model import BOARD, recording

FRETS = 5  # fewer than the default 12, to keep the test quick


@pytest.fixture
def calibration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Six string recordings in ``folder``; their converted audio where the script expects it."""
    folder, out_dir = tmp_path / "calibration", tmp_path / "out"
    folder.mkdir()
    out_dir.mkdir()
    notes: dict[str, list[NoteEvent]] = {}
    for string, stem in enumerate(calibrate.STRING_FILES, start=1):
        samples, events = recording([(BOARD.open_pitch(string) + f, string) for f in range(FRETS + 1)])
        (folder / f"{stem}.wav").write_bytes(b"stands in for the phone recording")
        sf.write(out_dir / f"{stem}.22k.wav", samples, SAMPLE_RATE)
        notes[stem] = events

    def transcribe_file(audio: Path, out: Path, cache: bool) -> tuple[None, SimpleNamespace, None]:
        return None, SimpleNamespace(notes=notes[audio.stem]), None

    monkeypatch.setattr(calibrate, "transcribe_file", transcribe_file)
    return {"folder": folder, "out_dir": out_dir, "notes": notes,
            "args": [str(folder), "--out-dir", str(out_dir), "--frets", str(FRETS), "--max-fret", "19"]}


def test_writes_a_profile_that_reads_back(calibration: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    assert calibrate.main(calibration["args"]) == 0
    out = capsys.readouterr().out
    assert "Told strings apart on frets it hadn't seen" in out
    profile = Profile.load(calibration["folder"] / "profile.json")
    assert profile.tuning == BOARD.tuning
    info = json.loads((calibration["folder"] / "profile.json").read_text())["info"]
    assert info["notes"] == 6 * (FRETS + 1) and info["frets"] == FRETS
    assert set(info["per_string_accuracy"]) == {"e", "B", "G", "D", "A", "lowE"}
    assert info["warnings"] == []


def test_out_chooses_where_the_profile_goes(calibration: dict[str, Any], tmp_path: Path) -> None:
    target = tmp_path / "mine.json"
    assert calibrate.main([*calibration["args"], "--out", str(target)]) == 0
    assert target.is_file() and not (calibration["folder"] / "profile.json").exists()


def test_a_missing_fret_is_a_warning(calibration: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    calibration["notes"]["string_G"].pop(3)  # fret 3 on the G string wasn't heard
    assert calibrate.main(calibration["args"]) == 0
    assert "warning: G: no note heard at fret 3" in capsys.readouterr().out


def test_a_missing_recording_stops_it(calibration: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    (calibration["folder"] / "string_D.wav").unlink()
    assert calibrate.main(calibration["args"]) == 1
    assert "no string_D recording" in capsys.readouterr().err


def test_an_unreadable_recording_stops_it(
    calibration: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise PipelineError("unreadable_audio", "Couldn't read it.")

    monkeypatch.setattr(calibrate, "transcribe_file", broken)
    assert calibrate.main(calibration["args"]) == 1
    assert "error [unreadable_audio] in string_e.wav" in capsys.readouterr().err


def test_too_few_notes_to_fit_stops_it(calibration: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    calibration["notes"]["string_A"].clear()  # nothing heard on one string
    assert calibrate.main(calibration["args"]) == 1
    assert capsys.readouterr().err.startswith("error:")
    assert not (calibration["folder"] / "profile.json").exists()


def test_frets_must_fit_the_guitar(calibration: dict[str, Any]) -> None:
    with pytest.raises(SystemExit):
        calibrate.main([str(calibration["folder"]), "--frets", "20", "--max-fret", "19"])

