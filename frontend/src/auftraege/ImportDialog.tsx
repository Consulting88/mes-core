// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";

import { csvFormular, useApi } from "../api/client";
import type { ImportBericht } from "../api/types";
import { ImportAblauf } from "../components/ImportAblauf";

const URL = "/api/v1/auftraege";

export type ImportQuelle = { art: "csv" } | { art: "erp"; name: string };

export function ImportDialog({ quelle, onClose }: { quelle: ImportQuelle; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();

  return (
    <ImportAblauf
      titel={
        quelle.art === "erp"
          ? t("auftraege.erpAbruf", { name: quelle.name })
          : t("auftraege.csvImport")
      }
      dateiHinweis={quelle.art === "csv" ? t("auftraege.dateiHinweis") : undefined}
      senden={(probelauf, datei) =>
        quelle.art === "erp"
          ? api.post<ImportBericht>(`${URL}/abruf`, undefined, undefined, { probelauf })
          : api.post<ImportBericht>(`${URL}/import/csv`, csvFormular(datei), undefined, {
              probelauf,
            })
      }
      queryKey={["auftraege"]}
      spalte={{ titel: t("auftraege.erpNr"), wert: (z) => z.erp_nr }}
      keineZeilen={t("auftraege.keineZeilen")}
      importieren={(anzahl) => t("auftraege.importieren", { anzahl })}
      onClose={onClose}
    />
  );
}
