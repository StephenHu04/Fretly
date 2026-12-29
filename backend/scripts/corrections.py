"""Summarise the corrections players made to their tabs (milestone 6.2, decision 045).

Reads the tally the API keeps beside its jobs: for each corrected note, its
pitch, where Fretly put it and where the player moved it, or that it was
deleted. The tally outlives the jobs, so it covers every correction saved
since it was added, unless the player deleted the job.

Usage:
    python scripts/corrections.py                       # the storage folder the API uses
    python scripts/corrections.py --db path/to/jobs.sqlite3 [--json] [--top 10]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from app.jobs import JobStore
from pipeline.midi_parser import midi_to_note_name

STRINGS = {1: "high e", 2: "B", 3: "G", 4: "D", 5: "A", 6: "low E"}


def place(string: int, fret: int) -> str:
    return f"{STRINGS[string]} string, {'open' if fret == 0 else f'fret {fret}'}"


def summarise(rows: list[dict[str, Any]], top: int = 10) -> dict[str, Any]:
    """Counts of what was corrected, from ``JobStore.corrections()``."""
    moved = [r for r in rows if r["to_string"] is not None]
    deleted = [r for r in rows if r["to_string"] is None]
    shift = Counter(r["to_fret"] - r["from_fret"] for r in moved)
    return {
        "corrections": len(rows),
        "moved": len(moved),
        "deleted": len(deleted),
        "moves": [
            {"from": place(r[0], r[1]), "to": place(r[2], r[3]), "times": n}
            for r, n in Counter((m["from_string"], m["from_fret"], m["to_string"], m["to_fret"]) for m in moved)
            .most_common(top)
        ],
        "patterns": {
            "open string to fretted": sum(1 for m in moved if m["from_fret"] == 0 and m["to_fret"] > 0),
            "fretted to open string": sum(1 for m in moved if m["from_fret"] > 0 and m["to_fret"] == 0),
            "moved up the neck": sum(n for d, n in shift.items() if d > 0),
            "moved down the neck": sum(n for d, n in shift.items() if d < 0),
        },
        "frets_moved": dict(sorted(shift.items())),
        "deleted_by_pitch": [
            {"note": midi_to_note_name(p), "times": n}
            for p, n in Counter(r["pitch"] for r in deleted).most_common(top)
        ],
        "by_style": dict(Counter(r["settings"]["style"] for r in rows)),
    }


def report(summary: dict[str, Any]) -> str:
    if not summary["corrections"]:
        return "No corrections saved yet."
    lines = [f"{summary['corrections']} corrections: {summary['moved']} moved, {summary['deleted']} deleted.", ""]
    if summary["moves"]:
        lines.append("Most common moves:")
        lines += [f"  {m['times']:>3}  {m['from']} -> {m['to']}" for m in summary["moves"]]
        lines.append("")
        lines += [f"  {name}: {n}" for name, n in summary["patterns"].items()]
        lines.append("")
    if summary["deleted_by_pitch"]:
        lines.append("Deleted notes, by pitch:")
        lines += [f"  {d['times']:>3}  {d['note']}" for d in summary["deleted_by_pitch"]]
        lines.append("")
    lines.append("By playing style: " + ", ".join(f"{s} {n}" for s, n in summary["by_style"].items()))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    default = Path(os.environ.get("FRETLY_STORAGE_DIR") or Path(tempfile.gettempdir()) / "fretly-jobs") / "jobs.sqlite3"
    parser.add_argument("--db", type=Path, default=default, help=f"The API's job database (default: {default})")
    parser.add_argument("--top", type=int, default=10, help="How many of the most common moves to list")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(f"error: no job database at {args.db}", file=sys.stderr)
        return 1
    store = JobStore(args.db)
    try:
        summary = summarise(store.corrections(), args.top)
    finally:
        store.close()
    print(json.dumps(summary, indent=2) if args.json else report(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
