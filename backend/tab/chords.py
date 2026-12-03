"""Chords: notes that start together, and the shapes that can play them (milestone 3.9).

A shape gives every note of a chord its own string, with the fretted notes
inside one hand window (fewer than ``HAND_SPAN_FRETS`` frets apart; open
strings don't count). The optimizer then chooses between shapes the same way
it chooses between positions for single notes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from itertools import combinations, product

from pipeline.midi_parser import NoteEvent
from tab.fretboard import Fretboard, Position
from tab.metrics import HAND_SPAN_FRETS
from tab.render import SAME_COLUMN_S

Shape = tuple[Position, ...]  # one position per note, in the chord's note order

# A note starting this soon after the previous one joins its chord; the same
# rule puts them in one column of the tab. Chosen on GuitarSet players 00-03
# (decision 026): a strum's notes are usually under 30 ms apart, though the
# whole strum often takes longer.
CHORD_WINDOW_S = SAME_COLUMN_S
MAX_CHORD_NOTES = 6  # one per string; a longer chain is a fast run, not a chord


def group_onsets(
    notes: Iterable[NoteEvent], window_s: float = CHORD_WINDOW_S, max_notes: int = MAX_CHORD_NOTES
) -> list[list[NoteEvent]]:
    """Notes in time order, chained into chords while each starts within ``window_s`` of the last."""
    groups: list[list[NoteEvent]] = []
    for note in sorted(notes):
        if groups and len(groups[-1]) < max_notes and note.start_s - groups[-1][-1].start_s <= window_s:
            groups[-1].append(note)
        else:
            groups.append([note])
    return groups


def anchor(shape: Shape) -> Position:
    """Where the hand is measured from: the lowest fretted note (the bass one on a
    tie), or the bass note when every string is open. A single note is its own anchor."""
    fretted = [p for p in shape if not p.is_open]
    if fretted:
        return min(fretted, key=lambda p: (p.fret, -p.string))
    return max(shape, key=lambda p: p.string)


def is_playable_shape(shape: Shape, max_span: int = HAND_SPAN_FRETS) -> bool:
    strings = [p.string for p in shape]
    frets = [p.fret for p in shape if not p.is_open]
    return len(set(strings)) == len(strings) and (not frets or max(frets) - min(frets) < max_span)


def chord_shapes(pitches: Sequence[int], fretboard: Fretboard, max_span: int = HAND_SPAN_FRETS) -> list[Shape]:
    """Every playable shape for ``pitches``, in a fixed order (empty if there is none).

    For one pitch this is its candidates, lowest fret first, as the optimizer
    has always used them.
    """
    options = [fretboard.candidates(p) for p in pitches]
    return [s for s in product(*options) if is_playable_shape(s, max_span)]


def playable_part(chord: Sequence[NoteEvent], fretboard: Fretboard) -> tuple[list[NoteEvent], list[NoteEvent]]:
    """The largest part of ``chord`` that one shape can play, and the notes left over.

    Among equally large parts the loudest wins, then the earliest notes. A
    chord that fits whole comes back unchanged.
    """
    for size in range(len(chord), 0, -1):
        parts = [list(c) for c in combinations(chord, size) if chord_shapes([n.pitch for n in c], fretboard)]
        if parts:
            best = max(parts, key=lambda part: sum(n.velocity for n in part))
            return best, [n for n in chord if n not in best]
    return [], list(chord)
