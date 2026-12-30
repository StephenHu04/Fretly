import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  API_URL,
  createTranscription,
  deleteJob,
  exportUrl,
  getRecording,
  getStatus,
  health,
  remake,
} from "./api";

function answer(status: number, body?: unknown) {
  return vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status }));
}

afterEach(() => vi.unstubAllGlobals());

describe("api", () => {
  it("reads a successful answer", async () => {
    const fetch = answer(200, { status: "ok", model_loaded: true });
    vi.stubGlobal("fetch", fetch);
    await expect(health()).resolves.toEqual({ status: "ok", model_loaded: true });
    expect(fetch).toHaveBeenCalledWith(`${API_URL}/api/health`, undefined);
  });

  it("turns the API's error shape into an ApiError", async () => {
    vi.stubGlobal("fetch", answer(404, { error: { code: "job_not_found", message: "No transcription with that ID." } }));
    const error = await getStatus("x").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, code: "job_not_found", message: "No transcription with that ID." });
  });

  it("reports an unreachable server plainly", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    await expect(health()).rejects.toMatchObject({ code: "unreachable" });
  });

  it("copes with an error that isn't JSON", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("Bad gateway", { status: 502 })));
    await expect(health()).rejects.toMatchObject({ status: 502, code: "http_error" });
  });

  it("sends the file and only the settings given", async () => {
    const fetch = answer(202, { id: "j1", status: "pending" });
    vi.stubGlobal("fetch", fetch);
    const file = new File(["sound"], "clip.wav", { type: "audio/wav" });
    await createTranscription(file, { max_fret: 19, chords: false, profile: null });
    const [url, init] = fetch.mock.calls[1] as unknown as [string, RequestInit]; // after asking how to upload
    expect(url).toBe(`${API_URL}/api/transcriptions`);
    const body = init.body as FormData;
    expect((body.get("file") as File).name).toBe("clip.wav");
    expect(body.get("max_fret")).toBe("19");
    expect(body.get("chords")).toBe("false");
    expect(body.has("profile")).toBe(false);
  });

  it("treats 204 as done", async () => {
    vi.stubGlobal("fetch", answer(204));
    await expect(deleteJob("j1")).resolves.toBeUndefined();
  });
});

it("remakes a job with only the settings given", async () => {
  const fetch = vi.fn(async () => Response.json({ id: "j2" }, { status: 202 }));
  vi.stubGlobal("fetch", fetch);
  await expect(remake("j1", { style: "lead", profile: null })).resolves.toEqual({ id: "j2" });
  const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe(`${API_URL}/api/transcriptions/j1/remake`);
  const body = init.body as FormData;
  expect([...body.keys()]).toEqual(["style"]); // null means "leave it", so it isn't sent
});

it("builds download links", () => {
  expect(exportUrl("a/b", "midi", "option-2")).toBe(`${API_URL}/api/transcriptions/a%2Fb/export?format=midi&version=option-2`);
});

it("fetches the recording, or says why it can't", async () => {
  const fetch = vi.fn(async () => new Response(new Uint8Array([1, 2, 3]), { headers: { "Content-Type": "audio/wav" } }));
  vi.stubGlobal("fetch", fetch);
  const blob = await getRecording("j1");
  expect(fetch).toHaveBeenCalledWith(`${API_URL}/api/transcriptions/j1/recording`, undefined);
  expect([blob.type, blob.size]).toEqual(["audio/wav", 3]);

  vi.stubGlobal("fetch", answer(410, { error: { code: "recording_gone", message: "The recording is no longer kept." } }));
  await expect(getRecording("j1")).rejects.toMatchObject({ status: 410, code: "recording_gone" });
});

describe("uploads through S3 (decision 044)", () => {
  const OFFER = { upload: "uploads/abc.wav", url: "https://bucket.s3.example/", fields: { key: "uploads/abc.wav", policy: "p" }, max_bytes: 52428800 };

  function lambda(s3: Response | Error) {
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/api/health")) return Response.json({ status: "ok", model_loaded: true, uploads: "s3" });
      if (url.endsWith("/api/uploads")) return Response.json(OFFER, { status: 201 });
      if (url === OFFER.url) {
        if (s3 instanceof Error) throw s3;
        return s3.clone();
      }
      return Response.json({ id: "j1", status: "pending", sent: init?.body }, { status: 202 });
    });
    vi.stubGlobal("fetch", fetch);
    return fetch;
  }

  it("asks where to upload, sends the file to S3, then makes the job from it", async () => {
    const fetch = lambda(new Response(null, { status: 204 }));
    const file = new File(["sound"], "riff.wav", { type: "audio/wav" });
    await createTranscription(file, { max_fret: 19 });
    const calls = fetch.mock.calls as unknown as [string, RequestInit][];
    expect(calls.map(([url]) => url)).toEqual([
      `${API_URL}/api/health`, `${API_URL}/api/uploads`, OFFER.url, `${API_URL}/api/transcriptions`,
    ]);
    expect(JSON.parse(String(calls[1][1].body))).toEqual({ filename: "riff.wav" });
    const toS3 = calls[2][1].body as FormData;
    expect([...toS3.keys()]).toEqual(["key", "policy", "file"]); // the file last, as S3 wants
    const job = calls[3][1].body as FormData;
    expect([job.get("upload"), job.get("filename"), job.get("max_fret"), job.has("file")]).toEqual([
      "uploads/abc.wav", "riff.wav", "19", false,
    ]);
  });

  it("says why S3 refused the file", async () => {
    const file = new File(["sound"], "riff.wav");
    lambda(new Response("<Error><Code>EntityTooLarge</Code></Error>", { status: 400 }));
    await expect(createTranscription(file)).rejects.toMatchObject({ code: "file_too_large", message: /50 MB/ });
    lambda(new Response("<Error><Code>AccessDenied</Code></Error>", { status: 403 }));
    await expect(createTranscription(file)).rejects.toMatchObject({ code: "upload_failed" });
    lambda(new TypeError("Failed to fetch"));
    await expect(createTranscription(file)).rejects.toMatchObject({ code: "upload_failed", message: /connection/ });
  });
});
