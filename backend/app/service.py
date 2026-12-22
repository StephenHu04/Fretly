"""Turn one validated recording into a tab, reporting each stage as it starts.

The same steps and defaults as ``scripts/make_tab.py``, so the API and the
command line agree.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.jobs import JobStatus
from app.settings import TabSettings
from pipeline.errors import PipelineError
from pipeline.preprocess import preprocess_audio
from pipeline.run import preprocessed_path
from pipeline.transcribe import PredictFn, transcribe
from tab.alternatives import alternatives
from tab.assign import Assignment
from tab.cleanup import SINGLE_NOTE_FILTERS, clean_notes
from tab.fretboard import Fretboard
from tab.metrics import measure
from tab.optimizer import STYLES
from tab.render import beats, render_tab
from tab.string_model import Profile, read_samples

# Other tabs offered beside the chosen one, so a player can pick the one that
# matches how they played (decision 040).
ALTERNATIVES = 2


def make_tab(
    audio: Path,
    work_dir: Path,
    on_stage: Callable[[JobStatus], None],
    predict_fn: PredictFn | None = None,
    settings: TabSettings | None = None,
    profile: Profile | None = None,
) -> dict[str, Any]:
    """Preprocess, transcribe, clean up and place ``audio``; return the result the API serves.

    ``predict_fn`` is the model to use (``load_model_predict`` keeps one
    loaded); without it the model is loaded for this call. Raises
    PipelineError (with a safe code and message) from the stage that fails.
    With ``profile``, strings are also told apart by their sound, as
    ``make_tab.py --profile`` does (decision 027).
    """
    settings = settings or TabSettings()
    fretboard = Fretboard(max_fret=settings.max_fret)

    on_stage(JobStatus.PREPROCESSING)
    wav = preprocess_audio(audio, preprocessed_path(audio, work_dir))

    on_stage(JobStatus.TRANSCRIBING)
    transcription = transcribe(wav, work_dir / f"{audio.stem}.mid", predict_fn=predict_fn)

    on_stage(JobStatus.POST_PROCESSING)
    # Filters that assume one note at a time would delete real chord notes.
    off = dict.fromkeys(SINGLE_NOTE_FILTERS, False) if settings.chords else {}
    samples = sound = None
    if profile is not None:
        try:
            samples = read_samples(wav)
        except ValueError as exc:
            raise PipelineError("unreadable_audio", "The converted audio couldn't be read.") from exc
    cleanup = clean_notes(transcription.notes, fretboard, **off, samples=samples)
    if profile is not None:
        try:
            sound = profile.string_probabilities(samples, cleanup.kept, fretboard)
        except ValueError as exc:
            raise PipelineError("profile_mismatch", "The sound profile doesn't fit this guitar's tuning.") from exc

    on_stage(JobStatus.OPTIMIZING_TAB)
    # The optimizer's choice first, then up to ALTERNATIVES clearly different ones.
    chosen, *others = alternatives(cleanup.kept, fretboard, 1 + ALTERNATIVES, STYLES[settings.style],
                                   sound=sound, chords=settings.chords)

    def described(assignment: Assignment) -> dict[str, Any]:
        return {
            "tab": render_tab(assignment, fretboard),
            "notes": assignment.notes_to_dicts(),
            "beats": beats(assignment),
            "metrics": measure(assignment, chords=settings.chords).to_dict(),
        }

    return {
        **described(chosen),
        "alternatives": [described(other) for other in others],
        "unplayable": [n.to_dict() for n in chosen.unplayable],
        "removed": {reason: len(notes) for reason, notes in cleanup.removed.items()},
        "detected": len(transcription.notes),
    }
