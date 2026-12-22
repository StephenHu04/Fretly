"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { describePosition } from "@/lib/alphatex";
import { ApiError, getJob, getResult, type Job, type Stage, type TabResult, type TabVersion } from "@/lib/api";

import styles from "./job-view.module.css";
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

/** The chosen version first, then the alternatives. Results saved before decision 040 have neither beats nor alternatives. */
export function versionsOf(result: TabResult): TabVersion[] {
  const withBeats = (v: TabVersion): TabVersion => ({ ...v, beats: v.beats ?? v.notes.map((_, i) => [i]) });
  return [withBeats(result), ...(result.alternatives ?? []).map(withBeats)];
}

function Done({ job, result }: { job: Job; result: TabResult }) {
  const removed = Object.values(result.removed).reduce((a, b) => a + b, 0);
  const versions = versionsOf(result);
  const [shown, setShown] = useState(0);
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
            {versions.map((version, i) => (
              <button
                key={i}
                type="button"
                className={styles.choice}
                aria-pressed={i === shown}
                onClick={() => setShown(i)}
              >
                <strong>{i === 0 ? "Fretly's choice" : `Option ${i + 1}`}</strong>
                <span>{describePosition(version)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      <TabView key={shown} version={versions[shown]} />
      <p className={styles.muted}>
        Notes are spaced evenly, in the order they were played: there&apos;s no rhythm yet.
      </p>
      <Link href="/">Upload another recording</Link>
    </div>
  );
}
