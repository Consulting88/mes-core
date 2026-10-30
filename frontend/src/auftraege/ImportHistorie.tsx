// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { ImportErgebnis, ImportLauf } from "../api/types";
import { Badge, Card, Empty, ErrorBanner } from "../components/ui";
import { ERGEBNIS_TONE } from "./format";

const PROBLEME: ImportErgebnis[] = ["aktualisiert", "uebersprungen", "fehler"];

export function ImportHistorie() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [offen, setOffen] = useState<string | null>(null);
  const laeufe = useQuery({
    queryKey: ["auftraege", "importe"],
    queryFn: () => api.get<ImportLauf[]>("/api/v1/auftraege/importe", { limit: 10 }),
  });
  const zeit = new Intl.DateTimeFormat(i18n.language, { dateStyle: "short", timeStyle: "short" });

  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">{t("auftraege.historie")}</h2>
      <ErrorBanner error={laeufe.error} />
      <Card>
        {laeufe.data?.length === 0 && <Empty>{t("auftraege.keineImporte")}</Empty>}
        <ul>
          {laeufe.data?.map((lauf) => (
            <li key={lauf.id} className="border-b border-slate-100 last:border-0">
              <button
                type="button"
                className="flex w-full flex-wrap items-center gap-3 px-4 py-3 text-left text-sm hover:bg-slate-50"
                aria-expanded={offen === lauf.id}
                onClick={() => setOffen(offen === lauf.id ? null : lauf.id)}
              >
                <span className="tabular-nums text-slate-500">
                  {zeit.format(new Date(lauf.zeitpunkt))}
                </span>
                <Badge tone="info">{t(`auftraege.quellen.${lauf.quelle}`)}</Badge>
                <span className="font-medium">{lauf.dateiname ?? "–"}</span>
                <span className="text-slate-500">{lauf.benutzer}</span>
                <span className="ml-auto flex gap-1">
                  {(Object.keys(ERGEBNIS_TONE) as ImportErgebnis[])
                    .filter((e) => (lauf.zaehler[e] ?? 0) > 0)
                    .map((e) => (
                      <Badge key={e} tone={ERGEBNIS_TONE[e]}>
                        {lauf.zaehler[e]} {t(`auftraege.ergebnisse.${e}`)}
                      </Badge>
                    ))}
                </span>
              </button>
              {offen === lauf.id && (
                <ul className="bg-slate-50 px-4 py-2 text-sm">
                  {lauf.meldungen.length === 0 && (
                    <li className="text-slate-500">{t("auftraege.keineMeldungen")}</li>
                  )}
                  {lauf.meldungen.map((m) => {
                    const ergebnis = String(m.ergebnis) as ImportErgebnis;
                    return (
                      <li
                        key={`${String(m.zeile)}-${String(m.erp_nr)}`}
                        className="flex gap-3 py-1"
                      >
                        <span className="w-16 tabular-nums text-slate-500">
                          {t("auftraege.zeile")} {String(m.zeile)}
                        </span>
                        <span className="w-32 font-mono">{String(m.erp_nr)}</span>
                        {PROBLEME.includes(ergebnis) && (
                          <Badge tone={ERGEBNIS_TONE[ergebnis]}>
                            {t(`auftraege.ergebnisse.${ergebnis}`)}
                          </Badge>
                        )}
                        <span className="text-slate-700">{String(m.meldung)}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          ))}
        </ul>
      </Card>
    </section>
  );
}
