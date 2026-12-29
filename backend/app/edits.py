"""A player's corrections to a finished tab (decision 041).

The player gives one position per note of the result, in the result's order:
another string and fret, or none to delete a stray note. Every position is
checked against the job's fretboard and the note's pitch, then the tab text,
columns and metrics are made again from the corrected notes, the same way as
for the original tab.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.settings import TabSettings
from pipeline.midi_parser import NoteEvent
from tab.assign import Assignment, TabNote
from tab.fretboard import Fretboard, Position
from tab.metrics import measure
from tab.render import beats, render_tab


class EditError(ValueError):
    """The corrections don't fit the tab. The message is safe to show."""


def note_from_dict(data: dict[str, Any]) -> NoteEvent:
    """A note as the API stores it (``NoteEvent.to_dict``, maybe with a string and fret), back as a NoteEvent."""
    return NoteEvent(float(data["start_s"]), float(data["end_s"]), int(data["pitch"]), int(data["velocity"]))


def _position(value: Any, index: int, note: NoteEvent, fretboard: Fretboard) -> Position | None:
    if value is None:
        return None  # deleted
    if not isinstance(value, dict) or set(value) != {"string", "fret"}:
        raise EditError(f"Note {index + 1}: a position is a string and a fret, or null to delete the note.")
    string, fret = value["string"], value["fret"]
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (string, fret)):
        raise EditError(f"Note {index + 1}: the string and fret must be whole numbers.")
    if not 1 <= string <= len(fretboard.tuning):
        raise EditError(f"Note {index + 1}: there's no string {string}.")
    if not 0 <= fret <= fretboard.max_fret:
        raise EditError(f"Note {index + 1}: fret {fret} isn't on this guitar (frets 0-{fretboard.max_fret}).")
    position = Position(string, fret)
    if fretboard.pitch_at(position) != note.pitch:
        raise EditError(f"Note {index + 1} ({note.name}) can't be played on string {string}, fret {fret}.")
    return position


def edited_version(result: dict[str, Any], positions: Any, settings: TabSettings) -> dict[str, Any]:
    """The corrected tab, for ``result["edited"]``. Raises EditError if a position doesn't fit."""
    notes = [note_from_dict(n) for n in result["notes"]]
    if not isinstance(positions, list) or len(positions) != len(notes):
        raise EditError(f"Give one position per note: this tab has {len(notes)}.")
    fretboard = Fretboard(max_fret=settings.max_fret)
    placed = [
        TabNote(note, position)
        for i, (note, value) in enumerate(zip(notes, positions, strict=True))
        if (position := _position(value, i, note, fretboard)) is not None
    ]
    unplayable = [note_from_dict(n) for n in result.get("unplayable", [])]
    assignment = Assignment(placed, unplayable)
    return {
        "tab": render_tab(assignment, fretboard),
        "notes": assignment.notes_to_dicts(),
        "beats": beats(assignment),
        "metrics": measure(assignment, chords=settings.chords).to_dict(),
        # The corrections as given, in the original notes' order, so they can be changed again.
        "positions": positions,
        "edited_at": datetime.now(UTC).isoformat(),
    }


def corrections(result: dict[str, Any], positions: list[Any]) -> list[dict[str, Any]]:
    """The notes the player changed, for the tally of corrections (decision 045).

    Only what was played and where: the note's place in the tab, its pitch,
    Fretly's string and fret, and the player's (None for both if deleted).
    Call it after ``edited_version`` has checked the positions.
    """
    changed = []
    for index, (note, value) in enumerate(zip(result["notes"], positions, strict=True)):
        to = (None, None) if value is None else (value["string"], value["fret"])
        if to != (note["string"], note["fret"]):
            changed.append({"note": index, "pitch": note["pitch"], "from_string": note["string"],
                            "from_fret": note["fret"], "to_string": to[0], "to_fret": to[1]})
    return changed
