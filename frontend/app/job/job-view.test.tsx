import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { Job, Stage } from "@/lib/api";

import { JobProgress, JobView } from "./job-view";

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
