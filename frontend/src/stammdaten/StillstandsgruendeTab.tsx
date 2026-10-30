// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, useApi } from "../api/client";
import type { Stillstandsgrund } from "../api/types";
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

const URL = "/api/v1/stillstandsgruende";

type Editing = { mode: "new" } | { mode: "edit"; grund: Stillstandsgrund };

export function StillstandsgruendeTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canEdit = useCan("stammdaten.pflegen");
  const [editing, setEditing] = useState<Editing | null>(null);
  const list = useQuery({
    queryKey: ["stillstandsgruende"],
    queryFn: () => api.get<Stillstandsgrund[]>(URL),
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <p className="text-sm text-slate-600">{t("stillstand.hinweis")}</p>
        {canEdit && (
          <Button variant="primary" className="ml-auto" onClick={() => setEditing({ mode: "new" })}>
            {t("stillstand.neu")}
          </Button>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("stillstand.code")}</th>
              <th className="px-4 py-3">{t("stammdaten.bezeichnung")}</th>
              <th className="px-4 py-3">{t("stillstand.art")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {list.data?.map((g) => (
              <tr key={g.id} className="border-b border-slate-100 last:border-0">
                <td className="px-4 py-3 font-mono font-semibold">{g.code}</td>
                <td className="px-4 py-3">{g.bezeichnung}</td>
                <td className="px-4 py-3">
                  <Badge tone={g.geplant ? "info" : "warn"}>
                    {g.geplant ? t("stillstand.geplant") : t("stillstand.ungeplant")}
                  </Badge>
                </td>
                <td className="px-4 py-3">
                  <Badge tone={g.aktiv ? "ok" : "gray"}>
                    {g.aktiv ? t("stammdaten.aktiv") : t("stammdaten.inaktiv")}
                  </Badge>
                </td>
                <td className="px-4 py-3 text-right">
                  {canEdit && (
                    <Button onClick={() => setEditing({ mode: "edit", grund: g })}>
                      {t("common.bearbeiten")}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.length === 0 && <Empty>{t("stammdaten.keineTreffer")}</Empty>}
      </Card>
      {editing && <GrundForm editing={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function GrundForm({ editing, onClose }: { editing: Editing; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const grund = editing.mode === "edit" ? editing.grund : null;
  const [code, setCode] = useState(grund?.code ?? "");
  const [bezeichnung, setBezeichnung] = useState(grund?.bezeichnung ?? "");
  const [geplant, setGeplant] = useState(grund?.geplant ?? false);
  const [aktiv, setAktiv] = useState(grund?.aktiv ?? true);

  const save = useMutation({
    mutationFn: () =>
      grund
        ? api.patch<Stillstandsgrund>(
            `${URL}/${grund.id}`,
            { bezeichnung, geplant, aktiv },
            grund.version,
          )
        : api.post<Stillstandsgrund>(URL, { code, bezeichnung, geplant }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["stillstandsgruende"] });
      onClose();
    },
  });
  const codeFehler =
    save.error instanceof ApiError
      ? save.error.errors.find((e) => e.feld === "code")?.meldung
      : undefined;

  return (
    <SidePanel title={grund ? t("stillstand.bearbeiten") : t("stillstand.neu")} onClose={onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label={t("stillstand.code")} hint={t("stillstand.codeHinweis")} error={codeFehler}>
          <input
            className={`${inputClass} font-mono`}
            disabled={Boolean(grund)}
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
          />
        </Field>
        <Field label={t("stammdaten.bezeichnung")}>
          <input
            className={inputClass}
            value={bezeichnung}
            onChange={(e) => setBezeichnung(e.target.value)}
          />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={geplant} onChange={(e) => setGeplant(e.target.checked)} />
          {t("stillstand.geplantFrage")}
        </label>
        {grund && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={aktiv} onChange={(e) => setAktiv(e.target.checked)} />
            {t("stammdaten.aktiv")}
          </label>
        )}
        <ErrorBanner
          error={codeFehler ? null : save.error}
          onReload={async () => {
            await queryClient.invalidateQueries({ queryKey: ["stillstandsgruende"] });
            onClose();
          }}
        />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.abbrechen")}</Button>
          <Button
            type="submit"
            variant="primary"
            disabled={!code.trim() || !bezeichnung.trim() || save.isPending}
          >
            {t("common.speichern")}
          </Button>
        </div>
      </form>
    </SidePanel>
  );
}
