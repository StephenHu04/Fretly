import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { behaviour, drawn, fakeScore } from "@/testing/fake-alphatab";
import { noteIndex, TabView } from "./tab-view";

vi.mock("@coderline/alphatab", () => import("@/testing/fake-alphatab"));

const VERSION = {
  tab: "e|-0-3-|",
  notes: [
    { start_s: 0, end_s: 1, pitch: 64, name: "E4", velocity: 0.5, string: 1, fret: 0 },
    { start_s: 1, end_s: 2, pitch: 67, name: "G4", velocity: 0.5, string: 1, fret: 3 },
  ],
  beats: [[0], [1]],
};

beforeEach(() => {
  drawn.length = 0;
  behaviour.fail = false;
  behaviour.score = null;
});

it("has alphaTab draw the tab, with the text version to copy", async () => {
  render(<TabView version={VERSION} />);
  await vi.waitFor(() => expect(screen.getByLabelText("Tablature").getAttribute("aria-busy")).toBe("false"));
  expect(drawn).toHaveLength(1);
  expect(drawn[0].tex).toMatch(/\\staff \{tabs\}.*0\.1\.4 3\.1\.4$/);
  expect(screen.getByLabelText("Tab").textContent).toBe("e|-0-3-|");
  expect(screen.getByText("Text version").closest("details")?.open).toBe(false);
});

it("shows the text tab when alphaTab can't draw it", async () => {
  behaviour.fail = true;
  render(<TabView version={VERSION} />);
  expect(await screen.findByText(/couldn't be drawn here/)).toBeDefined();
  expect(screen.queryByLabelText("Tablature")).toBeNull();
  expect(screen.getByText("Text version").closest("details")?.open).toBe(true);
});

it("finds the note alphaTab says was clicked", () => {
  const version = {
    notes: [VERSION.notes[0], { ...VERSION.notes[1], string: 3 }, ...Array.from({ length: 4 }, () => VERSION.notes[0])],
    beats: [[0, 1], [2], [3], [4], [5]],
  };
  expect(noteIndex(version, 0, 0, 6)).toBe(0); // alphaTab's string 6 is our string 1
  expect(noteIndex(version, 0, 0, 4)).toBe(1); // ... and 4 is our 3
  expect(noteIndex(version, 1, 0, 6)).toBe(5); // bar 2, beat 1: the fifth beat
  expect(noteIndex(version, 0, 0, 1)).toBeUndefined(); // no note on that string there
  expect(noteIndex(version, 3, 0, 6)).toBeUndefined(); // past the end
});

it("opens alphaTab's print view once the tab is drawn", async () => {
  render(<TabView version={VERSION} />);
  const button = await screen.findByRole("button", { name: "Print or save as PDF" });
  fireEvent.click(button);
  expect(drawn[0].api.print).toHaveBeenCalledOnce();
});

it("offers no print view when the tab couldn't be drawn", async () => {
  behaviour.fail = true;
  render(<TabView version={VERSION} />);
  await screen.findByText(/couldn't be drawn here/);
  expect(screen.queryByRole("button", { name: "Print or save as PDF" })).toBeNull();
});

it("hides the time signature: four beats to a bar is only the layout", async () => {
  render(<TabView version={VERSION} />);
  await screen.findByRole("button", { name: "Print or save as PDF" });
  expect(drawn[0].api.stylesheet.tabConfig).toEqual({ timeSignature: { isVisible: false } });
});

it("rings the selected note, and moves the ring with the selection", async () => {
  behaviour.score = fakeScore([[[[6, 40]], [[6, 90]]]]); // one bar: E4 then G4, both on alphaTab's string 6
  const { container, rerender } = render(<TabView version={VERSION} selected={null} />);
  await screen.findByRole("button", { name: "Print or save as PDF" });
  const ring = () => container.querySelector<HTMLElement>("[aria-hidden='true']");
  expect(ring()).toBeNull();

  rerender(<TabView version={VERSION} selected={1} />);
  expect(ring()?.style.left).toBe("86px"); // the note at x = 90, with room around it
  rerender(<TabView version={VERSION} selected={0} />);
  expect(ring()?.style.left).toBe("36px");
  rerender(<TabView version={{ ...VERSION, beats: [[0]] }} selected={1} />); // not in this version
  await screen.findByRole("button", { name: "Print or save as PDF" });
  expect(ring()).toBeNull();
});
