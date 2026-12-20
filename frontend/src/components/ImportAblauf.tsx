// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { ImportErgebnis } from "../api/types";
import { ERGEBNIS_TONE } from "../auftraege/format";
import { Badge, Button, ErrorBanner, Field, inputClass } from "./ui";

const REIHENFOLGE: ImportErgebnis[] = [
  "angelegt",
  "aktualisiert",
  "unveraendert",
  "uebersprungen",
  "fehler",
];

interface Zeile {
  zeile: number;
  ergebnis: ImportErgebnis;
  meldung: string;
}

interface Bericht<Z extends Zeile> {
  zaehler: Record<string, number>;
  zeilen: Z[];
}

/**
 * Import in zwei Schritten: Probelauf (Vorschau je Zeile) → bestätigen → importieren.
 * Bei CSV wird dieselbe Datei zweimal gesendet; der Server speichert erst beim zweiten Mal.
 */
export function ImportAblauf<Z extends Zeile>({
  titel,
  dateiHinweis,
  vorlage,
  senden,
  queryKey,
  spalte,
  keineZeilen,
  importieren,
  onClose,
}: {
  titel: string;
  /** Ohne Hinweis gibt es keine Dateiauswahl; die Vorschau lädt dann sofort (ERP). */
  dateiHinweis?: string;
  vorlage?: ReactNode;
  senden: (probelauf: boolean, datei: File | null) => Promise<Bericht<Z>>;
  /** Wird nach der Übernahme neu geladen. */
  queryKey: string[];
  /** Was die Zeile bezeichnet, z. B. die Auftragsnummer. */
  spalte: { titel: string; wert: (zeile: Z) => string };
  keineZeilen: string;
  importieren: (anzahl: number) => string;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [datei, setDatei] = useState<File | null>(null);
  const mitDatei = dateiHinweis !== undefined;

  const vorschau = useMutation({ mutationFn: () => senden(true, datei) });
  const ausfuehren = useMutation({
    mutationFn: () => senden(false, datei),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  });

  // ERP: Vorschau sofort laden; CSV: sobald eine Datei gewählt ist.
  const { mutate: zeigeVorschau, reset: verwerfeVorschau } = vorschau;
  const { reset: verwerfeFehler } = ausfuehren;
  useEffect(() => {
    verwerfeFehler();
    if (!mitDatei || datei) zeigeVorschau();
    else verwerfeVorschau();
  }, [mitDatei, datei, zeigeVorschau, verwerfeVorschau, verwerfeFehler]);

  const bericht = ausfuehren.data ?? vorschau.data;
  const fertig = Boolean(ausfuehren.data);
  const importierbar =
    (vorschau.data?.zaehler.angelegt ?? 0) + (vorschau.data?.zaehler.aktualisiert ?? 0);

  return (
    <div className="fixed inset-0 z-20 flex items-start justify-center overflow-y-auto bg-slate-900/30 p-3 sm:p-6">
      <div
        role="dialog"
        aria-label={titel}
        className="flex w-full max-w-4xl flex-col gap-4 rounded-xl bg-white p-4 shadow-2xl sm:p-6"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold">{titel}</h2>
          <Button onClick={onClose} aria-label={t("common.close")}>
            ✕
          </Button>
        </div>

        {mitDatei && !fertig && (
          <>
            <Field label={t("auftraege.datei")} hint={dateiHinweis}>
              <input
                type="file"
                accept=".csv,text/csv"
                disabled={ausfuehren.isPending}
                className={`${inputClass} min-h-11`}
                // Sonst meldet der Browser dieselbe, inzwischen korrigierte Datei nicht erneut.
                onClick={(e) => {
                  e.currentTarget.value = "";
                  setDatei(null);
                }}
                onChange={(e) => setDatei(e.target.files?.[0] ?? null)}
              />
            </Field>
            {vorlage}
          </>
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
            <div className="max-h-96 overflow-auto rounded-lg border border-slate-200">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-slate-50">
                  <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                    <th className="px-3 py-2">{t("auftraege.zeile")}</th>
                    <th className="px-3 py-2">{spalte.titel}</th>
                    <th className="px-3 py-2">{t("auftraege.ergebnisSpalte")}</th>
                    <th className="px-3 py-2">{t("auftraege.hinweis")}</th>
                  </tr>
                </thead>
                <tbody>
                  {bericht.zeilen.map((z) => (
                    <tr
                      key={`${String(z.zeile)}-${spalte.wert(z)}`}
                      className="border-t border-slate-100"
                    >
                      <td className="px-3 py-2 tabular-nums text-slate-500">{z.zeile}</td>
                      <td className="px-3 py-2 min-w-52 font-mono [overflow-wrap:anywhere]">
                        {spalte.wert(z) || "–"}
                      </td>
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
                <p className="p-4 text-center text-sm text-slate-500">{keineZeilen}</p>
              )}
            </div>
          </>
        )}

        <div className="flex flex-wrap justify-end gap-2">
          {fertig ? (
            <Button variant="primary" className="min-h-11" onClick={onClose}>
              {t("common.close")}
            </Button>
          ) : (
            <>
              <Button className="min-h-11" onClick={onClose}>
                {t("common.abbrechen")}
              </Button>
              <Button
                variant="primary"
                className="min-h-11"
                disabled={!vorschau.data || importierbar === 0 || ausfuehren.isPending}
                onClick={() => ausfuehren.mutate()}
              >
                {importieren(importierbar)}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
