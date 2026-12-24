"use client";

import type { Position, TabNote } from "@/lib/api";
import { describe, positionsFor } from "@/lib/fretboard";

import type { Hearing } from "./note-player";

import styles from "./note-editor.module.css";

export type Saving = { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "failed"; message: string };

const same = (a: Position | null, b: Position | null) => a?.string === b?.string && a?.fret === b?.fret;

/**
 * Correct one note at a time: choose it (here, or by clicking it in the tab),
 * then where it's played, or delete it. ``positions`` has one entry per note
 * of the result, in order (decision 041).
 */
export function NoteEditor({
  notes,
  positions,
  maxFret,
  selected,
  saving,
  edited,
  onSelect,
  onChange,
  onUndoAll,
  hearing,
  onHear,
}: {
  notes: TabNote[];
  positions: (Position | null)[];
  maxFret: number;
  selected: number | null;
  saving: Saving;
  edited: boolean;
  onSelect: (index: number) => void;
  onChange: (positions: (Position | null)[]) => void;
  onUndoAll: () => void;
  hearing: Hearing;
  onHear: (note: TabNote) => void;
}) {
  const busy = saving.kind === "saving";
  const note = selected === null ? null : notes[selected];
  const current = selected === null ? null : positions[selected];

  function place(position: Position | null) {
    if (selected === null) return;
    onChange(positions.map((p, i) => (i === selected ? position : p)));
  }

  return (
    <section className={styles.editor} aria-labelledby="correct-heading">
      <h2 id="correct-heading" className={styles.heading}>
        Correct a note
      </h2>
      <p className={styles.hint}>Click a note in the tab, or choose it here.</p>

      <label className={styles.field}>
        <span>Note</span>
        <select
          aria-label="Note" // the label's text alone; browsers would otherwise add the options' text
          value={selected ?? ""}
          onChange={(e) => e.target.value !== "" && onSelect(Number(e.target.value))}
        >
          <option value="" disabled>
            Choose a note…
          </option>
          {notes.map((n, i) => (
            <option key={i} value={i}>
              {`${i + 1}. ${n.name} at ${n.start_s.toFixed(2)} s · ${positions[i] ? describe(positions[i]) : "deleted"}`}
            </option>
          ))}
        </select>
      </label>

      {note && (
        <div className={styles.row}>
          <button type="button" onClick={() => onHear(note)}>
            ▶ Hear this note
          </button>
          <span role="status" className={hearing.kind === "failed" ? styles.error : styles.hint}>
            {hearing.kind === "loading" && "Loading the recording…"}
            {hearing.kind === "playing" && "Playing…"}
            {hearing.kind === "failed" && hearing.message}
          </span>
        </div>
      )}

      {note && (
        <div className={styles.choices} role="group" aria-label={`Where ${note.name} is played`}>
          {positionsFor(note.pitch, maxFret).map((p) => (
            <button
              key={p.string}
              type="button"
              aria-pressed={same(current, p)}
              disabled={busy}
              onClick={() => !same(current, p) && place(p)}
            >
              {describe(p)}
            </button>
          ))}
          {current ? (
            <button type="button" className={styles.delete} disabled={busy} onClick={() => place(null)}>
              Delete this note
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => place({ string: notes[selected!].string, fret: notes[selected!].fret })}
            >
              Put it back
            </button>
          )}
        </div>
      )}

      <div className={styles.row}>
        {edited && (
          <button type="button" disabled={busy} onClick={onUndoAll}>
            Undo all my corrections
          </button>
        )}
        <span role="status" className={saving.kind === "failed" ? styles.error : styles.hint}>
          {saving.kind === "saving" && "Saving…"}
          {saving.kind === "saved" && "Saved."}
          {saving.kind === "failed" && saving.message}
        </span>
      </div>
    </section>
  );
}
