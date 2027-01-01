// Typed calls to the Fretly API (backend/app/main.py). The browser only talks
// to the API: it never runs the model (decision 038).

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export type Stage =
  | "pending"
  | "preprocessing"
  | "transcribing"
  | "post_processing"
  | "optimizing_tab"
  | "completed"
  | "failed";

export type Style = "balanced" | "open" | "lead";

export interface Settings {
  max_fret: number;
  style: Style;
  chords: boolean;
  profile: string | null;
}

export interface Job {
  id: string;
  status: Stage;
  filename: string;
  audio: { duration_s: number; format: string } | null;
  settings: Settings;
  created_at: string;
  updated_at: string;
  cached: boolean;
  error: { code: string; message: string } | null;
}

export interface JobStatus {
  id: string;
  status: Stage;
  finished: boolean;
  updated_at: string;
}

export interface TabNote {
  start_s: number;
  end_s: number;
  pitch: number;
  name: string;
  velocity: number;
  string: number;
  fret: number;
}

/** One way to play the notes: the tab as text, its notes, and which notes sound together. */
export interface TabVersion {
  tab: string;
  notes: TabNote[];
  /** The tab's columns, as indices into ``notes`` (the same grouping as the text tab). */
  beats: number[][];
  metrics: Record<string, number>;
}

export interface Position {
  string: number;
  fret: number;
}

/** The player's corrections (decision 041): one position per note of the result, null where deleted. */
export interface EditedVersion extends TabVersion {
  positions: (Position | null)[];
  edited_at: string;
}

/** The optimizer's choice, and up to two clearly different ones (decision 040). */
export interface TabResult extends TabVersion {
  id: string;
  alternatives: TabVersion[];
  edited?: EditedVersion;
  unplayable: { start_s: number; end_s: number; pitch: number; name: string }[];
  removed: Record<string, number>;
  detected: number;
}

export interface Health {
  status: string;
  model_loaded: boolean;
  /** "on_demand" on Lambda: each copy loads the model at its first job, so `model_loaded` says little. */
  model_loads?: "at_start" | "on_demand";
  /** "s3" on Lambda: the file goes straight to S3 first (decision 044). Older servers don't say. */
  uploads?: "form" | "s3";
}

/** Where to send a recording when the server takes uploads through S3. */
interface UploadOffer {
  upload: string;
  url: string;
  fields: Record<string, string>;
  max_bytes: number;
}

/** An error the API reported, with its stable code and a message safe to show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** Fetch from the API; a failure, or an error the API reported, becomes an ApiError. */
async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError(0, "unreachable", "Can't reach the Fretly server. Is it running?");
  }
  if (!response.ok) {
    const error = (await response.json().catch(() => null))?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `The server answered ${response.status}.`,
    );
  }
  return response;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init);
  if (response.status === 204) return undefined as T;
  return (await response.json().catch(() => null)) as T;
}

function form(fields: Record<string, string | number | boolean | Blob | null | undefined>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value === null || value === undefined) continue;
    data.append(key, value instanceof Blob ? value : String(value));
  }
  return data;
}

export const health = () => call<Health>("/api/health");

export async function createTranscription(file: File, settings: Partial<Settings> = {}): Promise<Job> {
  const { uploads } = await health();
  if (uploads !== "s3") {
    return call<Job>("/api/transcriptions", { method: "POST", body: form({ file, ...settings }) });
  }
  // On Lambda: ask where to upload, send the file to S3, then make the job from it (decision 044).
  const offer = await call<UploadOffer>("/api/uploads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename: file.name }),
  });
  await sendToS3(offer, file);
  return call<Job>("/api/transcriptions", {
    method: "POST",
    body: form({ upload: offer.upload, filename: file.name, ...settings }),
  });
}

async function sendToS3(offer: UploadOffer, file: File): Promise<void> {
  const data = new FormData();
  for (const [key, value] of Object.entries(offer.fields)) data.append(key, value);
  data.append("file", file); // S3 wants the file after the policy's fields
  let response: Response;
  try {
    response = await fetch(offer.url, { method: "POST", body: data });
  } catch {
    throw new ApiError(0, "upload_failed", "The recording couldn't be uploaded. Check your connection and try again.");
  }
  if (response.ok) return;
  const reply = await response.text().catch(() => "");
  if (reply.includes("EntityTooLarge")) {
    throw new ApiError(413, "file_too_large", `Audio file exceeds the ${offer.max_bytes / (1024 * 1024)} MB limit.`);
  }
  throw new ApiError(response.status, "upload_failed", "The recording couldn't be uploaded. Please try again.");
}

export const getJob = (id: string) => call<Job>(`/api/transcriptions/${encodeURIComponent(id)}`);

export const getStatus = (id: string) => call<JobStatus>(`/api/transcriptions/${encodeURIComponent(id)}/status`);

export const getResult = (id: string) => call<TabResult>(`/api/transcriptions/${encodeURIComponent(id)}/result`);

export function remake(id: string, settings: Partial<Settings>): Promise<Job> {
  return call<Job>(`/api/transcriptions/${encodeURIComponent(id)}/remake`, { method: "POST", body: form(settings) });
}

export const deleteJob = (id: string) =>
  call<void>(`/api/transcriptions/${encodeURIComponent(id)}`, { method: "DELETE" });

export function createProfile(file: File): Promise<{ id: string; tuning: number[]; info: Record<string, unknown> }> {
  return call("/api/profiles", { method: "POST", body: form({ file }) });
}

/** Save corrections: one position per note of the result (null deletes it), or null to undo them all. */
export function editNotes(id: string, positions: (Position | null)[] | null): Promise<TabResult> {
  return call<TabResult>(`/api/transcriptions/${encodeURIComponent(id)}/notes`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ positions }),
  });
}

export type ExportFormat = "txt" | "midi";

/** Where to download one version of a finished tab: "fretly", "edited" or "option-2" and so on (decision 042). */
export function exportUrl(id: string, format: ExportFormat, version: string): string {
  const query = new URLSearchParams({ format, version });
  return `${API_URL}/api/transcriptions/${encodeURIComponent(id)}/export?${query}`;
}

/** The recording as it was uploaded, to hear a note (decision 043). */
export async function getRecording(id: string): Promise<Blob> {
  const response = await request(`/api/transcriptions/${encodeURIComponent(id)}/recording`);
  return response.blob();
}
