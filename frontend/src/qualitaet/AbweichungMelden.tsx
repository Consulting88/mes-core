// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Abweichung } from "../api/types";
import { Button, ErrorBanner, Field, inputClass } from "../components/ui";

export const ABWEICHUNGEN_URL = "/api/v1/abweichungen";

export interface AbweichungBezug {
  job_order_id?: string;
  lot_id?: string;
  equipment_id?: string;
}

/** Abweichung melden; die ID entsteht beim Öffnen, Wiederholungen melden nicht doppelt. */
export function AbweichungMelden({
  bezug = {},
  gross = false,
  onGemeldet,
  onAbbrechen,
}: {
  bezug?: AbweichungBezug;
  /** Größere Bedienelemente für das Werkerterminal. */
  gross?: boolean;
  onGemeldet: (abweichung: Abweichung) => void;
  onAbbrechen: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const id = useRef(crypto.randomUUID());
  const [titel, setTitel] = useState("");
  const [beschreibung, setBeschreibung] = useState("");
  const melden = useMutation({
    mutationFn: () =>
      api.post<Abweichung>(ABWEICHUNGEN_URL, { id: id.current, titel, beschreibung, ...bezug }),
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
      <Field label={t("qm.abw.titel")}>
        <input
          className={`${inputClass} ${gross_}`}
          maxLength={200}
          placeholder={t("qm.abw.titelPlatzhalter")}
          value={titel}
          onChange={(e) => setTitel(e.target.value)}
        />
      </Field>
      <Field label={t("qm.abw.beschreibung")} hint={t("qm.abw.beschreibungHinweis")}>
        <textarea
          rows={gross ? 4 : 3}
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
          variant="warn"
          className={gross_}
          disabled={!titel.trim() || !beschreibung.trim() || melden.isPending}
        >
          {t("qm.abw.melden")}
        </Button>
      </div>
    </form>
  );
}
