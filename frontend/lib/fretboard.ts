// Where a note can be played. The API only places notes in standard tuning,
// so the same tuning is used here; the API checks every position again.

import type { Position } from "./api";

/** Open-string pitches, string 1 (high e) first, as the API numbers them. */
export const TUNING = [64, 59, 55, 50, 45, 40];
export const STRING_NAMES = ["high e", "B", "G", "D", "A", "low E"];

/** Every string and fret that plays ``pitch``, high string first. */
export function positionsFor(pitch: number, maxFret: number): Position[] {
  return TUNING.flatMap((open, i) => {
    const fret = pitch - open;
    return fret >= 0 && fret <= maxFret ? [{ string: i + 1, fret }] : [];
  });
}

export function describe(position: Position): string {
  return `${STRING_NAMES[position.string - 1]} string, ${position.fret === 0 ? "open" : `fret ${position.fret}`}`;
}
