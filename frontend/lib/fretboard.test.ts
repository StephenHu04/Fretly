import { expect, it } from "vitest";

import { describe as describePlace, positionsFor } from "./fretboard";

it("lists every string and fret that plays a pitch", () => {
  expect(positionsFor(64, 24)).toEqual([  // E4
    { string: 1, fret: 0 }, { string: 2, fret: 5 }, { string: 3, fret: 9 },
    { string: 4, fret: 14 }, { string: 5, fret: 19 }, { string: 6, fret: 24 },
  ]);
  expect(positionsFor(64, 12)).toEqual([{ string: 1, fret: 0 }, { string: 2, fret: 5 }, { string: 3, fret: 9 }]);
  expect(positionsFor(40, 19)).toEqual([{ string: 6, fret: 0 }]); // low E: one place only
  expect(positionsFor(30, 19)).toEqual([]); // below the guitar
});

it("names a position in words", () => {
  expect(describePlace({ string: 1, fret: 0 })).toBe("high e string, open");
  expect(describePlace({ string: 6, fret: 3 })).toBe("low E string, fret 3");
});
