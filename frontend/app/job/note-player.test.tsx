import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { API_URL } from "@/lib/api";

import { MAX_S, MIN_S, useNotePlayer, windowFor } from "./note-player";

/** Audio as far as the player uses it; jsdom can't play sound. */
class FakeAudio extends EventTarget {
  static made: FakeAudio[] = [];
  static loads = true;
  readyState = 0;
  currentTime = 0;
  play = vi.fn(async () => {});
  pause = vi.fn();
  constructor(readonly src: string) {
    super();
    FakeAudio.made.push(this);
    queueMicrotask(() => {
      if (FakeAudio.loads) this.readyState = 1;
      this.dispatchEvent(new Event(FakeAudio.loads ? "loadedmetadata" : "error"));
    });
  }
}

const fetchRecording = vi.fn(async () => new Response(new Uint8Array([1, 2]), { headers: { "Content-Type": "audio/mp4" } }));

beforeEach(() => {
  FakeAudio.made = [];
  FakeAudio.loads = true;
  fetchRecording.mockClear();
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal("fetch", fetchRecording);
  URL.createObjectURL = vi.fn(() => "blob:recording");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("plays from just before a note to just after it", () => {
  expect(windowFor({ start_s: 2, end_s: 2.2 })).toEqual({ from: 1.7, to: 1.7 + MIN_S }); // short notes: at least MIN_S
  expect(windowFor({ start_s: 0.1, end_s: 1.5 })).toEqual({ from: 0, to: 1.8 }); // not before the start
  expect(windowFor({ start_s: 1, end_s: 9 })).toEqual({ from: 0.7, to: 0.7 + MAX_S }); // long notes: at most MAX_S
});

it("downloads the recording once, then plays each note and stops", async () => {
  vi.useFakeTimers();
  const { result, unmount } = renderHook(() => useNotePlayer("j1"));

  await act(() => result.current.hear({ start_s: 2, end_s: 2.2 }));
  expect(fetchRecording).toHaveBeenCalledWith(`${API_URL}/api/transcriptions/j1/recording`, undefined);
  const [audio] = FakeAudio.made;
  expect(audio.src).toBe("blob:recording");
  expect(audio.currentTime).toBeCloseTo(1.7);
  expect(audio.play).toHaveBeenCalledTimes(1);
  expect(result.current.hearing).toEqual({ kind: "playing" });

  act(() => vi.advanceTimersByTime(MIN_S * 1000));
  expect(audio.pause).toHaveBeenCalled();
  expect(result.current.hearing).toEqual({ kind: "idle" });

  await act(() => result.current.hear({ start_s: 5, end_s: 5.5 }));
  expect(fetchRecording).toHaveBeenCalledTimes(1); // kept in memory
  expect(FakeAudio.made).toHaveLength(1);
  expect(audio.currentTime).toBeCloseTo(4.7);

  unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:recording");
});

it("says when the recording is gone, and tries again next time", async () => {
  fetchRecording.mockResolvedValueOnce(
    Response.json({ error: { code: "recording_gone", message: "The recording is no longer kept." } }, { status: 410 }),
  );
  const { result } = renderHook(() => useNotePlayer("j1"));
  await act(() => result.current.hear({ start_s: 1, end_s: 2 }));
  expect(result.current.hearing).toEqual({ kind: "failed", message: "The recording is no longer kept." });

  await act(() => result.current.hear({ start_s: 1, end_s: 2 }));
  expect(fetchRecording).toHaveBeenCalledTimes(2);
  expect(result.current.hearing).toEqual({ kind: "playing" });
});

it("says when the browser can't play the recording", async () => {
  FakeAudio.loads = false;
  const { result } = renderHook(() => useNotePlayer("j1"));
  await act(() => result.current.hear({ start_s: 1, end_s: 2 }));
  expect(result.current.hearing).toEqual({ kind: "failed", message: "Your browser can't play this recording." });
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:recording");
});
