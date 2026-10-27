// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Person } from "../api/types";
import { useCan } from "../auth/me";
import { useRuntimeConfig } from "../config";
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

const URL = "/api/v1/personal";

export function PersonalTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canManage = useCan("benutzer.verwalten");
  const keycloakUsersUrl = useRuntimeConfig()?.keycloakUsersUrl;
  const [editing, setEditing] = useState<Person | null>(null);
  const list = useQuery({ queryKey: ["personal"], queryFn: () => api.get<Person[]>(URL) });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3 text-sm text-slate-600">
        <p>{t("stammdaten.personal.hinweis")}</p>
        {canManage && keycloakUsersUrl && (
          <a
            className="ml-auto font-semibold text-blue-700 hover:underline"
            href={keycloakUsersUrl}
            target="_blank"
            rel="noreferrer"
          >
            {t("stammdaten.personal.keycloak")} ↗
          </a>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("stammdaten.personal.name")}</th>
              <th className="px-4 py-3">{t("stammdaten.personal.rollen")}</th>
              <th className="px-4 py-3">{t("stammdaten.personal.qualifikationen")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {list.data?.map((p) => (
              <tr key={p.id} className="border-b border-slate-100 last:border-0">
                <td className="px-4 py-3 font-semibold">{p.name}</td>
                <td className="px-4 py-3">
                  <span className="flex flex-wrap gap-1">
                    {p.rollen.map((r) => (
                      <Badge key={r} tone="info">
                        {t(`roles.${r}`)}
                      </Badge>
                    ))}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className="flex flex-wrap gap-1">
                    {p.qualifikationen.map((q) => (
                      <Badge key={q}>{q}</Badge>
                    ))}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <Badge tone={p.aktiv ? "ok" : "gray"}>
                    {p.aktiv ? t("stammdaten.aktiv") : t("stammdaten.inaktiv")}
                  </Badge>
                </td>
                <td className="px-4 py-3 text-right">
                  {canManage && (
                    <Button onClick={() => setEditing(p)}>{t("common.bearbeiten")}</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.length === 0 && <Empty>{t("stammdaten.personal.leer")}</Empty>}
      </Card>
      {editing && <PersonForm person={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function PersonForm({ person, onClose }: { person: Person; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [qualifikationen, setQualifikationen] = useState(person.qualifikationen.join(", "));
  const [aktiv, setAktiv] = useState(person.aktiv);

  const save = useMutation({
    mutationFn: () =>
      api.patch<Person>(
        `${URL}/${person.id}`,
        {
          qualifikationen: qualifikationen
            .split(",")
            .map((q) => q.trim())
            .filter(Boolean),
          aktiv,
        },
        person.version,
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["personal"] });
      onClose();
    },
  });

  return (
    <SidePanel title={person.name} onClose={onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field
          label={t("stammdaten.personal.qualifikationen")}
          hint={t("stammdaten.personal.kommagetrennt")}
        >
          <input
            className={inputClass}
            value={qualifikationen}
            onChange={(e) => setQualifikationen(e.target.value)}
          />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={aktiv} onChange={(e) => setAktiv(e.target.checked)} />
          {t("stammdaten.aktiv")}
        </label>
        <ErrorBanner
          error={save.error}
          onReload={async () => {
            await queryClient.invalidateQueries({ queryKey: ["personal"] });
            onClose();
          }}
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
