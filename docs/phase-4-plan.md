# Phase 4 plan — backend and background jobs

**Goal (PROJECT_SPEC.md):** expose the pipeline through an API. Uploading audio
returns a job ID at once; a worker makes the tab; the client asks for status
and the result; failures give safe, useful messages.

**Status:** started 2026-12-07, while milestone 3.9 (chords) waits for chord
recordings. 4.1 done 2026-12-07; 4.2 done 2026-12-09; 4.3 done
2026-12-10, with the sound profile 2026-12-21; 4.4 done 2026-12-21 except
saving the editor's corrections, which comes with Phase 5. 4.5 only if needed.
How it fits together: [architecture.md](architecture.md).

**Approach.** Start with the simplest setup that works on one machine, as the
spec asks: FastAPI, a background thread, jobs in memory and files on local
disk. Redis, a task queue and PostgreSQL come in only when a milestone needs
them. The backend will be deployed on AWS in Phase 6 (decision 030), so
storage is designed with that in mind. The API calls the same pipeline as `scripts/make_tab.py`, so the
command line and the API always give the same tab.

## Milestones

### 4.1 Local API ✅
- FastAPI app in `backend/app/`.
- `POST /api/transcriptions`: upload one audio file. Its type, size and
  whether it decodes are checked before the job is created (400 with a code
  and message otherwise). Returns the job at once (202).
- `GET /api/transcriptions/{id}`, `.../status`, `.../result`.
- One background worker thread runs the jobs in order: pending →
  preprocessing → transcribing → post-processing → optimizing the tab →
  completed, or failed from any stage.
- Jobs are kept in memory; uploads and outputs go under a local folder.
- Errors use one shape: `{"error": {"code": ..., "message": ...}}`. Pipeline
  errors keep their code and message; anything unexpected becomes
  `internal_error` with a generic message, and the details go to the server
  log only.
- Progress by polling (the spec allows it as a first step). Stages, not
  invented percentages.
- Tests run with the fake model, so CI still needs no TensorFlow.

### 4.2 Speed ✅
- The worker loads the model once, when the server starts
  (`pipeline.transcribe.load_model_predict`, decision 008). A failed load
  fails the jobs with `model_unavailable` and is tried again by the next job.
- An upload with the same bytes (SHA-256) as an earlier finished job gets that
  result at once, marked `cached`; failed jobs aren't reused. Kept in memory
  for now; since 4.3 the settings are part of the key.
- Measured on the dev laptop with the real model, upload to finished:
  `no_chord1` (5.6 s) 12 s before, 2.0 s now (the first job after start-up
  still pays about 1.5 s of TensorFlow warm-up); `no_chord4` (13.7 s) 0.34 s;
  `chords_1` (30 s) 0.50 s; a repeated upload 0.08 s.

### 4.3 Settings per job ✅
- ✅ `max_fret`, `style` and `chords` as form fields on the upload, checked
  before a job is made (`app/settings.py`). Checked against `make_tab.py` with
  the real model: identical tabs on three clips with five settings each.
- ✅ The sound profile (decision 037), the biggest gain in accuracy (46% to
  78% on the second blind test, decision 027). `POST /api/profiles` checks
  and stores it, and uploads name it by ID. With the real model, the API and
  `make_tab.py --profile` gave identical tabs on `no_chord1` and `no_chord4`.
  It doesn't work with chords yet.

### 4.4 Persistence and storage ✅ (the editor's part came with Phase 5)
- ✅ Jobs survive a restart: SQLite in the storage folder (decision 034).
  The cached results come from the same table, and jobs a restart cut off
  are marked failed (`interrupted`).
- ✅ Working files are deleted when their job finishes, and jobs with their
  recordings after 7 days; `DELETE /api/transcriptions/{id}` (decision 035).
- ✅ Limits: 10 unfinished jobs at a time, and oversized requests refused from
  their headers. A limit per user is still needed before the API is public.
- ✅ Recordings are kept in a local folder or S3 behind one interface, and
  `POST /api/transcriptions/{id}/remake` makes a new tab from one with other
  settings (decision 036).
- `PATCH /api/transcriptions/{id}/notes` for the editor's corrections: done in Phase 5 (decision 041).

### 4.5 Scale, only if needed
- Redis with RQ or Celery for several workers; live progress over SSE.
- A load test (e.g. Locust): throughput and queue time against concurrency.

## Not in Phase 4
- Accounts, payments, the frontend (Phase 5), deployment to AWS (Phase 6).
