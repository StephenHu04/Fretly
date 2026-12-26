"use client";

import { useRouter } from "next/navigation";
import { type ChangeEvent, type DragEvent, type FormEvent, use, useEffect, useState } from "react";
import { browser } from "react-dom";

import { ApiError, createProfile, createTranscription, type Style } from "@/lib/api";
import { loadSettings, MAX_FRET_LIMIT, type SavedSettings, saveSettings } from "@/lib/saved-settings";

import styles from "./upload-form.module.css";

// The API's limits (pipeline/audio_validation.py), checked here first so a
// wrong file is caught before it's uploaded. The API checks them again.
export const EXTENSIONS = [".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif", ".m4a", ".aac"];
export const MAX_BYTES = 50 * 1024 * 1024;
export const MAX_SECONDS = 120;

const STYLE_HELP: Record<Style, string> = {
  balanced: "Balanced: short hand moves, low frets when it's a tie",
  open: "Open: prefers open strings and the first frets",
  lead: "Lead: stays around the 7th fret, fewer position shifts",
};

/** What's wrong with this file before it's uploaded, if anything. */
export function checkFile(file: File): string | null {
  const dot = file.name.lastIndexOf(".");
  const extension = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
  if (!EXTENSIONS.includes(extension)) return `Unsupported file type. Allowed: ${EXTENSIONS.join(", ")}.`;
  if (file.size > MAX_BYTES) return `The file is over the ${MAX_BYTES / (1024 * 1024)} MB limit.`;
  if (file.size === 0) return "The file is empty.";
  return null;
}

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

/** Choose a recording, hear it, choose the settings, and send it. Rendered only in the browser. */
export function UploadForm() {
  use(browser("The form uses the settings saved in this browser."));
  const router = useRouter();
  const [settings, setSettings] = useState<SavedSettings>(() => loadSettings());
  const [fretText, setFretText] = useState(() => String(settings.maxFret));
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);
  const [unplayable, setUnplayable] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"uploading" | "profile" | null>(null);
  const [dragging, setDragging] = useState(false);

  useEffect(() => saveSettings(settings), [settings]);

  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setPreview(url); // eslint-disable-line react-hooks/set-state-in-effect -- the URL must be made and freed together
    return () => URL.revokeObjectURL(url);
  }, [file]);

  function choose(chosen: File | undefined) {
    if (!chosen) return;
    const problem = checkFile(chosen);
    setError(problem);
    setSeconds(null);
    setUnplayable(false);
    setPreview(null);
    setFile(problem ? null : chosen);
  }

  function update(change: Partial<SavedSettings>) {
    setSettings((current) => ({ ...current, ...change }));
  }

  async function addProfile(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0];
    event.target.value = ""; // so choosing the same file again still counts
    if (!chosen) return;
    setBusy("profile");
    setError(null);
    try {
      const stored = await createProfile(chosen);
      update({ profile: { id: stored.id, name: chosen.name }, chords: false });
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(null);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setBusy("uploading");
    setError(null);
    try {
      const job = await createTranscription(file, {
        max_fret: settings.maxFret,
        style: settings.style,
        chords: settings.chords,
        profile: settings.profile?.id ?? null,
      });
      router.push(`/job?id=${encodeURIComponent(job.id)}`);
    } catch (e) {
      setError(message(e));
      setBusy(null);
    }
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files[0]);
  }

  const tooLong = seconds !== null && seconds > MAX_SECONDS;

  return (
    <form className={styles.form} onSubmit={submit}>
      <label
        className={`${styles.drop} ${dragging ? styles.dragging : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
      >
        <input
          className={styles.hidden}
          type="file"
          accept={["audio/*", ...EXTENSIONS].join(",")}
          aria-label="Recording"
          onChange={(e) => choose(e.target.files?.[0])}
        />
        <strong>{file ? file.name : "Choose a recording"}</strong>
        <span className={styles.hint}>
          {file ? "Choose or drop another to replace it" : `or drop it here · up to ${MAX_SECONDS} s, ${MAX_BYTES / (1024 * 1024)} MB`}
        </span>
      </label>

      {preview && !unplayable && (
        <audio
          className={styles.audio}
          controls
          src={preview}
          onLoadedMetadata={(e) => setSeconds(e.currentTarget.duration)}
          onError={() => setUnplayable(true)}
        />
      )}
      {unplayable && (
        // Browsers play fewer formats than the server reads (Chrome can't play AIFF, for one).
        <p role="status" className={styles.hint}>
          This browser can&apos;t play this file, so there&apos;s no preview. Fretly can still make its tab.
        </p>
      )}
      {tooLong && (
        <p role="alert" className={styles.error}>
          This recording is {Math.round(seconds ?? 0)} s long. The limit is {MAX_SECONDS} s: trim it first.
        </p>
      )}

      <fieldset className={styles.settings}>
        <legend>Settings</legend>

        <div className={styles.field}>
          <label className={styles.field}>
            <span>Highest fret on your guitar</span>
            <input
              type="number"
              aria-describedby="fret-hint"
              min={1}
              max={MAX_FRET_LIMIT}
              value={fretText}
              onChange={(e) => {
                // The box may hold anything while typing; only a valid fret is used.
                setFretText(e.target.value);
                const fret = Number(e.target.value);
                if (e.target.value !== "" && Number.isInteger(fret) && fret >= 1 && fret <= MAX_FRET_LIMIT) {
                  update({ maxFret: fret });
                }
              }}
              onBlur={() => setFretText(String(settings.maxFret))}
            />
          </label>
          <span id="fret-hint" className={styles.hint}>
            Classical guitars usually have 19, electric guitars 21 to 24.
          </span>
        </div>

        <label className={styles.check}>
          <input
            type="checkbox"
            checked={settings.chords}
            disabled={settings.profile !== null}
            onChange={(e) => update({ chords: e.target.checked })}
          />
          <span>
            Chords: place notes that start together as one shape
            {settings.profile && <em className={styles.hint}> (not with a sound profile yet)</em>}
          </span>
        </label>

        {/* Open when a style or profile is saved, so neither is used out of sight. */}
        <details
          className={styles.advanced}
          open={settings.style !== "balanced" || settings.profile !== null || undefined}
        >
          <summary>Advanced</summary>
          <label className={styles.field}>
            <span>Playing style</span>
            <select value={settings.style} onChange={(e) => update({ style: e.target.value as Style })}>
              {(Object.keys(STYLE_HELP) as Style[]).map((style) => (
                <option key={style} value={style}>
                  {STYLE_HELP[style]}
                </option>
              ))}
            </select>
          </label>
          <p className={styles.hint}>
            Which hand position Fretly tries first. You can also pick another one once the tab is made.
          </p>
          <div className={styles.field}>
            <span>Sound profile</span>
            {settings.profile ? (
              <div className={styles.row}>
                <span>{settings.profile.name}</span>
                <button type="button" onClick={() => update({ profile: null })}>
                  Remove
                </button>
              </div>
            ) : (
              <label className={styles.row}>
                <input
                  className={styles.hidden}
                  type="file"
                  accept=".json,application/json"
                  aria-label="Sound profile"
                  onChange={addProfile}
                />
                <span className={styles.pick}>{busy === "profile" ? "Storing…" : "Choose a profile (.json)"}</span>
              </label>
            )}
            <p className={styles.hint}>
              Optional: the file <code>calibrate.py</code> makes from a recording of each string, so Fretly can tell
              your strings apart by their sound.
            </p>
          </div>
        </details>
      </fieldset>

      {error && (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      )}

      <button className={styles.submit} type="submit" disabled={!file || tooLong || busy !== null}>
        {busy === "uploading" ? "Uploading…" : "Make the tab"}
      </button>
    </form>
  );
}
