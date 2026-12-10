# Fretly

[![tests](https://github.com/StephenHu04/Fretly/actions/workflows/tests.yml/badge.svg)](https://github.com/StephenHu04/Fretly/actions/workflows/tests.yml)

An end-to-end audio-to-tablature transcription engine combining polyphonic pitch detection, and dynamic programming fretboard pathfinding.

- [PROJECT_SPEC.md](PROJECT_SPEC.md): full specification and roadmap
- [docs/decisions.md](docs/decisions.md): technical decisions and their trade-offs
- [docs/phase-3-plan.md](docs/phase-3-plan.md): plan for the tablature optimizer

## Status

- Phase 1 (environment, audio inspection): done.
- Phase 2 (audio → MIDI): pipeline works end to end, is
  [benchmarked](#benchmarking), and has been checked against
  [eight real recordings](#observed-on-real-recordings) (97% of played notes found, 91% of
  detected notes correct).
- Phase 3 (tablature optimizer): in progress, at milestone 3.9 (chords); 3.8
  (quality) was done on 2026-12-03 with 78% of notes exactly right on a blind
  test. The
  fretboard model, cleanup filters, lowest-fret baseline, playability metrics,
  dynamic programming optimizer, plain-text tab output, an
  [audio-to-tab command](#making-tabs), playing styles, hints, alternative tabs
  and [telling the string from the sound](#telling-the-string-from-the-sound)
  are done. Chords are started (see the [plan](docs/phase-3-plan.md)) and
  wait for chord recordings.
- Phase 4 (API and background jobs): started 2026-12-07 alongside 3.9. A
  [local API](#api) takes an upload and makes the tab in a background job
  (see the [plan](docs/phase-4-plan.md)). It isn't deployed yet; AWS is
  planned for the backend ([decision 030](docs/decisions.md)).

## Setup

Requirements:

- **Python 3.11** (not 3.12; see [Basic Pitch setup](#basic-pitch-setup))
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

## Inspecting an audio file

From `backend/` with the environment active:

```bash
python scripts/inspect_audio.py path/to/clip.wav
python scripts/inspect_audio.py path/to/clip.wav --json      # machine-readable
python scripts/inspect_audio.py path/to/clip.wav --ffprobe   # cross-check with FFmpeg
```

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

## Transcribing audio to MIDI

From `backend/` with the environment active:

```bash
python scripts/transcribe_audio.py path/to/clip.wav            # note table
python scripts/transcribe_audio.py path/to/clip.wav --json     # machine-readable
python scripts/transcribe_audio.py clip.wav --skip-preprocess  # without FFmpeg
```

The pipeline validates the file, converts it with FFmpeg to mono 22,050 Hz WAV
(Basic Pitch's native rate), runs Basic Pitch, and writes these to `outputs/`
(git-ignored):

- `<name>.22k.wav`: the preprocessed audio
- `<name>.mid`: the transcribed MIDI

It also prints every detected note (start, end, name, MIDI pitch, velocity) with
the time each stage took. Model thresholds can be tuned with `--onset-threshold`,
`--frame-threshold` and `--min-note-ms`.

Detection is limited to 75–1400 Hz, which covers a standard-tuned guitar from
E2 up to fret 24 on the high E string.

### Basic Pitch setup

`basic-pitch` 0.4.0 (the latest release) declares `tensorflow<2.15.1` with
Python ≥ 3.11, and TensorFlow 2.15 has no Python 3.12 build, so the project
targets **Python 3.11**. Both the lock file and the `transcription` extra install
it with TensorFlow 2.15.0. Without it, `transcribe_audio.py` exits with
`error [model_unavailable]`.

The package also ships an ONNX copy of its model. Running that on Python 3.12 with
`onnxruntime` is possible, but only by installing with `--no-deps`, which bypasses
the package's declared constraints. It's not used here.

### Observed on synthetic audio

On an 11-note E minor pentatonic run (E2 to E4, synthesised with harmonics,
4.4 s), measured 2026-11-13:

- All 11 notes were detected with correct pitch, and onsets were within ~35 ms.
- 7 extra notes appeared exactly one octave above low notes, at the same
  onset and about half the velocity (second-harmonic ghosts).
- Transcription took ~16 s, almost all of it one-off TensorFlow start-up and
  model loading (see [Benchmarking](#benchmarking)).

This is a smoke test, not an accuracy measurement.

### Observed on real recordings

Eight single-note phrases on a classical (nylon-string) guitar, recorded on a
phone (M4A, 48 kHz, 5–14 s each) in
`samples/audio_clips/`, each checked against a tab of what was actually played
(`*.tab.txt`) with `scripts/evaluate.py`. `no_chord2` repeats the `no_chord1`
phrase and `no_chord6` repeats `no_chord5`. `pent5` and `neck1` were recorded
from two of the fixed comparison phrases (`pentatonic_5` and `melody_7_10`) to
test playing above the 5th fret. Detected notes are matched to played notes in
order (longest common subsequence of pitches). Measured 2026-11-29 at default
settings, without a sound profile:

| Clip | Played | Found | Missed | Extra | Frets: optimizer / baseline | In tab: optimizer / baseline |
|---|---|---|---|---|---|---|
| no_chord1 | 12 | 11 | 1 | 0 | 11 / 11 | 10 / 10 |
| no_chord2 | 12 | 12 | 0 | 3 | 11 / 11 | 11 / 11 |
| no_chord3 | 12 | 11 | 1 | 3 | 5 / 12 | 7 / 11 |
| no_chord4 | 25 | 25 | 0 | 1 | 25 / 25 | 25 / 25 |
| no_chord5 | 16 | 16 | 0 | 1 | 11 / 9 | 11 / 9 |
| no_chord6 | 16 | 15 | 1 | 0 | 11 / 9 | 11 / 8 |
| pent5 | 8 | 8 | 0 | 2 | 7 / 2 | 7 / 2 |
| neck1 | 10 | 10 | 0 | 1 | 10 / 5 | 10 / 5 |
| **Total** | **111** | **108** | **3** | **11** | **91 / 84 (82% / 76%)** | **92 / 81 (83% / 73%)** |

*Frets*: given the correct notes, how often the assigner picks the player's
string and fret. *In tab*: end to end, played notes that appear in the final
tab exactly as played (right note, string and fret).

**Detection: recall 97%, precision 91%.** Nearly every played note is found;
about one detected note in eleven is extra. On the first four clips the extras
were:

| Cause | Extras | Removed by filters | Example |
|---|---|---|---|
| Open string ringing when a finger lifts off it | 12 | 6 | B3 after B fret 5 → e fret 2; G3 after G#3 on G fret 1 |
| Octave-below ghost of a loud note | 2 | 2 | quiet G#2 under G#3 |
| One held note split in two | 2 | 0 | E3 |
| Noise before playing starts | 2 | 0 | quiet A2 and D2 (below the guitar's range, so reported as unplayable) |
| Wrong octave | 1 | 0 | E5 instead of E4 |

The ringing open-string filter (decision 011) was tuned on those four clips.
On `no_chord5` and `no_chord6`, recorded afterwards, it removed 2 more ringing
notes and no real ones, a first sign it isn't just fitted to the clips it was
built on. The new clips' remaining extras are mostly low notes (G2, E2, E3)
that look like sympathetic resonance of the lower strings.

`pent5` and `neck1` show the same thing more strongly: 13 of their 18 extras
are G2 (or A2 and F2 nearby), quiet (velocity 40–72) and short (0.14–0.30 s).
Most start within about 70 ms of a real note, whatever that note is, so
they look like the guitar body's resonance or pick noise rather than playing.
`pent5` also picks up handling noise in the second before playing starts.

The low-thump filter (decision 014) removes a short (≤ 0.35 s), quiet (≤ 0.8×)
note an octave or more below a louder note that's sounding when it starts (or
starts up to 80 ms later). On the eight clips it removed 17 notes and no real
ones, taking precision from 73% to 82%. In single-note playing nothing sounds
under a note, so the rule is safe there; it will need to be off for chords.

The shared-onset filter (decision 020) keeps only the loudest of the notes that
start within 50 ms of each other, unless they're nearly as loud. It removed 7
more notes from these clips and no real ones (precision 82% to 87%). It applies
to audio only, and also assumes single notes.

The quiet-blip filter (decision 024) drops notes shorter than 0.3 s and below
0.65 times the clip's median velocity, mostly handling noise before playing
starts. It removed 5 more notes from these clips and no real ones (precision
87% to 91%), but cost `pent5` its first note, which the noise had happened to
pull onto the right string.

**String/fret choices.** On the four open-position clips the optimizer and
the baseline tie, because the lowest fret is already the natural choice there.
The difference is the phrase in `no_chord5/6`, which sits around frets 2–7 and
frets notes the player could have played open. The first version of the
optimizer treated open strings as free and lost to the baseline there (69/93
vs 77/93 on frets, 68/93 vs 74/93 in the tab). It now charges for an open
string once the hand has moved past the first four frets (decision 012):

```text
Played                                Optimizer before                      Optimizer now
e|-7-----------------4-2-4-2-2-0---|  e|-7-0-------0-----------------0---|  e|-7---------0-2-----4-2-4-2-2-0---|
B|---5-----4-5-7-----------------2-|  B|-------------7-0-0-9-7-9-7-7-----|  B|---5-2-2-4-----0-0-------------2-|
G|-----6-6-------4-4---------------|  G|-----6-6-8---------------------6-|  G|---------------------------------|
```

It now beats the baseline on fret choice (91/111 vs 84/111) and end to end
(93/111 vs 81/111). The paragraphs below describe how it got there; the weights
were last tuned in decision 018, which costs `no_chord3` (12 to 5 on the
correct notes) and gains on `no_chord5/6` and GuitarSet. Most of the remaining end-to-end errors aren't fret-choice
problems. In `no_chord3` the model hears E5 instead of E4, and the optimizer
follows that wrong note up the neck while the baseline ignores it. In
`no_chord1/2` the player frets E4 at B5, a choice neither assigner makes.

**Up the neck the picture is mixed.** On `neck1` (frets 7–10) the optimizer
matched all 10 of the player's positions, both on the correct notes and end to
end; the baseline matched 5. Before the low-thump filter the end-to-end score
was 5/10, because the extra G2s pulled the optimizer back to open position.
(On `no_chord5` the filter lowered the end-to-end score from 12 to 10: the
extras had happened to nudge two notes onto the player's strings. 10 is also
what the optimizer gets on the correct notes.)

**Box shapes (decision 015).** On `pent5` (A minor pentatonic, 5th position)
the optimizer used to match only 2/8 of the player's positions even on the
correct notes. It played the phrase in open position and shifted to frets 5–8
for the last two notes, because every fret the *fingers* moved was charged as
if the *hand* had moved: inside a box that made 5→7→5→8 look like a lot of
movement. Now only moving the hand's 4-fret window costs (per fret it moves,
plus the shift penalty); finger moves inside the window cost less.
`pent5` on the correct notes went from 2/8 to 7/8 (the first G3 still goes to
the open G string, since before the first fretted note the hand isn't anywhere
yet). Nothing else changed on the eight clips.

**Shifts during rests (decision 016).** End to end `pent5` was still 2/8,
because noise before playing starts put the hand in open position. A shift now
gets cheaper with the silence before it: full price up to 0.25 s, free from
1 s. `pent5` is now 8/8 end to end, and no other clip changed. The result
depends on that 1 s value (see decision 016), so it needs new clips to confirm.

**Transcription errors, not the optimizer, cause some odd fingerings.** On the
model's output for `no_chord3`, the optimizer played C#4 at fret 11 on the D
string because an extra E5 needs fret 12. On the correct notes it matched all
12 of the player's positions. Scoring fret choices on reference notes as well
as model output keeps the two kinds of error apart (spec principle 4).

Eight short phrases from one player aren't an accuracy benchmark; Phase 6 adds
a proper evaluation set.

**Blind test.** Three more clips in `samples/holdout/` were recorded without
saying what they were; Fretly's tabs for them were committed in
`samples/holdout/PREDICTIONS.md` before the answers were seen. Two answers were
then changed by the player **after being shown what Fretly heard**
(`cross_descent`'s order and last note; `low_walk` moved up two frets), so
their detection scores aren't independent evidence. `low_walk` was deleted on
2026-11-24 because its tab couldn't be trusted; it had scored 1 / 1 of 7.
Against the answers as first given, in tab (optimizer / baseline)
was 3 / 3 of 24 for the committed predictions and 7 / 3 with the low-thump
filter. Against the changed answers, with the current code
(`python scripts/evaluate.py --holdout`):

| Clip | Played | Found | Missed | Extra | Frets: optimizer / baseline | In tab: optimizer / baseline |
|---|---|---|---|---|---|---|
| cross_descent | 9 | 9 | 0 | 0 | 9 / 2 | 9 / 2 |
| pos4_riff | 8 | 8 | 0 | 1 | 1 / 1 | 1 / 1 |
| **Total** | **17** | **17** | **0** | **1** | **10 / 3** | **10 / 3** |

`cross_descent` (frets 7–9 across all six strings) is perfect end to end; the
committed prediction wasn't, because it predates the low-thump filter.
`pos4_riff` is played in a box at frets 4–7, but it has an open-position
fingering inside frets 0–4 with no shift, which the optimizer prefers by
default. That fingering is easy too; the player's choice probably comes from
tone or habit, which the notes alone don't show.
These clips helped find decision 015, so they're no longer blind.

### Fret choice on GuitarSet

`scripts/score_guitarset.py` compares each assigner with the string and fret
GuitarSet's players really used, on single-note passages only
(solo files, cut at chords and overlapping notes). It uses GuitarSet's labelled
notes, so transcription plays no part. Measured 2026-11-24:

| Player | Passages | Notes | Optimizer | Before tuning | Baseline |
|---|---|---|---|---|---|
| 00 | 56 | 1005 | 57.8% | 50.7% | 50.9% |
| 01 | 107 | 2982 | 43.3% | 20.1% | 11.1% |
| 02 | 70 | 1781 | 42.8% | 25.4% | 22.0% |
| 03 | 73 | 2151 | 68.9% | 55.6% | 37.7% |
| **Tuning players** | **306** | **7919** | **52.0%** | **34.8%** | **25.8%** |
| 04 | 72 | 2179 | 58.3% | 43.2% | 35.7% |
| 05 | 51 | 2070 | 46.1% | 36.3% | 19.5% |
| **Held-out players** | **123** | **4249** | **52.4%** | **39.8%** | **27.8%** |

The optimizer's weights were tuned on players 00-03 and then scored once on 04
and 05 (decision 018), so the held-out row is the one to trust: 52.4%, against
27.8% for the baseline. The same notes can be fingered several ways, so 100%
isn't reachable. The optimizer still sits lower on the neck than the players
(average fret 5.4 vs 7.1) and uses more open strings (10% vs 1%).

With a playing style, and with the first note of each passage given
(decision 019). The same weights can't serve open-position and up-the-neck
playing, so the style is the user's choice:

| Style | GuitarSet 04-05 | ...first note given | GuitarSet 00-03 (tuned on) | Our 8 clips, in tab | Holdout clips, in tab |
|---|---|---|---|---|---|
| `open` | 39.8% | 46.4% | 34.8% | 94/111 | 10/17 |
| `balanced` | 52.4% | 59.7% | 52.0% | 92/111 | 10/17 |
| `lead` | 68.3% | 70.5% | 61.6% | 47/111 | 16/17 |

**Chords.** `python scripts/score_guitarset.py --comp` scores the
accompaniment files (players 00-03, 120 files, 31,410 notes), which are mostly
chords. Measured 2026-12-03 (decisions 025, 026, 028):

| | Player's string and fret | Two notes on one string at once |
|---|---|---|
| Chord shapes (`--chords`) | 83.6% | 0 |
| Optimizer, note by note | 80.7% | 1,094 |
| Baseline | 52.7% | 3,082 |

Chord shapes never put two notes on one string. Against note by note they do
better on chords of three or more notes (84.6% vs 80.5%) and pairs (80.7% vs
79.7%), and about the same on single notes between chords (82.6% vs 82.9%).
By player: 00 +9.7 points, 02 +1.2, 01 -1.3, 03 -1.3. These four players were
used to choose the chord rules; players 04-05 are kept for a final check.

To run it, download `annotation.zip` (39 MB) from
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
guessing, with the B string weakest (46%).

End to end (in tab, balanced style, `--max-fret 19`), measured 2026-11-26:

| Clips | Without profile | With profile |
|---|---|---|
| Our 8 clips | 93/111 | 102/111 |
| Older holdout (`cross_descent`, `pos4_riff`) | 10/17 | 16/17 |
| **Fresh clips** (`fresh1-3`, scored once) | **16/36** | **29/36** |

The fresh clips were recorded after the calibration, with their tabs written
first and committed before scoring; the settings were fixed beforehand. They
are the result to trust. The others were used while developing the filters,
weights and this model's features. With the quiet-blip filter added
afterwards (decision 024), the fresh clips score 33/36 with the profile; that
filter was chosen on them, so they no longer count as fresh. A second blind
test on six clips recorded on another day, without recalibrating, scored
33/72 without the profile and **56/72 (78%)** with it (decision 027). A profile belongs to one guitar, set of
strings, microphone and room; anything else needs its own calibration.

### Known limitations

Apart from the extras measured above, these come from Basic Pitch's documented
behaviour and haven't been measured on real guitar yet. Phase 6 adds
measurements.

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

## Making tabs

From `backend/` with the environment active:

```bash
python scripts/make_tab.py ../samples/audio_clips/no_chord1.m4a       # audio -> tab
python scripts/make_tab.py clip.mid                                   # MIDI -> tab
python scripts/make_tab.py clip.m4a --method both                     # optimizer vs baseline
python scripts/make_tab.py clip.m4a --json                            # machine-readable
python scripts/make_tab.py clip.m4a --style lead                      # open, balanced (default) or lead
python scripts/make_tab.py clip.m4a --list-notes                      # number the notes
python scripts/make_tab.py clip.m4a --max-fret 19                         # neck length; most classical guitars
python scripts/make_tab.py clip.m4a --alternatives 3                      # several tabs to choose from
python scripts/make_tab.py clip.m4a --start-fret 5 --pin 3:G5         # hints; the rest is solved around them
python scripts/make_tab.py clip.m4a --profile profile.json            # tell strings apart by sound (calibrate.py)
python scripts/make_tab.py chords.mid --chords                        # notes starting together as one chord shape
```

`--pin 3:G5` puts note 3 on the G string at fret 5 (`e` is the high E string,
`E` the low one). `--pin` can be repeated. `--alternatives 3` prints up to
three clearly different tabs. On GuitarSet players 04-05 the first matches the
player on 52% of notes; the best of two (chosen by knowing the answer) matches
70%, and the best of three 77%. That measures how often a good option is on
offer, not accuracy.

Audio goes through transcription first (as in the previous section); MIDI
files skip it. Then five cleanup filters remove notes nobody played: octave
ghosts (`--no-ghost-filter` keeps them), open strings ringing after a
finger lifts (`--no-ring-filter`), quiet low thumps under a louder note
(`--no-thump-filter`) and, for audio, quieter notes starting together with a
louder one (`--no-onset-filter`) and short notes far quieter than the rest of
the clip, mostly handling noise before the first note (`--no-blip-filter`).
`--split-filter` (off by default, decision 029) also joins a note the model
split in two, when the audio shows no new pluck where the second part starts. Each remaining note gets a string and fret,
and the result prints as tab with playability metrics:

```text
Input: no_chord1.m4a (5.61 s, M4A), transcribed in 19.4 s
Notes: 13 detected, removed 1 ringing open string
  ringing open string: B3 at 4.03 s

Optimized:
e|-0-----0-----0-----0-4-|
B|---4-0---4-0---4-0---0-|
G|-----------------------|
D|-----------------------|
A|-----------------------|
E|-----------------------|

                         optimized
position shifts                  0
...
```

Rhythm isn't shown yet: columns are evenly spaced. Simultaneous notes share a
column. `--chords` places notes that each start within 30 ms of the previous one as
one shape on distinct strings, within a 4-fret hand span (milestone 3.9, started);
it turns off the filters that assume single notes. On the first real chord
clips (`chords_1`, `mixed_1`) it puts 38 of 39 notes on the player's string
and fret when given the right notes, but slow strums and noise between chords
still cost a lot end to end.

If `make_tab.py` fails with `No module named 'tab'`, the environment was
installed before the `tab` package existed; rerun `pip install -e . --no-deps`.

## Evaluating against reference tabs

```bash
python scripts/evaluate.py          # every samples/**/<name>.tab.txt with matching audio
python scripts/evaluate.py -v       # also list missed, extra and filtered notes
python scripts/evaluate.py --json
```

For each reference tab it transcribes the matching recording, runs the
cleanup filters and reports two separate scores (decision 005): **detection**
(played notes found, missed and extra) and **string/fret agreement** (given
the *reference* notes, how often each assigner picks the player's string and
fret), plus **in tab**: played notes that come out exactly right in the final
tab. `--no-ghost-filter`, `--no-ring-filter` and `--no-thump-filter` show
what each filter contributes. Results are in [Observed on real recordings](#observed-on-real-recordings).

`--profile profile.json` makes the optimizer's in-tab score use the sound
profile; the fret scores use no audio, so they don't change. `--chords` scores
in chord mode, as `make_tab.py --chords`: reference chords (one `#` line per
chord, notes separated by commas) are placed together for the fret scores.
Detection still matches notes in time order, which can miscount notes inside
a strum.

The model's notes for each clip are saved next to its MIDI
(`outputs/evaluate/<clip>.notes.json`) and reused while the audio and settings
are unchanged, so a second run takes about a second instead of 20;
`--no-cache` runs the model again. `calibrate.py` does the same.

Clips in `samples/holdout/` are skipped by default. They're kept back so the
final score comes from recordings nothing was tuned on; score them with
`python scripts/evaluate.py --holdout`.

### Comparing the assigners on fixed phrases

```bash
python scripts/compare_assigners.py       # metrics for both assigners on each phrase
python scripts/compare_assigners.py -v    # also print both tabs
```

Nine phrases in `tab/phrases.py` cover open position, mid-neck, high runs,
repeated notes, jumps, a pentatonic box, low riffs and a full-neck arpeggio.
Totals (optimizer / baseline, lower is better):

| Position shifts | Fret travel | Max stretch | String changes |
|---|---|---|---|
| 4 / 15 | 121 / 116 | 25 / 27 | 45 / 25 |

The optimizer never shifts more than the baseline on any phrase, and in total
shifts about a quarter as often. The cost is more string changes, which is
what staying in one position takes. Fret travel counts finger moves inside a
box too, so since decision 015 (which stopped charging those as hand movement)
and the weights were tuned on real players (decision 018) it's slightly higher than the baseline's. A test keeps these guarantees.

## API

```bash
cd backend
uvicorn app.main:app --reload      # http://localhost:8000/docs lists the endpoints
```

| Method | Endpoint | What it does |
|---|---|---|
| POST | `/api/transcriptions` | Upload one recording (form field `file`). Returns the job at once (202) |
| GET | `/api/transcriptions/{id}` | The job: status, file name, length, error |
| GET | `/api/transcriptions/{id}/status` | Just the stage, and whether it's finished |
| GET | `/api/transcriptions/{id}/result` | The tab, its notes with string and fret, and metrics (409 until done) |

```bash
curl -F "file=@../samples/audio_clips/no_chord1.m4a" localhost:8000/api/transcriptions
curl -F "file=@clip.m4a" -F max_fret=19 -F style=lead -F chords=true localhost:8000/api/transcriptions
curl localhost:8000/api/transcriptions/<id>/status
curl localhost:8000/api/transcriptions/<id>/result
```

Optional form fields: `max_fret` (1-24, default 24), `style` (`balanced`,
`open` or `lead`) and `chords` (`true` or `false`), as in `make_tab.py`. The job
shows the settings it used; an invalid one gets a 422 that names it.

The upload is checked (type, size, whether it decodes, length) before a job is
made, so a bad file is refused straight away. A job goes pending →
preprocessing → transcribing → post-processing → optimizing the tab →
completed, or failed. Errors always look like
`{"error": {"code": "...", "message": "..."}}`; unexpected failures show only
a generic message and are logged on the server. The tab is the same as
`make_tab.py` with the same settings.

The worker loads the model once, when the server starts (decision 008), so a
job takes well under a second for a 5-30 s clip after the first one (about
2 s). Uploading the same file again with the same settings returns the earlier result at once
(`"cached": true`).

For now jobs and cached results are kept in memory (lost on restart) and run
one at a time on a background thread; files go to a `fretly-jobs` folder in
the system temp folder and aren't cleaned up. The sound profile can't be used
through the API yet.

## Benchmarking

From `backend/` with the environment active:

```bash
python scripts/benchmark_pipeline.py                              # 15/30/60 s synthetic clips
python scripts/benchmark_pipeline.py --repeats 5 --json-out outputs/benchmark.json
python scripts/benchmark_pipeline.py --audio ../samples/riff.wav  # real recordings
```

In one fresh process it measures cold start (TensorFlow import, model load and
first inference), then times each clip with the model **kept loaded** and
**reloaded per job**. Basic Pitch's `predict()` reloads the model on every call
unless it's given a loaded one, which is what the pipeline currently does. It
also reports the real-time factor (RTF = processing time ÷ audio duration) and
process memory.

### Results (2026-11-14)

Windows 11, 16 logical CPUs, CPU only, Python 3.11.9, TensorFlow 2.15.0,
basic-pitch 0.4.0. Synthetic guitar-like clips, 5 runs each; times are the
median, from the Basic Pitch call to the MIDI file being written (FFmpeg
preprocessing not included).

| Cold start | Time |
|---|---|
| Import TensorFlow + Basic Pitch | 7.9 s |
| Load model | 1.1 s |
| First inference (15 s clip) | 2.4 s |
| **Total** | **11.4 s** |

| Clip | Model kept loaded | RTF | Model reloaded per job | RTF |
|---|---|---|---|---|
| 15 s | 0.18 s | 0.012 | 1.42 s | 0.095 |
| 30 s | 0.36 s | 0.012 | 1.72 s | 0.057 |
| 60 s | 0.73 s | 0.012 | 2.04 s | 0.034 |

Memory: 37 MB baseline, 412 MB after model load, 710 MB peak.

What this means:

- With the model kept loaded, inference runs at ~1.2% of real time and scales
  linearly with clip length: a 60 s clip takes under a second.
- Reloading costs a fixed ~1.3 s per job. For a typical 15 s clip that's ~8×
  slower than keeping the model loaded.
- A fresh worker needs ~11 s before its first result. Workers should start
  once and stay up; this rules out starting a process per job.
- At ~0.7 GB per worker, memory (not CPU time) is likely to cap how many
  workers fit on one machine.

These are single-machine numbers on synthetic audio. Real recordings may
produce more notes and slightly different timings. See
[decision 008](docs/decisions.md#008--keep-the-model-loaded-in-each-worker-process).

## Running tests

```bash
cd backend
pytest              # fast suite; model inference is mocked
pytest -m model     # real Basic Pitch inference (requires basic-pitch installed)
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
  app/jobs.py                    job stages and the in-memory job store
  app/settings.py                what a client can choose for one job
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
  tests/                         pytest suite (fixtures generated at runtime)
samples/                         local recordings (audio files are git-ignored)
PROJECT_SPEC.md                  specification and roadmap
```
