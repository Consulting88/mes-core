// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation } from "@tanstack/react-query";
import { useContext } from "react";
import { useTranslation } from "react-i18next";

import { AccessTokenContext, csvFormular, herunterladen, useApi } from "../api/client";
import type { AnlagenImportBericht } from "../api/types";
import { ImportAblauf } from "../components/ImportAblauf";
import { Button, ErrorBanner } from "../components/ui";

const URL = "/api/v1/equipment/import";

export function AnlagenImport({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();

  return (
    <ImportAblauf
      titel={t("stammdaten.anlagen.import.titel")}
      dateiHinweis={t("stammdaten.anlagen.import.dateiHinweis")}
      vorlage={<Vorlage />}
      senden={(probelauf, datei) =>
        api.post<AnlagenImportBericht>(`${URL}/csv`, csvFormular(datei), undefined, { probelauf })
      }
      queryKey={["equipment"]}
      spalte={{ titel: t("stammdaten.anlagen.unsPfad"), wert: (z) => z.uns_pfad ?? z.kennung }}
      keineZeilen={t("stammdaten.anlagen.import.keineZeilen")}
      importieren={(anzahl) => t("stammdaten.anlagen.import.uebernehmen", { anzahl })}
      onClose={onClose}
    />
  );
}

function Vorlage() {
  const { t } = useTranslation();
  const token = useContext(AccessTokenContext) ?? "";
  const laden = useMutation({
    mutationFn: () => herunterladen(`${URL}/vorlage`, token, "anlagen-vorlage.csv"),
  });
  return (
    <>
      <Button className="min-h-11 self-start" onClick={() => laden.mutate()}>
        {t("stammdaten.anlagen.import.vorlage")}
      </Button>
      <ErrorBanner error={laden.error} />
    </>
  );
}
