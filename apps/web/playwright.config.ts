import { defineConfig } from "@playwright/test";

// Runs against a live stack (scripts/up.sh). Uses the system Chrome; WebGL via SwiftShader when headless.
export default defineConfig({
  testDir: "e2e",
  timeout: 120_000,
  reporter: [["list"]],
  // specs share one live stack and edit the same seeded jobs, so they must not run in parallel
  workers: 1,
  fullyParallel: false,
  use: {
    baseURL: process.env.SHOPFORGE_BASE_URL ?? "http://127.0.0.1:8000",
    acceptDownloads: true,
    viewport: { width: 1400, height: 900 },
    launchOptions: {
      executablePath: process.env.CHROME_PATH ?? "/usr/bin/google-chrome",
      args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
    },
  },
});
