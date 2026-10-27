// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Gegen den laufenden Stack mit Demo-Benutzern (siehe README, "--profile demo run")
// Start: DEMO_PASSWORD=… pnpm e2e:stack

import { expect, test } from "@playwright/test";

import { login, nav, password } from "./helpers";

test.beforeAll(() => {
  expect(password, "DEMO_PASSWORD muss gesetzt sein").not.toBe("");
});

test("Werker sieht nur Terminal und Dashboard", async ({ page }) => {
  await login(page, "demo-werker");

  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Werkerterminal");
  await expect(nav(page).getByRole("link", { name: "Werkerterminal" })).toBeVisible();
  await expect(nav(page).getByRole("link", { name: "Stammdaten" })).toHaveCount(0);
  await expect(page.getByText("Demo Werker")).toBeVisible();
});

test("Werker bekommt bei direktem Aufruf der Stammdaten keine Berechtigung", async ({ page }) => {
  await login(page, "demo-werker");

  // Neuladen: Token liegt nur im Speicher – die Keycloak-Sitzung meldet still wieder an.
  await page.goto("/stammdaten/materialien");

  await expect(page).toHaveURL(/\/stammdaten\/materialien$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Keine Berechtigung");
});

test("Deep Link bleibt über den Login erhalten", async ({ page }) => {
  await login(page, "demo-planer", "/dashboard");

  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("OEE-Dashboard");
});

test("Admin sieht alle Bereiche", async ({ page }) => {
  await login(page, "demo-admin");

  for (const name of ["Werkerterminal", "Stammdaten", "OEE-Dashboard"]) {
    await expect(nav(page).getByRole("link", { name })).toBeVisible();
  }
});

test("Abmelden führt zurück zur Keycloak-Anmeldung", async ({ page }) => {
  await login(page, "demo-qualitaet");

  await page.getByRole("button", { name: "Abmelden" }).click();

  await expect(page.locator("#username")).toBeVisible();
});

test("API lehnt Aufrufe ohne Token ab", async ({ request }) => {
  const response = await request.get("/api/v1/me");

  expect(response.status()).toBe(401);
  expect(response.headers()["content-type"]).toBe("application/problem+json");
});
