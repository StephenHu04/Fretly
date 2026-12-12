"""Filters that remove unreliable notes before string/fret assignment.

- Octave ghosts: Basic Pitch sometimes reports a note's second harmonic as an
  extra note one octave up, at the same time and about half the velocity. On
  real recordings quiet ghosts an octave *below* a loud note also appear.
- Ringing open strings: lifting a finger off a fretted note lets the open
  string ring, and the model hears that as a new note (decision 011).
- Low thumps: short, quiet low notes (mostly G2) under a louder note, from
  the guitar body or the pick attack (decision 014).
- Shared onsets: with single notes, one pluck starts one note (decision 020).
- Quiet blips: short notes far quieter than the clip's typical note, from
  handling noise and the body, mostly before the first note (decision 024).
- Split notes: one ringing note heard as two, the second starting as the
  first ends with no new attack in the audio (decision 029). Off by default.

Left in, all of them become notes nobody played.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from statistics import median

import numpy as np

from pipeline.midi_parser import NoteEvent
from tab.fretboard import Fretboard
from tab.string_model import SAMPLE_RATE

OCTAVE = 12

# ``clean_notes`` keywords of the filters that assume misheard audio, so they're
# off for MIDI, whose notes are written...
AUDIO_ONLY_FILTERS = frozenset({"shared_onsets", "quiet_blips"})
# ...and of those that assume one note at a time, so they're off for chords:
# chords have real octaves, real quiet low notes under louder ones, and notes
# that start together.
SINGLE_NOTE_FILTERS = frozenset({"octave_ghosts", "low_thumps", "shared_onsets", "quiet_blips"})


@dataclass(frozen=True)
class GhostFilterSettings:
    # Starting values from synthetic audio; retune on real recordings.
    max_onset_gap_s: float = 0.05
    max_velocity_ratio: float = 0.6
    below: bool = True  # also remove ghosts an octave below (seen on real recordings)

    def __post_init__(self) -> None:
        if self.max_onset_gap_s < 0:
            raise ValueError("max_onset_gap_s must be non-negative")
        if not 0 < self.max_velocity_ratio <= 1:
            raise ValueError("max_velocity_ratio must be in (0, 1]")


@dataclass(frozen=True)
class FilterResult:
    kept: list[NoteEvent]
    removed: list[NoteEvent]


def _split(notes: Iterable[NoteEvent], is_extra: Callable[[NoteEvent, list[NoteEvent]], bool]) -> FilterResult:
    """Sort ``notes`` and remove those ``is_extra(note, all_notes)`` flags.

    Every note is judged against the full input, so removing one note can't
    change the verdict on another. Removed notes are returned rather than
    discarded so callers can show what was filtered.
    """
    ordered = sorted(notes)
    kept: list[NoteEvent] = []
    removed: list[NoteEvent] = []
    for note in ordered:
        (removed if is_extra(note, ordered) else kept).append(note)
    return FilterResult(kept, removed)


def _is_ghost_of(candidate: NoteEvent, base: NoteEvent, settings: GhostFilterSettings) -> bool:
    octave_away = candidate.pitch == base.pitch + OCTAVE or (settings.below and candidate.pitch == base.pitch - OCTAVE)
    return (
        octave_away
        and abs(candidate.start_s - base.start_s) <= settings.max_onset_gap_s
        and candidate.velocity <= settings.max_velocity_ratio * base.velocity
    )


def remove_octave_ghosts(
    notes: Iterable[NoteEvent], settings: GhostFilterSettings | None = None
) -> FilterResult:
    """Drop quiet notes exactly an octave from a louder note starting at the same time.

    A ghost can't protect another note by being removed first.
    """
    settings = settings or GhostFilterSettings()
    # Quadratic, but clips are short (tens to hundreds of notes).
    return _split(notes, lambda note, all_: any(_is_ghost_of(note, base, settings) for base in all_))


@dataclass(frozen=True)
class RingingFilterSettings:
    # Fitted on the four no_chord clips (2026-11-22): catches 6 of 12 ringing
    # notes and no real ones. Retune as more reference clips are added.
    max_lead_s: float = 0.05  # open note may start this long before the fretted note ends
    max_lag_s: float = 0.07  # ...or this long after it
    max_velocity_ratio: float = 0.75

    def __post_init__(self) -> None:
        if self.max_lead_s < 0 or self.max_lag_s < 0:
            raise ValueError("max_lead_s and max_lag_s must be non-negative")
        if not 0 < self.max_velocity_ratio <= 1:
            raise ValueError("max_velocity_ratio must be in (0, 1]")


def _is_ringing_after(
    candidate: NoteEvent, fretted: NoteEvent, open_pitch: int, fretboard: Fretboard, settings: RingingFilterSettings
) -> bool:
    return (
        open_pitch < fretted.pitch <= open_pitch + fretboard.max_fret  # could be fretted on that string
        and fretted.start_s < candidate.start_s
        and -settings.max_lead_s <= candidate.start_s - fretted.end_s <= settings.max_lag_s
        and candidate.velocity <= settings.max_velocity_ratio * fretted.velocity
    )


def remove_ringing_open_strings(
    notes: Iterable[NoteEvent], fretboard: Fretboard, settings: RingingFilterSettings | None = None
) -> FilterResult:
    """Drop notes that look like an open string ringing after a finger lifted off it.

    A note is removed when its pitch is an open string's, a note that could be
    fretted on that string ends right around its onset, and it's clearly
    quieter than that note. The check uses every string a note *could* be on,
    not an assignment, because the assigner may pick a different string from
    the one the player used.
    """
    settings = settings or RingingFilterSettings()
    return _split(notes, lambda note, all_: note.pitch in fretboard.tuning and any(
        _is_ringing_after(note, other, note.pitch, fretboard, settings) for other in all_ if other is not note
    ))


@dataclass(frozen=True)
class ThumpFilterSettings:
    # Fitted on the eight reference clips (2026-11-23); see decision 014.
    min_interval: int = OCTAVE  # semitones below the louder note
    max_lead_s: float = 0.08  # may start this long before the louder note
    max_velocity_ratio: float = 0.8
    max_duration_s: float = 0.35

    def __post_init__(self) -> None:
        if self.min_interval < 1:
            raise ValueError("min_interval must be at least 1")
        if self.max_lead_s < 0 or self.max_duration_s <= 0:
            raise ValueError("max_lead_s must be non-negative and max_duration_s positive")
        if not 0 < self.max_velocity_ratio <= 1:
            raise ValueError("max_velocity_ratio must be in (0, 1]")


def _is_thump_under(candidate: NoteEvent, louder: NoteEvent, settings: ThumpFilterSettings) -> bool:
    return (
        candidate.pitch <= louder.pitch - settings.min_interval
        and louder.start_s - settings.max_lead_s <= candidate.start_s < louder.end_s
        and candidate.end_s - candidate.start_s <= settings.max_duration_s
        and candidate.velocity <= settings.max_velocity_ratio * louder.velocity
    )


def remove_low_thumps(notes: Iterable[NoteEvent], settings: ThumpFilterSettings | None = None) -> FilterResult:
    """Drop short, quiet notes well below a louder note that's sounding at the time.

    On phone recordings the model reports the guitar body's resonance or the
    pick's attack as a low note (mostly G2) whatever note was played. In
    single-note playing nothing else sounds under a note, so a short quiet note
    an octave or more below a louder one is noise. With chords (milestone 3.9)
    a quiet bass note under a melody can be real, so this filter will need to
    be off there.
    """
    settings = settings or ThumpFilterSettings()
    return _split(notes, lambda note, all_: any(_is_thump_under(note, other, settings) for other in all_ if other is not note))


@dataclass(frozen=True)
class OnsetFilterSettings:
    max_onset_gap_s: float = 0.05  # same definition of "together" as tab.guitarset
    # Near-ties are kept: in no_chord2 the real note is the quieter one (0.95).
    max_velocity_ratio: float = 0.9

    def __post_init__(self) -> None:
        if self.max_onset_gap_s < 0:
            raise ValueError("max_onset_gap_s must be non-negative")
        if not 0 < self.max_velocity_ratio <= 1:
            raise ValueError("max_velocity_ratio must be in (0, 1]")


def remove_shared_onsets(notes: Iterable[NoteEvent], settings: OnsetFilterSettings | None = None) -> FilterResult:
    """Drop notes that start together with a clearly louder one.

    Assumes single notes, so it must be off when chords are expected (3.9).
    """
    settings = settings or OnsetFilterSettings()
    return _split(notes, lambda note, all_: any(
        abs(note.start_s - other.start_s) <= settings.max_onset_gap_s
        and note.velocity <= settings.max_velocity_ratio * other.velocity
        for other in all_
        if other is not note
    ))


@dataclass(frozen=True)
class BlipFilterSettings:
    # Chosen on the 13 reference clips (2026-11-28): 13 extras, no played notes.
    max_velocity_ratio: float = 0.65  # of the median velocity of the notes
    max_duration_s: float = 0.3
    min_notes: int = 5  # fewer notes don't give a meaningful median

    def __post_init__(self) -> None:
        if not 0 < self.max_velocity_ratio <= 1:
            raise ValueError("max_velocity_ratio must be in (0, 1]")
        if self.max_duration_s <= 0 or self.min_notes < 1:
            raise ValueError("max_duration_s must be positive and min_notes at least 1")


def remove_quiet_blips(notes: Iterable[NoteEvent], settings: BlipFilterSettings | None = None) -> FilterResult:
    """Drop short notes much quieter than the typical note in the clip.

    On phone recordings handling noise and the guitar body show up as short,
    quiet low notes, often before the first real one, with no louder note to
    compare against (unlike low thumps). Assumes a clip of single notes played
    at a fairly even level; off for MIDI, and must be revisited for chords (3.9).
    """
    settings = settings or BlipFilterSettings()
    ordered = sorted(notes)
    if len(ordered) < settings.min_notes:
        return FilterResult(ordered, [])
    limit = settings.max_velocity_ratio * median(n.velocity for n in ordered)
    return _split(ordered, lambda note, _: note.velocity < limit and note.duration_s < settings.max_duration_s)


@dataclass(frozen=True)
class SplitFilterSettings:
    # Chosen on the development clips (2026-12-07, decision 029): all 11 real
    # repeats rose 13.8 dB or more, 11 of 12 split notes 5.3 dB or less.
    max_gap_s: float = 0.03  # second part starts this close to the first part's end
    min_attack_db: float = 9.5  # a rise at least this big is a new pluck
    window_s: float = 0.025  # energy is compared over this long before and after the onset
    search_s: float = 0.03  # the onset is searched this far either side of the reported time
    harmonics: int = 5

    def __post_init__(self) -> None:
        if self.max_gap_s < 0 or self.search_s < 0:
            raise ValueError("max_gap_s and search_s must be non-negative")
        if self.window_s <= 0 or self.harmonics < 1:
            raise ValueError("window_s must be positive and harmonics at least 1")


_ATTACK_FFT = 2048


def _harmonic_energy_db(segment: np.ndarray, pitch: int, harmonics: int) -> float:
    if len(segment) < 2:
        return -120.0
    mag = np.abs(np.fft.rfft(segment * np.hanning(len(segment)), _ATTACK_FFT))
    f0 = 440.0 * 2 ** ((pitch - 69) / 12)
    energy = 0.0
    for k in range(1, harmonics + 1):
        centre = round(k * f0 * _ATTACK_FFT / SAMPLE_RATE)
        if centre + 1 >= len(mag):
            break
        energy += float(mag[centre - 1 : centre + 2].sum()) ** 2
    return 10 * np.log10(energy + 1e-12)


def onset_attack_db(samples: np.ndarray, note: NoteEvent, settings: SplitFilterSettings | None = None) -> float:
    """How much the note's harmonics rise at its onset, in dB (largest rise near the reported time)."""
    settings = settings or SplitFilterSettings()
    window = int(settings.window_s * SAMPLE_RATE)
    step = int(0.005 * SAMPLE_RATE)
    reach = int(settings.search_s * SAMPLE_RATE)
    centre = int(note.start_s * SAMPLE_RATE)
    rises = []
    for i in range(centre - reach, centre + reach + 1, step):
        if i - window < 0 or i + window > len(samples):
            continue
        before = _harmonic_energy_db(samples[i - window : i], note.pitch, settings.harmonics)
        after = _harmonic_energy_db(samples[i : i + window], note.pitch, settings.harmonics)
        rises.append(after - before)
    return max(rises, default=0.0)


def merge_split_notes(
    notes: Iterable[NoteEvent], samples: np.ndarray, settings: SplitFilterSettings | None = None
) -> FilterResult:
    """Join notes the model split in two: same pitch, back to back, no new attack.

    The model sometimes ends a ringing note and starts it again. Timing and
    loudness alone can't tell that from a real quick repeat, but a real repeat
    is a new pluck and its harmonics jump in the audio. The first part is kept
    and lengthened to the end of the second; the second parts are returned as
    removed. A chain of splits becomes one note.
    """
    settings = settings or SplitFilterSettings()
    kept: list[NoteEvent] = []
    removed: list[NoteEvent] = []
    for note in sorted(notes):
        earlier = next(
            (i for i in range(len(kept) - 1, -1, -1)
             if kept[i].pitch == note.pitch and abs(note.start_s - kept[i].end_s) <= settings.max_gap_s),
            None,
        )
        if earlier is not None and onset_attack_db(samples, note, settings) < settings.min_attack_db:
            kept[earlier] = replace(kept[earlier], end_s=max(kept[earlier].end_s, note.end_s))
            removed.append(note)
        else:
            kept.append(note)
    return FilterResult(sorted(kept), removed)


@dataclass(frozen=True)
class CleanupResult:
    kept: list[NoteEvent]
    removed: dict[str, list[NoteEvent]]  # reason -> notes removed for it


def clean_notes(
    notes: Iterable[NoteEvent],
    fretboard: Fretboard,
    octave_ghosts: bool = True,
    ringing_open_strings: bool = True,
    low_thumps: bool = True,
    shared_onsets: bool = True,
    quiet_blips: bool = True,
    *,
    split_notes: bool = False,
    samples: np.ndarray | None = None,
) -> CleanupResult:
    """Run the enabled filters in order and report what each one removed.

    Split notes are joined first, so the other filters see whole notes; they
    need ``samples``, the preprocessed audio. Quiet blips run last, so the
    median velocity is taken over notes the other filters kept.
    """
    kept = sorted(notes)
    removed: dict[str, list[NoteEvent]] = {}
    if split_notes:
        if samples is None:
            raise ValueError("the split-note filter needs the audio samples")
        result = merge_split_notes(kept, samples)
        kept, removed["split_note"] = result.kept, result.removed
    if octave_ghosts:
        result = remove_octave_ghosts(kept)
        kept, removed["octave_ghost"] = result.kept, result.removed
    if ringing_open_strings:
        result = remove_ringing_open_strings(kept, fretboard)
        kept, removed["ringing_open_string"] = result.kept, result.removed
    if low_thumps:
        result = remove_low_thumps(kept)
        kept, removed["low_thump"] = result.kept, result.removed
    if shared_onsets:
        result = remove_shared_onsets(kept)
        kept, removed["shared_onset"] = result.kept, result.removed
    if quiet_blips:
        result = remove_quiet_blips(kept)
        kept, removed["quiet_blip"] = result.kept, result.removed
    return CleanupResult(kept, removed)
