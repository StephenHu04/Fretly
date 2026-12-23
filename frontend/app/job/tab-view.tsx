"use client";

import { useEffect, useRef, useState } from "react";

import { BEATS_PER_BAR, toAlphaTex } from "@/lib/alphatex";
import type { TabVersion } from "@/lib/api";

import styles from "./tab-view.module.css";

type Drawing = "drawing" | "drawn" | "failed";

/**
 * One version of the tab, drawn by alphaTab, with the text tab underneath to
 * copy. If alphaTab can't draw it, the text tab is shown instead.
 * Give it a ``key`` per version: each one gets its own alphaTab instance.
 */
export function TabView({
  version,
  onNoteClick,
}: {
  version: Pick<TabVersion, "tab" | "notes" | "beats">;
  /** Called with the index into ``version.notes`` of a note clicked in the drawing. */
  onNoteClick?: (index: number) => void;
}) {
  const host = useRef<HTMLDivElement>(null);
  const [drawing, setDrawing] = useState<Drawing>("drawing");
  const clicked = useRef(onNoteClick);
  const printer = useRef<{ print(): void } | null>(null);
  useEffect(() => {
    clicked.current = onNoteClick; // the latest, without drawing the tab again
  }, [onNoteClick]);

  useEffect(() => {
    let live = true;
    let api: { destroy(): void } | undefined;
    // Loaded here, in the browser only: alphaTab needs the DOM.
    import("@coderline/alphatab")
      .then((alphaTab) => {
        if (!live || !host.current) return;
        const tab = new alphaTab.AlphaTabApi(host.current, {
          core: { fontDirectory: "/alphatab/font/", useWorkers: false, includeNoteBounds: true },
          display: { staveProfile: "Tab" },
          notation: {
            // No rhythm yet: stems would claim note lengths it doesn't know.
            rhythmMode: "Hidden",
            elements: new Map([
              ["GuitarTuning", false], // always standard tuning for now
              ["EffectDynamics", false], // alphaTex's default "f", not something we heard
            ]),
          },
          player: { enablePlayer: false },
        });
        api = tab;
        printer.current = tab;
        tab.renderFinished.on(() => live && setDrawing("drawn"));
        tab.error.on(() => live && setDrawing("failed"));
        tab.noteMouseDown.on((note) => {
          const index = noteIndex(version, note.beat.voice.bar.index, note.beat.index, note.string);
          if (index !== undefined) clicked.current?.(index);
        });
        tab.tex(toAlphaTex(version));
      })
      .catch(() => live && setDrawing("failed"));
    return () => {
      live = false;
      printer.current = null;
      api?.destroy();
    };
  }, [version]);

  return (
    <div className={styles.view}>
      {drawing !== "failed" && (
        <div className={styles.sheet} aria-busy={drawing === "drawing"} aria-label="Tablature">
          <div ref={host} />
          {drawing === "drawing" && <p className={styles.muted}>Drawing the tab…</p>}
        </div>
      )}
      {drawing === "drawn" && (
        // alphaTab's print view: a page-sized copy in a new window, which the browser can print or save as PDF.
        <button type="button" className={styles.print} onClick={() => printer.current?.print()}>
          Print or save as PDF
        </button>
      )}
      {drawing === "failed" && <p className={styles.muted}>The tab couldn&apos;t be drawn here, so here it is as text.</p>}
      <details className={styles.text} open={drawing === "failed"}>
        <summary>Text version</summary>
        <pre aria-label="Tab">{version.tab}</pre>
      </details>
    </div>
  );
}

/**
 * Which of ``version.notes`` alphaTab's note is. Beats were written four to a
 * bar (lib/alphatex.ts); alphaTab counts strings from the bottom (6 = high e).
 */
export function noteIndex(
  version: Pick<TabVersion, "notes" | "beats">,
  bar: number,
  beatInBar: number,
  alphaTabString: number,
): number | undefined {
  const string = 7 - alphaTabString;
  return version.beats[bar * BEATS_PER_BAR + beatInBar]?.find((i) => version.notes[i].string === string);
}
