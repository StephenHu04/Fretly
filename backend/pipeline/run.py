"""Run the audio-to-notes stages in order: validate -> preprocess -> transcribe."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from pipeline.audio_validation import AudioInfo, validate_audio
from pipeline.midi_parser import NoteEvent
from pipeline.preprocess import preprocess_audio
from pipeline.transcribe import TranscriptionResult, TranscriptionSettings, transcribe

# Bump when the notes a transcription produces would change (model version,
# note conversion), so older cached notes aren't reused.
CACHE_VERSION = 1


def preprocessed_path(src: Path, out_dir: Path) -> Path:
    """Where ``transcribe_file`` writes the FFmpeg output for ``src``."""
    return out_dir / f"{src.stem}.22k.wav"


def _cache_path(src: Path, out_dir: Path) -> Path:
    return out_dir / f"{src.stem}.notes.json"


def _cache_key(src: Path, settings: TranscriptionSettings, skip_preprocess: bool) -> dict[str, object]:
    return {
        "version": CACHE_VERSION,
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "settings": settings.to_dict(),
        "skip_preprocess": skip_preprocess,
    }


def _cached_notes(src: Path, out_dir: Path, key: dict[str, object], skip_preprocess: bool) -> list[NoteEvent] | None:
    """Notes saved by an earlier run with the same audio and settings, if its files are all still there."""
    path = _cache_path(src, out_dir)
    needed = [path, out_dir / f"{src.stem}.mid"] + ([] if skip_preprocess else [preprocessed_path(src, out_dir)])
    if not all(p.is_file() for p in needed):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["key"] != key:
            return None
        return [NoteEvent(float(s), float(e), int(p), int(v)) for s, e, p, v in data["notes"]]
    except (ValueError, KeyError, TypeError):
        return None


def transcribe_file(
    src: Path,
    out_dir: Path,
    settings: TranscriptionSettings | None = None,
    skip_preprocess: bool = False,
    cache: bool = False,
) -> tuple[AudioInfo, TranscriptionResult, dict[str, float]]:
    """Validate, preprocess and transcribe ``src``; also return stage timings.

    With ``cache``, the notes are saved next to the MIDI and reused while the
    audio file (by content), the settings and ``CACHE_VERSION`` are unchanged;
    a reused result has a ``cached_s`` timing instead of the stage timings.
    Raises PipelineError from whichever stage fails.
    """
    settings = settings or TranscriptionSettings()
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    info = validate_audio(src)
    timings["validate_s"] = time.perf_counter() - t0

    key = _cache_key(src, settings, skip_preprocess) if cache else None
    if key is not None:
        t0 = time.perf_counter()
        notes = _cached_notes(src, out_dir, key, skip_preprocess)
        if notes is not None:
            timings["cached_s"] = time.perf_counter() - t0
            return info, TranscriptionResult(notes, out_dir / f"{src.stem}.mid", settings), timings

    model_input = src
    if not skip_preprocess:
        t0 = time.perf_counter()
        model_input = preprocess_audio(src, preprocessed_path(src, out_dir))
        timings["preprocess_s"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    result = transcribe(model_input, out_dir / f"{src.stem}.mid", settings)
    timings["transcribe_s"] = time.perf_counter() - t0
    if key is not None:
        notes_data = [[n.start_s, n.end_s, n.pitch, n.velocity] for n in result.notes]
        _cache_path(src, out_dir).write_text(json.dumps({"key": key, "notes": notes_data}), encoding="utf-8")
    return info, result, timings
