// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Pruefplan, Regelkarte } from "../api/types";
import { Badge, Card, Empty, ErrorBanner, Field, inputClass } from "../components/ui";
import { PLAENE_URL } from "./qm";

/** Cpk-Bewertung: ≥ 1,33 fähig, ≥ 1 bedingt, sonst nicht fähig. */
function cpkTone(cpk: number | null | undefined): "ok" | "warn" | "bad" | "gray" {
  if (cpk == null) return "gray";
  return cpk >= 1.33 ? "ok" : cpk >= 1 ? "warn" : "bad";
}

export function RegelkarteTab() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const plaene = useQuery({
    queryKey: ["pruefplaene", { aktiv: true }],
    queryFn: () => api.get<Pruefplan[]>(PLAENE_URL, { aktiv: true }),
    select: (liste) => liste.filter((p) => p.merkmale.some((m) => m.art === "quantitativ")),
  });
  const [planId, setPlanId] = useState("");
  const [merkmal, setMerkmal] = useState("");
  const plan = plaene.data?.find((p) => p.id === planId);
  const karte = useQuery({
    queryKey: ["regelkarte", plan?.material_id, plan?.anlass, merkmal],
    queryFn: () =>
      api.get<Regelkarte>("/api/v1/regelkarte", {
        material_id: plan?.material_id,
        anlass: plan?.anlass,
        merkmal,
      }),
    enabled: Boolean(plan && merkmal),
  });
  const zahl = (w: number | string | null | undefined, stellen = 3) =>
    w == null
      ? "–"
      : new Intl.NumberFormat(i18n.language, { maximumFractionDigits: stellen }).format(Number(w));
  const k = karte.data;
  const verletzungen = k?.punkte.filter((p) => p.verletzungen.length > 0) ?? [];

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">{t("qm.regelkarteHinweis")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("qm.pruefplan")}>
          <select
            className={`${inputClass} min-w-72`}
            value={planId}
            onChange={(e) => {
              const neu = plaene.data?.find((p) => p.id === e.target.value);
              setPlanId(e.target.value);
              setMerkmal(neu?.merkmale.find((m) => m.art === "quantitativ")?.name ?? "");
            }}
          >
            <option value="">{t("common.bitteWaehlen")}</option>
            {plaene.data?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.material_nummer} · {p.material_bezeichnung} ({t(`qm.anlaesse.${p.anlass}`)})
              </option>
            ))}
          </select>
        </Field>
        {plan && (
          <Field label={t("qm.merkmalName")}>
            <select
              className={inputClass}
              value={merkmal}
              onChange={(e) => setMerkmal(e.target.value)}
            >
              {plan.merkmale
                .filter((m) => m.art === "quantitativ")
                .map((m) => (
                  <option key={m.name} value={m.name}>
                    {m.name}
                  </option>
                ))}
            </select>
          </Field>
        )}
      </div>
      <ErrorBanner error={plaene.error ?? karte.error} />
      {plaene.data?.length === 0 && <Empty>{t("qm.keineQuantitativenPlaene")}</Empty>}
      {k && k.punkte.length < 2 && <Empty>{t("qm.zuWenigWerte")}</Empty>}
      {k && k.punkte.length >= 2 && (
        <>
          <div className="flex flex-wrap gap-3">
            <Kennzahl label={t("qm.mittelwert")} wert={`${zahl(k.mittelwert)} ${k.einheit}`} />
            <Kennzahl label="σ" wert={zahl(k.sigma)} />
            <Kennzahl label="Cp" wert={zahl(k.cp, 2)} />
            <Kennzahl label="Cpk" wert={<Badge tone={cpkTone(k.cpk)}>{zahl(k.cpk, 2)}</Badge>} />
            <Kennzahl label={t("qm.anzahlPruefungen")} wert={String(k.punkte.length)} />
          </div>
          <Card className="p-4">
            <RegelkartenDiagramm karte={k} />
          </Card>
          <Card className="p-4">
            <h3 className="mb-2 font-semibold">{t("qm.verletzungen")}</h3>
            {verletzungen.length === 0 ? (
              <p className="text-sm text-emerald-700">✓ {t("qm.keineVerletzungen")}</p>
            ) : (
              <ul className="flex flex-col gap-1 text-sm">
                {verletzungen.map((p) => (
                  <li key={p.pruefung_id}>
                    <span className="tabular-nums">
                      {new Date(p.zeitpunkt).toLocaleString(i18n.language, {
                        dateStyle: "short",
                        timeStyle: "short",
                      })}
                    </span>{" "}
                    · {zahl(p.wert)} {k.einheit}
                    {(p.chargennr ?? p.erp_nr) && ` · ${p.chargennr ?? p.erp_nr ?? ""}`} –{" "}
                    <span className="text-red-700">{p.verletzungen.join("; ")}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

function Kennzahl({ label, wert }: { label: string; wert: React.ReactNode }) {
  return (
    <div className="min-w-28 rounded-lg border border-slate-200 bg-white px-4 py-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-xl font-bold tabular-nums">{wert}</p>
    </div>
  );
}

/** Einzelwert-Regelkarte: Messpunkte, Mittelwert, Eingriffs- (3σ) und Spezifikationsgrenzen. */
export function RegelkartenDiagramm({ karte }: { karte: Regelkarte }) {
  const { t, i18n } = useTranslation();
  const breite = 720;
  const hoehe = 260;
  const rand = { links: 56, rechts: 64, oben: 12, unten: 24 };
  const werte = karte.punkte.map((p) => Number(p.wert));
  const linien: { wert: number; name: string; klasse: string; strich?: string }[] = [];
  if (karte.mittelwert != null) {
    linien.push({
      wert: karte.mittelwert,
      name: t("qm.mittelwertKurz"),
      klasse: "stroke-blue-600",
    });
  }
  if (karte.ogw != null) {
    linien.push({ wert: karte.ogw, name: t("qm.oeg"), klasse: "stroke-amber-500", strich: "6 4" });
  }
  if (karte.ugw != null) {
    linien.push({ wert: karte.ugw, name: t("qm.ueg"), klasse: "stroke-amber-500", strich: "6 4" });
  }
  if (karte.osg != null) {
    linien.push({
      wert: Number(karte.osg),
      name: t("qm.osg"),
      klasse: "stroke-red-600",
      strich: "2 3",
    });
  }
  if (karte.usg != null) {
    linien.push({
      wert: Number(karte.usg),
      name: t("qm.usg"),
      klasse: "stroke-red-600",
      strich: "2 3",
    });
  }
  const alle = [...werte, ...linien.map((l) => l.wert)];
  const spanne = Math.max(...alle) - Math.min(...alle) || 1;
  const min = Math.min(...alle) - spanne * 0.08;
  const max = Math.max(...alle) + spanne * 0.08;
  const plotB = breite - rand.links - rand.rechts;
  const plotH = hoehe - rand.oben - rand.unten;
  const x = (i: number) => rand.links + (plotB * i) / Math.max(1, werte.length - 1);
  const y = (w: number) => rand.oben + plotH * (1 - (w - min) / (max - min));
  const zahl = (w: number) =>
    new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 3 }).format(w);

  return (
    <svg
      viewBox={`0 0 ${String(breite)} ${String(hoehe)}`}
      className="w-full"
      role="img"
      aria-label={t("qm.regelkarteFuer", { merkmal: karte.merkmal })}
    >
      {linien.map((l) => (
        <g key={l.name}>
          <line
            x1={rand.links}
            x2={breite - rand.rechts}
            y1={y(l.wert)}
            y2={y(l.wert)}
            className={l.klasse}
            strokeWidth={1.5}
            strokeDasharray={l.strich}
          />
          <text
            x={breite - rand.rechts + 4}
            y={y(l.wert) + 4}
            className="fill-slate-600 text-[11px]"
          >
            {l.name} {zahl(l.wert)}
          </text>
        </g>
      ))}
      {[min, (min + max) / 2, max].map((g) => (
        <text
          key={g}
          x={rand.links - 6}
          y={y(g) + 4}
          textAnchor="end"
          className="fill-slate-400 text-[11px]"
        >
          {zahl(g)}
        </text>
      ))}
      <polyline
        points={werte.map((w, i) => `${String(x(i))},${String(y(w))}`).join(" ")}
        fill="none"
        className="stroke-slate-400"
        strokeWidth={1.5}
      />
      {karte.punkte.map((p, i) => {
        const auffaellig = p.verletzungen.length > 0 || !p.io;
        return (
          <circle
            key={p.pruefung_id}
            cx={x(i)}
            cy={y(Number(p.wert))}
            r={auffaellig ? 5 : 3.5}
            className={auffaellig ? "fill-red-600" : "fill-blue-600"}
            data-testid={auffaellig ? "punkt-auffaellig" : "punkt"}
          >
            <title>
              {`${new Date(p.zeitpunkt).toLocaleString(i18n.language)}: ${zahl(Number(p.wert))} ${karte.einheit}${
                p.verletzungen.length ? ` – ${p.verletzungen.join("; ")}` : ""
              }`}
            </title>
          </circle>
        );
      })}
    </svg>
  );
}
