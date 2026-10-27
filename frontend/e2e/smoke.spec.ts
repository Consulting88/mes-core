// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Ohne Keycloak: prüft Auslieferung und den Start der Anmeldung.
// Login und Rollen prüft e2e/stack gegen den echten Compose-Stack.

import { expect, test } from "@playwright/test";

test("ohne Anmeldung startet der Login bei Keycloak", async ({ page }) => {
  const discovery = page.waitForRequest((request) =>
    request.url().startsWith("http://localhost:8081/realms/mes/.well-known/openid-configuration"),
  );

  await page.goto("/");

  await discovery;
  await expect(page).toHaveTitle("MES");
});

test("PWA-Manifest ist ausgeliefert", async ({ request }) => {
  const response = await request.get("/manifest.webmanifest");

  expect(response.ok()).toBe(true);
  expect(await response.json()).toMatchObject({ name: "MES", lang: "de" });
});
