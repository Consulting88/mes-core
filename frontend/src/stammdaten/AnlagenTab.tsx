// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";

import { useApi } from "../api/client";
import { applyFieldErrors } from "../api/forms";
import type { Equipment, EquipmentType } from "../api/types";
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
import { AnlagenImport } from "./AnlagenImport";
import { EdgeStatusLeiste, LiveWertePanel } from "./LiveWerte";

const URL = "/api/v1/equipment";

/** Spiegelt PARENT_TYPE in app/domain/rules.py. */
const CHILD_TYPE: Record<EquipmentType, EquipmentType | null> = {
  werk: "bereich",
  bereich: "linie",
  linie: "maschine",
  maschine: null,
};

type Editing = { mode: "new"; parent: Equipment | null } | { mode: "edit"; equipment: Equipment };

interface TreeNodeData {
  equipment: Equipment;
  children: TreeNodeData[];
}

function buildTree(items: Equipment[]): TreeNodeData[] {
  const nodes = new Map(items.map((e) => [e.id, { equipment: e, children: [] as TreeNodeData[] }]));
  const roots: TreeNodeData[] = [];
  for (const node of nodes.values()) {
    const parent = node.equipment.parent_id ? nodes.get(node.equipment.parent_id) : undefined;
    (parent ? parent.children : roots).push(node);
  }
  return roots;
}

export function AnlagenTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canEdit = useCan("stammdaten.pflegen");
  const [editing, setEditing] = useState<Editing | null>(null);
  const [importOffen, setImportOffen] = useState(false);
  const [live, setLive] = useState<Equipment | null>(null);
  const list = useQuery({ queryKey: ["equipment"], queryFn: () => api.get<Equipment[]>(URL) });
  const tree = useMemo(() => buildTree(list.data ?? []), [list.data]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <p className="text-sm text-slate-600">{t("stammdaten.anlagen.hinweis")}</p>
        {canEdit && (
          <div className="ml-auto flex gap-2">
            <Button className="min-h-11" onClick={() => setImportOffen(true)}>
              {t("stammdaten.anlagen.import.oeffnen")}
            </Button>
            <Button
              variant="primary"
              className="min-h-11"
              onClick={() => setEditing({ mode: "new", parent: null })}
            >
              {t("stammdaten.anlagen.neuesWerk")}
            </Button>
          </div>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <EdgeStatusLeiste />
      <Card className="p-2">
        {tree.length === 0 && !list.isPending && <Empty>{t("stammdaten.anlagen.leer")}</Empty>}
        <ul role="tree" aria-label={t("stammdaten.tabs.anlagen")}>
          {tree.map((node) => (
            <TreeNode
              key={node.equipment.id}
              node={node}
              depth={0}
              canEdit={canEdit}
              onEdit={setEditing}
              onLive={setLive}
            />
          ))}
        </ul>
      </Card>
      {editing && <EquipmentForm editing={editing} onClose={() => setEditing(null)} />}
      {importOffen && <AnlagenImport onClose={() => setImportOffen(false)} />}
      {live && <LiveWertePanel anlage={live} onClose={() => setLive(null)} />}
    </div>
  );
}

function TreeNode({
  node,
  depth,
  canEdit,
  onEdit,
  onLive,
}: {
  node: TreeNodeData;
  depth: number;
  canEdit: boolean;
  onEdit: (editing: Editing) => void;
  onLive: (equipment: Equipment) => void;
}) {
  const { t } = useTranslation();
  const e = node.equipment;
  const childType = CHILD_TYPE[e.typ];
  return (
    <li
      role="treeitem"
      aria-label={e.bezeichnung}
      aria-expanded={node.children.length > 0 || undefined}
    >
      <div
        className={`flex items-center gap-3 rounded-lg px-3 py-2 hover:bg-slate-50 ${e.aktiv ? "" : "opacity-50"}`}
        style={{ paddingLeft: `${12 + depth * 28}px` }}
      >
        <Badge tone="info">{t(`stammdaten.anlagen.typ.${e.typ}`)}</Badge>
        <span className="font-semibold">{e.bezeichnung}</span>
        <span className="font-mono text-xs text-slate-500">{e.uns_pfad}</span>
        {!e.aktiv && <Badge>{t("stammdaten.inaktiv")}</Badge>}
        <span className="ml-auto flex gap-2">
          {(e.typ === "linie" || e.typ === "maschine") && (
            <Button onClick={() => onLive(e)}>{t("live.anzeigen")}</Button>
          )}
          {canEdit && childType && e.aktiv && (
            <Button onClick={() => onEdit({ mode: "new", parent: e })}>
              + {t(`stammdaten.anlagen.typ.${childType}`)}
            </Button>
          )}
          {canEdit && (
            <Button onClick={() => onEdit({ mode: "edit", equipment: e })}>
              {t("common.bearbeiten")}
            </Button>
          )}
        </span>
      </div>
      {node.children.length > 0 && (
        <ul role="group">
          {node.children.map((child) => (
            <TreeNode
              key={child.equipment.id}
              node={child}
              depth={depth + 1}
              canEdit={canEdit}
              onEdit={onEdit}
              onLive={onLive}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

const schema = z.object({
  kennung: z
    .string()
    .trim()
    .regex(/^[a-z0-9][a-z0-9_-]*$/, "nur a–z, 0–9, - und _"),
  bezeichnung: z.string().trim().min(1).max(255),
  aktiv: z.boolean(),
});
type FormValues = z.infer<typeof schema>;

function EquipmentForm({ editing, onClose }: { editing: Editing; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const existing = editing.mode === "edit" ? editing.equipment : null;
  const parent = editing.mode === "new" ? editing.parent : null;
  const typ: EquipmentType =
    existing?.typ ?? (parent ? (CHILD_TYPE[parent.typ] ?? "maschine") : "werk");

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: existing
      ? { kennung: existing.kennung, bezeichnung: existing.bezeichnung, aktiv: existing.aktiv }
      : { kennung: "", bezeichnung: "", aktiv: true },
  });
  const kennung = useWatch({ control: form.control, name: "kennung" });
  const pfad = existing?.uns_pfad ?? [parent?.uns_pfad, kennung || "…"].filter(Boolean).join("/");

  const save = useMutation({
    mutationFn: (values: FormValues) =>
      existing
        ? api.patch<Equipment>(
            `${URL}/${existing.id}`,
            { bezeichnung: values.bezeichnung, aktiv: values.aktiv },
            existing.version,
          )
        : api.post<Equipment>(URL, {
            parent_id: parent?.id ?? null,
            typ,
            kennung: values.kennung,
            bezeichnung: values.bezeichnung,
          }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["equipment"] });
      onClose();
    },
    onError: (error) => applyFieldErrors(error, form.setError, ["kennung", "bezeichnung"]),
  });

  const reload = async () => {
    await queryClient.invalidateQueries({ queryKey: ["equipment"] });
    onClose();
  };

  const { errors } = form.formState;
  return (
    <SidePanel
      title={
        existing
          ? t("stammdaten.anlagen.bearbeiten")
          : t("stammdaten.anlagen.anlegen", { typ: t(`stammdaten.anlagen.typ.${typ}`) })
      }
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
        <div className="rounded-lg bg-slate-50 p-3 text-sm">
          <span className="text-slate-500">{t("stammdaten.anlagen.unsPfad")}: </span>
          <span className="font-mono font-semibold">{pfad}</span>
        </div>
        <Field
          label={t("stammdaten.anlagen.kennung")}
          error={errors.kennung?.message}
          hint={t("stammdaten.anlagen.kennungHinweis")}
        >
          <input
            className={`${inputClass} font-mono`}
            disabled={Boolean(existing)}
            {...form.register("kennung")}
          />
        </Field>
        <Field label={t("stammdaten.bezeichnung")} error={errors.bezeichnung?.message}>
          <input className={inputClass} {...form.register("bezeichnung")} />
        </Field>
        {existing && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" {...form.register("aktiv")} />
            {t("stammdaten.aktiv")}
          </label>
        )}
        <ErrorBanner
          error={save.isError && Object.keys(errors).length === 0 ? save.error : null}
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
