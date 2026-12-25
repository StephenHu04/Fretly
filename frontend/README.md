# Fretly web app

The browser front end for Fretly: upload a recording, follow its job, see
the tab, pick another way to play it, correct notes (and hear them), and
download it as text, MIDI or PDF. Next.js 16 with TypeScript, built as a static site (decision 038).
It only calls the backend API and runs no model itself.

Requires Node 22.12 or newer.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:3000
```

The API's address comes from `NEXT_PUBLIC_API_URL` (default
`http://127.0.0.1:8000`). The backend has to allow the web app's origin:

```bash
# in backend/, with the environment active
FRETLY_CORS_ORIGINS=http://localhost:3000 uvicorn app.main:app --reload
```

In PowerShell, set it first: `$env:FRETLY_CORS_ORIGINS = "http://localhost:3000"`.

| Command | What it does |
|---|---|
| `npm run lint` | ESLint |
| `npm run typecheck` | TypeScript, without output |
| `npm test` | Vitest (jsdom, Testing Library) |
| `npm run coverage` | the same, with coverage per file; fails below 90% of lines (CI runs this; an HTML report goes in `coverage/`) |
| `npm run build` | the static site, in `out/` |
| `npm run e2e` | browser tests: the built site and the real API together (Playwright) |

Pages are in `app/`: the upload form on `/`, and a job's progress and tab on
`/job?id=…`. alphaTab draws the tab (`app/job/tab-view.tsx`, from
`lib/alphatex.ts`); its font is copied into `public/alphatab/` before `dev`
and `build`. `lib/api.ts` is the typed API client; `lib/saved-settings.ts`
keeps the form's choices in this browser (`localStorage`). The editor is
`app/job/note-editor.tsx`, and `app/job/note-player.ts` plays a note of the
recording (decision 043).

## Browser tests

`npm run e2e` builds the site, serves it on port 3100 and starts the API from
`backend/.venv` on port 8100, with the real model. Then Chromium goes through
the main paths: upload to tab, a wrong file, an error from the API, saved
settings, an unknown job (decision 039). Before the first run, install the
browser once:

```bash
npx playwright install chromium
```

Set `E2E_API_URL` to test against an API that's already running (CI uses the
Docker image), or `E2E_PYTHON` to start it with a different Python.
