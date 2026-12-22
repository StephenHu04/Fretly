import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Suspense } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { checkFile, UploadForm } from "./upload-form";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const PROFILE_ID = "a".repeat(64);
const audio = (name = "riff.m4a", bytes = 10) => new File([new Uint8Array(bytes)], name, { type: "audio/mp4" });

beforeEach(() => {
  localStorage.clear();
  push.mockReset();
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.unstubAllGlobals());

async function renderForm() {
  await act(async () => {
    render(
      <Suspense fallback={null}>
        <UploadForm />
      </Suspense>,
    );
  });
  return screen.getByLabelText("Recording");
}

/** fetch that answers each call in turn, and records what was sent. */
function serve(...answers: Response[]) {
  const fetch = vi.fn(async () => answers.shift() ?? Response.json({}, { status: 500 }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

it("checks the file type, size and emptiness before upload", () => {
  expect(checkFile(audio("take.WAV"))).toBeNull();
  expect(checkFile(audio("notes.txt"))).toMatch(/Unsupported file type/);
  expect(checkFile(audio("noext"))).toMatch(/Unsupported file type/);
  expect(checkFile(audio("empty.wav", 0))).toMatch(/empty/);
  expect(checkFile(audio("huge.wav", 50 * 1024 * 1024 + 1))).toMatch(/50 MB/);
});

it("refuses a wrong file and keeps the button off", async () => {
  const input = await renderForm();
  fireEvent.change(input, { target: { files: [audio("notes.txt")] } });
  expect(screen.getByRole("alert").textContent).toMatch(/Unsupported file type/);
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "Make the tab" }).disabled).toBe(true);
});

it("sends the recording with the chosen settings, then opens the job", async () => {
  const fetch = serve(Response.json({ id: "job1" }, { status: 202 }));
  const user = userEvent.setup();
  const input = await renderForm();
  await user.upload(input, audio());
  expect(document.querySelector("audio")?.getAttribute("src")).toBe("blob:preview");

  const fret = screen.getByLabelText("Highest fret on your guitar");
  await user.clear(fret);
  await user.type(fret, "19");
  await user.selectOptions(screen.getByLabelText("Playing style"), "lead");
  await user.click(screen.getByLabelText(/Chords/));
  await user.click(screen.getByRole("button", { name: "Make the tab" }));

  await waitFor(() => expect(push).toHaveBeenCalledWith("/job?id=job1"));
  const body = (fetch.mock.calls[0] as unknown as [string, RequestInit])[1].body as FormData;
  expect(body.get("max_fret")).toBe("19");
  expect(body.get("style")).toBe("lead");
  expect(body.get("chords")).toBe("true");
  expect(body.get("profile")).toBeNull();
  expect((body.get("file") as File).name).toBe("riff.m4a");
});

it("remembers the settings for the next visit", async () => {
  const user = userEvent.setup();
  await renderForm();
  await user.selectOptions(screen.getByLabelText("Playing style"), "open");
  expect(JSON.parse(localStorage.getItem("fretly.settings")!).style).toBe("open");
});

it("starts from the saved settings", async () => {
  localStorage.setItem("fretly.settings", JSON.stringify({ maxFret: 19, style: "lead", chords: "bad" }));
  await renderForm();
  expect(screen.getByLabelText<HTMLInputElement>("Highest fret on your guitar").value).toBe("19");
  expect(screen.getByLabelText<HTMLSelectElement>("Playing style").value).toBe("lead");
  expect(screen.getByLabelText<HTMLInputElement>(/Chords/).checked).toBe(false);
});

it("shows the server's message when the upload is refused", async () => {
  serve(Response.json({ error: { code: "busy", message: "Too many recordings are waiting right now." } }, { status: 503 }));
  const user = userEvent.setup();
  await user.upload(await renderForm(), audio());
  await user.click(screen.getByRole("button", { name: "Make the tab" }));
  expect((await screen.findByRole("alert")).textContent).toMatch(/Too many recordings/);
  expect(push).not.toHaveBeenCalled();
});

it("stores a sound profile, sends its ID, and turns chords off", async () => {
  localStorage.setItem("fretly.settings", JSON.stringify({ chords: true }));
  const fetch = serve(Response.json({ id: PROFILE_ID, tuning: [], info: {} }), Response.json({ id: "job2" }, { status: 202 }));
  const user = userEvent.setup();
  const input = await renderForm();
  await user.upload(screen.getByLabelText("Sound profile"), new File(["{}"], "my-guitar.json", { type: "application/json" }));

  expect(await screen.findByText("my-guitar.json")).toBeDefined();
  const chords = screen.getByLabelText<HTMLInputElement>(/Chords/);
  expect(chords.checked).toBe(false);
  expect(chords.disabled).toBe(true);

  await user.upload(input, audio());
  await user.click(screen.getByRole("button", { name: "Make the tab" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/job?id=job2"));
  const body = (fetch.mock.calls[1] as unknown as [string, RequestInit])[1].body as FormData;
  expect(body.get("profile")).toBe(PROFILE_ID);
  expect(body.get("chords")).toBe("false");
});
