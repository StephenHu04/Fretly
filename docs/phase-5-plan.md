# Phase 5 plan: web app and tab editor

**Goal (PROJECT_SPEC.md):** make Fretly usable in a browser. Upload a
recording, follow its job, see the tab, correct it, save the corrections and
export it. The browser never runs the model.

**Status:** started 2026-12-21. 5.1 to 5.6 done (5.6 as "hear this note" only).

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

## Not in Phase 5
- Accounts, a public deploy, HTTPS (Phase 6).
- Rhythm quantization: a pipeline change, not a UI one.
