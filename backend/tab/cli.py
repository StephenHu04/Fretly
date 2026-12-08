"""Command-line options shared by the scripts in backend/scripts, so they read and check them the same way.

Kept in an installed package because the scripts run as plain files and can't import each other.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pipeline.audio_validation import SUPPORTED_EXTENSIONS
from tab.fretboard import DEFAULT_MAX_FRET, Fretboard
from tab.string_model import Profile

# clean_notes keyword -> (flag, filter name). See tab.cleanup.
FILTERS = {
    "octave_ghosts": ("--no-ghost-filter", "octave-ghost"),
    "ringing_open_strings": ("--no-ring-filter", "ringing open-string"),
    "low_thumps": ("--no-thump-filter", "low-thump"),
    "shared_onsets": ("--no-onset-filter", "shared-onset (audio only)"),
    "quiet_blips": ("--no-blip-filter", "quiet-blip (audio only)"),
}
AUDIO_ONLY_FILTERS = frozenset({"shared_onsets", "quiet_blips"})
# Filters that assume one note at a time. Chords have real octaves, real quiet
# low notes under louder ones, and notes that start together.
SINGLE_NOTE_FILTERS = frozenset({"octave_ghosts", "low_thumps", "shared_onsets", "quiet_blips"})


def add_max_fret(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-fret", type=int, default=DEFAULT_MAX_FRET,
                        help="Highest fret on the guitar (classical: usually 19)")


def fretboard_from(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Fretboard:
    if not 1 <= args.max_fret <= DEFAULT_MAX_FRET:
        parser.error(f"--max-fret must be 1-{DEFAULT_MAX_FRET}")
    return Fretboard(max_fret=args.max_fret)


def add_filter_flags(parser: argparse.ArgumentParser) -> None:
    for flag, name in FILTERS.values():
        parser.add_argument(flag, action="store_true", help=f"Turn off the {name} filter")
    parser.add_argument("--split-filter", action="store_true",
                        help="Join notes the model split in two (audio only; off by default, decision 029)")


def enabled_filters(args: argparse.Namespace, audio: bool = True, chords: bool = False) -> dict[str, bool]:
    """Keyword arguments for ``tab.cleanup.clean_notes``.

    Filters that assume misheard audio are off for MIDI, whose notes are
    written; filters that assume single notes are off when chords are expected.
    The split-note filter is opt-in and also needs the audio samples.
    """
    filters = {
        name: not getattr(args, flag[2:].replace("-", "_"))
        and (audio or name not in AUDIO_ONLY_FILTERS)
        and not (chords and name in SINGLE_NOTE_FILTERS)
        for name, (flag, _) in FILTERS.items()
    }
    filters["split_notes"] = audio and args.split_filter
    return filters


def add_profile(parser: argparse.ArgumentParser, help: str) -> None:
    parser.add_argument("--profile", type=Path, help=help)


def profile_from(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Profile | None:
    if not args.profile:
        return None
    try:
        return Profile.load(args.profile)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"can't read profile: {exc}")


def find_audio(folder: Path, stem: str) -> Path | None:
    """``folder/stem`` with the first supported audio extension that exists."""
    for ext in sorted(SUPPORTED_EXTENSIONS):
        candidate = folder / (stem + ext)
        if candidate.is_file():
            return candidate
    return None
