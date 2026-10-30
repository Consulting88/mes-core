// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Schlichte SVG-Diagramme ohne Bibliothek: eine Reihe, eine Achse, Werte als Text daneben.

import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { OeeFenster, OeeParetoEintrag } from "../api/types";
import { formatDauer, formatProzent, formatTag } from "./format";

const ZIEL = 0.85;

function fensterLabel(f: OeeFenster, locale: string): string {
  const tag = formatTag(f.datum, locale);
  return f.name ? `${tag} ${f.name}` : tag;
}

/** OEE je Schicht/Tag als Säulen, 0–100 %, mit Ziellinie 85 %. */
export function VerlaufDiagramm({ fenster }: { fenster: OeeFenster[] }) {
  const { t, i18n } = useTranslation();
  const [aktiv, setAktiv] = useState<number | null>(null);
  const breite = 720;
  const hoehe = 220;
  const rand = { links: 40, rechts: 8, oben: 12, unten: 36 };
  const plotB = breite - rand.links - rand.rechts;
  const plotH = hoehe - rand.oben - rand.unten;
  const schritt = plotB / Math.max(1, fenster.length);
  const saeule = Math.max(4, Math.min(40, schritt - 2));
  const y = (wert: number) => rand.oben + plotH * (1 - Math.min(1, Math.max(0, wert)));
  // Höchstens ~12 Beschriftungen, damit sie sich nicht überlagern.
  const jedes = Math.ceil(fenster.length / 12);
  const gewaehlt = aktiv === null ? null : fenster[aktiv];

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${String(breite)} ${String(hoehe)}`}
        className="w-full"
        role="img"
        aria-label={t("dashboard.verlauf")}
        onMouseLeave={() => setAktiv(null)}
      >
        {[0, 0.5, 1].map((g) => (
          <g key={g}>
            <line
              x1={rand.links}
              x2={breite - rand.rechts}
              y1={y(g)}
              y2={y(g)}
              className="stroke-slate-200"
              strokeWidth={1}
            />
            <text
              x={rand.links - 6}
              y={y(g) + 4}
              textAnchor="end"
              className="fill-slate-500 text-[11px]"
            >
              {formatProzent(g, i18n.language)}
            </text>
          </g>
        ))}
        <line
          x1={rand.links}
          x2={breite - rand.rechts}
          y1={y(ZIEL)}
          y2={y(ZIEL)}
          className="stroke-emerald-600"
          strokeWidth={1}
          strokeDasharray="4 4"
        />
        <text
          x={breite - rand.rechts}
          y={y(ZIEL) - 4}
          textAnchor="end"
          className="fill-emerald-700 text-[11px]"
        >
          {formatProzent(ZIEL, i18n.language)}
        </text>
        {fenster.map((f, i) => {
          const x = rand.links + i * schritt + (schritt - saeule) / 2;
          const wert = f.oee ?? 0;
          const oben = y(wert);
          return (
            <g key={f.beginn}>
              {f.oee !== null && (
                <path
                  d={`M${String(x)},${String(y(0))} V${String(oben + 4)} q0,-4 4,-4 h${String(saeule - 8)} q4,0 4,4 V${String(y(0))} Z`}
                  className={aktiv === i ? "fill-blue-800" : "fill-blue-600"}
                />
              )}
              {/* Trefferfläche über die volle Höhe – größer als die Säule. */}
              <rect
                x={rand.links + i * schritt}
                y={rand.oben}
                width={schritt}
                height={plotH}
                fill="transparent"
                onMouseEnter={() => setAktiv(i)}
                data-testid="verlauf-saeule"
              >
                <title>
                  {`${fensterLabel(f, i18n.language)}: ${formatProzent(f.oee, i18n.language)}`}
                </title>
              </rect>
              {i % jedes === 0 && (
                <text
                  x={rand.links + i * schritt + schritt / 2}
                  y={hoehe - rand.unten + 16}
                  textAnchor="middle"
                  className="fill-slate-500 text-[10px]"
                >
                  {formatTag(f.datum, i18n.language)}
                  {f.name && (
                    <tspan x={rand.links + i * schritt + schritt / 2} dy={12}>
                      {f.name}
                    </tspan>
                  )}
                </text>
              )}
            </g>
          );
        })}
        <line
          x1={rand.links}
          x2={breite - rand.rechts}
          y1={y(0)}
          y2={y(0)}
          className="stroke-slate-400"
          strokeWidth={1}
        />
      </svg>
      {gewaehlt && (
        <div
          role="tooltip"
          className="pointer-events-none absolute right-2 top-0 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md"
        >
          <p className="font-semibold">{fensterLabel(gewaehlt, i18n.language)}</p>
          <p>
            {t("dashboard.oee")}: {formatProzent(gewaehlt.oee, i18n.language)}
          </p>
          <p className="text-slate-600">
            {t("dashboard.verfuegbarkeit")} {formatProzent(gewaehlt.verfuegbarkeit, i18n.language)}{" "}
            · {t("dashboard.leistung")} {formatProzent(gewaehlt.leistung, i18n.language)} ·{" "}
            {t("dashboard.qualitaet")} {formatProzent(gewaehlt.qualitaet, i18n.language)}
          </p>
        </div>
      )}
    </div>
  );
}

/** Stillstandsgründe als liegende Balken, längster oben; Anteil und kumuliert als Text. */
export function ParetoDiagramm({ eintraege }: { eintraege: OeeParetoEintrag[] }) {
  const { t, i18n } = useTranslation();
  const max = Math.max(...eintraege.map((e) => e.dauer_s), 1);
  return (
    <ul className="flex flex-col gap-2" aria-label={t("dashboard.pareto")}>
      {eintraege.map((e) => (
        <li
          key={e.grund_code}
          className="grid grid-cols-[minmax(8rem,12rem)_1fr] items-center gap-3 text-sm"
          title={`${e.grund_bezeichnung}: ${formatDauer(e.dauer_s)}, ${String(e.anzahl)}×`}
        >
          <span className="truncate text-slate-700">{e.grund_bezeichnung}</span>
          <span className="flex items-center gap-2">
            <span
              className="h-4 rounded-r bg-blue-600"
              style={{ width: `${String(Math.max(1, (e.dauer_s / max) * 70))}%` }}
            />
            <span className="whitespace-nowrap text-xs tabular-nums text-slate-700">
              {formatDauer(e.dauer_s)} · {formatProzent(e.anteil, i18n.language)}{" "}
              <span className="text-slate-500">
                ({t("dashboard.kumuliert")} {formatProzent(e.kumuliert, i18n.language)})
              </span>
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function ParetoTabelle({ eintraege }: { eintraege: OeeParetoEintrag[] }) {
  const { t, i18n } = useTranslation();
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
        <tr>
          <th className="py-1">{t("dashboard.grund")}</th>
          <th className="py-1 text-right">{t("dashboard.dauer")}</th>
          <th className="py-1 text-right">{t("dashboard.anzahl")}</th>
          <th className="py-1 text-right">{t("dashboard.anteil")}</th>
          <th className="py-1 text-right">{t("dashboard.kumuliert")}</th>
        </tr>
      </thead>
      <tbody className="tabular-nums">
        {eintraege.map((e) => (
          <tr key={e.grund_code} className="border-t border-slate-100">
            <td className="py-1">{e.grund_bezeichnung}</td>
            <td className="py-1 text-right">{formatDauer(e.dauer_s)}</td>
            <td className="py-1 text-right">{e.anzahl}</td>
            <td className="py-1 text-right">{formatProzent(e.anteil, i18n.language)}</td>
            <td className="py-1 text-right">{formatProzent(e.kumuliert, i18n.language)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
