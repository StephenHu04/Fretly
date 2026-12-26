# Phase 5 plan: web app and tab editor

**Goal (PROJECT_SPEC.md):** make Fretly usable in a browser. Upload a
recording, follow its job, see the tab, correct it, save the corrections and
export it. The browser never runs the model.

**Status:** done 2026-12-24 (started 2026-12-21). 5.1 to 5.6 done, 5.6 as "hear this note" only. The acceptance check is below.

**Approach.**
- **Stack:** Next.js 16 with TypeScript, as the spec recommends, in
  `frontend/`. It's built as a static site (`output: "export"`), so it needs
  no server of its own. It could go on S3 and CloudFront later for close to
  $0, and the frontend's host is still undecided (decision 030). Decision 038.
- **The backend does the work.** It keeps the tab logic: rendering, checking
  corrections, export. The frontend only calls the API, so the command line,
  the API and the browser can't disagree.
- **Each milestone works end to end** and has tests: Vitest for the frontend,
  pytest for any new backend endpoints, and a Playwright browser test for its
  path through the real API (decision 039). CI adds a frontend job: lint, type
  check, tests and the build.

## Milestones

### 5.1 Skeleton ✅
- `frontend/`: Next.js, TypeScript, ESLint, Vitest with Testing Library.
- A typed API client for the endpoints that exist. The API's address comes
  from `NEXT_PUBLIC_API_URL`.
- The backend allows the frontend's origin (CORS), set by
  `FRETLY_CORS_ORIGINS`; none by default.
- CI: a `frontend` job.

### 5.2 Upload and progress ✅
- Choose a file (or drop it), hear it before sending, and choose the
  settings: max fret, style, chords, sound profile.
- Submit, then show each stage while polling the job once a second (the job
  rather than `/status`, as it also has the file name, settings and error).
  Failures show the API's message; a busy server says to try again. If the
  server drops out, the page keeps trying.
- The settings are remembered in the browser. The job page is `/job?id=…`, so
  it can be reloaded or bookmarked. Until 5.3 it shows the text tab.

### 5.3 Tab display (alphaTab) ✅
- The backend returns which notes sound together (`beats`), and the browser
  turns them into alphaTex, alphaTab's text format. Chords share a beat. (The
  plan had the backend write alphaTex; decision 040 says why it moved.)
- Up to two other ways to play the same notes, to pick from, in place of
  guessing a style up front (decision 040). The style dropdown is under
  "Advanced".
- There's no rhythm yet (no quantization), so every beat has the same length,
  as in the text tab. That's a known limit, stated in the UI.
- alphaTab draws it in the browser. The text tab stays as a fallback.

### 5.4 Corrections ✅
- Click a note to choose another string and fret for it (only positions that
  play its pitch), or delete a stray note.
- `PATCH /api/transcriptions/{id}/notes` saves them. The backend checks every
  position, then remakes the tab text, columns and metrics. The corrections
  are kept beside Fretly's tab, as "Your corrections" (decision 041).

### 5.5 Export ✅
- Text tab (`.txt`) and MIDI with each string on its own channel, both made
  by the backend, for whichever version is shown. PDF through alphaTab's print
  view, which prints cleanly (decision 042).

### 5.6 Playback ✅ (hear this note)
- "▶ Hear this note" in the editor plays the recording around the chosen
  note. The browser downloads the recording from the backend once, on the
  first press, while it's kept (7 days, decision 036). Decision 043.
- Not built: playing the whole recording with a moving highlight, and
  recording from the microphone. Both can come later if wanted.

## Acceptance (checked 2026-12-24)

The spec's five criteria, each with the test that shows it. The Playwright
tests run in Chromium against the real API and the real Basic Pitch model, in
CI too (job `e2e`, against the Docker image).

| Criterion | Shown by |
|---|---|
| A user can upload a recording without using the terminal | e2e "a recording goes from upload to tab": choose the file, hear it, set the max fret, send it |
| The UI reports job progress and failure states | The stages as they happen (Vitest "shows each stage, then the tab"). Refused files: e2e "a file of the wrong type…" and "the server's reason is shown…". A job that fails while running: Vitest "shows why a job failed", with the API's error shape (pytest). An unknown job, a server that drops out, a busy server: e2e and Vitest |
| A completed job displays tablature | e2e: alphaTab draws it, the text tab has six strings and fret numbers. A recording with no notes gives an empty tab and a hint, not an error |
| A user can make and save a basic correction | e2e "a note can be corrected…": move a note, then reload and it's still moved |
| At least one export path works end to end | e2e "the tab downloads as text and as MIDI": the files are checked. PDF through the print view, checked by hand (decision 042) |

**On a real recording.** The same path once by hand, in a Playwright script
not kept in the repo, on `no_chord1.m4a`, a phone recording and a
development clip:
- 11 notes placed, 2 of 13 removed as noise.
- Fretly's choice plus two options, around frets 9 and 14.
- Hear note 3, move it, saved; the download was `no_chord1-tab-edited.txt`.

**Polish after the check (2026-12-25),** from screenshots of every page at
desktop and phone widths, light and dark:
- The tab hides alphaTab's "4/4": four beats to a bar is only the layout,
  not a time signature that was heard.
- The note being corrected has a ring around it in the tab, drawn over
  alphaTab's note positions, so there's nothing to redraw. On a phone,
  clicking a note scrolls the editor into view.
- "Delete them now" deletes the recording and tab from the server, after a
  second click to confirm; the page says they're otherwise kept 7 days.
- The sound profile moved under "Advanced", with a proper button. There's a
  hint under the fret box (classical guitars usually have 19), and the server
  status is a small badge. Downloads look like buttons, and the browser tab
  shows the recording's name.

**Totals at the end of Phase 5:** backend 487 tests, 96% coverage; frontend
63 Vitest tests, 97% of lines; 11 Playwright tests.

**Known limits, carried to Phase 6:**
- No rhythm: notes are spaced evenly (quantization is a pipeline change).
- Anyone with a job's link can see, edit and download it, and there are no
  rate limits. Fine for the practice deploy, which only the owner's IP can
  reach. Needed before going public.
- The web app isn't deployed anywhere yet: it runs locally against a local
  API, or against the practice server.
- The MIDI file hasn't been opened in Guitar Pro or MuseScore.
- Not built: playback with a moving highlight, recording from the
  microphone, adding a missed note.

## Not in Phase 5
- Accounts, a public deploy, HTTPS (Phase 6).
- Rhythm quantization: a pipeline change, not a UI one.
