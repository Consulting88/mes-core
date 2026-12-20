// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Page, Rezeptur, RezepturSummary } from "../api/types";
import { useCan } from "../auth/me";
import { Badge, Button, Card, Empty, ErrorBanner, Field, inputClass } from "../components/ui";
import { RezepturEditor } from "./RezepturEditor";
import { STATUS_TONE, useMaterialOptions } from "./shared";

const URL = "/api/v1/rezepturen";

export function RezepturenTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canEdit = useCan("stammdaten.pflegen");
  const [selected, setSelected] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["rezepturen"],
    queryFn: () => api.get<Page<RezepturSummary>>(URL, { limit: 200 }),
  });

  const grouped = useMemo(() => {
    const groups = new Map<string, RezepturSummary[]>();
    for (const r of list.data?.items ?? []) {
      const key = `${r.material_nummer} · ${r.material_bezeichnung}`;
      groups.set(key, [...(groups.get(key) ?? []), r]);
    }
    return [...groups.entries()];
  }, [list.data]);

  return (
    <div className="grid grid-cols-[320px_1fr] gap-4">
      <div className="flex flex-col gap-4">
        {canEdit && <NeueRezeptur onCreated={setSelected} />}
        <ErrorBanner error={list.error} />
        <Card className="flex flex-col gap-3 p-3">
          {grouped.length === 0 && !list.isPending && (
            <Empty>{t("stammdaten.rezepturen.leer")}</Empty>
          )}
          {grouped.map(([material, versions]) => (
            <div key={material}>
              <p className="px-2 pb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {material}
              </p>
              {versions.map((r) => (
                <button
                  type="button"
                  key={r.id}
                  onClick={() => setSelected(r.id)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm ${
                    selected === r.id
                      ? "bg-blue-50 outline-solid outline-2 outline-blue-600"
                      : "hover:bg-slate-50"
                  }`}
                >
                  <span>
                    <span className="block font-semibold">
                      {t("stammdaten.rezepturen.version", { nr: r.version_nr })}
                    </span>
                    <span className="block text-xs text-slate-500">{r.bezeichnung}</span>
                  </span>
                  <Badge tone={STATUS_TONE[r.status]}>
                    {t(`stammdaten.rezepturen.status.${r.status}`)}
                  </Badge>
                </button>
              ))}
            </div>
          ))}
        </Card>
      </div>
      <div>
        {selected ? (
          <RezepturEditor key={selected} id={selected} onSelect={setSelected} />
        ) : (
          <Card>
            <Empty>{t("stammdaten.rezepturen.auswaehlen")}</Empty>
          </Card>
        )}
      </div>
    </div>
  );
}

function NeueRezeptur({ onCreated }: { onCreated: (id: string) => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const materials = useMaterialOptions();
  const [materialId, setMaterialId] = useState("");
  const [bezeichnung, setBezeichnung] = useState("");

  const create = useMutation({
    mutationFn: () => api.post<Rezeptur>(URL, { material_id: materialId, bezeichnung }),
    onSuccess: async (rezeptur) => {
      await queryClient.invalidateQueries({ queryKey: ["rezepturen"] });
      setBezeichnung("");
      onCreated(rezeptur.id);
    },
  });

  return (
    <Card className="flex flex-col gap-3 p-4">
      <h2 className="text-sm font-bold">{t("stammdaten.rezepturen.neu")}</h2>
      <Field label={t("stammdaten.rezepturen.material")}>
        <select
          className={inputClass}
          value={materialId}
          onChange={(e) => setMaterialId(e.target.value)}
        >
          <option value="">{t("common.bitteWaehlen")}</option>
          {materials.data?.map((m) => (
            <option key={m.id} value={m.id}>
              {m.nummer} · {m.bezeichnung}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("stammdaten.bezeichnung")}>
        <input
          className={inputClass}
          value={bezeichnung}
          onChange={(e) => setBezeichnung(e.target.value)}
        />
      </Field>
      <ErrorBanner error={create.error} />
      <Button
        variant="primary"
        disabled={!materialId || !bezeichnung.trim() || create.isPending}
        onClick={() => create.mutate()}
      >
        {t("stammdaten.rezepturen.anlegen")}
      </Button>
    </Card>
  );
}
