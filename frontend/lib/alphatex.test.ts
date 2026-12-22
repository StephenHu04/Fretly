// @vitest-environment node
// alphaTab's own parser reads what toAlphaTex writes, so a syntax mistake fails here, not in the browser.
import * as alphaTab from "@coderline/alphatab";
import { expect, it } from "vitest";

import type { TabNote } from "./api";
import { describePosition, toAlphaTex } from "./alphatex";

function note(string: number, fret: number): TabNote {
  return { start_s: 0, end_s: 0.5, pitch: 0, name: "", velocity: 80, string, fret };
}

/** Each bar's beats as "fret/string+fret/string", top string = 1 like the API. */
function parse(tex: string): string[][] {
  const importer = new alphaTab.importer.AlphaTexImporter();
  importer.initFromString(tex, new alphaTab.Settings());
  const staff = importer.readScore().tracks[0].staves[0];
  expect(staff.showTablature && !staff.showStandardNotation).toBe(true);
  expect(staff.tuning).toEqual([64, 59, 55, 50, 45, 40]);
  // alphaTab's model counts strings from the bottom: 6 is the top string there.
  return staff.bars.map((bar) =>
    bar.voices[0].beats.map((beat) =>
      beat.notes.map((n) => `${n.fret}/${staff.tuning.length + 1 - n.string}`).sort().join("+"),
    ),
  );
}

it("writes one beat per column, chords together, four to a bar", () => {
  const notes = [note(1, 0), note(2, 1), note(3, 0), note(1, 3), note(5, 12), note(6, 0)];
  const tex = toAlphaTex({ notes, beats: [[0], [1, 2], [3], [4], [5]] });
  expect(parse(tex)).toEqual([["0/1", "0/3+1/2", "3/1", "12/5"], ["0/6"]]);
});

it("still draws an empty tab", () => {
  expect(parse(toAlphaTex({ notes: [], beats: [] }))).toEqual([[""]]);
});

it("describes where on the neck a version sits", () => {
  expect(describePosition({ notes: [note(1, 0), note(2, 3), note(3, 2)] })).toBe("Open position · frets 0–3");
  expect(describePosition({ notes: [note(1, 7), note(2, 8), note(3, 9), note(1, 0)] })).toBe("Around fret 8 · frets 0–9");
  expect(describePosition({ notes: [] })).toBe("No notes");
});
