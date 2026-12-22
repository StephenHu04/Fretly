// Browser tests: the built site in a real browser against the real API, with
// the real model. `npm run e2e` starts both. Ports differ from `npm run dev`
// (3000) and uvicorn (8000), so a running dev setup doesn't get in the way.
//
// In CI the API runs from the Docker image instead: set E2E_API_URL and it
// isn't started here.
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { tmpdir } from "node:os";

import { defineConfig, devices } from "@playwright/test";

const SITE_PORT = 3100;
const SITE_URL = `http://127.0.0.1:${SITE_PORT}`;
const API_URL = process.env.E2E_API_URL ?? "http://127.0.0.1:8100";
const backend = resolve(__dirname, "../backend");
const venvPython = join(backend, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const python = process.env.E2E_PYTHON ?? (existsSync(venvPython) ? venvPython : "python");

const api = {
  command: `"${python}" -m uvicorn app.main:app --port ${new URL(API_URL).port}`,
  cwd: backend,
  url: `${API_URL}/api/health`,
  env: {
    FRETLY_CORS_ORIGINS: SITE_URL,
    FRETLY_STORAGE_DIR: join(tmpdir(), "fretly-e2e-jobs"), // not the dev server's jobs
  },
  reuseExistingServer: !process.env.CI,
  timeout: 180_000, // TensorFlow takes a while to import
};

const site = {
  // Built for this API's address, which is fixed at build time (decision 038).
  command: `npm run build && node e2e/serve-static.mjs out ${SITE_PORT}`,
  url: SITE_URL,
  env: { NEXT_PUBLIC_API_URL: API_URL },
  reuseExistingServer: !process.env.CI,
  timeout: 180_000,
};

export default defineConfig({
  testDir: "e2e",
  timeout: 180_000, // the first transcription loads the model
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1, // one job at a time, as on the server
  retries: process.env.CI ? 1 : 0,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [["github"], ["list"]] : "list",
  use: {
    baseURL: SITE_URL,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.E2E_API_URL ? [site] : [api, site],
});
