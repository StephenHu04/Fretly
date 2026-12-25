# Architecture

What's built as of 2026-12-24 (Phases 1-5), next to the original plan. The plan is the
picture [ArchitectureWIP.png](../ArchitectureWIP.png) and section 2 of
[PROJECT_SPEC.md](../PROJECT_SPEC.md). The numbered decisions are in
[decisions.md](decisions.md).

## As built

```mermaid
flowchart LR
    web["Web app: Next.js static site, frontend/<br/>upload, stages, alphaTab drawing,<br/>options, corrections, hear a note,<br/>downloads (038-043)"]
    client["Other clients<br/>curl, /docs,<br/>smoke_test_api.py"]

    subgraph api["Backend: FastAPI, app/"]
        direction TB
        http["Endpoints<br/>upload, status, result, remake,<br/>delete, profiles, corrections,<br/>export, recording"]
        worker["One worker thread<br/>model loaded once (008)"]
        db[("SQLite<br/>jobs, results, profiles<br/>(034, 037)")]
        http -- "queue, at most 10 waiting" --> worker
        http <--> db
        worker --> db
    end

    store[("Recordings, kept 7 days (036)<br/>S3 on the server,<br/>a local folder otherwise")]

    subgraph pipeline["Pipeline: pipeline/ and tab/"]
        direction TB
        ffmpeg["FFmpeg<br/>mono 22.05 kHz WAV"] --> bp["Basic Pitch<br/>audio to notes"]
        bp --> clean["Cleanup filters<br/>ghosts, ringing strings,<br/>thumps, blips"]
        clean --> opt["String and fret optimizer<br/>Viterbi over hand positions,<br/>chords, sound profile"]
        opt --> render["Plain-text tab, beats,<br/>alternatives, metrics;<br/>MIDI export"]
    end

    web -- "upload, corrections (CORS)" --> http
    web -. "poll the job, fetch result,<br/>downloads, recording" .-> http
    client -- "upload (form)" --> http
    http <--> store
    worker --> pipeline
```

- **One process does everything.** The upload is checked first: type, size,
  whether it decodes, length. Then it goes to the worker thread, which runs
  the jobs one at a time with the model kept loaded. A job takes under a
  second for a 5-30 s clip.
- **Progress is polled.** The web app asks for the job once a second and
  shows its stage (preprocessing, transcribing, ...), not a percentage.
- **The browser draws, the backend decides.** The backend makes the tab, the
  alternatives, checks corrections and writes the exports. The web app turns
  the notes and beats into alphaTex for alphaTab to draw, and runs no model
  (038, 040).
- **The same pipeline runs on the command line:** `scripts/make_tab.py` and
  the API give the same tab for the same settings.
- **Files are short-lived.** Working files go when a job finishes, and jobs
  and recordings after 7 days (035, 036).

## Where it runs

```mermaid
flowchart LR
    dev["Laptop<br/>git push"] --> gh["GitHub Actions<br/>tests, then the Docker image<br/>with the real model (032)"]
    dev -- "AWS CLI" --> ssm["Systems Manager<br/>runs update.sh"]

    subgraph aws["AWS us-east-2 (033)"]
        ec2["EC2 t3.small<br/>Docker: the API on port 80<br/>volume: SQLite"]
        s3[("S3 bucket<br/>recordings, private,<br/>expire after 7 days")]
        sched["EventBridge Scheduler<br/>stops the instance<br/>at 23:59 Pacific"]
        ec2 -- "IAM role, recordings/ only" --> s3
        sched -. "stop" .-> ec2
    end

    ssm --> ec2
    you["Your browser<br/>(one IP allowed)"] -- "HTTP" --> ec2
```

It's a practice deploy: only the owner's IP can reach it, and there's no
HTTPS. It runs the API only, updated by hand (`update.sh`); the web app runs
locally for now, and where it's hosted is Phase 6 (030). See [deploy/aws-ec2/README.md](../deploy/aws-ec2/README.md).

## Plan against what's built

| In the plan | Now | Why |
|---|---|---|
| React / Next.js frontend, recording, playback, settings | Built: upload with a preview, the settings (remembered), stages, "hear this note". No microphone recording or full playback | 038, 043 |
| FastAPI | Built | |
| Redis job queue | One worker thread in the API process | One model in memory is the limit, and one worker keeps up (007, 008). Redis comes if several workers are needed (milestone 4.5) |
| PostgreSQL | SQLite | One server; the job store is one class, so it can be swapped (034) |
| S3 | Built, for recordings | 036 |
| FFmpeg preprocessing | Built | |
| Demucs stem isolation | Not used | Recordings are solo guitar so far |
| Basic Pitch | Built, kept loaded | 008 |
| MIDI cleanup | Built: six filters; the ones that assume single notes are off in chord mode | 009, 011, 013, 014, 020, 024, 029 |
| Rhythm quantization | Not yet | The tab has evenly spaced columns, no rhythm |
| String and fret optimizer (Viterbi) | Built, with chords, sound profiles, styles and alternatives | 010, 012, 015-019, 021, 023, 025, 026, 028 |
| alphaTab player, synced playback, editable tab | alphaTab draws the tab; notes are corrected by clicking them, and saved on the server. Its player isn't used: no synced playback | 040, 041, 043 |
| Export: PDF, MIDI, TXT | Built: text and per-string MIDI from the backend, PDF through alphaTab's print view | 042 |
| Status by WebSockets / SSE | Polling | The spec allows polling first; SSE is in milestone 4.5 |
