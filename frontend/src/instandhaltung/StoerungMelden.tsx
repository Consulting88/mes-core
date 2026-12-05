// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Equipment, Stoermeldung } from "../api/types";
import { Button, ErrorBanner, Field, inputClass } from "../components/ui";
import { STOERMELDUNGEN_URL } from "./format";

/** Störung melden; die ID entsteht beim Öffnen, Wiederholungen melden nicht doppelt. */
export function StoerungMelden({
  orte,
  vorauswahl,
  gross = false,
  onGemeldet,
  onAbbrechen,
}: {
  /** Wählbare Linien und Maschinen. */
  orte: Equipment[];
  vorauswahl?: string;
  /** Größere Bedienelemente für das Werkerterminal. */
  gross?: boolean;
  onGemeldet: (meldung: Stoermeldung) => void;
  onAbbrechen: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const id = useRef(crypto.randomUUID());
  const [equipmentId, setEquipmentId] = useState(vorauswahl ?? orte[0]?.id ?? "");
  const [titel, setTitel] = useState("");
  const [beschreibung, setBeschreibung] = useState("");
  const melden = useMutation({
    mutationFn: () =>
      api.post<Stoermeldung>(STOERMELDUNGEN_URL, {
        id: id.current,
        equipment_id: equipmentId,
        titel,
        beschreibung,
      }),
    onSuccess: onGemeldet,
  });
  const gross_ = gross ? "py-3 text-lg" : "";

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        melden.mutate();
      }}
    >
      <Field label={t("ih.stoerung.equipment")}>
        <select
          className={`${inputClass} ${gross_}`}
          value={equipmentId}
          onChange={(e) => setEquipmentId(e.target.value)}
        >
          {orte.map((o) => (
            <option key={o.id} value={o.id}>
              {o.bezeichnung}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("ih.stoerung.titel")}>
        <input
          className={`${inputClass} ${gross_}`}
          maxLength={200}
          placeholder={t("ih.stoerung.titelPlatzhalter")}
          value={titel}
          onChange={(e) => setTitel(e.target.value)}
        />
      </Field>
      <Field label={t("ih.stoerung.beschreibung")} hint={t("ih.stoerung.beschreibungHinweis")}>
        <textarea
          rows={gross ? 3 : 2}
          className={`${inputClass} ${gross_}`}
          value={beschreibung}
          onChange={(e) => setBeschreibung(e.target.value)}
        />
      </Field>
      <ErrorBanner error={melden.error} />
      <div className="flex justify-end gap-2">
        <Button className={gross_} onClick={onAbbrechen}>
          {t("common.abbrechen")}
        </Button>
        <Button
          type="submit"
          variant="danger"
          className={gross_}
          disabled={!equipmentId || !titel.trim() || melden.isPending}
        >
          {t("ih.stoerung.melden")}
        </Button>
      </div>
    </form>
  );
}
