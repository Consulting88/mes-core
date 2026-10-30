// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Auftrag, AuftragStatus, ErpInfo, Page } from "../api/types";
import { useCan } from "../auth/me";
import { Badge, Button, Card, Empty, ErrorBanner, Field, inputClass } from "../components/ui";
import { formatMenge, formatTermin, STATUS_TONE } from "./format";
import { ImportDialog, type ImportQuelle } from "./ImportDialog";
import { ImportHistorie } from "./ImportHistorie";

const URL = "/api/v1/auftraege";
const PAGE_SIZE = 25;

const STATUS: AuftragStatus[] = [
  "angelegt",
  "freigegeben",
  "laufend",
  "unterbrochen",
  "beendet",
  "abgebrochen",
];

export function AuftraegePage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const canPlan = useCan("auftrag.planen");
  const canImport = useCan("auftrag.importieren");
  const [status, setStatus] = useState<AuftragStatus | "">("");
  const [suche, setSuche] = useState("");
  const [offset, setOffset] = useState(0);
  const [importQuelle, setImportQuelle] = useState<ImportQuelle | null>(null);

  const list = useQuery({
    queryKey: ["auftraege", { status, suche, offset }],
    queryFn: () => api.get<Page<Auftrag>>(URL, { status, suche, limit: PAGE_SIZE, offset }),
    placeholderData: keepPreviousData,
  });
  const erp = useQuery({
    queryKey: ["auftraege", "erp"],
    queryFn: () => api.get<ErpInfo>(`${URL}/erp`),
    enabled: canImport,
  });

  const wechsel = useMutation({
    mutationFn: ({ auftrag, ziel }: { auftrag: Auftrag; ziel: "freigeben" | "abbrechen" }) =>
      api.post<Auftrag>(`${URL}/${auftrag.id}/${ziel}`, undefined, auftrag.version),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["auftraege"] }),
  });

  const locale = i18n.language;
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("auftraege.title")}</h1>

      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("stammdaten.suche")}>
          <input
            className={`${inputClass} w-64`}
            value={suche}
            placeholder={t("auftraege.suchePlatzhalter")}
            onChange={(e) => {
              setSuche(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
        <Field label={t("stammdaten.status")}>
          <select
            className={inputClass}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as AuftragStatus | "");
              setOffset(0);
            }}
          >
            <option value="">{t("auftraege.alle")}</option>
            {STATUS.map((s) => (
              <option key={s} value={s}>
                {t(`auftraege.status.${s}`)}
              </option>
            ))}
          </select>
        </Field>
        {canImport && (
          <span className="ml-auto flex gap-2">
            {erp.data?.name && (
              <Button onClick={() => setImportQuelle({ art: "erp", name: erp.data.name ?? "" })}>
                {t("auftraege.erpAbruf", { name: erp.data.name })}
              </Button>
            )}
            <Button variant="primary" onClick={() => setImportQuelle({ art: "csv" })}>
              {t("auftraege.csvImport")}
            </Button>
          </span>
        )}
      </div>

      <ErrorBanner
        error={list.error ?? wechsel.error}
        onReload={() => queryClient.invalidateQueries({ queryKey: ["auftraege"] })}
      />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("auftraege.erpNr")}</th>
              <th className="px-4 py-3">{t("stammdaten.rezepturen.material")}</th>
              <th className="px-4 py-3 text-right">{t("auftraege.menge")}</th>
              <th className="px-4 py-3">{t("auftraege.termin")}</th>
              <th className="px-4 py-3">{t("auftraege.linie")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((a) => (
              <tr key={a.id} className="border-b border-slate-100 last:border-0">
                <td className="px-4 py-3 font-mono font-semibold">{a.erp_nr}</td>
                <td className="px-4 py-3">
                  <span className="block">{a.material_bezeichnung}</span>
                  <span className="block text-xs text-slate-500">
                    {a.material_nummer} ·{" "}
                    {t("stammdaten.rezepturen.version", { nr: a.rezeptur_version_nr })}
                  </span>
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {formatMenge(a.sollmenge, locale)} {a.einheit}
                </td>
                <td className="px-4 py-3">{formatTermin(a.termin, locale)}</td>
                <td className="px-4 py-3 font-mono text-xs">{a.linie ?? "–"}</td>
                <td className="px-4 py-3">
                  <Badge tone={STATUS_TONE[a.status]}>{t(`auftraege.status.${a.status}`)}</Badge>
                </td>
                <td className="px-4 py-3 text-right">
                  {canPlan && (
                    <span className="flex justify-end gap-2">
                      {a.status === "angelegt" && (
                        <Button
                          variant="ok"
                          disabled={wechsel.isPending}
                          onClick={() => wechsel.mutate({ auftrag: a, ziel: "freigeben" })}
                        >
                          {t("auftraege.freigeben")}
                        </Button>
                      )}
                      {["angelegt", "freigegeben", "laufend", "unterbrochen"].includes(
                        a.status,
                      ) && (
                        <Button
                          variant="danger"
                          disabled={wechsel.isPending}
                          onClick={() => {
                            if (window.confirm(t("auftraege.abbrechenFrage", { nr: a.erp_nr }))) {
                              wechsel.mutate({ auftrag: a, ziel: "abbrechen" });
                            }
                          }}
                        >
                          {t("auftraege.abbrechen")}
                        </Button>
                      )}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("auftraege.leer")}</Empty>}
      </Card>

      {list.data && list.data.total > PAGE_SIZE && (
        <div className="flex items-center justify-end gap-3 text-sm">
          <span className="text-slate-600">
            {t("stammdaten.seite", {
              von: offset + 1,
              bis: Math.min(offset + PAGE_SIZE, list.data.total),
              gesamt: list.data.total,
            })}
          </span>
          <Button disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>
            ←
          </Button>
          <Button
            disabled={offset + PAGE_SIZE >= list.data.total}
            onClick={() => setOffset(offset + PAGE_SIZE)}
          >
            →
          </Button>
        </div>
      )}

      {canPlan && <ImportHistorie />}

      {importQuelle && <ImportDialog quelle={importQuelle} onClose={() => setImportQuelle(null)} />}
    </section>
  );
}
