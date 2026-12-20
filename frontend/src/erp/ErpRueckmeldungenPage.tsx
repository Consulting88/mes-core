// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type {
  ErpRueckmeldung,
  ErpRueckmeldungStatus,
  ErpRueckmeldungZusammenfassung,
  Page,
} from "../api/types";
import { formatMenge } from "../auftraege/format";
import { useCan } from "../auth/me";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorBanner,
  Field,
  SidePanel,
  inputClass,
} from "../components/ui";

const URL = "/api/v1/erp-rueckmeldungen";
const LIMIT = 50;
const AKTUALISIERUNG_MS = 10_000;
const STATUS: ErpRueckmeldungStatus[] = ["offen", "gesendet", "fehler", "unklar", "aufgegeben"];
const TON = {
  offen: "info",
  gesendet: "ok",
  fehler: "warn",
  unklar: "bad",
  aufgegeben: "bad",
} as const;

function useZusammenfassung() {
  const api = useApi();
  return useQuery({
    queryKey: ["erp-rueckmeldungen", "zusammenfassung"],
    queryFn: () => api.get<ErpRueckmeldungZusammenfassung>(`${URL}/zusammenfassung`),
    refetchInterval: AKTUALISIERUNG_MS,
  });
}

/** Anzahl gescheiterter und unklarer Rückmeldungen für die Navigation; nichts, solange alles läuft. */
export function ErpFehlerBadge() {
  const { data } = useZusammenfassung();
  const anzahl = data ? data.fehler + data.aufgegeben + data.unklar : 0;
  if (!anzahl) return null;
  return (
    <span className="ml-2 rounded-full bg-red-600 px-2 py-0.5 text-xs font-bold text-white">
      {anzahl}
    </span>
  );
}

function StatusBadge({ status }: { status: ErpRueckmeldungStatus }) {
  const { t } = useTranslation();
  return <Badge tone={TON[status]}>{t(`erp.status.${status}`)}</Badge>;
}

/** Kurzinhalt je Art: Menge/Ausschuss, Material/Charge oder Endrückmeldung. */
function Inhalt({ r }: { r: ErpRueckmeldung }) {
  const { t, i18n } = useTranslation();
  const p = r.payload as Record<string, string | number>;
  const m = (wert: string | number | undefined) => formatMenge(String(wert ?? ""), i18n.language);
  if (r.art === "verbrauch") {
    return (
      <>
        {m(p.menge)} {p.einheit} · {p.material_nummer} / {p.chargennr}
      </>
    );
  }
  if (r.art === "abschluss") {
    return <>{t("erp.abschlussInhalt", { menge: m(p.istmenge), einheit: p.einheit })}</>;
  }
  return (
    <>
      {m(p.menge)} {p.einheit}
      {Number(p.ausschuss) !== 0 && ` · ${t("erp.ausschuss")} ${m(p.ausschuss)}`}
    </>
  );
}

export function ErpRueckmeldungenPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [suche, setSuche] = useState("");
  const [status, setStatus] = useState<ErpRueckmeldungStatus | "">("");
  const [offset, setOffset] = useState(0);
  const [offen, setOffen] = useState<ErpRueckmeldung | null>(null);
  const zusammenfassung = useZusammenfassung();
  const list = useQuery({
    queryKey: ["erp-rueckmeldungen", { suche, status, offset }],
    queryFn: () =>
      api.get<Page<ErpRueckmeldung>>(URL, {
        suche: suche || undefined,
        status: status || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const zeit = (iso: string | null) =>
    iso
      ? new Date(iso).toLocaleString(i18n.language, { dateStyle: "short", timeStyle: "medium" })
      : "–";

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">{t("erp.title")}</h1>
        <span className="text-sm text-slate-500">
          {zusammenfassung.data &&
            (zusammenfassung.data.ziel
              ? t("erp.ziel", { ziel: zusammenfassung.data.ziel })
              : t("erp.keinZiel"))}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {STATUS.map((s) => (
          <button
            key={s}
            type="button"
            aria-pressed={status === s}
            onClick={() => {
              setStatus(status === s ? "" : s);
              setOffset(0);
            }}
            className={`rounded-xl border bg-white p-4 text-left shadow-xs hover:bg-slate-50 ${
              status === s ? "border-blue-500 ring-2 ring-blue-200" : "border-slate-200"
            }`}
          >
            <span className="block text-sm text-slate-500">{t(`erp.status.${s}`)}</span>
            <span className="block text-3xl font-semibold tabular-nums">
              {zusammenfassung.data?.[s] ?? "–"}
            </span>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("stammdaten.suche")}>
          <input
            className={`${inputClass} w-64`}
            value={suche}
            placeholder={t("erp.suchePlatzhalter")}
            onChange={(e) => {
              setSuche(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
      </div>
      <ErrorBanner error={list.error ?? zusammenfassung.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("erp.angelegt")}</th>
              <th className="px-4 py-3">{t("erp.auftrag")}</th>
              <th className="px-4 py-3">{t("erp.art")}</th>
              <th className="px-4 py-3">{t("erp.inhalt")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3 text-right">{t("erp.versuche")}</th>
              <th className="px-4 py-3">{t("erp.beleg")}</th>
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((r) => (
              <tr
                key={r.id}
                className="cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50"
                onClick={() => setOffen(r)}
              >
                <td className="px-4 py-3 whitespace-nowrap">{zeit(r.angelegt_am)}</td>
                <td className="px-4 py-3 font-mono font-semibold">
                  <button type="button" className="hover:underline" onClick={() => setOffen(r)}>
                    {r.erp_nr}
                  </button>
                </td>
                <td className="px-4 py-3">{t(`erp.arten.${r.art}`)}</td>
                <td className="px-4 py-3 tabular-nums">
                  <Inhalt r={r} />
                </td>
                <td className="px-4 py-3">
                  <span className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={r.status} />
                    {r.wartet && r.status !== "gesendet" && (
                      <span className="text-xs text-slate-500">{t("erp.wartet")}</span>
                    )}
                  </span>
                  {r.letzter_fehler && r.status !== "gesendet" && (
                    <span className="mt-1 block max-w-xs truncate text-xs text-red-700">
                      {r.status === "unklar" ? t("erp.unklarTitel") : r.letzter_fehler}
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 text-right tabular-nums">{r.versuche}</td>
                <td className="px-4 py-3 font-mono">{r.erp_beleg ?? "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("erp.leer")}</Empty>}
      </Card>
      {list.data && list.data.total > LIMIT && (
        <div className="flex items-center gap-3 text-sm">
          <Button disabled={offset === 0} onClick={() => setOffset(offset - LIMIT)}>
            ←
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + LIMIT, list.data.total)} / {list.data.total}
          </span>
          <Button
            disabled={offset + LIMIT >= list.data.total}
            onClick={() => setOffset(offset + LIMIT)}
          >
            →
          </Button>
        </div>
      )}
      {offen && (
        <Detail
          // Aus der Liste, sobald vorhanden: zeigt den Fortschritt des Workers live.
          rueckmeldung={list.data?.items.find((r) => r.id === offen.id) ?? offen}
          zeit={zeit}
          onChange={setOffen}
          onClose={() => setOffen(null)}
        />
      )}
    </section>
  );
}

function Detail({
  rueckmeldung: r,
  zeit,
  onChange,
  onClose,
}: {
  rueckmeldung: ErpRueckmeldung;
  zeit: (iso: string | null) => string;
  onChange: (r: ErpRueckmeldung) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const canSenden = useCan("erp_rueckmeldung.senden");
  const senden = useMutation({
    mutationFn: () => api.post<ErpRueckmeldung>(`${URL}/${r.id}/erneut-senden`),
    onSuccess: async (neu) => {
      onChange(neu);
      await queryClient.invalidateQueries({ queryKey: ["erp-rueckmeldungen"] });
    },
  });
  const zeilen: [string, string][] = [
    [t("erp.auftrag"), r.erp_nr],
    [t("erp.art"), t(`erp.arten.${r.art}`)],
    [t("erp.schluessel"), r.schluessel],
    [t("erp.angelegt"), zeit(r.angelegt_am)],
    [t("erp.versuche"), String(r.versuche)],
    [
      t(r.status === "unklar" ? "erp.naechsteSuche" : "erp.naechsterVersuch"),
      r.status === "gesendet" ? "–" : zeit(r.naechster_versuch),
    ],
    [t("erp.gesendet"), zeit(r.gesendet_am)],
    [t("erp.beleg"), r.erp_beleg ?? "–"],
  ];

  return (
    <SidePanel title={t("erp.detail", { nr: r.erp_nr })} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <div className="flex items-center gap-2">
          <StatusBadge status={r.status} />
          {r.wartet && r.status !== "gesendet" && (
            <span className="text-sm text-slate-600">{t("erp.wartetLang")}</span>
          )}
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {zeilen.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-slate-500">{k}</dt>
              <dd className="break-all font-medium">{v}</dd>
            </div>
          ))}
        </dl>
        {r.status === "unklar" && (
          <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            <span className="block font-semibold">{t("erp.unklarTitel")}</span>
            {t("erp.unklarHinweis")}
            <span className="mt-2 block">
              {t(r.art === "verbrauch" ? "erp.suchtextVerbrauch" : "erp.suchtextRueckmeldung")}
            </span>
            <code className="break-all font-semibold">
              {r.schluessel.slice(0, r.art === "verbrauch" ? 25 : 40)}
            </code>
          </div>
        )}
        {r.letzter_fehler && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            <span className="block font-semibold">{t("erp.letzterFehler")}</span>
            {r.letzter_fehler}
          </div>
        )}
        <div>
          <span className="text-sm font-semibold">{t("erp.payload")}</span>
          <pre className="mt-1 overflow-x-auto rounded-lg bg-slate-100 p-3 text-xs">
            {JSON.stringify(r.payload, null, 2)}
          </pre>
        </div>
        <ErrorBanner error={senden.error} />
        {canSenden && (r.status === "fehler" || r.status === "aufgegeben") && (
          <Button variant="primary" disabled={senden.isPending} onClick={() => senden.mutate()}>
            {t("erp.erneutSenden")}
          </Button>
        )}
        {canSenden && r.status === "unklar" && (
          <Entscheidung rueckmeldung={r} zeit={zeit} onChange={onChange} />
        )}
      </div>
    </SidePanel>
  );
}

/** Ausgang unklar: Ein Mensch hat in SAP nachgesehen und hält fest, was dort steht. */
function Entscheidung({
  rueckmeldung: r,
  zeit,
  onChange,
}: {
  rueckmeldung: ErpRueckmeldung;
  zeit: (iso: string | null) => string;
  onChange: (r: ErpRueckmeldung) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [beleg, setBeleg] = useState("");
  const melden = useMutation({
    mutationFn: (gebucht: string | null) =>
      gebucht === null
        ? api.post<ErpRueckmeldung>(`${URL}/${r.id}/nicht-gebucht`)
        : api.post<ErpRueckmeldung>(`${URL}/${r.id}/gebucht`, { beleg: gebucht }),
    onSuccess: async (neu) => {
      onChange(neu);
      await queryClient.invalidateQueries({ queryKey: ["erp-rueckmeldungen"] });
    },
  });
  // Vor Ablauf der Wartezeit lehnt der Server ab; die Seite fragt regelmäßig neu ab.
  const zuFrueh = r.nachbuchen_ab !== null && new Date(r.nachbuchen_ab) > new Date();
  return (
    <div className="flex flex-col gap-4 border-t border-slate-200 pt-4">
      <ErrorBanner error={melden.error} />
      <form
        className="flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          melden.mutate(beleg.trim());
        }}
      >
        <Field label={t("erp.belegnummer")}>
          <input
            className={inputClass}
            value={beleg}
            maxLength={64}
            onChange={(e) => setBeleg(e.target.value)}
          />
        </Field>
        <Button type="submit" variant="primary" disabled={melden.isPending || !beleg.trim()}>
          {t("erp.istGebucht")}
        </Button>
      </form>
      <div className="flex flex-col gap-1">
        <Button
          variant="danger"
          disabled={melden.isPending || zuFrueh}
          onClick={() => {
            if (window.confirm(t("erp.nichtGebuchtFrage"))) melden.mutate(null);
          }}
        >
          {t("erp.nichtGebucht")}
        </Button>
        <span className="text-xs text-slate-500">
          {t("erp.nichtGebuchtAb", { zeit: zeit(r.nachbuchen_ab) })}
        </span>
      </div>
    </div>
  );
}
