"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, getRecording } from "@/lib/api";

/** How much of the recording to play around a note, in seconds (decision 043). */
export const LEAD_S = 0.3;
export const TAIL_S = 0.3;
export const MIN_S = 0.8;
export const MAX_S = 3;

export type Hearing =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "playing" }
  | { kind: "failed"; message: string };

/** The part of the recording to play for a note: from just before it starts to just after it ends. */
export function windowFor(note: { start_s: number; end_s: number }): { from: number; to: number } {
  const from = Math.max(0, note.start_s - LEAD_S);
  const to = Math.min(Math.max(note.end_s + TAIL_S, from + MIN_S), from + MAX_S);
  return { from, to };
}

const CANT_PLAY = "Your browser can't play this recording.";

/** Wait until the browser has read the recording's length, so it can jump to a note. */
function ready(audio: HTMLAudioElement): Promise<void> {
  return new Promise((resolve, reject) => {
    if (audio.readyState >= HTMLMediaElement.HAVE_METADATA) return resolve();
    audio.addEventListener("loadedmetadata", () => resolve(), { once: true });
    audio.addEventListener("error", () => reject(new Error(CANT_PLAY)), { once: true });
  });
}

/**
 * Hear one note of the recording. The recording is downloaded once, on the
 * first play, and kept in memory for the rest of the visit.
 */
export function useNotePlayer(jobId: string) {
  const [hearing, setHearing] = useState<Hearing>({ kind: "idle" });
  const loading = useRef<Promise<HTMLAudioElement> | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const url = useRef<string | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  useEffect(
    () => () => {
      clearTimeout(timer.current);
      audio.current?.pause();
      if (url.current) URL.revokeObjectURL(url.current);
    },
    [],
  );

  function load(): Promise<HTMLAudioElement> {
    loading.current ??= (async () => {
      const blob = await getRecording(jobId);
      const address = URL.createObjectURL(blob);
      const element = new Audio(address);
      try {
        await ready(element);
      } catch (e) {
        URL.revokeObjectURL(address);
        throw e;
      }
      [url.current, audio.current] = [address, element];
      return element;
    })();
    loading.current.catch(() => (loading.current = null)); // a failure can be tried again
    return loading.current;
  }

  async function hear(note: { start_s: number; end_s: number }) {
    clearTimeout(timer.current);
    setHearing((h) => (audio.current ? h : { kind: "loading" }));
    try {
      const element = await load();
      const { from, to } = windowFor(note);
      element.pause();
      element.currentTime = from;
      await element.play();
      setHearing({ kind: "playing" });
      timer.current = setTimeout(() => {
        element.pause();
        setHearing({ kind: "idle" });
      }, (to - from) * 1000);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : CANT_PLAY;
      setHearing({ kind: "failed", message });
    }
  }

  return { hearing, hear };
}
