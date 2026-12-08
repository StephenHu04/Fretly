# Phase 4 plan — backend and background jobs

**Goal (PROJECT_SPEC.md):** expose the pipeline through an API. Uploading audio
returns a job ID at once; a worker makes the tab; the client asks for status
and the result; failures give safe, useful messages.

**Status:** started 2026-12-07, while milestone 3.9 (chords) waits for chord
recordings. 4.1 in progress.

**Approach.** Start with the simplest setup that works on one machine, as the
spec asks: FastAPI, a background thread, jobs in memory and files on local
disk. Redis, a task queue and PostgreSQL come in only when a milestone needs
them. The API calls the same pipeline as `scripts/make_tab.py`, so the
command line and the API always give the same tab.

## Milestones

### 4.1 Local API (in progress)
- FastAPI app in `backend/app/`.
- `POST /api/transcriptions`: upload one audio file. Its type, size and
  whether it decodes are checked before the job is created (400 with a code
  and message otherwise). Returns the job at once (202).
- `GET /api/transcriptions/{id}`, `.../status`, `.../result`.
- One background worker thread runs the jobs in order: validating →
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

### 4.2 Speed
- Load the model once per worker, not once per job (decision 008).
- Reuse results for identical uploads (SHA-256 of audio + settings; the
  transcription cache from `pipeline/run.py` is the starting point).

### 4.3 Settings per job
- Max fret (the player's guitar has 19), style, chords, sound profile.

### 4.4 Persistence and storage
- Jobs survive a restart (a database once that's needed).
- A storage layer for uploads and outputs; `DELETE /api/transcriptions/{id}`.
- `PATCH /api/transcriptions/{id}/tab` for the editor's corrections (Phase 5).

### 4.5 Scale, only if needed
- Redis with RQ or Celery for several workers; live progress over SSE.
- A load test (e.g. Locust): throughput and queue time against concurrency.

## Not in Phase 4
- Accounts, payments, the frontend (Phase 5), deployment (Phase 6).
