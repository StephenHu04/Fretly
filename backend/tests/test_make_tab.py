from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pretty_midi
import pytest

from pipeline import transcribe as transcribe_module
from scripts.make_tab import main
from tab.fretboard import Fretboard
from tab.string_model import FEATURE_COUNT, Profile, StringModel
from tests.conftest import WriteTone
from tests.test_transcribe import FakePredict

BACKEND = Path(__file__).resolve().parents[1]


def write_midi(path: Path, notes: list[tuple[float, float, int, int]]) -> Path:
    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=25)
    inst.notes = [pretty_midi.Note(vel, pitch, start, end) for start, end, pitch, vel in notes]
    pm.instruments.append(inst)
    pm.write(str(path))
    return path


# A high run the baseline plays by sliding up the e string.
HIGH_RUN = [(i * 0.25, (i + 1) * 0.25, p, 100) for i, p in enumerate([69, 72, 74, 76, 79, 81, 84])]


def test_midi_to_tab(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "riff.mid", [(0.0, 0.5, 64, 100), (0.5, 1.0, 63, 100), (1.0, 1.5, 59, 100)])
    assert main([str(midi)]) == 0
    out = capsys.readouterr().out
    assert "Input: riff.mid (MIDI)" in out
    assert "e|-0-----|\nB|---4-0-|" in out
    assert "Baseline" not in out


def test_both_methods_side_by_side(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "run.mid", HIGH_RUN)
    assert main([str(midi), "--method", "both"]) == 0
    out = capsys.readouterr().out
    assert "Optimized:" in out and "Baseline:" in out
    shifts = next(line for line in out.splitlines() if line.startswith("position shifts"))
    assert shifts.split()[-2:] == ["0", "3"]  # optimized, baseline


def test_json_output(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "run.mid", HIGH_RUN)
    assert main([str(midi), "--method", "both", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["source"]["type"] == "midi"
    assert set(report["results"]) == {"optimized", "baseline"}
    optimized = report["results"]["optimized"]
    assert optimized["metrics"]["position_shifts"] == 0
    assert optimized["tab"].startswith("e|")
    assert {"string", "fret", "pitch", "name"} <= set(optimized["notes"][0])


def test_octave_ghosts_are_removed_and_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "ghost.mid", [(0.0, 0.5, 40, 100), (0.0, 0.5, 52, 45)])
    assert main([str(midi)]) == 0
    out = capsys.readouterr().out
    assert "removed 1 octave ghost" in out and "octave ghost: E3 at 0.00 s" in out

    assert main([str(midi), "--no-ghost-filter", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert "octave_ghost" not in report["removed"]
    assert len(report["results"]["optimized"]["notes"]) == 2


def test_unplayable_notes_are_listed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "low.mid", [(0.0, 0.5, 36, 100), (0.5, 1.0, 40, 100)])
    assert main([str(midi)]) == 0
    out = capsys.readouterr().out
    assert "# unplayable: C2 at 0.00 s" in out


def test_audio_runs_transcription_first(
    write_tone: WriteTone, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(transcribe_module, "_load_predict", lambda: FakePredict())
    clip = write_tone(name="riff.wav")
    assert main([str(clip), "--skip-preprocess", "--out-dir", str(tmp_path / "out"), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["source"]["type"] == "audio"
    assert "transcribe_s" in report["source"]["timings"]
    # FakePredict returns E4 then G4.
    assert [n["name"] for n in report["results"]["optimized"]["notes"]] == ["E4", "G4"]


def test_errors_exit_with_code_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "missing.wav")]) == 1
    assert "error [file_not_found]" in capsys.readouterr().err
    bad = tmp_path / "bad.mid"
    bad.write_bytes(b"not midi")
    assert main([str(bad)]) == 1
    assert "error [unreadable_midi]" in capsys.readouterr().err


def test_max_fret_limits_the_neck(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "high.mid", [(0.0, 0.5, 83, 100), (0.5, 1.0, 84, 100)])  # e string frets 19, 20
    assert main([str(midi), "--max-fret", "19", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)["results"]["optimized"]
    assert [n["fret"] for n in result["notes"]] == [19]
    assert [n["pitch"] for n in result["unplayable"]] == [84]


def test_hints_and_styles(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "riff.mid", [(0.0, 0.5, 64, 100), (0.5, 1.0, 63, 100), (1.0, 1.5, 59, 100)])
    assert main([str(midi), "--pin", "1:B5", "--list-notes"]) == 0
    out = capsys.readouterr().out
    assert "note 1: E4 at 0.00 s" in out and "B|-5" in out
    assert main([str(midi), "--style", "lead", "--start-fret", "7"]) == 0
    assert "Optimized:" in capsys.readouterr().out
    assert main([str(midi), "--pin", "1:B6"]) == 1
    assert "doesn't play note 1 (E4)" in capsys.readouterr().err
    assert main([str(midi), "--start-fret", "0"]) == 1
    capsys.readouterr()
    assert main([str(midi), "--method", "both", "--alternatives", "3", "--json"]) == 0
    assert {"optimized", "option 2", "baseline"} <= set(json.loads(capsys.readouterr().out)["results"])


@pytest.mark.parametrize(
    "extra",
    [["--max-fret", "0"], ["--max-fret", "30"], ["--pin", "1-B5"], ["--pin", "1:H5"], ["--pin", "1:B5", "--pin", "1:G9"], ["--method", "baseline", "--style", "lead"]],
)
def test_bad_options_are_usage_errors(extra: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["riff.mid", *extra])
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    "script",
    ["make_tab.py", "transcribe_audio.py", "inspect_audio.py", "benchmark_pipeline.py", "evaluate.py", "compare_assigners.py",
     "score_guitarset.py", "calibrate.py"],
)
def test_scripts_run_as_commands(script: str) -> None:
    # Run the way a user does, so import problems that pytest's path setup
    # hides (e.g. importing from scripts/ or an uninstalled package) show up.
    result = subprocess.run(
        [sys.executable, f"scripts/{script}", "--help"], cwd=BACKEND, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_profile_needs_audio_and_the_optimizer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "riff.mid", HIGH_RUN)
    profile = tmp_path / "profile.json"
    n = FEATURE_COUNT - 1
    model = StringModel(np.zeros(n + 1), np.ones(n + 1), np.zeros((6, 2, n)), np.eye(n))
    Profile(model, Fretboard().tuning, {}).save(profile)
    with pytest.raises(SystemExit):
        main([str(midi), "--profile", str(profile), "--method", "baseline"])
    assert "need the optimizer" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([str(midi), "--profile", str(profile)])
    assert "--profile needs audio" in capsys.readouterr().err


def test_unreadable_profile_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "riff.mid", HIGH_RUN)
    with pytest.raises(SystemExit):
        main([str(midi), "--profile", str(tmp_path / "missing.json")])
    assert "can't read profile" in capsys.readouterr().err


def test_chords_option_places_a_chord_on_distinct_strings(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    e_major = [(0.0, 1.0, p, 90 - 10 * (p == 52)) for p in (40, 47, 52, 56, 59, 64)]
    midi = write_midi(tmp_path / "e.mid", e_major)
    assert main([str(midi), "--chords"]) == 0
    assert "e|-0-|\nB|-0-|\nG|-1-|\nD|-2-|\nA|-2-|\nE|-0-|" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([str(midi), "--chords", "--alternatives", "2"])
    assert "doesn't work with" in capsys.readouterr().err


def test_chords_option_measures_a_chord_as_one_event(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    e_major = [(0.0, 1.0, p, 90) for p in (40, 47, 52, 56, 59, 64)]
    midi = write_midi(tmp_path / "e.mid", e_major)
    assert main([str(midi), "--chords", "--json"]) == 0
    metrics = json.loads(capsys.readouterr().out)["results"]["optimized"]["metrics"]
    assert (metrics["notes"], metrics["string_changes"], metrics["fret_travel"]) == (6, 0, 0)


def test_chords_turn_off_the_single_note_filters() -> None:
    import argparse

    from tab.cli import FILTERS, enabled_filters

    args = argparse.Namespace(split_filter=False, **{flag[2:].replace("-", "_"): False for flag, _ in FILTERS.values()})
    assert enabled_filters(args, chords=True) == {
        "octave_ghosts": False, "ringing_open_strings": True, "low_thumps": False,
        "shared_onsets": False, "quiet_blips": False, "split_notes": False,
    }
    assert enabled_filters(args) == dict.fromkeys(FILTERS, True) | {"split_notes": False}
    args.split_filter = True
    assert enabled_filters(args, chords=True)["split_notes"]
    assert not enabled_filters(args, audio=False)["split_notes"]


def test_midi_out_writes_the_api_s_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import io

    import mido

    midi = write_midi(tmp_path / "in.mid", [(0.0, 0.5, 64, 80), (0.5, 1.0, 59, 80)])  # E4, B3
    out = tmp_path / "tab.mid"
    assert main([str(midi), "--midi-out", str(out)]) == 0
    assert f"MIDI written to {out}" in capsys.readouterr().out
    played = [(m.channel, m.note) for m in mido.MidiFile(file=io.BytesIO(out.read_bytes()))
              if m.type == "note_on" and m.velocity > 0]
    assert played == [(0, 64), (1, 59)]  # open high e, then open B: one channel per string

    assert main([str(midi), "--method", "baseline", "--json", "--midi-out", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["source"]["midi_out"] == str(out)


def test_midi_out_reports_a_file_it_cannot_write(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    midi = write_midi(tmp_path / "in.mid", [(0.0, 0.5, 64, 80)])
    assert main([str(midi), "--midi-out", str(tmp_path)]) == 1  # a folder, not a file
    assert "error [midi_out]" in capsys.readouterr().err
