// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { PluginInfo } from "../api/types";
import { Badge, Card, Empty, ErrorBanner } from "../components/ui";

const URL = "/api/v1/plugins";
const AKTUALISIERUNG_MS = 10_000;

/** Geladene Plugins mit ihren Hooks und dem Stand der Event-Verarbeitung. */
export function PluginsPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const plugins = useQuery({
    queryKey: ["plugins"],
    queryFn: () => api.get<PluginInfo[]>(URL),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const zeit = (iso: string) =>
    new Date(iso).toLocaleString(i18n.language, { dateStyle: "short", timeStyle: "medium" });

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">{t("plugins.title")}</h1>
        <span className="text-sm text-slate-500">{t("plugins.hinweis")}</span>
      </div>
      <ErrorBanner error={plugins.error} />
      {plugins.data?.length === 0 && (
        <Card>
          <Empty>{t("plugins.leer")}</Empty>
        </Card>
      )}
      {plugins.data?.map((p) => (
        <Card key={p.name} className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-baseline gap-3">
            <h2 className="font-mono text-lg font-semibold">{p.name}</h2>
            <span className="text-sm text-slate-500">
              {t("plugins.version", { version: p.version })}
            </span>
          </div>
          {p.beschreibung && <p className="text-sm">{p.beschreibung}</p>}
          <div className="flex flex-wrap gap-2" aria-label={t("plugins.hooks")}>
            {p.hooks.map((h) => (
              <Badge key={h} tone="info">
                {h}
              </Badge>
            ))}
          </div>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
            {p.event_typen && (
              <>
                <dt className="text-slate-600">{t("plugins.eventTypen")}</dt>
                <dd className="font-mono">{p.event_typen.join(", ")}</dd>
              </>
            )}
            {p.routen && (
              <>
                <dt className="text-slate-600">{t("plugins.routen")}</dt>
                <dd className="font-mono">{p.routen}</dd>
              </>
            )}
            {p.hooks.includes("on_event") && (
              <>
                <dt className="text-slate-600">{t("plugins.events")}</dt>
                <dd>
                  {p.cursor ? (
                    <span className="flex flex-wrap items-center gap-2">
                      {p.cursor.letzter_fehler ? (
                        <Badge tone="warn">{t("plugins.gestoert")}</Badge>
                      ) : (
                        <Badge tone="ok">{t("plugins.aktuell")}</Badge>
                      )}
                      <span className="tabular-nums">
                        {t("plugins.stand", {
                          nr: p.cursor.nr,
                          rueckstand: p.cursor.rueckstand,
                        })}
                      </span>
                    </span>
                  ) : (
                    t("plugins.ohneCursor")
                  )}
                </dd>
              </>
            )}
            {p.cursor?.letzter_fehler && (
              <>
                <dt className="text-slate-600">{t("plugins.letzterFehler")}</dt>
                <dd className="text-red-700">
                  {p.cursor.letzter_fehler}{" "}
                  <span className="text-slate-500">
                    {t("plugins.naechsterVersuch", {
                      versuche: p.cursor.versuche,
                      zeit: zeit(p.cursor.naechster_versuch),
                    })}
                  </span>
                </dd>
              </>
            )}
          </dl>
        </Card>
      ))}
    </section>
  );
}
