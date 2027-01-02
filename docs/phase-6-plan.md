# Phase 6 plan: evaluation, polish and deployment

**Goal (PROJECT_SPEC.md):** make the project demonstrable and credible:
measured honestly, running somewhere other people can use it, and documented,
limits included.

**Status:** planned 2026-12-25, not started. Deploy approach chosen
2026-12-27: Lambda (option C below, decision 044).

## Where it starts from

Much of the spec's Phase 6 list was done in earlier phases:

| Spec task | Already done | Still to do |
|---|---|---|
| Small evaluation set with reference tabs | 8 phone clips, 6 blind clips, GuitarSet annotations (evaluation.md) | Timed references, for onsets (6.1) |
| Note precision, recall, pitch, onsets | Precision and recall on the phone clips | Pitch and onset accuracy, F1, raw model against cleaned up (6.1) |
| String and fret agreement | GuitarSet 52.4% held out, phone clips 83% in tab | End to end on GuitarSet audio (6.1) |
| Processing time | 0.3-0.5 s per job on the laptop | On the deployed server, cold start included (6.5) |
| Tests for invalid files and failed jobs | pytest, Vitest and Playwright cover them | Only gaps found along the way |
| Logging and observability | Errors logged, nothing per job | 6.3 |
| Architecture and tradeoffs | architecture.md, decisions 001-043 | Keep current; add the deploy |
| Deploy frontend and backend | Practice API on EC2, owner's IP only, HTTP | 6.4, 6.5 |
| Demo GIF in the README | - | 6.6 |
| Limitations, honestly | Scattered over the plans | One list (6.6) |
| GuitarSet evaluation | Fret choice, solo and chords (annotations only) | Audio through the whole pipeline (6.1) |
| Error attribution | Phone clips: "frets given the right notes" against "in tab" | GuitarSet (6.1) |
| Which corrections users make | Corrections are saved (decision 041) | Count them (6.2) |
| Stretch: learn the optimizer's weights | - | 6.7, only if time allows |

## Milestones

### 6.1 Evaluation with timed references
The phone clips' reference tabs have no times, so onset accuracy needs
GuitarSet's audio. Its annotations are already used; the audio would be a new
download (the mono microphone recordings, from the same Zenodo record; check
size and license first).
- **Fixed before scoring** (written into evaluation.md and committed before
  any results):
  - A note counts as found when the pitch matches to the semitone and the
    onset is within 50 ms, each reference note matched at most once. These
    are the usual transcription-scoring rules (as in `mir_eval`).
  - Scored: precision, recall, F1, and how far off the matched onsets are.
- **Raw against cleaned up:** the model's notes before and after the cleanup
  filters, to show what the filters gain and cost.
- **Error attribution:** the optimizer run on GuitarSet's own notes and on the
  model's notes. The difference is what transcription costs the tab; what's
  left is fret choice.
- **Held out:** players 00-03 for development. Players 04-05's audio has never
  been through the model, so it's held out for these scores, and scored once
  at the end, with predictions committed first. (Their single-note fret
  choice is used up, decision 018; their chord fret choice stays kept for
  3.9's final check.)
- Solo passages and chords (comp) scored separately.
- A fixed regression check: `evaluate.py` totals on the 8 phone clips, with
  today's numbers as the floor, run by hand before each checkpoint that
  touches the pipeline. It can't run in CI, because the audio isn't in the
  repo.

### 6.2 What corrections show ✅ (the tally and the script; the findings wait for data)
- `scripts/corrections.py` counts saved corrections: the most common moves
  (from which string and fret to which), open strings to fretted and back,
  up or down the neck, deleted notes by pitch, by playing style.
- The corrections are kept in a small tally that outlives the jobs (the user
  agreed 2026-12-27, decision 045): pitch and positions only, no audio, file
  name or tab. Deleting a job deletes its rows, as the site promises.
- Honest scope: so far the corrections are the user's own, a small sample.
  The script shows patterns to check, not conclusions.

### 6.3 Logging and observability
- One structured (JSON) log line per job: id, size and length of the
  recording, time per stage, notes found and kept, outcome. No file names, no
  audio.
- A log line per request: method, path, status, time. No query strings, which
  can hold job ids.
- `/api/health` reports the version (git commit) it runs.
- Where the logs go depends on 6.5: Docker's logs with rotation on EC2 ($0),
  or CloudWatch Logs with a short retention on Lambda (inside the free
  allowance at this volume).

### 6.4 Safe to open up
Before anyone but the owner can reach the API:
- HTTPS everywhere.
- Rate limits per client: uploads per hour, requests per minute. The queue
  limit (10 waiting) and the size limits already exist.
- CORS allows only the site's address.
- The job id stays the key to a job: 128 random bits, never listed. That's
  stated in the docs, with what it means: anyone you give the link can see,
  edit, download and delete the tab.
- A spending alert at $1 (the budget exists; check it still alerts).
- A short privacy note on the site: what's kept, for how long, and how to
  delete it.
- FFmpeg, which reads every upload: ECR's scan of the Lambda image found
  3 critical and 99 high findings in Debian 12's FFmpeg 5.1 (2026-12-31,
  decision 046), and the server image has the same. Options: Debian 13's
  FFmpeg 7.1 (tabs on the development clips checked again first), or an
  FFmpeg built with only the formats Fretly takes.
  - The check, set 2027-01-01 before running it: the 13 development clips
    (`samples/audio_clips` and fresh1-3; no held-out clip) go through the
    whole pipeline with FFmpeg 5.1 (what the server runs now) and 7.1, with
    Windows builds of each, as the laptop has no Docker. **7.1 is taken if
    every clip's tab and both alternatives are the same as with 5.1.** If
    any differ, nothing changes until the user has seen which and how. The
    laptop's FFmpeg 9.0.2 runs too, for reference only. Prediction: the same
    tabs on all 13, since the AAC decoder and resampler change little.
  - Result (2027-01-01): the same tabs and alternatives on all 13, so both
    images move to Debian 13 (decision 048). To do: ECR's scan of the new
    image, then the function moved to it.

### 6.5 Deploy the site and the API
The frontend is a static site, so S3 with CloudFront in front serves it over
HTTPS for close to $0. The backend is the open choice. Rough prices, to check
against AWS's current price lists before deciding:

| | A. EC2, always on | B. EC2, started when needed | C. Lambda |
|---|---|---|---|
| What | The practice server as it is, plus HTTPS | Same, stopped except for demos | The API in a container on Lambda, jobs in DynamoDB |
| Cost | About $20 a month | About $2 a month stopped (disk, address), plus hours used | About $0 at this use: Lambda's and DynamoDB's free allowances don't expire. Container storage cents a month |
| After the credits end (2027-04-27) | Too expensive | Fine | Fine |
| Available | Always | Only when started by hand | Always |
| First request | Fast | Fast once started | 10-20 s when it hasn't run for a while (the model loads) |
| Work | Small | Small, but HTTPS is awkward: the address changes at each start | Large: a DynamoDB job store, uploads straight to S3 (Lambda takes at most 6 MB per request), a job per invocation in place of the background thread |

**Chosen: C** (2026-12-27, decision 044, with the prices checked). Steps,
each tested before the next:
1. ✅ **Without AWS** (2026-12-29): the DynamoDB job store
   (`app/dynamo_jobs.py`), uploads and recordings through presigned S3 links
   (`S3Uploads`, `S3Recordings.link`), the job invocation and the Mangum
   handler (`app/lambda_handler.py`). Tested against `moto`, an in-memory
   stand-in for AWS, so CI needs no account: the store's tests run against
   both stores. The site picks the upload path the API reports.
2. **The image** (built 2026-12-29, decision 046; CI's numbers to come):
   `backend/Dockerfile.lambda`, run with AWS's emulator: size, cold start,
   one real job. There's no Docker on the laptop, so CI's `lambda` job builds
   and measures it. ONNX Runtime in place of TensorFlow tried here. Changed
   while building: the base is the same Debian image as `Dockerfile` (same
   FFmpeg), with AWS's `awslambdaric`, not AWS's Lambda base image.
   - **Rule for ONNX, fixed 2026-12-29 before running it:** on every
     development clip with a reference tab (`samples/audio_clips/`, and
     `fresh1-3`; no held-out clip), Fretly's tab and both alternatives must
     be identical with ONNX and with TensorFlow, at `--max-fret 19`. Notes'
     times may differ by less than 10 ms if the tabs are the same. Any other
     difference: TensorFlow stays.
   - **Result:** met on all 13 clips, identical tabs and alternatives, no
     change in times; the model loads in 0.1 s against 11.5 s. ONNX is used
     on Lambda only (docs/evaluation.md).
   - Left for step 3: on Lambda, `/api/health` says the model isn't loaded
     until that copy has run a job, so the site's "Server is starting" badge
     needs another wording there. Done: `model_loads` (decision 047).
   - CI's `lambda` job passed (2026-12-31, the user's report); its cold
     start and job time are still to be copied into decision 046. The image
     is 452 MB compressed in ECR.
3. **On AWS, asking before each:** the image repository, the tables, the
   function with its role and URL, CORS on the recordings bucket, the site's
   bucket and CloudFront, log retention. Written up 2026-12-31 in
   `deploy/aws-lambda/README.md` (decision 047): GitHub Actions pushes the
   image (the user's choice), a new recordings bucket, the function URL
   limited to itself.
   - Created 2026-12-31, asking before each: GitHub's sign-in, its push role
     and the image repository; the table and the recordings bucket; the
     function's role, its log group and the function, with no URL yet. The
     URL (and the site) waits for the FFmpeg question in 6.4.
4. **Measured there:** memory, cold start, upload to finished tab. The e2e
   tests run against the deployed site once.
   - First numbers (2026-12-31, invoked directly): cold start 1.6 s, a warm
     job 0.35 s (1.5 s upload to tab), 630 MB. The first job on a new copy
     took 23 s, mostly Numba compiling; the image now brings that compiled
     (decision 046).
   - Again with that image (2027-01-01): the first job on a new copy 9.4 s
     (9.9 s upload to tab), 525 MB; 36 s only the first time after a deploy,
     while Lambda reads the new image's files.
5. **Updates:** a deploy script (and later perhaps a CI job, which would need
   its own AWS role). Then the practice EC2 server is deleted, with the
   user's go-ahead.

Either way:
- Ask before creating each AWS resource.
- Measure on the server: memory, cold start, upload to finished tab (the
  spec's processing time).
- Decide what happens to the practice EC2 server: kept for B, deleted for C
  once C works.
- Update deploy instructions to match, and keep the CI e2e job testing what
  is deployed.

### 6.6 Demo and documentation
- A short demo: upload, the tab, pick an option, hear a note, correct it,
  download. Recorded with Playwright's video, made into a GIF with FFmpeg, on
  a development clip (not a held-out one). It goes at the top of the README.
- One list of known limits in the README: no rhythm, single-guitar
  recordings, standard tuning only, chords still waiting on recordings (3.9),
  what the scores do and don't show, the job link as the only key.
- Setup, testing and deploy instructions checked from a clean checkout.
- architecture.md updated with the deploy.

### 6.7 Stretch: learn the optimizer's weights
Only if time allows. Fit the cost weights (decision 010 and later) to
GuitarSet's fingerings by search. Players 04-05's fret choice is used up as a
held-out set, so the check would be leave-one-player-out over 00-03, plus the
blind phone clips. Kept only if it beats the hand-set weights on both.

## Order
6.1, 6.3 and 6.4 need no decision and no AWS. 6.5 waits for the user's choice
of A, B or C. 6.6 comes last, once what it shows is final. 3.9 (chords) can
slot in whenever the chord recordings arrive.

## Acceptance (from the spec)
- Evaluation method and results are documented: 6.1, in evaluation.md.
- The app can be demonstrated from upload to tab: 6.5 (live) and 6.6 (GIF).
- Setup, testing and deploy instructions are current: 6.6.
- Known limits are listed: 6.6.

## Not in Phase 6
- Accounts and logins: the job link is the key (6.4 documents it).
- A custom domain: it costs money; CloudFront's address is free.
- Rhythm quantization: a pipeline project of its own.
- Several workers, Redis, PostgreSQL: not needed at this scale (decision 030).
