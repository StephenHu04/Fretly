"""Score fret choice on GuitarSet's single-note solo passages, or on its chords.

Compares each assigner's string and fret with the player's, using the dataset's
labelled notes (no audio, no transcription). Download annotation.zip from
https://zenodo.org/records/3371780 into data/guitarset/ first.

With ``--comp`` it scores the accompaniment files instead, whole, with the
optimizer placing chords as shapes and, for comparison, note by note. It also
counts "clashes": two notes starting together on one string, which can't be
played.

Usage:
    python scripts/score_guitarset.py
    python scripts/score_guitarset.py --comp        # chords (milestone 3.9)
    python scripts/score_guitarset.py --holdout     # held-out players; final check only
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from functools import partial
from pathlib import Path

from tab.assign import Assignment, assign_lowest_fret
from tab.chords import CHORD_WINDOW_S
from tab.fretboard import Fretboard
from tab.guitarset import load_comp, load_passages
from tab.optimizer import STYLES, assign_optimized


def clashes(assignment: Assignment, window_s: float = CHORD_WINDOW_S) -> int:
    """Pairs of notes on one string that start within ``window_s`` of each other."""
    notes = sorted(assignment.notes, key=lambda t: t.note.start_s)
    count = 0
    for i, a in enumerate(notes):
        for b in notes[i + 1 :]:
            if b.note.start_s - a.note.start_s > window_s:
                break
            count += a.position.string == b.position.string
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--annotations", type=Path, default=Path("../data/guitarset/annotation.zip"))
    parser.add_argument("--holdout", action="store_true", help="Score the held-out players instead")
    parser.add_argument("--style", choices=list(STYLES), default="balanced", help="Playing style for the optimizer")
    parser.add_argument("--first-note", action="store_true", help="Pin each passage's first note; score the others")
    parser.add_argument("--comp", action="store_true", help="Score the accompaniment (chord) files instead")
    args = parser.parse_args(argv)
    if args.comp and args.first_note:
        parser.error("--first-note is for single-note passages")
    if not args.annotations.is_file():
        print(f"error: {args.annotations} not found; see the README for the download", file=sys.stderr)
        return 1

    fretboard = Fretboard()
    optimizer = partial(assign_optimized, settings=STYLES[args.style])
    if args.comp:
        assigners = {"chords": partial(optimizer, chords=True), "one by one": optimizer, "baseline": assign_lowest_fret}
        passages = load_comp(args.annotations, fretboard, args.holdout)
    else:
        assigners = {"optimizer": optimizer, "baseline": assign_lowest_fret}
        passages = load_passages(args.annotations, fretboard, args.holdout)
    # passages, notes, then per assigner: matches, clashes
    rows: dict[str, list[int]] = defaultdict(lambda: [0] * (2 + 2 * len(assigners)))
    for passage in passages:
        notes = [p.note for p in passage.played]
        reference = [p.position for p in passage.played]
        skip = 1 if args.first_note else 0
        pins = {0: reference[0]} if args.first_note else None
        values = [1, len(notes) - skip]
        for name, assign in assigners.items():
            result = assign(notes, fretboard, pins=pins) if pins and name != "baseline" else assign(notes, fretboard)
            placed = {t.note: t.position for t in result.notes}
            values += [sum(placed.get(p.note) == p.position for p in passage.played[skip:]), clashes(result)]
        for key in (passage.player, "total"):
            rows[key] = [a + b for a, b in zip(rows[key], values, strict=True)]

    names = list(assigners)
    header = f"{'player':<8}{'passages':>10}{'notes':>8}" + "".join(f"{n:>12}" for n in names)
    print(header + ("".join(f"{'clashes':>9}" for _ in names) if args.comp else ""))
    for key in sorted(rows):
        passages_n, total_notes, *per = rows[key]
        line = f"{key:<8}{passages_n:>10}{total_notes:>8}" + "".join(f"{m / total_notes:>12.1%}" for m in per[::2])
        print(line + ("".join(f"{c:>9}" for c in per[1::2]) if args.comp else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
