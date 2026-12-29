import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import type { Job, Stage } from "@/lib/api";

import { clickNote, drawn } from "@/testing/fake-alphatab";
import { JobProgress, JobView, versionsOf } from "./job-view";

vi.mock("@coderline/alphatab", () => import("@/testing/fake-alphatab"));

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));

afterEach(() => vi.unstubAllGlobals());

function job(status: Stage, extra: Partial<Job> = {}): Job {
  return {
    id: "j1",
    status,
    filename: "riff.m4a",
    audio: { duration_s: 4.2, format: "m4a" },
    settings: { max_fret: 19, style: "balanced", chords: false, profile: null },
    created_at: "",
    updated_at: "",
    cached: false,
    error: null,
    ...extra,
  };
}

const RESULT = {
  id: "j1",
  tab: "e|--0--3--|",
  notes: [{ start_s: 0, end_s: 1, pitch: 64, name: "E4", velocity: 0.5, string: 1, fret: 0 }],
  beats: [[0]],
  alternatives: [] as unknown[],
  unplayable: [],
  removed: { octave_ghosts: 2 },
  detected: 3,
  metrics: {},
};

/** fetch that answers by path; each path's answers are used in turn, the last one repeats. */
function serve(routes: Record<string, (Response | Error)[]>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const path = new URL(url).pathname;
      const answers = routes[path];
      const answer = answers.length > 1 ? answers.shift()! : answers[0];
      if (answer instanceof Error) throw answer;
      return answer.clone();
    }),
  );
}

it("shows each stage, then the tab", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("pending")), Response.json(job("transcribing")), Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json(RESULT)],
  });
  render(<JobProgress id="j1" pollMs={300} />);

  const current = () => document.querySelector('[aria-current="step"]')?.textContent;
  await waitFor(() => expect(current()).toMatch(/Waiting its turn/));
  await waitFor(() => expect(current()).toMatch(/Finding the notes/));
  expect(document.querySelectorAll("li")[1].textContent).toMatch(/^✓Converting/); // earlier stages ticked
  expect((await screen.findByLabelText("Tab")).textContent).toBe("e|--0--3--|");
  expect(screen.getByText(/1 notes placed, 2 of the 3 detected removed as noise/)).toBeDefined();
  expect(screen.getByText(/4.2 s · frets up to 19 · balanced style/)).toBeDefined();
});

it("shows why a job failed", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("failed", { error: { code: "no_notes", message: "No notes were found." } }))],
  });
  render(<JobProgress id="j1" />);
  expect((await screen.findByRole("alert")).textContent).toBe("No notes were found.");
});

it("says when the job doesn't exist", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json({ error: { code: "job_not_found", message: "No transcription with that ID." } }, { status: 404 })],
  });
  render(<JobProgress id="j1" />);
  expect((await screen.findByRole("alert")).textContent).toBe("No transcription with that ID.");
});

it("keeps trying when the server drops out mid-job", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("transcribing")), new TypeError("Failed to fetch"), Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json(RESULT)],
  });
  render(<JobProgress id="j1" pollMs={300} retryMs={300} />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/Lost contact/);
  expect((await screen.findByLabelText("Tab")).textContent).toBe("e|--0--3--|");
});

it("asks for an upload when the address has no job", () => {
  search = new URLSearchParams();
  render(<JobView />);
  expect(screen.getByRole("alert").textContent).toMatch(/No job was given/);
});

it("follows the job named in the address", async () => {
  search = new URLSearchParams({ id: "j1" });
  serve({ "/api/transcriptions/j1": [Response.json(job("transcribing"))] });
  render(<JobView />);
  expect(await screen.findByRole("heading", { name: "riff.m4a" })).toBeDefined();
});

it("says when the server can't be reached at all", async () => {
  serve({ "/api/transcriptions/j1": [new TypeError("Failed to fetch")] });
  render(<JobProgress id="j1" retryMs={60_000} />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/Can't reach the Fretly server/);
});

it("offers the other ways to play it, and draws the one picked", async () => {
  const alternative = {
    tab: "B|--5--|",
    notes: [{ start_s: 0, end_s: 1, pitch: 64, name: "E4", velocity: 0.5, string: 2, fret: 5 }],
    beats: [[0]],
    metrics: {},
  };
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json({ ...RESULT, alternatives: [alternative] })],
  });
  drawn.length = 0;
  render(<JobProgress id="j1" />);
  const choice = await screen.findByRole("button", { name: /Fretly's choice/ });
  expect(choice.getAttribute("aria-pressed")).toBe("true");
  const option = screen.getByRole("button", { name: /Option 2.*Around fret 5/ });

  option.click();
  await vi.waitFor(() => expect(screen.getByLabelText("Tab").textContent).toBe("B|--5--|"));
  expect(option.getAttribute("aria-pressed")).toBe("true");
  await vi.waitFor(() => expect(drawn.at(-1)?.tex).toMatch(/5\.2\.4$/));
});

it("reads results saved before alternatives and beats existed", () => {
  const old = { ...RESULT, beats: undefined, alternatives: undefined };
  const versions = versionsOf(old as never);
  expect(versions).toHaveLength(1);
  expect(versions[0].version.beats).toEqual([[0]]);
});

// Two notes: E4 on the high e string, open; G4 on it at fret 3.
const TWO = {
  ...RESULT,
  tab: "e|-0-3-|",
  notes: [
    { start_s: 0, end_s: 0.5, pitch: 64, name: "E4", velocity: 80, string: 1, fret: 0 },
    { start_s: 0.5, end_s: 1, pitch: 67, name: "G4", velocity: 80, string: 1, fret: 3 },
  ],
  beats: [[0], [1]],
};
const MOVED = {
  tab: "B|-5-|", notes: [{ ...TWO.notes[0], string: 2, fret: 5 }], beats: [[0]], metrics: {},
  positions: [{ string: 2, fret: 5 }, null], edited_at: "2026-12-21T12:00:00+00:00",
};

function sent(path: string): unknown[] {
  const calls = (fetch as unknown as { mock: { calls: [string, RequestInit?][] } }).mock.calls;
  return calls.filter(([url, init]) => url.endsWith(path) && init?.method === "PATCH")
    .map(([, init]) => JSON.parse(String(init!.body)));
}

it("corrects a note clicked in the tab, and shows the corrections first", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json(TWO)],
    "/api/transcriptions/j1/notes": [Response.json({ ...TWO, edited: MOVED })],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  await screen.findByText("Correct a note");
  await waitFor(() => expect(drawn.length).toBeGreaterThan(0));

  clickNote(0, 0, 6); // the first beat, on alphaTab's string 6 = our high e: E4
  const options = await screen.findByRole("group", { name: "Where E4 is played" });
  expect(options.querySelector('[aria-pressed="true"]')?.textContent).toBe("high e string, open");
  await user.click(screen.getByRole("button", { name: "B string, fret 5" }));

  expect(sent("/notes")).toEqual([{ positions: [{ string: 2, fret: 5 }, { string: 1, fret: 3 }] }]);
  expect(await screen.findByText("Saved.")).toBeDefined();
  expect(screen.getByRole("button", { name: /Your corrections/ }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByLabelText("Tab", { exact: true }).textContent).toBe("B|-5-|");
  expect(screen.getByRole("option", { name: /2\. G4 at 0\.50 s · deleted/ })).toBeDefined();
});

it("deletes a note, puts it back, and undoes all corrections", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json({ ...TWO, edited: MOVED })],
    "/api/transcriptions/j1/notes": [Response.json({ ...TWO, edited: MOVED })],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  await user.selectOptions(await screen.findByLabelText("Note"), "1"); // G4, deleted in the corrections
  await user.click(screen.getByRole("button", { name: "Put it back" }));
  await user.selectOptions(screen.getByLabelText("Note"), "0");
  await user.click(screen.getByRole("button", { name: "Delete this note" }));
  await user.click(screen.getByRole("button", { name: "Undo all my corrections" }));
  expect(sent("/notes")).toEqual([
    { positions: [{ string: 2, fret: 5 }, { string: 1, fret: 3 }] }, // G4 back where Fretly put it
    { positions: [null, null] },
    { positions: null },
  ]);
});

it("says why a correction wasn't saved", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json(TWO)],
    "/api/transcriptions/j1/notes": [Response.json({ error: { code: "invalid_edit", message: "Note 1 can't go there." } }, { status: 422 })],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  await user.selectOptions(await screen.findByLabelText("Note"), "0");
  await user.click(screen.getByRole("button", { name: "G string, fret 9" }));
  expect(await screen.findByText("Note 1 can't go there.")).toBeDefined();
  expect(screen.queryByRole("button", { name: /Your corrections/ })).toBeNull();
});

it("downloads whichever version is shown", async () => {
  const alternative = { ...TWO, tab: "B|-5-8-|", alternatives: undefined };
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json({ ...TWO, alternatives: [alternative], edited: MOVED })],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  const links = () => screen.getByRole("group", { name: "Download this version" }).querySelectorAll("a");
  await screen.findByRole("group", { name: "Download this version" });
  expect([...links()].map((a) => new URL(a.href).search)).toEqual([
    "?format=txt&version=edited", "?format=midi&version=edited", // the corrections are shown first
  ]);
  await user.click(screen.getByRole("button", { name: /Option 2/ }));
  expect(new URL(links()[1].href).search).toBe("?format=midi&version=option-2");
  expect(new URL(links()[1].href).pathname).toBe("/api/transcriptions/j1/export");
  expect(screen.getByText(/Download “Option 2”/)).toBeDefined();
});

it("plays the chosen note of the recording", async () => {
  const played: number[] = [];
  vi.stubGlobal(
    "Audio",
    class extends EventTarget {
      readyState = 1; // the length is known at once
      currentTime = 0;
      pause() {}
      async play() {
        played.push(this.currentTime);
      }
    },
  );
  URL.createObjectURL = vi.fn(() => "blob:recording");
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json(TWO)],
    "/api/transcriptions/j1/recording": [new Response(new Uint8Array([1]))],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  await user.selectOptions(await screen.findByLabelText("Note"), "1"); // G4 at 0.50 s
  await user.click(screen.getByRole("button", { name: "▶ Hear this note" }));
  expect(await screen.findByText("Playing…")).toBeDefined();
  expect(played).toEqual([0.2]);
});

it("has nothing to correct when no notes were found", async () => {
  serve({
    "/api/transcriptions/j1": [Response.json(job("completed"))],
    "/api/transcriptions/j1/result": [Response.json({ ...RESULT, tab: "e|--|", notes: [], beats: [], removed: {}, detected: 0 })],
  });
  render(<JobProgress id="j1" />);
  expect(await screen.findByText(/No notes to correct/)).toBeDefined();
  expect(screen.queryByText("Correct a note")).toBeNull();
});

it("deletes the recording and tab once asked twice, and says why when it can't", async () => {
  serve({
    "/api/transcriptions/j1": [
      Response.json(job("completed")),
      Response.json({ error: { code: "storage_unavailable", message: "The recording can't be deleted right now." } }, { status: 503 }),
      new Response(null, { status: 204 }),
    ],
    "/api/transcriptions/j1/result": [Response.json(TWO)],
  });
  const user = userEvent.setup();
  render(<JobProgress id="j1" />);
  await user.click(await screen.findByRole("button", { name: "Delete them now" }));
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  await user.click(screen.getByRole("button", { name: "Delete them now" }));
  await user.click(screen.getByRole("button", { name: "Yes, delete" }));
  expect(await screen.findByText("The recording can't be deleted right now.")).toBeDefined();

  await user.click(screen.getByRole("button", { name: "Yes, delete" }));
  expect(await screen.findByText(/Deleted: the recording, its tab and your corrections/)).toBeDefined();
  const deletes = vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === "DELETE");
  expect(deletes).toHaveLength(2); // nothing sent for the first try, which was cancelled
  expect(document.title).toBe("riff.m4a · Fretly");
});
