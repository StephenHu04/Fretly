"use client";

import { useEffect, useState } from "react";

import { ApiError, health } from "@/lib/api";

import styles from "./server-status.module.css";

type Up = { kind: "up"; ready: boolean; onDemand: boolean };
type State = { kind: "checking" } | Up | { kind: "down"; message: string };

/**
 * Whether the API answers, and whether its model has loaded. On Lambda the
 * model loads with the first job after a quiet spell, so it's ready either way.
 */
export function ServerStatus() {
  const [state, setState] = useState<State>({ kind: "checking" });

  useEffect(() => {
    let live = true;
    health()
      .then((h) => {
        const onDemand = h.model_loads === "on_demand";
        if (live) setState({ kind: "up", ready: onDemand || h.model_loaded, onDemand });
      })
      .catch((e: unknown) => {
        const message = e instanceof ApiError ? e.message : "Something went wrong.";
        if (live) setState({ kind: "down", message });
      });
    return () => {
      live = false;
    };
  }, []);

  if (state.kind === "checking") {
    return (
      <p role="status" className={styles.status}>
        Checking the server…
      </p>
    );
  }
  if (state.kind === "down") {
    return (
      <p role="alert" className={`${styles.status} ${styles.down}`}>
        {state.message}
      </p>
    );
  }
  return (
    <p
      role="status"
      className={`${styles.status} ${state.ready ? styles.ready : styles.starting}`}
      title={state.onDemand ? "The first tab after a quiet spell takes a few seconds longer." : undefined}
    >
      {state.ready ? "Server ready" : "Server is starting: the model is still loading"}
    </p>
  );
}
