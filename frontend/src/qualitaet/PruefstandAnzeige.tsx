// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Pruefstand, Pruefung } from "../api/types";
import { Badge } from "../components/ui";
import { ergebnisText } from "./qm";

/** Badge „i. O.“ / „n. i. O.“ */
export function ErgebnisBadge({ io }: { io: boolean }) {
  const { t } = useTranslation();
  return <Badge tone={io ? "ok" : "bad"}>{io ? t("qm.io") : t("qm.nio")}</Badge>;
}

/** Ergebnisse je Merkmal einer Prüfung, kompakt. */
export function PruefungDetails({ pruefung }: { pruefung: Pruefung }) {
  const { t, i18n } = useTranslation();
  const fehlerhaft = (n: number, von: number) => t("qm.fehlerhaftVon", { n, von });
  return (
    <ul className="flex flex-col gap-0.5 text-sm">
      {pruefung.merkmale.map((m) => (
        <li key={m.name} className={m.io ? "" : "font-semibold text-red-700"}>
          {m.name}: {ergebnisText(m, i18n.language, fehlerhaft)}
        </li>
      ))}
    </ul>
  );
}

/**
 * Prüfstand einer Charge oder eines Auftrags: fällige Prüfungen, maßgebliches Ergebnis und
 * die erfassten Prüfungen (neueste zuerst). ``aktion`` ist z. B. „Prüfung erfassen“.
 */
export function PruefstandAnzeige({
  stand,
  aktion,
  gross = false,
  max,
}: {
  stand: Pruefstand;
  aktion?: ReactNode;
  gross?: boolean;
  max?: number;
}) {
  const { t, i18n } = useTranslation();
  const neueste = [...stand.pruefungen].reverse().slice(0, max);
  const zeit = (iso: string) =>
    new Date(iso).toLocaleString(i18n.language, {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className={`font-semibold ${gross ? "text-lg" : ""}`}>{t("qm.pruefungen")}</h3>
        {stand.faellig > 0 && (
          <Badge tone="warn">{t("qm.faellig", { count: stand.faellig })}</Badge>
        )}
        {stand.pruefungen.length > 0 && <ErgebnisBadge io={!stand.nio} />}
        {stand.plan === null && stand.pruefungen.length > 0 && (
          <span className="text-xs text-slate-500">{t("qm.keinAktiverPlan")}</span>
        )}
        {aktion && <span className="ml-auto">{aktion}</span>}
      </div>
      {neueste.length === 0 ? (
        <p className="text-sm text-slate-500">{t("qm.nochKeinePruefung")}</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {neueste.map((p) => (
            <li
              key={p.id}
              aria-label={t("qm.pruefungVom", { zeit: zeit(p.zeitpunkt) })}
              className={`flex flex-col gap-1 rounded-lg border p-3 ${
                p.io ? "border-slate-200" : "border-red-200 bg-red-50"
              }`}
            >
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <ErgebnisBadge io={p.io} />
                <span className="tabular-nums">{zeit(p.zeitpunkt)}</span>
                <span className="text-slate-500">{p.benutzer}</span>
              </div>
              <PruefungDetails pruefung={p} />
              {p.kommentar && <p className="text-sm italic text-slate-700">{p.kommentar}</p>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
