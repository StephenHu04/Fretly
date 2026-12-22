// The tab in alphaTex, the text format alphaTab draws from. Each beat of the
// backend's grouping becomes one quarter note: there's no rhythm yet, so the
// beats are evenly spaced, as in the text tab.

import type { TabVersion } from "./api";

/** Standard tuning, top string first: the API places notes on this fretboard only. */
const TUNING = "(E4 B3 G3 D3 A2 E2)";
export const BEATS_PER_BAR = 4;

export function toAlphaTex(version: Pick<TabVersion, "notes" | "beats">): string {
  const beats = version.beats.map((indices) => {
    // alphaTex numbers strings like the API: 1 is the top (high e) string.
    const notes = indices.map((i) => `${version.notes[i].fret}.${version.notes[i].string}`);
    return notes.length === 1 ? `${notes[0]}.4` : `(${notes.join(" ")}).4`;
  });
  const bars: string[] = [];
  for (let i = 0; i < beats.length; i += BEATS_PER_BAR) bars.push(beats.slice(i, i + BEATS_PER_BAR).join(" "));
  // An empty tab still needs one bar to draw.
  return `\\staff {tabs} \\tuning ${TUNING} \\ts (${BEATS_PER_BAR} 4) . ${bars.length ? bars.join(" | ") : "r.1"}`;
}

/** Where on the neck a version sits, in words, to tell versions apart. */
export function describePosition(version: Pick<TabVersion, "notes">): string {
  const frets = version.notes.map((n) => n.fret);
  if (frets.length === 0) return "No notes";
  const low = Math.min(...frets);
  const high = Math.max(...frets);
  if (high <= 4) return `Open position · frets ${low}–${high}`;
  const fretted = frets.filter((f) => f > 0).sort((a, b) => a - b);
  const middle = fretted[Math.floor(fretted.length / 2)];
  return `Around fret ${middle} · frets ${low}–${high}`;
}
