// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";

import type { OeeKennzahlen, OeeLinie } from "../api/types";
import { formatMenge } from "../auftraege/format";
import { Badge, Card } from "../components/ui";
import { BEWERTUNG_TONE, bewertung, formatDauer, formatProzent, formatUhrzeit } from "./format";

const FAKTOREN = ["verfuegbarkeit", "leistung", "qualitaet"] as const;

function Faktor({ label, wert }: { label: string; wert: number | null }) {
  const { i18n } = useTranslation();
  const breite = wert === null ? 0 : Math.min(1, Math.max(0, wert)) * 100;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-xs">
        <span className="text-slate-600">{label}</span>
        <span className="font-semibold tabular-nums text-slate-900">
          {formatProzent(wert, i18n.language)}
        </span>
      </div>
      <div
        className="h-1.5 rounded-full bg-slate-100"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(breite)}
      >
        <div className="h-1.5 rounded-full bg-blue-600" style={{ width: `${String(breite)}%` }} />
      </div>
    </div>
  );
}

function StatusZeile({ linie }: { linie: OeeLinie }) {
  const { t, i18n } = useTranslation();
  const s = linie.status;
  if (!s.status) return <Badge tone="gray">{t("dashboard.status.frei")}</Badge>;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Badge tone={s.status === "laufend" ? "ok" : "warn"}>
        {t(`dashboard.status.${s.status}`)}
      </Badge>
      <span className="text-slate-700">
        {s.erp_nr} · {s.material}
      </span>
      {s.stillstand_grund && s.stillstand_seit && (
        <span className="w-full text-xs text-amber-800">
          {t("dashboard.seit", {
            grund: s.stillstand_grund,
            zeit: formatUhrzeit(s.stillstand_seit, i18n.language),
          })}
        </span>
      )}
    </div>
  );
}

export function OeeKachel({ linie }: { linie: OeeLinie }) {
  const { t, i18n } = useTranslation();
  const k: OeeKennzahlen = linie.gesamt;
  const stufe = k.oee === null ? null : bewertung(k.oee);
  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold">{linie.bezeichnung}</h2>
          <p className="text-xs text-slate-500">{linie.uns_pfad}</p>
        </div>
        <div className="text-right">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {t("dashboard.oee")}
          </p>
          <p className="text-4xl font-bold tabular-nums text-slate-900" data-testid="oee-wert">
            {formatProzent(k.oee, i18n.language)}
          </p>
          {stufe && <Badge tone={BEWERTUNG_TONE[stufe]}>{t(`dashboard.bewertung.${stufe}`)}</Badge>}
        </div>
      </div>
      <StatusZeile linie={linie} />
      <div className="flex flex-col gap-2">
        {FAKTOREN.map((f) => (
          <Faktor key={f} label={t(`dashboard.${f}`)} wert={k[f]} />
        ))}
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
        <dt className="text-slate-500">{t("dashboard.laufzeit")}</dt>
        <dd className="text-right tabular-nums">{formatDauer(k.laufzeit_s)}</dd>
        <dt className="text-slate-500">{t("dashboard.stillstand")}</dt>
        <dd className="text-right tabular-nums">{formatDauer(k.ungeplanter_stillstand_s)}</dd>
        <dt className="text-slate-500">{t("dashboard.gutAusschuss")}</dt>
        <dd className="text-right tabular-nums">
          {formatMenge(k.gutmenge, i18n.language)} / {formatMenge(k.ausschuss, i18n.language)}
        </dd>
        <dt className="text-slate-500">{t("dashboard.ohneAuftrag")}</dt>
        <dd className="text-right tabular-nums">{formatDauer(k.ohne_auftrag_s)}</dd>
      </dl>
      {k.hinweise.length > 0 && (
        <ul className="flex flex-col gap-1">
          {k.hinweise.map((h) => (
            <li key={h} className="rounded-md bg-amber-50 px-2 py-1 text-xs text-amber-900">
              ⚠ {t(`dashboard.hinweis.${h}`)}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
