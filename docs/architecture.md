# Architecture

What's built as of 2026-12-21, next to the original plan. The plan is the
picture [ArchitectureWIP.png](../ArchitectureWIP.png) and section 2 of
[PROJECT_SPEC.md](../PROJECT_SPEC.md). The numbered decisions are in
[decisions.md](decisions.md).

## As built

```mermaid
flowchart LR
    client["Client<br/>browser at /docs, curl,<br/>smoke_test_api.py<br/>(no frontend yet)"]

    subgraph api["Backend: FastAPI, app/"]
        direction TB
        http["Endpoints<br/>upload, status, result,<br/>remake, delete, profiles"]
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
        opt --> render["Plain-text tab<br/>and playability metrics"]
    end

    client -- "upload (form)" --> http
    client -. "poll status, fetch result" .-> http
    http <--> store
    worker --> pipeline
```

- **One process does everything.** The upload is checked first: type, size,
  whether it decodes, length. Then it goes to the worker thread, which runs
  the jobs one at a time with the model kept loaded. A job takes under a
  second for a 5-30 s clip.
- **Progress is polled.** The client asks `/status` and gets the stage
  (preprocessing, transcribing, ...), not a percentage.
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
HTTPS. See [deploy/aws-ec2/README.md](../deploy/aws-ec2/README.md).

## Plan against what's built

| In the plan | Now | Why |
|---|---|---|
| React / Next.js frontend, recording, playback, settings | Not started (Phase 5). The API has the settings, and keeps recordings for playback | Phase 5 |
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
| alphaTab player, synced playback, editable tab | Not yet (Phase 5) | |
| Export: PDF, MIDI, TXT | Text tab only; MIDI comes out of transcription | |
| Status by WebSockets / SSE | Polling | The spec allows polling first; SSE is in milestone 4.5 |
