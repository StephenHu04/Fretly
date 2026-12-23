from __future__ import annotations

import io

import mido

from pipeline.midi_parser import NoteEvent
from tab.assign import Assignment, TabNote
from tab.export import NYLON_GUITAR, tab_midi
from tab.fretboard import Fretboard, Position

BOARD = Fretboard(max_fret=19)


def placed(start: float, end: float, string: int, fret: int, velocity: int = 80) -> TabNote:
    position = Position(string, fret)
    return TabNote(NoteEvent(start, end, BOARD.pitch_at(position), velocity), position)


def notes_by_channel(data: bytes) -> dict[int, list[tuple[int, float]]]:
    """(pitch, start in seconds) of each note, by channel, read back with mido."""
    found: dict[int, list[tuple[int, float]]] = {}
    seconds = 0.0
    for message in mido.MidiFile(file=io.BytesIO(data)):  # merged tracks, times in seconds
        seconds += message.time
        if message.type == "note_on" and message.velocity > 0:
            found.setdefault(message.channel, []).append((message.note, round(seconds, 3)))
    return found


def test_each_string_has_its_own_channel_and_notes_keep_their_times() -> None:
    assignment = Assignment([
        placed(0.0, 0.5, 1, 0),   # E4 on the high e string
        placed(0.5, 1.0, 2, 5),   # E4 again, on the B string
        placed(1.25, 2.0, 6, 3),  # G2 on the low E string
    ], [])
    assert notes_by_channel(tab_midi(assignment, BOARD)) == {0: [(64, 0.0)], 1: [(64, 0.5)], 5: [(43, 1.25)]}


def test_all_six_strings_are_named_and_use_the_nylon_guitar_sound() -> None:
    midi = mido.MidiFile(file=io.BytesIO(tab_midi(Assignment([placed(0.0, 0.5, 3, 2)], []), BOARD)))
    names = [m.name for track in midi.tracks for m in track if m.type == "track_name"]
    assert names == ["String 1 (e)", "String 2 (B)", "String 3 (G)", "String 4 (D)", "String 5 (A)", "String 6 (E)"]
    programs = {m.program for track in midi.tracks for m in track if m.type == "program_change"}
    assert programs == {NYLON_GUITAR}


def test_odd_lengths_and_velocities_are_kept_valid() -> None:
    zero_length = placed(1.0, 1.0, 1, 0, velocity=0)
    data = tab_midi(Assignment([zero_length], []), BOARD)
    assert notes_by_channel(data) == {0: [(64, 1.0)]}  # still a note, at a velocity MIDI allows


def test_an_empty_tab_is_still_a_file() -> None:
    assert notes_by_channel(tab_midi(Assignment([], []), BOARD)) == {}
