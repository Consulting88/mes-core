// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Page, PruefAnlass, Pruefung } from "../api/types";
import { Button, Card, Empty, ErrorBanner, Field, inputClass } from "../components/ui";
import { ErgebnisBadge, PruefungDetails } from "./PruefstandAnzeige";

const LIMIT = 50;

/** Alle erfassten Prüfungen, neueste zuerst; Filter auf Anlass und n. i. O. */
export function PruefungenTab() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [anlass, setAnlass] = useState<PruefAnlass | "">("");
  const [nurNio, setNurNio] = useState(false);
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["pruefungen", { anlass, nurNio, offset }],
    queryFn: () =>
      api.get<Page<Pruefung>>("/api/v1/pruefungen", {
        anlass: anlass || undefined,
        nur_nio: nurNio || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("qm.anlass")}>
          <select
            className={inputClass}
            value={anlass}
            onChange={(e) => {
              setAnlass(e.target.value as PruefAnlass | "");
              setOffset(0);
            }}
          >
            <option value="">{t("auftraege.alle")}</option>
            <option value="wareneingang">{t("qm.anlaesse.wareneingang")}</option>
            <option value="fertigung">{t("qm.anlaesse.fertigung")}</option>
          </select>
        </Field>
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input
            type="checkbox"
            checked={nurNio}
            onChange={(e) => {
              setNurNio(e.target.checked);
              setOffset(0);
            }}
          />
          {t("qm.nurNio")}
        </label>
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("qm.zeitpunkt")}</th>
              <th className="px-4 py-3">{t("qm.material")}</th>
              <th className="px-4 py-3">{t("qm.bezug")}</th>
              <th className="px-4 py-3">{t("qm.ergebnis")}</th>
              <th className="px-4 py-3">{t("qm.merkmale")}</th>
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((p) => (
              <tr key={p.id} className="border-b border-slate-100 align-top last:border-0">
                <td className="px-4 py-3 tabular-nums">
                  {new Date(p.zeitpunkt).toLocaleString(i18n.language, {
                    dateStyle: "short",
                    timeStyle: "short",
                  })}
                  <span className="block text-xs text-slate-500">{p.benutzer}</span>
                </td>
                <td className="px-4 py-3">
                  <span className="font-mono font-semibold">{p.material_nummer}</span>{" "}
                  {p.material_bezeichnung}
                </td>
                <td className="px-4 py-3">
                  {t(`qm.anlaesse.${p.anlass}`)}
                  <span className="block text-xs text-slate-500">
                    {p.erp_nr ? t("chargen.ausAuftrag", { nr: p.erp_nr }) : null}
                    {p.erp_nr && p.chargennr ? " · " : null}
                    {p.chargennr && <span className="font-mono">{p.chargennr}</span>}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <ErgebnisBadge io={p.io} />
                </td>
                <td className="px-4 py-3">
                  <PruefungDetails pruefung={p} />
                  {p.kommentar && <p className="mt-1 italic text-slate-700">{p.kommentar}</p>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("qm.keinePruefungen")}</Empty>}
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
    </div>
  );
}
