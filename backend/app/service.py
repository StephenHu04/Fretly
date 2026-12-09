"""Turn one validated recording into a tab, reporting each stage as it starts.

The same steps and defaults as ``scripts/make_tab.py`` (all cleanup filters,
the optimizer in its balanced style), so the API and the command line agree.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.jobs import JobStatus
from pipeline.preprocess import preprocess_audio
from pipeline.run import preprocessed_path
from pipeline.transcribe import PredictFn, transcribe
from tab.cleanup import clean_notes
from tab.fretboard import Fretboard
from tab.metrics import measure
from tab.optimizer import STYLES, assign_optimized
from tab.render import render_tab


def make_tab(
    audio: Path, work_dir: Path, on_stage: Callable[[JobStatus], None], predict_fn: PredictFn | None = None
) -> dict[str, Any]:
    """Preprocess, transcribe, clean up and place ``audio``; return the result the API serves.

    ``predict_fn`` is the model to use (``load_model_predict`` keeps one
    loaded); without it the model is loaded for this call. Raises
    PipelineError (with a safe code and message) from the stage that fails.
    """
    fretboard = Fretboard()

    on_stage(JobStatus.PREPROCESSING)
    wav = preprocess_audio(audio, preprocessed_path(audio, work_dir))

    on_stage(JobStatus.TRANSCRIBING)
    transcription = transcribe(wav, work_dir / f"{audio.stem}.mid", predict_fn=predict_fn)

    on_stage(JobStatus.POST_PROCESSING)
    cleanup = clean_notes(transcription.notes, fretboard)

    on_stage(JobStatus.OPTIMIZING_TAB)
    assignment = assign_optimized(cleanup.kept, fretboard, STYLES["balanced"])
    return {
        "tab": render_tab(assignment, fretboard),
        "notes": [
            {**t.note.to_dict(), "string": t.position.string, "fret": t.position.fret} for t in assignment.notes
        ],
        "unplayable": [n.to_dict() for n in assignment.unplayable],
        "removed": {reason: len(notes) for reason, notes in cleanup.removed.items()},
        "detected": len(transcription.notes),
        "metrics": measure(assignment).to_dict(),
    }
