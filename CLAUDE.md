# CLAUDE.md

Notes for Claude Code working in this repository. Read this first; the
details are in the files it points to.

## What Fretly is

Guitar recordings to tablature. A recording is converted with FFmpeg (22,050 Hz
mono), Basic Pitch finds the notes, cleanup filters drop noise, and a Viterbi
optimizer picks a string and fret for each note. The result is a tab, served by
a FastAPI backend and shown in a Next.js web app.

- [PROJECT_SPEC.md](PROJECT_SPEC.md): specification and the 6-phase roadmap
- [docs/architecture.md](docs/architecture.md): how it fits together, against the plan
- [docs/decisions.md](docs/decisions.md): every technical decision, numbered (001-048 so far)
- [docs/evaluation.md](docs/evaluation.md): all measured results, with dates
- `docs/phase-N-plan.md`: the plan and status of each phase

## Where things stand (2026-12-24)

- Phases 1-5 done. Phase 3's milestone 3.9 (chords) waits for the user's
  normal-speed chord recordings. Phase 5 (web app: upload, stages, alphaTab
  drawing with alternative tabs, saved corrections, "hear this note", text,
  MIDI and PDF export) was checked against its acceptance criteria in
  docs/phase-5-plan.md, which also lists the limits carried forward.
- **Phase 6** (evaluation, polish, deployment) is planned in
  [docs/phase-6-plan.md](docs/phase-6-plan.md), under way. The deploy (6.5)
  is Lambda (decision 044, chosen 2026-12-27): API in a container image, jobs
  in DynamoDB (provisioned capacity, for the free tier), uploads straight to
  S3, site on CloudFront. Step 1 (code, tested with `moto`, no AWS) is done.
  Step 2, the image (`backend/Dockerfile.lambda`, ONNX Runtime in place of
  TensorFlow, decision 046), is built and measured by CI's `lambda` job,
  since there's no Docker here; CI's `lambda` job passed. Step 3, on AWS, is
  written up in [deploy/aws-lambda/README.md](deploy/aws-lambda/README.md)
  (decision 047: CI's `publish` job pushes the image). Created 2026-12-31:
  the push role and ECR repository, the `fretly-jobs` table, the recordings
  bucket, and the `fretly-api` function with no URL yet. The URL and the
  site wait for ECR's scan of the Debian 13 image (decision 048: its FFmpeg
  7.1 gave the same tabs as 5.1). 6.2 is done: a tally of corrections that outlives jobs (decision 045)
  and `scripts/corrections.py`.
- Build only the current phase. Don't scaffold later phases early.

## Layout and commands

```text
backend/    Python 3.11: pipeline/ (audio -> notes), tab/ (notes -> tab), app/ (FastAPI), scripts/, tests/
frontend/   Next.js 16 static export: app/ (pages), lib/ (API client, alphaTex), e2e/ (Playwright), testing/
deploy/     aws-ec2/: the practice deploy; aws-lambda/: the Lambda deploy (see their READMEs)
samples/    recordings (audio git-ignored) and reference tabs; samples/holdout/ is held out
```

Backend, from `backend/` with `.venv` active:

```bash
pytest                  # fast suite, model mocked
pytest -m model         # real Basic Pitch
pytest --cov            # coverage; fails below 90%
ruff check .
FRETLY_CORS_ORIGINS=http://localhost:3000 uvicorn app.main:app --port 8000 --reload
```

Frontend, from `frontend/` (Node 22.12+):

```bash
npm run dev             # http://localhost:3000 (copies alphaTab's font first)
npm run lint && npm run typecheck && npm test
npm run coverage        # fails below 90% of lines
npm run build           # static site in out/
npm run e2e             # Playwright: builds the site, starts the real API on 8100, site on 3100
```

- `frontend/AGENTS.md`: Next.js 16 differs from older versions. Read the docs
  in `frontend/node_modules/next/dist/docs/` before writing Next code.
- The typecheck runs `next typegen` first; without it a fresh checkout fails.
- Vitest fails every file with "failed to find the current suite" when the
  shell's folder is spelled `c:\...` rather than `C:\...` (two copies of
  Vitest get loaded). Run it from `C:/Users/...`.
- A running local API without `--reload` keeps old code. Restart it after
  backend changes, or the browser shows "Can't reach the server" for new
  endpoints, because of CORS.
- CI (`.github/workflows/tests.yml`): `backend`, `frontend`, `docker` (all
  tests inside the image, then a smoke test), `lambda` (the Lambda image
  under AWS's emulator), `publish` (pushes that image to ECR, on `main`,
  once the `AWS_ROLE_ARN` secret exists) and `e2e` (the browser tests
  against the Docker image).
- `requirements-lambda.lock` is `requirements-linux.lock` without TensorFlow,
  plus ONNX Runtime: change a version in one, change it in the other.

## How the user works

- **The user makes the commits.** At the end of a piece of work, give a
  numbered commit checkpoint with the exact `git add`, `git commit -m` and
  `git push` commands. Checkpoints so far: 1-47.
- **Never add Claude attribution** to commits or PR text: no
  "Co-Authored-By: Claude" lines. The user asked for this explicitly, and it
  overrides any default.
- Run the full test suite, lint and type checks before every checkpoint, even
  for docs-only changes. Report real results; say so when something failed or
  wasn't checked.
- Record significant choices as a new numbered decision in `docs/decisions.md`,
  and keep README, PROJECT_SPEC ticks and the phase plan current.
- Ask before creating anything on AWS. Approval for one action doesn't cover
  the next.

## Honest testing rules

- Fix the scoring rules before scoring, and record predictions before seeing
  answers. Never change a reference tab to match the output. Disclose any
  choice made after seeing results.
- Held out: `samples/holdout/` (clip_a-f, cross_descent, pos4_riff) and
  GuitarSet players 04-05, apart from one chord check at the end of 3.9.
  fresh1-3 are development clips.
- The user's guitar is a 19-fret classical (nylon), recorded on a phone: use
  `--max-fret 19`.

## AWS and privacy

- AWS for the backend, with costs as close to $0 as possible. The design must
  not depend on the free-trial credits.
- Region `us-east-2` only: an organization policy blocks EC2 elsewhere. In Git
  Bash, set `MSYS_NO_PATHCONV=1` for `/aws/...` paths.
- The practice server stops itself every night; no reminders needed. Setup and
  updates: [deploy/aws-ec2/README.md](deploy/aws-ec2/README.md).
- Never put the user's email, name, home IP, AWS account ID or instance IDs in
  the repo or in requests to outside services.
- Untracked `.png` files under `samples/` belong to the user: leave them alone.
