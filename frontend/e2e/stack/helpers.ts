// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, type Page } from "@playwright/test";

export const password = process.env.DEMO_PASSWORD ?? "";

export async function login(page: Page, username: string, path = "/") {
  await page.goto(path);
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator("#kc-login").click();
  // Die ersten Anmeldungen eines Laufs treffen auf kalte Dienste (Keycloak, erster /me-Aufruf
  // mit Personalabgleich) und brauchen in der CI mehr als die üblichen 5 s.
  await expect(nav(page)).toBeVisible({ timeout: 20_000 });
}

export function nav(page: Page) {
  return page.getByRole("navigation", { name: "Hauptnavigation" });
}
