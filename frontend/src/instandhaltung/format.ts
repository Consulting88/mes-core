// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Faelligkeit, StoerungStatus } from "../api/types";

export const WARTUNGSPLAENE_URL = "/api/v1/wartungsplaene";
export const STOERMELDUNGEN_URL = "/api/v1/stoermeldungen";

export const FAELLIGKEIT_TONE: Record<Faelligkeit, "ok" | "info" | "warn" | "bad"> = {
  ok: "ok",
  bald: "info",
  faellig: "warn",
  ueberfaellig: "bad",
};

export const STOERUNG_TONE: Record<StoerungStatus, "bad" | "warn" | "ok"> = {
  offen: "bad",
  in_arbeit: "warn",
  behoben: "ok",
};

export function zahl(wert: string, locale: string): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(Number(wert));
}

export function zeitpunkt(iso: string, locale: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "short", timeStyle: "short" }).format(
    new Date(iso),
  );
}
