"""Score pipeline output against a reference tab of what was actually played.

Two separate scores, so transcription errors and fret-choice errors don't mix
(spec principle 4):

- detection: which played notes the model found (by pitch, in order; a
  chord's notes in any order within a strum, see ``match_notes``);
- positions: given the *reference* notes, how often an assigner picks the
  same string and fret as the player.

Plus one end-to-end score that combines both: played notes that end up in the
final tab exactly as played.

Reference files are the ``*.tab.txt`` files in ``samples/``: a tab for people
plus one ``# <n> <string> <fret> <name> <pitch>`` comment line per note, or
per chord with its notes separated by commas (``# 1  E 3 G2 43, A 2 B2 47``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pipeline.midi_parser import NoteEvent
from tab.assign import Assignment
from tab.fretboard import Fretboard, Position
from tab.render import string_labels

_NOTE_LINE = re.compile(r"^#\s*\d+\s+(.*)$")
_NOTE = re.compile(r"^(\S+)\s+(\d+)\s+\S+\s+(\d+)$")


def parse_reference_chords(text: str, fretboard: Fretboard) -> list[list[Position]]:
    """Read the per-note lines of a reference tab, in order, one list per line.

    A single note is a list of one; a chord line gives its notes in the order
    written (low string first). Raises ValueError for an unknown string label
    or a pitch that doesn't match its string and fret, so typos in a reference
    can't skew a score.
    """
    strings = {label.strip(): i for i, label in enumerate(string_labels(fretboard), start=1)}
    chords = []
    for line in text.splitlines():
        line_match = _NOTE_LINE.match(line.strip())
        notes = [_NOTE.match(part.strip()) for part in line_match.group(1).split(",")] if line_match else []
        if not notes or not all(notes):
            continue
        chord = []
        for match in notes:
            label, fret, pitch = match.group(1), int(match.group(2)), int(match.group(3))
            if label not in strings:
                raise ValueError(f"unknown string {label!r} in: {line.strip()}")
            position = Position(strings[label], fret)
            if fretboard.pitch_at(position) != pitch:
                raise ValueError(f"string {label} fret {fret} isn't MIDI {pitch}: {line.strip()}")
            chord.append(position)
        chords.append(chord)
    return chords


def parse_reference(text: str, fretboard: Fretboard) -> list[Position]:
    """Every note of a reference tab in order, chords flattened (see ``parse_reference_chords``)."""
    return [p for chord in parse_reference_chords(text, fretboard) for p in chord]


def match_pitches(reference: Sequence[int], detected: Sequence[int]) -> list[tuple[int, int]]:
    """Pair up reference and detected notes by pitch, keeping both in order.

    Longest common subsequence: the most pairs possible without reordering
    either list. Returns (reference index, detected index) pairs.
    """
    n, m = len(reference), len(detected)
    # best[i][j] = most pairs between reference[i:] and detected[j:]
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if reference[i] == detected[j]:
                best[i][j] = best[i + 1][j + 1] + 1
            else:
                best[i][j] = max(best[i + 1][j], best[i][j + 1])
    pairs = []
    i = j = 0
    while i < n and j < m:
        if reference[i] == detected[j]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


@dataclass(frozen=True)
class DetectionScore:
    played: int
    detected: int
    missed: list[int]  # reference pitches with no match
    extra: list[NoteEvent]  # detected notes with no match

    @property
    def correct(self) -> int:
        return self.played - len(self.missed)

    @property
    def recall(self) -> float:
        return self.correct / self.played if self.played else 1.0

    @property
    def precision(self) -> float:
        return self.correct / self.detected if self.detected else 1.0


# A strum's notes reach the strings one after another, up to about 0.6 s from
# first to last in the player's slow strums (the G chord in chords_1). This is
# how far after a chord's first matched note its other notes may be found. It
# only affects scoring, not how tabs are made; 0.5 s was tried first and cut
# that strum short (2026-12-13).
STRUM_WINDOW_S = 0.75


def _groups(sizes: Sequence[int] | None, total: int) -> list[range]:
    """Reference indices per chord (one index per single note)."""
    if sizes is None:
        return [range(i, i + 1) for i in range(total)]
    if sum(sizes) != total or any(size < 1 for size in sizes):
        raise ValueError("chord sizes don't add up to the reference notes")
    starts = [sum(sizes[:k]) for k in range(len(sizes))]
    return [range(start, start + size) for start, size in zip(starts, sizes, strict=True)]


def match_notes(
    reference: Sequence[int],
    detected: Sequence[NoteEvent],
    chord_sizes: Sequence[int] | None = None,
    window_s: float = STRUM_WINDOW_S,
) -> list[tuple[int, int]]:
    """Pair reference pitches with ``detected`` notes (sorted by time), chord by chord.

    ``chord_sizes`` splits ``reference`` into chords in order (1 for a single
    note). Single notes are matched in order, as in ``match_pitches``. A
    chord's notes may be found in any order, within ``window_s`` of the first
    one matched, since a strum can reach the strings in either direction and
    the model's onsets inside it are uneven. Chords and single notes stay in
    order relative to each other. Notes in a strum left over are extras.
    Returns (reference index, detected index) pairs, most pairs possible
    (chords are filled greedily, earliest note first).
    """
    groups = _groups(chord_sizes, len(reference))
    if all(len(g) == 1 for g in groups):
        return match_pitches(reference, [n.pitch for n in detected])
    n, m = len(groups), len(detected)

    def fill(i: int, j: int) -> list[tuple[int, int]]:
        """Pairs for chord ``i`` when detected note ``j`` is its first matched note ([] if j isn't in it)."""
        wanted = list(groups[i])
        first = next((r for r in wanted if reference[r] == detected[j].pitch), None)
        if first is None:
            return []
        wanted.remove(first)
        pairs = [(first, j)]
        k = j + 1
        while wanted and k < m and detected[k].start_s <= detected[j].start_s + window_s:
            r = next((r for r in wanted if reference[r] == detected[k].pitch), None)
            if r is not None:
                wanted.remove(r)
                pairs.append((r, k))
            k += 1
        return pairs

    # best[i][j] = most pairs between groups[i:] and detected[j:]
    best = [[0] * (m + 1) for _ in range(n + 1)]
    chosen: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            pairs = fill(i, j)
            take = len(pairs) + best[i + 1][max(d for _, d in pairs) + 1] if pairs else -1
            skip = max(best[i + 1][j], best[i][j + 1])
            if pairs and take >= skip:
                best[i][j], chosen[i, j] = take, pairs
            else:
                best[i][j] = skip
    result: list[tuple[int, int]] = []
    i = j = 0
    while i < n and j < m:
        if (i, j) in chosen:
            result += chosen[i, j]
            i, j = i + 1, max(d for _, d in chosen[i, j]) + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return sorted(result)


def score_detection(
    reference: Sequence[int], detected: Sequence[NoteEvent], chord_sizes: Sequence[int] | None = None
) -> DetectionScore:
    ordered = sorted(detected, key=lambda n: (n.start_s, n.pitch))
    pairs = match_notes(reference, ordered, chord_sizes)
    matched_ref = {i for i, _ in pairs}
    matched_det = {j for _, j in pairs}
    return DetectionScore(
        played=len(reference),
        detected=len(ordered),
        missed=[p for i, p in enumerate(reference) if i not in matched_ref],
        extra=[n for j, n in enumerate(ordered) if j not in matched_det],
    )


def position_agreement(reference: Sequence[Position], assigned: Sequence[Position]) -> int:
    """How many notes got the same string and fret as the reference."""
    if len(reference) != len(assigned):
        raise ValueError("reference and assigned positions differ in length")
    return sum(r == a for r, a in zip(reference, assigned, strict=True))


def exact_in_tab(
    reference: Sequence[Position],
    assignment: Assignment,
    fretboard: Fretboard,
    chord_sizes: Sequence[int] | None = None,
) -> int:
    """End to end: played notes that appear in the tab on the player's string and fret.

    Each played note is matched to a tabbed note by pitch (as in
    ``score_detection``); a match counts only if the position is the same too.
    """
    tabbed = sorted(assignment.notes, key=lambda t: (t.note.start_s, t.note.pitch))
    pairs = match_notes([fretboard.pitch_at(p) for p in reference], [t.note for t in tabbed], chord_sizes)
    return sum(reference[i] == tabbed[j].position for i, j in pairs)
