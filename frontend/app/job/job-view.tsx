"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { describePosition } from "@/lib/alphatex";
import {
  ApiError,
  deleteJob,
  editNotes,
  exportUrl,
  getJob,
  getResult,
  type Job,
  type Position,
  type Stage,
  type TabResult,
  type TabVersion,
} from "@/lib/api";

import styles from "./job-view.module.css";
import { NoteEditor, type Saving } from "./note-editor";
import { useNotePlayer } from "./note-player";
import { TabView } from "./tab-view";

export const POLL_MS = 1000;
const RETRY_MS = 3000;

/** The stages a job goes through, in order, as the user sees them. */
export const STAGES: { stage: Stage; label: string }[] = [
  { stage: "pending", label: "Waiting its turn" },
  { stage: "preprocessing", label: "Converting the audio" },
  { stage: "transcribing", label: "Finding the notes" },
  { stage: "post_processing", label: "Cleaning up the notes" },
  { stage: "optimizing_tab", label: "Choosing strings and frets" },
];

type View =
  | { kind: "loading" }
  | { kind: "running"; job: Job; lost: boolean }
  | { kind: "failed"; job: Job }
  | { kind: "done"; job: Job; result: TabResult }
  | { kind: "error"; message: string };

export function JobView() {
  const id = useSearchParams().get("id");
  if (!id) {
    return (
      <p role="alert">
        No job was given. <Link href="/">Upload a recording</Link>.
      </p>
    );
  }
  return <JobProgress key={id} id={id} />;
}

/** Follows one job until it finishes, then shows its tab or why it failed. */
export function JobProgress({ id, pollMs = POLL_MS, retryMs = RETRY_MS }: { id: string; pollMs?: number; retryMs?: number }) {
  const [view, setView] = useState<View>({ kind: "loading" });

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function poll() {
      try {
        const job = await getJob(id);
        if (!live) return;
        if (job.status === "failed") return setView({ kind: "failed", job });
        if (job.status !== "completed") {
          setView({ kind: "running", job, lost: false });
          timer = setTimeout(poll, pollMs);
          return;
        }
        const result = await getResult(id);
        if (live) setView({ kind: "done", job, result });
      } catch (e) {
        if (!live) return;
        if (e instanceof ApiError && e.code === "unreachable") {
          // Keep trying: the job carries on without us, and the server may be back soon.
          setView((v) => (v.kind === "running" ? { ...v, lost: true } : { kind: "error", message: e.message }));
          timer = setTimeout(poll, retryMs);
          return;
        }
        setView({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
      }
    }

    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, pollMs, retryMs]);

  switch (view.kind) {
    case "loading":
      return <p role="status">Loading the job…</p>;
    case "error":
      return (
        <div className={styles.stack}>
          <p role="alert" className={styles.error}>
            {view.message}
          </p>
          <Link href="/">Upload a recording</Link>
        </div>
      );
    case "running":
      return (
        <div className={styles.stack}>
          <Heading job={view.job} />
          <Stages current={view.job.status} />
          {view.lost && (
            <p role="alert" className={styles.error}>
              Lost contact with the server. Trying again…
            </p>
          )}
        </div>
      );
    case "failed":
      return (
        <div className={styles.stack}>
          <Heading job={view.job} />
          <p role="alert" className={styles.error}>
            {view.job.error?.message ?? "This job failed."}
          </p>
          <Link href="/">Try another recording</Link>
        </div>
      );
    case "done":
      return <Done job={view.job} result={view.result} />;
  }
}

function Heading({ job }: { job: Job }) {
  const { settings, audio } = job;
  const details = [
    audio && `${audio.duration_s.toFixed(1)} s`,
    `frets up to ${settings.max_fret}`,
    `${settings.style} style`,
    settings.chords && "chords",
    settings.profile && "sound profile",
  ].filter(Boolean);
  useEffect(() => {
    document.title = `${job.filename} · Fretly`;
  }, [job.filename]);
  return (
    <div>
      <h1 className={styles.title}>{job.filename}</h1>
      <p className={styles.muted}>{details.join(" · ")}</p>
    </div>
  );
}

function Stages({ current }: { current: Stage }) {
  const at = STAGES.findIndex((s) => s.stage === current);
  return (
    <ol className={styles.stages} aria-label="Progress">
      {STAGES.map(({ stage, label }, i) => {
        const state = i < at ? "done" : i === at ? "current" : "todo";
        return (
          <li key={stage} className={styles[state]} aria-current={state === "current" ? "step" : undefined}>
            <span className={styles.marker} aria-hidden>
              {state === "done" ? "✓" : i + 1}
            </span>
            {label}
            {state === "current" && "…"}
          </li>
        );
      })}
    </ol>
  );
}

export interface Shown {
  label: string;
  /** The API's name for this version, for downloads. */
  exportName: string;
  version: TabVersion;
  /** One position per note of the result, null where deleted: what an edit starts from. */
  positions: (Position | null)[];
  /** The result's note for each of ``version.notes``. */
  original: number[];
}

/**
 * The versions to choose from: the player's corrections if any, then Fretly's
 * choice, then the alternatives. Results saved before decision 040 have
 * neither beats nor alternatives.
 */
export function versionsOf(result: TabResult): Shown[] {
  const withBeats = (v: TabVersion): TabVersion => ({ ...v, beats: v.beats ?? v.notes.map((_, i) => [i]) });
  const whole = (v: TabVersion) => ({
    positions: v.notes.map((n) => ({ string: n.string, fret: n.fret })),
    original: v.notes.map((_, i) => i),
  });
  const versions: Shown[] = [
    { label: "Fretly's choice", exportName: "fretly", version: withBeats(result), ...whole(result) },
    ...(result.alternatives ?? []).map((v, i) => ({
      label: `Option ${i + 2}`,
      exportName: `option-${i + 2}`,
      version: withBeats(v),
      ...whole(v),
    })),
  ];
  if (result.edited) {
    const { positions } = result.edited;
    const original = positions.flatMap((p, i) => (p ? [i] : []));
    versions.unshift({ label: "Your corrections", exportName: "edited", version: result.edited, positions, original });
  }
  return versions;
}

function Done({ job, result: first }: { job: Job; result: TabResult }) {
  const [result, setResult] = useState(first);
  const [shown, setShown] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [saving, setSaving] = useState<Saving>({ kind: "idle" });
  const { hearing, hear } = useNotePlayer(job.id);
  const editor = useRef<HTMLDivElement>(null);
  const versions = versionsOf(result);
  const current = versions[Math.min(shown, versions.length - 1)];
  const removed = Object.values(result.removed).reduce((a, b) => a + b, 0);

  async function save(positions: (Position | null)[] | null) {
    setSaving({ kind: "saving" });
    try {
      setResult(await editNotes(job.id, positions));
      setShown(0); // the corrections, or Fretly's choice after undoing them
      setSaving({ kind: "saved" });
    } catch (e) {
      setSaving({ kind: "failed", message: e instanceof ApiError ? e.message : "The correction wasn't saved." });
    }
  }

  return (
    <div className={styles.stack}>
      <Heading job={job} />
      <p>
        {result.notes.length} notes placed
        {removed > 0 && `, ${removed} of the ${result.detected} detected removed as noise`}
        {result.unplayable.length > 0 && `, ${result.unplayable.length} out of the guitar's range`}.
        {job.cached && " Same file and settings as before, so this is the earlier tab."}
      </p>

      {versions.length > 1 && (
        <div className={styles.versions}>
          <p className={styles.muted}>
            The same notes fit more than one hand position. Pick the one closest to how you played:
          </p>
          <div className={styles.choices} role="group" aria-label="Ways to play this">
            {versions.map((v, i) => (
              <button
                key={v.label}
                type="button"
                className={styles.choice}
                aria-pressed={v === current}
                onClick={() => setShown(i)}
              >
                <strong>{v.label}</strong>
                <span>{describePosition(v.version)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      <TabView
        key={`${current.label} ${result.edited?.edited_at ?? ""}`}
        version={current.version}
        onNoteClick={(i) => {
          setSelected(current.original[i]);
          editor.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }); // on a phone it's below the tab
        }}
        selected={selected === null || !current.original.includes(selected) ? null : current.original.indexOf(selected)}
      />
      <p className={styles.muted}>
        Notes are spaced evenly, in the order they were played: there&apos;s no rhythm yet.
      </p>

      <div className={styles.downloads} role="group" aria-label="Download this version">
        <span>Download {current === versions[0] && versions.length === 1 ? "the tab" : `“${current.label}”`}:</span>
        <a href={exportUrl(job.id, "txt", current.exportName)} download>
          Text (.txt)
        </a>
        <a href={exportUrl(job.id, "midi", current.exportName)} download>
          MIDI (.mid)
        </a>
      </div>

      {result.notes.length === 0 ? (
        <p className={styles.muted}>
          No notes to correct. If you played something, try recording closer to the guitar, or a little louder.
        </p>
      ) : (
        <div ref={editor}>
          <NoteEditor
            notes={result.notes}
            positions={current.positions}
            maxFret={job.settings.max_fret}
            selected={selected}
            saving={saving}
            edited={result.edited !== undefined}
            onSelect={setSelected}
            onChange={save}
            onUndoAll={() => save(null)}
            hearing={hearing}
            onHear={hear}
          />
        </div>
      )}
      <footer className={styles.footer}>
        <Link href="/">Upload another recording</Link>
        <DeleteJob id={job.id} />
      </footer>
    </div>
  );
}

type Deleting = "idle" | "asking" | "deleting" | "deleted" | { failed: string };

/** Delete the recording and its tab from the server now, rather than after the week they're kept. */
function DeleteJob({ id }: { id: string }) {
  const [state, setState] = useState<Deleting>("idle");

  async function remove() {
    setState("deleting");
    try {
      await deleteJob(id);
      setState("deleted");
    } catch (e) {
      setState({ failed: e instanceof ApiError ? e.message : "It wasn't deleted." });
    }
  }

  if (state === "deleted") {
    return <p role="status">Deleted: the recording, its tab and your corrections are no longer on the server.</p>;
  }
  return (
    <div className={styles.delete}>
      {state !== "idle" ? ( // still asking after a failure, so trying again is one click
        <>
          <span>Delete the recording and this tab, with your corrections?</span>
          <button type="button" className={styles.danger} disabled={state === "deleting"} onClick={remove}>
            {state === "deleting" ? "Deleting…" : "Yes, delete"}
          </button>
          <button type="button" disabled={state === "deleting"} onClick={() => setState("idle")}>
            Cancel
          </button>
        </>
      ) : (
        <>
          <span className={styles.muted}>
            The recording and tab are kept for 7 days. Which notes you corrected, and how, is kept longer to improve
            Fretly, without the recording or its name.
          </span>
          <button type="button" onClick={() => setState("asking")}>
            Delete them now
          </button>
        </>
      )}
      {typeof state === "object" && (
        <span role="alert" className={styles.error}>
          {state.failed}
        </span>
      )}
    </div>
  );
}
