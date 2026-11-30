import { defineConfig } from "vitest/config";
// Integration tests render the real React app against a LIVE backend (see scripts/run_ui_integration.py). They are not unit tests with mocked fetch.
export default defineConfig({ test: { environment: "node", include: ["tests/**/*.test.tsx"], setupFiles: ["tests/setup.ts"], testTimeout: 60000, hookTimeout: 60000, fileParallelism: false, sequence: { concurrent: false } } });
