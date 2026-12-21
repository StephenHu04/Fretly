"""What a client can choose for one transcription."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from tab.fretboard import DEFAULT_MAX_FRET
from tab.optimizer import STYLES

PROFILE_ID = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class TabSettings:
    """Hashable, so it can be part of the result cache's key."""

    max_fret: int = DEFAULT_MAX_FRET
    style: str = "balanced"
    chords: bool = False
    profile: str | None = None  # a stored sound profile's ID (its SHA-256), decision 037

    def __post_init__(self) -> None:
        if not 1 <= self.max_fret <= DEFAULT_MAX_FRET:
            raise ValueError(f"max_fret must be 1-{DEFAULT_MAX_FRET}")
        if self.style not in STYLES:
            raise ValueError(f"style must be one of: {', '.join(STYLES)}")
        if self.profile is not None and not PROFILE_ID.fullmatch(self.profile):
            raise ValueError("profile must be a profile ID")
        if self.profile is not None and self.chords:
            raise ValueError("a sound profile doesn't work with chords yet")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
