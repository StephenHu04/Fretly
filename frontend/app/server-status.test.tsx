import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ServerStatus } from "./server-status";

afterEach(() => vi.unstubAllGlobals());

function serve(response: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(response));
}

it("says when the server is ready", async () => {
  serve(async () => Response.json({ status: "ok", model_loaded: true }));
  render(<ServerStatus />);
  expect(await screen.findByText("Server ready.")).toBeDefined();
});

it("says when the model is still loading", async () => {
  serve(async () => Response.json({ status: "ok", model_loaded: false }));
  render(<ServerStatus />);
  expect(await screen.findByText(/model is still loading/)).toBeDefined();
});

it("says when the server can't be reached", async () => {
  serve(() => Promise.reject(new TypeError("Failed to fetch")));
  render(<ServerStatus />);
  expect((await screen.findByRole("alert")).textContent).toMatch(/Can't reach/);
});
