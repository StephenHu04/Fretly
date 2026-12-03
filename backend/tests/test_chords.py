from __future__ import annotations

import pytest

from pipeline.midi_parser import NoteEvent
from tab.assign import Assignment
from tab.chords import anchor, chord_shapes, group_onsets, is_playable_shape, playable_part
from tab.fretboard import Fretboard, Position
from tab.optimizer import _shape_step, _step, assign_optimized
from tab.phrases import PHRASES
from tab.render import render_tab

BOARD = Fretboard()


def chord(start: float, pitches: list[int], spread_s: float = 0.005, velocity: int = 80) -> list[NoteEvent]:
    """A strummed chord: low to high, each note a few ms after the last."""
    return [NoteEvent(start + i * spread_s, start + 1.0, p, velocity) for i, p in enumerate(pitches)]


def frets(assignment: Assignment) -> dict[int, int]:
    return {t.position.string: t.position.fret for t in assignment.notes}


E_MAJOR = [40, 47, 52, 56, 59, 64]  # E2 B2 E3 G#3 B3 E4
F_BARRE = [41, 48, 53, 57, 60, 65]  # F2 C3 F3 A3 C4 F4


def test_notes_starting_together_are_grouped() -> None:
    notes = chord(0.0, [40, 47, 52]) + [NoteEvent(0.5, 1.0, 55, 80)] + chord(1.0, [45, 52])
    assert [len(g) for g in group_onsets(notes)] == [3, 1, 2]
    # Chained note to note, so a slow strum stays one chord...
    slow = chord(0.0, [40, 47, 52, 56], spread_s=0.02)
    assert [len(g) for g in group_onsets(slow)] == [4]
    # ...but notes 40 ms apart are a run, and a chord holds at most six notes.
    assert [len(g) for g in group_onsets(chord(0.0, [40, 47, 52], spread_s=0.04))] == [1, 1, 1]
    assert [len(g) for g in group_onsets(chord(0.0, list(range(40, 48)), spread_s=0.01))] == [6, 2]


def test_open_e_major() -> None:
    a = assign_optimized(chord(0.0, E_MAJOR), BOARD, chords=True)
    assert frets(a) == {6: 0, 5: 2, 4: 2, 3: 1, 2: 0, 1: 0}
    assert a.unplayable == []
    assert "e|-0-|\nB|-0-|\nG|-1-|\nD|-2-|\nA|-2-|\nE|-0-|" in render_tab(a, BOARD)


def test_barre_shape() -> None:
    a = assign_optimized(chord(0.0, F_BARRE), BOARD, chords=True)
    assert frets(a) == {6: 1, 5: 3, 4: 3, 3: 2, 2: 1, 1: 1}


def test_unplayable_cluster_is_reported_and_the_rest_kept() -> None:
    # E2 and F2 both need the low E string, so one shape can't hold both.
    notes = [NoteEvent(0.0, 1.0, 40, 60), NoteEvent(0.0, 1.0, 41, 90), NoteEvent(0.0, 1.0, 52, 80)]
    a = assign_optimized(notes, BOARD, chords=True)
    assert [t.note.pitch for t in a.notes] == [41, 52]  # the louder of the two is kept
    assert [n.pitch for n in a.unplayable] == [40]
    assert "# unplayable: E2" in render_tab(a, BOARD)


def test_chord_followed_by_a_single_note_stays_in_position() -> None:
    # A minor as a barre at fret 5, then B3. Alone, B3 is the open B string;
    # after the chord the hand is at fret 5, so it's fretted there (G string, 4).
    b3 = NoteEvent(1.2, 1.6, 59, 80)
    assert assign_optimized([b3], BOARD).notes[0].position == Position(2, 0)
    a = assign_optimized(chord(0.0, [45, 52, 57, 60, 64, 69]) + [b3], BOARD, chords=True)
    assert frets(Assignment(a.notes[:6], [])) == {6: 5, 5: 7, 4: 7, 3: 5, 2: 5, 1: 5}
    assert a.notes[-1].position == Position(3, 4)


def test_without_chords_mode_two_notes_can_share_a_string() -> None:
    # Why chord mode exists: placed one by one, A2 and E3 both take the A string.
    a = assign_optimized(chord(0.0, [45, 52, 57, 60, 64, 69]), BOARD)
    strings = [t.position.string for t in a.notes]
    assert len(set(strings)) < len(strings)


def test_without_chords_mode_nothing_changes() -> None:
    notes = chord(0.0, E_MAJOR)
    assert assign_optimized(notes, BOARD) == assign_optimized(notes, BOARD, chords=False)
    for phrase in PHRASES:
        assert assign_optimized(phrase.notes(), BOARD, chords=True) == assign_optimized(phrase.notes(), BOARD)


def test_single_note_shape_step_is_the_note_step() -> None:
    from tab.optimizer import OptimizerSettings, _Hand

    settings = OptimizerSettings()
    for hand in (None, _Hand(5, 7, 6), _Hand(1, 1, 1)):
        for pos in (Position(3, 0), Position(2, 6), Position(4, 12)):
            assert _shape_step(Position(1, 5), hand, (pos,), settings, 0.3) == _step(Position(1, 5), hand, pos, settings, 0.3)


def test_shapes_use_distinct_strings_within_a_hand_span() -> None:
    for shape in chord_shapes(E_MAJOR, BOARD):
        assert is_playable_shape(shape)
        assert [BOARD.pitch_at(p) for p in shape] == E_MAJOR
    assert not is_playable_shape((Position(1, 1), Position(1, 3)))
    assert not is_playable_shape((Position(1, 1), Position(2, 5)))  # 5 frets apart
    assert is_playable_shape((Position(1, 0), Position(2, 9)))  # open strings don't count
    assert chord_shapes([60], BOARD) == [(p,) for p in BOARD.candidates(60)]


def test_anchor_is_the_lowest_fretted_note() -> None:
    assert anchor((Position(1, 0), Position(3, 2), Position(4, 2))) == Position(4, 2)
    assert anchor((Position(1, 0), Position(2, 0))) == Position(2, 0)


def test_playable_part_keeps_the_loudest_fit() -> None:
    a, b, c = NoteEvent(0, 1, 40, 50), NoteEvent(0, 1, 41, 70), NoteEvent(0, 1, 30, 99)  # c is below the guitar
    assert playable_part([a, b, c], BOARD) == ([b], [a, c])
    assert playable_part([a], BOARD) == ([a], [])


def test_pins_work_inside_a_chord() -> None:
    notes = chord(0.0, [45, 52, 57])  # A2 E3 A3
    pinned = assign_optimized(notes, BOARD, chords=True, pins={1: Position(5, 7)})
    assert pinned.notes[1].position == Position(5, 7)
    assert pinned.notes[0].position == Position(6, 5)  # A2 moves off the A string
    with pytest.raises(ValueError, match="together"):
        assign_optimized(notes, BOARD, chords=True, pins={0: Position(5, 0), 1: Position(5, 7)})
