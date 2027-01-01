# Fretly

[![tests](https://github.com/StephenHu04/Fretly/actions/workflows/tests.yml/badge.svg)](https://github.com/StephenHu04/Fretly/actions/workflows/tests.yml)

Fretly turns a guitar recording into tablature: which string and fret to play
for every note. Spotify's [Basic Pitch](https://github.com/spotify/basic-pitch)
hears the notes; Fretly's own engine cleans them up and chooses playable
positions with dynamic programming, optionally listening to which string each
note was played on.

On a blind test of six single-note phone recordings, **78% of notes came out
exactly as played** (right note, string and fret; decision 027). Chords are
still in progress. Details, and every other
measurement, are in [docs/evaluation.md](docs/evaluation.md).

## Status

| Phase | State |
|---|---|
| 1. Environment, audio inspection | Done |
| 2. Audio → notes (Basic Pitch) | Done |
| 3. Tablature engine | Done except chords (milestone 3.9), which wait for chord recordings ([plan](docs/phase-3-plan.md)) |
| 4. API and background jobs | Done: jobs in SQLite, recordings in S3, sound profiles, saved corrections. Redis and a load test only if needed ([plan](docs/phase-4-plan.md)) |
| 5. Web app and tab editor | Done: upload a recording in the browser, follow its stages, see the tab drawn by alphaTab, pick another way to play it, correct notes (hearing each one) and export it ([plan](docs/phase-5-plan.md), [frontend](frontend/README.md)) |
| 6. Evaluation, polish, deployment | Under way ([plan](docs/phase-6-plan.md)). A practice deploy runs on AWS EC2 ([deploy/aws-ec2](deploy/aws-ec2/README.md), decision 033). The real one will be Lambda ([deploy/aws-lambda](deploy/aws-lambda/README.md), decisions 044-047) |

## Documents

- [PROJECT_SPEC.md](PROJECT_SPEC.md): the specification and roadmap
- [docs/architecture.md](docs/architecture.md): how it fits together now, against the original plan
- [docs/evaluation.md](docs/evaluation.md): all results, with dates and data
- [docs/decisions.md](docs/decisions.md): technical decisions and their trade-offs
- [docs/phase-3-plan.md](docs/phase-3-plan.md), [docs/phase-4-plan.md](docs/phase-4-plan.md), [docs/phase-5-plan.md](docs/phase-5-plan.md): phase plans
- [samples/README.md](samples/README.md): the recordings and reference tabs

## Setup

Requirements:

- **Python 3.11** (not 3.12; see [Basic Pitch and Python 3.11](#basic-pitch-and-python-311))
- FFmpeg

From the repository root:

```bash
cd backend
py -3.11 -m venv .venv        # Windows; elsewhere: python3.11 -m venv .venv
```

Activate the environment:

| Shell | Command |
|---|---|
| PowerShell | `.venv\Scripts\Activate.ps1` |
| cmd | `.venv\Scripts\activate.bat` |
| Git Bash | `source .venv/Scripts/activate` |
| macOS / Linux | `source .venv/bin/activate` |

Install dependencies (exact versions from the lock file, then the package itself):

```bash
pip install -r requirements.lock
pip install -e . --no-deps
```

`requirements.lock` was made on Windows. On Linux use `requirements-linux.lock`
(the same versions, without the test tools), then `pip install -e ".[dev]"`.

Or install the latest compatible versions instead:

```bash
pip install -e ".[dev,transcription]"   # full pipeline (includes TensorFlow, large)
pip install -e ".[dev]"                 # fast tests only; the model is mocked
```

### Installing FFmpeg

- Windows: `winget install Gyan.FFmpeg` (then open a new terminal)
- macOS: `brew install ffmpeg`
- Ubuntu/Debian: `sudo apt install ffmpeg`

Verify with `ffprobe -version`.

### Basic Pitch and Python 3.11

`basic-pitch` 0.4.0 (the latest release) declares `tensorflow<2.15.1` with
Python ≥ 3.11, and TensorFlow 2.15 has no Python 3.12 build, so the project
targets **Python 3.11**. Both the lock file and the `transcription` extra install
it with TensorFlow 2.15.0. Without it, `transcribe_audio.py` exits with
`error [model_unavailable]`.

The package also ships an ONNX copy of its model. Running that on Python 3.12 with
`onnxruntime` is possible, but only by installing with `--no-deps`, which bypasses
the package's declared constraints. It's not used here.

If a script fails with `No module named 'tab'` (or `'app'`), the environment
was installed before that package existed; rerun `pip install -e . --no-deps`.

## Making tabs

All commands run from `backend/` with the environment active.

```bash
python scripts/make_tab.py ../samples/audio_clips/no_chord1.m4a       # audio -> tab
python scripts/make_tab.py clip.mid                                   # MIDI -> tab
python scripts/make_tab.py clip.m4a --max-fret 19                     # neck length; most classical guitars
python scripts/make_tab.py clip.m4a --profile profile.json            # tell strings apart by sound (see below)
python scripts/make_tab.py clip.m4a --midi-out clip-tab.mid           # also write MIDI, one channel per string
python scripts/make_tab.py clip.m4a --style lead                      # open, balanced (default) or lead
python scripts/make_tab.py clip.m4a --alternatives 3                  # several tabs to choose from
python scripts/make_tab.py clip.m4a --list-notes                      # number the notes...
python scripts/make_tab.py clip.m4a --start-fret 5 --pin 3:G5         # ...to give hints; the rest is solved around them
python scripts/make_tab.py clip.m4a --chords                          # notes starting together as one chord shape
python scripts/make_tab.py clip.m4a --method both                     # optimizer vs lowest-fret baseline
python scripts/make_tab.py clip.m4a --json                            # machine-readable
```

```text
Input: no_chord1.m4a (5.61 s, M4A), transcribed in 20.1 s
Notes: 13 detected, removed 1 ringing open string, 1 shared onset
  ringing open string: B3 at 4.03 s
  shared onset: B3 at 4.46 s

Optimized:
e|-0-----0-----0-----0-4-|
B|---4-0---4-0---4-0-----|
G|-----------------------|
D|-----------------------|
A|-----------------------|
E|-----------------------|

                         optimized
position shifts                  0
...
```

How it works:

1. **Check and convert.** The file is validated (below) and converted with
   FFmpeg to mono 22,050 Hz WAV.
2. **Hear the notes.** Basic Pitch finds notes between 75 and 1400 Hz (low E
   to fret 24 on the high E string).
3. **Clean up.** Filters remove notes nobody played: octave ghosts
   (`--no-ghost-filter` keeps them), open strings ringing after a finger lifts
   (`--no-ring-filter`), quiet low thumps under a louder note
   (`--no-thump-filter`), quieter notes starting together with a louder one
   (`--no-onset-filter`) and short notes far quieter than the rest
   (`--no-blip-filter`). `--split-filter` (off by default, decision 029) also
   joins a note the model split in two. With `--chords`, the filters that
   assume one note at a time are off.
4. **Choose positions.** A Viterbi search picks the string and fret for every
   note so the whole passage is easy to play, tracking where the hand is.
   `--pin 3:G5` puts note 3 on the G string at fret 5 (`e` is the high E
   string, `E` the low one); it can be repeated. With `--chords`, notes that
   each start within 30 ms of the previous one become one shape on distinct
   strings, within a 4-fret span. `--alternatives 3` prints up to three
   clearly different tabs.
5. **Print** the tab with playability metrics. Rhythm isn't shown yet: columns
   are evenly spaced, and notes that start together share a column.

Two smaller tools cover the first steps on their own:

```bash
python scripts/inspect_audio.py clip.m4a              # check the file only (--json, --ffprobe to cross-check)
python scripts/transcribe_audio.py clip.m4a           # stop after step 2 and list the notes (--json)
python scripts/transcribe_audio.py clip.wav --skip-preprocess   # without FFmpeg
```

Both write to `outputs/` (git-ignored): `<name>.22k.wav`, the converted audio,
and `<name>.mid`, the notes as MIDI. Model thresholds can be tuned with
`--onset-threshold`, `--frame-threshold` and `--min-note-ms`.

It reports readability, duration, sample rate, channel count and detected
format, and exits with code 1 if the file fails validation.

Current validation rules (see `backend/pipeline/audio_validation.py`):

- Extensions: `.wav .flac .ogg .mp3 .aiff .aif .m4a .aac`
- Max file size: 50 MB
- Duration: 0.5–120 s
- The audio data must actually decode, not just the header.

`.m4a` and `.aac`, the formats most phone recorders (including iPhone Voice
Memos) use, can't be read by libsndfile. They're inspected with ffprobe instead,
so they need FFmpeg installed. ffprobe reads only the header, so a file that's
corrupt further in is caught when FFmpeg converts it (`ffmpeg_failed`).

### Telling the string from the sound

The same note sounds different on different strings: thicker strings played
higher up the neck sound duller. With a short calibration recording of the
player's own guitar, Fretly can hear that and use it to choose between
positions the notes alone leave open (decision 023). Record each string on its
own, open and then frets 1 to 12, one note at a time, with the same phone and
in the same place as the clips. Save them as `string_e`, `string_B`,
`string_G`, `string_D`, `string_A` and `string_lowE` in one folder, then:

```bash
python scripts/calibrate.py ../samples/calibration --max-fret 19
python scripts/make_tab.py clip.m4a --max-fret 19 --profile ../samples/calibration/profile.json
```

`calibrate.py` also checks the tuning: an open string more than 15 cents out,
or fretted notes more than 40 cents sharp on average, gets a warning, because
those notes can be heard as the next note up. It reports how well it tells the
strings apart on frets left out of the fit; for the guitar here (a 19-fret
classical, recorded on a phone) that was 82% of notes against 35% for
guessing, with the B string weakest (46%). In tabs, the profile took the
blind test from 33/72 to 56/72 ([evaluation](docs/evaluation.md#telling-the-string-from-the-sound)).

## API

```bash
cd backend
uvicorn app.main:app --reload      # http://localhost:8000/docs lists the endpoints
```

| Method | Endpoint | What it does |
|---|---|---|
| POST | `/api/transcriptions` | Upload one recording (form field `file`, or `upload` and `filename` after `/api/uploads`). Returns the job at once (202) |
| POST | `/api/uploads` | On Lambda only (`/api/health` says `"uploads": "s3"`): a presigned S3 upload for `{"filename": ...}` (decision 044) |
| GET | `/api/transcriptions/{id}` | The job: status, file name, length, settings, error |
| GET | `/api/transcriptions/{id}/status` | Just the stage, and whether it's finished |
| GET | `/api/transcriptions/{id}/result` | The tab, its notes with string and fret, which notes sound together (`beats`), metrics, and up to two `alternatives` (409 until done) |
| POST | `/api/transcriptions/{id}/remake` | A new job from the same recording with other settings, without uploading it again |
| POST | `/api/profiles` | Store a sound profile (`calibrate.py`'s JSON, form field `file`); returns its `id` |
| GET | `/api/profiles/{id}` | A stored profile's tuning and calibration details |
| GET | `/api/transcriptions/{id}/export` | Download a version as `format=txt` or `midi` (one channel per string); `version=fretly`, `edited` or `option-2`… |
| GET | `/api/transcriptions/{id}/recording` | The recording as uploaded, to hear a note in the browser; 410 once it's no longer kept |
| PATCH | `/api/transcriptions/{id}/notes` | Save corrections: one position per note (`{"string": 2, "fret": 5}`, or `null` to delete it); `{"positions": null}` undoes them |
| DELETE | `/api/transcriptions/{id}` | Delete a finished job, its result and its recording (204; 409 while it's running) |

```bash
curl -F "file=@clip.m4a" -F max_fret=19 -F style=lead -F chords=true localhost:8000/api/transcriptions
curl localhost:8000/api/transcriptions/<id>/status
curl localhost:8000/api/transcriptions/<id>/result
```

`GET /api/health` says whether the server is up and the model is loaded. On
Lambda, `"model_loads": "on_demand"`: each copy loads the model with its first job.

Browsers may call the API only from the origins in `FRETLY_CORS_ORIGINS`
(comma-separated; none by default). The web app is in [frontend/](frontend/README.md).

### Docker

The backend also runs as a Docker image (decision 032): Linux, FFmpeg and
the model included.

```bash
docker build -t fretly-backend backend
docker run -p 8000:8000 -v fretly-data:/data fretly-backend   # jobs kept in the fretly-data volume
python backend/scripts/smoke_test_api.py http://127.0.0.1:8000   # upload a tone, check its tab
```

CI builds the image, runs every test inside it, including the real-model
ones, and runs the smoke test against it. So you don't need Docker locally.

`backend/Dockerfile.lambda` is the image for AWS Lambda (decisions 044 and
046): the same API with ONNX Runtime in place of TensorFlow, jobs in
DynamoDB and uploads through S3. CI runs it under AWS's Runtime Interface
Emulator with `python -m scripts.smoke_test_lambda` (from `backend/`), which
reports its cold start and runs one job, with no AWS account.

- **Settings:** optional form fields `max_fret` (1-24, default 24), `style`
  (`balanced`, `open` or `lead`) and `chords` (`true` or `false`), as in
  `make_tab.py`, which gives the same tab for the same settings. An invalid
  one gets a 422 that names it.
- **Jobs:** the upload is checked before a job is made, so a bad file is
  refused straight away. A job goes pending → preprocessing → transcribing →
  post-processing → optimizing the tab → completed, or failed.
- **Errors** always look like `{"error": {"code": "...", "message": "..."}}`;
  unexpected failures show only a generic message and are logged on the server.
- **Speed:** the worker loads the model once, when the server starts
  (decision 008), so a job takes under a second for a 5-30 s clip. The same
  file with the same settings returns the earlier result at once
  (`"cached": true`).
- **Storage:** jobs and their results are kept in SQLite (`jobs.sqlite3`),
  in a `fretly-jobs` folder in the system temp folder, beside the uploads.
  They survive a restart; a job the restart cut off is marked failed
  (`interrupted`) (decision 034). A job and its recording are deleted
  after 7 days, and its working files as soon as it finishes (decisions 035
  and 036). Recordings are kept in the same folder, or in S3 if
  `FRETLY_S3_BUCKET` is set (needs `pip install -e ".[aws]"`).
- **Limits:** 50 MB and 2 minutes per recording, and 10 unfinished jobs at a
  time (503 `busy` beyond that).
- **Sound profile:** upload one made by `calibrate.py` to `POST /api/profiles`,
  then pass its `id` as the `profile` field of an upload or remake. It's
  checked field by field before it's stored, and gives the same tab as
  `make_tab.py --profile` (decision 037). It doesn't work with `chords` yet.
- **Not yet:** a limit per user.

## Checking the results

```bash
python scripts/evaluate.py                # every samples/**/<name>.tab.txt with audio, except holdout/
python scripts/evaluate.py -v             # also list missed, extra and filtered notes
python scripts/evaluate.py --holdout      # only the held-out clips
python scripts/evaluate.py --profile ../samples/calibration/profile.json
python scripts/evaluate.py ../samples/audio_clips/chords_1.tab.txt --chords
python scripts/compare_assigners.py       # optimizer vs baseline on fixed phrases
python scripts/score_guitarset.py         # fret choice against GuitarSet's players (--comp for chords)
python scripts/benchmark_pipeline.py      # model speed and memory
python scripts/corrections.py             # which corrections players saved (decision 045)
```

`evaluate.py` compares each recording with a tab of what was really played
(`<name>.tab.txt`; one `#` line per note or chord) and gives separate scores
(decision 005):

- **Detection:** played notes found, missed, and extra.
- **Frets:** given the *right* notes, how often each assigner picks the
  player's string and fret, so hearing mistakes don't count against it.
- **In tab:** end to end, played notes that come out exactly right.

The model's notes are saved per clip (`outputs/evaluate/<clip>.notes.json`) and
reused while the audio and settings are unchanged, so a rerun takes about a
second; `--no-cache` runs the model again. Clips in `samples/holdout/` are
skipped by default, so a final score can come from recordings nothing was
tuned on. Filter flags work here too, to see what each filter contributes.

To score against GuitarSet, download `annotation.zip` (39 MB) from
[Zenodo](https://zenodo.org/records/3371780) into `data/guitarset/`
(git-ignored), then from `backend/`:

```bash
python scripts/score_guitarset.py
```

Data: [GuitarSet](https://zenodo.org/records/3371780) (Q. Xi, R. Bittner,
J. Pauwels, X. Ye and J. P. Bello, "GuitarSet: A Dataset for Guitar
Transcription", ISMIR 2018), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its annotations are
converted to Fretly's note format when read; no GuitarSet files are included
in this repository.

### Known limitations

- **Chords** are still in progress: real strums are slower than the window
  that groups a chord, and noise between chord changes becomes extra notes.
- **Rhythm** isn't shown: tab columns are evenly spaced.
- **One guitar so far:** the recordings come from one player on one classical
  guitar, and a sound profile only fits the guitar, strings, phone and room it
  was recorded with.

These come from Basic Pitch's documentation; apart from the extra notes
measured in the [evaluation](docs/evaluation.md), they haven't been measured
on real guitar yet:

- Basic Pitch is a general instrument model, not guitar-specific. It reports
  pitches and timing, not string/fret positions (that's the Phase 3 optimizer).
- It works best on a single isolated instrument. Backing tracks, distortion
  and heavy reverb add spurious notes.
- Bends, slides and vibrato may be split into several notes or quantized to a
  semitone. Pitch-bend data is currently discarded.
- Guitar string harmonics can show up as extra notes an octave or a fifth
  above the played note. The octave-ghost filter removes the octave ones;
  fifths haven't been seen on our clips.
- Notes shorter than `--min-note-ms` (default ~128 ms) are dropped, which can
  lose fast passages.

## Running tests

The web app's checks, and the browser tests that run it against the real API
(`npm run e2e`), are in [frontend/README.md](frontend/README.md). For the backend:

```bash
cd backend
pytest              # fast suite; model inference is mocked
pytest -m model     # real Basic Pitch inference (requires basic-pitch installed)
pytest --cov        # with coverage, file by file; fails below 90% (CI runs this)
```

The FFmpeg tests are skipped automatically when FFmpeg isn't installed.

Lint with [ruff](https://docs.astral.sh/ruff/) (configured in `pyproject.toml`; CI runs it on every push):

```bash
ruff check .        # add --fix to apply safe fixes
```

## Repository layout

```text
backend/
  app/main.py                    HTTP API: upload, job status, result
  app/jobs.py                    job stages and the SQLite job store
  app/settings.py                what a client can choose for one job
  app/recordings.py              keeps uploaded recordings: a local folder or S3
  app/service.py                 the pipeline as one call that reports its stages
  pipeline/errors.py             PipelineError base (stable code + user-safe message)
  pipeline/audio_validation.py   audio inspection and validation
  pipeline/preprocess.py         FFmpeg conversion to mono 22.05 kHz WAV
  pipeline/transcribe.py         Basic Pitch wrapper (audio -> MIDI)
  pipeline/midi_parser.py        MIDI / model output -> NoteEvent
  pipeline/run.py                validate -> preprocess -> transcribe in one call
  tab/fretboard.py               tuning, positions, candidate string/fret positions
  tab/cleanup.py                 cleanup filters: octave ghosts, ringing open strings, low thumps,
                                 shared onsets, quiet blips, split notes
  tab/assign.py                  assignment types and the lowest-fret baseline
  tab/metrics.py                 playability metrics (shifts, stretch, travel)
  tab/optimizer.py               dynamic programming (Viterbi) string/fret optimizer
  tab/render.py                  plain-text tablature
  tab/evaluation.py              scoring against reference tabs
  tab/phrases.py                 fixed test phrases for comparing assigners
  tab/guitarset.py               single-note passages from GuitarSet annotations
  tab/alternatives.py            several different tabs for the same notes
  tab/string_model.py            which string a note was played on, from its sound
  tab/cli.py                     command-line options shared by the scripts
  tab/chords.py                  chord grouping and playable chord shapes
  scripts/inspect_audio.py       command-line inspection tool
  scripts/transcribe_audio.py    command-line audio -> MIDI pipeline
  scripts/make_tab.py            command-line audio or MIDI -> tab
  scripts/calibrate.py           sound profile from six recordings of one guitar
  scripts/evaluate.py            score the pipeline on clips with reference tabs
  scripts/compare_assigners.py   optimizer vs baseline on the fixed phrases
  scripts/score_guitarset.py     fret choice against GuitarSet players
  scripts/benchmark_pipeline.py  cold start, inference speed and memory benchmark
  scripts/corrections.py         summary of the corrections players saved
  scripts/smoke_test_api.py      check a running API end to end (CI and deployed servers)
  scripts/smoke_test_lambda.py   check the Lambda image under AWS's emulator (CI)
  tests/                         pytest suite (fixtures generated at runtime)
  Dockerfile                     the API as a Linux image (decision 032)
  requirements-linux.lock        exact package versions for that image
  Dockerfile.lambda              the API as an AWS Lambda image, with ONNX Runtime (decision 046)
  requirements-lambda.lock       exact package versions for that image
frontend/                        the web app: Next.js, static export (decision 038)
  app/                           pages and components
  lib/api.ts                     typed client for the API
  e2e/                           browser tests against the real API (Playwright)
samples/                         local recordings (audio files are git-ignored)
docs/                            evaluation, decisions and phase plans
PROJECT_SPEC.md                  specification and roadmap
```
