# Fretly web app

The browser front end for Fretly: upload a recording, follow its job, see
the tab. Next.js 16 with TypeScript, built as a static site (decision 038).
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
| `npm run build` | the static site, in `out/` |

Pages are in `app/`: the upload form on `/`, and a job's progress and tab on
`/job?id=…`. `lib/api.ts` is the typed API client; `lib/saved-settings.ts`
keeps the form's choices in this browser (`localStorage`).
