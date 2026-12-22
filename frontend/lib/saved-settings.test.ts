import { beforeEach, expect, it } from "vitest";

import { DEFAULTS, loadSettings, saveSettings } from "./saved-settings";

const PROFILE = { id: "b".repeat(64), name: "my-guitar.json" };

beforeEach(() => localStorage.clear());

const stored = (value: unknown) => localStorage.setItem("fretly.settings", JSON.stringify(value));

it("gives the defaults when nothing is saved", () => {
  expect(loadSettings()).toEqual(DEFAULTS);
});

it("round-trips what was saved", () => {
  const settings = { maxFret: 19, style: "open" as const, chords: true, profile: PROFILE };
  saveSettings(settings);
  expect(loadSettings()).toEqual(settings);
});

it("ignores saved data it can't read", () => {
  localStorage.setItem("fretly.settings", "{not json");
  expect(loadSettings()).toEqual(DEFAULTS);
  stored(5);
  expect(loadSettings()).toEqual(DEFAULTS);
  stored(null);
  expect(loadSettings()).toEqual(DEFAULTS);
});

it("replaces each bad field with its default and keeps the good ones", () => {
  stored({ maxFret: 30, style: "metal", chords: "yes", profile: PROFILE });
  expect(loadSettings()).toEqual({ ...DEFAULTS, profile: PROFILE });
  stored({ maxFret: 2.5 });
  expect(loadSettings().maxFret).toBe(DEFAULTS.maxFret);
  stored({ maxFret: 0 });
  expect(loadSettings().maxFret).toBe(DEFAULTS.maxFret);
});

it("drops a profile that isn't a stored profile's ID", () => {
  for (const profile of [{ id: "short", name: "x.json" }, { id: PROFILE.id }, { id: PROFILE.id, name: 3 }, "id", []]) {
    stored({ profile });
    expect(loadSettings().profile).toBeNull();
  }
});

it("doesn't fail when the browser won't store anything", () => {
  const full = { setItem: () => { throw new DOMException("full", "QuotaExceededError"); } } as unknown as Storage;
  expect(() => saveSettings(DEFAULTS, full)).not.toThrow();
});
