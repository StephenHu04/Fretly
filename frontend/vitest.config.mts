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
    },
  },
});
