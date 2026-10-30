// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { ImportBericht, ImportErgebnis } from "../api/types";
import { Badge, Button, ErrorBanner, Field, inputClass } from "../components/ui";
import { ERGEBNIS_TONE } from "./format";

const URL = "/api/v1/auftraege";

export type ImportQuelle = { art: "csv" } | { art: "erp"; name: string };

const REIHENFOLGE: ImportErgebnis[] = [
  "angelegt",
  "aktualisiert",
  "unveraendert",
  "uebersprungen",
  "fehler",
];

/**
 * Import in zwei Schritten: Probelauf (Vorschau je Zeile) → bestätigen → importieren.
 * Bei CSV wird dieselbe Datei zweimal gesendet; der Server speichert erst beim zweiten Mal.
 */
export function ImportDialog({ quelle, onClose }: { quelle: ImportQuelle; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [datei, setDatei] = useState<File | null>(null);

  const senden = (probelauf: boolean) => {
    if (quelle.art === "erp") {
      return api.post<ImportBericht>(`${URL}/abruf`, undefined, undefined, { probelauf });
    }
    if (!datei) throw new Error("Keine Datei gewählt");
    const form = new FormData();
    form.append("datei", datei);
    return api.post<ImportBericht>(`${URL}/import/csv`, form, undefined, { probelauf });
  };

  const vorschau = useMutation({ mutationFn: () => senden(true) });
  const ausfuehren = useMutation({
    mutationFn: () => senden(false),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["auftraege"] }),
  });

  // ERP: Vorschau sofort laden; CSV: sobald eine Datei gewählt ist.
  const { mutate: zeigeVorschau, reset: verwerfeVorschau } = vorschau;
  useEffect(() => {
    if (quelle.art === "erp" || datei) zeigeVorschau();
    else verwerfeVorschau();
  }, [quelle.art, datei, zeigeVorschau, verwerfeVorschau]);

  const bericht = ausfuehren.data ?? vorschau.data;
  const fertig = Boolean(ausfuehren.data);
  const importierbar =
    (vorschau.data?.zaehler.angelegt ?? 0) + (vorschau.data?.zaehler.aktualisiert ?? 0);
  const titel =
    quelle.art === "erp"
      ? t("auftraege.erpAbruf", { name: quelle.name })
      : t("auftraege.csvImport");

  return (
    <div className="fixed inset-0 z-20 flex items-start justify-center overflow-y-auto bg-slate-900/30 p-6">
      <div
        role="dialog"
        aria-label={titel}
        className="flex w-full max-w-4xl flex-col gap-4 rounded-xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold">{titel}</h2>
          <Button onClick={onClose} aria-label={t("common.close")}>
            ✕
          </Button>
        </div>

        {quelle.art === "csv" && !fertig && (
          <Field label={t("auftraege.datei")} hint={t("auftraege.dateiHinweis")}>
            <input
              type="file"
              accept=".csv,text/csv"
              className={inputClass}
              onChange={(e) => setDatei(e.target.files?.[0] ?? null)}
            />
          </Field>
        )}

        {(vorschau.isPending || ausfuehren.isPending) && (
          <p className="text-sm text-slate-600">{t("common.loading")}</p>
        )}
        <ErrorBanner error={vorschau.error ?? ausfuehren.error} />

        {bericht && (
          <>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="font-semibold">
                {fertig ? t("auftraege.ergebnis") : t("auftraege.vorschau")}:
              </span>
              {REIHENFOLGE.filter((e) => (bericht.zaehler[e] ?? 0) > 0).map((e) => (
                <Badge key={e} tone={ERGEBNIS_TONE[e]}>
                  {bericht.zaehler[e]} {t(`auftraege.ergebnisse.${e}`)}
                </Badge>
              ))}
            </div>
            <div className="max-h-96 overflow-y-auto rounded-lg border border-slate-200">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-slate-50">
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="px-3 py-2">{t("auftraege.zeile")}</th>
                    <th className="px-3 py-2">{t("auftraege.erpNr")}</th>
                    <th className="px-3 py-2">{t("auftraege.ergebnisSpalte")}</th>
                    <th className="px-3 py-2">{t("auftraege.hinweis")}</th>
                  </tr>
                </thead>
                <tbody>
                  {bericht.zeilen.map((z) => (
                    <tr
                      key={`${String(z.zeile)}-${z.erp_nr}`}
                      className="border-t border-slate-100"
                    >
                      <td className="px-3 py-2 tabular-nums text-slate-500">{z.zeile}</td>
                      <td className="px-3 py-2 font-mono">{z.erp_nr || "–"}</td>
                      <td className="px-3 py-2">
                        <Badge tone={ERGEBNIS_TONE[z.ergebnis]}>
                          {t(`auftraege.ergebnisse.${z.ergebnis}`)}
                        </Badge>
                      </td>
                      <td className="px-3 py-2 text-slate-700">{z.meldung}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {bericht.zeilen.length === 0 && (
                <p className="p-4 text-center text-sm text-slate-500">
                  {t("auftraege.keineZeilen")}
                </p>
              )}
            </div>
          </>
        )}

        <div className="flex justify-end gap-2">
          {fertig ? (
            <Button variant="primary" onClick={onClose}>
              {t("common.close")}
            </Button>
          ) : (
            <>
              <Button onClick={onClose}>{t("common.abbrechen")}</Button>
              <Button
                variant="primary"
                disabled={!vorschau.data || importierbar === 0 || ausfuehren.isPending}
                onClick={() => ausfuehren.mutate()}
              >
                {t("auftraege.importieren", { anzahl: importierbar })}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
