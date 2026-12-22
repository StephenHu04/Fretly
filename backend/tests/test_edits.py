from __future__ import annotations

from typing import Any

import pytest

from app.edits import EditError, edited_version
from app.settings import TabSettings

E4 = {"start_s": 0.0, "end_s": 0.5, "pitch": 64, "velocity": 80, "name": "E4", "string": 1, "fret": 0}
G4 = {"start_s": 0.5, "end_s": 1.0, "pitch": 67, "velocity": 80, "name": "G4", "string": 1, "fret": 3}
B4 = {"start_s": 0.5, "end_s": 1.0, "pitch": 71, "velocity": 80, "name": "B4", "string": 1, "fret": 7}
RESULT: dict[str, Any] = {"notes": [E4, G4], "unplayable": []}


def test_moves_a_note_and_remakes_the_tab() -> None:
    edited = edited_version(RESULT, [{"string": 2, "fret": 5}, None], TabSettings())
    assert [(n["string"], n["fret"]) for n in edited["notes"]] == [(2, 5)]  # E4 moved, G4 deleted
    assert edited["tab"].splitlines()[1] == "B|-5-|"
    assert edited["beats"] == [[0]]
    assert edited["positions"] == [{"string": 2, "fret": 5}, None]
    assert edited["metrics"]["notes"] == 1
    assert edited["edited_at"]


def test_notes_together_still_share_a_column() -> None:
    chord = {**G4, "start_s": 0.0}
    edited = edited_version({"notes": [E4, chord]}, [{"string": 1, "fret": 0}, {"string": 2, "fret": 8}], TabSettings())
    assert edited["beats"] == [[0, 1]]


def test_unplayable_notes_are_still_listed() -> None:
    low = {"start_s": 2.0, "end_s": 2.5, "pitch": 30, "velocity": 80, "name": "F#1"}
    edited = edited_version({"notes": [E4], "unplayable": [low]}, [{"string": 1, "fret": 0}], TabSettings())
    assert "# unplayable: F#1" in edited["tab"]


@pytest.mark.parametrize(("positions", "says"), [
    ([{"string": 1, "fret": 0}], "one position per note: this tab has 2"),
    ("all of them", "one position per note"),
    ([{"string": 1, "fret": 0}, {"string": 2, "fret": 7}], r"Note 2 \(G4\) can't be played on string 2, fret 7"),
    ([{"string": 7, "fret": 0}, None], "Note 1: there's no string 7"),
    ([{"string": 1, "fret": 0}, {"string": 1, "fret": 25}], "fret 25 isn't on this guitar"),
    ([{"string": 1}, None], "a position is a string and a fret"),
    ([{"string": 1, "fret": 0, "extra": 1}, None], "a position is a string and a fret"),
    (["1:0", None], "a position is a string and a fret"),
    ([{"string": True, "fret": 0}, None], "whole numbers"),
    ([{"string": 1.0, "fret": 0}, None], "whole numbers"),
])
def test_refuses_positions_that_do_not_fit(positions: Any, says: str) -> None:
    with pytest.raises(EditError, match=says):
        edited_version(RESULT, positions, TabSettings())


def test_the_jobs_fretboard_limits_the_frets() -> None:
    with pytest.raises(EditError, match="frets 0-5"):
        edited_version({"notes": [B4]}, [{"string": 1, "fret": 7}], TabSettings(max_fret=5))
