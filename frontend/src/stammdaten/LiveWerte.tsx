// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { EdgeStatus, Equipment, TagWert, Verlaufspunkt } from "../api/types";
import { Badge, Card, Empty, ErrorBanner, SidePanel } from "../components/ui";

const LIVE_MS = 5_000;
const QUALITAET_TONE: Record<string, "ok" | "warn" | "bad"> = {
  good: "ok",
  uncertain: "warn",
  bad: "bad",
};

function wertText(w: TagWert, locale: string): string {
  if (w.wert_text != null) return w.wert_text;
  if (w.wert == null) return "–";
  const zahl = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 }).format(w.wert);
  return w.einheit ? `${zahl} ${w.einheit}` : zahl;
}

/** Status der Edge-Konnektoren – zeigt sofort, ob Maschinendaten überhaupt ankommen. */
export function EdgeStatusLeiste() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const edges = useQuery({
    queryKey: ["edge"],
    queryFn: () => api.get<EdgeStatus[]>("/api/v1/edge"),
    refetchInterval: LIVE_MS,
  });
  if (!edges.data?.length) return null;
  return (
    <Card className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
      <span className="font-semibold">{t("live.edge")}</span>
      {edges.data.map((e) => {
        const online = e.status === "online" && !e.veraltet;
        return (
          <span key={e.edge_id} className="flex items-center gap-2">
            <span className="font-mono">{e.edge_id}</span>
            <Badge tone={online ? "ok" : "bad"}>
              {online ? t("live.online") : t("live.offline")}
            </Badge>
            {online && (e.puffer ?? 0) > 0 && (
              <span className="text-slate-500">
                {t("live.puffer", {
                  anzahl: new Intl.NumberFormat(i18n.language).format(e.puffer ?? 0),
                })}
              </span>
            )}
          </span>
        );
      })}
    </Card>
  );
}

export function LiveWertePanel({ anlage, onClose }: { anlage: Equipment; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const werte = useQuery({
    queryKey: ["tags", anlage.id],
    queryFn: () => api.get<TagWert[]>(`/api/v1/equipment/${anlage.id}/tags`),
    refetchInterval: LIVE_MS,
  });

  return (
    <SidePanel title={t("live.titel", { anlage: anlage.bezeichnung })} onClose={onClose}>
      <ErrorBanner error={werte.error} />
      {werte.data?.length === 0 && <Empty>{t("live.keine")}</Empty>}
      <ul className="flex flex-col gap-3">
        {werte.data?.map((w) => (
          <li
            key={`${w.equipment_id}/${w.tag}`}
            className="rounded-lg border border-slate-200 p-3"
            aria-label={`${w.equipment_bezeichnung} ${w.tag}`}
          >
            <div className="flex items-baseline gap-2">
              <span className="font-semibold">{w.tag}</span>
              {w.equipment_id !== anlage.id && (
                <span className="text-xs text-slate-500">{w.equipment_bezeichnung}</span>
              )}
              <Badge tone={QUALITAET_TONE[w.qualitaet] ?? "gray"}>
                {t(`live.qualitaet.${w.qualitaet}`)}
              </Badge>
            </div>
            <div className="mt-1 flex items-end justify-between gap-3">
              <span className="text-2xl font-bold tabular-nums">{wertText(w, i18n.language)}</span>
              {w.wert != null && <Sparkline equipmentId={w.equipment_id} tag={w.tag} />}
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {new Date(w.zeit).toLocaleTimeString(i18n.language)}
            </p>
          </li>
        ))}
      </ul>
    </SidePanel>
  );
}

/** Verlauf der letzten Stunde als Mini-Linie (Mittelwerte je Intervall). */
function Sparkline({ equipmentId, tag }: { equipmentId: string; tag: string }) {
  const { t } = useTranslation();
  const api = useApi();
  const verlauf = useQuery({
    queryKey: ["verlauf", equipmentId, tag],
    queryFn: () =>
      api.get<Verlaufspunkt[]>(`/api/v1/equipment/${equipmentId}/tags/${tag}/verlauf`, {
        punkte: 60,
      }),
    refetchInterval: 30_000,
  });
  const werte = (verlauf.data ?? []).flatMap((p) => (p.mittel == null ? [] : [p.mittel]));
  if (werte.length < 2) return null;
  const min = Math.min(...werte);
  const max = Math.max(...werte);
  const breite = 160;
  const hoehe = 36;
  const x = (i: number) => (i / (werte.length - 1)) * breite;
  const y = (v: number) => (max === min ? hoehe / 2 : hoehe - ((v - min) / (max - min)) * hoehe);
  const pfad = werte.map((v, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`);
  return (
    <svg
      width={breite}
      height={hoehe}
      role="img"
      aria-label={t("live.verlauf")}
      className="shrink-0 text-blue-600"
    >
      <path d={pfad.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
  );
}
