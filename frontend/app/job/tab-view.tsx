"use client";

import { useEffect, useRef, useState } from "react";

import { toAlphaTex } from "@/lib/alphatex";
import type { TabVersion } from "@/lib/api";

import styles from "./tab-view.module.css";

type Drawing = "drawing" | "drawn" | "failed";

/**
 * One version of the tab, drawn by alphaTab, with the text tab underneath to
 * copy. If alphaTab can't draw it, the text tab is shown instead.
 * Give it a ``key`` per version: each one gets its own alphaTab instance.
 */
export function TabView({ version }: { version: Pick<TabVersion, "tab" | "notes" | "beats"> }) {
  const host = useRef<HTMLDivElement>(null);
  const [drawing, setDrawing] = useState<Drawing>("drawing");

  useEffect(() => {
    let live = true;
    let api: { destroy(): void } | undefined;
    // Loaded here, in the browser only: alphaTab needs the DOM.
    import("@coderline/alphatab")
      .then((alphaTab) => {
        if (!live || !host.current) return;
        const tab = new alphaTab.AlphaTabApi(host.current, {
          core: { fontDirectory: "/alphatab/font/", useWorkers: false },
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
        tab.renderFinished.on(() => live && setDrawing("drawn"));
        tab.error.on(() => live && setDrawing("failed"));
        tab.tex(toAlphaTex(version));
      })
      .catch(() => live && setDrawing("failed"));
    return () => {
      live = false;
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
      {drawing === "failed" && <p className={styles.muted}>The tab couldn&apos;t be drawn here, so here it is as text.</p>}
      <details className={styles.text} open={drawing === "failed"}>
        <summary>Text version</summary>
        <pre aria-label="Tab">{version.tab}</pre>
      </details>
    </div>
  );
}
