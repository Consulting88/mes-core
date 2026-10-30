// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { OeeAuswertung, OeePareto, Schichtmodell } from "../api/types";
import { Button, Card, Empty, ErrorBanner, Field, inputClass } from "../components/ui";
import { ParetoDiagramm, ParetoTabelle, VerlaufDiagramm } from "./Diagramme";
import { OeeKachel } from "./OeeKachel";
import { formatUhrzeit } from "./format";

const ZEITRAEUME = ["schicht", "heute", "7tage"] as const;
type Zeitraum = (typeof ZEITRAEUME)[number];
const AKTUALISIERUNG_MS = 60_000;

export function DashboardPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [zeitraum, setZeitraum] = useState<Zeitraum>("schicht");
  const [linieId, setLinieId] = useState("");
  const [tabelle, setTabelle] = useState(false);

  const schichten = useQuery({
    queryKey: ["schichten"],
    queryFn: () => api.get<Schichtmodell>("/api/v1/schichten"),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const oee = useQuery({
    queryKey: ["oee", zeitraum],
    queryFn: () => api.get<OeeAuswertung>("/api/v1/oee", { zeitraum, gruppierung: "schicht" }),
    refetchInterval: AKTUALISIERUNG_MS,
    placeholderData: keepPreviousData,
  });
  const pareto = useQuery({
    queryKey: ["oee-pareto", zeitraum, linieId],
    queryFn: () =>
      api.get<OeePareto>("/api/v1/oee/pareto", {
        zeitraum,
        equipment_id: linieId || undefined,
      }),
    refetchInterval: AKTUALISIERUNG_MS,
    placeholderData: keepPreviousData,
  });

  const linien = oee.data?.linien ?? [];
  // Für den Verlauf: gewählte Linie, sonst die erste, an der etwas lief.
  const verlaufLinie =
    linien.find((l) => l.equipment_id === linieId) ??
    linien.find((l) => l.gesamt.belegt_s > 0) ??
    linien[0];
  const aktuell = schichten.data?.aktuell;

  return (
    <section className="flex flex-col gap-5">
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{t("dashboard.title")}</h1>
          <p className="text-sm text-slate-500">
            {aktuell ? t("dashboard.schicht", { name: aktuell.name }) : t("dashboard.keineSchicht")}
            {oee.data &&
              ` · ${t("dashboard.stand", { zeit: formatUhrzeit(oee.data.jetzt, i18n.language) })}`}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-end gap-3">
          <div role="group" className="flex gap-1" aria-label={t("dashboard.zeitraum.schicht")}>
            {ZEITRAEUME.map((z) => (
              <Button
                key={z}
                variant={z === zeitraum ? "primary" : "ghost"}
                aria-pressed={z === zeitraum}
                onClick={() => setZeitraum(z)}
              >
                {t(`dashboard.zeitraum.${z}`)}
              </Button>
            ))}
          </div>
          <Field label={t("dashboard.linie")}>
            <select
              className={inputClass}
              value={linieId}
              onChange={(e) => setLinieId(e.target.value)}
            >
              <option value="">{t("dashboard.alleLinien")}</option>
              {linien.map((l) => (
                <option key={l.equipment_id} value={l.equipment_id}>
                  {l.bezeichnung}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </div>

      <ErrorBanner error={oee.error ?? pareto.error} onReload={() => oee.refetch()} />
      {oee.isPending && <p className="text-slate-500">{t("common.loading")}</p>}
      {oee.data && linien.length === 0 && <Empty>{t("dashboard.keineLinien")}</Empty>}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {linien
          .filter((l) => !linieId || l.equipment_id === linieId)
          .map((l) => (
            <OeeKachel key={l.equipment_id} linie={l} />
          ))}
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        {verlaufLinie && (
          <Card className="flex flex-col gap-3 p-5">
            <h2 className="text-lg font-bold">
              {t("dashboard.verlauf")} · {verlaufLinie.bezeichnung}
            </h2>
            {verlaufLinie.fenster.some((f) => f.oee !== null) ? (
              <VerlaufDiagramm fenster={verlaufLinie.fenster} />
            ) : (
              <Empty>{t("dashboard.verlaufLeer")}</Empty>
            )}
          </Card>
        )}
        <Card className="flex flex-col gap-3 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold">{t("dashboard.pareto")}</h2>
            {(pareto.data?.eintraege.length ?? 0) > 0 && (
              <Button onClick={() => setTabelle(!tabelle)}>
                {tabelle ? t("dashboard.diagramm") : t("dashboard.tabelle")}
              </Button>
            )}
          </div>
          {pareto.data &&
            (pareto.data.eintraege.length === 0 ? (
              <Empty>{t("dashboard.paretoLeer")}</Empty>
            ) : tabelle ? (
              <ParetoTabelle eintraege={pareto.data.eintraege} />
            ) : (
              <ParetoDiagramm eintraege={pareto.data.eintraege} />
            ))}
        </Card>
      </div>
    </section>
  );
}
