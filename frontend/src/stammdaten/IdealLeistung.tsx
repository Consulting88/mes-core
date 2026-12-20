// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { DECIMAL, eingabeZahl, normalizeDecimal } from "../api/forms";
import type { Rezeptur, RezepturUpdate } from "../api/types";
import { formatMenge } from "../auftraege/format";
import { Button, ErrorBanner, Field, inputClass } from "../components/ui";

/** Idealleistung der Rezeptur (Kopfdaten) – Grundlage der OEE-Leistung. */
export function IdealLeistung({
  rezeptur,
  editable,
  onSaved,
}: {
  rezeptur: Rezeptur;
  editable: boolean;
  onSaved: (next: Rezeptur) => unknown;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const gespeichert = rezeptur.ideal_leistung_je_h ?? "";
  const [wert, setWert] = useState(eingabeZahl(gespeichert));
  const gueltig =
    wert.trim() === "" || (DECIMAL.test(wert.trim()) && Number(normalizeDecimal(wert)) > 0);

  const save = useMutation({
    mutationFn: () => {
      const body: RezepturUpdate = {
        bezeichnung: rezeptur.bezeichnung,
        ideal_leistung_je_h: wert.trim() ? normalizeDecimal(wert) : null,
      };
      return api.patch<Rezeptur>(`/api/v1/rezepturen/${rezeptur.id}`, body, rezeptur.version);
    },
    onSuccess: (next) => onSaved(next),
  });

  if (!editable) {
    return (
      <p className="text-sm text-slate-600">
        {t("stammdaten.rezepturen.idealLeistung")}:{" "}
        <span className="font-semibold text-slate-900">
          {gespeichert
            ? formatMenge(gespeichert, i18n.language)
            : t("stammdaten.rezepturen.idealLeistungFehlt")}
        </span>
      </p>
    );
  }
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Field
        label={t("stammdaten.rezepturen.idealLeistung")}
        hint={t("stammdaten.rezepturen.idealLeistungHinweis")}
        error={gueltig ? undefined : t("stammdaten.rezepturen.idealLeistungUngueltig")}
      >
        <input
          className={`${inputClass} w-40`}
          inputMode="decimal"
          value={wert}
          onChange={(e) => setWert(e.target.value)}
        />
      </Field>
      <Button
        aria-label={t("stammdaten.rezepturen.idealLeistungSpeichern")}
        disabled={!gueltig || wert.trim() === eingabeZahl(gespeichert) || save.isPending}
        onClick={() => save.mutate()}
      >
        {t("common.speichern")}
      </Button>
      <ErrorBanner error={save.error} />
    </div>
  );
}
