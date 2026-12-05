import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./web/browser-tests",
  outputDir: "./.private/browser-results",
  use: { baseURL: "http://127.0.0.1:18033", channel: "chrome" },
  webServer: {
    command:
      (process.platform === "win32"
        ? ".venv\\Scripts\\python.exe"
        : ".venv/bin/python") + " tests/browser_server.py",
    url: "http://127.0.0.1:18033/api/health",
    timeout: 30000,
    reuseExistingServer: false,
  },
});
