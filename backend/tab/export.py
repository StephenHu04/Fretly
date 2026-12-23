"""A tab as a MIDI file, each string on its own channel (decision 042).

The notes keep the times they were played at in the recording, so the file
sounds like the recording even though the drawn tab has no rhythm yet. String
1 (high e) is on channel 1 (0 in the file's numbering), string 6 on channel 6:
programs that read guitar MIDI by channel, such as Guitar Pro and MuseScore,
can then show which string each note was on, not just its pitch.
"""

from __future__ import annotations

import io

import pretty_midi

from tab.assign import Assignment
from tab.fretboard import Fretboard
from tab.render import string_labels

NYLON_GUITAR = 24  # General MIDI program 25, "Acoustic Guitar (nylon)", counted from 0


def tab_midi(assignment: Assignment, fretboard: Fretboard) -> bytes:
    """The placed notes as a MIDI file. Unplayable notes have no string, so they're left out."""
    midi = pretty_midi.PrettyMIDI()
    labels = [label.strip() for label in string_labels(fretboard)]
    # One instrument per string, in string order: pretty_midi gives the n-th instrument channel n
    # (skipping the drum channel, which six strings never reach). Empty strings stay, so the
    # channels always match the strings.
    strings = [
        pretty_midi.Instrument(program=NYLON_GUITAR, name=f"String {n} ({label})")
        for n, label in enumerate(labels, start=1)
    ]
    for tab_note in assignment.notes:
        note = tab_note.note
        strings[tab_note.position.string - 1].notes.append(
            pretty_midi.Note(velocity=max(1, min(127, note.velocity)), pitch=note.pitch,
                             start=note.start_s, end=max(note.end_s, note.start_s + 0.01))
        )
    midi.instruments.extend(strings)
    out = io.BytesIO()
    midi.write(out)
    return out.getvalue()
