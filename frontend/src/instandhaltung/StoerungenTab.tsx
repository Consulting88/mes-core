// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Page, Stoermeldung, StoerungStatus } from "../api/types";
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
import { STOERMELDUNGEN_URL, STOERUNG_TONE, zeitpunkt } from "./format";
import { StoerungMelden } from "./StoerungMelden";
import { useOrte } from "./useOrte";

const LIMIT = 50;

export function StoerungStatusBadge({ status }: { status: StoerungStatus }) {
  const { t } = useTranslation();
  return <Badge tone={STOERUNG_TONE[status]}>{t(`ih.stoerung.status.${status}`)}</Badge>;
}

function StillstandText({ m }: { m: Stoermeldung }) {
  const { t, i18n } = useTranslation();
  if (!m.stillstand_beginn) return null;
  const grund = m.stillstand_grund ?? "–";
  return (
    <>
      {m.stillstand_ende
        ? t("ih.stoerung.stillstandVorbei", {
            grund,
            von: zeitpunkt(m.stillstand_beginn, i18n.language),
            bis: zeitpunkt(m.stillstand_ende, i18n.language),
          })
        : t("ih.stoerung.stillstand", {
            grund,
            zeit: zeitpunkt(m.stillstand_beginn, i18n.language),
          })}
    </>
  );
}

/** Störmeldungen: offene zuerst im Blick, Annahme und Behebung durch die Instandhaltung. */
export function StoerungenTab() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const orte = useOrte();
  const darfMelden = useCan("stoerung.melden");
  const [nurOffen, setNurOffen] = useState(true);
  const [offset, setOffset] = useState(0);
  const [gewaehlt, setGewaehlt] = useState<string | null>(null);
  const [melden, setMelden] = useState(false);
  const liste = useQuery({
    queryKey: ["stoermeldungen", { nurOffen, offset }],
    queryFn: () =>
      api.get<Page<Stoermeldung>>(STOERMELDUNGEN_URL, {
        offen: nurOffen || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">{t("ih.stoerung.hinweis")}</p>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("ih.stoerung.statusSpalte")}>
          <select
            className={inputClass}
            value={nurOffen ? "offen" : ""}
            onChange={(e) => {
              setNurOffen(e.target.value === "offen");
              setOffset(0);
            }}
          >
            <option value="offen">{t("ih.stoerung.filterOffen")}</option>
            <option value="">{t("ih.stoerung.filterAlle")}</option>
          </select>
        </Field>
        {darfMelden && (
          <Button variant="danger" className="ml-auto" onClick={() => setMelden(true)}>
            {t("ih.stoerung.melden")}
          </Button>
        )}
      </div>
      <ErrorBanner error={liste.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("ih.stoerung.nummer")}</th>
              <th className="px-4 py-3">{t("ih.stoerung.stoerung")}</th>
              <th className="px-4 py-3">{t("ih.stoerung.ort")}</th>
              <th className="px-4 py-3">{t("ih.stoerung.statusSpalte")}</th>
            </tr>
          </thead>
          <tbody>
            {liste.data?.items.map((m) => (
              <tr key={m.id} className="border-b border-slate-100 align-top last:border-0">
                <td className="px-4 py-3">
                  <button
                    type="button"
                    className="font-mono font-semibold text-blue-700 hover:underline"
                    onClick={() => setGewaehlt(m.id)}
                  >
                    {m.nummer}
                  </button>
                  <span className="block text-xs text-slate-500 tabular-nums">
                    {zeitpunkt(m.erstellt_am, i18n.language)}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className="font-semibold">{m.titel}</span>
                  <span className="block text-xs text-slate-500">
                    {m.gemeldet_von}
                    {m.erp_nr && ` · ${t("ih.stoerung.auftrag", { nr: m.erp_nr })}`}
                  </span>
                  <span className="block text-xs text-amber-800">
                    <StillstandText m={m} />
                  </span>
                </td>
                <td className="px-4 py-3">
                  {m.equipment}
                  <span className="block font-mono text-xs text-slate-500">{m.uns_pfad}</span>
                </td>
                <td className="px-4 py-3">
                  <StoerungStatusBadge status={m.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {liste.data?.items.length === 0 && <Empty>{t("ih.stoerung.keine")}</Empty>}
      </Card>
      {liste.data && liste.data.total > LIMIT && (
        <div className="flex items-center gap-3 text-sm">
          <Button disabled={offset === 0} onClick={() => setOffset(offset - LIMIT)}>
            ←
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + LIMIT, liste.data.total)} / {liste.data.total}
          </span>
          <Button
            disabled={offset + LIMIT >= liste.data.total}
            onClick={() => setOffset(offset + LIMIT)}
          >
            →
          </Button>
        </div>
      )}
      {gewaehlt && <StoerungDetail id={gewaehlt} onClose={() => setGewaehlt(null)} />}
      {melden && orte.data && (
        <SidePanel title={t("ih.stoerung.melden")} onClose={() => setMelden(false)}>
          <StoerungMelden
            orte={orte.data}
            onGemeldet={(m) => {
              setMelden(false);
              void queryClient.invalidateQueries({ queryKey: ["stoermeldungen"] });
              setGewaehlt(m.id);
            }}
            onAbbrechen={() => setMelden(false)}
          />
        </SidePanel>
      )}
    </div>
  );
}

function StoerungDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const darf = useCan("stoerung.bearbeiten");
  const [massnahme, setMassnahme] = useState("");
  const query = useQuery({
    queryKey: ["stoermeldung", id],
    queryFn: () => api.get<Stoermeldung>(`${STOERMELDUNGEN_URL}/${id}`),
  });
  const m = query.data;
  const uebernehmen = async (neu: Stoermeldung) => {
    queryClient.setQueryData(["stoermeldung", id], neu);
    await queryClient.invalidateQueries({ queryKey: ["stoermeldungen"] });
  };
  const annehmen = useMutation({
    mutationFn: () =>
      api.post<Stoermeldung>(`${STOERMELDUNGEN_URL}/${id}/annahme`, undefined, m?.version),
    onSuccess: uebernehmen,
  });
  const beheben = useMutation({
    mutationFn: () =>
      api.post<Stoermeldung>(`${STOERMELDUNGEN_URL}/${id}/behebung`, { massnahme }, m?.version),
    onSuccess: uebernehmen,
  });
  const laeuft = annehmen.isPending || beheben.isPending;

  return (
    <SidePanel
      title={m ? t("ih.stoerung.detailTitel", { nummer: m.nummer }) : "…"}
      onClose={onClose}
    >
      <ErrorBanner error={query.error} />
      {m && (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <StoerungStatusBadge status={m.status} />
            <span className="text-sm">{m.equipment}</span>
          </div>
          <div>
            <h3 className="font-semibold">{m.titel}</h3>
            {m.beschreibung && (
              <p className="mt-1 whitespace-pre-line text-sm text-slate-700">{m.beschreibung}</p>
            )}
            <p className="mt-1 text-sm text-amber-800">
              <StillstandText m={m} />
            </p>
            {m.erp_nr && (
              <p className="text-sm text-slate-600">{t("ih.stoerung.auftrag", { nr: m.erp_nr })}</p>
            )}
          </div>
          <p className="text-xs text-slate-500">
            {t("ih.stoerung.gemeldetVon", {
              benutzer: m.gemeldet_von,
              zeit: zeitpunkt(m.erstellt_am, i18n.language),
            })}
            {m.angenommen_von && m.angenommen_am && (
              <span className="block">
                {t("ih.stoerung.angenommenVon", {
                  benutzer: m.angenommen_von,
                  zeit: zeitpunkt(m.angenommen_am, i18n.language),
                })}
              </span>
            )}
            {m.behoben_von && m.behoben_am && (
              <span className="block">
                {t("ih.stoerung.behobenVon", {
                  benutzer: m.behoben_von,
                  zeit: zeitpunkt(m.behoben_am, i18n.language),
                })}
              </span>
            )}
          </p>
          {m.status === "behoben" ? (
            <div className="text-sm">
              <h4 className="font-medium text-slate-700">{t("ih.stoerung.massnahme")}</h4>
              <p className="whitespace-pre-line">{m.massnahme}</p>
            </div>
          ) : (
            darf && (
              <div className="flex flex-col gap-3 rounded-lg border border-slate-200 p-3">
                {m.status === "offen" && (
                  <div>
                    <Button disabled={laeuft} onClick={() => annehmen.mutate()}>
                      {t("ih.stoerung.annehmen")}
                    </Button>
                  </div>
                )}
                <Field label={t("ih.stoerung.massnahme")} hint={t("ih.stoerung.massnahmeHinweis")}>
                  <textarea
                    rows={3}
                    className={inputClass}
                    value={massnahme}
                    onChange={(e) => setMassnahme(e.target.value)}
                  />
                </Field>
                <ErrorBanner error={annehmen.error ?? beheben.error} />
                <div className="flex justify-end">
                  <Button
                    variant="ok"
                    disabled={!massnahme.trim() || laeuft}
                    onClick={() => beheben.mutate()}
                  >
                    {t("ih.stoerung.beheben")}
                  </Button>
                </div>
              </div>
            )
          )}
        </div>
      )}
    </SidePanel>
  );
}
