import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { behaviour, drawn } from "@/testing/fake-alphatab";
import { TabView } from "./tab-view";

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
