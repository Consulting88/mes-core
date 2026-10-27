// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { useApi } from "../api/client";
import { applyFieldErrors } from "../api/forms";
import type { Material, Page } from "../api/types";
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

const PAGE_SIZE = 25;
const URL = "/api/v1/materialien";

const schema = z.object({
  nummer: z.string().trim().min(1).max(64),
  bezeichnung: z.string().trim().min(1).max(255),
  einheit: z.string().trim().min(1).max(16),
  chargenpflichtig: z.boolean(),
  aktiv: z.boolean(),
});
type FormValues = z.infer<typeof schema>;
const FIELDS = ["nummer", "bezeichnung", "einheit", "chargenpflichtig", "aktiv"] as const;

type Editing = { mode: "new" } | { mode: "edit"; material: Material };

export function MaterialienTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canEdit = useCan("stammdaten.pflegen");
  const [suche, setSuche] = useState("");
  const [nurAktive, setNurAktive] = useState(true);
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<Editing | null>(null);

  const list = useQuery({
    queryKey: ["materialien", { suche, nurAktive, offset }],
    queryFn: () =>
      api.get<Page<Material>>(URL, {
        suche,
        aktiv: nurAktive ? true : undefined,
        limit: PAGE_SIZE,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("stammdaten.suche")}>
          <input
            className={`${inputClass} w-72`}
            value={suche}
            placeholder={t("stammdaten.materialien.suchePlatzhalter")}
            onChange={(e) => {
              setSuche(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input
            type="checkbox"
            checked={nurAktive}
            onChange={(e) => {
              setNurAktive(e.target.checked);
              setOffset(0);
            }}
          />
          {t("stammdaten.nurAktive")}
        </label>
        {canEdit && (
          <Button variant="primary" className="ml-auto" onClick={() => setEditing({ mode: "new" })}>
            {t("stammdaten.materialien.neu")}
          </Button>
        )}
      </div>

      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("stammdaten.materialien.nummer")}</th>
              <th className="px-4 py-3">{t("stammdaten.bezeichnung")}</th>
              <th className="px-4 py-3">{t("stammdaten.materialien.einheit")}</th>
              <th className="px-4 py-3">{t("stammdaten.materialien.charge")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((m) => (
              <tr key={m.id} className="border-b border-slate-100 last:border-0">
                <td className="px-4 py-3 font-mono font-semibold">{m.nummer}</td>
                <td className="px-4 py-3">{m.bezeichnung}</td>
                <td className="px-4 py-3">{m.einheit}</td>
                <td className="px-4 py-3">
                  {m.chargenpflichtig ? t("common.ja") : t("common.nein")}
                </td>
                <td className="px-4 py-3">
                  <Badge tone={m.aktiv ? "ok" : "gray"}>
                    {m.aktiv ? t("stammdaten.aktiv") : t("stammdaten.inaktiv")}
                  </Badge>
                </td>
                <td className="px-4 py-3 text-right">
                  {canEdit && (
                    <Button onClick={() => setEditing({ mode: "edit", material: m })}>
                      {t("common.bearbeiten")}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("stammdaten.keineTreffer")}</Empty>}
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

      {editing && <MaterialForm editing={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function MaterialForm({ editing, onClose }: { editing: Editing; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const material = editing.mode === "edit" ? editing.material : null;

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: material
      ? { ...material }
      : { nummer: "", bezeichnung: "", einheit: "kg", chargenpflichtig: false, aktiv: true },
  });

  const save = useMutation({
    mutationFn: (values: FormValues) =>
      material
        ? api.patch<Material>(
            `${URL}/${material.id}`,
            {
              bezeichnung: values.bezeichnung,
              einheit: values.einheit,
              chargenpflichtig: values.chargenpflichtig,
              aktiv: values.aktiv,
            },
            material.version,
          )
        : api.post<Material>(URL, {
            nummer: values.nummer,
            bezeichnung: values.bezeichnung,
            einheit: values.einheit,
            chargenpflichtig: values.chargenpflichtig,
          }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["materialien"] });
      onClose();
    },
    onError: (error) => applyFieldErrors(error, form.setError, FIELDS),
  });

  const reload = async () => {
    await queryClient.invalidateQueries({ queryKey: ["materialien"] });
    onClose();
  };

  const { errors } = form.formState;
  const hasFieldErrors = Object.keys(errors).length > 0;
  return (
    <SidePanel
      title={material ? t("stammdaten.materialien.bearbeiten") : t("stammdaten.materialien.neu")}
      onClose={onClose}
    >
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) =>
          void form.handleSubmit((values) => {
            save.mutate(values);
          })(event)
        }
      >
        <Field
          label={t("stammdaten.materialien.nummer")}
          error={errors.nummer?.message}
          hint={material ? t("stammdaten.materialien.nummerFest") : undefined}
        >
          <input className={inputClass} disabled={Boolean(material)} {...form.register("nummer")} />
        </Field>
        <Field label={t("stammdaten.bezeichnung")} error={errors.bezeichnung?.message}>
          <input className={inputClass} {...form.register("bezeichnung")} />
        </Field>
        <Field label={t("stammdaten.materialien.einheit")} error={errors.einheit?.message}>
          <input className={inputClass} {...form.register("einheit")} />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" {...form.register("chargenpflichtig")} />
          {t("stammdaten.materialien.chargenpflichtig")}
        </label>
        {material && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" {...form.register("aktiv")} />
            {t("stammdaten.aktiv")}
          </label>
        )}
        <ErrorBanner
          error={save.isError && !hasFieldErrors ? save.error : null}
          onReload={reload}
        />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.abbrechen")}</Button>
          <Button type="submit" variant="primary" disabled={save.isPending}>
            {t("common.speichern")}
          </Button>
        </div>
      </form>
    </SidePanel>
  );
}
