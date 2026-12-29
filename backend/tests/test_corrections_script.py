from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.jobs import JobStore
from app.settings import TabSettings
from scripts.corrections import main, summarise


def row(pitch: int, frm: tuple[int, int], to: tuple[int, int] | None, note: int = 0) -> dict:
    return {"note": note, "pitch": pitch, "from_string": frm[0], "from_fret": frm[1],
            "to_string": to and to[0], "to_fret": to and to[1]}


def test_counts_moves_patterns_and_deletions() -> None:
    rows = [
        {**row(59, (2, 0), (3, 4)), "settings": {"style": "balanced"}},  # open B -> G fret 4
        {**row(59, (2, 0), (3, 4)), "settings": {"style": "balanced"}},
        {**row(64, (2, 5), (1, 0)), "settings": {"style": "lead"}},  # B fret 5 -> open e
        {**row(45, (5, 0), None), "settings": {"style": "balanced"}},  # deleted
    ]
    summary = summarise(rows)
    assert (summary["corrections"], summary["moved"], summary["deleted"]) == (4, 3, 1)
    assert summary["moves"][0] == {"from": "B string, open", "to": "G string, fret 4", "times": 2}
    assert summary["patterns"] == {"open string to fretted": 2, "fretted to open string": 1,
                                   "moved up the neck": 2, "moved down the neck": 1}
    assert summary["frets_moved"] == {-5: 1, 4: 2}
    assert summary["deleted_by_pitch"] == [{"note": "A2", "times": 1}]
    assert summary["by_style"] == {"balanced": 3, "lead": 1}


def test_reads_the_api_s_database(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "jobs.sqlite3"
    store = JobStore(db)
    store.set_corrections("j1", TabSettings(), [row(59, (2, 0), (3, 4)), row(45, (5, 0), None, note=1)])
    store.close()

    assert main(["--db", str(db)]) == 0
    text = capsys.readouterr().out
    assert "2 corrections: 1 moved, 1 deleted." in text
    assert "B string, open -> G string, fret 4" in text and "A2" in text

    assert main(["--db", str(db), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["moved"] == 1


def test_an_empty_tally_and_a_missing_database(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "jobs.sqlite3"
    JobStore(db).close()
    assert main(["--db", str(db)]) == 0
    assert capsys.readouterr().out.strip() == "No corrections saved yet."
    assert main(["--db", str(tmp_path / "missing.sqlite3")]) == 1
    assert "no job database" in capsys.readouterr().err
