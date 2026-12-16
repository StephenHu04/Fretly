"""Playability metrics for an assignment, used to compare assigners.

Open strings don't need the fretting hand, so they're ignored for shifts,
stretch and fret travel (but still count as string changes).

With ``chords``, notes starting together (``tab.chords.group_onsets``) count
as one event, measured the way the optimizer costs them: the chord's fretted
notes join the hand window at once, and travel and string changes run between
the chords' anchors (lowest fretted note). Without chords nothing is grouped,
so single-note results are as before.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import pairwise

from tab.assign import Assignment, TabNote

# A hand in one position covers four frets, one per finger.
HAND_SPAN_FRETS = 4
# Consecutive notes closer than this are played without time to move the hand.
STRETCH_WINDOW_S = 0.25


@dataclass(frozen=True)
class PlayabilityMetrics:
    notes: int
    unplayable: int
    position_shifts: int
    shifts_per_minute: float
    max_stretch: int
    fret_travel: int
    string_changes: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _events(notes: list[TabNote], chords: bool) -> list[tuple[list[TabNote], TabNote]]:
    """Each event's notes and its anchor: one note per event without chords."""
    if not chords:
        return [([n], n) for n in notes]
    # Imported here: tab.chords imports HAND_SPAN_FRETS from this module.
    from tab.chords import anchor, group_onsets

    by_note = {id(n.note): n for n in notes}
    events = []
    for group in group_onsets([n.note for n in notes]):
        event = [by_note[id(note)] for note in group]
        positions = [n.position for n in event]
        events.append((event, event[positions.index(anchor(tuple(positions)))]))
    return events


def measure(assignment: Assignment, chords: bool = False) -> PlayabilityMetrics:
    notes = assignment.notes
    events = _events(notes, chords)

    # A shift happens when an event's fretted notes can't share a 4-fret
    # window with every fretted note played since the last shift.
    shifts = 0
    low = high = None
    for event, _ in events:
        frets = [n.position.fret for n in event if not n.position.is_open]
        if not frets:
            continue
        lo, hi = min(frets), max(frets)
        if low is None or high is None:
            low, high = lo, hi
        elif max(high, hi) - min(low, lo) >= HAND_SPAN_FRETS:
            shifts += 1
            low, high = lo, hi
        else:
            low, high = min(low, lo), max(high, hi)

    anchors = [a for _, a in events]
    # (start of the event, its anchor) for events with a fretted note.
    fretted = [(event[0].note.start_s, a) for event, a in events if not a.position.is_open]
    pairs = list(pairwise(fretted))
    travel = sum(abs(b.position.fret - a.position.fret) for (_, a), (_, b) in pairs)
    # Inside a chord the stretch is its fret span; between events, the jump.
    spans = (
        max(frets) - min(frets)
        for event, _ in events
        if (frets := [n.position.fret for n in event if not n.position.is_open])
    )
    jumps = (
        abs(b.position.fret - a.position.fret)
        for (start_a, a), (start_b, b) in pairs
        if start_b - start_a < STRETCH_WINDOW_S
    )
    stretch = max((*spans, *jumps), default=0)
    string_changes = sum(a.position.string != b.position.string for a, b in pairwise(anchors))

    duration_s = notes[-1].note.end_s - notes[0].note.start_s if notes else 0.0
    per_minute = shifts / duration_s * 60 if duration_s > 0 else 0.0

    return PlayabilityMetrics(
        notes=len(notes),
        unplayable=len(assignment.unplayable),
        position_shifts=shifts,
        shifts_per_minute=per_minute,
        max_stretch=stretch,
        fret_travel=travel,
        string_changes=string_changes,
    )
