# Sample recordings

Local guitar recordings for manual testing. Audio files in this folder are
git-ignored to keep the repository small; reference tabs (`*.tab.txt`) and the
sound profile (`calibration/profile.json`) are committed.

## Recording a test clip

For the MVP, a good sample is:

- A single clean (undistorted) guitar, ideally DI or a close mic.
- Standard tuning (E A D G B E).
- 15–60 seconds long.
- A simple single-note melody first; a few simple chords later.
- WAV or FLAC (lossless) at 44.1 or 48 kHz is best. Phone recordings in M4A
  (e.g. iPhone Voice Memos; set Audio Quality to Lossless) work too.

Suggested name: `clean_melody_01.wav`. When a recording has a known reference
(a MIDI file or a tab you played from), keep it next to the audio with the same
base name, e.g. `clean_melody_01.tab.txt`. Phase 6 evaluation will use these.

Check a clip with:

```bash
python scripts/inspect_audio.py ../samples/clean_melody_01.wav
```

(run from `backend/` with the virtual environment active).

## Folders

- `audio_clips/`: clips with reference tabs, used while developing.
- `holdout/`: clips kept back for a final check; `evaluate.py` skips them
  unless given `--holdout` or their paths.
- `calibration/`: one recording per string (open to fret 12) for
  `scripts/calibrate.py`, and the profile it writes.

