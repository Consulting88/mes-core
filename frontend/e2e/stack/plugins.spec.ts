// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Plugin-Seite im Stack: das Beispiel-Plugin Pflichtkommentar bringt „Ausschussbegründungen“
// als ES-Modul mit; der Core lädt es zur Laufzeit und hängt es ins Menü.

import { expect, test } from "@playwright/test";

import { login, nav } from "./helpers";

test("Plugin-Seite erscheint im Menü und zeigt die Daten des Plugins", async ({ page }) => {
  await login(page, "demo-werker", "/");
  await nav(page).getByRole("link", { name: "Ausschussbegründungen" }).click();

  await expect(page).toHaveURL(/\/erweiterung\/pflichtkommentar\/ausschuss$/);
  await expect(page.getByRole("heading", { name: "Ausschussbegründungen" })).toBeVisible();
  await expect(page.getByText(/Mengenbuchungen geprüft/)).toBeVisible();
});
