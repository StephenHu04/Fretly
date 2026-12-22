import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  resolve: { tsconfigPaths: true }, // the "@/..." imports from tsconfig.json
  test: {
    environment: "jsdom",
    setupFiles: ["./vitest.setup.ts"],
    include: ["app/**/*.test.{ts,tsx}", "lib/**/*.test.ts"], // e2e/ is Playwright's
    coverage: {
      include: ["app/**", "lib/**"],
      exclude: ["**/*.test.{ts,tsx}"],
      reporter: ["text", "html"], // html in coverage/
      // `npm run coverage` fails below these. On 2026-12-21: lines 95.6, statements 93.8,
      // functions 93.1, branches 90.2; the margin is for ordinary changes.
      thresholds: { lines: 90, statements: 90, functions: 90, branches: 85 },
    },
  },
});
