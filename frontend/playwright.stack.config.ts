// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// E2E gegen den laufenden Compose-Stack (kein eigener Webserver).

import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e/stack",
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    // CI prüft HTTPS mit eigener Test-CA; das Zertifikat selbst prüft dort curl.
    ignoreHTTPSErrors: !!process.env.E2E_EIGENE_CA,
    locale: "de-DE",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
