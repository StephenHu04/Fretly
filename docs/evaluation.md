# Evaluation

How well Fretly works, measured on real recordings and on GuitarSet. Each
section says when it was measured and on what. Most of the recordings below
were also used to develop Fretly, so the blind tests are the results to trust.
How the scores work, and how to rerun them, is in the
[README](../README.md#checking-the-results).

## Summary

| What | Result | Measured | Details |
|---|---|---|---|
| Blind test: 6 clips from another day, notes exactly right in the tab | **56/72 (78%)** with the sound profile, 33/72 without | 2026-12-03 | [Telling the string from the sound](#telling-the-string-from-the-sound), decision 027 |
| Hearing the notes, 8 single-note clips | 97% of played notes found, 91% of detected notes real | 2026-11-29 | [Real recordings](#observed-on-real-recordings) |
| Fret choice on GuitarSet players nothing was tuned on | 52.4% of the player's positions (baseline 27.8%) | 2026-11-24 | [GuitarSet](#fret-choice-on-guitarset), decision 018 |
| Chords on GuitarSet (players 00-03) | 83.6% of positions, never two notes on one string | 2026-12-03 | [GuitarSet](#fret-choice-on-guitarset), decision 028 |
| First real chord clips (`chords_1`, `mixed_1`) | 35/39 notes heard; 38/39 positions given the right notes; 25/39 end to end, against 35/39 for the lowest-fret baseline | 2026-12-13 | [Chord recordings](#chord-recordings) |
| API, upload to finished tab, model kept loaded | 0.3-0.5 s for 14-30 s clips | 2026-12-09 | [Speed](#speed) |

---

## Observed on real recordings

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

## Telling the string from the sound

Calibration on the player's guitar is described in the
[README](../README.md#telling-the-string-from-the-sound) and decision 023.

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

---

## Fret choice on GuitarSet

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

---

## Alternative tabs

`make_tab.py --alternatives 3` offers up to three clearly different tabs. On
GuitarSet players 04-05 the first matches the player on 52% of notes; the
best of two (chosen by knowing the answer) matches 70%, and the best of three
77%. That measures how often a good option is on offer, not accuracy.

---

## Chord recordings

Two clips with reference tabs: `chords_1` (G, Cmaj7, a D shape and Em, each
strummed once, slowly) and `mixed_1` (single notes and two-note chords).
Measured 2026-12-13 with `python scripts/evaluate.py <clip>.tab.txt --chords`,
which matches a chord's notes in any order within a strum (decision 031):

| | Heard | Extra notes | Positions, given the right notes | In tab: optimizer / baseline |
|---|---|---|---|---|
| Chord mode | 35/39 | 55 | 38/39 | 25/39 / 35/39 |
| Chord mode with `--split-filter` | 35/39 | 38 | 38/39 | 25/39 / 35/39 |

- **Hearing:** every note of `chords_1` is heard. The 4 missed notes are in
  `mixed_1`: E4, F#4 and E4 of the second run, and the B3 of the last chord,
  which a hand check of the audio also didn't find.
- **Positions:** given the right notes, chord mode places them almost exactly
  as played.
- **End to end the baseline wins.** These are open chords, where the lowest
  fret is what's played. The cause is the extra notes, not the fret choice
  or the split-up strums (checked 2026-12-14):
  - Given only the detected notes that match the reference (the noise
    removed by hand), the optimizer places all of them as played: 21/21 on
    `chords_1` and 14/14 on `mixed_1`, even though a strum takes up to 0.6 s
    and the 30 ms window (decision 026) splits it into several groups.
  - With the noise left in, it gets 11/21 on `chords_1`. Harmonics such as B4
    and E5 land in the same group as real notes. They can only be played
    high up (B4 at e7 or above), so they pull the whole shape up the neck.
  - Grouping whole strums (0.75 s) instead of 30 ms makes it worse, even
    on the clean notes: 17/21 on `chords_1` and 2/14 on `mixed_1`, where
    melody notes get merged into chords.
  - Two changes to the chord height cost were tried, both making open strings
    cost nothing as they do for single notes. Each gave 13/21 on `chords_1`
    but lost on GuitarSet players 00-03 (83.3% and 83.1%, against 83.6%),
    so decision 028 stays.

  So the next step is filtering noise inside chords, which needs more chord
  clips at normal strumming speed to tune without fitting these two.
- **Extra notes** are mostly noise while changing chords, overtones, and one
  note heard as two (which `--split-filter` joins).

Before decision 031 these clips were scored in strict time order, which
miscounted notes inside a strum (2026-12-07: 33/39 heard, 57 extras). Both
clips were strummed more slowly than the player normally does; new clips at
normal speed come next (milestone 3.9).

---

## Comparing the assigners on fixed phrases

`python scripts/compare_assigners.py` (add `-v` to print both tabs).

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

---

## Speed

With the API's model kept loaded, upload to finished tab on the dev laptop
(2026-12-09): `no_chord1` (5.6 s of audio) 2.0 s as the first job after
start-up, `no_chord4` (13.7 s) 0.34 s, `chords_1` (30 s) 0.50 s, and 0.08 s
for a repeated upload. Before the model was kept loaded, `no_chord1` took 12 s.

`python scripts/benchmark_pipeline.py` measures the model on its own
(`--repeats 5 --json-out outputs/benchmark.json` to save the numbers,
`--audio clip.m4a` for real recordings):

In one fresh process it measures cold start (TensorFlow import, model load and
first inference), then times each clip with the model **kept loaded** and
**reloaded per job**. Basic Pitch's `predict()` reloads the model on every call
unless it's given a loaded one. The command-line scripts reload it (one job per
process); the API keeps it loaded (decision 008, milestone 4.2). It
also reports the real-time factor (RTF = processing time ÷ audio duration) and
process memory.

### Benchmark results (2026-11-14)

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
[decision 008](decisions.md#008--keep-the-model-loaded-in-each-worker-process).

---

## Observed on synthetic audio

On an 11-note E minor pentatonic run (E2 to E4, synthesised with harmonics,
4.4 s), measured 2026-11-13:

- All 11 notes were detected with correct pitch, and onsets were within ~35 ms.
- 7 extra notes appeared exactly one octave above low notes, at the same
  onset and about half the velocity (second-harmonic ghosts).
- Transcription took ~16 s, almost all of it one-off TensorFlow start-up and
  model loading (see [Speed](#speed)).

This is a smoke test, not an accuracy measurement.

## ONNX Runtime against TensorFlow (2026-12-29)

For the Lambda image (decision 046). The rule, fixed before running: the tab
and both alternatives identical on every development clip with a reference
tab, at `--max-fret 19`; notes' times within 10 ms.

| | TensorFlow 2.15 | ONNX Runtime 1.32 |
|---|---|---|
| Tabs and alternatives, 13 development clips | (reference) | identical on all 13 |
| Notes' times | (reference) | 0.0 ms difference |
| Model load (with TensorFlow's import) | 11.5 s | 0.1 s |
| All 13 clips through the pipeline, model loaded | 7.0 s | 5.0 s |

Clips: `chords_1`, `mixed_1` (chords on), `neck1`, `no_chord1-6`, `pent5`,
`fresh1-3`. No held-out clip. Laptop, Windows 11, CPU only.

Without TensorFlow installed (a fresh venv from `requirements-lambda.lock`,
the Lambda handler called in-process, the smoke test's 1.5 s tone): app
import 1.0 s, first job 6.1 s (mostly importing Basic Pitch and librosa),
second job 0.2 s. The image's size and its cold start under AWS's emulator
are reported by CI's `lambda` job.

## FFmpeg 5.1 against 7.1 (2027-01-01)

For the FFmpeg item in 6.4 (decision 048). The rule, fixed before running:
7.1 is taken if the tab and both alternatives are the same as with 5.1 on
every development clip, through the whole pipeline at `--max-fret 19`.
Windows builds (gyan.dev 5.1.2 and 7.1.1; Debian ships 5.1.9 and 7.1.5, the
same code with fixes on top), ONNX Runtime for the model, on the laptop.

| | FFmpeg 5.1 (Debian 12, until now) | FFmpeg 7.1 (Debian 13) | FFmpeg 9.0.2 (laptop, reference only) |
|---|---|---|---|
| Converted audio, 13 clips | (reference) | differs by at most 1 in 32,768 on each | 29-30 samples shorter on each |
| Tabs and alternatives | (reference) | identical on all 13 | identical on 12; `mixed_1` differs |

Clips as in the ONNX comparison above; no held-out clip. The laptop's
FFmpeg 9 trims the start of AAC recordings by about 30 samples (1.4 ms)
more, so `mixed_1`'s tab on the laptop has differed from the server's. The
scores in this file were measured on the laptop, with its FFmpeg.
