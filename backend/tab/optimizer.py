"""Dynamic programming (Viterbi) assigner for monophonic note sequences.

The baseline picks each note's position on its own. This picks the whole
sequence at once, minimising a transparent cost: hand movement, position
shifts, string changes and a mild preference for a home position.

State is (position, hand) rather than just position. The hand remembers the
fret window used since the last shift and the last fretted note, so open
strings don't let it jump around the neck for free (fret 2 -> open -> fret 12
still costs a 10-fret move). The search is exact: it returns a minimum-cost
sequence under ``sequence_cost`` (plus ``sound_cost`` when string
probabilities from the sound are given, decision 023).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import log

from pipeline.midi_parser import NoteEvent
from tab.assign import Assignment, TabNote
from tab.chords import Shape, anchor, chord_shapes, group_onsets, playable_part
from tab.fretboard import Fretboard, Position
from tab.metrics import HAND_SPAN_FRETS


@dataclass(frozen=True)
class OptimizerSettings:
    # Tuned on GuitarSet's development players, guarded by our own clips and the
    # fixed phrases (decision 018). move and shift are unchanged since 015.
    move_weight: float = 1.0  # per fret the hand window moves on a shift
    finger_weight: float = 0.5  # per fret the fingers move inside the window
    shift_weight: float = 5.0  # per position shift (leaving the 4-fret window)
    string_weight: float = 0.5  # per string crossed between consecutive notes
    height_weight: float = 0.15  # per fret away from home_fret, for fretted notes
    open_string_weight: float = 2.0  # per fret the hand reaches above open position, for an open string
    home_fret: int = 6  # fret the height cost pulls fretted notes toward
    # Silence before a note makes a shift cheaper: full price up to
    # full_cost_rest_s, free from free_rest_s, linear between (decision 016).
    full_cost_rest_s: float = 0.25
    free_rest_s: float = 1.0
    # Per unit of -log p(string) when the sound gives string probabilities
    # (decision 023); fixed at 1 before scoring. Probabilities below
    # MIN_STRING_PROBABILITY count as that, so the sound can't forbid a string.
    sound_weight: float = 1.0

    def __post_init__(self) -> None:
        if not 0 <= self.full_cost_rest_s < self.free_rest_s:
            raise ValueError("need 0 <= full_cost_rest_s < free_rest_s")

    def shift_scale(self, rest_s: float) -> float:
        """How much of a shift's cost applies after ``rest_s`` of silence (1 = all)."""
        ramp = (self.free_rest_s - rest_s) / (self.free_rest_s - self.full_cost_rest_s)
        return min(1.0, max(0.0, ramp))


# Playing styles (decision 019). "open" is the pre-018 weights; "lead" was tuned
# on GuitarSet like "balanced" but without our own clips as a guardrail.
STYLES: Mapping[str, OptimizerSettings] = {
    "balanced": OptimizerSettings(),
    "open": OptimizerSettings(finger_weight=0.25, height_weight=0.05, open_string_weight=0.5, home_fret=0),
    "lead": OptimizerSettings(move_weight=1.5, finger_weight=0.05, shift_weight=2.0, height_weight=0.15, home_fret=7),
}


@dataclass(frozen=True)
class _Hand:
    low: int  # fret window used since the last shift
    high: int
    last: int  # fret of the most recent fretted note


_State = tuple[Position, _Hand | None]
StringProbabilities = Mapping[NoteEvent, Mapping[int, float]]
MIN_STRING_PROBABILITY = 1e-3


def _sound_step(note: NoteEvent, pos: Position, settings: OptimizerSettings, sound: StringProbabilities | None) -> float:
    probs = sound.get(note) if sound else None
    if not probs or not settings.sound_weight:
        return 0.0
    return -settings.sound_weight * log(max(probs.get(pos.string, 0.0), MIN_STRING_PROBABILITY))


def sound_cost(
    notes: Sequence[NoteEvent], positions: Sequence[Position], sound: StringProbabilities, settings: OptimizerSettings | None = None
) -> float:
    """The sound's share of the cost: how unlikely the sound makes the chosen strings."""
    settings = settings or OptimizerSettings()
    return sum(_sound_step(n, p, settings, sound) for n, p in zip(notes, positions, strict=True))


def _step(
    prev: Position | None, hand: _Hand | None, pos: Position, settings: OptimizerSettings, rest_s: float = 0.0
) -> tuple[float, _Hand | None]:
    """Cost of playing ``pos`` next, and where the hand ends up."""
    cost = 0.0 if pos.is_open else settings.height_weight * abs(pos.fret - settings.home_fret)
    if prev is not None:
        cost += settings.string_weight * abs(pos.string - prev.string)
    if pos.is_open:
        # The fretting hand stays where it was. In open position (the hand
        # within the first 4 frets) open strings are the natural choice;
        # higher up, players keep to fretted notes.
        if hand is not None:
            cost += settings.open_string_weight * max(0, hand.high - HAND_SPAN_FRETS)
        return cost, hand
    fret = pos.fret
    if hand is None:
        return cost, _Hand(fret, fret, fret)
    low, high = min(hand.low, fret), max(hand.high, fret)
    # Same shift rule as tab.metrics, so the optimizer targets what's measured.
    if high - low >= HAND_SPAN_FRETS:
        # The hand moves just far enough for the new fret to fit in a 4-fret
        # window that still overlaps where it was.
        if fret > hand.high:
            distance = fret - (hand.low + HAND_SPAN_FRETS - 1)
        else:
            distance = (hand.high - HAND_SPAN_FRETS + 1) - fret
        cost += settings.shift_scale(rest_s) * (settings.shift_weight + settings.move_weight * distance)
        return cost, _Hand(fret, fret, fret)
    # Inside the window only the fingers move, not the hand.
    return cost + settings.finger_weight * abs(fret - hand.last), _Hand(low, high, fret)


def _shape_step(
    prev: Position | None, hand: _Hand | None, shape: Shape, settings: OptimizerSettings, rest_s: float = 0.0
) -> tuple[float, _Hand | None]:
    """Cost of playing ``shape`` next, and where the hand ends up.

    A single note is exactly ``_step``. For a chord, every fretted note joins
    the hand window at once; string changes and finger movement are measured
    from the shape's anchor (its lowest fretted note). The height cost is paid
    once, from the shape's mean fretted fret (decision 028).
    """
    if len(shape) == 1:
        return _step(prev, hand, shape[0], settings, rest_s)
    base = anchor(shape)
    frets = [p.fret for p in shape if not p.is_open]
    cost = settings.height_weight * abs(sum(frets) / len(frets) - settings.home_fret) if frets else 0.0
    if prev is not None:
        cost += settings.string_weight * abs(base.string - prev.string)
    if frets:
        low, high = min(frets), max(frets)
        if hand is None:
            hand = _Hand(low, high, base.fret)
        elif max(hand.high, high) - min(hand.low, low) >= HAND_SPAN_FRETS:
            # The same rule as _step: move just far enough for the shape to fit.
            if high > hand.high:
                distance = high - (hand.low + HAND_SPAN_FRETS - 1)
            else:
                distance = (hand.high - HAND_SPAN_FRETS + 1) - low
            cost += settings.shift_scale(rest_s) * (settings.shift_weight + settings.move_weight * distance)
            hand = _Hand(low, high, base.fret)
        else:
            cost += settings.finger_weight * abs(base.fret - hand.last)
            hand = _Hand(min(hand.low, low), max(hand.high, high), base.fret)
    if len(frets) < len(shape) and hand is not None:
        cost += settings.open_string_weight * max(0, hand.high - HAND_SPAN_FRETS)
    return cost, hand


def _start_hand(start_fret: int | None) -> _Hand | None:
    if start_fret is None:
        return None
    if start_fret < 1:
        raise ValueError("start_fret must be at least 1")
    return _Hand(start_fret, start_fret, start_fret)


def rests_before(notes: Sequence[NoteEvent]) -> list[float]:
    """Silence before each note: time since every earlier note ended (0 for the first)."""
    rests: list[float] = []
    sounding_until: float | None = None
    for note in notes:
        rests.append(0.0 if sounding_until is None else max(0.0, note.start_s - sounding_until))
        sounding_until = note.end_s if sounding_until is None else max(sounding_until, note.end_s)
    return rests


def sequence_cost(
    positions: Sequence[Position],
    settings: OptimizerSettings | None = None,
    rests: Sequence[float] | None = None,
    start_fret: int | None = None,
) -> float:
    """Total cost of playing ``positions`` in order (used by tests and comparisons).

    ``rests`` is the silence before each position; without it there is none.
    """
    settings = settings or OptimizerSettings()
    rests = [0.0] * len(positions) if rests is None else rests
    total, prev, hand = 0.0, None, _start_hand(start_fret)
    for pos, rest_s in zip(positions, rests, strict=True):
        cost, hand = _step(prev, hand, pos, settings, rest_s)
        total, prev = total + cost, pos
    return total


def assign_optimized(
    notes: Iterable[NoteEvent],
    fretboard: Fretboard,
    settings: OptimizerSettings | None = None,
    pins: Mapping[int, Position] | None = None,
    start_fret: int | None = None,
    sound: StringProbabilities | None = None,
    chords: bool = False,
) -> Assignment:
    """Assign every playable note so the whole sequence has minimum cost.

    ``pins`` fixes notes the user has placed (index in time order -> position)
    and the rest is solved around them; ``start_fret`` says where the hand is
    before the first note. ``sound`` gives, per note, the probability of each
    string from how it sounded (``tab.string_model``); notes without an entry
    get no sound cost. A pin that doesn't sound its note, or an index out
    of range, raises ValueError.

    With ``chords``, notes starting together (``tab.chords.group_onsets``) are
    placed as one shape on distinct strings. Notes no shape can fit are
    reported as unplayable, keeping the largest part of the chord that fits.
    Without it every note is placed on its own, as before chords existed.

    Unplayable notes are reported and skipped; their neighbours connect
    directly. Ties go to the earliest candidate found, which is the lowest
    fret, so results are deterministic.
    """
    settings = settings or OptimizerSettings()
    ordered = sorted(notes)
    pins = pins or {}
    for index, pos in pins.items():
        if not 0 <= index < len(ordered):
            raise ValueError(f"there is no note {index + 1}; there are {len(ordered)}")
        if pos not in fretboard.candidates(ordered[index].pitch):
            raise ValueError(f"string {pos.string} fret {pos.fret} doesn't play note {index + 1} ({ordered[index].name})")
    pinned = {id(ordered[i]): pos for i, pos in pins.items()}

    groups = group_onsets(ordered) if chords else [[n] for n in ordered]
    events: list[tuple[list[NoteEvent], list[Shape]]] = []
    unplayable: list[NoteEvent] = []
    for group in groups:
        part, left = playable_part(group, fretboard) if len(group) > 1 else (group, [])
        shapes = chord_shapes([n.pitch for n in part], fretboard) if part else []
        shapes = [s for s in shapes if all(s[k] == pinned.get(id(n), s[k]) for k, n in enumerate(part))]
        if part and not shapes and any(id(n) in pinned for n in part):
            raise ValueError("the pinned positions can't be played together with the rest of the chord")
        if shapes:
            events.append((part, shapes))
            unplayable += left
        else:
            unplayable += group
    unplayable.sort()
    if not events:
        return Assignment([], unplayable)

    # Each column maps state -> (best total cost so far, previous state, shape).
    # The state is the anchor of the last shape and the hand: all the future
    # cost depends on.
    Column = dict[_State, tuple[float, _State | None, Shape]]

    def heard(part: list[NoteEvent], shape: Shape) -> float:
        return sum(_sound_step(n, pos, settings, sound) for n, pos in zip(part, shape, strict=True))

    start_hand = _start_hand(start_fret)
    columns: list[Column] = []
    column: Column = {}
    first, shapes = events[0]
    for shape in shapes:
        cost, hand = _shape_step(None, start_hand, shape, settings)
        key = (anchor(shape), hand)
        if key not in column or cost + heard(first, shape) < column[key][0]:
            column[key] = (cost + heard(first, shape), None, shape)
    columns.append(column)

    rests = rests_before([part[0] for part, _ in events])
    for (part, shapes), rest_s in zip(events[1:], rests[1:], strict=True):
        nxt: Column = {}
        sound_costs = [heard(part, shape) for shape in shapes]
        for state, (total, _, _) in column.items():
            prev, hand = state
            for shape, extra in zip(shapes, sound_costs, strict=True):
                cost, new_hand = _shape_step(prev, hand, shape, settings, rest_s)
                key = (anchor(shape), new_hand)
                if key not in nxt or total + cost + extra < nxt[key][0]:
                    nxt[key] = (total + cost + extra, state, shape)
        column = nxt
        columns.append(column)

    # Walk the back-pointers from the cheapest final state.
    state: _State | None = min(column, key=lambda s: column[s][0])
    chosen: list[Shape] = []
    for col in reversed(columns):
        assert state is not None
        _, back, shape = col[state]
        chosen.append(shape)
        state = back
    chosen.reverse()

    placed = [
        TabNote(note, pos)
        for (part, _), shape in zip(events, chosen, strict=True)
        for note, pos in zip(part, shape, strict=True)
    ]
    return Assignment(sorted(placed, key=lambda t: t.note), unplayable)
