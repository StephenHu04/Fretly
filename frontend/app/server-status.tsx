"use client";

import { useEffect, useState } from "react";

import { ApiError, health } from "@/lib/api";

type State = { kind: "checking" } | { kind: "up"; modelLoaded: boolean } | { kind: "down"; message: string };

/** Whether the API answers, and whether its model has loaded. */
export function ServerStatus() {
  const [state, setState] = useState<State>({ kind: "checking" });

  useEffect(() => {
    let live = true;
    health()
      .then((h) => live && setState({ kind: "up", modelLoaded: h.model_loaded }))
      .catch((e: unknown) => {
        const message = e instanceof ApiError ? e.message : "Something went wrong.";
        if (live) setState({ kind: "down", message });
      });
    return () => {
      live = false;
    };
  }, []);

  if (state.kind === "checking") return <p role="status">Checking the server…</p>;
  if (state.kind === "down") return <p role="alert">{state.message}</p>;
  return <p role="status">{state.modelLoaded ? "Server ready." : "Server is starting: the model is still loading."}</p>;
}
