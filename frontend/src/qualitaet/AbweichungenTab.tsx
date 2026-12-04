// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Abweichung, AbweichungsKlasse, AbweichungsStatus, Page } from "../api/types";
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
import { ABWEICHUNGEN_URL, AbweichungMelden } from "./AbweichungMelden";

const LIMIT = 50;
const KLASSEN: AbweichungsKlasse[] = ["gering", "bedeutend", "kritisch"];

const STATUS_TONE: Record<AbweichungsStatus, "bad" | "warn" | "ok"> = {
  offen: "bad",
  in_bearbeitung: "warn",
  abgeschlossen: "ok",
};
const KLASSE_TONE: Record<AbweichungsKlasse, "info" | "warn" | "bad"> = {
  gering: "info",
  bedeutend: "warn",
  kritisch: "bad",
};

export function AbweichungStatusBadge({ status }: { status: AbweichungsStatus }) {
  const { t } = useTranslation();
  return <Badge tone={STATUS_TONE[status]}>{t(`qm.abw.stati.${status}`)}</Badge>;
}

export function KlasseBadge({ klasse }: { klasse: AbweichungsKlasse | null }) {
  const { t } = useTranslation();
  return klasse ? (
    <Badge tone={KLASSE_TONE[klasse]}>{t(`qm.abw.klassen.${klasse}`)}</Badge>
  ) : (
    <Badge>{t("qm.abw.keineKlasse")}</Badge>
  );
}

/** Auftrag, Charge, Linie und Schritt in einer Zeile. */
export function AbweichungBezugText({ a }: { a: Abweichung }) {
  const { t } = useTranslation();
  const teile = [
    a.erp_nr && t("chargen.ausAuftrag", { nr: a.erp_nr }),
    a.schritt !== null && t("qm.abw.schritt", { nr: a.schritt }),
    a.chargennr && t("qm.abw.charge", { nr: a.chargennr }),
    a.equipment,
  ].filter(Boolean);
  return <>{teile.length ? teile.join(" · ") : "–"}</>;
}

function zeit(iso: string, sprache: string) {
  return new Date(iso).toLocaleString(sprache, { dateStyle: "short", timeStyle: "short" });
}

/** Abweichungen: offene zuerst im Blick, Bewertung und Abschluss durch die Qualität. */
export function AbweichungenTab() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const darfMelden = useCan("abweichung.melden");
  const [nurOffen, setNurOffen] = useState(true);
  const [klasse, setKlasse] = useState<AbweichungsKlasse | "">("");
  const [offset, setOffset] = useState(0);
  const [gewaehlt, setGewaehlt] = useState<string | null>(null);
  const [melden, setMelden] = useState(false);
  const list = useQuery({
    queryKey: ["abweichungen", { nurOffen, klasse, offset }],
    queryFn: () =>
      api.get<Page<Abweichung>>(ABWEICHUNGEN_URL, {
        offen: nurOffen || undefined,
        klasse: klasse || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">{t("qm.abw.hinweis")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("qm.abw.status")}>
          <select
            className={inputClass}
            value={nurOffen ? "offen" : ""}
            onChange={(e) => {
              setNurOffen(e.target.value === "offen");
              setOffset(0);
            }}
          >
            <option value="offen">{t("qm.abw.filterOffen")}</option>
            <option value="">{t("qm.abw.filterAlle")}</option>
          </select>
        </Field>
        <Field label={t("qm.abw.klasse")}>
          <select
            className={inputClass}
            value={klasse}
            onChange={(e) => {
              setKlasse(e.target.value as AbweichungsKlasse | "");
              setOffset(0);
            }}
          >
            <option value="">{t("auftraege.alle")}</option>
            {KLASSEN.map((k) => (
              <option key={k} value={k}>
                {t(`qm.abw.klassen.${k}`)}
              </option>
            ))}
          </select>
        </Field>
        {darfMelden && (
          <Button variant="warn" className="ml-auto" onClick={() => setMelden(true)}>
            {t("qm.abw.melden")}
          </Button>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("qm.abw.nummer")}</th>
              <th className="px-4 py-3">{t("qm.abw.abweichung")}</th>
              <th className="px-4 py-3">{t("qm.abw.bezug")}</th>
              <th className="px-4 py-3">{t("qm.abw.klasse")}</th>
              <th className="px-4 py-3">{t("qm.abw.status")}</th>
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((a) => (
              <tr
                key={a.id}
                className="cursor-pointer border-b border-slate-100 align-top last:border-0 hover:bg-slate-50"
                onClick={() => setGewaehlt(a.id)}
              >
                <td className="px-4 py-3">
                  <button
                    type="button"
                    className="font-mono font-semibold text-blue-700 hover:underline"
                    onClick={() => setGewaehlt(a.id)}
                  >
                    {a.nummer}
                  </button>
                  <span className="block text-xs text-slate-500 tabular-nums">
                    {zeit(a.erstellt_am, i18n.language)}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className="font-semibold">{a.titel}</span>
                  <span className="block text-xs text-slate-500">
                    {t(`qm.abw.quellen.${a.quelle}`)} · {a.gemeldet_von}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs">
                  <AbweichungBezugText a={a} />
                </td>
                <td className="px-4 py-3">
                  <KlasseBadge klasse={a.klasse} />
                </td>
                <td className="px-4 py-3">
                  <AbweichungStatusBadge status={a.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("qm.abw.keine")}</Empty>}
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
      {gewaehlt && <AbweichungDetail id={gewaehlt} onClose={() => setGewaehlt(null)} />}
      {melden && (
        <SidePanel title={t("qm.abw.melden")} onClose={() => setMelden(false)}>
          <AbweichungMelden
            onGemeldet={(a) => {
              setMelden(false);
              void queryClient.invalidateQueries({ queryKey: ["abweichungen"] });
              setGewaehlt(a.id);
            }}
            onAbbrechen={() => setMelden(false)}
          />
        </SidePanel>
      )}
    </div>
  );
}

export function AbweichungDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const darf = useCan("abweichung.bearbeiten");
  const query = useQuery({
    queryKey: ["abweichung", id],
    queryFn: () => api.get<Abweichung>(`${ABWEICHUNGEN_URL}/${id}`),
  });
  const a = query.data;

  return (
    <SidePanel title={a ? t("qm.abw.detailTitel", { nummer: a.nummer }) : "…"} onClose={onClose}>
      <ErrorBanner error={query.error} />
      {a && (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap gap-2">
            <AbweichungStatusBadge status={a.status} />
            <KlasseBadge klasse={a.klasse} />
            <Badge>{t(`qm.abw.quellen.${a.quelle}`)}</Badge>
          </div>
          <div>
            <h3 className="font-semibold">{a.titel}</h3>
            <p className="mt-1 whitespace-pre-line text-sm text-slate-700">{a.beschreibung}</p>
          </div>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-slate-500">{t("qm.abw.bezug")}</dt>
            <dd>
              <AbweichungBezugText a={a} />
            </dd>
          </dl>
          <p className="text-xs text-slate-500">
            {t("qm.abw.gemeldetVon", {
              benutzer: a.gemeldet_von,
              zeit: zeit(a.erstellt_am, i18n.language),
            })}
            {a.abgeschlossen_von && a.abgeschlossen_am && (
              <span className="block">
                {t("qm.abw.abgeschlossenVon", {
                  benutzer: a.abgeschlossen_von,
                  zeit: zeit(a.abgeschlossen_am, i18n.language),
                })}
              </span>
            )}
          </p>
          {a.status === "abgeschlossen" || !darf ? (
            <dl className="flex flex-col gap-2 text-sm">
              <dt className="font-medium text-slate-700">{t("qm.abw.ursache")}</dt>
              <dd className="whitespace-pre-line">{a.ursache || "–"}</dd>
              <dt className="font-medium text-slate-700">{t("qm.abw.massnahme")}</dt>
              <dd className="whitespace-pre-line">{a.massnahme || "–"}</dd>
            </dl>
          ) : (
            <Bewertung key={a.version} abweichung={a} />
          )}
        </div>
      )}
    </SidePanel>
  );
}

function Bewertung({ abweichung: a }: { abweichung: Abweichung }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [klasse, setKlasse] = useState<AbweichungsKlasse | "">(a.klasse ?? "");
  const [ursache, setUrsache] = useState(a.ursache);
  const [massnahme, setMassnahme] = useState(a.massnahme);
  const uebernehmen = async (neu: Abweichung) => {
    queryClient.setQueryData(["abweichung", a.id], neu);
    await queryClient.invalidateQueries({ queryKey: ["abweichungen"] });
    // Ein Abschluss kann die Freigabe einer Charge möglich machen.
    await queryClient.invalidateQueries({ queryKey: ["chargen"] });
    await queryClient.invalidateQueries({ queryKey: ["charge"] });
  };
  const speichern = useMutation({
    mutationFn: () =>
      api.patch<Abweichung>(
        `${ABWEICHUNGEN_URL}/${a.id}`,
        { ...(klasse ? { klasse } : {}), ursache, massnahme },
        a.version,
      ),
    onSuccess: uebernehmen,
  });
  const abschliessen = useMutation({
    mutationFn: () =>
      api.post<Abweichung>(
        `${ABWEICHUNGEN_URL}/${a.id}/abschluss`,
        { klasse, ursache, massnahme },
        a.version,
      ),
    onSuccess: uebernehmen,
  });
  const vollstaendig = Boolean(klasse && ursache.trim() && massnahme.trim());
  const laeuft = speichern.isPending || abschliessen.isPending;

  return (
    <form
      className="flex flex-col gap-3 rounded-lg border border-slate-200 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        speichern.mutate();
      }}
    >
      <Field label={t("qm.abw.klasse")}>
        <select
          className={inputClass}
          value={klasse}
          onChange={(e) => setKlasse(e.target.value as AbweichungsKlasse | "")}
        >
          <option value="">{t("common.bitteWaehlen")}</option>
          {KLASSEN.map((k) => (
            <option key={k} value={k}>
              {t(`qm.abw.klassen.${k}`)}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("qm.abw.ursache")}>
        <textarea
          rows={3}
          className={inputClass}
          value={ursache}
          onChange={(e) => setUrsache(e.target.value)}
        />
      </Field>
      <Field label={t("qm.abw.massnahme")}>
        <textarea
          rows={3}
          className={inputClass}
          value={massnahme}
          onChange={(e) => setMassnahme(e.target.value)}
        />
      </Field>
      <p className="text-xs text-slate-500">{t("qm.abw.abschlussHinweis")}</p>
      <ErrorBanner error={speichern.error ?? abschliessen.error} />
      <div className="flex justify-end gap-2">
        <Button type="submit" disabled={laeuft}>
          {t("qm.abw.speichern")}
        </Button>
        <Button
          variant="ok"
          disabled={!vollstaendig || laeuft}
          onClick={() => abschliessen.mutate()}
        >
          {t("qm.abw.abschliessen")}
        </Button>
      </div>
    </form>
  );
}
