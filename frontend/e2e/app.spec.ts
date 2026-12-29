// The web app and the API together, in a real browser: the paths a user
// takes. Details are left to the Vitest and pytest suites; these check that
// the pieces fit (decision 039).
import { readFileSync } from "node:fs";

import { expect, type Page, test } from "@playwright/test";

import { toneWav } from "./tone";

/** Our error messages. Next.js adds an empty alert of its own, which announces page changes. */
const alert = (page: Page) => page.getByRole("alert").filter({ hasText: /\S/ });

// toneWav makes a new file each time: the API hands back an earlier tab for
// the same file and settings, and these tests are about making one.
const RECORDING = { name: "three-notes.wav", mimeType: "audio/wav", buffer: toneWav([57, 60, 64]) };

test("a recording goes from upload to tab", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("status")).toHaveText(/Server (ready|is starting)/);

  await page.getByLabel("Recording").setInputFiles(RECORDING);
  await expect(page.locator("audio")).toBeVisible(); // the preview
  await page.getByLabel("Highest fret on your guitar").fill("19");
  await page.getByRole("button", { name: "Make the tab" }).click();

  await expect(page).toHaveURL(/\/job\?id=[0-9a-f]{32}$/);
  await expect(page.getByRole("heading", { name: "three-notes.wav" })).toBeVisible();
  await expect(page.getByText(/frets up to 19/)).toBeVisible();

  // alphaTab draws it (decision 040); the first time includes loading the model.
  const sheet = page.getByLabel("Tablature");
  await expect(sheet).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });
  expect(await sheet.locator("svg text, svg path").count()).toBeGreaterThan(0); // drawn, not empty
  await page.getByText("Text version").click();
  const tab = page.getByLabel("Tab", { exact: true });
  await expect(tab).toBeVisible();
  const lines = (await tab.textContent())!.trim().split("\n");
  expect(lines.map((line) => line.slice(0, 2))).toEqual(["e|", "B|", "G|", "D|", "A|", "E|"]);
  expect(lines.join("")).toMatch(/\d/); // at least one fret number
  await expect(page.getByText(/\d+ notes placed/)).toBeVisible();
  await expect(page.getByText(/this is the earlier tab/)).toHaveCount(0); // made now, not from the cache
});

test("a file of the wrong type is refused before upload", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hi") });
  await expect(alert(page)).toHaveText(/Unsupported file type/);
  await expect(page.getByRole("button", { name: "Make the tab" })).toBeDisabled();
});

test("the server's reason is shown when it refuses a recording", async ({ page }) => {
  await page.goto("/");
  const broken = { name: "broken.wav", mimeType: "audio/wav", buffer: Buffer.from("RIFF0000WAVEnot really audio") };
  await page.getByLabel("Recording").setInputFiles(broken);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(alert(page)).toBeVisible();
  await expect(alert(page)).not.toHaveText(/Can't reach|Something went wrong/); // the API's own message
  await expect(page).toHaveURL(/\/$/);
});

test("the settings are remembered after a reload", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Highest fret on your guitar").fill("17");
  await page.getByText("Advanced").click();
  await page.getByLabel("Playing style").selectOption("lead");
  await page.reload();
  await expect(page.getByLabel("Highest fret on your guitar")).toHaveValue("17");
  await expect(page.getByLabel("Playing style")).toHaveValue("lead");
});

test("an unknown job says so", async ({ page }) => {
  await page.goto("/job?id=0123456789abcdef0123456789abcdef");
  await expect(alert(page)).toHaveText("No transcription with that ID.");
});

test("another way to play it can be picked", async ({ page }) => {
  // G3 A3 B3 C4 D4 E4: playable in open position and higher up the neck.
  const scale = { name: "scale.wav", mimeType: "audio/wav", buffer: toneWav([55, 57, 59, 60, 62, 64], 0.6) };
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(scale);
  await page.getByRole("button", { name: "Make the tab" }).click();
  const sheet = page.getByLabel("Tablature");
  await expect(sheet).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });

  const choices = page.getByRole("group", { name: "Ways to play this" }).getByRole("button");
  expect(await choices.count()).toBeGreaterThan(1);
  await page.getByText("Text version").click();
  const first = await page.getByLabel("Tab", { exact: true }).textContent();
  await choices.nth(1).click();
  await expect(choices.nth(1)).toHaveAttribute("aria-pressed", "true");
  await expect(sheet).toHaveAttribute("aria-busy", "false");
  await page.getByText("Text version").click();
  await expect(page.getByLabel("Tab", { exact: true })).not.toHaveText(first!); // a different tab for the same notes
});

test("a note can be corrected, and the correction is saved", async ({ page }) => {
  // One E4: Fretly puts it on the open high e string; move it to the B string, fret 5.
  const note = { name: "one-note.wav", mimeType: "audio/wav", buffer: toneWav([64]) };
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(note);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(page.getByLabel("Tablature")).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });

  await page.getByLabel("Note", { exact: true }).selectOption({ index: 1 });
  await page.getByRole("button", { name: "B string, fret 5" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Your corrections/ })).toHaveAttribute("aria-pressed", "true");

  await page.reload(); // saved on the server, not just on the page
  await expect(page.getByRole("button", { name: /Your corrections/ })).toHaveAttribute("aria-pressed", "true");
  await page.getByText("Text version").click();
  await expect(page.getByLabel("Tab", { exact: true })).toContainText("B|-5-|");
});

test("the tab downloads as text and as MIDI", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(RECORDING);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(page.getByLabel("Tablature")).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });

  const [text] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Text (.txt)" }).click()]);
  expect(text.suggestedFilename()).toBe("three-notes-tab.txt");
  const content = readFileSync((await text.path())!, "utf8");
  expect(content.split("\n").map((line) => line.slice(0, 2))).toEqual(["e|", "B|", "G|", "D|", "A|", "E|"]);

  const [midi] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "MIDI (.mid)" }).click()]);
  expect(midi.suggestedFilename()).toBe("three-notes-tab.mid");
  expect(readFileSync((await midi.path())!).subarray(0, 4).toString()).toBe("MThd"); // a standard MIDI file

  await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeVisible();
});

test("a note of the recording can be heard", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(RECORDING);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(page.getByLabel("Tablature")).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });

  await page.getByLabel("Note", { exact: true }).selectOption({ index: 2 });
  await page.getByRole("button", { name: "Hear this note" }).click();
  // The browser fetched the recording from the API, decoded it and started playing.
  await expect(page.getByRole("status").filter({ hasText: "Playing…" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /Playing|can't|no longer/ })).toHaveCount(0); // then stopped
});

test("a recording with no notes in it gives an empty tab, not an error", async ({ page }) => {
  const silence = { name: "silence.wav", mimeType: "audio/wav", buffer: toneWav([], 2) };
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(silence);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(page.getByLabel("Tablature")).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });
  await expect(page.getByText(/^0 notes placed/)).toBeVisible();
  await expect(page.getByText(/No notes to correct/)).toBeVisible(); // in place of an editor with nothing in it
  await expect(alert(page)).toHaveCount(0);
});

test("a recording and its tab can be deleted", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Recording").setInputFiles(RECORDING);
  await page.getByRole("button", { name: "Make the tab" }).click();
  await expect(page.getByLabel("Tablature")).toHaveAttribute("aria-busy", "false", { timeout: 150_000 });
  await expect(page).toHaveTitle("three-notes.wav · Fretly");

  await page.getByRole("button", { name: "Delete them now" }).click();
  await page.getByRole("button", { name: "Yes, delete" }).click();
  await expect(page.getByText(/Deleted: the recording, its tab and your corrections/)).toBeVisible();
  await page.reload(); // gone from the server, not just from the page
  await expect(alert(page)).toHaveText("No transcription with that ID.");
});
