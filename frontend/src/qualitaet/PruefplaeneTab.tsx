// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { eingabeZahl, normalizeDecimal } from "../api/forms";
import type { MerkmalArt, MerkmalEingabe, PruefAnlass, Pruefplan } from "../api/types";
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
import { useMaterialOptions } from "../stammdaten/shared";
import { PLAENE_URL, grenzenText } from "./qm";

type Editing = { mode: "new" } | { mode: "edit"; plan: Pruefplan };

export function PruefplaeneTab() {
  const { t } = useTranslation();
  const api = useApi();
  const canEdit = useCan("pruefplan.pflegen");
  const [editing, setEditing] = useState<Editing | null>(null);
  const list = useQuery({
    queryKey: ["pruefplaene"],
    queryFn: () => api.get<Pruefplan[]>(PLAENE_URL),
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-3">
        <p className="text-sm text-slate-600">{t("qm.plaeneHinweis")}</p>
        {canEdit && (
          <Button variant="primary" className="ml-auto" onClick={() => setEditing({ mode: "new" })}>
            {t("qm.planNeu")}
          </Button>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("qm.material")}</th>
              <th className="px-4 py-3">{t("qm.anlass")}</th>
              <th className="px-4 py-3">{t("stammdaten.bezeichnung")}</th>
              <th className="px-4 py-3">{t("qm.merkmale")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {list.data?.map((p) => (
              <tr key={p.id} className="border-b border-slate-100 align-top last:border-0">
                <td className="px-4 py-3">
                  <span className="font-mono font-semibold">{p.material_nummer}</span>{" "}
                  {p.material_bezeichnung}
                </td>
                <td className="px-4 py-3">
                  {t(`qm.anlaesse.${p.anlass}`)}
                  {p.intervall_menge && (
                    <span className="block text-xs text-slate-500">
                      {t("qm.alleN", { n: p.intervall_menge })}
                    </span>
                  )}
                </td>
                <td className="px-4 py-3">{p.bezeichnung}</td>
                <td className="px-4 py-3">
                  <ul className="flex flex-col gap-0.5">
                    {p.merkmale.map((m) => (
                      <li key={m.name}>
                        {m.name}: {grenzenText(m)}{" "}
                        <span className="text-xs text-slate-500">(n = {m.stichprobe})</span>
                      </li>
                    ))}
                  </ul>
                </td>
                <td className="px-4 py-3">
                  <Badge tone={p.aktiv ? "ok" : "gray"}>
                    {p.aktiv ? t("stammdaten.aktiv") : t("stammdaten.inaktiv")}
                  </Badge>
                </td>
                <td className="px-4 py-3 text-right">
                  {canEdit && (
                    <Button onClick={() => setEditing({ mode: "edit", plan: p })}>
                      {t("common.bearbeiten")}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.length === 0 && <Empty>{t("qm.keinePlaene")}</Empty>}
      </Card>
      {editing && <PlanForm editing={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

const LEERES_MERKMAL: MerkmalEingabe = {
  name: "",
  art: "quantitativ",
  einheit: "",
  sollwert: null,
  toleranz_min: null,
  toleranz_max: null,
  stichprobe: 1,
};

function zurEingabe(m: MerkmalEingabe): MerkmalEingabe {
  return {
    ...m,
    sollwert: eingabeZahl(m.sollwert ?? ""),
    toleranz_min: eingabeZahl(m.toleranz_min ?? ""),
    toleranz_max: eingabeZahl(m.toleranz_max ?? ""),
  };
}

function PlanForm({ editing, onClose }: { editing: Editing; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const materialien = useMaterialOptions();
  const plan = editing.mode === "edit" ? editing.plan : null;
  const [materialId, setMaterialId] = useState(plan?.material_id ?? "");
  const [anlass, setAnlass] = useState<PruefAnlass>(plan?.anlass ?? "wareneingang");
  const [bezeichnung, setBezeichnung] = useState(plan?.bezeichnung ?? "");
  const [intervall, setIntervall] = useState(eingabeZahl(plan?.intervall_menge ?? ""));
  const [aktiv, setAktiv] = useState(plan?.aktiv ?? true);
  const [merkmale, setMerkmale] = useState<MerkmalEingabe[]>(
    plan ? plan.merkmale.map(zurEingabe) : [{ ...LEERES_MERKMAL }],
  );

  const aendern = (i: number, feld: Partial<MerkmalEingabe>) =>
    setMerkmale((alt) => alt.map((m, j) => (j === i ? { ...m, ...feld } : m)));
  // Im Formular steht, was getippt wurde; umgerechnet wird erst beim Speichern.
  const zahl = (v?: string | number | null) =>
    typeof v === "number" ? String(v) : v?.trim() ? normalizeDecimal(v) : null;

  const save = useMutation({
    mutationFn: () => {
      const kopf = {
        bezeichnung,
        intervall_menge: anlass === "fertigung" ? zahl(intervall) : null,
        merkmale: merkmale.map((m) => ({
          ...m,
          sollwert: zahl(m.sollwert),
          toleranz_min: zahl(m.toleranz_min),
          toleranz_max: zahl(m.toleranz_max),
        })),
      };
      return plan
        ? api.patch<Pruefplan>(`${PLAENE_URL}/${plan.id}`, { ...kopf, aktiv }, plan.version)
        : api.post<Pruefplan>(PLAENE_URL, { ...kopf, material_id: materialId, anlass });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["pruefplaene"] });
      onClose();
    },
  });

  return (
    <SidePanel title={plan ? t("qm.planBearbeiten") : t("qm.planNeu")} onClose={onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label={t("qm.material")}>
          <select
            className={inputClass}
            disabled={Boolean(plan)}
            value={materialId}
            onChange={(e) => setMaterialId(e.target.value)}
          >
            <option value="">{t("common.bitteWaehlen")}</option>
            {materialien.data?.map((m) => (
              <option key={m.id} value={m.id}>
                {m.nummer} {m.bezeichnung}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("qm.anlass")}>
          <select
            className={inputClass}
            disabled={Boolean(plan)}
            value={anlass}
            onChange={(e) => setAnlass(e.target.value as PruefAnlass)}
          >
            <option value="wareneingang">{t("qm.anlaesse.wareneingang")}</option>
            <option value="fertigung">{t("qm.anlaesse.fertigung")}</option>
          </select>
        </Field>
        <Field label={t("stammdaten.bezeichnung")}>
          <input
            className={inputClass}
            value={bezeichnung}
            onChange={(e) => setBezeichnung(e.target.value)}
          />
        </Field>
        {anlass === "fertigung" && (
          <Field label={t("qm.intervall")} hint={t("qm.intervallHinweis")}>
            <input
              className={inputClass}
              inputMode="decimal"
              value={intervall}
              onChange={(e) => setIntervall(e.target.value)}
            />
          </Field>
        )}
        <fieldset className="flex flex-col gap-3">
          <legend className="text-sm font-semibold text-slate-700">{t("qm.merkmale")}</legend>
          {merkmale.map((m, i) => (
            <div
              key={i}
              className="grid grid-cols-6 gap-2 rounded-lg border border-slate-200 p-3"
              aria-label={t("qm.merkmalNr", { nr: i + 1 })}
              role="group"
            >
              <input
                className={`${inputClass} col-span-4`}
                placeholder={t("qm.merkmalName")}
                aria-label={t("qm.merkmalName")}
                value={m.name}
                onChange={(e) => aendern(i, { name: e.target.value })}
              />
              <select
                className={`${inputClass} col-span-2`}
                aria-label={t("qm.art")}
                value={m.art}
                onChange={(e) => {
                  const art = e.target.value as MerkmalArt;
                  aendern(
                    i,
                    art === "attributiv"
                      ? { art, sollwert: null, toleranz_min: null, toleranz_max: null }
                      : { art },
                  );
                }}
              >
                <option value="quantitativ">{t("qm.arten.quantitativ")}</option>
                <option value="attributiv">{t("qm.arten.attributiv")}</option>
              </select>
              {m.art === "quantitativ" &&
                (
                  [
                    ["toleranz_min", "qm.min"],
                    ["sollwert", "qm.soll"],
                    ["toleranz_max", "qm.max"],
                  ] as const
                ).map(([feld, label]) => (
                  <input
                    key={feld}
                    className={`${inputClass} col-span-1`}
                    inputMode="decimal"
                    placeholder={t(label)}
                    aria-label={t(label)}
                    value={m[feld] ?? ""}
                    onChange={(e) => aendern(i, { [feld]: e.target.value })}
                  />
                ))}
              {m.art === "quantitativ" && (
                <input
                  className={`${inputClass} col-span-1`}
                  placeholder={t("qm.einheit")}
                  aria-label={t("qm.einheit")}
                  value={m.einheit}
                  onChange={(e) => aendern(i, { einheit: e.target.value })}
                />
              )}
              <input
                className={`${inputClass} col-span-1`}
                type="number"
                min={1}
                max={50}
                title={t("qm.stichprobe")}
                aria-label={t("qm.stichprobe")}
                value={m.stichprobe}
                onChange={(e) => aendern(i, { stichprobe: Number(e.target.value) })}
              />
              <Button
                className="col-span-1"
                aria-label={t("qm.merkmalEntfernen")}
                disabled={merkmale.length === 1}
                onClick={() => setMerkmale((alt) => alt.filter((_, j) => j !== i))}
              >
                ✕
              </Button>
            </div>
          ))}
          <Button onClick={() => setMerkmale((alt) => [...alt, { ...LEERES_MERKMAL }])}>
            {t("qm.merkmalHinzu")}
          </Button>
        </fieldset>
        {plan && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={aktiv} onChange={(e) => setAktiv(e.target.checked)} />
            {t("stammdaten.aktiv")}
          </label>
        )}
        <ErrorBanner
          error={save.error}
          onReload={async () => {
            await queryClient.invalidateQueries({ queryKey: ["pruefplaene"] });
            onClose();
          }}
        />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.abbrechen")}</Button>
          <Button
            type="submit"
            variant="primary"
            disabled={
              !materialId ||
              !bezeichnung.trim() ||
              merkmale.some((m) => !m.name.trim()) ||
              save.isPending
            }
          >
            {t("common.speichern")}
          </Button>
        </div>
      </form>
    </SidePanel>
  );
}
